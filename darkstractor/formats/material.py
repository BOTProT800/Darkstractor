# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Materiales ``.bmat``: qué textura de color usa cada material.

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
"""

from __future__ import annotations

from .bod import CLASS_KEY

TEXTURE_CLASS = "TextureParameter"

#: Parámetros que llevan la textura de color, por orden de preferencia.
DIFFUSE_PARAMETERS = ("DiffuseMap1", "DiffuseMap")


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
