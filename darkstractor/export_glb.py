# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Exportación de un ``.2`` o de un ``.o3d`` a GLB, con esqueleto, texturas y animaciones.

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

Una pieza sin huesos cuelga de su nodo. Si ese nodo es de otro esqueleto, como
la hoja de una guadaña, sale en el del modelo como un hueso más. Un constructo
no tiene más que piezas así: lleva su esqueleto aunque ninguna malla lo use,
porque es lo que hace que Blender cree un armazón, con una sola acción por clip,
y no un montón de objetos sueltos.

Medido sobre los 738 modelos con huesos de ``media/``: en reposo cada vértice
queda a menos de 0,11 unidades de donde lo pone el ``.2``, salvo en cinco
modelos, donde llega a 0,62.

Las unidades son las del juego, que nadie dice cuánto miden; glTF las lee como
metros. ``scale`` las multiplica en los vértices y en los huesos, no en un nodo
raíz, que en un esqueleto da problemas en muchos programas.

Las texturas van dentro del GLB como PNG, porque glTF no admite DDS. De cada
material salen la de color y el mapa de normales; ni el brillo, que glTF modela
de otra manera, ni los efectos. El alfa de la de color solo se usa donde es una
máscara de recorte (ver `textures.py`): en el resto guarda otra cosa.

El mapa de normales se cambia en dos puntos:

- El verde se invierte. En el juego apunta hacia abajo en la imagen, como en
  Direct3D, y en glTF hacia arriba. Se midió en 952 mapas con una propiedad de
  cualquier relieve: la pendiente en X cambia a lo largo de Y lo mismo que la
  pendiente en Y a lo largo de X. Con el verde hacia abajo cuadra en 887 y con
  el verde hacia arriba, en 21. El rojo va hacia +U en los dos.
- El azul se calcula de los otros dos. En casi todos los mapas ya sale lo mismo,
  pero hay texturas grises que hacen de mapa liso (``Z2_FlatGray``) y otras con
  el azul a medias, y con ellas un programa que lo lea vería el modelo negro.

Las animaciones solo van si se piden: las busca `clips.py` y las escribe
`glb_animation.py`. Mueven tanto los huesos como los nodos que colocan piezas
estáticas, que es como se abre una puerta. Con ellas el esqueleto lleva algún
nodo más (ver `build_skeleton`), pero el modelo en reposo no cambia.
"""

from __future__ import annotations

import array
import functools
import math
import os
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from threading import Event

from . import __version__
from .clips import SCENE_ROOT, Chooser, Clip, Puppet, find_clips, load_clips, make_puppet, unique_names
from .errors import CancelledError, DarkstractorError, FormatError
from .formats import dds
from .formats.anm import Target
from .formats.glb import (
    AXES,
    F32,
    INDICES,
    U8,
    U16,
    U32,
    VERTICES,
    GlbWriter,
    gltf_quaternion,
    gltf_vector,
    interleave,
)
from .formats.model import Bone, VertexArray, finite
from .formats.object3d import (
    IDENTITY,
    MOTION_NODE,
    Matrix,
    Vector,
    ancestry,
    invert,
    node_quaternion,
    world_matrices,
)
from .glb_animation import AnimationWriter, MovingNode
from .i18n import t
from .models import Archive, Entry
from .rigs import Joint, Rig, bind_inverse, build_skeleton, find_rig
from .scene import Scene, ScenePart, load_scene
from .service import destination_for, ensure_free_space, human_size
from .textures import CUTOUT_THRESHOLD, SceneTextures, find_textures

#: Hasta dónde se da por unitaria una normal.
_UNIT_TOLERANCE = 1e-3
#: Diferencia a partir de la cual dos poses de bind del mismo hueso son otras.
_SAME_BIND = 1e-3

#: Lado máximo de una textura exportada. Decodificar una de 2048 px lleva unos
#: tres segundos; una de 4096, más de diez.
TEXTURE_MAX_SIDE = 2048
#: Los que se ofrecen; el juego no pasa del último.
TEXTURE_SIDES = (512, 1024, 2048, 4096)
#: Parte del trabajo de un modelo que se da por hecha antes de sus texturas.
_LOADED = 0.05
#: Lo que cuesta una clave de animación, medido en píxeles de textura.
_KEY_WORK = 6
#: Compresión de los PNG: por encima de 6 tardan más y no ocupan menos.
_PNG_COMPRESSION = 6
_INVERTED = bytes(range(255, -1, -1))


#: Recibe cuánto lleva hecho un modelo, de 0 a 1.
Progress = Callable[[float], None]
Log = Callable[[str], None]


@dataclass(slots=True)
class GlbResult:
    path: Path
    scene: Scene
    #: El ``.o3d`` del que sale la jerarquía de los huesos, si se encontró.
    rig: Rig | None
    #: Nodos del esqueleto exportado; 0 si no lleva ninguno.
    joints: int
    #: Materiales del GLB y cuántos de ellos llevan textura de color.
    materials: int
    textured: int
    #: Animaciones que lleva, y pistas suyas que mueven nodos que el esqueleto
    #: no tiene y se quedan fuera.
    clips: int = 0
    loose_tracks: int = 0
    #: Piezas que cuelgan de un nodo que no se encontró y se quedan en el origen.
    loose_parts: int = 0


@dataclass(slots=True)
class GlbBatch:
    """Lo que dejó una tanda de modelos."""

    written: list[Path] = field(default_factory=list)
    #: Los que no se pudieron exportar, con su motivo.
    failed: list[tuple[Entry, DarkstractorError]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SceneSkeleton:
    """El esqueleto de una escena, para verlo sobre ella (ver `scene_skeleton`)."""

    #: Sus nodos, cada uno detrás de su padre, en el espacio del modelo.
    joints: list[Joint]
    #: Posiciones de los que usa el modelo: sus huesos y los que colocan piezas.
    used: frozenset[int]
    #: Posiciones de esos y de todos los que tienen encima, hasta la raíz.
    shown: frozenset[int]

    def origin(self, position: int) -> Vector:
        """Dónde está un nodo: la cuarta columna de su matriz."""
        x, y, z, _last = (row[3] for row in self.joints[position].world)
        return x, y, z

    def above(self, position: int) -> set[int]:
        """De quién cuelga un nodo, hasta la raíz."""
        found: set[int] = set()
        while (position := self.joints[position].parent) >= 0:
            found.add(position)
        return found

    def below(self, position: int) -> set[int]:
        """Lo que cuelga de un nodo, directamente o de otro que cuelga de él."""
        found = {position}
        for other, joint in enumerate(self.joints):
            if joint.parent in found:
                found.add(other)
        return found - {position}


def _bind_matrix(matrix: Matrix, scale: float) -> list[float]:
    """Una matriz del juego con los ejes de glTF, en sus 16 valores por columnas."""
    values: list[float] = []
    for column, column_sign in AXES:
        values += [matrix[row][column] * row_sign * column_sign for row, row_sign in AXES]
        values.append(0.0)
    # glTF exige que la última fila sea 0, 0, 0, 1 exactos.
    return [*values, *gltf_vector([matrix[row][3] for row in range(3)], scale), 1.0]


def _columns(values: VertexArray, count: int, scale: float = 1.0) -> list[array.array]:
    """Las tres coordenadas de un flujo de vectores, ya en los ejes de glTF."""
    found = []
    for axis, sign in AXES:
        column = finite(values.column(axis)[:count])
        factor = sign * scale
        found.append(array.array("f", column if factor == 1.0 else [value * factor for value in column]))
    return found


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


@functools.lru_cache(maxsize=1)
def _blue_table() -> bytes:
    """El azul de una normal unitaria para cada par de rojo y verde (r + 256·g)."""
    squares = [(value / 127.5 - 1.0) ** 2 for value in range(256)]
    return bytes(
        round(127.5 + 127.5 * math.sqrt(max(0.0, 1.0 - red - green))) for green in squares for red in squares
    )


def gltf_normal_map(image: dds.DecodedImage) -> dds.DecodedImage:
    """Un mapa de normales del juego, con el verde y el azul que espera glTF."""
    red = image.rgb[0::3]
    pairs = bytearray(2 * len(red))
    pairs[0::2] = red
    pairs[1::2] = image.rgb[1::3]
    pixels = bytearray(3 * len(red))
    pixels[0::3] = red
    pixels[1::3] = image.rgb[1::3].translate(_INVERTED)
    pixels[2::3] = bytes(map(_blue_table().__getitem__, memoryview(pairs).cast("H")))
    return replace(image, rgb=bytes(pixels), alpha=None)


class _Meter:
    """Lleva la cuenta de lo hecho en un modelo, en píxeles de textura.

    Es en ellos en lo que se va el tiempo; lo demás se mide por lo que tarda.
    """

    def __init__(self, progress: Progress | None) -> None:
        self._progress = progress
        self._done = 0
        self._total = 0

    def expect(self, work: int) -> None:
        self._total += work

    def advance(self, work: int) -> None:
        self._done += work
        if self._progress and self._total:
            self._progress(_LOADED + (1.0 - _LOADED) * self._done / self._total)


class _Materials:
    """Los materiales del GLB: cada uno se crea, con sus texturas, al pedirlo."""

    def __init__(
        self,
        writer: GlbWriter,
        found: SceneTextures | None,
        max_side: int,
        cancel: Event | None,
        meter: _Meter,
    ) -> None:
        self._writer = writer
        self._found = found
        self._max_side = max_side
        self._cancel = cancel
        self._indices: dict[str, int] = {}
        #: Textura de glTF de cada imagen y uso, y si recorta; ``None`` si no se pudo leer.
        self._textures: dict[tuple[str, str], tuple[int, bool] | None] = {}
        self.textured = 0
        self._meter = meter
        if found:
            meter.expect(sum(map(self._pixels, self._uses())))

    def _uses(self) -> set[tuple[str, str]]:
        looks = self._found.materials.values()
        colours = {(look.colour, "cutout" if look.cutout else "colour") for look in looks}
        return {use for use in colours | {(look.normal, "normal") for look in looks} if use[0] in self._found.files}

    def _pixels(self, use: tuple[str, str]) -> int:
        data = self._found.files[use[0]]
        try:
            _offset, _level, width, height = dds.select_level(dds.parse_header(data), self._max_side, len(data))
        except FormatError:
            return 0
        return width * height

    def __len__(self) -> int:
        return len(self._indices)

    def index(self, name: str) -> int:
        if name not in self._indices:
            self._indices[name] = self._writer.add("materials", self._describe(name))
        return self._indices[name]

    def _describe(self, name: str) -> dict:
        surface: dict[str, object] = {"metallicFactor": 0.0, "roughnessFactor": 0.8}
        material: dict[str, object] = {"name": name, "pbrMetallicRoughness": surface}
        look = self._found.materials.get(name.casefold()) if self._found else None
        if look is None:
            return material
        colour = self._texture(look.colour, "cutout" if look.cutout else "colour")
        if colour is not None:
            self.textured += 1
            surface["baseColorTexture"] = {"index": colour[0]}
            if colour[1]:
                material["alphaMode"] = "MASK"
                material["alphaCutoff"] = CUTOUT_THRESHOLD
        normal = self._texture(look.normal, "normal")
        if normal is not None:
            material["normalTexture"] = {"index": normal[0]}
        if look.two_sided:
            material["doubleSided"] = True
        return material

    def _texture(self, name: str | None, use: str) -> tuple[int, bool] | None:
        if name is None or name not in self._found.files:
            return None
        key = (name, use)
        if key not in self._textures:
            if self._cancel and self._cancel.is_set():
                raise CancelledError(t("error.export_cancelled"))
            try:
                self._textures[key] = self._embed(name, use)
            except FormatError:
                self._textures[key] = None
            self._meter.advance(self._pixels(key))
        return self._textures[key]

    def _embed(self, name: str, use: str) -> tuple[int, bool]:
        image = dds.decode(self._found.files[name], max_side=self._max_side)
        if use == "normal":
            image = gltf_normal_map(image)
        # Una máscara sin ningún hueco solo haría más grande el archivo.
        cut = use == "cutout" and image.alpha is not None and min(image.alpha) < 255 * CUTOUT_THRESHOLD
        png = dds.to_png(image, mode="color" if cut else "opaque", compression=_PNG_COMPRESSION)
        return self._writer.add_texture(png, name), cut


def _mesh(
    writer: GlbWriter, part: ScenePart, materials: _Materials, attributes: dict[str, int], scale: float
) -> int | None:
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
            primitive["material"] = materials.index(name)
        primitives.append(primitive)
    if not primitives:
        return None
    positions = _columns(submesh.positions, count, scale)
    attributes["POSITION"] = writer.add_accessor(
        interleave(positions), F32, "VEC3", count, target=VERTICES,
        bounds=([min(column) for column in positions], [max(column) for column in positions]),
    )
    normals = _unit_normals(_columns(submesh.normals, count))
    attributes["NORMAL"] = writer.add_accessor(interleave(normals), F32, "VEC3", count, target=VERTICES)
    u, v = (finite(submesh.uvs.column(axis)[:count]) for axis in range(2))
    attributes["TEXCOORD_0"] = writer.add_accessor(
        interleave((u, [value + 1.0 for value in v])), F32, "VEC2", count, target=VERTICES
    )
    return writer.add("meshes", {"name": part.name, "primitives": primitives})


def build_glb(
    scene: Scene,
    joints: Sequence[Joint],
    textures: SceneTextures | None = None,
    *,
    rig: Rig | None = None,
    clips: Sequence[Clip] = (),
    scale: float = 1.0,
    max_side: int = TEXTURE_MAX_SIDE,
    cancel: Event | None = None,
    progress: Progress | None = None,
) -> tuple[GlbWriter, int, int]:
    """Monta el GLB de una escena con el esqueleto de `build_skeleton`.

    ``rig`` es el esqueleto entero del que hablan los ``clips``. Devuelve
    también cuántos materiales tiene y cuántos llevan textura.
    """
    writer = GlbWriter(f"Darkstractor {__version__}")
    title = PurePosixPath(scene.name).stem
    root = writer.add_node({"name": title})

    joint_nodes: dict[str, int] = {}
    created: list[int] = []
    for joint in joints:
        item: dict[str, object] = {
            "name": joint.name,
            "translation": gltf_vector(joint.translation, scale),
            "rotation": gltf_quaternion(joint.rotation),
        }
        if joint.scale != (1.0, 1.0, 1.0):
            # La escala es la misma en los tres ejes: solo puede ser el espejo.
            item["scale"] = list(joint.scale)
        created.append(writer.add_node(item, root if joint.parent < 0 else created[joint.parent]))
        joint_nodes.setdefault(joint.name, created[-1])

    placed = {**joint_nodes, **_object_nodes(writer, scene, joint_nodes, root, scale, animated=bool(clips))}
    skins: list[_Skin] = []
    skinned: list[tuple[dict, _Skin]] = []
    meter = _Meter(progress)
    materials = _Materials(writer, textures, max_side, cancel, meter)
    animations = None
    if clips and rig:
        nodes = _moving_nodes(rig, joints, placed)
        animations = AnimationWriter(writer, nodes, [clip.outline for clip in clips], scale)
        work = [_KEY_WORK * clip.key_count(animations.targets) for clip in clips]
        meter.expect(sum(work))
    busy: set[int] = set(created)
    for part in scene.parts:
        if cancel and cancel.is_set():
            raise CancelledError(t("error.export_cancelled"))
        attributes: dict[str, int] = {}
        mesh = _mesh(writer, part, materials, attributes, scale)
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

    if joints and not skins:
        # Todo son piezas sin huesos: el esqueleto va igual, para Blender.
        skins.append(_Skin())
    indices_of = {id(skin): _write_skin(writer, skin, joints, joint_nodes, root, scale) for skin in skins}
    for node, skin in skinned:
        node["skin"] = indices_of[id(skin)]
    if animations:
        names = unique_names(clips)
        for position, animation in load_clips(clips, animations.targets, cancel=cancel):
            animations.add(names[position], animation)
            meter.advance(work[position])
    return writer, len(materials), materials.textured


def _moving_nodes(rig: Rig, joints: Sequence[Joint], nodes: dict[str, int]) -> list[MovingNode]:
    """Los nodos de ``rig`` que están en el GLB, con su postura en el juego."""
    exported = {joint.name: joint for joint in joints}
    found = []
    for node in rig.nodes:
        if node.name not in nodes:
            continue
        rotation = node_quaternion(node)
        joint = exported.get(node.name)
        found.append(
            MovingNode(
                nodes[node.name],
                (node.name,) if node.name_hash is None else (node.name, node.name_hash),
                node.position,
                rotation,
                displaced=joint is not None and (joint.translation, joint.rotation) != (node.position, rotation),
                mirrored=joint is not None and joint.scale != (1.0, 1.0, 1.0),
            )
        )
    return found


def _object_nodes(
    writer: GlbWriter,
    scene: Scene,
    joint_nodes: dict[str, int],
    root: int,
    scale: float,
    *,
    animated: bool,
) -> dict[str, int]:
    """Los nodos del ``.o3d`` que colocan piezas estáticas, con los de encima.

    Los que ya están en el esqueleto se aprovechan, para que la pieza siga a su
    hueso; los demás se crean aparte. Con ``animated`` va también el nodo que
    guarda lo que avanza el objeto.
    """
    needed = {part.node for part in scene.parts if part.node}
    if animated:
        needed.add(MOTION_NODE)
    placed: dict[str, int] = {}
    created: dict[int, int] = {}
    for position in sorted(ancestry(scene.nodes, needed)):
        node = scene.nodes[position]
        index = joint_nodes.get(node.name)
        if index is None:
            index = writer.add_node(
                {
                    "name": node.name,
                    "translation": gltf_vector(node.position, scale),
                    "rotation": gltf_quaternion(node_quaternion(node)),
                },
                created.get(node.parent, root),
            )
        created[position] = index
        placed.setdefault(node.name, index)
    return placed


def _write_skin(
    writer: GlbWriter,
    skin: _Skin,
    joints: Sequence[Joint],
    joint_nodes: dict[str, int],
    root: int,
    scale: float,
) -> int:
    """Escribe un esqueleto con todos los nodos, también los que no mueven vértices.

    Blender solo convierte en huesos los que están en la lista; el resto
    saldrían como objetos vacíos sueltos.
    """
    binds = dict(skin.binds)
    for joint in joints:
        if joint.name not in binds:
            binds[joint.name] = invert(joint.world)
    values = array.array("f", [value for matrix in binds.values() for value in _bind_matrix(matrix, scale)])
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
    """El esqueleto de una escena: el del propio ``.o3d`` si sirve, o el que se encuentre.

    ``None`` si no se encuentra o si no hace falta, porque la escena no tiene
    huesos ni piezas que cuelguen de otro esqueleto.
    """
    bones, hooks = scene_bones(scene), scene.hooks
    if bones and scene.nodes and not hooks:
        own = Rig(PurePosixPath(scene.name).stem, str(entry.metadata["obp_outer_name"]), scene.nodes)
        if own.covers(bones):
            return own
    return find_rig(entry, bones, archives, hooks, cancel=cancel)


def place_parts(scene: Scene, entry: Entry, archives: Sequence[Archive], *, cancel: Event | None = None) -> None:
    """Lleva a su sitio las piezas de una escena que cuelgan de otro esqueleto.

    Es para dibujarla: quedan donde las pone el GLB en reposo. Al exportar no
    hace falta, porque allí cuelgan de su nodo.
    """
    hooks = scene.hooks
    if not hooks:
        return
    joints = build_skeleton(scene_bones(scene), scene_rig(scene, entry, archives, cancel=cancel), hooks)
    worlds = {joint.name: joint.world for joint in reversed(joints)}
    for part in scene.parts:
        if part.node in hooks and part.node in worlds:
            part.place(worlds[part.node])


def scene_skeleton(
    scene: Scene, entry: Entry, archives: Sequence[Archive], *, cancel: Event | None = None
) -> SceneSkeleton:
    """El esqueleto de una escena en reposo, para enseñarlo en el visor.

    Con huesos es el que lleva su GLB, y con él todos los nodos que colocan
    piezas. No bastan los de `Scene.hooks`: una pieza puede colgar de un nodo del
    propio objeto que está en otra rama, lejos de los huesos.

    Sin huesos, como en las puertas, los cofres y los constructos, son los nodos
    que mueven las piezas, tal cual. `build_skeleton` se saltaría la raíz, que no
    coloca ninguna, y saldrían todos sueltos.
    """
    bones = scene_bones(scene)
    names = {bone.name for bone in bones}
    used = names | {part.node for part in scene.parts if part.node}
    rig = scene_rig(scene, entry, archives, cancel=cancel)
    if bones:
        joints = build_skeleton(bones, rig, used - names)
    else:
        nodes = rig.nodes if rig else scene.nodes
        joints = [
            Joint(node.name, node.parent, node.position, node_quaternion(node), (1.0, 1.0, 1.0), world)
            for node, world in zip(nodes, world_matrices(nodes))
        ]
    return SceneSkeleton(
        joints,
        frozenset(position for position, joint in enumerate(joints) if joint.name in used),
        frozenset(ancestry(joints, used)),
    )


def scene_puppet(scene: Scene, entry: Entry, rig: Rig | None) -> Puppet | None:
    """Lo que un clip puede mover de una escena, o ``None`` si nada.

    ``rig`` es el de `scene_rig`; sin él, un objeto sin huesos se mueve con sus
    propios nodos.
    """
    package = str(entry.metadata["obp_outer_name"])
    bones = scene_bones(scene)
    if bones and rig is None:
        return None
    names = {bone.name for bone in bones} | {part.node for part in scene.parts if part.node}
    joints = build_skeleton(bones, rig, scene.hooks, animated=True)
    rig = rig or Rig(PurePosixPath(scene.name).stem, package, scene.nodes)
    puppet = make_puppet(rig, names, package, skeleton=[joint.name for joint in joints])
    return puppet if puppet.moving else None


def load_puppet(entry: Entry, archives: Sequence[Archive], *, cancel: Event | None = None) -> Puppet | None:
    """Lee un ``.2`` o un ``.o3d`` solo para saber cómo se anima."""
    scene = load_scene(entry, cancel=cancel)
    return scene_puppet(scene, entry, scene_rig(scene, entry, archives, cancel=cancel))


def find_animations(
    entries: Sequence[Entry], archives: Sequence[Archive], *, cancel: Event | None = None
) -> Iterator[list[tuple[Clip, int]]]:
    """Las animaciones que valen para esos modelos, con lo que ocupará cada una.

    Las da según las encuentra; las que valen para varios salen una vez por
    cada uno. Los modelos que no se pueden leer se saltan: ya se dirá por qué
    al exportarlos.
    """
    #: Casi todas las armas cuelgan igual del mismo esqueleto: se buscan una vez.
    known: dict[tuple[object, ...], list[list[Clip]]] = {}
    for entry in entries:
        try:
            puppet = load_puppet(entry, archives, cancel=cancel)
        except CancelledError:
            raise
        except DarkstractorError:
            continue
        if puppet is None:
            continue
        key = (puppet.rig.name, puppet.moving, puppet.packages)
        found = known.get(key)
        kept = []
        for clips in find_clips(puppet, archives, cancel=cancel) if found is None else found:
            kept.append(clips)
            yield [(clip, clip.glb_size(puppet.exported)) for clip in clips]
        known[key] = kept


def glb_name(entry: Entry) -> str:
    """Ruta del GLB dentro de la carpeta de salida: la del recurso, con otra extensión."""
    return str(PurePosixPath(entry.name).with_suffix(".glb"))


def export_glb(
    entry: Entry,
    archives: Sequence[Archive],
    output: Path,
    *,
    policy: str = "rename",
    scale: float = 1.0,
    max_side: int = TEXTURE_MAX_SIDE,
    clips: Chooser | None = None,
    cancel: Event | None = None,
    progress: Progress | None = None,
) -> GlbResult | None:
    """Escribe el GLB de un ``.2`` o un ``.o3d``; ``None`` si ya existe y se salta.

    ``scale`` multiplica las unidades del juego, ``max_side`` es el lado máximo
    de sus texturas, en píxeles, y ``clips`` elige sus animaciones.
    """
    destination = destination_for(output, glb_name(entry), policy)
    if destination is None:
        return None
    scene = load_scene(entry, cancel=cancel)
    rig = scene_rig(scene, entry, archives, cancel=cancel)
    puppet = scene_puppet(scene, entry, rig) if clips else None
    chosen = clips(puppet) if puppet else []
    joints = build_skeleton(scene_bones(scene), rig, scene.hooks, animated=bool(chosen))
    textures = find_textures(scene, entry, list(archives), normals=True, cancel=cancel)
    if progress:
        progress(_LOADED)
    writer, materials, textured = build_glb(
        scene,
        joints,
        textures,
        rig=puppet.rig if puppet else None,
        clips=chosen,
        scale=scale,
        max_side=max_side,
        cancel=cancel,
        progress=progress,
    )
    chunks = writer.chunks()
    ensure_free_space(output, sum(map(len, chunks)))
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with temporary.open("wb") as target:
            target.writelines(chunks)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    tracks = _loose_tracks(chosen, puppet.rig) if puppet else 0
    lost = scene.hooks - {joint.name for joint in joints}
    parts = sum(part.node in lost for part in scene.parts)
    return GlbResult(destination, scene, rig, len(joints), materials, textured, len(chosen), tracks, parts)


def _loose_tracks(clips: Sequence[Clip], rig: Rig) -> int:
    """Pistas de esos clips cuyo nodo no está en el esqueleto."""
    known: set[Target | None] = {SCENE_ROOT}
    for node in rig.nodes:
        known.update((node.name, node.name_hash))
    return sum(target not in known for clip in clips for target in clip.outline.targets)


def export_glbs(
    entries: Sequence[Entry],
    archives: Sequence[Archive],
    output: Path,
    *,
    policy: str = "rename",
    scale: float = 1.0,
    max_side: int = TEXTURE_MAX_SIDE,
    clips: Chooser | None = None,
    cancel: Event | None = None,
    progress: Callable[[int, float], None] | None = None,
    log: Log | None = None,
) -> GlbBatch:
    """Exporta varios modelos; el que falla se anota y no detiene a los demás.

    ``progress`` recibe la posición del modelo en curso y cuánto lleva hecho;
    ``clips`` elige las animaciones de cada uno.

    Casi todos los ``.2`` tienen un ``.o3d`` con su mismo nombre que los dibuja
    enteros (4 190 de 4 224), así que exportar un paquete daría cada modelo dos
    veces: si el ``.o3d`` ya salió en la tanda, el ``.2`` se omite. Cuando el
    ``.o3d`` deja algo fuera salen los dos, y el segundo se renombra siempre,
    sea cual sea la política, para no pisar al primero.
    """
    log = log or (lambda _message: None)
    batch = GlbBatch()
    #: Paquete y nombre de los `.2` que ya van enteros en un `.o3d` de la tanda.
    covered: set[tuple[object, str]] = set()
    for position, entry in enumerate(entries):
        if cancel and cancel.is_set():
            raise CancelledError(t("error.export_cancelled"))
        name = PurePosixPath(entry.name).name
        identity = (entry.metadata.get("obp_outer_name"), PurePosixPath(name).stem.casefold())
        if entry.kind == "obp-model" and identity in covered:
            log(t("log.glb_covered", name=name))
            if progress:
                progress(position, 1.0)
            continue
        log(t("log.glb_exporting", name=entry.name))
        try:
            taken = destination_for(output, glb_name(entry), "overwrite") in batch.written
            result = export_glb(
                entry,
                archives,
                output,
                policy="rename" if taken else policy,
                scale=scale,
                max_side=max_side,
                clips=clips,
                cancel=cancel,
                progress=functools.partial(progress, position) if progress else None,
            )
        except CancelledError:
            raise
        except DarkstractorError as error:
            batch.failed.append((entry, error))
            log(t("log.glb_failed", name=name, error=error))
            continue
        if progress:
            progress(position, 1.0)
        if result is None:
            log(t("log.skipped_exists", name=glb_name(entry)))
            continue
        batch.written.append(result.path)
        if identity[1] in result.scene.whole:
            covered.add(identity)
        _log_result(name, result, log, animated=clips is not None)
    return batch


def _log_result(name: str, result: GlbResult, log: Log, *, animated: bool) -> None:
    facts = {
        "name": result.path.name,
        "textured": result.textured,
        "materials": result.materials,
        "size": human_size(result.path.stat().st_size),
    }
    if result.rig is not None:
        log(t("log.glb_rigged", rig=result.rig.name, joints=result.joints, **facts))
    else:
        log(t("log.glb_static", **facts))
    if result.joints and result.rig is None:
        log(t("log.glb_loose_bones", name=name, count=result.joints))
    if result.scene.missing:
        log(t("log.glb_missing", name=name, count=len(result.scene.missing)))
    if result.loose_parts:
        log(t("log.glb_loose_parts", name=name, count=result.loose_parts))
    if result.clips:
        log(t("log.glb_clips", name=name, count=result.clips))
    elif animated:
        log(t("log.glb_no_clips", name=name))
    if result.loose_tracks:
        log(t("log.glb_loose_tracks", name=name, count=result.loose_tracks))
