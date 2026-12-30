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
el de su nodo, y es esta transformación la que las coloca. Ese nodo no siempre
está en el mismo ``.o3d``: puede ser de otro esqueleto (ver `rigs.py`).
"""

from __future__ import annotations

import math
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass

from .bod import CLASS_KEY

Matrix = tuple[tuple[float, float, float, float], ...]
Vector = tuple[float, float, float]
#: (x, y, z, w)
Quaternion = tuple[float, float, float, float]

IDENTITY: Matrix = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)

NODE_CLASS = "Node3D"
VISUAL_CLASSES = ("StaticMeshVisual", "SkinMeshVisual", "ClothVisual")

#: El nodo en el que los clips guardan lo que avanza el personaje. Está en casi
#: todos los esqueletos, suelto y sin nada colgado, y el juego lo lee aparte.
MOTION_NODE = "Node Motion"


@dataclass(frozen=True, slots=True)
class Visual:
    kind: str
    mesh_name: str
    mesh_id: int
    ref_node: str | None


@dataclass(frozen=True, slots=True)
class Node:
    """Un ``Node3D`` del árbol ``Skeleton``: un hueso, un enganche, una cámara…"""

    name: str
    #: Posición del padre en la lista de `skeleton_nodes`; -1 en las raíces.
    parent: int
    position: tuple[float, float, float]
    #: Grados sobre X, Y y Z.
    rotation: tuple[float, float, float]
    #: El hash de su nombre en el archivo, con el que lo citan los ``.anm``.
    name_hash: int | None = None


def visuals(tree: dict) -> list[Visual]:
    """Las mallas que dibuja el objeto, sin las de menos detalle."""
    lower = lower_detail(tree)
    return [visual for visual in _all_visuals(tree) if (visual.mesh_name.casefold(), visual.mesh_id) not in lower]


def lower_detail(tree: dict) -> set[tuple[str, int]]:
    """Las versiones de menos detalle: el nombre de su ``.2`` en minúsculas y su número."""
    found: set[tuple[str, int]] = set()
    for item in tree.get("Visuals") or []:
        if isinstance(item, dict) and isinstance(item.get("MeshName"), str) and isinstance(item.get("LODMeshID"), list):
            name = item["MeshName"].casefold()
            found.update((name, lod) for lod in item["LODMeshID"][1:] if isinstance(lod, int))
    return found


def _all_visuals(tree: dict) -> list[Visual]:
    found: list[Visual] = []
    for item in tree.get("Visuals") or []:
        if not isinstance(item, dict) or item.get(CLASS_KEY) not in VISUAL_CLASSES:
            continue
        name, ident = item.get("MeshName"), item.get("MeshID")
        if not isinstance(name, str) or not isinstance(ident, int):
            continue
        node = item.get("RefNode")
        found.append(Visual(item[CLASS_KEY], name, ident, node if isinstance(node, str) else None))
    return found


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


def skeleton_nodes(tree: dict, hashes: Mapping[str, int] | None = None) -> list[Node]:
    """Los nodos del objeto en una lista, cada uno detrás de su padre.

    El nivel superior es un bosque: junto a la raíz de los huesos cuelgan
    cámaras, enganches de efectos y volúmenes de colisión.
    """
    found: list[Node] = []
    skeleton = tree.get("Skeleton")
    if not isinstance(skeleton, dict):
        return found
    hashes = hashes or {}
    pending = [(child, -1) for child in reversed(skeleton.get("Children") or [])]
    while pending:
        item, parent = pending.pop()
        if not isinstance(item, dict):
            continue
        if item.get(CLASS_KEY) == NODE_CLASS:
            name = item.get("Name")
            name = name if isinstance(name, str) else ""
            found.append(
                Node(name, parent, _vector(item.get("Position")), _vector(item.get("Rotation")), hashes.get(name))
            )
            parent = len(found) - 1
        pending.extend((child, parent) for child in reversed(item.get("Children") or []))
    return found


def ancestry(nodes: Sequence[Node], names: Container[str]) -> set[int]:
    """Las posiciones de esos nodos y de todos los que tienen encima."""
    found: set[int] = set()
    for position, node in enumerate(nodes):
        if node.name in names:
            while position >= 0 and position not in found:
                found.add(position)
                position = nodes[position].parent
    return found


def node_matrix(node: Node) -> Matrix:
    """``T(Position) · Rz · Ry · Rx``: del espacio del nodo al de su padre."""
    x, y, z = node.position
    rx, ry, rz = node.rotation
    matrix: Matrix = ((1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y), (0.0, 0.0, 1.0, z), IDENTITY[3])
    for axis, angle in ((2, rz), (1, ry), (0, rx)):
        if angle:
            matrix = multiply(matrix, _rotation(axis, angle))
    return matrix


def world_matrices(nodes: Sequence[Node]) -> list[Matrix]:
    """La transformación de cada nodo en el espacio del objeto."""
    found: list[Matrix] = []
    for node in nodes:
        local = node_matrix(node)
        found.append(local if node.parent < 0 else multiply(found[node.parent], local))
    return found


def node_transforms(nodes: Sequence[Node]) -> dict[str, Matrix]:
    """Como `world_matrices`, pero por el nombre del nodo."""
    found: dict[str, Matrix] = {}
    for node, matrix in zip(nodes, world_matrices(nodes)):
        if node.name:
            found.setdefault(node.name, matrix)
    return found


def invert(matrix: Matrix) -> Matrix:
    """La inversa de una transformación afín (la última fila es 0, 0, 0, 1)."""
    (a, b, c, x), (d, e, f, y), (g, h, i, z), _last = matrix
    minors = (e * i - f * h, f * g - d * i, d * h - e * g)
    scale = 1.0 / (a * minors[0] + b * minors[1] + c * minors[2])
    rows = (
        (minors[0] * scale, (c * h - b * i) * scale, (b * f - c * e) * scale),
        (minors[1] * scale, (a * i - c * g) * scale, (c * d - a * f) * scale),
        (minors[2] * scale, (b * g - a * h) * scale, (a * e - b * d) * scale),
    )
    return (*((*row, -(row[0] * x + row[1] * y + row[2] * z)) for row in rows), IDENTITY[3])


def multiply_quaternions(a: Quaternion, b: Quaternion) -> Quaternion:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def node_quaternion(node: Node) -> Quaternion:
    """El giro de `node_matrix`, como cuaternión (x, y, z, w)."""
    result: Quaternion = (0.0, 0.0, 0.0, 1.0)
    for axis in (2, 1, 0):
        half = math.radians(node.rotation[axis]) / 2.0
        turn = [0.0, 0.0, 0.0, math.cos(half)]
        turn[axis] = math.sin(half)
        result = multiply_quaternions(result, tuple(turn))
    return result


def decompose(matrix: Matrix) -> tuple[Vector, Quaternion, Vector]:
    """Posición, giro y escala de una matriz rígida, que puede ser un espejo.

    Dos huesos del juego tienen la pose de bind reflejada. El espejo sale como
    una escala de -1 en los tres ejes, que se conserva al encadenar nodos.
    """
    (a, b, c, x), (d, e, f, y), (g, h, i, z), _last = matrix
    mirror = -1.0 if a * (e * i - f * h) + b * (f * g - d * i) + c * (d * h - e * g) < 0 else 1.0
    a, b, c, d, e, f, g, h, i = (value * mirror for value in (a, b, c, d, e, f, g, h, i))
    # Se despeja primero el componente mayor, para no dividir por casi cero.
    if a + e + i > 0:
        turn = (h - f, c - g, d - b, 1.0 + a + e + i)
    elif a >= e and a >= i:
        turn = (1.0 + a - e - i, b + d, c + g, h - f)
    elif e >= i:
        turn = (b + d, 1.0 + e - a - i, f + h, c - g)
    else:
        turn = (c + g, f + h, 1.0 + i - a - e, d - b)
    length = math.sqrt(sum(value * value for value in turn))
    return (x, y, z), tuple(value / length for value in turn), (mirror, mirror, mirror)


def transform_point(matrix: Matrix, point: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = point
    return tuple(matrix[row][0] * x + matrix[row][1] * y + matrix[row][2] * z + matrix[row][3] for row in range(3))


def column_major(matrix: Matrix) -> tuple[float, ...]:
    """Los 16 valores por columnas, como los espera ``glMultMatrixf``."""
    return tuple(matrix[row][column] for column in range(4) for row in range(4))
