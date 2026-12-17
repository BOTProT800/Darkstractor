# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Texturas de color para el visor 3D.

Se sigue la misma cadena que el juego: el material de cada tramo de la malla
lleva a su ``.bmat``, el ``.bmat`` nombra en ``DiffuseMap1`` (o en otro
parámetro ``Diffuse…``) una textura, y la textura es un miembro DDS. Se busca
primero en el paquete del modelo, que es donde están en los personajes y las
armas, y si no, en un índice de nombres de toda la instalación que se monta la
primera vez que hace falta (poco más de un segundo: solo lee las tablas de
los paquetes). El índice recoge también los ``.bmat``: en los escenarios la
mayoría de los materiales vive en otro paquete.

Todo esto corre en el hilo de trabajo. Al de la interfaz le llega cada textura
lista para OpenGL: el nivel DXT1, DXT3 o DXT5 tal cual, si el controlador
admite S3TC, o los píxeles que da `formats/dds.py` reducidos a 512 px como en
la vista previa, si no. Solo se usa la textura de color.

El alfa solo se usa para recortar en los sombreadores de personaje
(``d2_character…``) y en los ``…_1bit…``: medido sobre el juego, ahí el alfa
del DDS es una máscara de 0 y 255 (pelo, capas, telas), mientras que en los
``diffspec…`` de los escenarios guarda el brillo especular y recortar por él
abriría agujeros.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath
from threading import Event

from . import gl
from .errors import FormatError
from .formats import dds
from .formats.bod import parse_bod
from .formats.deathinitive_obp import DeathinitiveObp, parse_deathinitive_obp
from .formats.material import diffuse_texture
from .models import Archive, Entry
from .preview import PREVIEW_MAX_SIDE
from .scene import Scene
from .service import MATERIAL_TYPE, MEMORY_READ_LIMIT, TEXTURE_TYPE, read_obp_members

#: Lado máximo de una textura comprimida: por encima se usa un mipmap menor.
COMPRESSED_MAX_SIDE = 2048
#: Umbral del recorte por alfa, como ``glAlphaFunc(GL_GREATER, …)``.
CUTOUT_THRESHOLD = 0.5

_S3TC_FORMATS = {
    "BC2": gl.GL_COMPRESSED_RGBA_S3TC_DXT3_EXT,
    "BC3": gl.GL_COMPRESSED_RGBA_S3TC_DXT5_EXT,
}


@dataclass(slots=True)
class TextureImage:
    name: str
    width: int
    height: int
    #: Formato S3TC de OpenGL, o 0 si ``data`` ya son píxeles.
    compressed_format: int
    #: El nivel comprimido tal cual, o píxeles RGB/RGBA por filas desde arriba.
    data: bytes
    has_alpha: bool
    #: Recortar los píxeles con alfa por debajo de `CUTOUT_THRESHOLD`.
    cutout: bool
    #: Formato del DDS tal como se enseña (DXT5, RGB 32 bits…).
    label: str


@dataclass(frozen=True, slots=True)
class TextureOptions:
    """Lo que admite el contexto de OpenGL del visor."""

    compressed: bool
    max_side: int


@dataclass(slots=True)
class TextureSet:
    #: Textura de cada material, por su nombre en minúsculas.
    by_material: dict[str, TextureImage]
    #: Materiales distintos que pide la escena.
    materials: int

    @property
    def found(self) -> int:
        return len(self.by_material)


def _key(name: str, extension: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).name.casefold().removesuffix(extension)


@dataclass(frozen=True, slots=True)
class _Location:
    segment: Entry
    index: int


class AssetIndex:
    """Dónde está cada ``.bmat`` y cada ``.dds`` de la instalación, por nombre."""

    def __init__(self, archives: list[Archive], *, cancel: Event | None = None) -> None:
        self._found: dict[tuple[int, str], list[_Location]] = defaultdict(list)
        for archive in archives:
            for segment in archive.entries:
                if cancel and cancel.is_set():
                    return
                if segment.kind != "upak-segment":
                    continue
                try:
                    table = parse_deathinitive_obp(segment.source, base=segment.offset, size=segment.size)
                except FormatError:
                    continue
                for index, member in enumerate(table.members):
                    if member.type_id == MATERIAL_TYPE:
                        self._found[(MATERIAL_TYPE, _key(member.name, ".bmat"))].append(_Location(segment, index))
                    elif member.type_id == TEXTURE_TYPE:
                        self._found[(TEXTURE_TYPE, _key(member.name, ".dds"))].append(_Location(segment, index))

    def find(self, type_id: int, name: str, *, near: Entry | None = None) -> _Location | None:
        """El miembro con ese nombre; si hay varios, el del mismo contenedor que ``near``."""
        found = self._found.get((type_id, name))
        if not found:
            return None
        if near is not None:
            for location in found:
                if location.segment.source == near.source:
                    return location
        return found[0]


_index_lock = threading.Lock()
_index: tuple[tuple[str, ...], AssetIndex] | None = None


def asset_index(archives: list[Archive]) -> AssetIndex:
    """El índice de la instalación, montado la primera vez y guardado después."""
    global _index
    key = tuple(str(archive.path) for archive in archives)
    with _index_lock:
        if _index is None or _index[0] != key:
            _index = (key, AssetIndex(archives))
        return _index[1]


class _Reader:
    """Lee miembros agrupados por paquete, con una sola pasada por paquete."""

    def __init__(self, cancel: Event | None) -> None:
        self.cancel = cancel
        self.tables: dict[tuple[str, int], DeathinitiveObp] = {}

    def table(self, segment: Entry) -> DeathinitiveObp:
        key = (str(segment.source), segment.offset)
        if key not in self.tables:
            self.tables[key] = parse_deathinitive_obp(segment.source, base=segment.offset, size=segment.size)
        return self.tables[key]

    def read(self, wanted: dict[str, _Location]) -> dict[str, bytes]:
        groups: dict[tuple[str, int], list[tuple[str, _Location]]] = defaultdict(list)
        for name, location in wanted.items():
            groups[(str(location.segment.source), location.segment.offset)].append((name, location))
        found: dict[str, bytes] = {}
        for items in groups.values():
            segment = items[0][1].segment
            table = self.table(segment)
            indices = [location.index for _name, location in items if table.members[location.index].size <= MEMORY_READ_LIMIT]
            try:
                contents = read_obp_members(
                    segment.source, segment.offset, segment.size, table, indices, cancel=self.cancel
                )
            except FormatError:
                continue
            for name, location in items:
                if location.index in contents:
                    found[name] = contents[location.index]
        return found


def uses_cutout(material: dict) -> bool:
    shader = material.get("ShaderName")
    shader = shader.casefold() if isinstance(shader, str) else ""
    return shader.startswith("d2_character") or "1bit" in shader


def prepare_texture(name: str, data: bytes, options: TextureOptions, *, cutout: bool) -> TextureImage:
    """Deja una textura lista para OpenGL: comprimida tal cual o decodificada."""
    header = dds.parse_header(data)
    if options.compressed and header.kind in ("BC1", "BC2", "BC3"):
        offset, _level, width, height = dds.select_level(header, options.max_side, len(data))
        size = dds.level_bytes(header, width, height)
        if max(width, height) <= options.max_side and offset + size <= len(data):
            if header.kind == "BC1":
                fmt = gl.GL_COMPRESSED_RGBA_S3TC_DXT1_EXT if header.has_alpha else gl.GL_COMPRESSED_RGB_S3TC_DXT1_EXT
            else:
                fmt = _S3TC_FORMATS[header.kind]
            alpha = fmt != gl.GL_COMPRESSED_RGB_S3TC_DXT1_EXT
            return TextureImage(
                name, width, height, fmt, data[offset : offset + size], alpha, cutout and alpha, header.label
            )
    image = dds.decode(data, max_side=min(PREVIEW_MAX_SIDE, options.max_side))
    if image.alpha is not None:
        pixels = bytearray(image.width * image.height * 4)
        pixels[0::4] = image.rgb[0::3]
        pixels[1::4] = image.rgb[1::3]
        pixels[2::4] = image.rgb[2::3]
        pixels[3::4] = image.alpha
        return TextureImage(name, image.width, image.height, 0, bytes(pixels), True, cutout, header.label)
    return TextureImage(name, image.width, image.height, 0, image.rgb, False, False, header.label)


def load_textures(
    scene: Scene,
    entry: Entry,
    archives: list[Archive],
    options: TextureOptions,
    *,
    cancel: Event | None = None,
) -> TextureSet:
    """Busca la textura de color de cada material de la escena y la prepara."""
    materials: dict[str, str] = {}
    for part in scene.parts:
        for name in part.materials:
            materials.setdefault(name.casefold(), name)
    reader = _Reader(cancel)
    own_segment = _segment_of(entry)
    own = reader.table(own_segment)
    local = {
        (member.type_id, _key(member.name, ".bmat" if member.type_id == MATERIAL_TYPE else ".dds")): index
        for index, member in reversed(list(enumerate(own.members)))
        if member.type_id in (MATERIAL_TYPE, TEXTURE_TYPE)
    }
    index: AssetIndex | None = None

    def locate(type_id: int, name: str, near: Entry) -> _Location | None:
        nonlocal index
        if (type_id, name) in local:
            return _Location(own_segment, local[(type_id, name)])
        if index is None:
            index = asset_index(archives)
        return index.find(type_id, name, near=near)

    material_places = {
        key: place for key in materials if (place := locate(MATERIAL_TYPE, key, own_segment)) is not None
    }
    texture_of: dict[str, tuple[str, bool]] = {}
    for key, data in reader.read(material_places).items():
        try:
            tree = parse_bod(data)
        except FormatError:
            continue
        texture = diffuse_texture(tree)
        if texture:
            texture_of[key] = (_key(texture, ".dds"), uses_cutout(tree))

    texture_places: dict[str, _Location] = {}
    for key, (texture, _cutout) in texture_of.items():
        if texture not in texture_places:
            place = locate(TEXTURE_TYPE, texture, material_places[key].segment)
            if place is not None:
                texture_places[texture] = place
    contents = reader.read(texture_places)

    prepared: dict[tuple[str, bool], TextureImage] = {}
    by_material: dict[str, TextureImage] = {}
    for key, (texture, cutout) in texture_of.items():
        if texture not in contents:
            continue
        if (texture, cutout) not in prepared:
            try:
                prepared[(texture, cutout)] = prepare_texture(texture, contents[texture], options, cutout=cutout)
            except FormatError:
                continue
        by_material[key] = prepared[(texture, cutout)]
    return TextureSet(by_material, len(materials))


def _segment_of(entry: Entry) -> Entry:
    """El segmento UPAK al que pertenece un miembro OBP, como entrada propia."""
    return Entry(
        str(entry.metadata["obp_outer_name"]),
        int(entry.metadata["obp_base"]),
        int(entry.metadata["obp_size"]),
        entry.source,
        "upak-segment",
    )
