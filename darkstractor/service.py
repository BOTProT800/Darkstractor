# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

from __future__ import annotations

import os
import re
import shutil
import zlib
from pathlib import Path, PurePosixPath
from threading import Event
from typing import Callable, Iterable

from .errors import CancelledError, DarkstractorError, FormatError
from .formats import dds
from .formats.bnk import parse_bank_media
from .formats.bod import parse_bod
from .formats.deathinitive_obp import (
    VARIANT_CHUNK_PER_MEMBER,
    DeathinitiveObp,
    parse_deathinitive_obp,
)
from .formats.manifest import parse_manifest
from .formats.material import diffuse_texture
from .formats.model import Model, parse_model
from .formats.obj import write_mtl, write_obj
from .formats.zlib_stream import (
    declared_size_before,
    extension_for_magic,
    extract_stream,
    find_next_stream,
)
from .i18n import t
from .models import Archive, Entry

#: Recibe bytes leídos del origen, nunca bytes ya descomprimidos: así el
#: total se puede calcular de antemano con `estimate_source_bytes`.
Progress = Callable[[int], None]
Log = Callable[[str], None]
#: Recibe el nombre de la textura que se empieza a convertir, su número, cuántas
#: hay en el paquete y qué parte de ellas está ya hecha, de 0 a 1. Al acabar con
#: el paquete, aunque no tuviera texturas, se llama sin nombre y con un 1.
Converting = Callable[[str | None, int, int, float], None]

INVALID_WINDOWS = re.compile(r'[<>:"|?*\x00-\x1f]')
RESERVED_WINDOWS = {
    "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))
}

#: Extensión e identificador de cada tipo de miembro OBP. El identificador
#: acaba en `Entry.kind` (``obp-model``…) y no depende del idioma: lo que se ve
#: en pantalla sale de `kind_label`.
OBP_TYPE_INFO: dict[int, tuple[str, str]] = {
    0: (".bod", "bod"),
    1: (".o3d", "o3d"),
    2: (".2", "model"),
    3: (".3", "lighting"),
    4: (".4", "collision"),
    5: (".bmat", "bmat"),
    6: (".dds", "dds"),
    7: (".tfnt", "font"),
    8: (".anm", "animation"),
    9: (".bnk", "bnk"),
    11: (".smf", "smf"),
    12: (".gfx", "gfx"),
    15: (".sam", "sam"),
    20: (".loc", "localization"),
}

#: Identificador de los tipos que no están en la tabla.
UNKNOWN_TYPE = re.compile(r"type-(\d+)")

OBJECT_TYPE = 1
MODEL_TYPE = 2
MATERIAL_TYPE = 5
TEXTURE_TYPE = 6
ANIMATION_TYPE = 8

#: Lo que se reserva por cada byte de un `.2` para el `.obj` que sale de él.
#: Medido sobre los 7 622 modelos de media/, el texto ocupa de media 1,5 veces
#: lo que el binario, y más en las mallas estáticas con muchos triángulos.
OBJ_SIZE_FACTOR = 3

#: Lo que se reserva para los PNG por cada byte de un `.dds`, o de un paquete
#: que se extrae entero. Medido con 360 texturas del juego, en conjunto ocupan
#: casi lo mismo que los DDS, y el peor, 1,96 veces lo que el suyo. En los
#: paquetes sale más o menos un byte de PNG por cada uno de los que ocupan.
PNG_SIZE_FACTOR = 2

#: Compresión de los PNG. Con 1 se ahorraría un minuto de cada catorce, porque
#: lo que tarda es decodificar, y ocuparían una quinta parte más.
PNG_COMPRESSION = 6

#: Lo que pesa en la barra convertir las texturas de un paquete, frente a leerlo
#: y escribirlo. Cambia mucho de un paquete a otro: en los que se midieron tardó
#: entre 1 y 50 veces más, y en el conjunto, unas cuatro.
CONVERT_WORK = 4


#: Tope para cargar un recurso en memoria. La textura más grande del juego no
#: llega a 6 MB, así que esto solo frena a un miembro con la tabla corrupta.
MEMORY_READ_LIMIT = 64 * 1024 * 1024

#: Lo que tiene que haber para que una carpeta sea una instalación utilizable.
MANIFEST_RELATIVE = Path("media") / "manifest.bin"
EXECUTABLE_NAME = "Darksiders2.exe"


def looks_like_game(game_root: Path) -> bool:
    """Comprobación barata previa a `scan_game`: dos `stat`, sin abrir nada.

    Permite decidir si merece la pena analizar antes de molestar al usuario con
    un diálogo de error.
    """
    return (game_root / MANIFEST_RELATIVE).is_file() and (game_root / EXECUTABLE_NAME).is_file()


def human_size(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.2f} {unit}"
        amount /= 1024
    return f"{value} B"


def safe_relative_path(name: str) -> Path:
    parts: list[str] = []
    for raw in PurePosixPath(name.replace("\\", "/")).parts:
        if raw in ("", "."):
            continue
        if raw == ".." or PurePosixPath(raw).is_absolute():
            raise FormatError(t("error.unsafe_path", name=name))
        cleaned = INVALID_WINDOWS.sub("_", raw).rstrip(" .") or "sin_nombre"
        if cleaned.upper().split(".", 1)[0] in RESERVED_WINDOWS:
            cleaned = "_" + cleaned
        parts.append(cleaned)
    if not parts:
        raise FormatError(t("error.empty_output_name"))
    return Path(*parts)


def destination_for(output: Path, name: str, policy: str = "rename") -> Path | None:
    root = output.resolve()
    destination = (root / safe_relative_path(name)).resolve()
    try:
        destination.relative_to(root)
    except ValueError as exc:
        raise FormatError(t("error.unsafe_output_path", name=name)) from exc
    if not destination.exists():
        return destination
    if policy == "overwrite":
        return destination
    if policy == "skip":
        return None
    stem, suffix = destination.stem, destination.suffix
    for index in range(1, 100_000):
        candidate = destination.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    raise DarkstractorError(t("error.duplicate_name", name=destination.name))


def obp_member_extension(type_id: int) -> tuple[str, str]:
    return OBP_TYPE_INFO.get(type_id, (f".{type_id}", f"type-{type_id}"))


def kind_label(kind: str) -> str:
    """Nombre del tipo de una entrada tal como se enseña, en el idioma activo.

    Solo se traducen los tipos OBP que tienen clave ``kind.<id>``; los nombres
    de formato (DDS, BMAT…) y los tipos de contenedor se enseñan tal cual.
    """
    identifier = kind.removeprefix("obp-")
    unknown = UNKNOWN_TYPE.fullmatch(identifier)
    if unknown:
        return t("kind.unknown", number=unknown.group(1))
    key = f"kind.{identifier}"
    label = t(key)
    return identifier if label == key else label


def list_obp_members(entry: Entry) -> list[Entry]:
    if entry.kind != "upak-segment":
        raise DarkstractorError(t("error.not_obp"))
    archive = parse_deathinitive_obp(entry.source, base=entry.offset, size=entry.size)
    base_name = entry.name[:-1] if entry.name.endswith(".") else entry.name
    # En la variante por chunks cada miembro se lee por separado, así que su
    # coste en bytes de origen es el hueco hasta el chunk siguiente.
    spans: list[int | None] = [None] * len(archive.members)
    if archive.variant == VARIANT_CHUNK_PER_MEMBER:
        edges = [member.chunk_offset or 0 for member in archive.members] + [entry.size]
        spans = [edges[position + 1] - edges[position] for position in range(len(archive.members))]
    results: list[Entry] = []
    for index, member in enumerate(archive.members):
        extension, kind = obp_member_extension(member.type_id)
        member_name = member.name
        if not member_name.casefold().endswith(extension.casefold()):
            member_name += extension
        results.append(
            Entry(
                name=str(PurePosixPath(base_name, member_name)),
                offset=member.offset,
                size=member.size,
                source=entry.source,
                kind=f"obp-{kind}",
                metadata={
                    "obp_base": entry.offset,
                    "obp_size": entry.size,
                    "obp_outer_name": entry.name,
                    "member_index": index,
                    "type_id": member.type_id,
                    "stream_offset": archive.stream_offset,
                    "compressed_size": archive.compressed_size,
                    "unpacked_size": archive.unpacked_size,
                    "chunk_span": spans[index],
                },
            )
        )
    return results


def read_member_bytes(
    entry: Entry, *, limit: int = MEMORY_READ_LIMIT, cancel: Event | None = None
) -> bytes:
    """Devuelve el contenido de una entrada en memoria, sin pasar por disco.

    La vista previa necesita los bytes de un solo recurso, no una extracción.
    La variante por chunks salta directamente a su stream; la de payload único
    tiene que descomprimir desde el principio, pero se corta en cuanto el
    miembro está completo en lugar de recorrer el segmento entero.
    """
    if entry.size > limit:
        raise DarkstractorError(
            t("error.too_large", name=entry.name, size=human_size(entry.size))
        )
    if not entry.kind.startswith("obp-"):
        with entry.source.open("rb") as file:
            file.seek(entry.offset)
            data = file.read(entry.size)
        if len(data) != entry.size:
            raise FormatError(t("error.short_read", name=entry.source.name))
        return data

    base = int(entry.metadata["obp_base"])
    segment_size = int(entry.metadata["obp_size"])
    index = int(entry.metadata["member_index"])
    archive = parse_deathinitive_obp(entry.source, base=base, size=segment_size)
    if not 0 <= index < len(archive.members):
        raise FormatError(t("error.member_missing", index=index))
    return read_obp_members(entry.source, base, segment_size, archive, [index], cancel=cancel)[index]


def read_obp_members(
    source: Path,
    base: int,
    segment_size: int,
    archive: DeathinitiveObp,
    indices: Iterable[int],
    *,
    cancel: Event | None = None,
) -> dict[int, bytes]:
    """Lee varios miembros de un paquete en memoria, por su posición en la tabla.

    En la variante de payload único se descomprime una sola vez desde el
    principio hasta el último miembro pedido, en lugar de una vez por
    miembro: un material que se busca para un modelo suele ir detrás de él.
    """
    wanted = sorted(set(indices))
    buffers = {index: bytearray() for index in wanted}
    with source.open("rb") as file:
        if archive.variant == VARIANT_CHUNK_PER_MEMBER:
            edges = [item.chunk_offset or 0 for item in archive.members] + [segment_size]
            for index in wanted:
                member = archive.members[index]
                if member.chunk_offset is None:
                    raise FormatError(t("error.member_without_chunk", name=member.name))
                data = buffers[index]
                file.seek(base + member.chunk_offset + 4)
                remaining = edges[index + 1] - member.chunk_offset - 4
                decoder = zlib.decompressobj()
                while remaining > 0 and not decoder.eof and len(data) < member.size:
                    if cancel and cancel.is_set():
                        raise CancelledError(t("error.read_cancelled"))
                    packed = file.read(min(1024 * 1024, remaining))
                    if not packed:
                        break
                    remaining -= len(packed)
                    data += decoder.decompress(packed)
        elif wanted:
            spans = [
                (index, archive.members[index].offset, archive.members[index].offset + archive.members[index].size)
                for index in wanted
            ]
            end = max(stop for _index, _start, stop in spans)
            file.seek(base + archive.stream_offset)
            remaining = archive.compressed_size
            decoder = zlib.decompressobj()
            position = 0
            while remaining > 0 and not decoder.eof and position < end:
                if cancel and cancel.is_set():
                    raise CancelledError(t("error.read_cancelled"))
                packed = file.read(min(1024 * 1024, remaining))
                if not packed:
                    break
                remaining -= len(packed)
                block = decoder.decompress(packed)
                if not block:
                    continue
                start = position
                position += len(block)
                for index, first, stop in spans:
                    low, high = max(start, first), min(position, stop)
                    if high > low:
                        buffers[index] += block[low - start : high - start]

    result: dict[int, bytes] = {}
    for index, data in buffers.items():
        member = archive.members[index]
        if len(data) != member.size:
            raise FormatError(
                t("error.member_size", name=member.name, got=len(data), expected=member.size)
            )
        result[index] = bytes(data)
    return result


def scan_game(game_root: Path) -> list[Archive]:
    media = game_root / "media"
    manifest = game_root / MANIFEST_RELATIVE
    if not manifest.is_file():
        raise DarkstractorError(t("error.manifest_missing", path=game_root))
    if not (game_root / EXECUTABLE_NAME).is_file():
        raise DarkstractorError(t("error.not_game"))

    archives: list[Archive] = []
    manifest_entries = parse_manifest(manifest, media)
    for pack_path in sorted({entry.source for entry in manifest_entries}, key=lambda item: item.name):
        entries = [entry for entry in manifest_entries if entry.source == pack_path]
        archives.append(Archive(pack_path.name, pack_path, "upak", entries, "note.manifest"))

    anim = media / "anim_streams.upak"
    if anim.is_file():
        archives.append(
            Archive(
                anim.name,
                anim,
                "zlib",
                [Entry("anim_streams/todos_los_streams_zlib", 0, anim.stat().st_size, anim, "zlib-all")],
                "note.anim_streams",
            )
        )

    videos: list[Entry] = []
    video_dir = media / "video"
    for item in sorted(video_dir.iterdir()) if video_dir.is_dir() else []:
        if item.is_file():
            videos.append(Entry(f"video/{item.name}", 0, item.stat().st_size, item, item.suffix.lower().lstrip(".")))
    if videos:
        archives.append(Archive("video", video_dir, "loose", videos, "note.video"))

    for pattern in ("scripts.obsp", "world*.bin"):
        for item in sorted(media.glob(pattern)):
            entry = Entry(item.name, 0, item.stat().st_size, item, item.suffix.lower().lstrip("."))
            archives.append(Archive(item.name, item, "loose", [entry], "note.loose"))
    return archives


def _copy_range(
    entry: Entry,
    destination: Path,
    *,
    cancel: Event | None,
    progress: Progress | None,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    remaining = entry.size
    try:
        with entry.source.open("rb") as source, temporary.open("wb") as target:
            source.seek(entry.offset)
            while remaining:
                if cancel and cancel.is_set():
                    raise CancelledError(t("error.extraction_cancelled"))
                block = source.read(min(1024 * 1024, remaining))
                if not block:
                    raise FormatError(t("error.short_read", name=entry.source.name))
                target.write(block)
                remaining -= len(block)
                if progress:
                    progress(len(block))
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _unique_reserved(destination: Path, reserved: set[Path]) -> Path:
    if destination not in reserved:
        reserved.add(destination)
        return destination
    for index in range(1, 100_000):
        candidate = destination.with_name(f"{destination.stem}_{index}{destination.suffix}")
        if candidate not in reserved and not candidate.exists():
            reserved.add(candidate)
            return candidate
    raise DarkstractorError(t("error.duplicate_name", name=destination.name))


def _convert_zgfx(raw_path: Path, destination: Path, cancel: Event | None) -> None:
    converted = destination.with_name(destination.name + ".partial")
    try:
        with raw_path.open("rb") as source:
            declared = int.from_bytes(source.read(4), "little")
            decoder = zlib.decompressobj()
            written = 0
            with converted.open("wb") as target:
                while True:
                    if cancel and cancel.is_set():
                        raise CancelledError(t("error.extraction_cancelled"))
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    output = decoder.decompress(block)
                    target.write(output)
                    written += len(output)
                output = decoder.flush()
                target.write(output)
                written += len(output)
                target.flush()
                os.fsync(target.fileno())
            if not decoder.eof or written != declared:
                raise FormatError(
                    t("error.zgfx_incomplete", written=written, declared=declared)
                )
        os.replace(converted, destination)
    except Exception:
        converted.unlink(missing_ok=True)
        raise
    finally:
        raw_path.unlink(missing_ok=True)


def _split_bank(bank: Path, cancel: Event | None, log: Log) -> list[Path]:
    """Separa el audio incrustado de un SoundBank, junto al `.bnk` original.

    El banco se conserva: hace falta para interpretar los eventos con wwiser.
    """
    try:
        media = parse_bank_media(bank)
    except FormatError as error:
        log(t("log.bank_unreadable", name=bank.name, error=error))
        return []
    if not media:
        return []

    folder = bank.with_name(bank.stem + "_wem")
    produced: list[Path] = []
    with bank.open("rb") as source:
        for item in media:
            if cancel and cancel.is_set():
                raise CancelledError(t("error.extraction_cancelled"))
            destination = folder / f"{item.file_id}.wem"
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(destination.name + ".partial")
            source.seek(item.offset)
            remaining = item.size
            try:
                with temporary.open("wb") as target:
                    while remaining:
                        block = source.read(min(1024 * 1024, remaining))
                        if not block:
                            raise FormatError(t("error.bank_truncated", name=bank.name))
                        target.write(block)
                        remaining -= len(block)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(temporary, destination)
            except Exception:
                temporary.unlink(missing_ok=True)
                raise
            produced.append(destination)
    log(t("log.bank_split", name=bank.name, count=len(produced), folder=folder.name))
    return produced


def _extract_chunked_members(
    archive: DeathinitiveObp,
    source: Path,
    base: int,
    segment_size: int,
    destinations: dict[int, Path],
    *,
    cancel: Event | None,
    progress: Progress | None,
    log: Log,
) -> list[Path]:
    """Extrae la variante en la que cada miembro tiene su propio stream zlib.

    No hace falta recorrer el payload entero: cada chunk se descomprime por
    separado, así que se salta directamente a los miembros seleccionados.
    """
    bounds = [member.chunk_offset or 0 for member in archive.members] + [segment_size]
    completed: list[Path] = []
    with source.open("rb") as file:
        for index in sorted(destinations):
            member = archive.members[index]
            if member.chunk_offset is None:
                raise FormatError(t("error.member_without_chunk", name=member.name))
            destination = destinations[index]
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(
                destination.name + (".zgfx.partial" if member.type_id == 12 else ".partial")
            )
            file.seek(base + member.chunk_offset + 4)
            remaining = bounds[index + 1] - member.chunk_offset - 4
            decoder = zlib.decompressobj()
            written = 0
            try:
                with temporary.open("wb") as target:
                    while remaining > 0 and not decoder.eof:
                        if cancel and cancel.is_set():
                            raise CancelledError(t("error.extraction_cancelled"))
                        packed = file.read(min(1024 * 1024, remaining))
                        if not packed:
                            break
                        remaining -= len(packed)
                        block = decoder.decompress(packed)
                        target.write(block)
                        written += len(block)
                        if progress:
                            progress(len(packed))
                    block = decoder.flush()
                    target.write(block)
                    written += len(block)
                    target.flush()
                    os.fsync(target.fileno())
                if written != member.size:
                    raise FormatError(
                        t("error.chunk_size", name=member.name, got=written, expected=member.size)
                    )
                if member.type_id == 12:
                    _convert_zgfx(temporary, destination, cancel)
                else:
                    os.replace(temporary, destination)
            except Exception:
                temporary.unlink(missing_ok=True)
                raise
            completed.append(destination)
            log(t("log.extracted_size", name=destination.name, size=human_size(destination.stat().st_size)))
            if member.type_id == 9:
                completed.extend(_split_bank(destination, cancel, log))
    return completed


def _extract_obp_member_entries(
    entries: list[Entry],
    output: Path,
    *,
    policy: str,
    cancel: Event | None,
    progress: Progress | None,
    log: Log,
) -> list[Path]:
    if not entries:
        return []
    first = entries[0]
    base = int(first.metadata["obp_base"])
    segment_size = int(first.metadata["obp_size"])
    archive = parse_deathinitive_obp(first.source, base=base, size=segment_size)
    selected: dict[int, Entry] = {}
    for entry in entries:
        if entry.source != first.source or int(entry.metadata["obp_base"]) != base:
            raise DarkstractorError(t("error.mixed_obp"))
        selected[int(entry.metadata["member_index"])] = entry

    reserved: set[Path] = set()
    destinations: dict[int, Path] = {}
    for index, entry in selected.items():
        destination = destination_for(output, entry.name, policy)
        if destination is None:
            log(t("log.skipped_exists", name=entry.name))
            continue
        if policy == "rename":
            destination = _unique_reserved(destination, reserved)
        destinations[index] = destination

    if not destinations:
        return []

    extract = (
        _extract_chunked_members
        if archive.variant == VARIANT_CHUNK_PER_MEMBER
        else _extract_single_stream_members
    )
    completed = extract(
        archive,
        first.source,
        base,
        segment_size,
        destinations,
        cancel=cancel,
        progress=progress,
        log=log,
    )
    written = set(completed)
    extracted = {index: path for index, path in destinations.items() if path in written}
    completed.extend(
        _export_models(archive, first.source, base, segment_size, extracted, cancel=cancel, log=log)
    )
    return completed


def _extract_single_stream_members(
    archive: DeathinitiveObp,
    source: Path,
    base: int,
    _segment_size: int,
    destinations: dict[int, Path],
    *,
    cancel: Event | None,
    progress: Progress | None,
    log: Log,
) -> list[Path]:
    """Extrae la variante de payload único recorriendo el stream una vez."""
    current_index = 0
    unpacked_position = 0
    current_target = None
    current_temp: Path | None = None
    current_destination: Path | None = None
    completed: list[Path] = []

    def finish_current() -> None:
        nonlocal current_target, current_temp, current_destination
        if current_target is None or current_temp is None or current_destination is None:
            return
        current_target.flush()
        os.fsync(current_target.fileno())
        current_target.close()
        member = archive.members[current_index]
        if member.type_id == 12:
            _convert_zgfx(current_temp, current_destination, cancel)
        else:
            os.replace(current_temp, current_destination)
        completed.append(current_destination)
        log(
            t(
                "log.extracted_size",
                name=current_destination.name,
                size=human_size(current_destination.stat().st_size),
            )
        )
        if member.type_id == 9:
            completed.extend(_split_bank(current_destination, cancel, log))
        current_target = None
        current_temp = None
        current_destination = None

    try:
        decoder = zlib.decompressobj()
        with source.open("rb") as stream:
            stream.seek(base + archive.stream_offset)
            remaining = archive.compressed_size
            while remaining and not decoder.eof:
                if cancel and cancel.is_set():
                    raise CancelledError(t("error.extraction_cancelled"))
                packed = stream.read(min(1024 * 1024, remaining))
                if not packed:
                    break
                remaining -= len(packed)
                if progress:
                    progress(len(packed))
                data = decoder.decompress(packed)
                data_offset = 0
                while data_offset < len(data):
                    while current_index < len(archive.members) and unpacked_position >= (
                        archive.members[current_index].offset + archive.members[current_index].size
                    ):
                        finish_current()
                        current_index += 1
                    if current_index >= len(archive.members):
                        raise FormatError(t("error.obp_payload_excess"))
                    member = archive.members[current_index]
                    member_end = member.offset + member.size
                    take = min(len(data) - data_offset, member_end - unpacked_position)
                    if current_index in destinations:
                        if current_target is None:
                            current_destination = destinations[current_index]
                            current_destination.parent.mkdir(parents=True, exist_ok=True)
                            current_temp = current_destination.with_name(
                                current_destination.name + (".zgfx.partial" if member.type_id == 12 else ".partial")
                            )
                            current_target = current_temp.open("wb")
                        current_target.write(data[data_offset : data_offset + take])
                    data_offset += take
                    unpacked_position += take
                    if unpacked_position == member_end:
                        finish_current()
                        current_index += 1
            tail = decoder.flush()
            if tail:
                # El tamaño de bloque de entrada hace que esto normalmente esté vacío.
                data_offset = 0
                while data_offset < len(tail):
                    if current_index >= len(archive.members):
                        raise FormatError(t("error.obp_payload_extra"))
                    member = archive.members[current_index]
                    member_end = member.offset + member.size
                    take = min(len(tail) - data_offset, member_end - unpacked_position)
                    if current_index in destinations:
                        if current_target is None:
                            current_destination = destinations[current_index]
                            current_destination.parent.mkdir(parents=True, exist_ok=True)
                            current_temp = current_destination.with_name(
                                current_destination.name + (".zgfx.partial" if member.type_id == 12 else ".partial")
                            )
                            current_target = current_temp.open("wb")
                        current_target.write(tail[data_offset : data_offset + take])
                    data_offset += take
                    unpacked_position += take
                    if unpacked_position == member_end:
                        finish_current()
                        current_index += 1
        if not decoder.eof or unpacked_position != archive.unpacked_size:
            raise FormatError(
                t("error.obp_payload_incomplete", done=unpacked_position, total=archive.unpacked_size)
            )
        return completed
    except Exception:
        if current_target is not None:
            current_target.close()
        if current_temp is not None:
            current_temp.unlink(missing_ok=True)
        raise


def _member_key(name: str, extension: str) -> str:
    """Nombre de un miembro para compararlo: sin extensión y sin mayúsculas."""
    folded = PurePosixPath(name.replace("\\", "/")).name.casefold()
    return folded.removesuffix(extension)


def package_textures(archive: DeathinitiveObp) -> dict[str, str]:
    """Las texturas del paquete por nombre, con el archivo que deja la extracción."""
    found: dict[str, str] = {}
    for member in archive.members:
        if member.type_id != TEXTURE_TYPE:
            continue
        file_name = PurePosixPath(member.name.replace("\\", "/")).name
        if not file_name.casefold().endswith(".dds"):
            file_name += ".dds"
        found.setdefault(_member_key(member.name, ".dds"), safe_relative_path(file_name).name)
    return found


def material_textures(
    archive: DeathinitiveObp,
    source: Path,
    base: int,
    segment_size: int,
    materials: Iterable[str],
    *,
    on_disk: dict[int, Path] | None = None,
    cancel: Event | None = None,
) -> dict[str, str]:
    """Textura de color de cada material que tenga su `.bmat` en el paquete.

    Devuelve, por nombre de material en minúsculas, el nombre de la textura
    tal como lo guarda el material. Los `.bmat` que ya estén en ``on_disk``
    (los que se acaban de extraer) se leen de ahí; los demás, del paquete, y
    todos en una sola pasada.
    """
    wanted = {name.casefold() for name in materials}
    positions = {
        _member_key(member.name, ".bmat"): index
        for index, member in enumerate(archive.members)
        if member.type_id == MATERIAL_TYPE
    }
    needed = {positions[name]: name for name in wanted if name in positions}
    on_disk = on_disk or {}
    contents: dict[int, bytes] = {}
    for index in needed:
        if index in on_disk:
            try:
                contents[index] = on_disk[index].read_bytes()
            except OSError:
                pass
    missing = [index for index in needed if index not in contents]
    if missing:
        contents.update(read_obp_members(source, base, segment_size, archive, missing, cancel=cancel))
    found: dict[str, str] = {}
    for index, name in needed.items():
        try:
            texture = diffuse_texture(parse_bod(contents[index]))
        except FormatError:
            continue
        if texture:
            found[name] = texture
    return found


def _write_text(destination: Path, writer: Callable[[object], None]) -> None:
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as target:
            writer(target)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _write_bytes(destination: Path, data: bytes) -> None:
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with temporary.open("wb") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _export_models(
    archive: DeathinitiveObp,
    source: Path,
    base: int,
    segment_size: int,
    extracted: dict[int, Path],
    *,
    cancel: Event | None,
    log: Log,
) -> list[Path]:
    """Escribe un `.obj` y su `.mtl` junto a cada `.2` recién extraído.

    El `.2` se conserva, igual que el `.bnk` junto a sus `.wem`. El `.mtl`
    apunta por nombre al DDS de la textura de color: si esa textura está en
    el mismo paquete, se extrae a la misma carpeta con ese nombre.
    """
    models: dict[int, tuple[Path, Model]] = {}
    for index, path in extracted.items():
        if archive.members[index].type_id != MODEL_TYPE:
            continue
        try:
            models[index] = (path, parse_model(path.read_bytes()))
        except FormatError as error:
            log(t("log.model_unreadable", name=path.name, error=error))
    if not models:
        return []

    names = [
        material.name
        for _path, model in models.values()
        for submesh in model.submeshes
        for material in submesh.materials
    ]
    try:
        textures = material_textures(
            archive, source, base, segment_size, names, on_disk=extracted, cancel=cancel
        )
    except FormatError as error:
        log(t("log.materials_unreadable", error=error))
        textures = {}
    files = package_textures(archive)

    produced: list[Path] = []
    for path, model in models.values():
        if cancel and cancel.is_set():
            raise CancelledError(t("error.extraction_cancelled"))
        mapping: dict[str, str | None] = {}
        for submesh in model.submeshes:
            for material in submesh.materials:
                texture = textures.get(material.name.casefold())
                if texture:
                    texture = files.get(_member_key(texture, ".dds")) or (
                        texture if texture.casefold().endswith(".dds") else texture + ".dds"
                    )
                mapping.setdefault(material.name, texture)
        obj_path = path.with_suffix(".obj")
        mtl_path = path.with_suffix(".mtl")
        _write_text(mtl_path, lambda target: write_mtl(mapping, target))
        _write_text(
            obj_path,
            lambda target: write_obj(model, target, label=path.stem, mtllib=mtl_path.name, cancel=cancel),
        )
        produced.extend((obj_path, mtl_path))
        log(
            t(
                "log.model_exported",
                name=obj_path.name,
                submeshes=len(model.submeshes),
                vertices=model.vertex_count,
                triangles=model.triangle_count,
            )
        )
    return produced


def _export_textures(
    extracted: Iterable[Path],
    *,
    policy: str,
    cancel: Event | None,
    converting: Converting | None,
    log: Log,
) -> list[Path]:
    """Escribe un `.png` junto a cada `.dds` recién extraído, que se conserva.

    Mira los archivos y no los miembros del paquete, así que vale igual para
    los que salen de un flujo suelto. La imagen va entera, con todas las caras
    si es un cubemap, y con los píxeles como están: a los mapas de normales no
    se les cambia el convenio, como sí hace el GLB. Un PNG que ya estuviera solo se pisa si se pidió sobrescribir:
    puede ser el de una extracción anterior, retocado y ya sin su DDS.
    """
    textures = [path for path in dict.fromkeys(extracted) if path.suffix.casefold() == ".dds"]
    # El avance va por tamaño: una textura de 4096 tarda mil veces más que un icono.
    sizes = [path.stat().st_size for path in textures]
    total = sum(sizes) or 1
    done = 0
    produced: list[Path] = []
    for number, (path, size) in enumerate(zip(textures, sizes), 1):
        if cancel and cancel.is_set():
            raise CancelledError(t("error.extraction_cancelled"))
        if converting:
            converting(path.name, number, len(textures), done / total)
        done += size
        destination = path.with_suffix(".png")
        if policy != "overwrite" and destination.exists():
            log(t("log.skipped_exists", name=destination.name))
            continue
        try:
            image = dds.decode_whole(path.read_bytes())
        except FormatError as error:
            log(t("log.texture_unreadable", name=path.name, error=error))
            continue
        _write_bytes(destination, dds.to_png(image, compression=PNG_COMPRESSION))
        produced.append(destination)
        log(t("log.texture_exported", name=destination.name, width=image.width, height=image.height))
    if converting:
        converting(None, len(textures), len(textures), 1.0)
    return produced


def _extract_upak_segment(
    entry: Entry,
    output: Path,
    *,
    auto_unpack: bool,
    policy: str,
    cancel: Event | None,
    progress: Progress | None,
    log: Log,
) -> list[Path]:
    base_name = entry.name[:-1] if entry.name.endswith(".") else entry.name
    if auto_unpack:
        try:
            members = list_obp_members(entry)
        except FormatError as error:
            log(t("log.no_table", error=error))
        else:
            log(t("log.deathinitive_table", count=len(members)))
            return _extract_obp_member_entries(
                members,
                output,
                policy=policy,
                cancel=cancel,
                progress=progress,
                log=log,
            )
        candidate = find_next_stream(
            entry.source,
            entry.offset,
            entry.offset + entry.size,
            scan_limit=min(entry.size, 8 * 1024 * 1024),
        )
        if candidate is not None:
            with entry.source.open("rb") as file:
                file.seek(candidate)
                decoder = zlib.decompressobj()
                magic = decoder.decompress(file.read(min(128 * 1024, entry.offset + entry.size - candidate)), 16)
            extension = extension_for_magic(magic)
            destination = destination_for(output, base_name + extension, policy)
            if destination is None:
                log(t("log.skipped_exists", name=base_name + extension))
                return []
            expected = declared_size_before(entry.source, candidate, entry.offset)
            stream = extract_stream(
                entry.source,
                candidate,
                entry.offset + entry.size,
                destination,
                expected_size=expected,
                cancel=cancel,
                progress=progress,
            )
            log(t("log.extracted_stream", name=destination.name, size=human_size(stream.unpacked_size)))
            return [destination]
    destination = destination_for(output, base_name + ".obp", policy)
    if destination is None:
        log(t("log.skipped_exists", name=f"{base_name}.obp"))
        return []
    _copy_range(entry, destination, cancel=cancel, progress=progress)
    log(t("log.extracted_raw", name=destination.name))
    return [destination]


def recover_all_zlib(
    entry: Entry,
    output: Path,
    *,
    policy: str,
    cancel: Event | None,
    progress: Progress | None,
    log: Log,
) -> list[Path]:
    results: list[Path] = []
    cursor = entry.offset
    end = entry.offset + entry.size
    index = 0
    while cursor < end:
        if cancel and cancel.is_set():
            raise CancelledError(t("error.extraction_cancelled"))
        candidate = find_next_stream(entry.source, cursor, end)
        if candidate is None:
            break
        expected = declared_size_before(entry.source, candidate, entry.offset)
        temporary_name = f"anim_streams/{index:05d}_0x{candidate:08x}.bin"
        destination = destination_for(output, temporary_name, policy)
        if destination is None:
            cursor = candidate + 2
            index += 1
            continue
        try:
            stream = extract_stream(
                entry.source,
                candidate,
                end,
                destination,
                expected_size=expected,
                cancel=cancel,
                progress=progress,
            )
        except FormatError:
            # Los bytes comprimidos pueden contener una cabecera zlib aparente.
            # Continuamos el escaneo como hace offzip en vez de abortar todo.
            destination.unlink(missing_ok=True)
            cursor = candidate + 1
            continue
        extension = extension_for_magic(stream.magic)
        final = destination.with_suffix(extension)
        if final != destination:
            if final.exists():
                final = destination_for(output, str(final.relative_to(output)), policy) or destination
            os.replace(destination, final)
        results.append(final)
        log(t("log.stream", index=index + 1, offset=candidate, size=human_size(stream.unpacked_size)))
        cursor = candidate + max(stream.compressed_size, 2)
        index += 1
    if not results:
        raise FormatError(t("error.no_zlib_streams"))
    return results


def extract_entries(
    entries: Iterable[Entry],
    output: Path,
    *,
    auto_unpack: bool = True,
    png: bool = False,
    policy: str = "rename",
    cancel: Event | None = None,
    progress: Progress | None = None,
    converting: Converting | None = None,
    log: Log | None = None,
) -> list[Path]:
    """Extrae las entradas y devuelve los archivos escritos.

    Con ``png``, cada `.dds` que salga lleva al lado su `.png`, venga de donde
    venga. Se convierten al acabar cada paquete, no todos al final, y de cada
    textura avisa ``converting``: ``progress`` solo cuenta lo que se lee.
    """
    log = log or (lambda _message: None)
    output.mkdir(parents=True, exist_ok=True)
    entries = list(entries)
    results: list[Path] = []
    processed_obp_groups: set[tuple[Path, int]] = set()
    for entry in entries:
        if cancel and cancel.is_set():
            raise CancelledError(t("error.extraction_cancelled"))
        if entry.kind.startswith("obp-"):
            key = (entry.source, int(entry.metadata["obp_base"]))
            if key in processed_obp_groups:
                continue
            processed_obp_groups.add(key)
            log(t("log.processing_internal", name=entry.metadata["obp_outer_name"]))
            group = [
                candidate
                for candidate in entries
                if candidate.kind.startswith("obp-")
                and candidate.source == key[0]
                and int(candidate.metadata["obp_base"]) == key[1]
            ]
            written = _extract_obp_member_entries(
                group, output, policy=policy, cancel=cancel, progress=progress, log=log
            )
        elif entry.kind == "upak-segment":
            log(t("log.processing", name=entry.name))
            written = _extract_upak_segment(
                entry, output, auto_unpack=auto_unpack, policy=policy,
                cancel=cancel, progress=progress, log=log
            )
        elif entry.kind == "zlib-all":
            log(t("log.processing", name=entry.name))
            written = recover_all_zlib(entry, output, policy=policy, cancel=cancel, progress=progress, log=log)
        else:
            log(t("log.processing", name=entry.name))
            destination = destination_for(output, entry.name, policy)
            if destination is None:
                log(t("log.skipped_exists", name=entry.name))
                continue
            _copy_range(entry, destination, cancel=cancel, progress=progress)
            written = [destination]
            log(t("log.extracted", name=entry.name))
        results.extend(written)
        if png:
            results.extend(
                _export_textures(written, policy=policy, cancel=cancel, converting=converting, log=log)
            )
    return results


def estimate_source_bytes(entries: Iterable[Entry]) -> int:
    """Bytes que se leerán del disco, la unidad que reporta `Progress`.

    No coincide con lo que se escribe: un segmento comprimido se recorre una
    sola vez aunque produzca decenas de recursos, y de la variante por chunks
    solo se leen los miembros elegidos.
    """
    total = 0
    whole_segments: set[tuple[Path, int]] = set()
    for entry in entries:
        if not entry.kind.startswith("obp-"):
            total += entry.size
            continue
        span = entry.metadata.get("chunk_span")
        if span is not None:
            total += int(span)
            continue
        key = (entry.source, int(entry.metadata["obp_base"]))
        if key in whole_segments:
            continue
        whole_segments.add(key)
        total += int(entry.metadata["compressed_size"])
    return total


class ExtractionProgress:
    """Reparte la barra entre leer los paquetes y convertir sus texturas.

    Las texturas de un paquete se convierten después de leerlo, y eso tarda
    bastante más. Contando solo lo leído, la barra se quedaría parada, y al
    100 % en el último. Aquí cada paquete ocupa lo que se leyó de él más
    `CONVERT_WORK` veces eso, que se llena según avanza la conversión.
    """

    def __init__(self, entries: Iterable[Entry], *, auto_unpack: bool, png: bool) -> None:
        entries = list(entries)
        # Sin texturas a la vista no se guarda sitio para convertirlas: la barra
        # de un vídeo daría un salto al final. Los flujos de animación del juego
        # tampoco las traen.
        kinds = {"obp-dds", "upak-segment"} if auto_unpack else {"obp-dds"}
        self._convert_work = CONVERT_WORK if png and any(entry.kind in kinds for entry in entries) else 0
        self.source = estimate_source_bytes(entries)
        self.total = self.source * (1 + self._convert_work)
        self.done = 0
        self.read = 0
        #: Textura en curso: nombre, número y cuántas hay en su paquete.
        self.texture: tuple[str, int, int] | None = None
        #: Lo leído hasta el paquete anterior.
        self._finished = 0

    def on_read(self, count: int) -> None:
        self.read += count
        self.done += count

    def on_converting(self, name: str | None, number: int, count: int, fraction: float) -> None:
        package = self.read - self._finished
        self.done = self._finished * (1 + self._convert_work) + package
        self.done += round(package * self._convert_work * fraction)
        self.texture = None if name is None else (name, number, count)
        if name is None:
            self._finished = self.read


def estimate_output_bytes(entries: Iterable[Entry], *, auto_unpack: bool, png: bool = False) -> int:
    """Reserva de disco para el resultado, con margen para lo que se expande."""
    entries = list(entries)
    total = sum(entry.size for entry in entries)
    if auto_unpack and any(entry.kind in ("upak-segment", "zlib-all") for entry in entries):
        # zlib puede expandirse mucho; una reserva conservadora evita llenar el
        # disco a mitad de la extracción.
        total *= 3
    # Cada `.2` sale además como `.obj`, que es texto y ocupa más.
    total += OBJ_SIZE_FACTOR * sum(entry.size for entry in entries if entry.kind == "obp-model")
    if png:
        # Sin separar los recursos, un paquete sale como `.obp` y no hay DDS.
        sources = ("obp-dds", "zlib-all", "upak-segment") if auto_unpack else ("obp-dds", "zlib-all")
        total += PNG_SIZE_FACTOR * sum(entry.size for entry in entries if entry.kind in sources)
    return total


def ensure_free_space(output: Path, required: int) -> None:
    probe = output
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < required:
        raise DarkstractorError(
            t("error.not_enough_space", required=human_size(required), free=human_size(free))
        )
