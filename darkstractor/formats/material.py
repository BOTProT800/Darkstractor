# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Materiales ``.bmat``: qué texturas usa cada material y cómo se dibuja.

Un ``.bmat`` es un árbol BOD (ver `bod.py`) cuya raíz es de clase
``Material``::

    Material
      Name        "Base_MaskA01"
      ShaderName  "d2_character"
      Parameters  mapa nombre -> parámetro
        "DiffuseMap1"    TextureParameter { Value "Base_Mask_Diff", ... }
        "SpecularMap1"   TextureParameter { Value "base_mask_spec", ... }
        "NormalMap1"     TextureParameter { Value "base_mask_norm", ... }
        "SpecularColor1" Vector4Parameter { Value [1, 1, 1, 1] }

El ``Value`` de un ``TextureParameter`` es el nombre de un miembro DDS, sin
extensión, que suele ir en el mismo paquete que el material. En la instalación
el color va en ``DiffuseMap1`` en 18 849 materiales y en ``DiffuseMap`` en
848; ``DiffuseMap2`` es una segunda capa que se mezcla encima.

El mapa de normales va en ``NormalMap1``, o en ``NormalMap`` en los que no lo
tienen. ``NormalDetail`` es otra cosa: un grano que se repite muchas veces.

El material puede traer además ``CullMode``: 0 dibuja las dos caras y 1, solo la
de fuera, que es lo normal. Lo que significa cada valor se dedujo de a quién se
le pone: el 0 lo llevan ``Z2_jailer_dubl_sided``, ``skel_Melee_TwoSided``, las
telas, las plumas y los toldos; el 1, calcomanías y rótulos sobre paredes.
"""

from __future__ import annotations

from .bod import CLASS_KEY

TEXTURE_CLASS = "TextureParameter"

#: Parámetros que llevan la textura de color, por orden de preferencia.
DIFFUSE_PARAMETERS = ("DiffuseMap1", "DiffuseMap")

#: Los que llevan el mapa de normales, por orden de preferencia.
NORMAL_PARAMETERS = ("NormalMap1", "NormalMap")

#: Valor de ``CullMode`` con el que se dibujan las dos caras.
CULL_NONE = 0


def texture_parameters(tree: dict) -> dict[str, str]:
    """Nombre de cada parámetro de textura y el de la textura a la que apunta."""
    parameters = tree.get("Parameters")
    if not isinstance(parameters, dict):
        return {}
    found: dict[str, str] = {}
    for name, parameter in parameters.items():
        if (
            isinstance(name, str)
            and isinstance(parameter, dict)
            and parameter.get(CLASS_KEY) == TEXTURE_CLASS
            and isinstance(parameter.get("Value"), str)
            and parameter["Value"]
        ):
            found[name] = parameter["Value"]
    return found


def diffuse_texture(tree: dict) -> str | None:
    """Nombre de la textura de color del material, o ``None`` si no tiene.

    Si no hay ninguno de `DIFFUSE_PARAMETERS`, vale el primer parámetro de
    textura cuyo nombre empiece por ``Diffuse``.
    """
    textures = texture_parameters(tree)
    for name in DIFFUSE_PARAMETERS:
        if name in textures:
            return textures[name]
    for name, texture in textures.items():
        if name.casefold().startswith("diffuse"):
            return texture
    return None


def normal_texture(tree: dict) -> str | None:
    """Nombre del mapa de normales del material, o ``None`` si no tiene."""
    textures = texture_parameters(tree)
    return next((textures[name] for name in NORMAL_PARAMETERS if name in textures), None)


def is_two_sided(tree: dict) -> bool:
    """Si el material se ve por las dos caras: una tela, una pluma, un ala."""
    shader = tree.get("ShaderName")
    if isinstance(shader, str) and "2sided" in shader.casefold():
        return True
    cull = tree.get("CullMode")
    return isinstance(cull, int) and cull == CULL_NONE
