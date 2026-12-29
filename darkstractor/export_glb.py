# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Exportación de un ``.2`` o de un ``.o3d`` a GLB, con su esqueleto.

Parte de la misma escena que dibuja el visor (`scene.py`), así que un ``.o3d``
sale con cada pieza en su sitio, colgada de su nodo. Las piezas con huesos van
atadas a un esqueleto (`rigs.py`) que comparten todas.

Lo que cambia del juego a glTF:

- El juego tiene Z arriba y los modelos miran a +Y; glTF, Y arriba y el frente
  en +Z. ``(x, y, z)`` pasa a ``(-x, z, y)``, que es un giro y no un espejo. Se
  aplica a los datos y no a un nodo raíz girado, para que el esqueleto llegue
  derecho a cualquier programa. El OBJ no gira igual: su modelo mira a -Z.
- Los triángulos van en sentido horario visto desde fuera y glTF los quiere al
  revés, como OBJ: se intercambian el segundo y el tercer vértice.
- La V del juego es la de Direct3D menos 1, y la de glTF es la de Direct3D.
- glTF quiere normales unitarias, pesos que sumen 1, ningún hueso repetido en un
  vértice y ningún valor que no sea finito. Casi todo el juego lo cumple; lo
  que no, se corrige aquí.

La matriz de bind inversa sale tal cual del ``.2``, con los ejes cambiados: la
que se calcularía del ``.o3d`` no es siempre la misma (ver `rigs.py`).

Medido sobre los 738 modelos con huesos de ``media/``: en reposo cada vértice
queda a menos de 0,11 unidades de donde lo pone el ``.2``, salvo en cinco
modelos, donde llega a 0,62. Las unidades son las del juego, sin convertir a
metros, que es lo que supone glTF.
"""

from __future__ import annotations

import array
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from threading import Event

from . import __version__
from .errors import CancelledError
from .formats.glb import F32, INDICES, U8, U16, U32, VERTICES, GlbWriter
from .formats.model import Bone, VertexArray, finite
from .formats.object3d import IDENTITY, Matrix, invert, node_quaternion
from .i18n import t
from .models import Archive, Entry
from .rigs import Joint, Rig, bind_inverse, build_skeleton, find_rig
from .scene import Scene, ScenePart, load_scene
from .service import destination_for

#: El eje del juego del que sale cada eje de glTF, y su signo.
_AXES = ((0, -1.0), (2, 1.0), (1, 1.0))

#: Hasta dónde se da por unitaria una normal.
_UNIT_TOLERANCE = 1e-3
#: Diferencia a partir de la cual dos poses de bind del mismo hueso son otras.
_SAME_BIND = 1e-3


@dataclass(slots=True)
class GlbResult:
    path: Path
    scene: Scene
    #: El ``.o3d`` del que sale la jerarquía de los huesos, si se encontró.
    rig: Rig | None
    #: Nodos del esqueleto exportado; 0 si el modelo no tiene huesos.
    joints: int


def _vector(values: Sequence[float]) -> list[float]:
    return [values[axis] * sign for axis, sign in _AXES]


def _quaternion(values: Sequence[float]) -> list[float]:
    # Al cambiar de ejes con un giro, el eje de la rotación gira igual.
    return [*_vector(values), values[3]]


def _bind_matrix(matrix: Matrix) -> list[float]:
    """Una matriz del juego con los ejes de glTF, en sus 16 valores por columnas."""
    values: list[float] = []
    for column, column_sign in _AXES:
        values += [matrix[row][column] * row_sign * column_sign for row, row_sign in _AXES]
        values.append(0.0)
    # glTF exige que la última fila sea 0, 0, 0, 1 exactos.
    return [*values, *_vector([matrix[row][3] for row in range(3)]), 1.0]


def _columns(values: VertexArray, count: int) -> list[array.array]:
    """Las tres coordenadas de un flujo de vectores, ya en los ejes de glTF."""
    found = []
    for axis, sign in _AXES:
        column = finite(values.column(axis)[:count])
        found.append(array.array("f", column if sign > 0 else [-value for value in column]))
    return found


def _interleave(columns: Sequence[Sequence[float]]) -> bytes:
    width = len(columns)
    values = array.array("f", bytes(4 * width * len(columns[0])))
    for position, column in enumerate(columns):
        values[position::width] = array.array("f", column)
    return values.tobytes()


def _unit_normals(columns: list[array.array]) -> list[array.array]:
    x, y, z = columns
    low, high = (1 - _UNIT_TOLERANCE) ** 2, (1 + _UNIT_TOLERANCE) ** 2
    for index, square in enumerate([a * a + b * b + c * c for a, b, c in zip(x, y, z)]):
        if not low <= square <= high:
            length = math.sqrt(square)
            if length < 1e-6:
                x[index], y[index], z[index] = 0.0, 1.0, 0.0
            else:
                x[index] /= length
                y[index] /= length
                z[index] /= length
    return columns


def _influences(part: ScenePart, joint_of: Sequence[int]) -> tuple[bytes, bytes, int]:
    """Pesos, huesos y tipo de los huesos de una pieza, con los índices del esqueleto."""
    submesh = part.submesh
    count = submesh.vertex_count
    weights = array.array("f", submesh.weights.data[: 16 * count])
    joints = array.array("H", [joint_of[bone] for bone in submesh.joints])
    for start in range(0, 4 * count, 4):
        merged: dict[int, float] = {}
        for slot in range(start, start + 4):
            weight = weights[slot]
            if weight > 0 and math.isfinite(weight):
                merged[joints[slot]] = merged.get(joints[slot], 0.0) + weight
        if not merged:
            merged[joints[start]] = 1.0
        total = sum(merged.values())
        slot = start
        for joint, weight in merged.items():
            joints[slot], weights[slot] = joint, weight / total
            slot += 1
        while slot < start + 4:
            joints[slot], weights[slot] = 0, 0.0
            slot += 1
    if joints and max(joints) > 0xFF:
        return weights.tobytes(), joints.tobytes(), U16
    return weights.tobytes(), array.array("B", joints).tobytes(), U8


class _Skin:
    """Un esqueleto de glTF: sus nodos y la bind inversa de cada uno."""

    def __init__(self) -> None:
        self.binds: dict[str, Matrix] = {}

    def accepts(self, bones: Sequence[Bone]) -> bool:
        """Si estos huesos tienen aquí la misma pose de bind, o aún no están."""
        for bone in bones:
            known = self.binds.get(bone.name)
            if known is not None and any(
                abs(a - b) > _SAME_BIND
                for row, other in zip(known, bind_inverse(bone))
                for a, b in zip(row, other)
            ):
                return False
        return True

    def add(self, bones: Sequence[Bone]) -> list[int]:
        """Añade los huesos que falten y devuelve el índice de cada uno."""
        for bone in bones:
            self.binds.setdefault(bone.name, bind_inverse(bone))
        positions = {name: index for index, name in enumerate(self.binds)}
        return [positions[bone.name] for bone in bones]


def scene_bones(scene: Scene) -> list[Bone]:
    """Los huesos de todas las piezas, una vez cada uno."""
    found: dict[str, Bone] = {}
    for part in scene.parts:
        for bone in part.bones:
            found.setdefault(bone.name, bone)
    return list(found.values())


def _mesh(writer: GlbWriter, part: ScenePart, materials: dict[str, int], attributes: dict[str, int]) -> int | None:
    """Añade la malla de una pieza; ``None`` si no tiene ningún triángulo."""
    submesh = part.submesh
    count = submesh.vertex_count
    indices = array.array("H", submesh.indices)
    ranges = [(item.name, item.first_index, item.index_count) for item in submesh.materials]
    primitives = []
    for name, first, size in ranges or [(None, 0, len(indices))]:
        corners = indices[first : first + size - size % 3]
        if not corners:
            continue
        flipped = array.array("H", corners)
        flipped[1::3], flipped[2::3] = corners[2::3], corners[1::3]
        # glTF no admite el índice 65535 en u16: con tantos vértices, u32.
        wide = count > 0xFFFF
        data = array.array("I", flipped) if wide else flipped
        primitive: dict[str, object] = {
            "attributes": attributes,
            "indices": writer.add_accessor(
                data.tobytes(), U32 if wide else U16, "SCALAR", len(data), target=INDICES
            ),
        }
        if name is not None:
            if name not in materials:
                materials[name] = writer.add(
                    "materials",
                    {"name": name, "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 0.8}},
                )
            primitive["material"] = materials[name]
        primitives.append(primitive)
    if not primitives:
        return None
    positions = _columns(submesh.positions, count)
    attributes["POSITION"] = writer.add_accessor(
        _interleave(positions), F32, "VEC3", count, target=VERTICES,
        bounds=([min(column) for column in positions], [max(column) for column in positions]),
    )
    normals = _unit_normals(_columns(submesh.normals, count))
    attributes["NORMAL"] = writer.add_accessor(_interleave(normals), F32, "VEC3", count, target=VERTICES)
    u, v = (finite(submesh.uvs.column(axis)[:count]) for axis in range(2))
    attributes["TEXCOORD_0"] = writer.add_accessor(
        _interleave((u, [value + 1.0 for value in v])), F32, "VEC2", count, target=VERTICES
    )
    return writer.add("meshes", {"name": part.name, "primitives": primitives})


def build_glb(scene: Scene, joints: Sequence[Joint], *, cancel: Event | None = None) -> GlbWriter:
    """Monta el GLB de una escena con el esqueleto de `build_skeleton`."""
    writer = GlbWriter(f"Darkstractor {__version__}")
    title = PurePosixPath(scene.name).stem
    root = writer.add_node({"name": title})

    joint_nodes: dict[str, int] = {}
    created: list[int] = []
    for joint in joints:
        item: dict[str, object] = {
            "name": joint.name,
            "translation": _vector(joint.translation),
            "rotation": _quaternion(joint.rotation),
        }
        if joint.scale != (1.0, 1.0, 1.0):
            # La escala es la misma en los tres ejes: solo puede ser el espejo.
            item["scale"] = list(joint.scale)
        created.append(writer.add_node(item, root if joint.parent < 0 else created[joint.parent]))
        joint_nodes.setdefault(joint.name, created[-1])

    placed = _object_nodes(writer, scene, joint_nodes, root)
    skins: list[_Skin] = []
    skinned: list[tuple[dict, _Skin]] = []
    materials: dict[str, int] = {}
    busy: set[int] = set(created)
    for part in scene.parts:
        if cancel and cancel.is_set():
            raise CancelledError(t("error.extraction_cancelled"))
        attributes: dict[str, int] = {}
        mesh = _mesh(writer, part, materials, attributes)
        if mesh is None:
            continue
        if part.submesh.skinned and part.bones:
            skin = next((item for item in skins if item.accepts(part.bones)), None)
            if skin is None:
                skin = _Skin()
                skins.append(skin)
            weights, indices, component = _influences(part, skin.add(part.bones))
            count = part.submesh.vertex_count
            attributes["WEIGHTS_0"] = writer.add_accessor(weights, F32, "VEC4", count, target=VERTICES)
            attributes["JOINTS_0"] = writer.add_accessor(indices, component, "VEC4", count, target=VERTICES)
            # A una malla con huesos la mueve el esqueleto y glTF ignora la
            # transformación de su nodo: va en el primer nivel, sin ninguna.
            node = {"name": part.name, "mesh": mesh}
            writer.add_node(node)
            skinned.append((node, skin))
            continue
        place = placed.get(part.node or "", root)
        if place == root or place in busy:
            writer.add_node({"name": part.name, "mesh": mesh}, place)
        else:
            # El nodo es solo de esta pieza: lleva la malla él mismo.
            writer.node(place)["mesh"] = mesh
            busy.add(place)

    indices_of = {id(skin): _write_skin(writer, skin, joints, joint_nodes, root) for skin in skins}
    for node, skin in skinned:
        node["skin"] = indices_of[id(skin)]
    return writer


def _object_nodes(writer: GlbWriter, scene: Scene, joint_nodes: dict[str, int], root: int) -> dict[str, int]:
    """Los nodos del ``.o3d`` que colocan piezas estáticas, con los de encima.

    Los que ya están en el esqueleto se aprovechan, para que la pieza siga a su
    hueso; los demás se crean aparte.
    """
    needed = {part.node for part in scene.parts if part.node}
    keep: set[int] = set()
    for position, node in enumerate(scene.nodes):
        if node.name in needed:
            while position >= 0 and position not in keep:
                keep.add(position)
                position = scene.nodes[position].parent
    placed: dict[str, int] = {}
    created: dict[int, int] = {}
    for position in sorted(keep):
        node = scene.nodes[position]
        index = joint_nodes.get(node.name)
        if index is None:
            index = writer.add_node(
                {
                    "name": node.name,
                    "translation": _vector(node.position),
                    "rotation": _quaternion(node_quaternion(node)),
                },
                created.get(node.parent, root),
            )
        created[position] = index
        placed.setdefault(node.name, index)
    return placed


def _write_skin(
    writer: GlbWriter, skin: _Skin, joints: Sequence[Joint], joint_nodes: dict[str, int], root: int
) -> int:
    """Escribe un esqueleto con todos los nodos, también los que no mueven vértices.

    Blender solo convierte en huesos los que están en la lista; el resto
    saldrían como objetos vacíos sueltos.
    """
    binds = dict(skin.binds)
    for joint in joints:
        if joint.name not in binds:
            binds[joint.name] = invert(joint.world)
    values = array.array("f", [value for matrix in binds.values() for value in _bind_matrix(matrix)])
    return writer.add(
        "skins",
        {
            "inverseBindMatrices": writer.add_accessor(values.tobytes(), F32, "MAT4", len(binds)),
            "joints": [joint_nodes[name] for name in binds],
            "skeleton": root,
        },
    )


def scene_rig(
    scene: Scene, entry: Entry, archives: Sequence[Archive], *, cancel: Event | None = None
) -> Rig | None:
    """El esqueleto de una escena: el del propio ``.o3d`` si sirve, o el que se encuentre."""
    bones = scene_bones(scene)
    if not bones:
        return None
    if scene.nodes:
        own = Rig(PurePosixPath(scene.name).stem, str(entry.metadata["obp_outer_name"]), scene.nodes)
        if own.covers(bones):
            return own
    return find_rig(entry, bones, archives, cancel=cancel)


def export_glb(
    entry: Entry,
    archives: Sequence[Archive],
    output: Path,
    *,
    policy: str = "rename",
    cancel: Event | None = None,
) -> GlbResult | None:
    """Escribe el GLB de un ``.2`` o un ``.o3d``; ``None`` si ya existe y se salta."""
    destination = destination_for(output, str(PurePosixPath(entry.name).with_suffix(".glb")), policy)
    if destination is None:
        return None
    scene = load_scene(entry, cancel=cancel)
    rig = scene_rig(scene, entry, archives, cancel=cancel)
    joints = build_skeleton(scene_bones(scene), rig)
    writer = build_glb(scene, joints, cancel=cancel)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with temporary.open("wb") as target:
            writer.write(target)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return GlbResult(destination, scene, rig, len(joints))
