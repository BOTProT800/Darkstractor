# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Preferencias del usuario, guardadas fuera del repositorio y del juego."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

from .export_glb import TEXTURE_MAX_SIDE, TEXTURE_SIDES
from .i18n import resolve_language

#: Solo se conserva lo que el usuario elige a mano. Cualquier otra clave del
#: archivo se descarta al leer, para que una versión anterior o un fichero
#: manipulado no inyecten estado en la aplicación.
KNOWN_KEYS = frozenset(
    {"game", "output", "auto_unpack", "png", "collision", "language", "glb_scale", "glb_texture_side"}
)

#: Políticas de duplicados, en el orden en que las ofrece la interfaz.
COLLISION_POLICIES = ("rename", "skip", "overwrite")
DEFAULT_COLLISION = "rename"

#: Lo que guardaban las versiones anteriores: la etiqueta española del
#: desplegable en lugar de la política. Se acepta al leer y se convierte.
LEGACY_COLLISION_LABELS = {"Renombrar": "rename", "Omitir": "skip", "Sobrescribir": "overwrite"}


def resolve_collision(value: object) -> str:
    """Normaliza la política de duplicados guardada; lo desconocido pasa a renombrar."""
    if isinstance(value, str):
        if value in COLLISION_POLICIES:
            return value
        if value in LEGACY_COLLISION_LABELS:
            return LEGACY_COLLISION_LABELS[value]
    return DEFAULT_COLLISION


def parse_scale(value: object) -> float | None:
    """Una escala utilizable, o ``None``. Admite la coma decimal de quien escribe."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        scale = float(value.strip().replace(",", ".") if isinstance(value, str) else value)
    except (ValueError, OverflowError):
        return None
    return scale if math.isfinite(scale) and scale > 0 else None


def resolve_texture_side(value: object) -> int:
    """Lado máximo de textura guardado; lo desconocido pasa al de siempre."""
    return value if isinstance(value, int) and value in TEXTURE_SIDES else TEXTURE_MAX_SIDE


def config_path() -> Path:
    base = os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".config"
    return root / "Darkstractor" / "config.json"


def load_settings(path: Path | None = None) -> dict[str, object]:
    """Lee las preferencias; si no hay o están corruptas, devuelve un dict vacío.

    Nunca lanza: que la configuración falle no puede impedir que la aplicación
    arranque.
    """
    try:
        data = json.loads((path or config_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    values = {key: value for key, value in data.items() if key in KNOWN_KEYS}
    # Los valores con vocabulario cerrado salen ya normalizados: quien los lee
    # no tiene que conocer los formatos antiguos ni defenderse de uno inválido.
    if "collision" in values:
        values["collision"] = resolve_collision(values["collision"])
    if "language" in values:
        values["language"] = resolve_language(values["language"])
    if "glb_scale" in values:
        values["glb_scale"] = parse_scale(values["glb_scale"]) or 1.0
    if "glb_texture_side" in values:
        values["glb_texture_side"] = resolve_texture_side(values["glb_texture_side"])
    return values


def save_settings(values: dict[str, object], path: Path | None = None) -> None:
    """Guarda las preferencias. Un fallo de escritura se ignora en silencio."""
    destination = path or config_path()
    temporary = destination.with_name(destination.name + ".partial")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = {key: value for key, value in values.items() if key in KNOWN_KEYS}
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(temporary, destination)
    except OSError:
        temporary.unlink(missing_ok=True)
