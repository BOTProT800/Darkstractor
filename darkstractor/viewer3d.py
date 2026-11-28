# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Ventana que dibuja un modelo o un objeto con OpenGL 1.1.

Funciona como `preview.ImageWindow`: se reutiliza para el siguiente modelo,
se oculta en lugar de cerrarse y cambia de idioma con `apply_language`.

Los búferes del ``.2`` llegan a OpenGL tal como están en el archivo:
``glVertexPointer``, ``glNormalPointer`` y ``glTexCoordPointer`` reciben la
dirección de los bytes y su paso, y ``glDrawElements`` los índices u16. Cada
tramo de material se compila una vez en una *display list*, así que girar el
modelo no vuelve a pasar por Python ni a copiar los vértices.

El juego tiene Z arriba y sus triángulos en sentido horario visto desde
fuera, de ahí el giro de -90° sobre X y ``glFrontFace(GL_CW)``. La luz va
pegada a la cámara y es de doble cara: las mechas de pelo y las capas son
planos sin espesor y se ven por los dos lados.
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

from . import gl
from .i18n import t
from .scene import Scene

BACKGROUND = "#0f1216"
_CLEAR = (0x0F / 255, 0x12 / 255, 0x16 / 255)
FIELD_OF_VIEW = 35.0
#: Vista inicial: de frente (el juego mira hacia +Y), algo girada y desde arriba.
DEFAULT_YAW = 200.0
DEFAULT_PITCH = 12.0
#: Grados por píxel al girar y factor de la rueda por cada paso.
ROTATE_SPEED = 0.4
ZOOM_STEP = 0.85
CHECKED, UNCHECKED = "☑", "☐"
SOLID_COLOUR = (0.78, 0.78, 0.76)
WIRE_COLOUR = (0.55, 0.85, 0.65)


class ModelWindow(tk.Toplevel):
    """Visor de un modelo. Se reutiliza para los siguientes que se abran."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.geometry("1080x720")
        self.minsize(560, 380)
        self.configure(bg="#111317")

        self.context: gl.Context | None = None
        self.scene: Scene | None = None
        self.visible: list[bool] = []
        #: Por pieza, la display list de cada tramo de material. Si OpenGL no
        #: pudo reservarlas, queda vacío y se dibuja directamente.
        self.lists: list[list[int]] = []
        self.list_base = 0
        self.list_count = 0
        self.wireframe = False
        self.yaw = DEFAULT_YAW
        self.pitch = DEFAULT_PITCH
        self.distance = 10.0
        self.radius = 1.0
        self.center = (0.0, 0.0, 0.0)
        self.pan = (0.0, 0.0)
        self._drag: tuple[int, int] | None = None
        self._redraw_pending = False
        self.info_var = tk.StringVar(self)
        self.renderer_var = tk.StringVar(self)

        bar = ttk.Frame(self, style="Panel.TFrame", padding=(10, 8))
        bar.pack(fill="x")
        self.frame_button = ttk.Button(bar, command=self.frame)
        self.frame_button.pack(side="left")
        self.mode_button = ttk.Button(bar, command=self.toggle_wireframe)
        self.mode_button.pack(side="left", padx=(8, 0))
        self.hint_label = ttk.Label(bar, background="#1a1e24", foreground="#9299a6")
        self.hint_label.pack(side="right")

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        # Fondo vacío: Tk no repinta encima de lo que dibuja OpenGL.
        self.surface = tk.Frame(body, background="", width=760, height=560, takefocus=1)
        side = ttk.Frame(body, style="Panel.TFrame", padding=(8, 0, 0, 0))
        body.add(self.surface, weight=4)
        body.add(side, weight=1)

        self.parts_label = ttk.Label(side, background="#1a1e24", foreground="#aeb5c0", font=("Segoe UI Semibold", 9))
        self.parts_label.pack(anchor="w", pady=(0, 6))
        parts_frame = ttk.Frame(side, style="Panel.TFrame")
        parts_frame.pack(fill="both", expand=True)
        self.parts = ttk.Treeview(parts_frame, columns=("vertices", "triangles"), show="tree headings", selectmode="browse")
        self.parts.column("#0", width=210)
        self.parts.column("vertices", width=70, anchor="e")
        self.parts.column("triangles", width=70, anchor="e")
        scrollbar = ttk.Scrollbar(parts_frame, orient="vertical", command=self.parts.yview)
        self.parts.configure(yscrollcommand=scrollbar.set)
        self.parts.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.parts.bind("<ButtonRelease-1>", self._on_part_click)
        self.parts.bind("<space>", self._on_part_key)

        footer = ttk.Frame(self, padding=(12, 0, 12, 10))
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.info_var, style="Muted.TLabel").pack(side="left")
        ttk.Label(footer, textvariable=self.renderer_var, style="Muted.TLabel").pack(side="right")

        self.surface.bind("<Configure>", lambda _event: self.redraw())
        self.surface.bind("<Expose>", lambda _event: self.redraw())
        self.surface.bind("<ButtonPress-1>", self._start_drag)
        self.surface.bind("<ButtonPress-3>", self._start_drag)
        self.surface.bind("<B1-Motion>", self._rotate)
        self.surface.bind("<B3-Motion>", self._move)
        self.surface.bind("<ButtonRelease-1>", self._end_drag)
        self.surface.bind("<ButtonRelease-3>", self._end_drag)
        # En Windows la rueda va al widget con el foco, no al que está bajo el
        # puntero: se escucha en la ventana y se mira dónde está el ratón.
        self.bind("<MouseWheel>", self._zoom)
        self.bind("<Escape>", lambda _event: self.withdraw())
        self.protocol("WM_DELETE_WINDOW", self.withdraw)
        self.apply_language()

    # Textos.

    def apply_language(self) -> None:
        """Reasigna los textos al idioma activo sin tocar la vista."""
        self._update_title()
        self.frame_button.configure(text=t("viewer.frame"))
        self.mode_button.configure(text=t("viewer.solid" if self.wireframe else "viewer.wireframe"))
        self.hint_label.configure(text=t("viewer.hint"))
        self.parts_label.configure(text=t("viewer.parts"))
        self.parts.heading("#0", text=t("viewer.col_part"))
        self.parts.heading("vertices", text=t("viewer.col_vertices"))
        self.parts.heading("triangles", text=t("viewer.col_triangles"))
        self._update_info()

    def _update_title(self) -> None:
        name = self.scene.name if self.scene else ""
        self.title(t("viewer.title_named", name=name) if name else t("viewer.title"))

    def _update_info(self) -> None:
        if self.context is not None:
            self.renderer_var.set(t("viewer.renderer", renderer=self.context.renderer or "?"))
        if self.scene is None:
            self.info_var.set("")
            return
        shown = [part for part, visible in zip(self.scene.parts, self.visible) if visible]
        vertices = sum(part.submesh.vertex_count for part in shown)
        triangles = sum(part.submesh.triangle_count for part in shown)
        if len(shown) == len(self.scene.parts):
            text = t("viewer.counts", vertices=vertices, triangles=triangles)
        else:
            text = t(
                "viewer.counts_hidden",
                vertices=vertices,
                triangles=triangles,
                total_vertices=self.scene.vertex_count,
                total_triangles=self.scene.triangle_count,
            )
        if self.scene.missing:
            text += "  •  " + t("viewer.missing", count=len(self.scene.missing))
        self.info_var.set(text)

    # Contexto y escena.

    def ensure_context(self) -> gl.Context:
        """Crea el contexto la primera vez; lanza `gl.GLUnavailable` si no se puede."""
        if self.context is None:
            self.update_idletasks()
            self.context = gl.Context(self.surface.winfo_id())
            self._setup_gl()
            self._update_info()
        return self.context

    def _setup_gl(self) -> None:
        g = self.context.gl
        g.glClearColor(*_CLEAR, 1.0)
        g.glEnable(gl.GL_DEPTH_TEST)
        g.glDepthFunc(gl.GL_LEQUAL)
        g.glShadeModel(gl.GL_SMOOTH)
        g.glFrontFace(gl.GL_CW)
        g.glEnable(gl.GL_NORMALIZE)
        g.glEnable(gl.GL_LIGHT0)
        g.glLightfv(gl.GL_LIGHT0, gl.GL_DIFFUSE, gl.floats(0.85, 0.85, 0.85, 1.0))
        g.glLightfv(gl.GL_LIGHT0, gl.GL_AMBIENT, gl.floats(0.0, 0.0, 0.0, 1.0))
        g.glLightModelfv(gl.GL_LIGHT_MODEL_AMBIENT, gl.floats(0.32, 0.32, 0.34, 1.0))
        g.glLightModeli(gl.GL_LIGHT_MODEL_TWO_SIDE, 1)
        g.glColorMaterial(gl.GL_FRONT_AND_BACK, gl.GL_AMBIENT_AND_DIFFUSE)
        g.glEnable(gl.GL_COLOR_MATERIAL)

    def show(self, scene: Scene) -> None:
        """Carga una escena, la encuadra y deja la ventana al frente.

        Puede lanzar `gl.GLUnavailable` si es la primera vez y no hay OpenGL.
        """
        self.deiconify()
        self.lift()
        context = self.ensure_context()
        context.make_current()
        self._forget_scene()
        self.scene = scene
        self.visible = [True] * len(scene.parts)
        self._compile()
        self.parts.delete(*self.parts.get_children())
        for index, part in enumerate(scene.parts):
            self.parts.insert(
                "", "end", iid=str(index), text=f"{CHECKED} {part.label}",
                values=(f"{part.submesh.vertex_count:,}", f"{part.submesh.triangle_count:,}"),
            )
        self._update_title()
        self._update_info()
        self.frame()

    def _forget_scene(self) -> None:
        if self.context is not None and self.list_count:
            self.context.make_current()
            self.context.gl.glDeleteLists(self.list_base, self.list_count)
        self.list_base = self.list_count = 0
        self.lists = []
        self.scene = None

    def _ranges(self, part) -> list[tuple[int, int]]:
        submesh = part.submesh
        ranges = [(item.first_index, item.index_count) for item in submesh.materials]
        return ranges or [(0, len(submesh.indices) // 2)]

    def _bind_arrays(self, part) -> None:
        g = self.context.gl
        submesh = part.submesh
        g.glVertexPointer(3, gl.GL_FLOAT, submesh.positions.stride, gl.address(submesh.positions.data))
        g.glNormalPointer(gl.GL_FLOAT, submesh.normals.stride, gl.address(submesh.normals.data))
        g.glTexCoordPointer(2, gl.GL_FLOAT, submesh.uvs.stride, gl.address(submesh.uvs.data))

    def _draw_range(self, part, first: int, count: int) -> None:
        self.context.gl.glDrawElements(
            gl.GL_TRIANGLES, count, gl.GL_UNSIGNED_SHORT, gl.address(part.submesh.indices) + 2 * first
        )

    def _compile(self) -> None:
        """Una display list por tramo de material, con los búferes tal cual."""
        g = self.context.gl
        total = sum(len(self._ranges(part)) for part in self.scene.parts)
        base = g.glGenLists(total) if total else 0
        if not base:
            self.lists = [[] for _part in self.scene.parts]
            return
        self.list_base, self.list_count = base, total
        self._enable_arrays(True)
        cursor = base
        for part in self.scene.parts:
            self._bind_arrays(part)
            ids = []
            for first, count in self._ranges(part):
                g.glNewList(cursor, gl.GL_COMPILE)
                if part.submesh.vertex_count and count:
                    self._draw_range(part, first, count)
                g.glEndList()
                ids.append(cursor)
                cursor += 1
            self.lists.append(ids)
        self._enable_arrays(False)

    def _enable_arrays(self, enable: bool) -> None:
        g = self.context.gl
        switch = g.glEnableClientState if enable else g.glDisableClientState
        for array in (gl.GL_VERTEX_ARRAY, gl.GL_NORMAL_ARRAY, gl.GL_TEXTURE_COORD_ARRAY):
            switch(array)

    # Vista.

    def frame(self) -> None:
        """Encuadra lo visible y vuelve a la vista inicial."""
        boxes = []
        if self.scene is not None:
            boxes = [part.bounds for part, visible in zip(self.scene.parts, self.visible) if visible and part.bounds]
            if not boxes:
                boxes = [part.bounds for part in self.scene.parts if part.bounds]
        if boxes:
            low = [min(box[axis] for box in boxes) for axis in range(3)]
            high = [max(box[axis + 3] for box in boxes) for axis in range(3)]
            self.center = tuple((low[axis] + high[axis]) / 2 for axis in range(3))
            self.radius = max(math.dist(low, high) / 2, 1e-3)
        else:
            self.center, self.radius = (0.0, 0.0, 0.0), 1.0
        self.distance = self.radius / math.sin(math.radians(FIELD_OF_VIEW / 2)) * 1.05
        self.yaw, self.pitch, self.pan = DEFAULT_YAW, DEFAULT_PITCH, (0.0, 0.0)
        self.redraw()

    def toggle_wireframe(self) -> None:
        self.wireframe = not self.wireframe
        self.mode_button.configure(text=t("viewer.solid" if self.wireframe else "viewer.wireframe"))
        self.redraw()

    def set_visible(self, index: int, visible: bool) -> None:
        if self.scene is None or not 0 <= index < len(self.visible):
            return
        self.visible[index] = visible
        label = self.scene.parts[index].label
        self.parts.item(str(index), text=f"{CHECKED if visible else UNCHECKED} {label}")
        self._update_info()
        self.redraw()

    def _on_part_click(self, event) -> None:
        row = self.parts.identify_row(event.y)
        if row and self.parts.identify_region(event.x, event.y) in ("tree", "cell"):
            index = int(row)
            self.set_visible(index, not self.visible[index])

    def _on_part_key(self, _event) -> None:
        for row in self.parts.selection():
            index = int(row)
            self.set_visible(index, not self.visible[index])

    def _start_drag(self, event) -> None:
        self.surface.focus_set()
        self._drag = (event.x, event.y)

    def _end_drag(self, _event) -> None:
        self._drag = None

    def _delta(self, event) -> tuple[int, int]:
        start = self._drag or (event.x, event.y)
        self._drag = (event.x, event.y)
        return event.x - start[0], event.y - start[1]

    def _rotate(self, event) -> None:
        dx, dy = self._delta(event)
        self.yaw = (self.yaw + dx * ROTATE_SPEED) % 360
        self.pitch = max(-90.0, min(90.0, self.pitch + dy * ROTATE_SPEED))
        self.redraw()

    def _move(self, event) -> None:
        dx, dy = self._delta(event)
        height = max(self.surface.winfo_height(), 1)
        per_pixel = 2 * self.distance * math.tan(math.radians(FIELD_OF_VIEW / 2)) / height
        self.pan = (self.pan[0] + dx * per_pixel, self.pan[1] - dy * per_pixel)
        self.redraw()

    def _zoom(self, event) -> None:
        if self.winfo_containing(event.x_root, event.y_root) is not self.surface:
            return
        steps = event.delta / 120
        self.distance = max(self.radius * 0.02, min(self.radius * 60, self.distance * ZOOM_STEP**steps))
        self.redraw()

    # Dibujo.

    def redraw(self) -> None:
        """Pide un repintado; varios seguidos se juntan en uno."""
        if not self._redraw_pending and self.context is not None:
            self._redraw_pending = True
            self.after_idle(self._draw)

    def _draw(self) -> None:
        self._redraw_pending = False
        context = self.context
        if context is None or not self.winfo_exists() or not context.make_current():
            return
        g = context.gl
        width = max(self.surface.winfo_width(), 1)
        height = max(self.surface.winfo_height(), 1)
        g.glViewport(0, 0, width, height)
        g.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)

        near = max(self.distance - 3 * self.radius, self.distance * 0.01, 1e-3)
        far = self.distance + 3 * self.radius
        top = near * math.tan(math.radians(FIELD_OF_VIEW / 2))
        right = top * width / height
        g.glMatrixMode(gl.GL_PROJECTION)
        g.glLoadIdentity()
        g.glFrustum(-right, right, -top, top, near, far)
        g.glMatrixMode(gl.GL_MODELVIEW)
        g.glLoadIdentity()
        # La luz se fija en el espacio de la cámara: alumbra siempre de frente.
        g.glLightfv(gl.GL_LIGHT0, gl.GL_POSITION, gl.floats(-0.35, 0.45, 1.0, 0.0))
        g.glTranslatef(self.pan[0], self.pan[1], -self.distance)
        g.glRotatef(self.pitch, 1.0, 0.0, 0.0)
        g.glRotatef(-90.0, 1.0, 0.0, 0.0)
        g.glRotatef(self.yaw, 0.0, 0.0, 1.0)
        g.glTranslatef(-self.center[0], -self.center[1], -self.center[2])

        if self.wireframe:
            g.glDisable(gl.GL_LIGHTING)
            g.glPolygonMode(gl.GL_FRONT_AND_BACK, gl.GL_LINE)
            g.glColor3f(*WIRE_COLOUR)
        else:
            g.glEnable(gl.GL_LIGHTING)
            g.glPolygonMode(gl.GL_FRONT_AND_BACK, gl.GL_FILL)
            g.glColor3f(*SOLID_COLOUR)
        if self.scene is not None:
            self._draw_parts()
        context.swap()

    def _draw_parts(self) -> None:
        g = self.context.gl
        direct = not self.list_count
        if direct:
            self._enable_arrays(True)
        for index, part in enumerate(self.scene.parts):
            if not self.visible[index] or not part.submesh.vertex_count:
                continue
            g.glPushMatrix()
            if part.transform:
                g.glMultMatrixf(gl.floats(*part.transform))
            if direct:
                self._bind_arrays(part)
                for first, count in self._ranges(part):
                    self._draw_range(part, first, count)
            else:
                for list_id in self.lists[index]:
                    g.glCallList(list_id)
            g.glPopMatrix()
        if direct:
            self._enable_arrays(False)

    def destroy(self) -> None:
        self._forget_scene()
        if self.context is not None:
            self.context.release()
            self.context = None
        super().destroy()
