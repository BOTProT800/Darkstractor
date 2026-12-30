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

Cada tramo lleva la textura de color de su material, que llega preparada
desde `textures.py`: un nivel S3TC que se sube con ``glCompressedTexImage2D``
o píxeles para ``glTexImage2D``. La V de las UV se pasa tal cual: el DDS entra
con su primera fila en t = 0, que es justo como la lee el juego. Una vez en
OpenGL, los bytes de la textura se sueltan.

Los huesos se dibujan encima del modelo: una línea de cada padre a su hijo y un
punto en cada hueso, sin prueba de profundidad para que la malla no los tape.
Antes se atenúa el modelo con un triángulo del color del fondo que cubre la
vista, y así no hay transparencias que ordenar. La raíz puede estar a cientos de
veces el radio del modelo: por eso los huesos llevan su propia proyección, con la
misma apertura y el plano lejano mucho más atrás, y no cuentan al encuadrar.

Qué huesos se ven y cuál está elegido lo dice la lista de al lado (ver
`bone_list.py`). Los vértices se montan cuando cambia algo de eso, y no en cada
fotograma. El nombre del elegido lo escribe también OpenGL.
"""

from __future__ import annotations

import ctypes
import math
import struct
import tkinter as tk
from collections.abc import Callable, Collection
from tkinter import font as tkfont
from tkinter import ttk
from typing import NamedTuple

from . import gl
from .bone_list import BoneList
from .export_glb import SceneSkeleton
from .fonts import LATIN
from .formats.object3d import Vector
from .i18n import t
from .scene import Scene
from .textures import COMPRESSED_MAX_SIDE, CUTOUT_THRESHOLD, TextureImage, TextureOptions, TextureSet

BACKGROUND = "#0f1216"
_CLEAR = (0x0F / 255, 0x12 / 255, 0x16 / 255)
FIELD_OF_VIEW = 35.0
#: Vista inicial: de frente (el juego mira hacia +Y), algo girada y desde arriba.
DEFAULT_YAW = 200.0
DEFAULT_PITCH = 12.0
#: Grados por píxel al girar y factor de la rueda por cada paso.
ROTATE_SPEED = 0.4
ZOOM_STEP = 0.85
#: En píxeles: a partir de cuánto movimiento un clic pasa a ser un arrastre, y a
#: qué distancia del puntero se busca un hueso.
DRAG_START = 4
PICK_DISTANCE = 10
CHECKED, UNCHECKED = "☑", "☐"
SOLID_COLOUR = (0.78, 0.78, 0.76)
WIRE_COLOUR = (0.55, 0.85, 0.65)
#: Los huesos que usa el modelo y los demás.
USED_BONE_COLOUR = (0.36, 0.80, 0.98)
OTHER_BONE_COLOUR = (0.45, 0.50, 0.58)
#: El elegido, de quién cuelga hasta la raíz y lo que cuelga de él.
CHOSEN_BONE_COLOUR = (1.0, 1.0, 1.0)
ABOVE_BONE_COLOUR = (1.0, 0.85, 0.35)
BELOW_BONE_COLOUR = (1.0, 0.50, 0.25)
#: En píxeles.
BONE_LINE_WIDTH = 2.0
BONE_POINT_SIZE = 6.0
CHOSEN_POINT_SIZE = 11.0
#: El nombre del hueso elegido: su letra, en puntos, lo que lo separa del centro
#: del hueso y los márgenes de su recuadro, en píxeles.
NAME_SIZE = 10
NAME_GAP = 10
NAME_MARGIN = (8, 4)
#: Cuánto tapa al modelo el triángulo que lo atenúa bajo los huesos.
VEIL_OPACITY = 0.4
#: Ese triángulo, en coordenadas de recorte: la vista es el cuadrado de -1 a 1.
_VEIL = struct.pack("<9f", -1.0, -1.0, 0.0, 3.0, -1.0, 0.0, -1.0, 3.0, 0.0)
#: Los f32 de cada vértice de `bone_arrays`: tres de posición y tres de color.
_BONE_FLOATS = 6


class BoneArrays(NamedTuple):
    """Los huesos que se dibujan, como vértices para ``glDrawArrays``."""

    #: OpenGL los lee en cada fotograma: hay que mantener vivos estos bytes.
    data: bytes = b""
    #: Cuántos vértices hay de cada cosa, en este orden: los extremos de las
    #: líneas, de dos en dos, los puntos y el hueso elegido, que va aparte.
    lines: int = 0
    points: int = 0
    chosen: int = 0


def bone_arrays(skeleton: SceneSkeleton, visible: Collection[int], chosen: int | None = None) -> BoneArrays:
    """Monta los huesos ``visible``, con el elegido resaltado.

    Una línea lleva el color del hueso que cuelga. Sin prueba de profundidad, lo
    último que se pinta queda encima: tanto las líneas como los puntos van de lo
    que menos importa a lo que más.
    """
    layers = [
        (visible, OTHER_BONE_COLOUR),
        (skeleton.used, USED_BONE_COLOUR),
    ]
    if chosen is not None:
        layers.append((skeleton.below(chosen), BELOW_BONE_COLOUR))
        layers.append((skeleton.above(chosen) | {chosen}, ABOVE_BONE_COLOUR))
    #: La capa de cada hueso es la última en la que está.
    layer = {position: number for number, (members, _colour) in enumerate(layers) for position in members}
    lines: list[float] = []
    points: list[float] = []
    for position in sorted(visible, key=lambda item: (layer[item], item)):
        colour = layers[layer[position]][1]
        here = skeleton.origin(position)
        parent = skeleton.joints[position].parent
        if parent >= 0:
            lines += (*skeleton.origin(parent), *colour, *here, *colour)
        if position != chosen:
            points += (*here, *colour)
    last = [] if chosen is None else [*skeleton.origin(chosen), *CHOSEN_BONE_COLOUR]
    values = [*lines, *points, *last]
    return BoneArrays(
        struct.pack(f"<{len(values)}f", *values), *(len(group) // _BONE_FLOATS for group in (lines, points, last))
    )


class ModelWindow(tk.Toplevel):
    """Visor de un modelo. Se reutiliza para los siguientes que se abran."""

    def __init__(self, master: tk.Misc, *, on_export: Callable[[], None] | None = None) -> None:
        super().__init__(master)
        self.geometry("1080x720")
        self.minsize(660, 380)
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
        self.textures: TextureSet | None = None
        #: Textura de OpenGL de cada material, y si recorta por alfa.
        self.material_textures: dict[str, tuple[int, bool]] = {}
        self.texture_ids: list[int] = []
        self.show_textures = True
        #: El esqueleto llega después que el modelo, con `set_skeleton`.
        self.skeleton: SceneSkeleton | None = None
        self.finding_bones = False
        self.show_bones = False
        self.bones = BoneArrays()
        #: La letra del nombre: escribe OpenGL y con esta se mide. Los huesos se
        #: llaman en ASCII, así que vale la misma en todos los idiomas.
        self.name_font = tkfont.Font(self, family=LATIN.regular, size=NAME_SIZE)
        self.yaw = DEFAULT_YAW
        self.pitch = DEFAULT_PITCH
        self.distance = 10.0
        self.radius = 1.0
        self.center = (0.0, 0.0, 0.0)
        self.pan = (0.0, 0.0)
        self._drag: tuple[int, int] | None = None
        #: Si el ratón no se ha movido desde que se pulsó: aún puede ser un clic.
        self._clicking = False
        self._redraw_pending: str | None = None
        self.info_var = tk.StringVar(self)
        self.renderer_var = tk.StringVar(self)

        bar = ttk.Frame(self, style="Panel.TFrame", padding=(10, 8))
        bar.pack(fill="x")
        self.frame_button = ttk.Button(bar, command=self.frame)
        self.frame_button.pack(side="left")
        self.mode_button = ttk.Button(bar, command=self.toggle_wireframe)
        self.mode_button.pack(side="left", padx=(8, 0))
        self.texture_button = ttk.Button(bar, command=self.toggle_textures)
        self.texture_button.pack(side="left", padx=(8, 0))
        self.bones_button = ttk.Button(bar, command=self.toggle_bones)
        self.bones_button.pack(side="left", padx=(8, 0))
        # Exporta el modelo entero, aunque aquí se hayan ocultado piezas.
        self.export_button = ttk.Button(bar, command=on_export or (lambda: None))
        if on_export is not None:
            self.export_button.pack(side="left", padx=(8, 0))
        self.hint_label = ttk.Label(bar, background="#1a1e24", foreground="#9299a6")
        self.hint_label.pack(side="right")

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        # Fondo vacío: Tk no repinta encima de lo que dibuja OpenGL.
        self.surface = tk.Frame(body, background="", width=760, height=560, takefocus=1)
        side = ttk.Frame(body, style="Panel.TFrame", padding=(8, 0, 0, 0))
        body.add(self.surface, weight=4)
        body.add(side, weight=1)
        # Las piezas arriba y, solo mientras se ven los huesos, su lista debajo.
        self.side = ttk.Panedwindow(side, orient="vertical")
        self.side.pack(fill="both", expand=True)
        upper = ttk.Frame(self.side, style="Panel.TFrame")
        self.side.add(upper, weight=1)
        self.bone_list = BoneList(self.side, on_change=self._change_bones)

        self.parts_label = ttk.Label(upper, style="Section.TLabel")
        self.parts_label.pack(anchor="w", pady=(0, 6))
        parts_frame = ttk.Frame(upper, style="Panel.TFrame")
        parts_frame.pack(fill="both", expand=True)
        self.parts = ttk.Treeview(parts_frame, columns=("vertices", "triangles"), show="tree headings", selectmode="browse", height=4)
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
        # Nace oculta: el contexto se crea antes de leer el modelo, para saber
        # qué texturas admite, y la ventana sale cuando hay algo que enseñar.
        self.withdraw()
        self.apply_language()

    # Textos.

    def apply_language(self) -> None:
        """Reasigna los textos al idioma activo sin tocar la vista."""
        self._update_title()
        self.frame_button.configure(text=t("viewer.frame"))
        self.mode_button.configure(text=t("viewer.solid" if self.wireframe else "viewer.wireframe"))
        self.texture_button.configure(
            text=t("viewer.hide_textures" if self.show_textures else "viewer.show_textures")
        )
        self._update_bones_button()
        self.bone_list.apply_language()
        self.export_button.configure(text=t("gui.export_glb"))
        self.hint_label.configure(text=t("viewer.hint"))
        self.parts_label.configure(text=t("viewer.parts"))
        self.parts.heading("#0", text=t("viewer.col_part"))
        self.parts.heading("vertices", text=t("viewer.col_vertices"))
        self.parts.heading("triangles", text=t("viewer.col_triangles"))
        self._update_info()

    def set_export_enabled(self, enabled: bool) -> None:
        self.export_button.configure(state="normal" if enabled else "disabled")

    def _update_bones_button(self) -> None:
        """Se busca el esqueleto, no hay nada que enseñar, o los huesos se ven o no."""
        if self.finding_bones:
            text = t("viewer.finding_bones")
        else:
            text = t("viewer.hide_bones" if self.show_bones and self.bones.data else "viewer.show_bones")
        self.bones_button.configure(text=text, state="normal" if self.bones.data else "disabled")
        # Mientras se busca el esqueleto de otro modelo, la lista se queda en su
        # sitio, vacía: si se quitara, el panel daría un salto cada vez.
        wanted = self.show_bones and (self.finding_bones or bool(self.bones.data))
        present = str(self.bone_list) in map(str, self.side.panes())
        if wanted and not present:
            self.side.add(self.bone_list, weight=2)
        elif present and not wanted:
            self.side.forget(self.bone_list)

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
        if self.textures is not None:
            text += "  •  " + t(
                "viewer.textures", found=len(self.material_textures), total=self.textures.materials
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
        g.glTexEnvi(gl.GL_TEXTURE_ENV, gl.GL_TEXTURE_ENV_MODE, gl.GL_MODULATE)
        g.glAlphaFunc(gl.GL_GREATER, CUTOUT_THRESHOLD)
        g.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)
        self._letters = self.context.letters(LATIN.regular, round(self.winfo_fpixels(f"{NAME_SIZE}p")))
        g.glListBase(self._letters)
        self._compressed_upload = None
        if "GL_EXT_texture_compression_s3tc" in self.context.extensions:
            self._compressed_upload = self.context.compressed_tex_image_2d()

    def texture_options(self) -> TextureOptions:
        """Lo que admite este contexto; crea el contexto si aún no existe."""
        context = self.ensure_context()
        context.make_current()
        largest = ctypes.c_int(0)
        context.gl.glGetIntegerv(gl.GL_MAX_TEXTURE_SIZE, ctypes.byref(largest))
        side = min(COMPRESSED_MAX_SIDE, largest.value) if largest.value > 0 else 256
        return TextureOptions(self._compressed_upload is not None, side)

    def show(self, scene: Scene, textures: TextureSet | None = None) -> None:
        """Carga una escena, la encuadra y deja la ventana al frente.

        Quien la llama busca después su esqueleto y lo trae con `set_skeleton`:
        hasta entonces el botón de los huesos dice que se están buscando.

        Puede lanzar `gl.GLUnavailable` si es la primera vez y no hay OpenGL.
        """
        self.deiconify()
        self.lift()
        context = self.ensure_context()
        context.make_current()
        self._forget_scene()
        self.scene = scene
        self.visible = [True] * len(scene.parts)
        self.finding_bones = True
        self._compile()
        self._upload_textures(textures)
        self.parts.delete(*self.parts.get_children())
        for index, part in enumerate(scene.parts):
            self.parts.insert(
                "", "end", iid=str(index), text=f"{CHECKED} {part.label}",
                values=(f"{part.submesh.vertex_count:,}", f"{part.submesh.triangle_count:,}"),
            )
        self._update_title()
        self._update_info()
        self._update_bones_button()
        self.frame()

    def set_skeleton(self, scene: Scene, skeleton: SceneSkeleton | None) -> None:
        """Recibe el esqueleto de ``scene``, o ``None`` si no se pudo leer.

        Si entretanto se abrió otro modelo, ya no hace falta y se descarta.
        """
        if scene is not self.scene:
            return
        self.finding_bones = False
        self.skeleton = skeleton
        self.bone_list.show(skeleton)
        self._change_bones()
        self._update_bones_button()

    def _change_bones(self) -> None:
        """Monta de nuevo lo que se dibuja: es otro modelo, otro filtro u otro hueso elegido."""
        if self.skeleton is not None:
            self.bones = bone_arrays(self.skeleton, self.bone_list.visible, self.bone_list.chosen)
        self.redraw()

    def _forget_scene(self) -> None:
        if self.context is not None and (self.list_count or self.texture_ids):
            self.context.make_current()
            if self.list_count:
                self.context.gl.glDeleteLists(self.list_base, self.list_count)
            if self.texture_ids:
                names = (ctypes.c_uint * len(self.texture_ids))(*self.texture_ids)
                self.context.gl.glDeleteTextures(len(self.texture_ids), names)
        self.list_base = self.list_count = 0
        self.lists = []
        self.texture_ids = []
        self.material_textures = {}
        self.textures = None
        self.skeleton = None
        self.bones = BoneArrays()
        self.bone_list.show(None)
        self.scene = None

    def _upload_textures(self, textures: TextureSet | None) -> None:
        """Sube cada textura una vez y suelta sus bytes: ya los tiene OpenGL."""
        self.textures = textures
        if textures is None:
            return
        uploaded: dict[int, int] = {}
        for material, image in textures.by_material.items():
            name = uploaded.get(id(image))
            if name is None:
                name = self._upload(image)
                uploaded[id(image)] = name
            if name:
                self.material_textures[material] = (name, image.cutout)
        for image in textures.by_material.values():
            image.data = b""

    def _upload(self, image: TextureImage) -> int:
        g = self.context.gl
        names = (ctypes.c_uint * 1)()
        g.glGenTextures(1, names)
        name = names[0]
        if not name:
            return 0
        g.glBindTexture(gl.GL_TEXTURE_2D, name)
        g.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
        g.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
        g.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_REPEAT)
        g.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_REPEAT)
        g.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
        while g.glGetError() != gl.GL_NO_ERROR:
            pass
        if image.compressed_format:
            if self._compressed_upload is None:
                return self._discard(name)
            self._compressed_upload(
                gl.GL_TEXTURE_2D, 0, image.compressed_format, image.width, image.height, 0,
                len(image.data), gl.address(image.data),
            )
        else:
            layout = gl.GL_RGBA if image.has_alpha else gl.GL_RGB
            g.glTexImage2D(
                gl.GL_TEXTURE_2D, 0, layout, image.width, image.height, 0, layout,
                gl.GL_UNSIGNED_BYTE, gl.address(image.data),
            )
        if g.glGetError() != gl.GL_NO_ERROR:
            return self._discard(name)
        self.texture_ids.append(name)
        return name

    def _discard(self, name: int) -> int:
        self.context.gl.glDeleteTextures(1, (ctypes.c_uint * 1)(name))
        return 0

    def _ranges(self, part) -> list[tuple[str, int, int]]:
        submesh = part.submesh
        ranges = [(item.name.casefold(), item.first_index, item.index_count) for item in submesh.materials]
        return ranges or [("", 0, len(submesh.indices) // 2)]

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
            for _material, first, count in self._ranges(part):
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

    def toggle_textures(self) -> None:
        self.show_textures = not self.show_textures
        self.texture_button.configure(
            text=t("viewer.hide_textures" if self.show_textures else "viewer.show_textures")
        )
        self.redraw()

    def toggle_bones(self) -> None:
        self.show_bones = not self.show_bones
        self._update_bones_button()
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
        self._clicking = True

    def _end_drag(self, event) -> None:
        if self._clicking and event.num == 1:
            self._pick(event.x, event.y)
        self._clicking = False
        self._drag = None

    def _delta(self, event) -> tuple[int, int]:
        start = self._drag or (event.x, event.y)
        self._drag = (event.x, event.y)
        return event.x - start[0], event.y - start[1]

    def _rotate(self, event) -> None:
        if self._clicking:
            # Hasta que no se mueve de verdad no gira: al hacer clic, la mano tiembla.
            if math.dist(self._drag, (event.x, event.y)) < DRAG_START:
                return
            self._clicking = False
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

    def _pick(self, x: int, y: int) -> None:
        """Elige el hueso que se ve más cerca de ese píxel; si no hay ninguno a mano, ninguno."""
        if not (self.show_bones and self.bones.data) or not self.context.make_current():
            return
        size = self.surface.winfo_width(), self.surface.winfo_height()
        near: dict[int, float] = {}
        for position in self.bone_list.visible:
            spot = self._on_screen(self.skeleton.origin(position), *size)
            if spot is not None and math.dist(spot, (x, y)) <= PICK_DISTANCE:
                near[position] = math.dist(spot, (x, y))
        if not near:
            self.bone_list.choose(None)
            return
        # A menos de un píxel no se distinguen: es que están en el mismo punto, y se
        # elige antes uno que use el modelo.
        limit = min(near.values()) + 1.0
        tied = [position for position, distance in near.items() if distance <= limit]
        self.bone_list.choose(min(tied, key=lambda item: (item not in self.skeleton.used, near[item], item)))

    # Dibujo.

    def redraw(self) -> None:
        """Pide un repintado; varios seguidos se juntan en uno."""
        if self._redraw_pending is None and self.context is not None:
            self._redraw_pending = self.after_idle(self._draw)

    def _draw(self) -> None:
        self._redraw_pending = None
        context = self.context
        if context is None or not self.winfo_exists() or not context.make_current():
            return
        g = context.gl
        width = max(self.surface.winfo_width(), 1)
        height = max(self.surface.winfo_height(), 1)
        g.glViewport(0, 0, width, height)
        g.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)

        near = max(self.distance - 3 * self.radius, self.distance * 0.01, 1e-3)
        self._set_projection(width, height, near, self.distance + 3 * self.radius)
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
        else:
            g.glEnable(gl.GL_LIGHTING)
            g.glPolygonMode(gl.GL_FRONT_AND_BACK, gl.GL_FILL)
        if self.scene is not None:
            self._draw_parts()
        g.glDisable(gl.GL_TEXTURE_2D)
        g.glDisable(gl.GL_ALPHA_TEST)
        if self.show_bones and self.bones.data:
            self._draw_bones(width, height)
        context.swap()

    def _set_projection(self, width: int, height: int, near: float, far: float) -> None:
        """La perspectiva entre esos dos planos; deja activa la matriz del modelo."""
        g = self.context.gl
        top = near * math.tan(math.radians(FIELD_OF_VIEW / 2))
        right = top * width / height
        g.glMatrixMode(gl.GL_PROJECTION)
        g.glLoadIdentity()
        g.glFrustum(-right, right, -top, top, near, far)
        g.glMatrixMode(gl.GL_MODELVIEW)

    def _use_material(self, material: str) -> None:
        """Textura y recorte del tramo; sin textura, el gris de siempre."""
        g = self.context.gl
        texture = None
        if self.show_textures and not self.wireframe:
            texture = self.material_textures.get(material)
        if texture is None:
            g.glDisable(gl.GL_TEXTURE_2D)
            g.glDisable(gl.GL_ALPHA_TEST)
            g.glColor3f(*(WIRE_COLOUR if self.wireframe else SOLID_COLOUR))
            return
        name, cutout = texture
        g.glEnable(gl.GL_TEXTURE_2D)
        g.glBindTexture(gl.GL_TEXTURE_2D, name)
        (g.glEnable if cutout else g.glDisable)(gl.GL_ALPHA_TEST)
        g.glColor3f(1.0, 1.0, 1.0)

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
                for material, first, count in self._ranges(part):
                    self._use_material(material)
                    self._draw_range(part, first, count)
            else:
                for (material, _first, _count), list_id in zip(self._ranges(part), self.lists[index]):
                    self._use_material(material)
                    g.glCallList(list_id)
            g.glPopMatrix()
        if direct:
            self._enable_arrays(False)

    def _draw_bones(self, width: int, height: int) -> None:
        """Atenúa lo ya dibujado y pinta los huesos encima.

        Deja el estado de OpenGL como estaba, salvo la luz y el modo de los
        polígonos, que `_draw` fija en cada fotograma. Lo que más importa es el
        array de color: si se quedara activo, el siguiente ``glDrawElements``
        leería de unos bytes que ya pueden no existir.
        """
        g = self.context.gl
        g.glDisable(gl.GL_LIGHTING)
        g.glDisable(gl.GL_DEPTH_TEST)
        # En modo alambre, del triángulo solo saldrían los bordes.
        g.glPolygonMode(gl.GL_FRONT_AND_BACK, gl.GL_FILL)
        g.glEnable(gl.GL_BLEND)
        g.glEnableClientState(gl.GL_VERTEX_ARRAY)

        g.glMatrixMode(gl.GL_PROJECTION)
        g.glLoadIdentity()
        g.glMatrixMode(gl.GL_MODELVIEW)
        g.glPushMatrix()
        g.glLoadIdentity()
        g.glColor4f(*_CLEAR, VEIL_OPACITY)
        g.glVertexPointer(3, gl.GL_FLOAT, 0, gl.address(_VEIL))
        g.glDrawArrays(gl.GL_TRIANGLES, 0, 3)
        g.glPopMatrix()

        # Sin prueba de profundidad da igual la precisión que se pierda entre dos
        # planos tan separados.
        near = self.distance * 1e-3
        self._set_projection(width, height, near, near * 1e9)
        g.glEnable(gl.GL_LINE_SMOOTH)
        g.glEnable(gl.GL_POINT_SMOOTH)
        g.glLineWidth(BONE_LINE_WIDTH)
        g.glPointSize(BONE_POINT_SIZE)
        g.glEnableClientState(gl.GL_COLOR_ARRAY)
        bones = self.bones
        start, stride = gl.address(bones.data), 4 * _BONE_FLOATS
        g.glVertexPointer(3, gl.GL_FLOAT, stride, start)
        g.glColorPointer(3, gl.GL_FLOAT, stride, start + 12)
        g.glDrawArrays(gl.GL_LINES, 0, bones.lines)
        g.glDrawArrays(gl.GL_POINTS, bones.lines, bones.points)
        g.glPointSize(CHOSEN_POINT_SIZE)
        g.glDrawArrays(gl.GL_POINTS, bones.lines + bones.points, bones.chosen)

        g.glDisableClientState(gl.GL_COLOR_ARRAY)
        g.glDisableClientState(gl.GL_VERTEX_ARRAY)
        if bones.chosen:
            self._draw_bone_name(width, height)

        g.glPointSize(1.0)
        g.glLineWidth(1.0)
        g.glDisable(gl.GL_POINT_SMOOTH)
        g.glDisable(gl.GL_LINE_SMOOTH)
        g.glDisable(gl.GL_BLEND)
        g.glEnable(gl.GL_DEPTH_TEST)

    def _on_screen(self, point: Vector, width: int, height: int) -> tuple[float, float] | None:
        """El píxel de la vista en el que cae un punto, o ``None`` si queda fuera.

        Usa las matrices activas, que tras `_draw_bones` son las de los huesos.
        """
        vector = [*point, 1.0]
        for name in (gl.GL_MODELVIEW_MATRIX, gl.GL_PROJECTION_MATRIX):
            matrix = gl.floats(*[0.0] * 16)
            self.context.gl.glGetFloatv(name, matrix)
            # Los 16 valores vienen por columnas.
            vector = [sum(matrix[4 * column + row] * vector[column] for column in range(4)) for row in range(4)]
        x, y, _z, w = vector
        if w <= 0 or max(abs(x), abs(y)) > w:
            return None
        return (1 + x / w) * width / 2, (1 - y / w) * height / 2

    def _name_box(self, name: str, spot: tuple[float, float], width: int, height: int) -> tuple[int, int, int, int]:
        """El recuadro del nombre: a la derecha del hueso, o a la izquierda si ahí no cabe."""
        x, y = map(round, spot)
        wide = self.name_font.measure(name) + 2 * NAME_MARGIN[0]
        high = self.name_font.metrics("linespace") + 2 * NAME_MARGIN[1]
        left = x + NAME_GAP
        if left + wide > width:
            left = max(x - NAME_GAP - wide, 0)
        top = max(min(y - high // 2, height - high), 0)
        return left, top, left + wide, top + high

    def _draw_bone_name(self, width: int, height: int) -> None:
        """Escribe el nombre junto al hueso elegido, si está a la vista.

        Lo escribe OpenGL y no un widget de Tk puesto encima: una ventana no se
        mueve en el mismo instante en que cambia el fotograma, y al girar se
        veía parpadear.
        """
        chosen = self.bone_list.chosen
        name = self.skeleton.joints[chosen].name
        spot = self._on_screen(self.skeleton.origin(chosen), width, height)
        if spot is None or not name or not self._letters:
            return
        left, top, right, bottom = self._name_box(name, spot, width, height)
        g = self.context.gl
        g.glMatrixMode(gl.GL_PROJECTION)
        g.glPushMatrix()
        g.glLoadIdentity()
        # Un píxel por unidad y la Y hacia abajo, como en Tk.
        g.glOrtho(0.0, width, height, 0.0, -1.0, 1.0)
        g.glMatrixMode(gl.GL_MODELVIEW)
        g.glPushMatrix()
        g.glLoadIdentity()
        g.glColor3f(*_CLEAR)
        g.glRectf(left, top, right, bottom)
        # El texto toma el color que haya al fijar su posición, y la posición se
        # redondea hacia abajo: medio píxel la aleja de los errores de cálculo.
        g.glColor3f(*CHOSEN_BONE_COLOUR)
        baseline = top + NAME_MARGIN[1] + self.name_font.metrics("ascent")
        g.glRasterPos2f(left + NAME_MARGIN[0] + 0.5, baseline - 0.5)
        text = name.encode("ascii", "replace")
        g.glCallLists(len(text), gl.GL_UNSIGNED_BYTE, gl.address(text))
        g.glPopMatrix()
        g.glMatrixMode(gl.GL_PROJECTION)
        g.glPopMatrix()
        g.glMatrixMode(gl.GL_MODELVIEW)

    def destroy(self) -> None:
        if self._redraw_pending is not None:
            self.after_cancel(self._redraw_pending)
            self._redraw_pending = None
        self._forget_scene()
        if self.context is not None:
            self.context.release()
            self.context = None
        super().destroy()
