# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Lo que el visor 3D dibuja: piezas ya leídas y colocadas.

Todo se prepara fuera del hilo de la interfaz: leer los miembros del paquete,
analizar los ``.2`` y los ``.o3d`` y calcular las cajas, que en Python puro
lleva su tiempo con cientos de miles de vértices. El visor solo tiene que
enviar los búferes a OpenGL.

Un ``.2`` suelto se dibuja tal cual, en el espacio en que lo guarda el
archivo. Un ``.o3d`` se monta como lo hace el juego: cada visual toma una
submalla de un ``.2`` del mismo paquete y, si es estática, la coloca con la
transformación de su nodo (ver `formats/object3d.py`).

En 199 objetos ese nodo no es suyo sino de otro esqueleto, y aquí la pieza se
queda en el origen: la hoja de una guadaña cuelga de un hueso de Death, y los
constructos son hasta 280 piezas sueltas sin un solo nodo. `Scene.hooks` dice
qué nodos faltan y `export_glb.place_parts` lleva las piezas a su sitio, en
todos menos en 15 cuyo nodo no está en ningún archivo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from threading import Event

from .errors import DarkstractorError
from .formats.bod import read_bod
from .formats.deathinitive_obp import parse_deathinitive_obp
from .formats.model import Bone, Model, Submesh, parse_model
from .formats.object3d import (
    IDENTITY,
    MOTION_NODE,
    Matrix,
    Node,
    column_major,
    lower_detail,
    node_transforms,
    skeleton_nodes,
    transform_point,
    visuals,
)
from .i18n import t
from .models import Entry
from .service import MEMORY_READ_LIMIT, MODEL_TYPE, human_size, read_member_bytes, read_obp_members


@dataclass(slots=True)
class ScenePart:
    #: Nombre que se enseña: material, y en los objetos también la malla.
    label: str
    submesh: Submesh
    #: Matriz para ``glMultMatrixf`` (16 valores por columnas), o ``None``.
    transform: tuple[float, ...] | None
    #: Caja ya transformada: (mín x, y, z, máx x, y, z), o ``None`` si vacía.
    bounds: tuple[float, ...] | None
    #: Nombre con el que se exporta: el de su `.2` y su número de submalla.
    name: str = ""
    #: Los huesos de la paleta de la submalla, en el orden de sus índices.
    bones: list[Bone] = field(default_factory=list)
    #: Nodo que coloca la pieza, si es estática. Puede no ser del objeto.
    node: str | None = None

    @property
    def materials(self) -> list[str]:
        return [item.name for item in self.submesh.materials]

    def place(self, matrix: Matrix) -> None:
        """La lleva de donde la guarda el ``.2`` a donde diga ``matrix``."""
        self.transform = None if matrix is IDENTITY else column_major(matrix)
        self.bounds = _moved_bounds(self.submesh.bounds(), matrix)


@dataclass(slots=True)
class Scene:
    name: str
    parts: list[ScenePart]
    #: Mallas que pide un `.o3d` y no están en su paquete.
    missing: list[str] = field(default_factory=list)
    #: Árbol de nodos del `.o3d`; vacío en un `.2` suelto.
    nodes: list[Node] = field(default_factory=list)
    #: Los `.2`, por su nombre en minúsculas, que el `.o3d` dibuja enteros:
    #: todas sus submallas, sin contar las de menos detalle ni las vacías.
    whole: frozenset[str] = frozenset()

    @property
    def hooks(self) -> frozenset[str]:
        """Los nodos de los que cuelgan sus piezas estáticas y que el objeto no tiene.

        No cuenta `MOTION_NODE`, que no dice de qué esqueleto es.
        """
        own = {MOTION_NODE, *(node.name for node in self.nodes)}
        return frozenset(part.node for part in self.parts if part.node and part.node not in own)

    @property
    def vertex_count(self) -> int:
        return sum(part.submesh.vertex_count for part in self.parts)

    @property
    def triangle_count(self) -> int:
        return sum(part.submesh.triangle_count for part in self.parts)


def _moved_bounds(bounds: tuple[float, ...] | None, matrix: Matrix) -> tuple[float, ...] | None:
    if bounds is None or matrix is IDENTITY:
        return bounds
    corners = [
        transform_point(matrix, (x, y, z))
        for x in (bounds[0], bounds[3])
        for y in (bounds[1], bounds[4])
        for z in (bounds[2], bounds[5])
    ]
    return (
        *(min(corner[axis] for corner in corners) for axis in range(3)),
        *(max(corner[axis] for corner in corners) for axis in range(3)),
    )


def _label(submesh: Submesh, prefix: str = "") -> str:
    names = ", ".join(dict.fromkeys(item.name for item in submesh.materials)) or "—"
    return f"{prefix}{names}"


def _part_name(mesh: str, number: int) -> str:
    return f"{mesh}_{number:02d}"


def _palette(model: Model, submesh: Submesh) -> list[Bone]:
    return [model.bones[position] for position in submesh.bones]


def scene_from_model(name: str, model: Model) -> Scene:
    mesh = name[:-2] if name.casefold().endswith(".2") else name
    return Scene(
        name,
        [
            ScenePart(
                _label(submesh), submesh, None, submesh.bounds(),
                name=_part_name(mesh, number), bones=_palette(model, submesh),
            )
            for number, submesh in enumerate(model.submeshes)
        ],
    )


def load_scene(entry: Entry, *, cancel: Event | None = None) -> Scene:
    """Lee un `.2` o un `.o3d` de un paquete y lo deja listo para dibujar."""
    name = PurePosixPath(entry.name).name
    if entry.kind == "obp-model":
        return scene_from_model(name, parse_model(read_member_bytes(entry, cancel=cancel)))
    if entry.kind != "obp-o3d":
        raise DarkstractorError(t("dialog.not_viewable"))

    document = read_bod(read_member_bytes(entry, cancel=cancel))
    wanted = visuals(document.root)
    base = int(entry.metadata["obp_base"])
    segment_size = int(entry.metadata["obp_size"])
    archive = parse_deathinitive_obp(entry.source, base=base, size=segment_size)
    by_name: dict[str, int] = {}
    for index, member in enumerate(archive.members):
        if member.type_id == MODEL_TYPE:
            key = PurePosixPath(member.name.replace("\\", "/")).name.casefold().removesuffix(".2")
            by_name.setdefault(key, index)
    needed = {by_name[key] for key in {visual.mesh_name.casefold() for visual in wanted} if key in by_name}
    for index in needed:
        if archive.members[index].size > MEMORY_READ_LIMIT:
            raise DarkstractorError(
                t("error.too_large", name=archive.members[index].name, size=human_size(archive.members[index].size))
            )
    contents = read_obp_members(entry.source, base, segment_size, archive, needed, cancel=cancel)
    models = {index: parse_model(data) for index, data in contents.items()}
    nodes = skeleton_nodes(document.root, document.hashes)
    transforms = node_transforms(nodes)

    parts: list[ScenePart] = []
    missing: list[str] = []
    for visual in wanted:
        index = by_name.get(visual.mesh_name.casefold())
        if index is None or not 0 <= visual.mesh_id < len(models[index].submeshes):
            missing.append(f"{visual.mesh_name} #{visual.mesh_id}")
            continue
        submesh = models[index].submeshes[visual.mesh_id]
        part = ScenePart(
            _label(submesh, f"{visual.mesh_name} #{visual.mesh_id}: "),
            submesh,
            None,
            None,
            name=_part_name(visual.mesh_name, visual.mesh_id),
            bones=_palette(models[index], submesh),
            node=visual.ref_node if not submesh.skinned else None,
        )
        part.place(transforms.get(part.node, IDENTITY))
        parts.append(part)
    if not parts:
        raise DarkstractorError(t("error.object_without_meshes", name=name, count=len(missing)))
    drawn = {(visual.mesh_name.casefold(), visual.mesh_id) for visual in wanted} | lower_detail(document.root)
    whole = frozenset(
        key
        for key, index in by_name.items()
        if index in models
        and all((key, number) in drawn or not part.vertex_count for number, part in enumerate(models[index].submeshes))
    )
    return Scene(name, parts, missing, nodes, whole)
