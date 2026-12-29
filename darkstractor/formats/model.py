# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Modelos ``.2``: la geometría de Darksiders II (tipo 2 de los OBP).

Ingeniería inversa propia, medida sobre los 8 597 ``.2`` de la instalación.
Con este lector se leen enteros 7 507 de los 7 622 de ``media/``; los que
faltan son escenarios con UV en mosaico muy grandes, que se leen igual pero no
pasaron el censo. ``maps/`` usa otras variantes que aquí se rechazan.

Todo es little-endian. Cabecera, con ``n`` submallas::

    u32        offset del primer bloque de geometría
    u32 n, u32 n
    n × u32    índices de cada submalla
    u32 n
    n × i32    vértices de cada submalla; negativo en las estáticas
    i32 -n
    n × (u32, f32)  flujo extra por submalla: cuántos registros de 16 bytes
               lleva y un parámetro (0,5, 0,25…); 0 si no hay

Luego, por submalla::

    u8         1 si va con huesos, 0 si es estática
    u32        vértices
    u32        formato: 64 con huesos, 60 estática (68 es de maps, no se lee)
    u32        offset de sus índices desde el primer bloque, +8
    u32, u32   con huesos: materiales y huesos; estática: 2 y materiales
    6 × f32    caja envolvente (fiable solo en las estáticas)
    huesos     solo con huesos: nombre, matriz 4×4 f32 inversa de la de bind
               (por filas, con la traslación en la última) y u32 con su
               índice en el esqueleto completo. Es la paleta de la submalla
    materiales nombre y 6 × i32: pieza (-1 en las estáticas), 0, vértices,
               primer vértice, índices y primer índice

Los nombres van como ``FF``, u16 de longitud y el texto. La cabecera acaba
justo en el offset del primer bloque.

Cada bloque empieza con u32 bytes de índices y u32 ancho del índice (siempre
2), sigue con los índices u16 —triángulos sueltos, absolutos dentro de la
submalla— y después con los vértices en flujos separados:

con huesos, 92 bytes por vértice
    V × 20: uv0 y uv1 (2 f32 cada una) y color RGBA (``FFFFFFFF``)
    V × 52: u32 influencias, posición (3 f32 y w = 1), normal (3 f32 y una
            copia de z) y tangente (3 f32 y el signo de la binormal)
    V × 16: cuatro pesos f32
    V × 4:  cuatro índices u8 en la paleta de huesos

estática, 60 bytes por vértice más 16 si hay flujo extra
    V × 12: posición
    V × 48: normal, tangente, signo, uv0, uv1 y color
    cuenta × 16: el flujo extra, que aquí se salta

La uv0 es la de la textura de color. Su V suele ir entre -1 y 0 y se lee con
repetición, como en Direct3D: la fila de la imagen es la parte fraccionaria de
V contada desde arriba, así que la V de D3D es V + 1. Se comprobó dibujando las
UV sobre sus texturas. El eje vertical es Z, en un sistema dextrógiro. Las
mallas con huesos están en espacio de modelo, en la pose de bind; las
estáticas, en el espacio de su nodo, que coloca el ``.o3d``.

Los vértices se entregan tal cual, como bytes con su paso, para que el visor
los pase sin copiarlos a ``glVertexPointer`` y compañía. Los pesos y sus índices
solo los usa la exportación a GLB.
"""

from __future__ import annotations

import array
import math
import struct
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..errors import FormatError
from ..i18n import t

FORMAT_SKINNED = 64
FORMAT_STATIC = 60
#: Formato de los modelos de ``maps/``, que no se lee.
FORMAT_LIGHTMAPPED = 68

#: Tope de submallas por modelo: el máximo del juego ronda las 200.
MAX_SUBMESHES = 4096
NAME_TAG = 0xFF

_SKINNED_UV_STRIDE = 20
_SKINNED_MAIN_STRIDE = 52
_SKINNED_WEIGHTS_STRIDE = 16
_SKINNED_BONES_STRIDE = 4
_STATIC_POSITION_STRIDE = 12
_STATIC_ATTRIBUTE_STRIDE = 48
_EXTRA_STRIDE = 16


@dataclass(frozen=True, slots=True)
class Bone:
    name: str
    #: Índice del hueso en el esqueleto completo del personaje.
    index: int
    #: Matriz inversa de la de bind: 16 f32 por filas, traslación en la última.
    inverse_bind: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class MaterialRange:
    """Tramo de la submalla que se dibuja con un material."""

    name: str
    #: Identificador de pieza; -1 en las estáticas.
    part: int
    first_vertex: int
    vertex_count: int
    first_index: int
    index_count: int


@dataclass(frozen=True, slots=True)
class VertexArray:
    """Un atributo de vértice tal como lo guarda el archivo.

    ``data`` empieza en el primer elemento y cada vértice está ``stride``
    bytes más allá del anterior: lo que esperan ``glVertexPointer``,
    ``glNormalPointer`` y ``glTexCoordPointer``. Son ``components`` f32.
    """

    data: bytes
    stride: int
    components: int

    def column(self, component: int) -> array.array:
        """Un componente de todos los vértices, como `array.array` de f32."""
        values = array.array("f")
        values.frombytes(self.data[: len(self.data) - len(self.data) % 4])
        return values[component :: self.stride // 4]


def finite(values: Iterable[float]) -> list[float] | array.array:
    """Los mismos valores, con 0 en lugar de los que no son finitos.

    Alguna UV de escenario trae un NaN, y los importadores no lo admiten.
    """
    if all(map(math.isfinite, values)):
        return values
    return [value if math.isfinite(value) else 0.0 for value in values]


@dataclass(slots=True)
class Submesh:
    vertex_count: int
    skinned: bool
    #: Caja del archivo: (mín x, y, z, máx x, y, z). En las mallas con huesos
    #: no describe la posición de los vértices; `bounds` sí.
    declared_bounds: tuple[float, ...]
    materials: list[MaterialRange]
    #: Paleta de huesos: posiciones en `Model.bones`.
    bones: list[int]
    #: Índices u16 little-endian, de tres en tres.
    indices: bytes
    positions: VertexArray
    normals: VertexArray
    uvs: VertexArray
    #: Cuatro pesos por vértice, o ``None`` en las estáticas.
    weights: VertexArray | None = None
    #: Cuatro u8 por vértice: el hueso de cada peso, como posición en ``bones``.
    joints: bytes = b""

    @property
    def material(self) -> str:
        """El primer material, el que se usa cuando hace falta solo uno."""
        return self.materials[0].name if self.materials else ""

    @property
    def triangle_count(self) -> int:
        return len(self.indices) // 6

    def bounds(self) -> tuple[float, ...] | None:
        """Caja de las posiciones, sin los valores no finitos; ``None`` si no hay."""
        if not self.vertex_count:
            return None
        lows: list[float] = []
        highs: list[float] = []
        for component in range(3):
            values = [value for value in self.positions.column(component)[: self.vertex_count] if math.isfinite(value)]
            if not values:
                return None
            lows.append(min(values))
            highs.append(max(values))
        return (*lows, *highs)


@dataclass(slots=True)
class Model:
    submeshes: list[Submesh]
    bones: list[Bone] = field(default_factory=list)

    @property
    def vertex_count(self) -> int:
        return sum(submesh.vertex_count for submesh in self.submeshes)

    @property
    def triangle_count(self) -> int:
        return sum(submesh.triangle_count for submesh in self.submeshes)

    def bounds(self) -> tuple[float, ...] | None:
        boxes = [box for box in (submesh.bounds() for submesh in self.submeshes) if box]
        if not boxes:
            return None
        return (
            *(min(box[axis] for box in boxes) for axis in range(3)),
            *(max(box[axis + 3] for box in boxes) for axis in range(3)),
        )


def looks_like_model(data: bytes) -> bool:
    """Prueba barata: los dos primeros contadores repetidos y en rango."""
    if len(data) < 32:
        return False
    geometry, count, repeated = struct.unpack_from("<III", data, 0)
    return count == repeated and 0 < count <= MAX_SUBMESHES and geometry <= len(data)


def parse_model(data: bytes) -> Model:
    """Lee un ``.2`` entero y comprueba que cada bloque acaba donde debe."""
    reader = _Reader(data)
    geometry = reader.u32()
    count = reader.u32()
    if reader.u32() != count or not 0 < count <= MAX_SUBMESHES:
        raise FormatError(t("error.model_header"))
    index_counts = [reader.u32() for _ in range(count)]
    if reader.u32() != count:
        raise FormatError(t("error.model_header"))
    vertex_counts = [reader.i32() for _ in range(count)]
    if reader.i32() != -count:
        raise FormatError(t("error.model_header"))
    extras = [(reader.u32(), reader.f32()) for _ in range(count)]

    bones: list[Bone] = []
    bone_positions: dict[int, int] = {}
    records = []
    for position in range(count):
        skinned = reader.u8()
        if skinned not in (0, 1):
            raise FormatError(t("error.model_header"))
        vertices, vertex_format, index_offset, first, second = (reader.u32() for _ in range(5))
        declared_bounds = reader.floats(6)
        if abs(vertex_counts[position]) != vertices:
            raise FormatError(t("error.model_header"))
        expected = FORMAT_SKINNED if skinned else FORMAT_STATIC
        if vertex_format != expected:
            raise FormatError(t("error.model_vertex_format", format=vertex_format))
        palette: list[int] = []
        if skinned:
            material_count, bone_count = first, second
            for _ in range(bone_count):
                name = reader.name()
                matrix = reader.floats(16)
                global_index = reader.u32()
                if global_index not in bone_positions:
                    bone_positions[global_index] = len(bones)
                    bones.append(Bone(name, global_index, matrix))
                palette.append(bone_positions[global_index])
        else:
            material_count = second
        materials = []
        for _ in range(material_count):
            name = reader.name()
            part, _zero, vertex_count, first_vertex, index_count, first_index = (
                reader.i32() for _ in range(6)
            )
            if (
                min(vertex_count, first_vertex, index_count, first_index) < 0
                or first_vertex + vertex_count > vertices
                or first_index + index_count > index_counts[position]
            ):
                raise FormatError(t("error.model_material_range", name=name))
            materials.append(
                MaterialRange(name, part, first_vertex, vertex_count, first_index, index_count)
            )
        records.append(
            (bool(skinned), vertices, index_offset, declared_bounds, palette, materials)
        )
    if reader.position != geometry:
        raise FormatError(t("error.model_header_end"))

    starts = [geometry + record[2] - 8 for record in records] + [len(data)]
    submeshes = []
    for position, (skinned, vertices, _offset, declared_bounds, palette, materials) in enumerate(records):
        start, end = starts[position], starts[position + 1]
        if not geometry <= start <= end:
            raise FormatError(t("error.model_block", index=position))
        reader.position = start
        index_bytes, index_width = reader.u32(), reader.u32()
        if index_width != 2:
            raise FormatError(t("error.model_index_width", width=index_width))
        if index_bytes != index_counts[position] * 2 or index_counts[position] % 3:
            raise FormatError(t("error.model_block", index=position))
        index_start = reader.skip(index_bytes)
        indices = data[index_start : index_start + index_bytes]
        if indices and max(array.array("H", indices)) >= vertices:
            raise FormatError(t("error.model_index_range", index=position))
        if skinned:
            uv_start = reader.skip(_SKINNED_UV_STRIDE * vertices)
            main_start = reader.skip(_SKINNED_MAIN_STRIDE * vertices)
            weights_start = reader.skip(_SKINNED_WEIGHTS_STRIDE * vertices)
            joints_start = reader.skip(_SKINNED_BONES_STRIDE * vertices)
            main_end = main_start + _SKINNED_MAIN_STRIDE * vertices
            weights = VertexArray(data[weights_start:joints_start], _SKINNED_WEIGHTS_STRIDE, 4)
            joints = data[joints_start : joints_start + _SKINNED_BONES_STRIDE * vertices]
            if joints and max(joints) >= len(palette):
                raise FormatError(t("error.model_bone_range", index=position))
            positions = VertexArray(data[main_start + 4 : main_end], _SKINNED_MAIN_STRIDE, 3)
            normals = VertexArray(data[main_start + 20 : main_end], _SKINNED_MAIN_STRIDE, 3)
            uvs = VertexArray(
                data[uv_start : uv_start + _SKINNED_UV_STRIDE * vertices], _SKINNED_UV_STRIDE, 2
            )
        else:
            weights, joints = None, b""
            position_start = reader.skip(_STATIC_POSITION_STRIDE * vertices)
            attribute_start = reader.skip(_STATIC_ATTRIBUTE_STRIDE * vertices)
            reader.skip(_EXTRA_STRIDE * extras[position][0])
            attribute_end = attribute_start + _STATIC_ATTRIBUTE_STRIDE * vertices
            positions = VertexArray(
                data[position_start:attribute_start], _STATIC_POSITION_STRIDE, 3
            )
            normals = VertexArray(data[attribute_start:attribute_end], _STATIC_ATTRIBUTE_STRIDE, 3)
            uvs = VertexArray(
                data[attribute_start + 28 : attribute_end], _STATIC_ATTRIBUTE_STRIDE, 2
            )
        if reader.position != end:
            raise FormatError(t("error.model_block", index=position))
        submeshes.append(
            Submesh(
                vertices, skinned, declared_bounds, materials, palette, indices,
                positions, normals, uvs, weights, joints,
            )
        )
    return Model(submeshes, bones)


class _Reader:
    __slots__ = ("data", "position")

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0

    def skip(self, count: int) -> int:
        """Avanza ``count`` bytes y devuelve dónde empezaban."""
        start = self.position
        if count < 0 or start + count > len(self.data):
            raise FormatError(t("error.model_truncated", offset=start))
        self.position = start + count
        return start

    def u8(self) -> int:
        return self.data[self.skip(1)]

    def u32(self) -> int:
        return struct.unpack_from("<I", self.data, self.skip(4))[0]

    def i32(self) -> int:
        return struct.unpack_from("<i", self.data, self.skip(4))[0]

    def f32(self) -> float:
        return struct.unpack_from("<f", self.data, self.skip(4))[0]

    def floats(self, count: int) -> tuple[float, ...]:
        return struct.unpack_from(f"<{count}f", self.data, self.skip(4 * count))

    def name(self) -> str:
        if self.u8() != NAME_TAG:
            raise FormatError(t("error.model_name", offset=self.position - 1))
        length = struct.unpack_from("<H", self.data, self.skip(2))[0]
        start = self.skip(length)
        return self.data[start : start + length].decode("utf-8", "replace")
