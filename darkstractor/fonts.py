# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Fuentes de la interfaz según el idioma activo.

Segoe UI no tiene ideogramas. Tk los dibuja igualmente con una fuente de
respaldo, pero el enlace de fuentes de Windows para Segoe UI prueba antes las
japonesas (Meiryo UI, MS UI Gothic) que las chinas: un texto en chino
simplificado saldría con formas japonesas mezcladas con otras fuentes. Por eso
un idioma que lo necesita nombra sus familias y la interfaz entera cambia a
ellas.

Son fuentes con nombre de Tk: los estilos y los widgets las referencian, así
que al cambiar la familia se repinta todo, ventanas de vista previa incluidas,
sin reconfigurar widget a widget.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Collection
from dataclasses import dataclass
from tkinter import font as tkfont


@dataclass(frozen=True)
class FontSet:
    """Familias de un idioma: texto normal, texto destacado y registro."""

    regular: str
    strong: str
    #: Segoe UI tiene una familia seminegrita aparte, con peso normal; las
    #: familias que no la tienen destacan con la negrita de la normal.
    strong_weight: str
    mono: str


#: Las familias de siempre, para los idiomas de escritura latina.
LATIN = FontSet(regular="Segoe UI", strong="Segoe UI Semibold", strong_weight="normal", mono="Cascadia Mono")

#: Idiomas que no se leen bien con `LATIN`. Un idioma puede figurar aquí antes
#: de tener catálogo: mientras no esté en `SUPPORTED_LANGUAGES` no se elige.
FONT_SETS: dict[str, FontSet] = {
    # Microsoft YaHei UI viene con Windows 10 y 11 y dibuja el chino
    # simplificado con sus formas propias. No tiene seminegrita ni versión
    # monoespaciada: el destacado va en negrita y el registro usa la misma.
    "zh-Hans": FontSet(
        regular="Microsoft YaHei UI",
        strong="Microsoft YaHei UI",
        strong_weight="bold",
        mono="Microsoft YaHei UI",
    ),
}

#: Fuentes estándar de Tk de los widgets sin fuente propia: casillas, filas de
#: las listas, campos de texto y la lista que despliegan los desplegables.
STANDARD_FONTS = ("TkDefaultFont", "TkTextFont")


def font_set(language: str, installed: Collection[str]) -> FontSet:
    """Familias de ``language``: `LATIN` si no tiene propias o falta alguna."""
    chosen = FONT_SETS.get(language)
    if chosen is None or any(family not in installed for family in (chosen.regular, chosen.strong, chosen.mono)):
        return LATIN
    return chosen


class UiFonts:
    """Fuentes con nombre de la aplicación; `apply` las pasa a otro idioma."""

    def __init__(self, root: tk.Misc) -> None:
        self._root = root
        self._installed = frozenset(tkfont.families(root))
        self.body = tkfont.Font(root, size=10)
        self.strong = tkfont.Font(root, size=10)
        self.title = tkfont.Font(root, size=22)
        self.heading = tkfont.Font(root, size=9)
        self._standard = {name: tkfont.nametofont(name, root) for name in STANDARD_FONTS}
        #: Las familias que traía Tk, para devolvérselas al volver a `LATIN`.
        self._standard_families = {name: font.cget("family") for name, font in self._standard.items()}
        #: Una fuente de registro por familia, compartida por los idiomas que la usan.
        self._log_fonts: dict[str, tkfont.Font] = {}

    def apply(self, language: str) -> FontSet:
        """Cambia la familia de todas las fuentes y devuelve las elegidas."""
        chosen = font_set(language, self._installed)
        self.body.configure(family=chosen.regular)
        for font in (self.strong, self.title, self.heading):
            font.configure(family=chosen.strong, weight=chosen.strong_weight)
        for name, font in self._standard.items():
            font.configure(family=self._standard_families[name] if chosen == LATIN else chosen.regular)
        return chosen

    def log_font(self, language: str) -> tkfont.Font:
        """Fuente para las líneas del registro escritas en ``language``.

        Las líneas se quedan en el idioma en que se escribieron, así que cada
        una conserva también su fuente: un texto chino no cae en la de
        respaldo de Cascadia Mono al volver al inglés.
        """
        family = font_set(language, self._installed).mono
        if family not in self._log_fonts:
            self._log_fonts[family] = tkfont.Font(self._root, family=family, size=9)
        return self._log_fonts[family]
