# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Exportación de un ``.2`` o de un ``.o3d`` a GLB, con su esqueleto y sus texturas.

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
"""

from __future__ import annotations

import array
import functools
import math
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from threading import Event

from . import __version__
from .errors import CancelledError, DarkstractorError, FormatError
from .formats import dds
from .formats.glb import F32, INDICES, U8, U16, U32, VERTICES, GlbWriter
from .formats.model import Bone, VertexArray, finite
from .formats.object3d import IDENTITY, Matrix, invert, node_quaternion
from .i18n import t
from .models import Archive, Entry
from .rigs import Joint, Rig, bind_inverse, build_skeleton, find_rig
from .scene import Scene, ScenePart, load_scene
from .service import destination_for, ensure_free_space, human_size
from .textures import CUTOUT_THRESHOLD, SceneTextures, find_textures

#: El eje del juego del que sale cada eje de glTF, y su signo.
_AXES = ((0, -1.0), (2, 1.0), (1, 1.0))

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
    #: Nodos del esqueleto exportado; 0 si el modelo no tiene huesos.
    joints: int
    #: Materiales del GLB y cuántos de ellos llevan textura de color.
    materials: int
    textured: int


@dataclass(slots=True)
class GlbBatch:
    """Lo que dejó una tanda de modelos."""

    written: list[Path] = field(default_factory=list)
    #: Los que no se pudieron exportar, con su motivo.
    failed: list[tuple[Entry, DarkstractorError]] = field(default_factory=list)


def _vector(values: Sequence[float], scale: float = 1.0) -> list[float]:
    return [values[axis] * sign * scale for axis, sign in _AXES]


def _quaternion(values: Sequence[float]) -> list[float]:
    # Al cambiar de ejes con un giro, el eje de la rotación gira igual.
    return [*_vector(values), values[3]]


def _bind_matrix(matrix: Matrix, scale: float) -> list[float]:
    """Una matriz del juego con los ejes de glTF, en sus 16 valores por columnas."""
    values: list[float] = []
    for column, column_sign in _AXES:
        values += [matrix[row][column] * row_sign * column_sign for row, row_sign in _AXES]
        values.append(0.0)
    # glTF exige que la última fila sea 0, 0, 0, 1 exactos.
    return [*values, *_vector([matrix[row][3] for row in range(3)], scale), 1.0]


def _columns(values: VertexArray, count: int, scale: float = 1.0) -> list[array.array]:
    """Las tres coordenadas de un flujo de vectores, ya en los ejes de glTF."""
    found = []
    for axis, sign in _AXES:
        column = finite(values.column(axis)[:count])
        factor = sign * scale
        found.append(array.array("f", column if factor == 1.0 else [value * factor for value in column]))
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


class _Materials:
    """Los materiales del GLB: cada uno se crea, con sus texturas, al pedirlo."""

    def __init__(
        self,
        writer: GlbWriter,
        found: SceneTextures | None,
        max_side: int,
        cancel: Event | None,
        progress: Progress | None,
    ) -> None:
        self._writer = writer
        self._found = found
        self._max_side = max_side
        self._cancel = cancel
        self._indices: dict[str, int] = {}
        #: Textura de glTF de cada imagen y uso, y si recorta; ``None`` si no se pudo leer.
        self._textures: dict[tuple[str, str], tuple[int, bool] | None] = {}
        self.textured = 0
        self._progress = progress
        self._done = 0
        #: Píxeles que hay que decodificar, que es en lo que se va el tiempo.
        self._total = sum(map(self._pixels, self._uses())) if progress and found else 0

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
            if self._progress and self._total:
                self._done += self._pixels(key)
                self._progress(_LOADED + (1.0 - _LOADED) * self._done / self._total)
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


def build_glb(
    scene: Scene,
    joints: Sequence[Joint],
    textures: SceneTextures | None = None,
    *,
    scale: float = 1.0,
    max_side: int = TEXTURE_MAX_SIDE,
    cancel: Event | None = None,
    progress: Progress | None = None,
) -> tuple[GlbWriter, int, int]:
    """Monta el GLB de una escena con el esqueleto de `build_skeleton`.

    Devuelve también cuántos materiales tiene y cuántos llevan textura.
    """
    writer = GlbWriter(f"Darkstractor {__version__}")
    title = PurePosixPath(scene.name).stem
    root = writer.add_node({"name": title})

    joint_nodes: dict[str, int] = {}
    created: list[int] = []
    for joint in joints:
        item: dict[str, object] = {
            "name": joint.name,
            "translation": _vector(joint.translation, scale),
            "rotation": _quaternion(joint.rotation),
        }
        if joint.scale != (1.0, 1.0, 1.0):
            # La escala es la misma en los tres ejes: solo puede ser el espejo.
            item["scale"] = list(joint.scale)
        created.append(writer.add_node(item, root if joint.parent < 0 else created[joint.parent]))
        joint_nodes.setdefault(joint.name, created[-1])

    placed = _object_nodes(writer, scene, joint_nodes, root, scale)
    skins: list[_Skin] = []
    skinned: list[tuple[dict, _Skin]] = []
    materials = _Materials(writer, textures, max_side, cancel, progress)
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

    indices_of = {id(skin): _write_skin(writer, skin, joints, joint_nodes, root, scale) for skin in skins}
    for node, skin in skinned:
        node["skin"] = indices_of[id(skin)]
    return writer, len(materials), materials.textured


def _object_nodes(
    writer: GlbWriter, scene: Scene, joint_nodes: dict[str, int], root: int, scale: float
) -> dict[str, int]:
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
                    "translation": _vector(node.position, scale),
                    "rotation": _quaternion(node_quaternion(node)),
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
    """El esqueleto de una escena: el del propio ``.o3d`` si sirve, o el que se encuentre."""
    bones = scene_bones(scene)
    if not bones:
        return None
    if scene.nodes:
        own = Rig(PurePosixPath(scene.name).stem, str(entry.metadata["obp_outer_name"]), scene.nodes)
        if own.covers(bones):
            return own
    return find_rig(entry, bones, archives, cancel=cancel)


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
    cancel: Event | None = None,
    progress: Progress | None = None,
) -> GlbResult | None:
    """Escribe el GLB de un ``.2`` o un ``.o3d``; ``None`` si ya existe y se salta.

    ``scale`` multiplica las unidades del juego y ``max_side`` es el lado
    máximo de sus texturas, en píxeles.
    """
    destination = destination_for(output, glb_name(entry), policy)
    if destination is None:
        return None
    scene = load_scene(entry, cancel=cancel)
    rig = scene_rig(scene, entry, archives, cancel=cancel)
    joints = build_skeleton(scene_bones(scene), rig)
    textures = find_textures(scene, entry, list(archives), normals=True, cancel=cancel)
    if progress:
        progress(_LOADED)
    writer, materials, textured = build_glb(
        scene, joints, textures, scale=scale, max_side=max_side, cancel=cancel, progress=progress
    )
    ensure_free_space(output, writer.binary_size)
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
    return GlbResult(destination, scene, rig, len(joints), materials, textured)


def export_glbs(
    entries: Sequence[Entry],
    archives: Sequence[Archive],
    output: Path,
    *,
    policy: str = "rename",
    scale: float = 1.0,
    max_side: int = TEXTURE_MAX_SIDE,
    cancel: Event | None = None,
    progress: Callable[[int, float], None] | None = None,
    log: Log | None = None,
) -> GlbBatch:
    """Exporta varios modelos; el que falla se anota y no detiene a los demás.

    ``progress`` recibe la posición del modelo en curso y cuánto lleva hecho.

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
        _log_result(name, result, log)
    return batch


def _log_result(name: str, result: GlbResult, log: Log) -> None:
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
