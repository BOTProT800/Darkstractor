# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""El esqueleto de cada modelo: dónde está y en qué postura se exporta.

Un ``.2`` trae los huesos que mueven sus vértices, cada uno con su postura de
bind, pero no de quién cuelga cada hueso. Esa jerarquía está en el árbol
``Skeleton`` de algún ``.o3d``, y ningún archivo dice de cuál. Se busca por los
nombres: vale el que tenga todos los huesos del modelo, primero en su propio
paquete y, si no, en los de ``characters/``. Medido sobre los 738 modelos con
huesos de la instalación, así aparece el de 737: los personajes lo tienen en su
paquete o en el que comparten sus variantes (``skeleton_common``), y las armas y
armaduras de ``items/`` usan el de Death.

En 542 de ellos la postura del ``.o3d`` es la de bind del ``.2``. En los demás
algún hueso difiere, y en 133, casi todos armas, no coincide ninguno: el arma
está modelada en el origen y el hueso, en la mano de Death. Al exportar manda
siempre el ``.2``, para que el modelo en reposo salga como está modelado.

Un clip dice dónde está cada nodo respecto a su padre, así que para animar un
modelo hacen falta también los nodos de los que cuelga. Los tiene siempre que
sale entera su rama; en esos 133 se añaden al llevar clips, y solo ellos: de la
raíz al arma hay entre 7 y 19 nodos, y en la rama entera de Death, 164.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from threading import Event

from .errors import FormatError
from .formats.bod import read_bod
from .formats.deathinitive_obp import parse_deathinitive_obp
from .formats.model import Bone
from .formats.object3d import (
    IDENTITY,
    Matrix,
    Node,
    Quaternion,
    Vector,
    ancestry,
    decompose,
    invert,
    multiply,
    node_matrix,
    node_quaternion,
    node_transforms,
    skeleton_nodes,
    visuals,
)
from .i18n import t
from .models import Archive, Entry
from .service import MEMORY_READ_LIMIT, OBJECT_TYPE, read_obp_members

#: Paquetes donde se busca un esqueleto que no está en el del modelo.
SHARED_FOLDER = "/characters/"

#: El nodo en el que los clips guardan lo que avanza el personaje. Casi siempre
#: está suelto, sin nada colgado, y el juego lo lee aparte.
MOTION_NODE = "Node Motion"

#: Cuánto pueden separarse la postura de un ``.o3d`` y la de bind de un ``.2``
#: para darlas por iguales: unidades del juego (Death mide unas 64) y, en el
#: giro, diferencia por elemento de la matriz.
BIND_DISTANCE = 0.1
BIND_ROTATION = 0.01


@dataclass(slots=True)
class Rig:
    #: Nombre del ``.o3d``, sin extensión.
    name: str
    #: Nombre del paquete en que está.
    package: str
    nodes: list[Node]
    #: Los ``.2`` que dibuja ese ``.o3d``, en minúsculas.
    meshes: frozenset[str] = frozenset()
    #: Nombres de sus nodos.
    names: frozenset[str] = field(init=False)
    _transforms: dict[str, Matrix] | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.names = frozenset(node.name for node in self.nodes)

    @property
    def transforms(self) -> dict[str, Matrix]:
        if self._transforms is None:
            self._transforms = node_transforms(self.nodes)
        return self._transforms

    def covers(self, bones: Iterable[Bone]) -> bool:
        return all(bone.name in self.names for bone in bones)

    def misplaced(self, bones: Iterable[Bone]) -> set[str]:
        """Los huesos cuya postura de bind no es la que tienen en este esqueleto."""
        found = set()
        for bone in bones:
            # Si son la misma, una deshace la otra y queda la identidad.
            product = multiply(self.transforms[bone.name], bind_inverse(bone))
            for row, expected in zip(product[:3], IDENTITY):
                if abs(row[3]) > BIND_DISTANCE or any(
                    abs(row[column] - expected[column]) > BIND_ROTATION for column in range(3)
                ):
                    found.add(bone.name)
                    break
        return found


@dataclass(frozen=True, slots=True)
class Joint:
    """Un nodo del esqueleto que se exporta, en los ejes del juego."""

    name: str
    #: Posición del padre en la lista; -1 en las raíces.
    parent: int
    translation: Vector
    rotation: Quaternion
    scale: Vector
    #: Su transformación en el espacio del modelo.
    world: Matrix


def bind_inverse(bone: Bone) -> Matrix:
    """La inversa de bind del ``.2``, que va por columnas, como `Matrix`."""
    values = bone.inverse_bind
    return (*(tuple(values[4 * column + row] for column in range(4)) for row in range(3)), IDENTITY[3])


def _bind(bone: Bone) -> Matrix:
    try:
        return invert(bind_inverse(bone))
    except ZeroDivisionError as error:
        raise FormatError(t("error.model_bind", name=bone.name)) from error


def _joint(name: str, parent: int, local: Matrix, world: Matrix) -> Joint:
    return Joint(name, parent, *decompose(local), world)


def build_skeleton(bones: Sequence[Bone], rig: Rig | None, *, animated: bool = False) -> list[Joint]:
    """El esqueleto de un modelo, cada nodo detrás de su padre.

    Sin ``rig`` salen los huesos sueltos en su postura de bind. Si coincide la
    postura de alguno, sale entera cada rama del ``rig`` que tenga huesos del
    modelo, para que las piezas de un mismo personaje compartan esqueleto; los
    huesos que difieren se ponen en su postura de bind y arrastran a lo que
    cuelga de ellos. Si no coincide ninguno, solo salen los huesos del modelo,
    colgados unos de otros como en el ``rig``.

    Con ``animated`` salen además los nodos que piden los clips: `MOTION_NODE`
    y, si no coincidía ninguna postura, aquellos de los que cuelgan los huesos.
    """
    binds = {bone.name: _bind(bone) for bone in bones}
    if rig is None:
        return [_joint(name, -1, world, world) for name, world in binds.items()]
    misplaced = rig.misplaced(bones)
    joints: list[Joint] = []
    #: Para cada nodo del rig, el que hace de él al exportar; -1 si ninguno.
    exported: list[int] = []

    apart = len(misplaced) == len(binds)
    if apart and not animated:
        for node in rig.nodes:
            parent = exported[node.parent] if node.parent >= 0 else -1
            if node.name in binds:
                world = binds[node.name]
                local = world if parent < 0 else multiply(invert(joints[parent].world), world)
                joints.append(_joint(node.name, parent, local, world))
                parent = len(joints) - 1
            exported.append(parent)
        return joints

    if apart:
        wanted = ancestry(rig.nodes, binds)
    else:
        roots: list[int] = []
        for position, node in enumerate(rig.nodes):
            roots.append(position if node.parent < 0 else roots[node.parent])
        branches = {root for root, node in zip(roots, rig.nodes) if node.name in binds}
        wanted = {position for position, root in enumerate(roots) if root in branches}
    if animated:
        wanted |= ancestry(rig.nodes, (MOTION_NODE,))
    #: Nodos que ya no están donde dice el rig.
    moved: set[int] = set()
    for position, node in enumerate(rig.nodes):
        if position not in wanted:
            exported.append(-1)
            continue
        parent = exported[node.parent] if node.parent >= 0 else -1
        above = joints[parent].world if parent >= 0 else IDENTITY
        if node.name in misplaced or (parent in moved and node.name in binds):
            world = binds[node.name]
            joints.append(_joint(node.name, parent, multiply(invert(above), world), world))
            moved.add(len(joints) - 1)
        else:
            world = multiply(above, node_matrix(node))
            joints.append(Joint(node.name, parent, node.position, node_quaternion(node), (1.0, 1.0, 1.0), world))
            if parent in moved:
                moved.add(len(joints) - 1)
        exported.append(len(joints) - 1)
    return joints


def _package_rigs(
    source: Path, base: int, size: int, package: str, *, cancel: Event | None = None
) -> list[Rig]:
    """Los esqueletos de los ``.o3d`` de un paquete; los ilegibles se saltan."""
    try:
        table = parse_deathinitive_obp(source, base=base, size=size)
        indices = [
            index
            for index, member in enumerate(table.members)
            if member.type_id == OBJECT_TYPE and member.size <= MEMORY_READ_LIMIT
        ]
        contents = read_obp_members(source, base, size, table, indices, cancel=cancel)
    except FormatError:
        return []
    found = []
    for index, data in contents.items():
        try:
            document = read_bod(data)
        except FormatError:
            continue
        nodes = skeleton_nodes(document.root, document.hashes)
        if nodes:
            name = PurePosixPath(table.members[index].name.replace("\\", "/")).name
            meshes = frozenset(visual.mesh_name.casefold() for visual in visuals(document.root))
            found.append(Rig(_stem(name, ".o3d"), package, nodes, meshes))
    return found


def _stem(name: str, extension: str) -> str:
    return name[: -len(extension)] if name.casefold().endswith(extension) else name


_shared_lock = threading.Lock()
_shared: tuple[tuple[str, ...], list[Rig]] | None = None


def shared_rigs(archives: Sequence[Archive], *, cancel: Event | None = None) -> list[Rig]:
    """Los esqueletos de ``characters/``: se leen la primera vez y se guardan.

    Son unos 350 y leerlos lleva un par de segundos.
    """
    global _shared
    key = tuple(str(archive.path) for archive in archives)
    with _shared_lock:
        if _shared is None or _shared[0] != key:
            found: list[Rig] = []
            for archive in archives:
                for segment in archive.entries:
                    if segment.kind == "upak-segment" and SHARED_FOLDER in segment.name.casefold():
                        found.extend(
                            _package_rigs(
                                segment.source, segment.offset, segment.size, segment.name, cancel=cancel
                            )
                        )
            _shared = (key, found)
        return _shared[1]


def _package_name(package: str) -> str:
    return PurePosixPath(package.rstrip(".")).name.casefold()


def choose_rig(rigs: Iterable[Rig], bones: Sequence[Bone], *, model: str, package: str) -> Rig | None:
    """El mejor esqueleto de los que tienen todos los huesos, o ``None``.

    Cuenta primero en cuántos huesos coincide la postura. A igualdad gana el
    ``.o3d`` que dibuja ese modelo, el del mismo paquete, el de un paquete
    compartido (``…_common``), el de nombre más parecido y el más completo.
    """
    model = _stem(model, ".2").casefold()

    def rank(rig: Rig) -> tuple:
        own = rig.package == package
        return (
            len(rig.misplaced(bones)),
            not (own and model in rig.meshes),
            not own,
            not _package_name(rig.package).endswith("_common"),
            -len(os.path.commonprefix((model, rig.name.casefold()))),
            -len(rig.nodes),
            rig.name.casefold(),
        )

    return min((rig for rig in rigs if rig.covers(bones)), key=rank, default=None)


def find_rig(
    entry: Entry, bones: Sequence[Bone], archives: Sequence[Archive], *, cancel: Event | None = None
) -> Rig | None:
    """Busca el esqueleto de un ``.2`` o de un ``.o3d`` que no trae el suyo."""
    if not bones:
        return None
    package = str(entry.metadata["obp_outer_name"])
    rigs = _package_rigs(
        entry.source, int(entry.metadata["obp_base"]), int(entry.metadata["obp_size"]), package, cancel=cancel
    )
    shared = [rig for rig in shared_rigs(archives, cancel=cancel) if rig.package != package]
    name = PurePosixPath(entry.name).name
    return choose_rig([*rigs, *shared], bones, model=_stem(name, ".o3d"), package=package)
