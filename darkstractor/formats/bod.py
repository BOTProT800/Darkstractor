# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Árboles de propiedades BOD: el formato de los ``.o3d`` y los ``.bmat``.

Ingeniería inversa propia, medida sobre los 11 980 ``.o3d`` y los 20 064
``.bmat`` de la instalación: todos se leen enteros, sin bytes de sobra.

Cabecera::

    "BOD\\xFD"  u16 4  u16 1  u32 número de cadenas  u32 (sin descifrar)

Después viene el objeto raíz. Todo es little-endian.

Cadenas internadas
    Un ``01`` las define: hash de 8 bytes, u16 de longitud y el texto en
    UTF-8. Cada definición recibe el número siguiente, empezando en 0, y a
    partir de ahí se citan con ``00`` y un u32 con ese número. La cuenta de la
    cabecera es la de definiciones. Clases, nombres de propiedad y valores de
    texto comparten la misma tabla.

Objeto
    ``01``, la cadena de su clase, u32 con el número de propiedades y, por
    cada una, la cadena de su nombre seguida de un valor.

Valor
    Un byte de tipo y lo que ese tipo pida:

    ====  ==========================================================
    02    entero i32
    03    real f32
    04    booleano, un byte
    0F    cadena internada
    07    objeto con identificador: u32 id y ``01`` + objeto (``00``
          dejaría el hueco vacío, y se lee como referencia a ese id)
    FF    referencia a un objeto ya leído: u32 id
    09    contenedor: u32 n y un byte; con ``01`` son n pares clave,
          valor (un mapa), con ``00`` n valores (una lista)
    0B    vector: u32 n y n valores, como ``Position`` o ``Rotation``
    ====  ==========================================================

Aquí un objeto se convierte en ``dict`` con su clase en `CLASS_KEY`, un mapa
en ``dict``, y listas y vectores en ``list``. Las referencias quedan como
`BodRef`: resolverlas por su cuenta metería ciclos en lo que el resto del
programa trata como un árbol.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from ..errors import FormatError
from ..i18n import t

MAGIC = b"BOD\xfd"
HEADER_SIZE = 16

#: Clave del ``dict`` de un objeto que guarda el nombre de su clase. Ninguna
#: propiedad del juego empieza por guion bajo, así que no puede chocar.
CLASS_KEY = "__class__"

#: Tope de anidamiento: el árbol más profundo del juego no pasa de 20 niveles,
#: y sin tope un archivo corrupto agotaría la pila de Python.
MAX_DEPTH = 256

_INT = 0x02
_FLOAT = 0x03
_BOOL = 0x04
_OBJECT = 0x07
_CONTAINER = 0x09
_VECTOR = 0x0B
_STRING = 0x0F
_REFERENCE = 0xFF


@dataclass(frozen=True, slots=True)
class BodRef:
    """Referencia a un objeto que se identificó en otro punto del árbol."""

    ident: int


@dataclass(slots=True)
class BodDocument:
    """Un árbol ya leído y los objetos con identificador que contiene."""

    root: dict
    #: Objetos por su identificador, para seguir una `BodRef`.
    objects: dict[int, dict]
    #: Hash de 8 bytes con el que el archivo guarda cada cadena. Las animaciones
    #: ``.anm`` nombran así los huesos que mueven.
    hashes: dict[str, int]

    def resolve(self, value: object) -> object:
        """Devuelve el objeto al que apunta ``value`` si es una referencia."""
        if isinstance(value, BodRef):
            return self.objects.get(value.ident)
        return value


def looks_like_bod(data: bytes) -> bool:
    return data[:4] == MAGIC


def parse_bod(data: bytes) -> dict:
    """Convierte un árbol BOD en un ``dict``: el objeto raíz."""
    return read_bod(data).root


def read_bod(data: bytes) -> BodDocument:
    """Como `parse_bod`, pero conserva la tabla de objetos con identificador."""
    if len(data) < HEADER_SIZE + 1 or not looks_like_bod(data):
        raise FormatError(t("error.bod_signature"))
    declared_strings = struct.unpack_from("<I", data, 8)[0]
    parser = _Parser(data, HEADER_SIZE)
    if parser.byte() != 1:
        raise FormatError(t("error.bod_root"))
    root = parser.object(0)
    if parser.position != len(data):
        raise FormatError(t("error.bod_trailing", count=len(data) - parser.position))
    if len(parser.strings) != declared_strings:
        raise FormatError(
            t("error.bod_strings", found=len(parser.strings), declared=declared_strings)
        )
    return BodDocument(root, parser.objects, parser.hashes)


class _Parser:
    __slots__ = ("data", "position", "strings", "objects", "hashes")

    def __init__(self, data: bytes, position: int) -> None:
        self.data = data
        self.position = position
        self.strings: list[str] = []
        self.objects: dict[int, dict] = {}
        self.hashes: dict[str, int] = {}

    def _need(self, count: int) -> int:
        start = self.position
        if count < 0 or start + count > len(self.data):
            raise FormatError(t("error.bod_truncated", offset=start))
        self.position = start + count
        return start

    def byte(self) -> int:
        return self.data[self._need(1)]

    def u32(self) -> int:
        return struct.unpack_from("<I", self.data, self._need(4))[0]

    def count(self) -> int:
        """Un u32 de cantidad: cada elemento ocupa un byte como mínimo."""
        value = self.u32()
        if value > len(self.data) - self.position:
            raise FormatError(t("error.bod_count", count=value, offset=self.position - 4))
        return value

    def string(self) -> str:
        flag = self.byte()
        if flag == 1:
            name_hash = struct.unpack_from("<Q", self.data, self._need(8))[0]
            length = struct.unpack_from("<H", self.data, self._need(2))[0]
            start = self._need(length)
            text = self.data[start : start + length].decode("utf-8", "replace")
            self.strings.append(text)
            self.hashes.setdefault(text, name_hash)
            return text
        if flag == 0:
            index = self.u32()
            if index >= len(self.strings):
                raise FormatError(t("error.bod_string_ref", index=index, offset=self.position - 4))
            return self.strings[index]
        raise FormatError(t("error.bod_string_flag", flag=flag, offset=self.position - 1))

    def object(self, depth: int) -> dict:
        if depth > MAX_DEPTH:
            raise FormatError(t("error.bod_depth", offset=self.position))
        result: dict[str, object] = {CLASS_KEY: self.string()}
        for _ in range(self.count()):
            name = self.string()
            result[name] = self.value(depth + 1)
        return result

    def value(self, depth: int) -> object:
        offset = self.position
        kind = self.byte()
        if kind == _INT:
            return struct.unpack_from("<i", self.data, self._need(4))[0]
        if kind == _FLOAT:
            return struct.unpack_from("<f", self.data, self._need(4))[0]
        if kind == _BOOL:
            return self.byte() != 0
        if kind == _STRING:
            return self.string()
        if kind == _OBJECT:
            ident = self.u32()
            flag = self.byte()
            if flag == 0:
                return BodRef(ident)
            if flag != 1:
                raise FormatError(t("error.bod_object_flag", flag=flag, offset=self.position - 1))
            found = self.object(depth + 1)
            self.objects[ident] = found
            return found
        if kind == _REFERENCE:
            return BodRef(self.u32())
        if kind == _CONTAINER:
            size = self.count()
            keyed = self.byte()
            if keyed == 1:
                mapping: dict[object, object] = {}
                for _ in range(size):
                    key = self.value(depth + 1)
                    mapping[key if isinstance(key, (str, int, float, bool)) else repr(key)] = self.value(
                        depth + 1
                    )
                return mapping
            if keyed != 0:
                raise FormatError(t("error.bod_container_flag", flag=keyed, offset=self.position - 1))
            return [self.value(depth + 1) for _ in range(size)]
        if kind == _VECTOR:
            return [self.value(depth + 1) for _ in range(self.count())]
        raise FormatError(t("error.bod_type", kind=kind, offset=offset))
