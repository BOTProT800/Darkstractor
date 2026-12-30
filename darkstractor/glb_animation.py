# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Las animaciones de un GLB: cada clip del juego, con los ejes y tiempos de glTF.

Se escriben las claves del ``.anm`` tal como vienen, sin rehacer ninguna: glTF
interpola las posiciones en línea recta y los giros por el arco más corto, que
es lo que hace el juego. Solo cambian estas cosas:

- El tiempo va en segundos: el fotograma entre los que hay por segundo.
- Lo que un clip trae de más allá de su final se corta, y si ninguna curva
  llega hasta él, se alarga una para que el clip dure lo que debe.
- Una curva que no cambia se queda en una clave. Son la mayoría de las de
  posición, y casi todas las trae el juego repetidas al principio y al final.
- Un cuaternión y su contrario son el mismo giro, pero hay programas que
  interpolan cada número por su cuenta: se elige siempre el que está más cerca
  de la clave anterior.
- Si un clip mueve dos veces el mismo nodo, cuenta la última pista: glTF no
  admite dos. De 284 repetidas solo 5 difieren de la primera, y la que mueve
  algo de verdad (un brasero de ``zone01_town_props``) va la segunda.

**Lo que un clip no dice.** glTF deja en su postura de reposo lo que una
animación no menciona. Aquí esa postura es la del ``.2`` y lo que el clip da
por supuesto es la del ``.o3d``, que no siempre coinciden (ver `rigs.py`). Por
eso todos los clips de un GLB llevan los mismos nodos: los que mueve cualquiera
de ellos y los que en reposo están en otro sitio, y al que no los menciona se
le pone el valor del ``.o3d``. Así, además, al cambiar de clip en un programa
no queda nada colocado por el anterior.

**Lo que avanza el personaje** está en la pista de ``Node Motion``, que se
exporta como un hueso suelto más: el resto del cuerpo se mueve en el sitio,
como lo guarda el juego.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .formats.anm import Animation, Curve, Outline, Target, Track, compose
from .formats.glb import AXES, F32, GlbWriter, interleave
from .formats.object3d import Quaternion, Vector

_UNIT: Vector = (1.0, 1.0, 1.0)


@dataclass(frozen=True, slots=True)
class MovingNode:
    """Un nodo del GLB que los clips pueden mover."""

    #: Su índice en el GLB.
    index: int
    #: Cómo lo citan los clips: por su nombre y por su hash.
    targets: tuple[Target, ...]
    #: Su postura en el ``.o3d``.
    position: Vector
    rotation: Quaternion
    #: En reposo no está en esa postura, o la tiene reflejada.
    displaced: bool = False
    mirrored: bool = False


def _fixed(values: Sequence[float]) -> Curve:
    return Curve([0], [[value] for value in values])


def _continuous(columns: list[Sequence[float]]) -> list[Sequence[float]]:
    """Los mismos giros, cada uno con el signo que lo deja más cerca del anterior."""
    x, y, z, w = columns
    cosines = [
        a * e + b * f + c * g + d * h
        for a, b, c, d, e, f, g, h in zip(x, y, z, w, x[1:], y[1:], z[1:], w[1:])
    ]
    if not cosines or min(cosines) >= 0:
        return columns
    signs = [1.0]
    for cosine in cosines:
        signs.append(-signs[-1] if cosine < 0 else signs[-1])
    return [[value * sign for value, sign in zip(column, signs)] for column in columns]


class AnimationWriter:
    """Añade a un GLB los clips que se le den, que son los que se le anuncian al crearlo."""

    def __init__(
        self, writer: GlbWriter, nodes: Iterable[MovingNode], outlines: Sequence[Outline], scale: float = 1.0
    ) -> None:
        self._writer = writer
        self._scale = scale
        moved = {target for outline in outlines for target in outline.targets}
        scaled = {target for outline in outlines for target in outline.scaled}
        #: Los nodos que lleva cada clip, y si también lleva su escala.
        self._nodes = [
            (node, node.mirrored or not scaled.isdisjoint(node.targets))
            for node in nodes
            if node.displaced or not moved.isdisjoint(node.targets)
        ]
        #: Pistas que hay que leer de cada clip.
        self.targets: frozenset[Target] = frozenset(target for node, _ in self._nodes for target in node.targets)
        #: Los tiempos y las curvas de una sola clave se repiten mucho: se comparten.
        self._times: dict[tuple[int, ...], int] = {}
        self._constants: dict[tuple[str, bytes], int] = {}
        self._pending: list[tuple[dict, bytes]] = []

    def add(self, name: str, animation: Animation) -> None:
        end = animation.frame_count - 1
        tracks = {track.target: track for track in animation.tracks}
        channels: list[tuple[int, str, Curve]] = []
        for node, scaled in self._nodes:
            track = next((tracks[target] for target in node.targets if target in tracks), None)
            if track is None:
                track = Track(node.targets[0], None, None, None)
            elif animation.additive:
                track = compose(track, node.position, node.rotation)
            channels.append((node.index, "translation", track.position or _fixed(node.position)))
            channels.append((node.index, "rotation", track.rotation or _fixed(node.rotation)))
            if scaled:
                channels.append((node.index, "scale", track.scale or _fixed(_UNIT)))
        if not channels:
            return
        for position, (index, path, curve) in enumerate(channels):
            curve = curve.until(end)
            if curve.constant:
                curve = Curve([0], [column[:1] for column in curve.columns])
            channels[position] = (index, path, curve)
        if max(curve.frames[-1] for _index, _path, curve in channels) < end:
            index, path, curve = channels[0]
            longer = Curve([*curve.frames, end], [[*column, column[-1]] for column in curve.columns])
            channels[0] = (index, path, longer)

        samplers = [
            {"input": self._time(curve.frames, animation.fps), "output": self._values(path, curve)}
            for _index, path, curve in channels
        ]
        self._writer.add(
            "animations",
            {
                "name": name,
                "samplers": samplers,
                "channels": [
                    {"sampler": sampler, "target": {"node": index, "path": path}}
                    for sampler, (index, path, _curve) in enumerate(channels)
                ],
            },
        )
        self._flush()

    def _time(self, frames: list[int], fps: int) -> int:
        key = (fps, *frames)
        if key not in self._times:
            data = interleave([[frame / fps for frame in frames]])
            # glTF pide los extremos exactos, tal como quedan en 32 bits.
            first, last = memoryview(data).cast("f")[0], memoryview(data).cast("f")[-1]
            self._times[key] = self._store(data, "SCALAR", len(frames), {"min": [first], "max": [last]})
        return self._times[key]

    def _values(self, path: str, curve: Curve) -> int:
        columns = curve.columns
        if path == "rotation":
            columns = _continuous(columns)
            shape, order = "VEC4", (*AXES, (3, 1.0))
        elif path == "scale":
            # Un tamaño no tiene sentido: solo cambia de eje.
            shape, order = "VEC3", tuple((axis, 1.0) for axis, _sign in AXES)
        else:
            shape, order = "VEC3", tuple((axis, sign * self._scale) for axis, sign in AXES)
        data = interleave(
            [
                columns[axis] if factor == 1.0 else [value * factor for value in columns[axis]]
                for axis, factor in order
            ]
        )
        if len(curve.frames) > 1:
            return self._store(data, shape, len(curve.frames))
        key = (shape, data)
        if key not in self._constants:
            self._constants[key] = self._store(data, shape, 1)
        return self._constants[key]

    def _store(self, data: bytes, shape: str, count: int, bounds: dict | None = None) -> int:
        accessor = {"componentType": F32, "count": count, "type": shape, **(bounds or {})}
        self._pending.append((accessor, data))
        return self._writer.add("accessors", accessor)

    def _flush(self) -> None:
        """Guarda los datos del clip en un solo tramo: uno por curva haría crecer mucho el JSON."""
        if not self._pending:
            return
        view = self._writer.add_view(b"".join(data for _accessor, data in self._pending))
        offset = 0
        for accessor, data in self._pending:
            accessor.update(bufferView=view, byteOffset=offset)
            offset += len(data)
        self._pending.clear()
