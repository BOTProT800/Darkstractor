# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Lo que se pregunta antes de exportar a GLB: escala, texturas y animaciones.

Las animaciones que valen para el modelo se buscan en un hilo aparte mientras
la ventana ya está abierta, y van apareciendo en la lista. No hay que
esperarlas: sin marcar ninguna, el modelo sale sin animar.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from bisect import insort
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from tkinter import ttk

from .clips import Clip
from .errors import CancelledError
from .export_glb import TEXTURE_SIDES
from .i18n import t
from .service import human_size
from .settings import parse_scale
from .viewer3d import CHECKED, UNCHECKED

#: Ancho al que se parten los textos, en píxeles.
_WRAP = 400
#: Cada cuánto se mira si la búsqueda encontró algo, en milisegundos.
_POLL = 80

#: Animaciones encontradas, cada una con lo que ocupará en el GLB.
Found = Sequence[tuple[Clip, int]]
#: Busca las animaciones y las da según las encuentra; el evento la cancela.
Search = Callable[[threading.Event], Iterable[Found]]


class ExportDialog(tk.Toplevel):
    """Ventana modal; llama a ``on_accept(escala, lado máximo, animaciones)`` y se cierra."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        what: str,
        output: Path,
        scale: float,
        side: int,
        search: Search,
        on_accept: Callable[[float, int, list[Clip]], None],
    ) -> None:
        super().__init__(master)
        self.title(t("export.title"))
        self.configure(bg="#111317")
        self.transient(master.winfo_toplevel())
        self.on_accept = on_accept
        self.scale_var = tk.StringVar(self, value=f"{scale:g}")
        self.error_var = tk.StringVar(self)
        self.filter_var = tk.StringVar(self)
        self.found_var = tk.StringVar(self)
        self.chosen_var = tk.StringVar(self)
        #: Las animaciones de cada paquete, por orden de nombre, y lo que ocupan.
        self.packages: dict[str, list[Clip]] = {}
        self.sizes: dict[Clip, int] = {}
        self.chosen: set[Clip] = set()
        #: Lo que representa cada fila: un clip, o el nombre de un paquete.
        self._rows: dict[str, Clip | str] = {}
        self._cancel = threading.Event()
        self._found: queue.SimpleQueue[Found | Exception | None] = queue.SimpleQueue()

        body = ttk.Frame(self, padding=(20, 16, 20, 16))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        head = ttk.Frame(body)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        ttk.Label(head, text=what, wraplength=2 * _WRAP).pack(anchor="w")
        ttk.Label(head, text=t("export.output", path=output), style="Muted.TLabel", wraplength=2 * _WRAP).pack(
            anchor="w", pady=(2, 0)
        )
        self._build_options(body, side).grid(row=1, column=0, sticky="n", padx=(0, 24))
        self._build_clips(body).grid(row=1, column=1, sticky="nsew")

        footer = ttk.Frame(body)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        self.accept_button = ttk.Button(footer, text=t("export.start"), style="Accent.TButton", command=self.accept)
        self.accept_button.pack(side="right")
        ttk.Button(footer, text=t("gui.cancel"), command=self.destroy).pack(side="right", padx=(0, 8))
        ttk.Label(footer, textvariable=self.error_var, foreground="#ff8f8f", wraplength=_WRAP).pack(side="left")

        self.bind("<Return>", lambda _event: self.accept())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Map>", self._on_map)
        self._show_chosen()
        self._center()
        self._searching = True
        self._show_found()
        threading.Thread(target=self._run, args=(search,), daemon=True).start()
        self._timer = self.after(_POLL, self._collect)

    def _build_options(self, master: tk.Misc, side: int) -> ttk.Frame:
        frame = ttk.Frame(master)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=t("export.scale")).grid(row=0, column=0, sticky="w", padx=(0, 14))
        self.scale_entry = ttk.Entry(frame, textvariable=self.scale_var, width=12)
        self.scale_entry.grid(row=0, column=1, sticky="w")
        ttk.Label(frame, text=t("export.scale_hint"), style="Muted.TLabel", wraplength=_WRAP).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(4, 14)
        )
        ttk.Label(frame, text=t("export.side")).grid(row=2, column=0, sticky="w", padx=(0, 14))
        self.side_box = ttk.Combobox(
            frame,
            values=[f"{option} px" for option in TEXTURE_SIDES],
            state="readonly",
            width=10,
            style="Selector.TCombobox",
        )
        self.side_box.current(TEXTURE_SIDES.index(side))
        self.side_box.grid(row=2, column=1, sticky="w")
        self.side_box.bind("<<ComboboxSelected>>", lambda _event: self.side_box.selection_clear())
        ttk.Label(frame, text=t("export.side_hint"), style="Muted.TLabel", wraplength=_WRAP).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(4, 0)
        )
        return frame

    def _build_clips(self, master: tk.Misc) -> ttk.Frame:
        frame = ttk.Frame(master, style="Panel.TFrame", padding=10)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        head = ttk.Frame(frame, style="Panel.TFrame")
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(head, text=t("export.clips"), style="Section.TLabel").pack(side="left")
        muted = {"background": "#1a1e24", "foreground": "#9299a6"}
        ttk.Label(head, textvariable=self.found_var, **muted).pack(side="right")

        bar = ttk.Frame(frame, style="Panel.TFrame")
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)
        ttk.Label(bar, text=t("gui.filter"), **muted).pack(side="left", padx=(0, 6))
        self.none_button = ttk.Button(bar, text=t("export.clips_none"), width=-6, command=lambda: self._mark(False))
        self.none_button.pack(side="right", padx=(6, 0))
        self.all_button = ttk.Button(bar, text=t("export.clips_all"), width=-6, command=lambda: self._mark(True))
        self.all_button.pack(side="right", padx=(6, 0))
        self.filter_entry = ttk.Entry(bar, textvariable=self.filter_var, width=18)
        self.filter_entry.pack(side="left", fill="x", expand=True)
        self.filter_var.trace_add("write", lambda *_: self._refresh())
        # Quien pulsa Intro al filtrar no está pidiendo que se exporte ya.
        self.filter_entry.bind("<Return>", lambda _event: "break")

        self.tree = ttk.Treeview(frame, columns=("time",), show="tree headings", selectmode="browse", height=10)
        self.tree.heading("#0", text=t("gui.col_name"))
        self.tree.heading("time", text=t("export.clips_time"))
        self.tree.column("#0", width=320)
        self.tree.column("time", width=80, anchor="e", stretch=False)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.grid(row=2, column=0, sticky="nsew")
        scrollbar.grid(row=2, column=1, sticky="ns")
        self.tree.bind("<ButtonRelease-1>", self._on_click)
        self.tree.bind("<space>", self._on_space)
        ttk.Label(frame, textvariable=self.chosen_var, **muted).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        return frame

    def _on_map(self, event: tk.Event) -> None:
        # Solo se puede retener el foco cuando la ventana ya está en pantalla.
        if event.widget is self:
            self.grab_set()
            self.scale_entry.focus_set()
            self.scale_entry.selection_range(0, "end")

    def _center(self) -> None:
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        self.minsize(width, height)
        parent = self.master.winfo_toplevel()
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _run(self, search: Search) -> None:
        """Corre en su hilo: solo deja lo que encuentra en la cola, nunca toca Tk."""
        try:
            for found in search(self._cancel):
                self._found.put(found)
        except CancelledError:
            pass
        except Exception as error:
            self._found.put(error)
        self._found.put(None)

    def _collect(self) -> None:
        """Pasa a la lista lo que haya dejado la búsqueda."""
        news = False
        while not self._found.empty():
            item = self._found.get()
            if item is None:
                self._searching = False
            elif isinstance(item, Exception):
                self.error_var.set(t("export.clips_failed", error=item))
            else:
                news = True
                for clip, size in item:
                    # Al exportar varios modelos, un clip puede valer para más de uno.
                    if clip not in self.sizes:
                        insort(self.packages.setdefault(clip.folder, []), clip, key=lambda own: own.name.casefold())
                    self.sizes[clip] = self.sizes.get(clip, 0) + size
        if news:
            self._refresh()
        self._show_found()
        if self._searching:
            self._timer = self.after(_POLL, self._collect)

    def _refresh(self) -> None:
        """Rehace la lista con lo que pasa el filtro, sin moverla de donde estaba."""
        needle = self.filter_var.get().strip().casefold()
        top = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        self._rows.clear()
        for package, clips in self.packages.items():
            shown = [clip for clip in clips if needle in clip.name.casefold()]
            if not shown:
                continue
            parent = self.tree.insert("", "end", open=True)
            self._rows[parent] = package
            for clip in shown:
                self._rows[self.tree.insert(parent, "end", values=(f"{clip.seconds:.2f} s",))] = clip
        self._show_marks()
        self.tree.yview_moveto(top)

    def _show_marks(self) -> None:
        for row, item in self._rows.items():
            if isinstance(item, Clip):
                kind = f"  ({t('export.clips_additive')})" if item.additive else ""
                self.tree.item(row, text=f"{self._mark_of([item])} {item.name}{kind}")
            else:
                clips = self._shown(row)
                self.tree.item(row, text=f"{self._mark_of(clips)} {item}  ({len(clips):,})")
        self._show_chosen()

    def _mark_of(self, clips: list[Clip]) -> str:
        return CHECKED if self.chosen.issuperset(clips) else UNCHECKED

    def _show_found(self) -> None:
        if self._searching:
            key = "export.clips_searching"
        else:
            key = "export.clips_found" if self.sizes else "export.clips_empty"
        self.found_var.set(t(key, count=len(self.sizes)))

    def _show_chosen(self) -> None:
        if self.chosen:
            size = human_size(sum(self.sizes[clip] for clip in self.chosen))
            self.chosen_var.set(t("export.clips_chosen", count=len(self.chosen), size=size))
        else:
            self.chosen_var.set(t("export.clips_nothing"))

    def _shown(self, row: str) -> list[Clip]:
        """Los clips de una fila: el suyo o, si es un paquete, los que se ven de él."""
        item = self._rows[row]
        return [item] if isinstance(item, Clip) else [self._rows[child] for child in self.tree.get_children(row)]

    def _toggle(self, row: str) -> None:
        clips = self._shown(row)
        if self.chosen.issuperset(clips):
            self.chosen.difference_update(clips)
        else:
            self.chosen.update(clips)
        self._show_marks()

    def _mark(self, chosen: bool) -> None:
        """Marca o desmarca todas las que se ven, que con un filtro no son todas."""
        for row in self.tree.get_children():
            (self.chosen.update if chosen else self.chosen.difference_update)(self._shown(row))
        self._show_marks()

    def _on_click(self, event: tk.Event) -> None:
        row = self.tree.identify_row(event.y)
        # El triángulo de un paquete lo pliega; no es un clic en la fila.
        if row and "indicator" not in self.tree.identify_element(event.x, event.y):
            self._toggle(row)

    def _on_space(self, _event: tk.Event) -> str:
        row = self.tree.focus()
        if row:
            self._toggle(row)
        return "break"

    def destroy(self) -> None:
        self._cancel.set()
        self.after_cancel(self._timer)
        super().destroy()

    def accept(self) -> None:
        scale = parse_scale(self.scale_var.get())
        if scale is None:
            self.error_var.set(t("export.bad_scale"))
            self.scale_entry.focus_set()
            return
        side = TEXTURE_SIDES[self.side_box.current()]
        clips = [clip for found in self.packages.values() for clip in found if clip in self.chosen]
        self.destroy()
        self.on_accept(scale, side, clips)
