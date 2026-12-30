# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Animaciones ``.anm``: qué nodos mueve un clip y con qué claves.

El formato lo descifró el addon *Darksiders para Blender*, que contrastó sus
curvas con las rutinas del propio juego (ver `CREDITS.md`). Esta lectura es
otra, sin NumPy, y da los mismos valores en los 6 865 clips de la instalación.

Cabecera, todo little-endian::

    "ANM"  u8 1  u8 0  u8 fotogramas por segundo  u16 fotogramas
    u32 bytes que siguen a los 16 primeros  u32 flags
    nombre del clip, acabado en 0

Los flags son 1 si el clip se repite en bucle y 2 si es aditivo (ver abajo).
Después va una pista por nodo, hasta el final del archivo::

    u8 flags
    con el flag 1, el nombre del nodo acabado en 0; sin él, alineado a 8, el
    hash de 8 bytes con el que guardan ese nombre los BOD (ver `bod.py`)
    alineado a 2, i16 peso al mezclarla con otro clip, que aquí no se usa
    curva de giro; con el flag 2, de posición; con el 4, de escala; con el 8,
    de un número suelto que usan los efectos y que aquí se salta

La alineación se cuenta desde el principio del archivo. Cada curva empieza por
un u16 con su número de claves (0 si no hay curva), y acaba con un u8 por
clave, los fotogramas que pasan desde la anterior, y alineada a 2. En medio:

Giro
    Un cuaternión sin su componente mayor, que se deduce de los otros tres.
    Las claves van en tramos de 4 bytes: tres valores base, con 6 bits de
    valor y 2 que dicen cuánto vale cada unidad de la corrección (1, 2, 4 o
    16), y un byte con el número de claves menos 1 (6 bits) y el componente
    que falta (2 bits). Dentro de un tramo la base avanza hacia la del
    siguiente según el fotograma. Después, tres i8 por clave: la corrección.
    El flag 32 de la pista suma media unidad de la base.

Posición
    Tramos de 8 bytes, u16 claves e i16 × 3 en medias unidades, y tres i8 por
    clave, la corrección en pasos de 0,032. El flag 16 lo divide todo por 32.

Escala
    Tres números de 16 bits en coma flotante por clave.

El cuaternión del archivo gira al revés que los del resto del programa (es el
que lleva los ejes y no los puntos); al leerlo se le da la vuelta.

Un clip **aditivo** no guarda posturas sino la diferencia con otra, para
sumarla a lo que esté haciendo el personaje: respingos, disparos, los gestos
de la boca al hablar. Son 64, y en ellos casi todas las posiciones son cero.
`compose` los suma a una postura: la posición se añade a la del nodo y el giro
se aplica después del suyo, en los ejes del padre. El orden se ve en los
gestos de la boca: así la mandíbula gira sobre un eje que va de lado a lado en
los 28 clips que los tienen, y al revés, en algunos, como el de Death, no.
"""

from __future__ import annotations

import array
import math
import struct
from bisect import bisect_right
from collections.abc import Container, Iterator, Sequence
from dataclasses import dataclass
from itertools import accumulate

from ..errors import FormatError
from ..i18n import t
from .object3d import Quaternion, Vector, multiply_quaternions

MAGIC = b"ANM"
HEADER_SIZE = 16

#: Flags de la cabecera.
LOOPED = 1
ADDITIVE = 2

# Flags de una pista.
_NAMED = 1
_POSITION = 2
_SCALE = 4
_SCALAR = 8
_FINE = 16
_HALF = 32

_HEADER = struct.Struct("<BHII")
_HASH = struct.Struct("<Q")
_PLACE = struct.Struct("<Hhhh")

#: Lo que vale cada unidad de un cuaternión comprimido.
_TURN_UNIT = 8.632728713564575e-05
_TURN_STEPS = (1, 2, 4, 16)
#: Cuánto puede pasarse de 1 un cuaternión por el redondeo.
_TURN_TOLERANCE = 1e-4
#: Con menos ángulo que este entre dos claves, la interpolación esférica y la
#: recta dan lo mismo, y la primera dividiría por casi cero.
_STRAIGHT = 0.9999

#: Un nodo, por su nombre o por el hash con el que lo guardan los BOD.
Target = int | str
#: Claves de una curva: cuántas, dónde están sus tramos y dónde lo de cada clave.
_Span = tuple[int, int, int]


@dataclass(slots=True)
class Curve:
    #: El fotograma de cada clave, siempre creciente.
    frames: list[int]
    #: Una lista por componente, con un valor por clave: x, y, z y, en los
    #: giros, w.
    columns: list[Sequence[float]]

    @property
    def constant(self) -> bool:
        return all(column.count(column[0]) == len(column) for column in self.columns)

    def until(self, last: int) -> Curve:
        """La misma curva acabada en ese fotograma.

        Los clips traen claves de más allá de su final, que el juego usa para
        interpolar: la última se calcula entre las dos que tiene a los lados.
        """
        if self.frames[-1] <= last:
            return self
        after = bisect_right(self.frames, last)
        if not after:
            return Curve([last], [column[:1] for column in self.columns])
        if self.frames[after - 1] == last:
            return Curve(self.frames[:after], [column[:after] for column in self.columns])
        before = self.frames[after - 1]
        first = [column[after - 1] for column in self.columns]
        second = [column[after] for column in self.columns]
        values = _between(first, second, (last - before) / (self.frames[after] - before))
        return Curve(
            [*self.frames[:after], last],
            [[*column[:after], value] for column, value in zip(self.columns, values)],
        )


@dataclass(slots=True)
class Track:
    target: Target
    rotation: Curve | None
    position: Curve | None
    scale: Curve | None


@dataclass(slots=True)
class Animation:
    name: str
    fps: int
    frame_count: int
    flags: int
    tracks: list[Track]

    @property
    def additive(self) -> bool:
        return bool(self.flags & ADDITIVE)


@dataclass(slots=True)
class Outline:
    """Lo que hace falta para saber a qué modelos sirve un clip, sin sus claves."""

    name: str
    fps: int
    frame_count: int
    flags: int
    targets: tuple[Target, ...]
    #: Tres números por pista: la posición del nodo si el clip la deja quieta, o NaN.
    places: array.array
    #: Claves de cada pista, contando como una las de una posición que no cambia.
    keys: array.array
    #: Un 1 por cada pista que hace algo más que dejar quieto su nodo.
    moves: bytes
    #: Los nodos a los que el clip pone escala, que son pocos.
    scaled: frozenset[Target]


def _between(first: Sequence[float], second: Sequence[float], amount: float) -> list[float]:
    """Entre dos claves: en línea recta o, si son cuaterniones, por el arco más corto."""
    near, far = 1.0 - amount, amount
    if len(first) == 4:
        cosine = sum(a * b for a, b in zip(first, second))
        if cosine < 0:
            cosine, far = -cosine, -far
        if cosine < _STRAIGHT:
            angle = math.acos(cosine)
            near = math.sin(near * angle) / math.sin(angle)
            far = math.copysign(math.sin(amount * angle) / math.sin(angle), far)
    values = [a * near + b * far for a, b in zip(first, second)]
    if len(first) == 4:
        length = math.sqrt(sum(value * value for value in values))
        values = [value / length for value in values]
    return values


def _header(data: bytes) -> tuple[str, int, int, int, int]:
    """Nombre, fotogramas por segundo, fotogramas, flags y dónde empiezan las pistas."""
    if len(data) <= HEADER_SIZE or data[:3] != MAGIC:
        raise FormatError(t("error.anm_signature"))
    if data[3:5] != b"\x01\x00":
        raise FormatError(t("error.anm_version", version=data[3], order=data[4]))
    fps, frame_count, size, flags = _HEADER.unpack_from(data, 5)
    end = data.find(b"\0", HEADER_SIZE)
    if size != len(data) - HEADER_SIZE or not fps or not frame_count or end < 0:
        raise FormatError(t("error.anm_header"))
    return data[HEADER_SIZE:end].decode("latin-1"), fps, frame_count, flags, end + 1


def _tracks(data: bytes, position: int) -> Iterator[tuple[Target, int, _Span | None, _Span | None, _Span | None]]:
    """Recorre las pistas sin leer sus claves: el nodo, los flags y dónde está cada curva."""
    size = len(data)
    start = position
    try:
        while position < size:
            start = position
            flags = data[position]
            position += 1
            if flags >= 2 * _HALF:
                raise FormatError(t("error.anm_flags", flags=flags, offset=start))
            target: Target
            if flags & _NAMED:
                end = data.index(b"\0", position)
                target = data[position:end].decode("latin-1")
                position = end + 1
            else:
                position = (position + 7) & ~7
                target = _HASH.unpack_from(data, position)[0]
                position += 8
            # El peso, que se salta.
            position = ((position + 1) & ~1) + 2

            turn = place = growth = None
            count = data[position] | data[position + 1] << 8
            position += 2
            if count:
                first, used = position, 0
                while used < count:
                    used += (data[position + 3] & 63) + 1
                    position += 4
                if used != count:
                    raise FormatError(t("error.anm_curve", offset=first))
                turn = (count, first, position)
                position = (position + 4 * count + 1) & ~1
            if flags & _POSITION:
                count = data[position] | data[position + 1] << 8
                position += 2
                if count:
                    first, used = position, 0
                    while used < count:
                        run = data[position] | data[position + 1] << 8
                        if not run:
                            raise FormatError(t("error.anm_curve", offset=first))
                        used += run
                        position += 8
                    if used != count:
                        raise FormatError(t("error.anm_curve", offset=first))
                    place = (count, first, position)
                    position = (position + 4 * count + 1) & ~1
            if flags & _SCALE:
                count = data[position] | data[position + 1] << 8
                position += 2
                if count:
                    growth = (count, position, position)
                    position = (position + 7 * count + 1) & ~1
            if flags & _SCALAR:
                count = data[position] | data[position + 1] << 8
                position += 2
                position = (position + 2 * count + 1) & ~1
            if position > size:
                raise FormatError(t("error.anm_truncated", offset=start))
            yield target, flags, turn, place, growth
    except (IndexError, ValueError, struct.error) as error:
        raise FormatError(t("error.anm_truncated", offset=start)) from error


def _frames(data: bytes, position: int, count: int) -> list[int]:
    steps = data[position : position + count]
    if 0 in steps[1:]:
        raise FormatError(t("error.anm_times", offset=position))
    return list(accumulate(steps))


def _turns(data: bytes, flags: int, span: _Span) -> Curve:
    count, position, corrections = span
    frames = _frames(data, corrections + 3 * count, count)
    items = array.array("b", data[corrections : corrections + 3 * count])
    parts = []
    start = 0
    while start < count:
        parts.append((start, data[position : position + 4]))
        start += (data[position + 3] & 63) + 1
        position += 4
    parts.append((count, parts[-1][1]))

    half = 128 if flags & _HALF else 0
    columns: list[list[float]] = [[], [], [], []]
    for (start, part), (stop, following) in zip(parts, parts[1:]):
        first = frames[start]
        # El juego hace estas cuentas con 32 bits y se queda con la parte
        # entera: con más precisión, alguna clave caería al otro lado.
        length = max(1, frames[min(stop, count - 1)] - first)
        amounts = array.array("f", [(frame - first) * 256 / length for frame in frames[start:stop]])
        three = []
        for axis in range(3):
            base = ((part[axis] & 63) ^ 32) - 32
            change = ((following[axis] & 63) ^ 32) - 32 - base
            step = _TURN_STEPS[part[axis] >> 6]
            origin = 256 * base + half
            own = items[3 * start + axis : 3 * stop : 3]
            if change:
                moved = array.array("f", [amount * change for amount in amounts])
                three.append([(origin + int(move) + item * step) * _TURN_UNIT for move, item in zip(moved, own)])
            else:
                three.append([(origin + item * step) * _TURN_UNIT for item in own])
        squares = [x * x + y * y + z * z for x, y, z in zip(*three)]
        if max(squares) > 1.0:
            if max(squares) > 1.0 + _TURN_TOLERANCE:
                raise FormatError(t("error.anm_curve", offset=span[1]))
            lengths = [max(1.0, math.sqrt(square)) for square in squares]
            three = [[value / length for value, length in zip(column, lengths)] for column in three]
            squares = [min(1.0, square) for square in squares]
        three.insert(part[3] >> 6, [math.sqrt(1.0 - square) for square in squares])
        for column, values in zip(columns, three):
            column += values
    # Cambiar el signo de w es girar al revés, igual que cambiar los otros tres.
    columns[3] = [-value for value in columns[3]]
    return Curve(frames, columns)


def _places(data: bytes, flags: int, span: _Span) -> Curve:
    count, position, corrections = span
    items = array.array("b", data[corrections : corrections + 3 * count])
    unit = 1 / 32 if flags & _FINE else 1.0
    coarse, fine = 0.5 * unit, 0.032 * unit
    columns: list[list[float]] = [[], [], []]
    start = 0
    while start < count:
        run, *bases = _PLACE.unpack_from(data, position)
        for axis, column in enumerate(columns):
            origin = bases[axis] * coarse
            column += [origin + item * fine for item in items[3 * start + axis : 3 * (start + run) : 3]]
        start += run
        position += 8
    return Curve(_frames(data, corrections + 3 * count, count), columns)


def _growth(data: bytes, span: _Span) -> Curve:
    count, position, _same = span
    values = struct.unpack_from(f"<{3 * count}e", data, position)
    if not all(map(math.isfinite, values)):
        raise FormatError(t("error.anm_curve", offset=position))
    return Curve(_frames(data, position + 6 * count, count), [values[axis::3] for axis in range(3)])


def parse_anm(data: bytes, targets: Container[Target] | None = None) -> Animation:
    """Lee un clip; con ``targets``, solo las pistas de esos nodos."""
    name, fps, frame_count, flags, position = _header(data)
    tracks = []
    for target, kind, turn, place, growth in _tracks(data, position):
        if targets is None or target in targets:
            tracks.append(
                Track(
                    target,
                    _turns(data, kind, turn) if turn else None,
                    _places(data, kind, place) if place else None,
                    _growth(data, growth) if growth else None,
                )
            )
    return Animation(name, fps, frame_count, flags, tracks)


def _turning(data: bytes, span: _Span) -> bool:
    """Si alguna clave de un giro es distinta de las demás, sin descomprimirlas."""
    count, first, corrections = span
    if data[corrections : corrections + 3 * count] != data[corrections : corrections + 3] * count:
        return True
    # Del cuarto byte de cada tramo solo cuentan los 2 bits del componente que falta.
    head = (data[first : first + 3], data[first + 3] >> 6)
    return any((data[at : at + 3], data[at + 3] >> 6) != head for at in range(first + 4, corrections, 4))


def read_outline(data: bytes) -> Outline:
    """Lee qué nodos mueve un clip, diez veces más deprisa que `parse_anm`."""
    name, fps, frame_count, flags, position = _header(data)
    targets: list[Target] = []
    places = array.array("f")
    keys = array.array("I")
    moves = bytearray()
    scaled = set()
    for target, kind, turn, place, growth in _tracks(data, position):
        targets.append(target)
        if growth:
            scaled.add(target)
        total = turn[0] if turn else 0
        still = total < 2 or not _turning(data, turn)
        fixed = (math.nan,) * 3
        if place:
            count, segment, corrections = place
            run, *bases = _PLACE.unpack_from(data, segment)
            first = data[corrections : corrections + 3]
            if run == count and data[corrections : corrections + 3 * count] == first * count:
                unit = 1 / 32 if kind & _FINE else 1.0
                fixed = [(base * 0.5 + ((item ^ 128) - 128) * 0.032) * unit for base, item in zip(bases, first)]
                count = 1
            total += count
            still = still and count == 1
        places.extend(fixed)
        keys.append(total + (growth[0] if growth else 0))
        moves.append(not still or bool(growth))
    return Outline(name, fps, frame_count, flags, tuple(targets), places, keys, bytes(moves), frozenset(scaled))


def compose(track: Track, position: Vector, rotation: Quaternion) -> Track:
    """Una pista de un clip aditivo, sumada a la postura de su nodo.

    La escala no cambia: ningún nodo del juego trae otra que 1.
    """
    place, turn = track.position, track.rotation
    if place is not None:
        moved = [[base + value for value in column] for base, column in zip(position, place.columns)]
        place = Curve(place.frames, moved)
    if turn is not None:
        turned = [multiply_quaternions(key, rotation) for key in zip(*turn.columns)]
        turn = Curve(turn.frames, [list(column) for column in zip(*turned)])
    return Track(track.target, turn, place, track.scale)
