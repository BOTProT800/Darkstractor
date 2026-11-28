# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Exportación de un modelo ``.2`` a Wavefront OBJ y su ``.mtl``.

OBJ es texto: ``v`` posiciones, ``vt`` coordenadas de textura, ``vn``
normales y ``f`` caras con índices desde 1, que se reparten en grupos
(``g``) y cambian de material con ``usemtl``. El ``.mtl`` define cada
material con ``newmtl`` y su textura de color con ``map_Kd``.

Lo que se cambia al pasar del juego a OBJ, medido sobre la instalación:

- El juego tiene Z arriba y OBJ, Y. ``(x, y, z)`` pasa a ``(x, z, -y)``, un
  giro de -90° sobre X que conserva la quiralidad: el modelo no sale en espejo.
  Se comprobó con la cabeza de Death, que mira hacia +Y y tiene el ojo derecho
  en +X, como corresponde a un sistema dextrógiro con Z arriba.
- Los triángulos del juego van en sentido horario visto desde fuera (lo que
  dice su normal) y OBJ los quiere antihorarios: se invierte el orden.
- La V del juego se lee con repetición, ``V de D3D = V + 1``, y OBJ la cuenta
  desde abajo: ``V de OBJ = 1 - V de D3D = -V``.

Cada submalla va en su propio objeto y grupo, con el nombre del modelo y su
número, y cada tramo de material lleva su ``usemtl``. Los valores no finitos
(alguna UV de escenario) se escriben como 0 para no romper los importadores.
"""

from __future__ import annotations

import array
import math
import re
from collections.abc import Iterable, Mapping
from threading import Event
from typing import TextIO

from .. import __version__
from ..errors import CancelledError
from ..i18n import t
from .model import Model

#: Lo que no puede ir en un nombre de OBJ o MTL, que se separan por espacios.
_UNSAFE_TOKEN = re.compile(r"[\s\x00-\x1f]+")


def obj_token(text: str) -> str:
    """Nombre utilizable como palabra de OBJ: sin espacios ni controles."""
    return _UNSAFE_TOKEN.sub("_", text.strip()) or "sin_nombre"


def _finite(values: Iterable[float]) -> list[float] | array.array:
    if all(map(math.isfinite, values)):
        return values
    return [value if math.isfinite(value) else 0.0 for value in values]


def write_obj(
    model: Model,
    stream: TextIO,
    *,
    label: str,
    mtllib: str | None = None,
    cancel: Event | None = None,
) -> None:
    """Escribe el modelo como OBJ. ``label`` da nombre a los grupos."""
    stream.write(f"# Darkstractor {__version__}: {label}\n")
    stream.write(
        f"# {len(model.submeshes)} submeshes, {model.vertex_count} vertices, "
        f"{model.triangle_count} triangles\n"
    )
    if mtllib:
        stream.write(f"mtllib {mtllib}\n")
    base = 1
    group = obj_token(label)
    for number, submesh in enumerate(model.submeshes):
        if cancel and cancel.is_set():
            raise CancelledError(t("error.extraction_cancelled"))
        count = submesh.vertex_count
        name = f"{group}_{number:02d}"
        stream.write(f"o {name}\ng {name}\n")
        if not count:
            continue
        x, y, z = (_finite(submesh.positions.column(axis)[:count]) for axis in range(3))
        stream.write("".join("v %.7g %.7g %.7g\n" % (a, c, -b) for a, b, c in zip(x, y, z)))
        u, v = (_finite(submesh.uvs.column(axis)[:count]) for axis in range(2))
        stream.write("".join("vt %.7g %.7g\n" % (a, -b) for a, b in zip(u, v)))
        x, y, z = (_finite(submesh.normals.column(axis)[:count]) for axis in range(3))
        stream.write("".join("vn %.7g %.7g %.7g\n" % (a, c, -b) for a, b, c in zip(x, y, z)))

        indices = array.array("H", submesh.indices)
        ranges = [(item.name, item.first_index, item.index_count) for item in submesh.materials]
        if not ranges:
            ranges = [(None, 0, len(indices))]
        for material, first, size in ranges:
            if material is not None:
                stream.write(f"usemtl {obj_token(material)}\n")
            lines = []
            for corner in range(first, first + size - size % 3, 3):
                a = indices[corner] + base
                b = indices[corner + 1] + base
                c = indices[corner + 2] + base
                lines.append("f %d/%d/%d %d/%d/%d %d/%d/%d\n" % (a, a, a, c, c, c, b, b, b))
            stream.write("".join(lines))
        base += count


def write_mtl(textures: Mapping[str, str | None], stream: TextIO) -> None:
    """Escribe un material por nombre, con su textura de color si se conoce."""
    stream.write(f"# Darkstractor {__version__}\n")
    written: set[str] = set()
    for material, texture in textures.items():
        name = obj_token(material)
        if name in written:
            continue
        written.add(name)
        stream.write(f"\nnewmtl {name}\nKa 0 0 0\nKs 0 0 0\nd 1\nillum 1\n")
        if texture:
            stream.write(f"Kd 1 1 1\nmap_Kd {texture}\n")
        else:
            stream.write("Kd 0.8 0.8 0.8\n")
