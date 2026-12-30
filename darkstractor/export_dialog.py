# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Lo que se pregunta antes de exportar a GLB: la escala y el tamaño de las texturas."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from .export_glb import TEXTURE_SIDES
from .i18n import t
from .settings import parse_scale

#: Ancho al que se parten los textos, en píxeles.
_WRAP = 400


class ExportDialog(tk.Toplevel):
    """Ventana modal; llama a ``on_accept(escala, lado máximo)`` y se cierra."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        what: str,
        output: Path,
        scale: float,
        side: int,
        on_accept: Callable[[float, int], None],
    ) -> None:
        super().__init__(master)
        self.title(t("export.title"))
        self.configure(bg="#111317")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.on_accept = on_accept
        self.scale_var = tk.StringVar(self, value=f"{scale:g}")
        self.error_var = tk.StringVar(self)

        body = ttk.Frame(self, padding=(20, 16, 20, 16))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text=what, wraplength=_WRAP).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(body, text=t("export.output", path=output), style="Muted.TLabel", wraplength=_WRAP).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 14)
        )

        ttk.Label(body, text=t("export.scale")).grid(row=2, column=0, sticky="w", padx=(0, 14))
        self.scale_entry = ttk.Entry(body, textvariable=self.scale_var, width=12)
        self.scale_entry.grid(row=2, column=1, sticky="w")
        ttk.Label(body, text=t("export.scale_hint"), style="Muted.TLabel", wraplength=_WRAP).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(4, 14)
        )

        ttk.Label(body, text=t("export.side")).grid(row=4, column=0, sticky="w", padx=(0, 14))
        self.side_box = ttk.Combobox(
            body,
            values=[f"{option} px" for option in TEXTURE_SIDES],
            state="readonly",
            width=10,
            style="Selector.TCombobox",
        )
        self.side_box.current(TEXTURE_SIDES.index(side))
        self.side_box.grid(row=4, column=1, sticky="w")
        self.side_box.bind("<<ComboboxSelected>>", lambda _event: self.side_box.selection_clear())
        ttk.Label(body, text=t("export.side_hint"), style="Muted.TLabel", wraplength=_WRAP).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(4, 0)
        )

        ttk.Label(body, textvariable=self.error_var, foreground="#ff8f8f", wraplength=_WRAP).grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(10, 0)
        )
        buttons = ttk.Frame(body)
        buttons.grid(row=7, column=0, columnspan=2, sticky="e", pady=(8, 0))
        self.accept_button = ttk.Button(buttons, text=t("export.start"), style="Accent.TButton", command=self.accept)
        self.accept_button.pack(side="right")
        ttk.Button(buttons, text=t("gui.cancel"), command=self.destroy).pack(side="right", padx=(0, 8))

        self.bind("<Return>", lambda _event: self.accept())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Map>", self._on_map)
        self._center()

    def _on_map(self, event: tk.Event) -> None:
        # Solo se puede retener el foco cuando la ventana ya está en pantalla.
        if event.widget is self:
            self.grab_set()
            self.scale_entry.focus_set()
            self.scale_entry.selection_range(0, "end")

    def _center(self) -> None:
        self.update_idletasks()
        parent = self.master.winfo_toplevel()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def accept(self) -> None:
        scale = parse_scale(self.scale_var.get())
        if scale is None:
            self.error_var.set(t("export.bad_scale"))
            self.scale_entry.focus_set()
            return
        side = TEXTURE_SIDES[self.side_box.current()]
        self.destroy()
        self.on_accept(scale, side)
