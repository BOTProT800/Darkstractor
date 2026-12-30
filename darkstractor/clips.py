# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Qué animaciones valen para un modelo, y dónde están.

Ningún archivo dice de quién es un clip: se deduce de sus pistas. No basta con
que nombren huesos del modelo, porque los nombres se repiten: ``Node Motion`` y
los enganches de efectos están en casi todos los personajes, y varias familias
de esqueletos se llaman igual por dentro y miden distinto. Con el clip de otra,
el modelo saldría estirado.

Lo que delata a un clip es que repite las medidas de su esqueleto. Cada pista
trae la posición del nodo respecto a su padre, y en 8 de cada 10 está quieta:
es la longitud del hueso. Si la mitad de las que se pueden comparar coincide,
el clip es de ese esqueleto. Medido sobre los 6 865 clips y los esqueletos de
los modelos con huesos, casi siempre coinciden más del 60 % o menos del 30 %;
así se separan hasta los del Absolom pequeño y los del grande, que tienen los
mismos huesos.

Hay clips que no dan para tanto: los aditivos no guardan longitudes, y los de
una puerta mueven dos o tres nodos. Esos valen si la mitad de sus pistas tiene
nodo en el esqueleto y están en un paquete del modelo, o en uno del que ya vale
otro. En los paquetes del modelo se admite además que las longitudes difieran
un 10 %, porque algunos clips mueven los huesos un poco de su sitio.

Cuando Death abre un cofre, un solo clip lleva sus 125 pistas y las seis del
cofre: casi ninguna es del cofre, pero están todas las suyas. Por eso en los
paquetes del modelo basta con que el clip nombre la mitad de los nodos que lo
mueven, siempre que alguno del paquete los mueva de verdad: la base de un
puente también sale en los clips que lo bajan, y nunca hace nada.

Los clips suelen estar en ``X_common`` cuando el modelo está en ``X``, pero las
escenas entre dos personajes están en el paquete de cualquiera de los dos, así
que se mira toda la instalación: 292 de sus paquetes tienen clips. Leerlos
lleva unos ocho segundos la primera vez y después se guardan. Los del modelo
van delante, para que salgan enseguida.
"""

from __future__ import annotations

import math
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Container, Iterable, Iterator, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from threading import Event

from .errors import CancelledError, FormatError
from .formats.anm import ADDITIVE, Animation, Outline, Target, parse_anm, read_outline
from .formats.deathinitive_obp import parse_deathinitive_obp
from .formats.object3d import MOTION_NODE, Vector, ancestry
from .i18n import t
from .models import Archive, Entry
from .rigs import Rig
from .service import ANIMATION_TYPE, MEMORY_READ_LIMIT, read_obp_members

#: Hash de la pista que casi todos los clips traen para la escena entera. No
#: está en ningún ``.o3d`` y nunca se mueve: se puede saltar sin perder nada.
SCENE_ROOT = 0x497E56F86D2968EB
#: Pistas que no dicen de quién es un clip: esa y la de `MOTION_NODE`, citado
#: por su hash o por su nombre, que está en casi todos los esqueletos.
_ANYONE = frozenset({SCENE_ROOT, 0x783F4A489AB58AD8, MOTION_NODE})

#: Lo que acaba el nombre de un paquete que comparten varias variantes.
_SHARED = "_common"
#: Longitudes que hacen falta para juzgar un clip por ellas.
_ENOUGH = 4
#: Un hueso más corto que esto, en unidades del juego, no dice nada.
_SHORT = 0.5
#: Cuánto pueden diferir dos longitudes iguales: el redondeo del ``.anm``.
_EXACT = 0.25
#: Y cuánto en los paquetes del modelo, como parte de la longitud.
_SIMILAR = 0.1

#: Lo que ocupa cada clave en un GLB, y lo que ocupa describir cada pista.
_KEY_BYTES = 17
_TRACK_BYTES = 330

#: Paquetes que se leen a la vez: descomprimir deja trabajar a otros hilos.
_READERS = 4


@dataclass(slots=True, eq=False)
class Clip:
    #: El paquete donde está, y su posición en él.
    package: Entry
    index: int
    name: str
    outline: Outline

    @property
    def folder(self) -> str:
        """Nombre del paquete, sin la carpeta en que está."""
        return PurePosixPath(self.package.name.rstrip(".")).name

    @property
    def additive(self) -> bool:
        return bool(self.outline.flags & ADDITIVE)

    @property
    def seconds(self) -> float:
        return (self.outline.frame_count - 1) / self.outline.fps

    def key_count(self, targets: Container[Target]) -> int:
        """Las claves que hay que leer del clip para animar esos nodos."""
        return sum(keys for target, keys in zip(self.outline.targets, self.outline.keys) if target in targets)

    def glb_size(self, targets: Container[Target]) -> int:
        """Lo que ocupará en un GLB con esos nodos, con un error de un 15 %."""
        tracks = sum(target in targets for target in self.outline.targets)
        return _KEY_BYTES * self.key_count(targets) + _TRACK_BYTES * tracks


@dataclass(slots=True)
class Puppet:
    """Lo que hay que saber de un modelo para animarlo."""

    rig: Rig
    #: Los nodos que mueven algo suyo: los huesos y los que colocan piezas, con
    #: todos los que tienen encima.
    moving: frozenset[str]
    #: Los nodos que saldrán en su GLB, citados como los citan los clips.
    exported: frozenset[Target]
    #: Los paquetes del modelo y de su esqueleto.
    packages: tuple[str, ...]


def make_puppet(rig: Rig, names: Container[str], package: str, *, skeleton: Iterable[str] = ()) -> Puppet:
    """El modelo de ``package`` cuyas piezas cuelgan de esos nodos de ``rig``.

    ``skeleton`` son los demás nodos que se exportan con él.
    """
    moving = frozenset(rig.nodes[position].name for position in ancestry(rig.nodes, names))
    exported = {MOTION_NODE, *moving, *skeleton}
    targets = {target for node in rig.nodes if node.name in exported for target in (node.name, node.name_hash)}
    return Puppet(rig, moving, frozenset(targets - {None}), (package, rig.package))


def _family(package: str) -> str:
    """``media/characters/skeleton_common.`` → ``skeleton``."""
    return PurePosixPath(package.rstrip(".")).name.casefold().removesuffix(_SHARED)


class _Judge:
    """Decide qué clips valen para un modelo."""

    def __init__(self, puppet: Puppet) -> None:
        self._packages = frozenset(puppet.packages)
        self._families = [_family(package) for package in puppet.packages]
        #: Dónde está cada nodo respecto a su padre, y los que mueven algo.
        self._places: dict[Target, Vector] = {}
        moving: set[Target | None] = set()
        for node in puppet.rig.nodes:
            targets = {node.name, node.name_hash} - {None}
            if node.name in puppet.moving:
                moving |= targets
            if _ANYONE.isdisjoint(targets):
                self._places.update(dict.fromkeys(targets, node.position))
        self._moving = frozenset(moving)
        #: Los que mueven algo y además dicen de quién es un clip.
        self._telling = self._moving - _ANYONE
        self._needed = len(puppet.moving - _ANYONE)

    def near(self, package: str) -> bool:
        """Si el paquete es del modelo, o el que comparte con sus variantes."""
        if package in self._packages:
            return True
        shared = package.rstrip(".").casefold().endswith(_SHARED)
        return shared and any(own.startswith(_family(package)) for own in self._families)

    def select(self, package: str, clips: Sequence[Clip]) -> list[Clip]:
        """Los que valen de todos los clips de un paquete, que se juzgan juntos."""
        near = self.near(package)
        shared = near and any(self._moves(clip.outline) for clip in clips)
        verdicts = [self._fits(clip.outline, near, shared) for clip in clips]
        doubt = near or True in verdicts
        return [clip for clip, verdict in zip(clips, verdicts) if (doubt if verdict is None else verdict)]

    def _moves(self, outline: Outline) -> bool:
        """Si el clip hace algo con el modelo, además de decir dónde está."""
        return any(moves and target in self._telling for target, moves in zip(outline.targets, outline.moves))

    def _fits(self, outline: Outline, near: bool, shared: bool) -> bool | None:
        """``None`` si con el clip solo no se puede saber.

        Con ``shared`` vale también el que lleva a la vez a otro personaje.
        """
        if self._moving.isdisjoint(outline.targets):
            return False
        known = lengths = same = similar = 0
        fixed = outline.places
        for number, target in enumerate(outline.targets):
            place = self._places.get(target)
            if place is None:
                continue
            known += 1
            own = fixed[3 * number : 3 * number + 3]
            length = max(math.hypot(*place), math.hypot(*own))
            # Si la pista se mueve, no hay longitud que comparar.
            if math.isnan(own[0]) or length < _SHORT:
                continue
            gap = math.dist(place, own)
            lengths += 1
            same += gap <= _EXACT
            similar += gap <= max(_EXACT, _SIMILAR * length)
        half = 2 * known >= sum(target not in _ANYONE for target in outline.targets)
        if shared and not half:
            half = 2 * len(self._telling.intersection(outline.targets)) >= self._needed
        if not outline.flags & ADDITIVE:
            if lengths >= _ENOUGH and 2 * same >= lengths:
                return True
            if half and lengths >= _ENOUGH:
                return near and 2 * similar >= lengths
        return None if half else False


_lock = threading.Lock()
_known: dict[tuple[str, int], list[Clip]] = {}
#: Los clips de un personaje mueven los mismos nodos: la lista se comparte.
_targets: dict[tuple[Target, ...], tuple[Target, ...]] = {}


def package_clips(package: Entry, *, cancel: Event | None = None) -> list[Clip]:
    """Los clips de un paquete, por su nombre: se leen la primera vez y se guardan."""
    key = (str(package.source), package.offset)
    with _lock:
        if key in _known:
            return _known[key]
    found: list[Clip] = []
    try:
        table = parse_deathinitive_obp(package.source, base=package.offset, size=package.size)
        indices = [
            index
            for index, member in enumerate(table.members)
            if member.type_id == ANIMATION_TYPE and member.size <= MEMORY_READ_LIMIT
        ]
        contents = {}
        if indices:
            contents = read_obp_members(package.source, package.offset, package.size, table, indices, cancel=cancel)
    except FormatError:
        contents = {}
    for index, data in contents.items():
        try:
            outline = read_outline(data)
        except FormatError:
            continue
        outline.targets = _targets.setdefault(outline.targets, outline.targets)
        # Hay paquetes sin nombres, pero el clip guarda el suyo.
        name = outline.name or PurePosixPath(table.members[index].name.replace("\\", "/")).stem
        found.append(Clip(package, index, name, outline))
    found.sort(key=lambda clip: clip.name.casefold())
    with _lock:
        return _known.setdefault(key, found)


def _read_ahead(packages: Sequence[Entry], cancel: Event | None) -> Iterator[list[Clip]]:
    """Los clips de cada paquete, en su orden, leyendo varios a la vez.

    Es lo que hace un ``ThreadPoolExecutor``, pero ``concurrent.futures`` mete en
    el ejecutable ``multiprocessing`` y, con él, bibliotecas de red que aquí no
    se usan.
    """
    ready = threading.Condition()
    done: dict[int, list[Clip] | Exception] = {}
    waiting = iter(range(len(packages)))
    stopped = threading.Event()

    def work() -> None:
        while not stopped.is_set():
            with ready:
                position = next(waiting, None)
            if position is None:
                return
            found: list[Clip] | Exception
            try:
                found = package_clips(packages[position], cancel=cancel)
            except Exception as error:
                found = error
            with ready:
                done[position] = found
                ready.notify_all()

    for _ in range(min(_READERS, len(packages))):
        threading.Thread(target=work, daemon=True).start()
    try:
        for position in range(len(packages)):
            with ready:
                ready.wait_for(lambda: position in done)
                found = done.pop(position)
            if isinstance(found, Exception):
                raise found
            yield found
    finally:
        stopped.set()


def find_clips(
    puppet: Puppet, archives: Sequence[Archive], *, cancel: Event | None = None
) -> Iterator[list[Clip]]:
    """Los clips que valen para un modelo, paquete a paquete, los suyos primero."""
    judge = _Judge(puppet)
    packages = [entry for archive in archives for entry in archive.entries if entry.kind == "upak-segment"]
    packages.sort(key=lambda package: not judge.near(package.name))
    for package, clips in zip(packages, _read_ahead(packages, cancel)):
        if cancel and cancel.is_set():
            raise CancelledError(t("error.read_cancelled"))
        fitting = judge.select(package.name, clips)
        if fitting:
            yield fitting


#: Elige los clips con los que se exporta cada modelo.
Chooser = Callable[[Puppet], Sequence[Clip]]


def choose_among(clips: Sequence[Clip]) -> Chooser:
    """De esos clips, los que valgan para cada modelo."""

    def choose(puppet: Puppet) -> list[Clip]:
        judge = _Judge(puppet)
        packages = {(clip.package.source, clip.package.offset): clip.package for clip in clips}
        fitting: set[Clip] = set()
        for package in packages.values():
            fitting.update(judge.select(package.name, package_clips(package)))
        return [clip for clip in clips if clip in fitting]

    return choose


def choose_named(patterns: Iterable[str], archives: Sequence[Archive], *, cancel: Event | None = None) -> Chooser:
    """Los que valgan para cada modelo y se llamen así, con ``*`` y ``?`` como comodines."""
    wanted = [pattern.casefold() for pattern in patterns]

    def choose(puppet: Puppet) -> list[Clip]:
        return [
            clip
            for clips in find_clips(puppet, archives, cancel=cancel)
            for clip in clips
            if any(fnmatchcase(clip.name.casefold(), pattern) for pattern in wanted)
        ]

    return choose


def unique_names(clips: Sequence[Clip]) -> list[str]:
    """Un nombre distinto para cada clip: a los repetidos se les añade su paquete."""
    repeated = Counter(clip.name for clip in clips)
    used: Counter[str] = Counter()
    found = []
    for clip in clips:
        name = clip.name if repeated[clip.name] == 1 else f"{clip.name} ({clip.folder})"
        used[name] += 1
        found.append(name if used[name] == 1 else f"{name} {used[name]}")
    return found


def load_clips(
    clips: Sequence[Clip], targets: Container[Target], *, cancel: Event | None = None
) -> Iterator[tuple[int, Animation]]:
    """Lee esos clips, con las pistas de esos nodos; de cada uno da su posición en ``clips``.

    Va paquete a paquete, para descomprimir cada uno una sola vez.
    """
    groups: dict[tuple[str, int], list[int]] = defaultdict(list)
    for position, clip in enumerate(clips):
        groups[(str(clip.package.source), clip.package.offset)].append(position)
    for positions in groups.values():
        package = clips[positions[0]].package
        table = parse_deathinitive_obp(package.source, base=package.offset, size=package.size)
        indices = [clips[position].index for position in positions]
        contents = read_obp_members(package.source, package.offset, package.size, table, indices, cancel=cancel)
        for position in positions:
            if cancel and cancel.is_set():
                raise CancelledError(t("error.read_cancelled"))
            yield position, parse_anm(contents[clips[position].index], targets)
