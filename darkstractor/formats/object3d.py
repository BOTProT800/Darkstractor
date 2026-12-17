# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Objetos ``.o3d``: qué mallas forman un objeto y dónde va cada una.

Un ``.o3d`` es un árbol BOD (ver `bod.py`) de clase ``Object3D``. Lo que
importa para dibujarlo::

    Object3D
      Skeleton   Skeleton3D { Children [Node3D...] }
      Visuals    lista de StaticMeshVisual, SkinMeshVisual o ClothVisual
      Bodies     física (RigidBody, PhantomBody...), que aquí no se usa

Cada visual nombra un ``.2`` (``MeshName``), una de sus submallas
(``MeshID``) y el nodo del que cuelga (``RefNode``). Los de huesos traen
además ``LODMeshID``: la primera es la propia y las demás, sus versiones de
menos detalle, que no se dibujan aparte.

Los ``Node3D`` tienen ``Name``, ``Position`` (x, y, z), ``Rotation`` (grados)
y ``Children``; ninguno de la instalación trae escala. La transformación de un
nodo es la de su padre por ``T(Position) · Rz · Ry · Rx``, con vectores
columna: primero se gira sobre X, luego sobre Y y luego sobre Z. El convenio se
dedujo comparando, para 2 518 huesos de los personajes, la matriz que sale del
árbol con la inversa de la matriz de bind que guarda el ``.2``: coinciden con
error nulo en la mediana, y ninguno de los otros once órdenes y signos se
acerca.

Las submallas con huesos ya están en el espacio del modelo; las estáticas, en
el de su nodo, y es esta transformación la que las coloca.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .bod import CLASS_KEY

Matrix = tuple[tuple[float, float, float, float], ...]

IDENTITY: Matrix = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)

NODE_CLASS = "Node3D"
VISUAL_CLASSES = ("StaticMeshVisual", "SkinMeshVisual", "ClothVisual")


@dataclass(frozen=True, slots=True)
class Visual:
    kind: str
    mesh_name: str
    mesh_id: int
    ref_node: str | None


def visuals(tree: dict) -> list[Visual]:
    """Las mallas que dibuja el objeto, sin las de menos detalle."""
    found: list[Visual] = []
    lower_detail: set[tuple[str, int]] = set()
    for item in tree.get("Visuals") or []:
        if not isinstance(item, dict) or item.get(CLASS_KEY) not in VISUAL_CLASSES:
            continue
        name, ident = item.get("MeshName"), item.get("MeshID")
        if not isinstance(name, str) or not isinstance(ident, int):
            continue
        node = item.get("RefNode")
        found.append(Visual(item[CLASS_KEY], name, ident, node if isinstance(node, str) else None))
        lods = item.get("LODMeshID")
        if isinstance(lods, list):
            lower_detail.update((name.casefold(), lod) for lod in lods[1:] if isinstance(lod, int))
    return [visual for visual in found if (visual.mesh_name.casefold(), visual.mesh_id) not in lower_detail]


def multiply(a: Matrix, b: Matrix) -> Matrix:
    return tuple(
        tuple(sum(a[row][k] * b[k][column] for k in range(4)) for column in range(4)) for row in range(4)
    )


def _rotation(axis: int, degrees: float) -> Matrix:
    cosine, sine = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    first, second = ((1, 2), (2, 0), (0, 1))[axis]
    rows = [list(row) for row in IDENTITY]
    rows[first][first] = cosine
    rows[first][second] = -sine
    rows[second][first] = sine
    rows[second][second] = cosine
    return tuple(tuple(row) for row in rows)


def _vector(value: object) -> tuple[float, float, float]:
    if isinstance(value, list) and len(value) == 3 and all(isinstance(item, (int, float)) for item in value):
        return (float(value[0]), float(value[1]), float(value[2]))
    return (0.0, 0.0, 0.0)


def node_matrix(node: dict) -> Matrix:
    """``T(Position) · Rz · Ry · Rx`` de un ``Node3D``."""
    x, y, z = _vector(node.get("Position"))
    rx, ry, rz = _vector(node.get("Rotation"))
    matrix: Matrix = ((1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y), (0.0, 0.0, 1.0, z), IDENTITY[3])
    for axis, angle in ((2, rz), (1, ry), (0, rx)):
        if angle:
            matrix = multiply(matrix, _rotation(axis, angle))
    return matrix


def node_transforms(tree: dict) -> dict[str, Matrix]:
    """Transformación de cada nodo del esqueleto en el espacio del objeto."""
    found: dict[str, Matrix] = {}
    skeleton = tree.get("Skeleton")
    if not isinstance(skeleton, dict):
        return found
    pending = [(child, IDENTITY) for child in skeleton.get("Children") or []]
    while pending:
        node, parent = pending.pop()
        if not isinstance(node, dict):
            continue
        world = parent
        if node.get(CLASS_KEY) == NODE_CLASS:
            world = multiply(parent, node_matrix(node))
            name = node.get("Name")
            if isinstance(name, str):
                found.setdefault(name, world)
        pending.extend((child, world) for child in node.get("Children") or [])
    return found


def transform_point(matrix: Matrix, point: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = point
    return tuple(matrix[row][0] * x + matrix[row][1] * y + matrix[row][2] * z + matrix[row][3] for row in range(3))


def column_major(matrix: Matrix) -> tuple[float, ...]:
    """Los 16 valores por columnas, como los espera ``glMultMatrixf``."""
    return tuple(matrix[row][column] for column in range(4) for row in range(4))
