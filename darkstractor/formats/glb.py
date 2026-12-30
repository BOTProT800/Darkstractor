# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Escritura de GLB, la forma binaria de glTF 2.0.

Un GLB son 12 bytes de cabecera (``glTF``, versión 2 y tamaño total) y dos
trozos, cada uno con su tamaño y su tipo: el JSON que describe la escena y los
datos binarios. El JSON llega a los datos en dos pasos: un ``bufferView`` es un
tramo de bytes y un ``accessor`` dice qué números hay en él. Todo va alineado a
4 bytes; el JSON se rellena con espacios y los datos, con ceros.

glTF tiene Y arriba y el frente en +Z; el juego, Z arriba y los modelos mirando
a +Y. ``(x, y, z)`` pasa a ``(-x, z, y)``, que es un giro y no un espejo.

Aquí solo están el contenedor y ese cambio de ejes. Qué se mete en él lo deciden
`export_glb.py` y `glb_animation.py`.
"""

from __future__ import annotations

import array
import json
import struct
from collections.abc import Sequence

U8 = 5121
U16 = 5123
U32 = 5125
F32 = 5126

#: Destino de los vértices y el de los índices en un ``bufferView``.
VERTICES = 34962
INDICES = 34963

_ALIGNMENT = 4

#: El eje del juego del que sale cada eje de glTF, y su signo.
AXES = ((0, -1.0), (2, 1.0), (1, 1.0))


def gltf_vector(values: Sequence[float], scale: float = 1.0) -> list[float]:
    return [values[axis] * sign * scale for axis, sign in AXES]


def gltf_quaternion(values: Sequence[float]) -> list[float]:
    # Al cambiar de ejes con un giro, el eje de la rotación gira igual.
    return [*gltf_vector(values), values[3]]


def interleave(columns: Sequence[Sequence[float]]) -> bytes:
    """Los bytes de un ``accessor`` de reales, a partir de una lista por componente."""
    width = len(columns)
    values = array.array("f", bytes(4 * width * len(columns[0])))
    for position, column in enumerate(columns):
        values[position::width] = array.array("f", column)
    return values.tobytes()


class GlbWriter:
    """Va juntando las piezas de la escena y al final las escribe."""

    def __init__(self, generator: str) -> None:
        self.asset = {"version": "2.0", "generator": generator}
        #: Nodos de primer nivel de la escena.
        self.roots: list[int] = []
        self._lists: dict[str, list[dict]] = {
            name: []
            for name in (
                "nodes", "meshes", "skins", "animations", "materials", "textures", "images", "accessors",
                "bufferViews",
            )
        }
        self._chunks: list[bytes] = []
        self._size = 0

    def add(self, kind: str, item: dict) -> int:
        """Añade un elemento a una de las listas de glTF y devuelve su índice."""
        self._lists[kind].append(item)
        return len(self._lists[kind]) - 1

    def add_node(self, item: dict, parent: int | None = None) -> int:
        """Añade un nodo, colgado de ``parent`` o en el primer nivel."""
        index = self.add("nodes", item)
        if parent is None:
            self.roots.append(index)
        else:
            self.node(parent).setdefault("children", []).append(index)
        return index

    def node(self, index: int) -> dict:
        return self._lists["nodes"][index]

    def add_view(self, data: bytes, target: int | None = None) -> int:
        view = {"buffer": 0, "byteOffset": self._size, "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        padding = -len(data) % _ALIGNMENT
        self._chunks.append(data)
        if padding:
            self._chunks.append(bytes(padding))
        self._size += len(data) + padding
        return self.add("bufferViews", view)

    def add_texture(self, png: bytes, name: str) -> int:
        """Incrusta una imagen PNG y devuelve la textura que la usa.

        Sin ``sampler``, glTF la repite en los dos ejes, como el juego.
        """
        image = self.add("images", {"name": name, "mimeType": "image/png", "bufferView": self.add_view(png)})
        return self.add("textures", {"source": image})

    def add_accessor(
        self,
        data: bytes,
        component: int,
        shape: str,
        count: int,
        *,
        target: int | None = None,
        bounds: tuple[Sequence[float], Sequence[float]] | None = None,
    ) -> int:
        """``shape`` es ``SCALAR``, ``VEC2``…; ``bounds``, el mínimo y el máximo."""
        accessor = {
            "bufferView": self.add_view(data, target),
            "componentType": component,
            "count": count,
            "type": shape,
        }
        if bounds is not None:
            accessor["min"], accessor["max"] = (list(values) for values in bounds)
        return self.add("accessors", accessor)

    def chunks(self) -> list[bytes]:
        """El archivo entero, en trozos para escribir uno detrás de otro."""
        document = {"asset": self.asset, "scene": 0, "scenes": [{"nodes": self.roots}]}
        # glTF no admite listas vacías.
        document.update((name, items) for name, items in self._lists.items() if items)
        if self._size:
            document["buffers"] = [{"byteLength": self._size}]
        text = json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        text += b" " * (-len(text) % _ALIGNMENT)
        total = 12 + 8 + len(text) + (8 + self._size if self._size else 0)
        found = [struct.pack("<4sII", b"glTF", 2, total), struct.pack("<I4s", len(text), b"JSON"), text]
        if self._size:
            found += [struct.pack("<I4s", self._size, b"BIN\0"), *self._chunks]
        return found
