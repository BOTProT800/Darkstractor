# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""La lista de huesos del visor 3D, en árbol: cada uno, debajo de su padre.

Enseña el esqueleto que encontró `export_glb.scene_skeleton`: por defecto, los
huesos que usa el modelo y los que tienen encima; con «Esqueleto entero», también
los demás. Los que el modelo no usa van en gris, como en la vista.

No sabe nada de OpenGL: cuando cambia lo que se enseña o el hueso elegido avisa
al visor, que lo lee de `BoneList.visible` y `BoneList.chosen`.
"""

from __future__ import annotations

import tkinter as tk
from collections import Counter
from collections.abc import Callable, Collection
from tkinter import font as tkfont
from tkinter import ttk

from .export_glb import SceneSkeleton
from .i18n import t

#: Sangría de cada nivel, en píxeles: hay esqueletos de 29.
INDENT = 12
#: Lo que ocupan en una fila el triángulo de plegar y los márgenes.
_ROW_MARGIN = 28


class BoneList(ttk.Frame):
    """El panel: el recuento, la casilla y el árbol."""

    def __init__(self, master: tk.Misc, *, on_change: Callable[[], None]) -> None:
        super().__init__(master, style="Panel.TFrame", padding=(0, 8, 0, 0))
        self.skeleton: SceneSkeleton | None = None
        #: Posición del hueso elegido en el esqueleto, o ``None``.
        self.chosen: int | None = None
        self._on_change = on_change
        self.whole_var = tk.BooleanVar(self)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        head = ttk.Frame(self, style="Panel.TFrame")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.count_label = ttk.Label(head, style="Section.TLabel")
        self.count_label.pack(side="left")
        self.whole_check = ttk.Checkbutton(
            head, style="Panel.TCheckbutton", variable=self.whole_var, command=self._change_filter
        )
        self.whole_check.pack(side="right")
        self.tree = ttk.Treeview(self, show="tree", selectmode="browse", style="Bones.Treeview", height=10)
        self.tree.tag_configure("other", foreground="#7d8695")
        self.tree.grid(row=1, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        horizontal.grid(row=2, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        #: La letra de las filas, para saber cuánto ocupan.
        self._font = tkfont.nametofont(ttk.Style(self).lookup("Bones.Treeview", "font") or "TkDefaultFont", self)

    @property
    def visible(self) -> Collection[int]:
        """Posiciones de los huesos que se enseñan, en la lista y en la vista."""
        if self.skeleton is None:
            return ()
        return range(len(self.skeleton.joints)) if self.whole_var.get() else self.skeleton.shown

    def show(self, skeleton: SceneSkeleton | None) -> None:
        """Enseña otro esqueleto desde el principio, sin nada elegido.

        Con ``None``, que es mientras se busca, la lista se queda vacía.
        """
        self.tree.delete(*self.tree.get_children())
        self.skeleton, self.chosen = skeleton, None
        self._fill()
        self.tree.yview_moveto(0)
        self.tree.xview_moveto(0)

    def choose(self, position: int | None) -> None:
        """Elige un hueso y lleva la lista hasta su fila; con ``None``, ninguno."""
        if position is None:
            self.tree.selection_set(())
            return
        row = str(position)
        self.tree.selection_set(row)
        self.tree.focus(row)
        self.tree.see(row)
        # `see` no mueve la lista de lado, y el nombre de un hueso hondo puede
        # empezar fuera de lo que se ve.
        left, right = self._extent(position)
        width = self.tree.column("#0", "width")
        start, end = (edge * width for edge in self.tree.xview())
        if left < start or right > end:
            self.tree.xview_moveto(left / width)

    def apply_language(self) -> None:
        """Cambia los textos; las filas, lo plegado y lo elegido siguen igual."""
        self.whole_check.configure(text=t("viewer.whole_skeleton"))
        self._fill()

    def _fill(self) -> None:
        """Pone y quita filas hasta dejar las de `visible`, sin tocar las demás."""
        if self.skeleton is None:
            self.count_label.configure(text=t("viewer.finding_bones"))
            return
        joints, visible = self.skeleton.joints, self.visible
        rows = [str(position) for position in range(len(joints)) if position not in visible]
        self.tree.delete(*filter(self.tree.exists, rows))
        siblings: Counter[int] = Counter()
        for position in sorted(visible):
            joint = joints[position]
            if not self.tree.exists(str(position)):
                self.tree.insert(
                    str(joint.parent) if joint.parent >= 0 else "", siblings[joint.parent], iid=str(position),
                    text=joint.name or "—", open=True, tags=() if position in self.skeleton.used else ("other",),
                )
            siblings[joint.parent] += 1
        # Con ese ancho mínimo, lo que no quepa se ve con la barra horizontal.
        width = max((self._extent(position)[1] for position in visible), default=0)
        self.tree.column("#0", width=width, minwidth=width)
        self.count_label.configure(text=t("viewer.bones", shown=len(visible), total=len(joints)))

    def _extent(self, position: int) -> tuple[int, int]:
        """Dónde empieza y dónde acaba una fila, en píxeles desde el borde izquierdo."""
        left = INDENT * len(self.skeleton.above(position))
        return left, left + _ROW_MARGIN + self._font.measure(self.skeleton.joints[position].name or "—")

    def _change_filter(self) -> None:
        self._fill()
        if self.chosen not in self.visible:
            self.chosen = None
        self._on_change()

    def _on_select(self, _event: tk.Event) -> None:
        rows = self.tree.selection()
        chosen = int(rows[0]) if rows else None
        if chosen != self.chosen:
            self.chosen = chosen
            self._on_change()
