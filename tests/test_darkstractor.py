# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

from __future__ import annotations

import ast
import collections
import contextlib
import copy
import gc
import io
import itertools
import json
import math
import os
import re
import string
import struct
import shutil
import sys
import threading
import time
import tkinter as tk
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from tkinter import font as tkfont
from unittest import mock

from darkstractor import cli
from darkstractor.clips import choose_among, choose_named, find_clips, make_puppet, package_clips, unique_names
from darkstractor.errors import CancelledError, DarkstractorError, FormatError
from darkstractor.export_dialog import ExportDialog
from darkstractor.fonts import FONT_SETS, LATIN, UiFonts, font_set
from darkstractor.formats import dds
from darkstractor.i18n import (
    CATALOGS,
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    get_language,
    resolve_language,
    set_language,
    t,
)
from darkstractor.locales import en, es, zh_hans
from darkstractor.formats.anm import Curve, compose, parse_anm, read_outline
from darkstractor.formats.bnk import parse_bank_media
from darkstractor.formats.bod import CLASS_KEY, BodRef, parse_bod, read_bod
from darkstractor.formats.deathinitive_obp import parse_deathinitive_obp
from darkstractor.formats.material import diffuse_texture, is_two_sided, normal_texture, texture_parameters
from darkstractor.formats.model import looks_like_model, parse_model
from darkstractor.formats.obj import write_mtl, write_obj
from darkstractor.export_glb import (
    SceneSkeleton,
    export_glb,
    export_glbs,
    find_animations,
    gltf_normal_map,
    place_parts,
    scene_skeleton,
)
from darkstractor.formats.object3d import (
    IDENTITY,
    Node,
    column_major,
    decompose,
    invert,
    multiply,
    multiply_quaternions,
    node_matrix,
    node_quaternion,
    node_transforms,
    skeleton_nodes,
    transform_point,
    visuals,
)
from darkstractor.rigs import Rig, build_skeleton, choose_rig
from darkstractor import gl, viewer3d
from darkstractor.gl import GLUnavailable
from darkstractor.scene import Scene, load_scene, scene_from_model
from darkstractor.textures import (
    TextureOptions,
    TextureSet,
    find_textures,
    load_textures,
    prepare_texture,
    uses_cutout,
)
from darkstractor.formats.manifest import parse_manifest
from darkstractor.formats.zlib_stream import (
    _HEADER_PATTERN,
    _looks_like_header,
    declared_size_before,
    extract_stream,
    find_next_stream,
)
from darkstractor.models import Archive, Entry
from darkstractor.settings import load_settings, parse_scale, resolve_collision, save_settings
from darkstractor.service import (
    CONVERT_WORK,
    ExtractionProgress,
    destination_for,
    estimate_output_bytes,
    estimate_source_bytes,
    extract_entries,
    kind_label,
    list_obp_members,
    looks_like_game,
    read_member_bytes,
    safe_relative_path,
    scan_game,
)

SCRATCH = Path(__file__).parent / ".tmp"
PACKAGE = Path(__file__).resolve().parent.parent / "darkstractor"


class LanguageMixin:
    """Fija el idioma de cada test y deja el que hubiera al terminar.

    El idioma activo es estado global del proceso: un test que lo cambia sin
    restaurarlo haría depender a los siguientes del orden de ejecución.
    """

    language = DEFAULT_LANGUAGE

    def setUp(self) -> None:
        super().setUp()
        self._previous_language = get_language()
        set_language(self.language)

    def tearDown(self) -> None:
        set_language(self._previous_language)
        super().tearDown()


class WindowMixin:
    """Recoge en este hilo lo que dejan las ventanas de cada test.

    Tcl aborta el proceso entero si un intérprete se borra desde otro hilo, y eso
    hacía el recolector de Python cuando le tocaba pasar en el de una búsqueda.
    """

    def setUp(self) -> None:
        super().setUp()
        # La primera limpieza que se apunta es la última en correr.
        self.addCleanup(self._collect_windows)

    def _collect_windows(self) -> None:
        for name in ("app", "root", "window"):
            self.__dict__.pop(name, None)
        gc.collect()


def make_dds_file(
    payload: bytes,
    *,
    width: int = 4,
    height: int = 4,
    mipmaps: int = 1,
    fourcc: bytes | None = b"DXT1",
    bits: int = 0,
    masks: tuple[int, int, int, int] = (0, 0, 0, 0),
    alpha_pixels: bool = False,
    pixel_flags: int | None = None,
    caps2: int = 0,
    depth: int = 0,
) -> bytes:
    """DDS mínimo pero válido: lo que se lee son sus 128 bytes de cabecera."""
    header = bytearray(128)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<I", header, 8, 0x000A1007)
    struct.pack_into("<IIIII", header, 12, height, width, len(payload), depth, mipmaps)
    struct.pack_into("<I", header, 76, 32)
    if fourcc is not None:
        struct.pack_into("<I", header, 80, 0x4 | (0x1 if alpha_pixels else 0))
        header[84:88] = fourcc
    else:
        flags = 0x40 | (0x1 if masks[3] else 0) if pixel_flags is None else pixel_flags
        struct.pack_into("<I", header, 80, flags)
        struct.pack_into("<I", header, 88, bits)
        struct.pack_into("<IIII", header, 92, *masks)
    struct.pack_into("<II", header, 108, 0x1000, caps2)
    return bytes(header) + payload


def make_dds(payload: bytes = b"12345678") -> bytes:
    return make_dds_file(payload)


#: Rojo y azul puros en 565, los dos extremos de una paleta BC.
RED565 = 0xF800
BLUE565 = 0x001F

#: `dwCaps2` de un cubemap con sus seis caras y de una textura de volumen.
CUBEMAP = 0xFE00
VOLUME = 0x200000


def bc1_block(c0: int, c1: int, codes: list[int]) -> bytes:
    bits = 0
    for index, code in enumerate(codes):
        bits |= (code & 3) << (index * 2)
    return struct.pack("<HHI", c0, c1, bits)


def bc3_block(a0: int, a1: int, alpha_codes: list[int], c0: int, c1: int, codes: list[int]) -> bytes:
    packed = 0
    for index, code in enumerate(alpha_codes):
        packed |= (code & 7) << (index * 3)
    return bytes((a0, a1)) + packed.to_bytes(6, "little") + bc1_block(c0, c1, codes)


def solid_bc1(colour: int, blocks: int) -> bytes:
    """Bloques BC1 de un único color, para distinguir niveles mipmap."""
    return bc1_block(colour, colour, [0] * 16) * blocks


def make_bnk(media: list[tuple[int, bytes]]) -> bytes:
    """SoundBank de Wwise con audio incrustado en DIDX/DATA."""
    index = bytearray()
    payload = bytearray()
    for file_id, audio in media:
        index += struct.pack("<III", file_id, len(payload), len(audio))
        payload += audio
    return (
        b"BKHD" + struct.pack("<I", 8) + bytes(8)
        + b"DIDX" + struct.pack("<I", len(index)) + bytes(index)
        + b"DATA" + struct.pack("<I", len(payload)) + bytes(payload)
        + b"HIRC" + struct.pack("<I", 4) + bytes(4)
    )


def make_obp(members: list[tuple[int, bytes, bytes]], *, named: bool = True, variant: int = 0) -> bytes:
    """Construye un OBPK sintético.

    Con ``named=False`` reproduce la variante que usan la mayoría de los
    paquetes de ``maps.upak``: solo hashes, sin tabla de nombres. Con
    ``variant=1``, la que comprime cada miembro en su propio stream y guarda
    offsets de chunk en lugar de tamaños.
    """
    payload_offset = 512
    if variant == 1:
        chunks = [struct.pack("<I", len(data)) + zlib.compress(data, 9) for _t, _n, data in members]
        table_values = []
        cursor = payload_offset
        for chunk in chunks:
            table_values.append(cursor)
            cursor += len(chunk)
        payload = b"".join(chunks)
    else:
        table_values = [len(data) for _t, _n, data in members]
        raw = b"".join(data for _t, _n, data in members)
        payload = struct.pack("<I", len(raw)) + zlib.compress(raw, 9)

    groups: list[tuple[int, list[tuple[bytes, bytes]]]] = []
    for type_id, name, data in members:
        if not groups or groups[-1][0] != type_id:
            groups.append((type_id, []))
        groups[-1][1].append((name, data))

    table_offset = 30
    table = bytearray()
    table += struct.pack("<IIII", len(groups), len(members), 0, 0)
    table += struct.pack("<IIII", 0, 0, 0, 0)
    for type_id, group_members in groups:
        table += struct.pack("<IIII", type_id, len(group_members), 0, 0)
        table += bytes(len(group_members))
    if named:
        table += struct.pack("<I", 0) + b"\0"
        for _type_id, name, _data in members:
            table += struct.pack("<III", 0, 0, len(name)) + name
    names_end = table_offset + len(table)
    for _type_id, group_members in groups:
        for _name, _data in group_members:
            table += struct.pack("<II", 0, 0)
    for value in table_values:
        table += struct.pack("<I", value)
    metadata_size = table_offset + len(table) - names_end

    header = b"OBPK\0" + struct.pack(
        "<IIIIII",
        9,
        table_offset,
        names_end - table_offset,
        names_end,
        metadata_size,
        payload_offset,
    ) + bytes([variant])
    result = header + table
    result += bytes(payload_offset - len(result))
    return result + payload + bytes(0 if variant == 1 else 128)


def make_manifest(
    paths: list[bytes],
    packs: list[bytes],
    assets: list[tuple[bytes, int, int, int]],
    *,
    version: int = 0x0D,
) -> bytes:
    """`manifest.bin` sintético.

    Cada recurso es ``(nombre, índice de ruta, índice de paquete, offset)``.
    Desde la versión 0x0D los offsets son de 64 bits, que es lo que trae
    Deathinitive; por debajo son de 32.
    """
    data = bytearray(struct.pack("<I", version) + bytes(4 * 10))
    data += struct.pack("<II", len(paths), 0)
    for name in paths:
        data += struct.pack("<QI", 0, len(name)) + name
    data += struct.pack("<I", len(packs))
    for pack in packs:
        data += struct.pack("<BH", 0, len(pack)) + pack
    data += struct.pack("<I", len(assets))
    for filename, path_index, pack_index, offset in assets:
        data += struct.pack("<B", len(filename)) + filename
        data += struct.pack("<QHH", 0, 0, path_index)
        data += struct.pack("<BBBBB", 0, 0, pack_index, 0, 0)
        data += struct.pack("<Q" if version >= 0x0D else "<I", offset)
    return bytes(data)


class PathSafetyTests(unittest.TestCase):
    def test_rejects_parent_traversal(self) -> None:
        with self.assertRaises(Exception):
            safe_relative_path("../../Windows/system.ini")

    def test_sanitizes_windows_names(self) -> None:
        self.assertEqual(safe_relative_path("media/CON/file?.dds"), Path("media/_CON/file_.dds"))

    def test_collision_renaming(self) -> None:
        existing = SCRATCH / "file.bod"
        existing.write_bytes(b"old")
        try:
            self.assertEqual(destination_for(SCRATCH, "file.bod", "rename"), SCRATCH / "file_1.bod")
        finally:
            existing.unlink(missing_ok=True)


class ZlibTests(unittest.TestCase):
    def test_finds_and_extracts_stream_with_declared_size(self) -> None:
        payload = b"BOD" + bytes(range(256)) * 20
        compressed = zlib.compress(payload, 9)
        source = SCRATCH / "sample.upak"
        destination = SCRATCH / "sample.bod"
        try:
            source.write_bytes(b"header" + struct.pack("<I", len(payload)) + compressed + b"tail")
            offset = find_next_stream(source, 0, source.stat().st_size)
            self.assertEqual(offset, 10)
            self.assertEqual(declared_size_before(source, offset), len(payload))
            result = extract_stream(
                source,
                offset,
                source.stat().st_size,
                destination,
                expected_size=len(payload),
            )
            self.assertEqual(result.magic[:3], b"BOD")
            self.assertEqual(destination.read_bytes(), payload)
        finally:
            source.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)


class DeathinitiveObpTests(unittest.TestCase):
    def test_lists_and_extracts_named_members_and_converts_zgfx(self) -> None:
        dds = make_dds()
        gfx = b"GFX" + b"movie-data"
        zgfx = struct.pack("<I", len(gfx)) + zlib.compress(gfx)
        data = make_obp([(6, b"texture", dds), (12, b"menu", zgfx)])

        source = SCRATCH / "fixture.upak"
        output_dir = SCRATCH / "fixture"
        try:
            source.write_bytes(data)
            parsed = parse_deathinitive_obp(source)
            self.assertEqual([(member.name, member.type_id) for member in parsed.members], [("texture", 6), ("menu", 12)])
            outer = Entry("fixture.", 0, len(data), source, "upak-segment")
            members = list_obp_members(outer)
            self.assertEqual([entry.name for entry in members], ["fixture/texture.dds", "fixture/menu.gfx"])
            results = extract_entries(members, SCRATCH)
            self.assertEqual(len(results), 2)
            self.assertEqual((output_dir / "texture.dds").read_bytes(), dds)
            self.assertEqual((output_dir / "menu.gfx").read_bytes(), gfx)
        finally:
            source.unlink(missing_ok=True)
            shutil.rmtree(output_dir, ignore_errors=True)

    def test_recovers_typed_members_when_the_name_table_is_absent(self) -> None:
        dds = make_dds()
        model = b"MODEL" + bytes(64)
        data = make_obp([(6, b"texture", dds), (2, b"model", model)], named=False)

        source = SCRATCH / "sin_nombres.upak"
        output_dir = SCRATCH / "sin_nombres"
        try:
            source.write_bytes(data)
            parsed = parse_deathinitive_obp(source)
            self.assertEqual([member.type_id for member in parsed.members], [6, 2])
            self.assertEqual([member.size for member in parsed.members], [len(dds), len(model)])
            self.assertEqual(
                [member.name for member in parsed.members], ["archivo_00000", "archivo_00001"]
            )
            outer = Entry("sin_nombres.", 0, len(data), source, "upak-segment")
            members = list_obp_members(outer)
            self.assertEqual(
                [entry.name for entry in members],
                ["sin_nombres/archivo_00000.dds", "sin_nombres/archivo_00001.2"],
            )
            extract_entries(members, SCRATCH)
            self.assertEqual((output_dir / "archivo_00000.dds").read_bytes(), dds)
            self.assertEqual((output_dir / "archivo_00001.2").read_bytes(), model)
        finally:
            source.unlink(missing_ok=True)
            shutil.rmtree(output_dir, ignore_errors=True)

    def test_extracts_the_variant_that_compresses_each_member_apart(self) -> None:
        dds = make_dds()
        model = b"MODEL" + bytes(2048)
        data = make_obp([(6, b"texture", dds), (2, b"model", model)], variant=1)

        source = SCRATCH / "por_chunks.upak"
        output_dir = SCRATCH / "por_chunks"
        try:
            source.write_bytes(data)
            parsed = parse_deathinitive_obp(source)
            self.assertEqual(parsed.variant, 1)
            self.assertEqual([member.size for member in parsed.members], [len(dds), len(model)])
            # Cada miembro apunta a su propio stream, no a una posición del payload común.
            self.assertEqual([member.chunk_offset for member in parsed.members][0], 512)
            self.assertTrue(all(member.chunk_offset for member in parsed.members))

            outer = Entry("por_chunks.", 0, len(data), source, "upak-segment")
            extract_entries(list_obp_members(outer), SCRATCH)
            self.assertEqual((output_dir / "texture.dds").read_bytes(), dds)
            self.assertEqual((output_dir / "model.2").read_bytes(), model)
        finally:
            source.unlink(missing_ok=True)
            shutil.rmtree(output_dir, ignore_errors=True)

    def test_splits_the_audio_embedded_in_a_soundbank(self) -> None:
        first, second = b"RIFF" + bytes(60), b"RIFF" + bytes(28)
        bank = make_bnk([(1234, first), (5678, second)])
        data = make_obp([(9, b"combat", bank)])

        source = SCRATCH / "con_banco.upak"
        output_dir = SCRATCH / "con_banco"
        try:
            source.write_bytes(data)
            outer = Entry("con_banco.", 0, len(data), source, "upak-segment")
            results = extract_entries(list_obp_members(outer), SCRATCH)
            # El banco se conserva y el audio sale aparte.
            self.assertEqual((output_dir / "combat.bnk").read_bytes(), bank)
            self.assertEqual((output_dir / "combat_wem" / "1234.wem").read_bytes(), first)
            self.assertEqual((output_dir / "combat_wem" / "5678.wem").read_bytes(), second)
            self.assertEqual(len(results), 3)
        finally:
            source.unlink(missing_ok=True)
            shutil.rmtree(output_dir, ignore_errors=True)

    def test_reports_no_media_for_a_soundbank_that_only_has_events(self) -> None:
        bank = SCRATCH / "solo_eventos.bnk"
        try:
            bank.write_bytes(
                b"BKHD" + struct.pack("<I", 8) + bytes(8) + b"HIRC" + struct.pack("<I", 4) + bytes(4)
            )
            self.assertEqual(parse_bank_media(bank), [])
        finally:
            bank.unlink(missing_ok=True)

    def test_rejects_a_table_whose_sizes_do_not_match_the_payload(self) -> None:
        data = bytearray(make_obp([(6, b"texture", make_dds())]))
        payload_offset = struct.unpack_from("<I", data, 5 + 20)[0]
        struct.pack_into("<I", data, payload_offset, 12345)

        source = SCRATCH / "descuadrado.upak"
        try:
            source.write_bytes(bytes(data))
            with self.assertRaises(FormatError):
                parse_deathinitive_obp(source)
        finally:
            source.unlink(missing_ok=True)


class ProgressEstimateTests(unittest.TestCase):
    """La barra de progreso mide bytes leídos del origen, no bytes escritos."""

    def test_counts_a_shared_stream_once(self) -> None:
        data = make_obp([(6, b"texture", make_dds()), (2, b"model", b"MODEL" + bytes(64))])
        source = SCRATCH / "estimacion.upak"
        try:
            source.write_bytes(data)
            outer = Entry("estimacion.", 0, len(data), source, "upak-segment")
            members = list_obp_members(outer)
            compressed = int(members[0].metadata["compressed_size"])
            # Los dos miembros salen de la misma pasada: el coste no se duplica,
            # y pedir solo uno no la abarata.
            self.assertEqual(estimate_source_bytes(members), compressed)
            self.assertEqual(estimate_source_bytes(members[:1]), compressed)
        finally:
            source.unlink(missing_ok=True)

    def test_counts_only_the_chunks_selected(self) -> None:
        data = make_obp(
            [(6, b"texture", make_dds()), (2, b"model", b"MODEL" + bytes(2048))], variant=1
        )
        source = SCRATCH / "estimacion_chunks.upak"
        try:
            source.write_bytes(data)
            outer = Entry("estimacion_chunks.", 0, len(data), source, "upak-segment")
            members = list_obp_members(outer)
            spans = [int(member.metadata["chunk_span"]) for member in members]
            self.assertEqual(estimate_source_bytes(members), sum(spans))
            self.assertEqual(estimate_source_bytes(members[1:]), spans[1])
            self.assertLess(spans[1], sum(spans))
        finally:
            source.unlink(missing_ok=True)

    def test_progress_stays_within_the_estimate(self) -> None:
        # El modelo se comprime muchísimo: si el progreso contara bytes ya
        # descomprimidos, aquí se saldría de la barra.
        data = make_obp([(6, b"texture", make_dds()), (2, b"model", b"MODEL" + bytes(4096))])
        source = SCRATCH / "progreso.upak"
        output_dir = SCRATCH / "progreso"
        try:
            source.write_bytes(data)
            outer = Entry("progreso.", 0, len(data), source, "upak-segment")
            members = list_obp_members(outer)
            reported: list[int] = []
            extract_entries(members, SCRATCH, progress=reported.append)
            self.assertTrue(reported)
            self.assertLessEqual(sum(reported), estimate_source_bytes(members))
        finally:
            source.unlink(missing_ok=True)
            shutil.rmtree(output_dir, ignore_errors=True)


class ManifestTests(unittest.TestCase):
    """`manifest.bin` es la puerta de entrada de todo `scan_game`."""

    def setUp(self) -> None:
        self.media = SCRATCH / "media_manifest"
        self.media.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.media, ignore_errors=True)

    def _write(self, data: bytes, pack_size: int = 4096) -> Path:
        (self.media / "media.upak").write_bytes(bytes(pack_size))
        manifest = self.media / "manifest.bin"
        manifest.write_bytes(data)
        return manifest

    def test_reads_64_bit_offsets_and_derives_sizes(self) -> None:
        manifest = self._write(
            make_manifest(
                [b"textures", b""],
                [b"media"],
                [
                    (b"hero", 0, 0, 0),
                    (b"sky", 0, 0, 1024),
                    (b"suelto", 1, 0, 3072),
                    # 0xFF marca un recurso que no vive en ningún paquete.
                    (b"fantasma", 0, 0xFF, 0),
                ],
            )
        )
        entries = parse_manifest(manifest, self.media)
        self.assertEqual(
            [entry.name for entry in entries],
            ["media/textures/hero.", "media/textures/sky.", "media/suelto."],
        )
        # El tamaño sale del offset siguiente, y el último llega al final del .upak.
        self.assertEqual([entry.size for entry in entries], [1024, 2048, 1024])
        self.assertTrue(all(entry.kind == "upak-segment" for entry in entries))

    def test_reads_32_bit_offsets_on_older_versions(self) -> None:
        manifest = self._write(
            make_manifest([b"ui"], [b"media"], [(b"boton", 0, 0, 512)], version=0x0C)
        )
        entries = parse_manifest(manifest, self.media)
        self.assertEqual([(entry.name, entry.offset) for entry in entries], [("media/ui/boton.", 512)])

    def test_rejects_an_index_outside_the_tables(self) -> None:
        manifest = self._write(make_manifest([b"ui"], [b"media"], [(b"boton", 9, 0, 0)]))
        with self.assertRaises(FormatError):
            parse_manifest(manifest, self.media)

    def test_ignores_packs_that_are_not_installed(self) -> None:
        manifest = self._write(make_manifest([b"ui"], [b"ausente"], [(b"boton", 0, 0, 0)]))
        self.assertEqual(parse_manifest(manifest, self.media), [])


class HeaderScanTests(unittest.TestCase):
    def test_the_compiled_pattern_matches_the_reference_rule(self) -> None:
        """El barrido rápido debe encontrar exactamente lo mismo que la regla."""
        # Tres bytes que abren dos cabeceras solapadas: una alternancia sin
        # lookahead consumiría la primera y se comería la segunda.
        overlapping = next(
            bytes([first, middle, third])
            for first in range(256)
            for middle in range(256)
            if _looks_like_header(first, middle)
            for third in range(256)
            if _looks_like_header(middle, third)
        )
        data = bytes((index * 37 + index // 251) % 256 for index in range(60_000))
        data += overlapping + zlib.compress(b"carga" * 500, 9) + bytes(64)
        expected = [
            index
            for index in range(len(data) - 1)
            if _looks_like_header(data[index], data[index + 1])
        ]
        self.assertEqual([match.start() for match in _HEADER_PATTERN.finditer(data)], expected)
        self.assertTrue(any(b - a == 1 for a, b in zip(expected, expected[1:])))


class SettingsTests(unittest.TestCase):
    """Las preferencias nunca pueden impedir que la aplicación arranque."""

    def setUp(self) -> None:
        self.config = SCRATCH / "config.json"

    def tearDown(self) -> None:
        self.config.unlink(missing_ok=True)

    def test_round_trip_drops_unknown_keys(self) -> None:
        save_settings(
            {"game": "C:/juego", "collision": "skip", "inyectado": "no deberia sobrevivir"},
            self.config,
        )
        self.assertEqual(load_settings(self.config), {"game": "C:/juego", "collision": "skip"})

    def test_the_language_survives_saving_and_loading(self) -> None:
        for code in ("es", "zh-Hans"):
            with self.subTest(language=code):
                save_settings({"language": code}, self.config)
                self.assertEqual(load_settings(self.config), {"language": code})

    def test_an_unknown_saved_language_falls_back_to_english(self) -> None:
        self.config.write_text('{"language": "fr"}', encoding="utf-8")
        self.assertEqual(load_settings(self.config), {"language": "en"})

    def test_the_old_collision_labels_are_migrated_to_their_keys(self) -> None:
        # Así guardaban la política las versiones anteriores: con la etiqueta
        # española del desplegable.
        for label, policy in (("Renombrar", "rename"), ("Omitir", "skip"), ("Sobrescribir", "overwrite")):
            with self.subTest(label=label):
                self.assertEqual(resolve_collision(label), policy)
                self.config.write_text(f'{{"collision": "{label}"}}', encoding="utf-8")
                self.assertEqual(load_settings(self.config), {"collision": policy})

    def test_collision_keys_pass_and_anything_else_becomes_rename(self) -> None:
        for policy in ("rename", "skip", "overwrite"):
            self.assertEqual(resolve_collision(policy), policy)
        for junk in (None, "", "Rename", "omitir", 3, ["skip"]):
            with self.subTest(junk=junk):
                self.assertEqual(resolve_collision(junk), "rename")

    def test_a_scale_is_any_positive_number_with_point_or_comma(self) -> None:
        for value, expected in (("0,03", 0.03), (" 2.5 ", 2.5), (1, 1.0), (0.5, 0.5)):
            with self.subTest(value=value):
                self.assertEqual(parse_scale(value), expected)
        for junk in ("", "abc", "0", "-1", "nan", "inf", "1,2,3", True, None, [1]):
            with self.subTest(junk=junk):
                self.assertIsNone(parse_scale(junk))

    def test_the_glb_options_survive_and_junk_goes_back_to_normal(self) -> None:
        save_settings({"glb_scale": 0.03, "glb_texture_side": 512}, self.config)
        self.assertEqual(load_settings(self.config), {"glb_scale": 0.03, "glb_texture_side": 512})
        self.config.write_text('{"glb_scale": "x", "glb_texture_side": 777}', encoding="utf-8")
        self.assertEqual(load_settings(self.config), {"glb_scale": 1.0, "glb_texture_side": 2048})

    def test_the_png_option_survives_saving_and_loading(self) -> None:
        for value in (True, False):
            with self.subTest(value=value):
                save_settings({"png": value}, self.config)
                self.assertEqual(load_settings(self.config), {"png": value})

    def test_a_missing_file_is_not_an_error(self) -> None:
        self.assertEqual(load_settings(SCRATCH / "no_existe.json"), {})

    def test_a_corrupt_file_is_not_an_error(self) -> None:
        self.config.write_text("{esto no es json", encoding="utf-8")
        self.assertEqual(load_settings(self.config), {})

    def test_a_json_that_is_not_an_object_is_ignored(self) -> None:
        self.config.write_text("[1, 2, 3]", encoding="utf-8")
        self.assertEqual(load_settings(self.config), {})


class GameDetectionTests(unittest.TestCase):
    def test_requires_both_the_manifest_and_the_executable(self) -> None:
        root = SCRATCH / "instalacion"
        try:
            (root / "media").mkdir(parents=True, exist_ok=True)
            self.assertFalse(looks_like_game(root))
            (root / "media" / "manifest.bin").write_bytes(b"x")
            # Solo con el manifiesto todavía no basta: podría ser otro juego.
            self.assertFalse(looks_like_game(root))
            (root / "Darksiders2.exe").write_bytes(b"x")
            self.assertTrue(looks_like_game(root))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_a_path_that_does_not_exist_is_not_the_game(self) -> None:
        self.assertFalse(looks_like_game(SCRATCH / "ni_existe"))


def png_contents(blob: bytes) -> tuple[int, int, int, bytes]:
    """Devuelve ancho, alto, tipo de color y los bytes ya descomprimidos."""
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("No empieza por la firma PNG")
    position, width, height, colour, payload = 8, 0, 0, 0, b""
    while position < len(blob):
        length = struct.unpack_from(">I", blob, position)[0]
        tag = blob[position + 4 : position + 8]
        body = blob[position + 8 : position + 8 + length]
        if tag == b"IHDR":
            width, height, _depth, colour = struct.unpack_from(">IIBB", body)
        elif tag == b"IDAT":
            payload += body
        position += 12 + length
    return width, height, colour, zlib.decompress(payload)


class DdsDecodingTests(LanguageMixin, unittest.TestCase):
    def test_decodes_a_bc1_block_into_its_four_colours(self) -> None:
        block = bc1_block(RED565, BLUE565, [0, 1, 2, 3] * 4)
        image = dds.decode(make_dds_file(block))
        self.assertEqual(image.width, 4)
        self.assertEqual(image.header.label, "DXT1")
        self.assertEqual(
            [tuple(image.rgb[index * 3 : index * 3 + 3]) for index in range(4)],
            [(255, 0, 0), (0, 0, 255), (170, 0, 85), (85, 0, 170)],
        )
        self.assertIsNone(image.alpha)

    def test_the_three_colour_mode_turns_the_last_index_transparent(self) -> None:
        # Con c0 <= c1, BC1 cambia a tres colores y un índice transparente.
        block = bc1_block(BLUE565, RED565, [0, 1, 2, 3] * 4)
        image = dds.decode(make_dds_file(block, alpha_pixels=True))
        self.assertIsNotNone(image.alpha)
        self.assertEqual(list(image.alpha[:4]), [255, 255, 255, 0])
        self.assertEqual(tuple(image.rgb[9:12]), (0, 0, 0))

    def test_an_opaque_bc1_does_not_invent_an_alpha_channel(self) -> None:
        block = bc1_block(RED565, BLUE565, [0] * 16)
        image = dds.decode(make_dds_file(block, alpha_pixels=True))
        self.assertIsNone(image.alpha)

    def test_decodes_the_interpolated_alpha_of_bc3(self) -> None:
        block = bc3_block(255, 0, [0, 1, 2, 3] * 4, RED565, BLUE565, [0] * 16)
        image = dds.decode(make_dds_file(block, fourcc=b"DXT5"))
        self.assertEqual(image.header.label, "DXT5")
        self.assertEqual(list(image.alpha[:2]), [255, 0])
        # Los índices intermedios reparten el tramo en siete pasos.
        self.assertEqual(list(image.alpha[2:4]), [(6 * 255) // 7, (5 * 255) // 7])
        self.assertEqual(tuple(image.rgb[:3]), (255, 0, 0))

    def test_decodes_uncompressed_pixels_through_their_masks(self) -> None:
        # B8G8R8A8, el orden que usa la interfaz del juego.
        payload = bytes((0x10, 0x20, 0x30, 0x40)) * 16
        data = make_dds_file(
            payload,
            fourcc=None,
            bits=32,
            masks=(0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000),
        )
        image = dds.decode(data)
        self.assertEqual(image.header.label, "RGB 32 bits")
        self.assertEqual(tuple(image.rgb[:3]), (0x30, 0x20, 0x10))
        self.assertEqual(image.alpha[0], 0x40)

    def test_picks_a_smaller_mipmap_for_the_preview(self) -> None:
        green = 0x07E0
        payload = (
            solid_bc1(RED565, 256)
            + solid_bc1(green, 64)
            + solid_bc1(BLUE565, 16)
            + solid_bc1(0xFFFF, 4)
        )
        data = make_dds_file(payload, width=64, height=64, mipmaps=4)
        self.assertEqual(tuple(dds.decode(data).rgb[:3]), (255, 0, 0))
        preview = dds.decode(data, max_side=16)
        self.assertEqual((preview.width, preview.height, preview.level), (16, 16, 2))
        self.assertEqual(tuple(preview.rgb[:3]), (0, 0, 255))
        self.assertTrue(preview.reduced)

    def test_does_not_trust_mipmaps_the_file_does_not_carry(self) -> None:
        # La cabecera promete cinco niveles y solo viene el primero.
        data = make_dds_file(solid_bc1(RED565, 256), width=64, height=64, mipmaps=5)
        preview = dds.decode(data, max_side=16)
        self.assertEqual((preview.width, preview.height), (16, 16))
        self.assertEqual((preview.level, preview.shrink), (0, 4))
        self.assertEqual(tuple(preview.rgb[:3]), (255, 0, 0))

    def test_samples_pixels_when_there_are_no_mipmaps(self) -> None:
        data = make_dds_file(solid_bc1(RED565, 256), width=64, height=64)
        preview = dds.decode(data, max_side=16)
        self.assertEqual((preview.width, preview.height), (16, 16))
        self.assertEqual((preview.level, preview.shrink), (0, 4))
        self.assertTrue(preview.reduced)
        self.assertEqual(tuple(preview.rgb[:3]), (255, 0, 0))

    def test_a_sampled_preview_keeps_the_alpha_channel(self) -> None:
        # Columnas 0-1 opacas y rojas, columnas 2-3 transparentes y azules.
        block = bc3_block(255, 0, [0, 0, 1, 1] * 4, RED565, BLUE565, [0, 0, 1, 1] * 4)
        data = make_dds_file(block * 4, width=8, height=8, fourcc=b"DXT5")
        preview = dds.decode(data, max_side=4)
        self.assertEqual((preview.width, preview.height, preview.shrink), (4, 4, 2))
        # Uno de cada dos píxeles: se alternan las dos mitades de cada bloque.
        self.assertEqual(list(preview.alpha[:4]), [255, 0, 255, 0])
        self.assertEqual(tuple(preview.rgb[:6]), (255, 0, 0, 0, 0, 255))

    def test_skips_whole_blocks_past_one_pixel_per_block(self) -> None:
        # Solo los bloques de fila y columna pares son rojos: con paso 8 se
        # visita uno de cada dos en cada eje, así que no debe verse el azul.
        payload = b"".join(
            solid_bc1(RED565 if block_x % 2 == 0 and block_y % 2 == 0 else BLUE565, 1)
            for block_y in range(8)
            for block_x in range(8)
        )
        preview = dds.decode(make_dds_file(payload, width=32, height=32), max_side=4)
        self.assertEqual((preview.width, preview.height, preview.shrink), (4, 4, 8))
        self.assertEqual(preview.rgb, bytes((255, 0, 0)) * 16)

    def test_samples_uncompressed_rows(self) -> None:
        # Cuatro píxeles BGRA por fila; el azul lleva el número de columna.
        row = b"".join(bytes((column, 0x20, 0x30, 0xFF)) for column in range(4))
        data = make_dds_file(
            row * 2,
            width=4,
            height=2,
            fourcc=None,
            bits=32,
            masks=(0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000),
        )
        preview = dds.decode(data, max_side=2)
        self.assertEqual((preview.width, preview.height, preview.shrink), (2, 1, 2))
        self.assertEqual(tuple(preview.rgb), (0x30, 0x20, 0, 0x30, 0x20, 2))
        self.assertEqual(tuple(preview.alpha), (0xFF, 0xFF))

    @staticmethod
    def _luminance_texture() -> bytes:
        # El formato de los atlas de fuentes: un byte de gris por píxel.
        return make_dds_file(
            bytes(range(16)),
            fourcc=None,
            bits=8,
            masks=(0xFF, 0, 0, 0),
            pixel_flags=0x20000,
        )

    def test_reads_single_byte_luminance(self) -> None:
        image = dds.decode(self._luminance_texture())
        self.assertEqual(image.header.label, "Luminance 8 bits")
        self.assertEqual(tuple(image.rgb[9:15]), (3, 3, 3, 4, 4, 4))
        self.assertIsNone(image.alpha)

    def test_labels_luminance_in_spanish(self) -> None:
        set_language("es")
        image = dds.decode(self._luminance_texture())
        self.assertEqual(image.header.label, "Luminancia 8 bits")

    def test_an_open_texture_is_described_in_the_current_language(self) -> None:
        # La etiqueta se calcula al leerla: cambiar de idioma con la vista
        # previa abierta no deja la descripción en el idioma anterior.
        image = dds.decode(self._luminance_texture())
        set_language("es")
        self.assertEqual(image.header.label, "Luminancia 8 bits")
        set_language("en")
        self.assertEqual(image.header.label, "Luminance 8 bits")

    def test_scales_channels_narrower_than_a_byte(self) -> None:
        # A4R4G4B4: alfa 8, rojo 15, verde 4 y azul 0, cada uno en cuatro bits.
        data = make_dds_file(
            struct.pack("<H", 0x8F40) * 16,
            fourcc=None,
            bits=16,
            masks=(0x0F00, 0x00F0, 0x000F, 0xF000),
        )
        image = dds.decode(data)
        self.assertEqual(image.header.label, "RGB 16 bits")
        self.assertEqual(tuple(image.rgb[:3]), (255, 68, 0))
        self.assertEqual(image.alpha[0], 136)

    def test_refuses_formats_it_cannot_draw(self) -> None:
        block = bc1_block(RED565, BLUE565, [0] * 16)
        with self.assertRaises(FormatError):
            dds.decode(make_dds_file(block * 2, fourcc=b"DX10"))
        with self.assertRaises(FormatError):
            dds.decode(make_dds_file(block, fourcc=b"XYZW"))
        with self.assertRaises(FormatError):
            dds.decode(b"no es un dds" + bytes(200))

    def test_refuses_a_truncated_texture(self) -> None:
        # La cabecera promete 64x64 y el payload solo trae un bloque.
        data = make_dds_file(bc1_block(RED565, BLUE565, [0] * 16), width=64, height=64)
        with self.assertRaises(FormatError):
            dds.decode(data)

    def test_writes_a_png_that_keeps_the_pixels(self) -> None:
        block = bc3_block(255, 1, [0, 1] * 8, RED565, BLUE565, [0, 1] * 8)
        image = dds.decode(make_dds_file(block, fourcc=b"DXT5"))

        width, height, colour, raw = png_contents(dds.to_png(image))
        self.assertEqual((width, height, colour), (4, 4, 6))
        # Cada fila empieza por su byte de filtro, siempre 0.
        self.assertEqual(raw[0], 0)
        self.assertEqual(tuple(raw[1:9]), (255, 0, 0, 255, 0, 0, 255, 1))

        width, height, colour, raw = png_contents(dds.to_png(image, mode="opaque"))
        self.assertEqual(colour, 2)
        self.assertEqual(tuple(raw[1:7]), (255, 0, 0, 0, 0, 255))

        width, height, colour, raw = png_contents(dds.to_png(image, mode="alpha"))
        self.assertEqual((width, colour), (4, 0))
        self.assertEqual(tuple(raw[1:3]), (255, 1))

    def test_a_cubemap_comes_out_with_its_faces_in_a_row(self) -> None:
        # Cada cara de 4x4 va seguida de sus dos mipmaps, aquí en blanco: si se
        # tomaran por caras, se verían.
        colours = [RED565, 0x07E0, BLUE565, 0xFFE0, 0xF81F, 0x07FF]
        payload = b"".join(solid_bc1(colour, 1) + solid_bc1(0xFFFF, 2) for colour in colours)
        data = make_dds_file(payload, mipmaps=3, caps2=CUBEMAP)
        image = dds.decode_whole(data)
        self.assertEqual((image.width, image.height, image.header.faces), (24, 4, 6))
        row = b"".join(
            bytes(colour) * 4
            for colour in ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255), (0, 255, 255))
        )
        self.assertEqual(image.rgb, row * 4)
        self.assertIsNone(image.alpha)
        # La vista previa sigue enseñando la primera.
        self.assertEqual((dds.decode(data).width, dds.decode(data).rgb), (4, bytes((255, 0, 0)) * 16))

    def test_a_cubemap_can_have_only_some_faces(self) -> None:
        payload = solid_bc1(RED565, 1) + solid_bc1(BLUE565, 1)
        image = dds.decode_whole(make_dds_file(payload, caps2=0x200 | 0x400 | 0x4000))
        self.assertEqual((image.width, image.height), (8, 4))
        self.assertEqual(image.rgb[:24], bytes((255, 0, 0)) * 4 + bytes((0, 0, 255)) * 4)

    def test_a_face_without_holes_is_opaque_next_to_one_that_has_them(self) -> None:
        payload = solid_bc1(RED565, 1) + bc1_block(BLUE565, RED565, [3] * 16) + solid_bc1(RED565, 4)
        image = dds.decode_whole(make_dds_file(payload, alpha_pixels=True, caps2=CUBEMAP))
        self.assertEqual(image.alpha, (b"\xff" * 4 + b"\x00" * 4 + b"\xff" * 16) * 4)

    def test_a_volume_comes_out_with_its_slices_in_a_row(self) -> None:
        # Tres capas de 2x1 en BGRX y, detrás de todas, el mipmap del volumen.
        slices = [bytes((blue, 0, 0, 0)) + bytes((blue, 9, 0, 0)) for blue in (10, 20, 30)]
        data = make_dds_file(
            b"".join(slices) + bytes((99, 99, 99, 0)),
            width=2,
            height=1,
            mipmaps=2,
            fourcc=None,
            bits=32,
            masks=(0x00FF0000, 0x0000FF00, 0x000000FF, 0),
            caps2=VOLUME,
            depth=3,
        )
        image = dds.decode_whole(data)
        self.assertEqual((image.width, image.height, image.header.depth), (6, 1, 3))
        self.assertEqual(image.rgb, bytes((0, 0, 10, 0, 9, 10, 0, 0, 20, 0, 9, 20, 0, 0, 30, 0, 9, 30)))

    def test_a_texture_with_one_image_comes_out_as_always(self) -> None:
        # La profundidad solo cuenta si la cabecera dice que es un volumen.
        data = make_dds_file(bc1_block(RED565, BLUE565, [0, 1, 2, 3] * 4), depth=7)
        self.assertEqual(dds.decode_whole(data), dds.decode(data))

    def test_refuses_a_cubemap_that_lacks_a_face(self) -> None:
        with self.assertRaises(FormatError):
            dds.decode_whole(make_dds_file(solid_bc1(RED565, 5), caps2=CUBEMAP))

    def test_the_alpha_view_needs_an_alpha_channel(self) -> None:
        image = dds.decode(make_dds_file(bc1_block(RED565, BLUE565, [0] * 16)))
        with self.assertRaises(FormatError):
            dds.to_png(image, mode="alpha")


class MemberReadingTests(unittest.TestCase):
    """Lectura en memoria de un recurso suelto, sin escribir nada."""

    def _members(self, source: Path, variant: int) -> list[Entry]:
        texture = make_dds_file(bc1_block(RED565, BLUE565, [0, 1, 2, 3] * 4))
        model = b"MODEL" + bytes(2048)
        source.write_bytes(
            make_obp([(2, b"model", model), (6, b"texture", texture)], variant=variant)
        )
        self.texture = texture
        return list_obp_members(Entry(f"{source.stem}.", 0, source.stat().st_size, source, "upak-segment"))

    def test_reads_a_member_of_each_variant_without_touching_the_disk(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                source = SCRATCH / f"memoria_{variant}.upak"
                try:
                    members = self._members(source, variant)
                    before = sorted(item.name for item in SCRATCH.iterdir())
                    data = read_member_bytes(members[1])
                    self.assertEqual(data, self.texture)
                    self.assertEqual(dds.decode(data).width, 4)
                    # Nada nuevo en el directorio: la lectura es solo memoria.
                    self.assertEqual(sorted(item.name for item in SCRATCH.iterdir()), before)
                finally:
                    source.unlink(missing_ok=True)

    def test_refuses_a_member_larger_than_the_memory_limit(self) -> None:
        source = SCRATCH / "memoria_limite.upak"
        try:
            members = self._members(source, 0)
            with self.assertRaises(DarkstractorError):
                read_member_bytes(members[1], limit=16)
        finally:
            source.unlink(missing_ok=True)


def placeholders(template: str) -> set[tuple[str, str, str | None]]:
    """Marcadores de ``str.format``: nombre, formato y conversión de cada uno."""
    return {
        (field, spec or "", conversion)
        for _literal, field, spec, conversion in string.Formatter().parse(template)
        if field is not None
    }


#: Una clave del catálogo escrita como literal en el código.
KEY_LITERAL = re.compile(
    r"""["']((?:binary|cli|dds|dialog|error|export|gui|kind|log|note|preview|status|summary|viewer)\.[a-z0-9_]+)["']"""
)


def keys_used_in_code() -> dict[str, list[str]]:
    used: dict[str, list[str]] = {}
    for path in PACKAGE.rglob("*.py"):
        if "locales" in path.parts:
            continue
        for key in KEY_LITERAL.findall(path.read_text(encoding="utf-8")):
            used.setdefault(key, []).append(path.name)
    return used


class TranslationCatalogTests(unittest.TestCase):
    """Los catálogos tienen que poder intercambiarse sin romper nada.

    Se recorren todos los registrados en `CATALOGS` y se comparan con el
    inglés, que es el respaldo: un idioma nuevo queda cubierto sin tocar esto.
    """

    def test_every_supported_language_has_a_catalog(self) -> None:
        self.assertEqual(set(CATALOGS), set(SUPPORTED_LANGUAGES))
        self.assertIs(CATALOGS["en"], en.MESSAGES)
        self.assertIs(CATALOGS["es"], es.MESSAGES)
        self.assertIs(CATALOGS["zh-Hans"], zh_hans.MESSAGES)

    def test_every_catalog_has_exactly_the_english_keys(self) -> None:
        for code, catalog in CATALOGS.items():
            with self.subTest(language=code):
                self.assertEqual(sorted(set(en.MESSAGES) - set(catalog)), [])
                self.assertEqual(sorted(set(catalog) - set(en.MESSAGES)), [])

    def test_each_key_uses_the_same_placeholders_in_every_language(self) -> None:
        for code, catalog in CATALOGS.items():
            for key, english in en.MESSAGES.items():
                with self.subTest(language=code, key=key):
                    self.assertEqual(placeholders(english), placeholders(catalog[key]))

    def test_no_text_is_empty(self) -> None:
        for code, catalog in CATALOGS.items():
            for key, value in catalog.items():
                with self.subTest(language=code, key=key):
                    self.assertTrue(value.strip())

    def test_every_key_the_code_asks_for_exists(self) -> None:
        missing = {key: files for key, files in keys_used_in_code().items() if key not in en.MESSAGES}
        self.assertEqual(missing, {})

    def test_every_key_in_the_catalog_is_used(self) -> None:
        # Las claves kind.* se piden con el id del tipo, no como literal.
        unused = set(en.MESSAGES) - set(keys_used_in_code())
        self.assertEqual(sorted(key for key in unused if not key.startswith("kind.")), [])

    def test_translated_kinds_are_real_obp_type_ids(self) -> None:
        from darkstractor.service import OBP_TYPE_INFO

        ids = {identifier for _extension, identifier in OBP_TYPE_INFO.values()}
        kinds = {key.removeprefix("kind.") for key in en.MESSAGES if key.startswith("kind.")}
        self.assertEqual(kinds - ids, {"unknown"})

    def test_each_language_is_named_in_its_own_tongue(self) -> None:
        self.assertEqual(SUPPORTED_LANGUAGES, {"en": "English", "es": "Español", "zh-Hans": "简体中文"})
        self.assertEqual(DEFAULT_LANGUAGE, "en")

    def test_no_chinese_text_was_left_in_english(self) -> None:
        # Si el inglés tiene palabras fuera de los marcadores, el chino tiene
        # que tener ideogramas: así se cazan las claves copiadas sin traducir.
        # "{name}: {note}" o "{width}x{height}" no tienen nada que traducir.
        ideograph = re.compile("[\u4e00-\u9fff]")
        for key, english in en.MESSAGES.items():
            literal = "".join(text for text, *_ in string.Formatter().parse(english))
            if re.search("[A-Za-z]{2,}", literal):
                with self.subTest(key=key):
                    self.assertRegex(zh_hans.MESSAGES[key], ideograph)


class FontTests(WindowMixin, unittest.TestCase):
    """Cada idioma usa sus familias, y si no están instaladas, las de siempre."""

    INSTALLED = frozenset({"Segoe UI", "Segoe UI Semibold", "Cascadia Mono", "Microsoft YaHei UI"})

    def test_latin_languages_keep_the_usual_families(self) -> None:
        for code in ("en", "es", "fr"):
            with self.subTest(language=code):
                self.assertEqual(font_set(code, self.INSTALLED), LATIN)
        self.assertEqual(LATIN.regular, "Segoe UI")
        self.assertEqual(LATIN.mono, "Cascadia Mono")

    def test_simplified_chinese_uses_yahei_when_it_is_installed(self) -> None:
        chosen = font_set("zh-Hans", self.INSTALLED)
        self.assertIs(chosen, FONT_SETS["zh-Hans"])
        self.assertEqual((chosen.regular, chosen.strong_weight), ("Microsoft YaHei UI", "bold"))

    def test_a_missing_family_falls_back_to_latin(self) -> None:
        self.assertEqual(font_set("zh-Hans", {"Segoe UI", "Cascadia Mono"}), LATIN)

    def test_the_interface_fonts_follow_the_language(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk no puede abrir una ventana aquí: {exc}")
        try:
            root.withdraw()
            fonts = UiFonts(root)
            default = tkfont.nametofont("TkDefaultFont", root)
            original = default.cget("family")

            fonts.apply("en")
            self.assertEqual(fonts.body.cget("family"), "Segoe UI")
            self.assertEqual(fonts.title.cget("family"), "Segoe UI Semibold")
            self.assertEqual(fonts.title.cget("weight"), "normal")
            self.assertEqual(default.cget("family"), original)

            chosen = fonts.apply("zh-Hans")
            self.assertEqual(fonts.body.cget("family"), chosen.regular)
            self.assertEqual(fonts.heading.cget("weight"), chosen.strong_weight)
            self.assertEqual(default.cget("family"), original if chosen == LATIN else chosen.regular)

            # Volver a un idioma latino deja Tk como estaba.
            fonts.apply("es")
            self.assertEqual(fonts.body.cget("family"), "Segoe UI")
            self.assertEqual(fonts.heading.cget("weight"), "normal")
            self.assertEqual(default.cget("family"), original)

            # El registro comparte una fuente por familia y no depende del idioma activo.
            self.assertIs(fonts.log_font("en"), fonts.log_font("es"))
            self.assertEqual(fonts.log_font("es").cget("family"), "Cascadia Mono")
            self.assertEqual(fonts.log_font("zh-Hans").cget("family"), chosen.mono)
        finally:
            root.destroy()


class TranslateTests(LanguageMixin, unittest.TestCase):
    def test_a_key_that_does_not_exist_does_not_raise(self) -> None:
        self.assertEqual(t("no.existe.esta.clave"), "no.existe.esta.clave")
        set_language("es")
        self.assertEqual(t("no.existe.esta.clave", name="x"), "no.existe.esta.clave")

    def test_missing_parameters_do_not_raise(self) -> None:
        self.assertEqual(t("error.unsafe_path"), en.MESSAGES["error.unsafe_path"])

    def test_a_key_missing_in_the_active_language_falls_back_to_english(self) -> None:
        set_language("es")
        with mock.patch.dict(es.MESSAGES):
            del es.MESSAGES["gui.scan"]
            self.assertEqual(t("gui.scan"), "Scan")
        self.assertEqual(t("gui.scan"), "Analizar")

    def test_fills_named_parameters_and_keeps_number_formatting(self) -> None:
        self.assertEqual(
            t("status.visible_entries", context="media.upak", count=12345),
            "media.upak: 12,345 visible entries",
        )
        set_language("es")
        self.assertEqual(
            t("status.visible_entries", context="media.upak", count=12345),
            "media.upak: 12,345 entradas visibles",
        )

    def test_resolve_language(self) -> None:
        self.assertEqual(resolve_language(None), "en")
        self.assertEqual(resolve_language("fr"), "en")
        self.assertEqual(resolve_language("es"), "es")
        self.assertEqual(resolve_language("zh-Hans"), "zh-Hans")
        # Solo el código exacto: "zh" o "zh-CN" no se adivinan.
        self.assertEqual(resolve_language("zh"), "en")
        self.assertEqual(set_language("fr"), "en")
        self.assertEqual(get_language(), "en")


class LocalizedOutputTests(LanguageMixin, unittest.TestCase):
    """Lo que ve la persona cambia de idioma; lo que se extrae, no."""

    def setUp(self) -> None:
        super().setUp()
        self.empty = SCRATCH / "carpeta_vacia"
        self.empty.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.empty, ignore_errors=True)
        super().tearDown()

    def test_a_real_error_comes_out_in_english_by_default(self) -> None:
        with self.assertRaises(DarkstractorError) as caught:
            scan_game(self.empty)
        self.assertEqual(str(caught.exception), f"media\\manifest.bin was not found in {self.empty}")

    def test_a_real_error_comes_out_in_spanish_with_es(self) -> None:
        set_language("es")
        with self.assertRaises(DarkstractorError) as caught:
            scan_game(self.empty)
        self.assertEqual(str(caught.exception), f"No se encontró media\\manifest.bin en {self.empty}")

    def test_a_real_error_comes_out_in_chinese_with_zh_hans(self) -> None:
        set_language("zh-Hans")
        with self.assertRaises(DarkstractorError) as caught:
            scan_game(self.empty)
        self.assertEqual(str(caught.exception), f"在 {self.empty} 中找不到 media\\manifest.bin")

    def test_counts_keep_their_number_format_in_chinese(self) -> None:
        set_language("zh-Hans")
        self.assertEqual(
            t("status.visible_entries", context="media.upak", count=12345), "media.upak：12,345 个可见条目"
        )

    def test_kind_ids_are_neutral_and_only_their_label_is_translated(self) -> None:
        data = make_obp([(2, b"", b"MODEL" + bytes(16)), (13, b"", b"raro"), (6, b"", make_dds())], named=False)
        source = SCRATCH / "tipos.upak"
        try:
            source.write_bytes(data)
            outer = Entry("tipos.", 0, len(data), source, "upak-segment")
            for language in SUPPORTED_LANGUAGES:
                with self.subTest(language=language):
                    set_language(language)
                    members = list_obp_members(outer)
                    # Ni los ids ni los nombres generados dependen del idioma.
                    self.assertEqual([m.kind for m in members], ["obp-model", "obp-type-13", "obp-dds"])
                    self.assertEqual(
                        [m.name for m in members],
                        ["tipos/archivo_00000.2", "tipos/archivo_00001.13", "tipos/archivo_00002.dds"],
                    )
            set_language("en")
            self.assertEqual([kind_label(m.kind) for m in members], ["model", "type 13", "dds"])
            set_language("es")
            self.assertEqual([kind_label(m.kind) for m in members], ["modelo", "tipo 13", "dds"])
            set_language("zh-Hans")
            self.assertEqual([kind_label(m.kind) for m in members], ["模型", "类型 13", "dds"])
        finally:
            source.unlink(missing_ok=True)

    def test_container_notes_are_keys(self) -> None:
        root = SCRATCH / "juego_minimo"
        try:
            (root / "media").mkdir(parents=True, exist_ok=True)
            (root / "Darksiders2.exe").write_bytes(b"x")
            (root / "media" / "manifest.bin").write_bytes(make_manifest([b"ui"], [b"media"], []))
            (root / "media" / "scripts.obsp").write_bytes(b"x")
            archives = scan_game(root)
            self.assertEqual([archive.note for archive in archives], ["note.loose"])
            self.assertEqual(t(archives[0].note), "Loose file from media (copied as is)")
        finally:
            shutil.rmtree(root, ignore_errors=True)


class CliLanguageTests(LanguageMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        # Aislado del config.json real de quien ejecuta los tests.
        self.appdata = SCRATCH / "appdata_cli"
        self.appdata.mkdir(parents=True, exist_ok=True)
        patcher = mock.patch.dict(os.environ, {"APPDATA": str(self.appdata)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        shutil.rmtree(self.appdata, ignore_errors=True)
        super().tearDown()

    def _run(self, *argv: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                cli.main(list(argv))
        return caught.exception.code, stdout.getvalue(), stderr.getvalue()

    def _save_language(self, code: str) -> None:
        save_settings({"language": code}, self.appdata / "Darkstractor" / "config.json")

    def test_the_help_is_in_english_by_default(self) -> None:
        code, out, _err = self._run("--help")
        self.assertEqual(code, 0)
        self.assertIn("Darksiders II Deathinitive Edition extractor", out)
        self.assertIn("show the inventory", out)

    def test_lang_es_changes_the_help(self) -> None:
        code, out, _err = self._run("--lang", "es", "--help")
        self.assertEqual(code, 0)
        self.assertIn("Extractor de Darksiders II Deathinitive Edition", out)
        self.assertIn("mostrar el inventario", out)
        self.assertIn("idioma de la interfaz", out)

    def test_lang_zh_hans_changes_the_help(self) -> None:
        code, out, _err = self._run("--lang", "zh-Hans", "--help")
        self.assertEqual(code, 0)
        self.assertIn("Darksiders II Deathinitive Edition 提取工具", out)
        self.assertIn("显示清单", out)
        self.assertIn("界面语言", out)

    def test_a_chinese_error_survives_a_redirected_cp1252_output(self) -> None:
        # Antes de la fase 1 esto lanzaba UnicodeEncodeError al escribir el error.
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="backslashreplace")
        empty = str(SCRATCH / "no_hay_juego")
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            with self.assertRaises(SystemExit) as caught:
                cli.main(["--lang", "zh-Hans", "scan", "--game", empty])
        self.assertEqual(caught.exception.code, 2)
        err.flush()
        self.assertEqual(
            err.buffer.getvalue().decode("utf-8").strip(), f"error: 在 {empty} 中找不到 media\\manifest.bin"
        )

    def test_the_saved_language_applies_and_lang_overrides_it(self) -> None:
        self._save_language("es")
        _code, out, _err = self._run("--help")
        self.assertIn("mostrar el inventario", out)
        _code, out, _err = self._run("--lang", "en", "--help")
        self.assertIn("show the inventory", out)

    def test_cli_errors_follow_the_language(self) -> None:
        empty = str(SCRATCH / "no_hay_juego")
        code, _out, err = self._run("--lang", "es", "scan", "--game", empty)
        self.assertEqual(code, 2)
        self.assertIn("error: No se encontró media\\manifest.bin", err)
        code, _out, err = self._run("scan", "--game", empty)
        self.assertIn("error: media\\manifest.bin was not found", err)

    def test_redirected_output_is_written_in_utf8(self) -> None:
        # Así sale la salida redirigida en Windows: cp1252, que no tiene
        # ideogramas. La CLI la pasa a UTF-8 sin tocar el manejo de errores.
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="backslashreplace")
        empty = str(SCRATCH / "no_hay_juego")
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            with self.assertRaises(SystemExit) as caught:
                cli.main(["--lang", "es", "scan", "--game", empty])
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual((out.encoding, out.errors), ("utf-8", "strict"))
        self.assertEqual((err.encoding, err.errors), ("utf-8", "backslashreplace"))
        err.flush()
        self.assertIn("No se encontró".encode("utf-8"), err.buffer.getvalue())
        print("提取完成", file=out)
        out.flush()
        self.assertEqual(out.buffer.getvalue().decode("utf-8").strip(), "提取完成")

    def test_an_unknown_language_is_rejected(self) -> None:
        code, _out, err = self._run("--lang", "fr", "scan")
        self.assertEqual(code, 2)
        self.assertIn("--lang", err)


class BodObject:
    """Objeto de un árbol BOD sintético: clase y propiedades en orden."""

    def __init__(self, cls: str, **properties: object) -> None:
        self.cls = cls
        self.properties = properties


class BodVector(list):
    """Lista que se escribe como vector (tipo 0B) y no como contenedor."""


class BodMap(dict):
    """Diccionario que se escribe como contenedor con claves (tipo 09, 01)."""


def bod_hash(text: str) -> int:
    """Un hash cualquiera de 8 bytes: el del juego no se conoce."""
    return zlib.crc32(text.encode("utf-8")) << 32 | len(text)


def make_bod(root: BodObject, *, declared_strings: int | None = None) -> bytes:
    """Serializa un árbol BOD como lo hace el juego, con sus cadenas internadas."""
    strings: list[str] = []
    next_id = [0]
    body = bytearray()

    def string(text: str) -> None:
        if text in strings:
            body.extend(b"\x00" + struct.pack("<I", strings.index(text)))
            return
        strings.append(text)
        raw = text.encode("utf-8")
        body.extend(b"\x01" + struct.pack("<QH", bod_hash(text), len(raw)) + raw)

    def obj(item: BodObject) -> None:
        body.append(1)
        string(item.cls)
        body.extend(struct.pack("<I", len(item.properties)))
        for name, value in item.properties.items():
            string(name)
            write(value)

    def write(value: object) -> None:
        if isinstance(value, bool):
            body.extend(b"\x04" + bytes([value]))
        elif isinstance(value, int):
            body.extend(b"\x02" + struct.pack("<i", value))
        elif isinstance(value, float):
            body.extend(b"\x03" + struct.pack("<f", value))
        elif isinstance(value, str):
            body.append(0x0F)
            string(value)
        elif isinstance(value, BodRef):
            body.extend(b"\xff" + struct.pack("<I", value.ident))
        elif isinstance(value, BodObject):
            body.extend(b"\x07" + struct.pack("<I", next_id[0]))
            next_id[0] += 1
            obj(value)
        elif isinstance(value, BodVector):
            body.extend(b"\x0b" + struct.pack("<I", len(value)))
            for item in value:
                write(item)
        elif isinstance(value, BodMap):
            body.extend(b"\x09" + struct.pack("<I", len(value)) + b"\x01")
            for key, item in value.items():
                write(key)
                write(item)
        elif isinstance(value, list):
            body.extend(b"\x09" + struct.pack("<I", len(value)) + b"\x00")
            for item in value:
                write(item)
        else:
            raise TypeError(value)

    obj(root)
    count = len(strings) if declared_strings is None else declared_strings
    return b"BOD\xfd" + struct.pack("<HHII", 4, 1, count, 0) + bytes(body)


def sample_material() -> BodObject:
    """Un `.bmat` como el de la máscara de Death, recortado."""
    return BodObject(
        "Material",
        Name="Base_MaskA01",
        ShaderName="d2_character",
        Parameters=BodMap(
            {
                "SpecularColor1": BodObject(
                    "Vector4Parameter", Value=BodVector([1.0, 1.0, 1.0, 1.0]), Name="SpecularColor1"
                ),
                "DiffuseMap1": BodObject(
                    "TextureParameter", Value="Base_Mask_Diff", UAddressMode=0, Name="DiffuseMap1"
                ),
                "NormalMap1": BodObject(
                    "TextureParameter", Value="base_mask_norm", SRGBTexture=False, Name="NormalMap1"
                ),
            }
        ),
    )


class BodTests(LanguageMixin, unittest.TestCase):
    def test_keeps_the_hash_of_each_string(self) -> None:
        hashes = read_bod(make_bod(sample_material())).hashes
        self.assertEqual(hashes["Base_MaskA01"], bod_hash("Base_MaskA01"))
        self.assertEqual(hashes["DiffuseMap1"], bod_hash("DiffuseMap1"))

    def test_reads_a_material_into_a_dict(self) -> None:
        tree = parse_bod(make_bod(sample_material()))
        self.assertEqual(tree[CLASS_KEY], "Material")
        self.assertEqual(tree["Name"], "Base_MaskA01")
        self.assertEqual(tree["ShaderName"], "d2_character")
        parameters = tree["Parameters"]
        self.assertEqual(list(parameters), ["SpecularColor1", "DiffuseMap1", "NormalMap1"])
        self.assertEqual(parameters["DiffuseMap1"][CLASS_KEY], "TextureParameter")
        self.assertEqual(parameters["DiffuseMap1"]["Value"], "Base_Mask_Diff")
        self.assertEqual(parameters["DiffuseMap1"]["UAddressMode"], 0)
        self.assertIs(parameters["NormalMap1"]["SRGBTexture"], False)
        self.assertEqual(parameters["SpecularColor1"]["Value"], [1.0, 1.0, 1.0, 1.0])

    def test_repeated_strings_are_cited_by_their_number(self) -> None:
        data = make_bod(sample_material())
        # "Name" sale cuatro veces y solo se define una: las demás son citas.
        self.assertEqual(data.count(b"\x04\x00Name"), 1)
        self.assertEqual(parse_bod(data)["Parameters"]["NormalMap1"]["Name"], "NormalMap1")

    def test_lists_vectors_and_numbers(self) -> None:
        root = BodObject(
            "Object3D",
            Skeleton=BodObject(
                "Skeleton3D",
                Children=[
                    BodObject("Node3D", Name="Bone_Head", Position=BodVector([0.0, -1.5, 32.25])),
                    BodObject("Node3D", Name="Bone_Jaw", Rotation=BodVector([90.0, 0.0, -45.0])),
                ],
            ),
            Visuals=[BodObject("SkinMeshVisual", MeshName="death_head", MeshID=3, LODMeshID=[3])],
        )
        tree = parse_bod(make_bod(root))
        children = tree["Skeleton"]["Children"]
        self.assertEqual([child["Name"] for child in children], ["Bone_Head", "Bone_Jaw"])
        self.assertEqual(children[0]["Position"], [0.0, -1.5, 32.25])
        self.assertEqual(children[1]["Rotation"], [90.0, 0.0, -45.0])
        self.assertEqual(tree["Visuals"][0]["MeshID"], 3)
        self.assertEqual(tree["Visuals"][0]["LODMeshID"], [3])

    def test_references_point_to_an_object_already_read(self) -> None:
        root = BodObject(
            "Object3D",
            Bodies=[BodObject("RigidBody", Name="Root")],
            Ragdoll=BodObject("RagdollMapper", RootBody=BodRef(0)),
        )
        document = read_bod(make_bod(root))
        reference = document.root["Ragdoll"]["RootBody"]
        self.assertEqual(reference, BodRef(0))
        self.assertEqual(document.resolve(reference)["Name"], "Root")
        self.assertIs(document.resolve(reference), document.root["Bodies"][0])

    def test_rejects_what_does_not_add_up(self) -> None:
        good = make_bod(sample_material())
        cases = {
            "signature": b"XOD\xfd" + good[4:],
            "trailing bytes": good + b"\x00",
            "string count": make_bod(sample_material(), declared_strings=3),
            "truncated": good[:-3],
            "unknown type": good.replace(b"\x02\x00\x00\x00\x00", b"\x55\x00\x00\x00\x00", 1),
        }
        for label, data in cases.items():
            with self.subTest(label), self.assertRaises(FormatError):
                parse_bod(data)

    def test_errors_follow_the_language(self) -> None:
        set_language("es")
        with self.assertRaisesRegex(FormatError, "firma BOD"):
            parse_bod(b"nada")


def bod_name(text: str) -> bytes:
    raw = text.encode("utf-8")
    return b"\xff" + struct.pack("<H", len(raw)) + raw


def make_submesh(
    *,
    skinned: bool,
    positions: list[tuple[float, float, float]],
    indices: list[int],
    material: str = "Base_MaskA01",
    bones: tuple[tuple[str, int], ...] = (),
    extra: int = 0,
    vertex_format: int | None = None,
    index_width: int = 2,
    binds: dict[str, tuple[float, ...]] | None = None,
    influences: list[tuple[tuple[float, ...], tuple[int, ...]]] | None = None,
) -> dict[str, object]:
    return {
        "binds": binds or {},
        "influences": influences,
        "skinned": skinned,
        "positions": positions,
        "indices": indices,
        "material": material,
        "bones": bones,
        "extra": extra,
        "format": vertex_format if vertex_format is not None else (64 if skinned else 60),
        "index_width": index_width,
    }


def vertex_normal(index: int) -> tuple[float, float, float]:
    return ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0))[index % 3]


def vertex_uv(index: int) -> tuple[float, float]:
    # La V va guardada negativa, como en el juego.
    return (0.125 * index, -0.25 * index)


def make_model(submeshes: list[dict[str, object]], *, geometry_shift: int = 0) -> bytes:
    """`.2` sintético con los flujos que usa el juego para cada tipo de submalla."""
    count = len(submeshes)
    blocks: list[bytes] = []
    for spec in submeshes:
        positions = spec["positions"]
        vertices = len(positions)
        indices = spec["indices"]
        block = bytearray(struct.pack("<II", 2 * len(indices), spec["index_width"]))
        block += struct.pack(f"<{len(indices)}H", *indices)
        if spec["skinned"]:
            for index in range(vertices):
                block += struct.pack("<4f", *vertex_uv(index), 0.0, 0.0) + b"\xff" * 4
            for index, position in enumerate(positions):
                normal = vertex_normal(index)
                block += struct.pack("<I", 1)
                block += struct.pack("<4f", *position, 1.0)
                block += struct.pack("<4f", *normal, normal[2])
                block += struct.pack("<4f", 1.0, 0.0, 0.0, 1.0)
            influences = spec["influences"] or [((1.0, 0.0, 0.0, 0.0), (0, 0, 0, 0))] * vertices
            block += b"".join(struct.pack("<4f", *weights) for weights, _joints in influences)
            block += b"".join(bytes(joints) for _weights, joints in influences)
        else:
            for position in positions:
                block += struct.pack("<3f", *position)
            for index in range(vertices):
                block += struct.pack("<3f", *vertex_normal(index))
                block += struct.pack("<4f", 1.0, 0.0, 0.0, 1.0)
                block += struct.pack("<4f", *vertex_uv(index), 0.0, 0.0) + b"\xff" * 4
            block += bytes(16 * spec["extra"])
        blocks.append(bytes(block))

    records = bytearray()
    cursor = 0
    for spec, block in zip(submeshes, blocks):
        vertices = len(spec["positions"])
        bones = spec["bones"]
        records.append(1 if spec["skinned"] else 0)
        first, second = (1, len(bones)) if spec["skinned"] else (2, 1)
        records += struct.pack("<5I", vertices, spec["format"], cursor + 8, first, second)
        records += struct.pack("<6f", -1.0, -1.0, -1.0, 1.0, 1.0, 1.0)
        for name, global_index in bones:
            records += bod_name(name) + struct.pack("<16f", *spec["binds"].get(name, range(16))) + struct.pack("<I", global_index)
        records += bod_name(spec["material"])
        part = 0 if spec["skinned"] else -1
        records += struct.pack("<6i", part, 0, vertices, 0, len(spec["indices"]), 0)
        cursor += len(block)

    head = bytearray()
    head += struct.pack("<II", count, count)
    head += struct.pack(f"<{count}I", *(len(spec["indices"]) for spec in submeshes))
    head += struct.pack("<I", count)
    head += struct.pack(
        f"<{count}i",
        *(len(spec["positions"]) * (1 if spec["skinned"] else -1) for spec in submeshes),
    )
    head += struct.pack("<i", -count)
    for spec in submeshes:
        extra = spec["extra"]
        head += struct.pack("<If", extra, 0.5 if extra else 0.0)
    geometry = 4 + len(head) + len(records)
    return (
        struct.pack("<I", geometry + geometry_shift) + bytes(head) + bytes(records) + b"".join(blocks)
    )


#: Dos triángulos que forman un cuadrado de lado 2 en el plano z = 5.
SQUARE = [(-1.0, -1.0, 5.0), (1.0, -1.0, 5.0), (1.0, 1.0, 5.0), (-1.0, 1.0, 5.0)]
SQUARE_INDICES = [0, 1, 2, 0, 2, 3]


class ModelTests(LanguageMixin, unittest.TestCase):
    def _sample(self) -> bytes:
        return make_model(
            [
                make_submesh(
                    skinned=True,
                    positions=SQUARE,
                    indices=SQUARE_INDICES,
                    material="Base_EyesA01",
                    bones=(("Bone_Head", 208), ("Bone_Jaw", 209)),
                ),
                make_submesh(
                    skinned=False,
                    positions=[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 20.0, -3.0)],
                    indices=[0, 1, 2],
                    material="Portal",
                    extra=3,
                ),
                make_submesh(
                    skinned=True,
                    positions=SQUARE[:3],
                    indices=[2, 1, 0],
                    material="Base_HairA01",
                    bones=(("Bone_Head", 208), ("Bone_Neck", 207)),
                ),
            ]
        )

    def test_reads_skinned_and_static_submeshes(self) -> None:
        data = self._sample()
        self.assertTrue(looks_like_model(data))
        model = parse_model(data)
        self.assertEqual(len(model.submeshes), 3)
        self.assertEqual(model.vertex_count, 10)
        self.assertEqual(model.triangle_count, 4)
        skinned, static, hair = model.submeshes
        self.assertTrue(skinned.skinned)
        self.assertFalse(static.skinned)
        self.assertEqual([skinned.material, static.material, hair.material], ["Base_EyesA01", "Portal", "Base_HairA01"])
        self.assertEqual(struct.unpack("<6H", skinned.indices), tuple(SQUARE_INDICES))
        self.assertEqual(static.materials[0].part, -1)
        self.assertEqual(static.materials[0].index_count, 3)

    def test_vertices_come_as_bytes_with_their_stride(self) -> None:
        skinned, static, _hair = parse_model(self._sample()).submeshes
        self.assertEqual((skinned.positions.stride, skinned.normals.stride, skinned.uvs.stride), (52, 52, 20))
        self.assertEqual((static.positions.stride, static.normals.stride, static.uvs.stride), (12, 48, 48))
        for submesh, positions in ((skinned, SQUARE), (static, [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 20.0, -3.0)])):
            with self.subTest(skinned=submesh.skinned):
                self.assertIsInstance(submesh.positions.data, bytes)
                for axis in range(3):
                    self.assertEqual(list(submesh.positions.column(axis)), [point[axis] for point in positions])
                count = len(positions)
                for axis in range(3):
                    self.assertEqual(
                        list(submesh.normals.column(axis)), [vertex_normal(index)[axis] for index in range(count)]
                    )
                self.assertEqual(list(submesh.uvs.column(0)), [vertex_uv(index)[0] for index in range(count)])
                self.assertEqual(list(submesh.uvs.column(1)), [vertex_uv(index)[1] for index in range(count)])
                # El primer vértice está al principio de los bytes, como espera glVertexPointer.
                self.assertEqual(struct.unpack_from("<3f", submesh.positions.data, 0), positions[0])

    def test_bones_are_shared_between_palettes(self) -> None:
        model = parse_model(self._sample())
        self.assertEqual([(bone.name, bone.index) for bone in model.bones], [("Bone_Head", 208), ("Bone_Jaw", 209), ("Bone_Neck", 207)])
        self.assertEqual(model.submeshes[0].bones, [0, 1])
        self.assertEqual(model.submeshes[1].bones, [])
        self.assertEqual(model.submeshes[2].bones, [0, 2])
        self.assertEqual(model.bones[0].inverse_bind, tuple(float(value) for value in range(16)))

    def test_weights_and_joints_come_with_each_skinned_vertex(self) -> None:
        influences = [((0.75, 0.25, 0.0, 0.0), (1, 0, 0, 0))] * 4
        spec = dict(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, bones=(("Bone_Head", 208), ("Bone_Jaw", 209)))
        submesh = parse_model(make_model([make_submesh(**spec, influences=influences)])).submeshes[0]
        self.assertEqual([list(submesh.weights.column(slot)) for slot in range(2)], [[0.75] * 4, [0.25] * 4])
        self.assertEqual(submesh.joints, bytes((1, 0, 0, 0)) * 4)
        static = parse_model(self._sample()).submeshes[1]
        self.assertEqual((static.weights, static.joints), (None, b""))
        outside = make_model([make_submesh(**spec, influences=[((1.0, 0.0, 0.0, 0.0), (2, 0, 0, 0))] * 4)])
        with self.assertRaises(FormatError):
            parse_model(outside)

    def test_bounds_come_from_the_vertices(self) -> None:
        model = parse_model(self._sample())
        self.assertEqual(model.submeshes[0].bounds(), (-1.0, -1.0, 5.0, 1.0, 1.0, 5.0))
        self.assertEqual(model.bounds(), (-1.0, -1.0, -3.0, 10.0, 20.0, 5.0))

    def test_rejects_what_does_not_add_up(self) -> None:
        good = make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)
        cases = {
            "index outside the vertices": make_model(
                [make_submesh(skinned=False, positions=SQUARE, indices=[0, 1, 4])]
            ),
            "maps format": make_model(
                [make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, vertex_format=68)]
            ),
            "four-byte indices": make_model(
                [make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, index_width=4)]
            ),
            "header end": make_model([good], geometry_shift=4),
            "truncated": make_model([good])[:-1],
            "trailing block bytes": make_model([good]) + b"\x00" * 4,
            "not a model": b"\x00" * 64,
        }
        for label, data in cases.items():
            with self.subTest(label), self.assertRaises(FormatError):
                parse_model(data)

    def test_errors_follow_the_language(self) -> None:
        set_language("es")
        data = make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, vertex_format=68)])
        with self.assertRaisesRegex(FormatError, "no se leen"):
            parse_model(data)


def obj_lines(text: str, tag: str) -> list[list[str]]:
    return [line.split()[1:] for line in text.splitlines() if line.split()[:1] == [tag]]


class MaterialTests(unittest.TestCase):
    def test_finds_the_colour_texture(self) -> None:
        tree = parse_bod(make_bod(sample_material()))
        self.assertEqual(diffuse_texture(tree), "Base_Mask_Diff")
        self.assertEqual(
            texture_parameters(tree), {"DiffuseMap1": "Base_Mask_Diff", "NormalMap1": "base_mask_norm"}
        )

    def test_falls_back_to_other_diffuse_parameters(self) -> None:
        tree = parse_bod(
            make_bod(
                BodObject(
                    "Material",
                    Parameters=BodMap(
                        {
                            "DiffuseTiling": BodObject("FloatParameter", Value=2.0),
                            "DiffuseMap2": BodObject("TextureParameter", Value="layer_two"),
                        }
                    ),
                )
            )
        )
        self.assertEqual(diffuse_texture(tree), "layer_two")
        self.assertIsNone(diffuse_texture({"Parameters": {}}))
        self.assertIsNone(diffuse_texture({}))

    def test_finds_the_normal_map_but_not_the_detail_one(self) -> None:
        def material(**textures: str) -> dict:
            parameters = {name: BodObject("TextureParameter", Value=value) for name, value in textures.items()}
            return parse_bod(make_bod(BodObject("Material", Parameters=BodMap(parameters))))

        self.assertEqual(normal_texture(parse_bod(make_bod(sample_material()))), "base_mask_norm")
        self.assertEqual(normal_texture(material(NormalMap="old", NormalMap1="first")), "first")
        self.assertEqual(normal_texture(material(NormalMap="old")), "old")
        self.assertIsNone(normal_texture(material(NormalDetail="grain")))
        self.assertIsNone(normal_texture({}))

    def test_two_sides_come_from_the_shader_or_from_the_cull_mode(self) -> None:
        self.assertTrue(is_two_sided({"ShaderName": "d2_character_2Sided"}))
        self.assertTrue(is_two_sided({"ShaderName": "d2_character", "CullMode": 0}))
        self.assertFalse(is_two_sided({"ShaderName": "d2_character", "CullMode": 1}))
        self.assertFalse(is_two_sided({"ShaderName": "d2_character"}))
        self.assertFalse(is_two_sided({}))


class ObjExportTests(unittest.TestCase):
    def _export(self, model_data: bytes) -> str:
        stream = io.StringIO()
        write_obj(parse_model(model_data), stream, label="death head", mtllib="death_head.mtl")
        return stream.getvalue()

    def test_turns_z_up_into_y_up_and_flips_the_winding(self) -> None:
        text = self._export(
            make_model([make_submesh(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, bones=(("Bone_Head", 1),))])
        )
        self.assertIn("mtllib death_head.mtl", text)
        vertices = [tuple(float(value) for value in line) for line in obj_lines(text, "v")]
        self.assertEqual(vertices, [(x, z, -y) for x, y, z in SQUARE])
        uvs = [tuple(float(value) for value in line) for line in obj_lines(text, "vt")]
        self.assertEqual(uvs, [(vertex_uv(index)[0], -vertex_uv(index)[1]) for index in range(4)])
        normals = [tuple(float(value) for value in line) for line in obj_lines(text, "vn")]
        self.assertEqual(normals[0], (0.0, 1.0, -0.0))
        # El juego guarda los triángulos en sentido horario: en OBJ van al revés.
        self.assertEqual(obj_lines(text, "f"), [["1/1/1", "3/3/3", "2/2/2"], ["1/1/1", "4/4/4", "3/3/3"]])

    def test_each_submesh_is_its_own_group_with_its_material(self) -> None:
        text = self._export(
            make_model(
                [
                    make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material="03 - Default"),
                    make_submesh(skinned=False, positions=SQUARE[:3], indices=[0, 1, 2], material="Portal"),
                ]
            )
        )
        self.assertEqual(obj_lines(text, "g"), [["death_head_00"], ["death_head_01"]])
        self.assertEqual(obj_lines(text, "usemtl"), [["03_-_Default"], ["Portal"]])
        # Los índices del segundo grupo siguen a los cuatro vértices del primero.
        self.assertEqual(obj_lines(text, "f")[-1], ["5/5/5", "7/7/7", "6/6/6"])

    def test_non_finite_values_are_written_as_zero(self) -> None:
        data = bytearray(make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)]))
        geometry = struct.unpack_from("<I", data, 0)[0]
        first_position = geometry + 8 + 2 * len(SQUARE_INDICES)
        struct.pack_into("<f", data, first_position, float("nan"))
        text = self._export(bytes(data))
        self.assertNotIn("nan", text)
        self.assertEqual(obj_lines(text, "v")[0][0], "0")

    def test_the_mtl_points_to_the_colour_texture(self) -> None:
        stream = io.StringIO()
        write_mtl({"Base_MaskA01": "Base_Mask_Diff.dds", "03 - Default": None}, stream)
        text = stream.getvalue()
        self.assertEqual(obj_lines(text, "newmtl"), [["Base_MaskA01"], ["03_-_Default"]])
        self.assertEqual(obj_lines(text, "map_Kd"), [["Base_Mask_Diff.dds"]])


class ModelExtractionTests(LanguageMixin, unittest.TestCase):
    """Al extraer un `.2` sale también su `.obj` con su `.mtl`, y el `.2` se queda."""

    def _package(self, name: str, variant: int, *, model: bytes | None = None) -> list[Entry]:
        source = SCRATCH / f"{name}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        model = model if model is not None else make_model(
            [make_submesh(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, material="Base_MaskA01", bones=(("Bone_Head", 1),))]
        )
        source.write_bytes(
            make_obp(
                [
                    (2, b"death_head", model),
                    (5, b"Base_MaskA01", make_bod(sample_material())),
                    (6, b"Base_Mask_Diff", make_dds()),
                ],
                variant=variant,
            )
        )
        return list_obp_members(Entry(f"{name}.", 0, source.stat().st_size, source, "upak-segment"))

    def _output(self, name: str) -> Path:
        output = SCRATCH / name
        shutil.rmtree(output, ignore_errors=True)
        self.addCleanup(shutil.rmtree, output, ignore_errors=True)
        return output

    def test_writes_obj_and_mtl_next_to_the_model(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                members = self._package(f"modelo_{variant}", variant)
                output = self._output(f"salida_modelo_{variant}")
                log: list[str] = []
                written = extract_entries(members, output, log=log.append)
                folder = output / f"modelo_{variant}"
                names = sorted(path.name for path in written)
                self.assertEqual(
                    names,
                    ["Base_MaskA01.bmat", "Base_Mask_Diff.dds", "death_head.2", "death_head.mtl", "death_head.obj"],
                )
                self.assertTrue((folder / "death_head.2").is_file())
                mtl = (folder / "death_head.mtl").read_text(encoding="utf-8")
                self.assertEqual(obj_lines(mtl, "map_Kd"), [["Base_Mask_Diff.dds"]])
                obj = (folder / "death_head.obj").read_text(encoding="utf-8")
                self.assertIn("mtllib death_head.mtl", obj)
                self.assertEqual(len(obj_lines(obj, "f")), 2)
                self.assertTrue(any("death_head.obj" in line for line in log))

    def test_finds_the_material_in_the_package_when_only_the_model_is_chosen(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                members = self._package(f"solo_modelo_{variant}", variant)
                output = self._output(f"salida_solo_modelo_{variant}")
                written = extract_entries([members[0]], output)
                self.assertEqual(sorted(path.name for path in written), ["death_head.2", "death_head.mtl", "death_head.obj"])
                mtl = (output / f"solo_modelo_{variant}" / "death_head.mtl").read_text(encoding="utf-8")
                self.assertEqual(obj_lines(mtl, "map_Kd"), [["Base_Mask_Diff.dds"]])

    def test_an_unreadable_model_is_kept_and_logged(self) -> None:
        members = self._package("modelo_roto", 0, model=b"\x00" * 64)
        output = self._output("salida_modelo_roto")
        log: list[str] = []
        written = extract_entries([members[0]], output, log=log.append)
        self.assertEqual([path.name for path in written], ["death_head.2"])
        self.assertTrue(any("OBJ" in line for line in log))

    def test_the_space_reserve_counts_the_obj(self) -> None:
        members = self._package("reserva_modelo", 0)
        model = members[0]
        self.assertEqual(estimate_output_bytes([model], auto_unpack=True), model.size * 4)
        self.assertEqual(estimate_output_bytes(members[1:], auto_unpack=True), sum(item.size for item in members[1:]))


class TextureExtractionTests(LanguageMixin, unittest.TestCase):
    """Con ``png``, cada `.dds` extraído lleva al lado su `.png`; sin él, nada cambia."""

    OPAQUE = make_dds_file(bc1_block(RED565, BLUE565, [0, 1, 2, 3] * 4))
    CLEAR = make_dds_file(
        bc3_block(255, 1, [0, 1] * 8, RED565, BLUE565, [0] * 8 + [1] * 8), fourcc=b"DXT5"
    )

    def _source(self, name: str, data: bytes, kind: str = "upak-segment") -> Entry:
        source = SCRATCH / f"{name}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(data)
        return Entry(f"{name}.", 0, len(data), source, kind)

    def _package(self, name: str, textures: dict[str, bytes], variant: int = 0) -> list[Entry]:
        members = [(6, texture.encode(), data) for texture, data in textures.items()]
        return list_obp_members(self._source(name, make_obp(members, variant=variant)))

    def _output(self, name: str) -> Path:
        output = SCRATCH / f"salida_{name}"
        shutil.rmtree(output, ignore_errors=True)
        self.addCleanup(shutil.rmtree, output, ignore_errors=True)
        return output

    def _files(self, output: Path) -> dict[str, bytes]:
        return {
            path.relative_to(output).as_posix(): path.read_bytes() for path in output.rglob("*") if path.is_file()
        }

    def test_without_the_option_nothing_changes(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                name = f"png_no_{variant}"
                members = self._package(name, {"a": self.OPAQUE, "b": self.CLEAR}, variant)
                plain, both = self._output(name), self._output(f"{name}_con")
                written = extract_entries(members, plain)
                expected = {f"{name}/a.dds": self.OPAQUE, f"{name}/b.dds": self.CLEAR}
                self.assertEqual(self._files(plain), expected)
                self.assertEqual(len(written), 2)
                # Con ella salen los mismos y, aparte, los PNG.
                written = extract_entries(members, both, png=True)
                files = self._files(both)
                self.assertEqual(set(files) - set(expected), {f"{name}/a.png", f"{name}/b.png"})
                self.assertEqual({key: files[key] for key in expected}, expected)
                self.assertEqual({path.relative_to(both).as_posix() for path in written}, set(files))

    def test_the_pixels_and_the_alpha_stay_as_they_are(self) -> None:
        output = self._output("png_pixeles")
        extract_entries(self._package("png_pixeles", {"a_n": self.OPAQUE, "b": self.CLEAR}), output, png=True)
        width, height, colour, raw = png_contents((output / "png_pixeles" / "a_n.png").read_bytes())
        self.assertEqual((width, height, colour), (4, 4, 2))
        self.assertEqual(raw, b"\x00\xff\x00\x00\x00\x00\xff\xaa\x00\x55\x55\x00\xaa" * 4)
        width, height, colour, raw = png_contents((output / "png_pixeles" / "b.png").read_bytes())
        self.assertEqual((width, height, colour), (4, 4, 6))
        # Las dos filas de arriba son rojas y las de abajo azules: ni giradas.
        red, blue = bytes((255, 0, 0, 255, 255, 0, 0, 1)), bytes((0, 0, 255, 255, 0, 0, 255, 1))
        self.assertEqual(raw, (b"\x00" + red * 2) * 2 + (b"\x00" + blue * 2) * 2)

    def test_the_png_has_the_whole_resolution(self) -> None:
        # Más ancha que los topes de la vista previa y con mipmaps.
        payload = solid_bc1(RED565, 1024) + solid_bc1(BLUE565, 512)
        members = self._package("png_grande", {"wide": make_dds_file(payload, width=4096, mipmaps=2)})
        output = self._output("png_grande")
        extract_entries(members, output, png=True)
        width, height, _colour, raw = png_contents((output / "png_grande" / "wide.png").read_bytes())
        self.assertEqual((width, height), (4096, 4))
        self.assertEqual(raw, (b"\x00" + bytes((255, 0, 0)) * 4096) * 4)

    def test_a_cubemap_keeps_its_six_faces(self) -> None:
        log: list[str] = []
        members = self._package("png_cubo", {"sky": make_dds_file(solid_bc1(RED565, 6), caps2=CUBEMAP)})
        output = self._output("png_cubo")
        extract_entries(members, output, png=True, log=log.append)
        self.assertEqual(png_contents((output / "png_cubo" / "sky.png").read_bytes())[:2], (24, 4))
        self.assertIn("Texture sky.png: 24x4", log)

    def test_the_textures_of_loose_streams_are_converted_too(self) -> None:
        stream = struct.pack("<I", len(self.OPAQUE)) + zlib.compress(self.OPAQUE)
        cases = {"upak-segment": ["png_flujo.dds", "png_flujo.png"], "zlib-all": None}
        for kind, expected in cases.items():
            with self.subTest(kind=kind):
                entry = self._source("png_flujo", b"cabecera" + stream * (2 if kind == "zlib-all" else 1), kind)
                output = self._output("png_flujo")
                extract_entries([entry], output, png=True)
                files = self._files(output)
                if expected is None:
                    textures = sorted(name for name in files if name.endswith(".dds"))
                    self.assertEqual(len(textures), 2)
                    expected = sorted(textures + [name.replace(".dds", ".png") for name in textures])
                self.assertEqual(sorted(files), expected)

    def test_an_untouched_package_has_no_textures_to_convert(self) -> None:
        entry = self._source("png_crudo", make_obp([(6, b"a", self.OPAQUE)]))
        output = self._output("png_crudo")
        extract_entries([entry], output, auto_unpack=False, png=True)
        self.assertEqual(list(self._files(output)), ["png_crudo.obp"])

    def test_the_png_takes_the_name_its_texture_ends_up_with(self) -> None:
        members = self._package("png_nombres", {"a": self.OPAQUE})
        output = self._output("png_nombres")
        for _ in range(2):
            extract_entries(members, output, png=True)
        self.assertEqual(
            sorted(self._files(output)),
            ["png_nombres/a.dds", "png_nombres/a.png", "png_nombres/a_1.dds", "png_nombres/a_1.png"],
        )

    def test_a_png_that_was_there_is_only_replaced_when_asked_to(self) -> None:
        members = self._package("png_previo", {"a": self.OPAQUE})
        output = self._output("png_previo")
        for policy in ("rename", "skip", "overwrite"):
            with self.subTest(policy=policy):
                shutil.rmtree(output, ignore_errors=True)
                (output / "png_previo").mkdir(parents=True)
                edited = output / "png_previo" / "a.png"
                edited.write_bytes(b"retocado")
                log: list[str] = []
                extract_entries(members, output, png=True, policy=policy, log=log.append)
                self.assertTrue((output / "png_previo" / "a.dds").is_file())
                self.assertEqual(edited.read_bytes() == b"retocado", policy != "overwrite")
                self.assertEqual("Skipped (already exists): a.png" in log, policy != "overwrite")

    def test_the_material_still_points_to_the_dds(self) -> None:
        model = make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material="Base_MaskA01")])
        members = [(2, b"head", model), (5, b"Base_MaskA01", make_bod(sample_material())), (6, b"Base_Mask_Diff", self.OPAQUE)]
        output = self._output("png_material")
        extract_entries([self._source("png_material", make_obp(members))], output, png=True)
        self.assertTrue((output / "png_material" / "Base_Mask_Diff.png").is_file())
        mtl = (output / "png_material" / "head.mtl").read_text(encoding="utf-8")
        self.assertEqual(obj_lines(mtl, "map_Kd"), [["Base_Mask_Diff.dds"]])

    def test_a_texture_that_cannot_be_converted_does_not_stop_the_rest(self) -> None:
        strange = make_dds_file(solid_bc1(RED565, 1), fourcc=b"XYZW")
        short = make_dds_file(solid_bc1(RED565, 1), width=64, height=64)
        members = self._package("png_rota", {"a": strange, "b": short, "c": self.OPAQUE})
        output = self._output("png_rota")
        log: list[str] = []
        extract_entries(members, output, png=True, log=log.append)
        files = self._files(output)
        self.assertEqual(sorted(files), [f"png_rota/{name}" for name in ("a.dds", "b.dds", "c.dds", "c.png")])
        self.assertEqual((files["png_rota/a.dds"], files["png_rota/b.dds"]), (strange, short))
        failed = [line for line in log if "was not converted to PNG" in line]
        self.assertEqual([line.split()[2] for line in failed], ["a.dds", "b.dds"])

    def test_cancelling_between_textures_leaves_nothing_half_written(self) -> None:
        members = self._package("png_cancelado", {"a": self.OPAQUE, "b": self.OPAQUE, "c": self.OPAQUE})
        output = self._output("png_cancelado")
        cancel = threading.Event()

        def log(line: str) -> None:
            if line.startswith("Texture a.png"):
                cancel.set()

        with self.assertRaises(CancelledError):
            extract_entries(members, output, png=True, cancel=cancel, log=log)
        files = self._files(output)
        self.assertEqual(sorted(files), [f"png_cancelado/{name}" for name in ("a.dds", "a.png", "b.dds", "c.dds")])
        self.assertEqual(png_contents(files["png_cancelado/a.png"])[:2], (4, 4))

    def test_a_png_that_cannot_be_written_leaves_no_partial(self) -> None:
        members = self._package("png_disco", {"a": self.OPAQUE})
        output = self._output("png_disco")
        move = os.replace

        def full_disk(source: Path, destination: Path) -> None:
            if Path(destination).suffix == ".png":
                self.assertEqual(Path(source).name, "a.png.partial")
                raise OSError("disco lleno")
            move(source, destination)

        with mock.patch("darkstractor.service.os.replace", full_disk), self.assertRaises(OSError):
            extract_entries(members, output, png=True)
        self.assertEqual(sorted(self._files(output)), ["png_disco/a.dds"])

    def test_each_texture_is_announced_before_converting_it(self) -> None:
        big = make_dds_file(solid_bc1(RED565, 2 * len(self.OPAQUE) // 8 - 16))
        self.assertEqual(len(big), 2 * len(self.OPAQUE))
        entry = self._source("png_avance", make_obp([(6, b"a", self.OPAQUE), (6, b"b", big), (8, b"c", b"clip")]))
        other = self._source("png_avance_sin", make_obp([(8, b"d", b"clip")]))
        output = self._output("png_avance")
        steps: list[tuple] = []
        extract_entries([entry, other], output, png=True, converting=lambda *step: steps.append(step))
        # Cuenta lo que ocupan, no cuántas van: la primera es un tercio.
        self.assertEqual(
            steps, [("a.dds", 1, 2, 0.0), ("b.dds", 2, 2, 1 / 3), (None, 2, 2, 1.0), (None, 0, 0, 1.0)]
        )
        steps.clear()
        extract_entries([entry], output, converting=lambda *step: steps.append(step))
        self.assertEqual(steps, [])

    def _bar_steps(self, entries: list[Entry], output: Path) -> tuple[ExtractionProgress, list[int], list[int]]:
        """Extrae con PNG y devuelve por dónde va la barra, y dónde estaba al empezar cada textura."""
        tracker = ExtractionProgress(entries, auto_unpack=True, png=True)
        seen, converting = [0], []

        def read(count: int) -> None:
            tracker.on_read(count)
            seen.append(tracker.done)

        def convert(*step) -> None:
            tracker.on_converting(*step)
            seen.append(tracker.done)
            self.assertEqual(tracker.texture, None if step[0] is None else step[:3])
            if step[0] is not None:
                converting.append(tracker.done)

        extract_entries(entries, output, png=True, progress=read, converting=convert)
        return tracker, seen, converting

    def test_the_bar_is_not_full_until_the_last_texture_is_converted(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                entries = [
                    member
                    for name in ("uno", "dos")
                    for member in self._package(f"png_barra_{name}_{variant}", {"a": self.OPAQUE, "b": self.CLEAR}, variant)
                ]
                tracker, seen, converting = self._bar_steps(entries, self._output("png_barra"))
                self.assertEqual(tracker.source, estimate_source_bytes(entries))
                self.assertEqual(tracker.total, tracker.source * (1 + CONVERT_WORK))
                self.assertEqual(seen, sorted(seen))
                self.assertEqual(len(converting), 4)
                self.assertLess(converting[-1], 0.9 * tracker.total)
                # Los tamaños de chunk cuentan su cabecera, que no se lee.
                self.assertLessEqual(tracker.done, tracker.total)
                self.assertGreater(tracker.done, 0.9 * tracker.total)

    def test_the_bar_only_keeps_room_for_textures_that_may_come(self) -> None:
        segment = self._source("png_hueco", make_obp([(6, b"a", self.OPAQUE), (8, b"b", b"clip")]))
        texture, clip = list_obp_members(segment)
        streams = replace(segment, kind="zlib-all")
        for entries, auto_unpack, png, room in (
            ([texture, clip], True, True, True),
            ([texture], False, True, True),
            ([segment], True, True, True),
            ([segment], False, True, False),
            ([clip], True, True, False),
            ([streams], True, True, False),
            ([segment], True, False, False),
        ):
            with self.subTest(kinds=[entry.kind for entry in entries], auto_unpack=auto_unpack, png=png):
                tracker = ExtractionProgress(entries, auto_unpack=auto_unpack, png=png)
                self.assertEqual(tracker.total > tracker.source, room)
                self.assertEqual(tracker.source, estimate_source_bytes(entries))

    def test_the_space_reserve_counts_the_png(self) -> None:
        segment = self._source("png_reserva", make_obp([(6, b"a", self.OPAQUE), (8, b"b", bytes(500))]))
        texture, clip = list_obp_members(segment)
        for entries, auto_unpack, extra in (
            ([texture], True, 2 * texture.size),
            ([texture], False, 2 * texture.size),
            ([clip], True, 0),
            ([segment], True, 2 * segment.size),
            # Sin separar los recursos sale el `.obp`, sin texturas.
            ([segment], False, 0),
        ):
            with self.subTest(entry=entries[0].name, auto_unpack=auto_unpack):
                before = estimate_output_bytes(entries, auto_unpack=auto_unpack)
                self.assertEqual(estimate_output_bytes(entries, auto_unpack=auto_unpack, png=True), before + extra)

    def test_the_command_line_has_the_option(self) -> None:
        segment = self._source("png_orden", make_obp([(6, b"a", self.OPAQUE)]))
        archive = Archive("media.upak", segment.source, "upak", [segment], note="note.manifest")
        output = self._output("png_orden")
        for argv, expected in (([], ["a.dds"]), (["--png", "--overwrite"], ["a.dds", "a.png"])):
            with self.subTest(argv=argv):
                out = io.StringIO()
                with (
                    mock.patch.object(cli, "scan_game", return_value=[archive]),
                    mock.patch.object(cli, "ensure_free_space") as reserve,
                    contextlib.redirect_stdout(out),
                ):
                    code = cli.main(["--lang", "en", "extract", "--output", str(output), *argv])
                self.assertEqual(code, 0)
                self.assertEqual(sorted(path.name for path in output.rglob("*.*")), expected)
                self.assertIn(f"Done: {len(expected)} files", out.getvalue())
                self.assertEqual(reserve.call_args.args[1], segment.size * (5 if "--png" in argv else 3))


def sample_object(*, rotation: list[float] | None = None) -> BodObject:
    """Un `.o3d` con un nodo movido, una pieza estática colgada de él, otra con
    huesos y una tercera que solo es el nivel de detalle de la segunda."""
    return BodObject(
        "Object3D",
        Skeleton=BodObject(
            "Skeleton3D",
            Children=[
                BodObject(
                    "Node3D",
                    Name="Root",
                    Position=BodVector([10.0, 0.0, 0.0]),
                    Children=[
                        BodObject(
                            "Node3D",
                            Name="Arm",
                            Position=BodVector([0.0, 0.0, 5.0]),
                            Rotation=BodVector(rotation or [0.0, 0.0, 90.0]),
                        )
                    ],
                )
            ],
        ),
        Visuals=[
            BodObject("StaticMeshVisual", MeshName="statue", MeshID=0, RefNode="Arm"),
            BodObject("SkinMeshVisual", MeshName="statue", MeshID=1, RefNode="Arm", LODMeshID=[1, 2]),
            BodObject("SkinMeshVisual", MeshName="statue", MeshID=2, RefNode="Arm", LODMeshID=[2]),
            BodObject("StaticMeshVisual", MeshName="elsewhere", MeshID=0, RefNode="Root"),
        ],
    )


def statue_model() -> bytes:
    return make_model(
        [
            make_submesh(skinned=False, positions=[(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)], indices=[0, 1, 2], material="Stone"),
            make_submesh(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, material="Skin", bones=(("Bone_Head", 1),)),
            make_submesh(skinned=True, positions=SQUARE[:3], indices=[0, 1, 2], material="SkinLod", bones=(("Bone_Head", 1),)),
        ]
    )


class Object3DTests(unittest.TestCase):
    def test_nodes_rotate_x_then_y_then_z_and_add_their_parent(self) -> None:
        nodes = node_transforms(skeleton_nodes(parse_bod(make_bod(sample_object()))))
        self.assertEqual(sorted(nodes), ["Arm", "Root"])
        # 90° sobre Z lleva +X a +Y; luego se suman las dos posiciones.
        point = transform_point(nodes["Arm"], (1.0, 0.0, 0.0))
        for got, expected in zip(point, (10.0, 1.0, 5.0)):
            self.assertAlmostEqual(got, expected, places=5)

    def test_the_rotation_order_is_z_y_x(self) -> None:
        # Con X primero: +Y gira a +Z con X=90 y después Z=90 no lo mueve.
        nodes = node_transforms(skeleton_nodes(parse_bod(make_bod(sample_object(rotation=[90.0, 0.0, 90.0])))))
        point = transform_point(nodes["Arm"], (0.0, 1.0, 0.0))
        for got, expected in zip(point, (10.0, 0.0, 6.0)):
            self.assertAlmostEqual(got, expected, places=5)

    def test_lists_the_visuals_without_their_lower_detail_meshes(self) -> None:
        found = visuals(parse_bod(make_bod(sample_object())))
        self.assertEqual(
            [(item.kind, item.mesh_name, item.mesh_id, item.ref_node) for item in found],
            [
                ("StaticMeshVisual", "statue", 0, "Arm"),
                ("SkinMeshVisual", "statue", 1, "Arm"),
                ("StaticMeshVisual", "elsewhere", 0, "Root"),
            ],
        )

    def test_column_major_is_what_opengl_expects(self) -> None:
        matrix = node_transforms(skeleton_nodes(parse_bod(make_bod(sample_object()))))["Root"]
        self.assertEqual(column_major(matrix)[12:15], (10.0, 0.0, 0.0))


    def test_the_tree_is_listed_with_parents_before_children(self) -> None:
        document = read_bod(make_bod(sample_object()))
        root, arm = skeleton_nodes(document.root, document.hashes)
        self.assertEqual((root.name, root.parent, root.position), ("Root", -1, (10.0, 0.0, 0.0)))
        self.assertEqual((arm.name, arm.parent, arm.rotation), ("Arm", 0, (0.0, 0.0, 90.0)))
        self.assertEqual((root.name_hash, arm.name_hash), (bod_hash("Root"), bod_hash("Arm")))
        self.assertEqual(skeleton_nodes({}), [])

    def test_the_quaternion_turns_like_the_matrix(self) -> None:
        for rotation in ((0.0, 0.0, 0.0), (30.0, -50.0, 70.0), (180.0, 0.0, 0.0), (0.0, 180.0, 0.0), (10.0, 0.0, 180.0)):
            with self.subTest(rotation=rotation):
                node = Node("n", -1, (1.0, 2.0, 3.0), rotation)
                position, turn, scale = decompose(node_matrix(node))
                self.assertEqual((position, scale), ((1.0, 2.0, 3.0), (1.0, 1.0, 1.0)))
                # Un cuaternión y su opuesto son el mismo giro.
                self.assertAlmostEqual(abs(sum(a * b for a, b in zip(turn, node_quaternion(node)))), 1.0, places=9)

    def test_a_mirrored_matrix_keeps_its_mirror_as_a_scale(self) -> None:
        turned = node_matrix(Node("n", -1, (1.0, 2.0, 3.0), (30.0, -50.0, 70.0)))
        mirrored = tuple(tuple(-value if column < 3 else value for column, value in enumerate(row)) for row in turned[:3])
        position, turn, scale = decompose((*mirrored, IDENTITY[3]))
        self.assertEqual((position, scale), ((1.0, 2.0, 3.0), (-1.0, -1.0, -1.0)))
        for got, expected in zip(turn, decompose(turned)[1]):
            self.assertAlmostEqual(got, expected)

    def test_the_inverse_undoes_the_matrix(self) -> None:
        matrix = node_matrix(Node("n", -1, (10.0, -20.0, 30.0), (30.0, -50.0, 70.0)))
        for row, expected in zip(multiply(invert(matrix), matrix), IDENTITY):
            for got, wanted in zip(row, expected):
                self.assertAlmostEqual(got, wanted)


def read_glb(data: bytes) -> tuple[dict, bytes]:
    """El JSON y los datos de un GLB, comprobando cabecera, tamaños y alineación."""
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    assert (magic, version, total) == (b"glTF", 2, len(data)), (magic, version, total, len(data))
    size, kind = struct.unpack_from("<I4s", data, 12)
    assert kind == b"JSON" and size % 4 == 0
    document = json.loads(data[20 : 20 + size])
    binary = data[20 + size :]
    if binary:
        length, kind = struct.unpack_from("<I4s", binary, 0)
        assert kind == b"BIN\0" and length == len(binary) - 8 == document["buffers"][0]["byteLength"]
    return document, binary[8:]


def glb_accessor(glb: tuple[dict, bytes], index: int) -> list[tuple]:
    """Los elementos de un accessor, cada uno como tupla."""
    document, binary = glb
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    letter = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[accessor["componentType"]]
    width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[accessor["type"]]
    size = struct.calcsize(f"<{width}{letter}")
    # Las curvas de una animación comparten tramo; todo lo demás tiene el suyo.
    start, length = accessor.get("byteOffset", 0), size * accessor["count"]
    assert view["byteOffset"] % 4 == 0 and start % 4 == 0 and start + length <= view["byteLength"]
    assert "byteOffset" in accessor or length == view["byteLength"]
    return [struct.unpack_from(f"<{width}{letter}", binary, view["byteOffset"] + start + size * item) for item in range(accessor["count"])]


def glb_worlds(document: dict) -> dict[str, tuple]:
    """La matriz de cada nodo por su nombre, calculada como manda glTF."""
    found: dict[str, tuple] = {}

    def visit(index: int, above: tuple) -> None:
        node = document["nodes"][index]
        x, y, z, w = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
        scale = node.get("scale", (1.0, 1.0, 1.0))
        turn = (
            (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
        )
        move = node.get("translation", (0.0, 0.0, 0.0))
        local = (*((*(a * b for a, b in zip(row, scale)), move[axis]) for axis, row in enumerate(turn)), IDENTITY[3])
        world = multiply(above, local)
        found[node["name"]] = world
        for child in node.get("children", ()):
            visit(child, world)

    for index in document["scenes"][0]["nodes"]:
        visit(index, IDENTITY)
    return found


def glb_points(glb: tuple[dict, bytes], name: str) -> list[tuple[float, ...]]:
    """Dónde acaba cada vértice de un nodo con malla, ya deformado por sus huesos."""
    document, _binary = glb
    worlds = glb_worlds(document)
    node = next(item for item in document["nodes"] if item["name"] == name and "mesh" in item)
    attributes = document["meshes"][node["mesh"]]["primitives"][0]["attributes"]
    points = glb_accessor(glb, attributes["POSITION"])
    if "skin" not in node:
        return [transform_point(worlds[name], point) for point in points]
    skin = document["skins"][node["skin"]]
    matrices = []
    for joint, values in zip(skin["joints"], glb_accessor(glb, skin["inverseBindMatrices"])):
        inverse = tuple(tuple(values[4 * column + row] for column in range(4)) for row in range(4))
        matrices.append(multiply(worlds[document["nodes"][joint]["name"]], inverse))
    found = []
    for point, weights, joints in zip(
        points, glb_accessor(glb, attributes["WEIGHTS_0"]), glb_accessor(glb, attributes["JOINTS_0"])
    ):
        moved = [transform_point(matrices[joint], point) for joint in joints]
        found.append(tuple(sum(weight * item[axis] for weight, item in zip(weights, moved)) for axis in range(3)))
    return found


def to_gltf(point: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = point
    return (-x, z, y)


#: Un esqueleto con ramas que no son del modelo: una cámara y un arma.
RIG_NODES = [
    Node("Camera", -1, (0.0, -100.0, 0.0), (0.0, 0.0, 0.0)),
    Node("Root", -1, (0.0, 0.0, 30.0), (0.0, 0.0, 90.0)),
    Node("Spine", 1, (0.0, 0.0, 10.0), (20.0, -30.0, 40.0)),
    Node("Head", 2, (0.0, 1.0, 12.0), (0.0, 45.0, 0.0)),
    Node("Hat", 3, (0.0, 0.0, 3.0), (0.0, 0.0, 0.0)),
]


def bind_of(matrix: tuple) -> tuple[float, ...]:
    """La inversa de una postura, en el orden en que la guarda el `.2`."""
    inverse = invert(matrix)
    return tuple(inverse[row][column] for column in range(4) for row in range(4))


def rig_binds(*names: str, shift: float = 0.0) -> dict[str, tuple[float, ...]]:
    """Las binds de esos huesos en `RIG_NODES`, movidas ``shift`` sobre X."""
    worlds = node_transforms(RIG_NODES)
    move = ((1.0, 0.0, 0.0, shift), *IDENTITY[1:])
    return {name: bind_of(multiply(move, worlds[name])) for name in names}


def rig_object(nodes: list[Node], *meshes: str) -> BodObject:
    """Un `.o3d` con ese árbol de nodos y que dibuja esos `.2`."""
    items = [
        BodObject("Node3D", Name=node.name, Position=BodVector(node.position), Rotation=BodVector(node.rotation), Children=[])
        for node in nodes
    ]
    top = []
    for node, item in zip(nodes, items):
        (top if node.parent < 0 else items[node.parent].properties["Children"]).append(item)
    return BodObject(
        "Object3D",
        Skeleton=BodObject("Skeleton3D", Children=top),
        Visuals=[BodObject("SkinMeshVisual", MeshName=mesh, MeshID=0) for mesh in meshes],
    )


def skinned_model(binds: dict[str, tuple[float, ...]], **options: object) -> bytes:
    bones = tuple((name, index) for index, name in enumerate(binds))
    return make_model(
        [make_submesh(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, material="Skin", bones=bones, binds=binds, **options)]
    )


class RigTests(LanguageMixin, unittest.TestCase):
    def _bones(self, binds: dict[str, tuple[float, ...]]) -> list:
        return parse_model(skinned_model(binds)).bones

    def _parents(self, joints: list) -> dict[str, str | None]:
        return {joint.name: joints[joint.parent].name if joint.parent >= 0 else None for joint in joints}

    def _assert_in_bind_pose(self, joints: list, bones: list) -> None:
        worlds = {joint.name: joint.world for joint in joints}
        for bone in bones:
            inverse = tuple(tuple(bone.inverse_bind[4 * column + row] for column in range(4)) for row in range(4))
            for row, expected in zip(multiply(worlds[bone.name], inverse), IDENTITY):
                for got, wanted in zip(row, expected):
                    self.assertAlmostEqual(got, wanted, places=4)

    def test_a_matching_skeleton_comes_whole_without_the_other_branches(self) -> None:
        bones = self._bones(rig_binds("Head"))
        joints = build_skeleton(bones, Rig("body", "p", RIG_NODES))
        self.assertEqual(self._parents(joints), {"Root": None, "Spine": "Root", "Head": "Spine", "Hat": "Head"})
        self.assertEqual(joints[0].translation, (0.0, 0.0, 30.0))
        self._assert_in_bind_pose(joints, bones)

    def test_a_bone_out_of_place_takes_the_pose_of_the_model(self) -> None:
        bones = self._bones({**rig_binds("Spine"), **rig_binds("Head", shift=5.0)})
        joints = build_skeleton(bones, Rig("body", "p", RIG_NODES))
        self.assertEqual([joint.name for joint in joints], ["Root", "Spine", "Head", "Hat"])
        self._assert_in_bind_pose(joints, bones)
        # El sombrero, que no es del modelo, sigue a la cabeza.
        expected = transform_point(node_transforms(RIG_NODES)["Hat"], (0.0, 0.0, 0.0))
        got = transform_point(joints[3].world, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(got[0] - expected[0], 5.0, places=4)

    def test_when_no_bone_matches_only_those_of_the_model_come_out(self) -> None:
        bones = self._bones(rig_binds("Head", "Root", shift=50.0))
        joints = build_skeleton(bones, Rig("body", "p", RIG_NODES))
        # Spine no es del modelo: Head cuelga del hueso anterior que sí lo es.
        self.assertEqual(self._parents(joints), {"Root": None, "Head": "Root"})
        self._assert_in_bind_pose(joints, bones)

    def test_with_clips_the_nodes_they_need_come_out_too(self) -> None:
        rig = Rig("body", "p", MOVING_NODES)
        bones = self._bones(rig_binds("Head", shift=50.0))
        joints = build_skeleton(bones, rig, animated=True)
        # Los que tiene encima la cabeza y el del movimiento, y nada más.
        self.assertEqual(self._parents(joints), {"Node Motion": None, "Root": None, "Spine": "Root", "Head": "Spine"})
        self._assert_in_bind_pose(joints, bones)
        spine = next(joint for joint in joints if joint.name == "Spine")
        self.assertEqual((spine.translation, spine.rotation), (MOVING_NODES[3].position, node_quaternion(MOVING_NODES[3])))
        # Si coincide la postura ya salía la rama entera, y solo se añade el del movimiento.
        bones = self._bones(rig_binds("Head"))
        names = [{joint.name for joint in build_skeleton(bones, rig, animated=animated)} for animated in (False, True)]
        self.assertEqual(names[1] - names[0], {"Node Motion"})

    def test_a_piece_without_bones_brings_the_node_it_hangs_from(self) -> None:
        rig = Rig("body", "p", MOVING_NODES)
        chain = {"Root": None, "Spine": "Root", "Head": "Spine", "Hat": "Head"}
        motion = {"Node Motion": None}
        cases = [
            # El mango no está en la mano, y la hoja va con el mango.
            ("next to a bone", rig_binds("Head", shift=50.0), {"Hat"}, {"Head": None, "Hat": "Head"}, motion | chain, 50.0),
            ("with others between them", rig_binds("Root", shift=50.0), {"Hat"}, {"Root": None, "Hat": "Root"}, motion | chain, 50.0),
            ("in another branch", rig_binds("Head"), {"Camera"}, chain | {"Camera": None}, motion | chain | {"Camera": None}, 0.0),
            ("without bones", {}, {"Camera", "Hat"}, {"Camera": None, "Hat": None}, motion | chain | {"Camera": None}, 0.0),
        ]
        for label, binds, hooks, still, moving, shift in cases:
            bones = self._bones(binds) if binds else []
            for animated, expected in ((False, still), (True, moving)):
                with self.subTest(label, animated=animated):
                    joints = build_skeleton(bones, rig, frozenset(hooks), animated=animated)
                    self.assertEqual(self._parents(joints), expected)
                    self._assert_in_bind_pose(joints, bones)
                    for joint in joints:
                        if joint.name in hooks:
                            x, y, z = transform_point(node_transforms(MOVING_NODES)[joint.name], (1.0, 2.0, 3.0))
                            for got, wanted in zip(transform_point(joint.world, (1.0, 2.0, 3.0)), (x + shift, y, z)):
                                self.assertAlmostEqual(got, wanted, places=4)

    def test_without_a_skeleton_the_bones_come_out_loose(self) -> None:
        bones = self._bones(rig_binds("Head", "Spine"))
        joints = build_skeleton(bones, None)
        self.assertEqual(self._parents(joints), {"Head": None, "Spine": None})
        self._assert_in_bind_pose(joints, bones)

    def test_an_impossible_bind_pose_is_a_format_error(self) -> None:
        with self.assertRaisesRegex(FormatError, "Head"):
            build_skeleton(self._bones({"Head": (0.0,) * 16}), None)

    def test_the_choice_goes_from_the_pose_to_the_name(self) -> None:
        bones = self._bones(rig_binds("Head"))
        moved = [RIG_NODES[0], Node("Root", -1, (9.0, 0.0, 30.0), (0.0, 0.0, 90.0)), *RIG_NODES[2:]]
        own = "media/characters/jailer."
        common = "media/characters/jailer_common."
        cases = [
            ("the pose comes first", [Rig("b", own, moved, frozenset({"jailer"})), Rig("a", "x.", RIG_NODES)], "a"),
            ("the one that draws the model", [Rig("a", own, RIG_NODES), Rig("b", own, RIG_NODES, frozenset({"jailer"}))], "b"),
            ("the same package", [Rig("a", common, RIG_NODES), Rig("b", own, RIG_NODES)], "b"),
            ("a shared package", [Rig("a", "x.", RIG_NODES), Rig("b", common, RIG_NODES)], "b"),
            ("the closest name", [Rig("ice", common, RIG_NODES), Rig("jailer_base", common, RIG_NODES)], "jailer_base"),
            ("one with every bone", [Rig("a", own, RIG_NODES[:3]), Rig("b", "x.", RIG_NODES)], "b"),
        ]
        for label, rigs, expected in cases:
            for order in (rigs, rigs[::-1]):
                with self.subTest(label):
                    self.assertEqual(choose_rig(order, bones, model="Jailer", package=own).name, expected)
        self.assertIsNone(choose_rig([Rig("a", own, RIG_NODES[:3])], bones, model="jailer", package=own))

    def test_a_model_without_bones_is_known_by_the_nodes_it_asks_for(self) -> None:
        rigs = [Rig("axeman", "x.", RIG_NODES[:3]), Rig("boss", "y.", RIG_NODES)]

        def choose(*hooks: str) -> str | None:
            rig = choose_rig(rigs, [], frozenset(hooks), model="arrow", package="z.")
            return rig.name if rig else None

        self.assertEqual(choose("Spine", "Hat"), "boss")
        self.assertIsNone(choose("Nobody"))
        # Que los dos nombres empiecen por «a» es casualidad: gana el más completo.
        self.assertEqual(choose("Spine"), "boss")


class AnmKeys:
    """Las claves de una pista sintética: el nodo y sus curvas, por fotograma."""

    def __init__(self, node: str, turn=None, place=None, scale=None, *, named: bool = False, fine: bool = False) -> None:
        self.node = node
        self.turn = turn or {0: (0.0, 0.0, 0.0, 1.0)}
        self.place = place or {0: (0.0, 0.0, 0.0)}
        self.scale = scale
        self.named = named
        self.fine = fine


#: Lo que vale cada unidad de un cuaternión comprimido.
TURN_UNIT = 8.632728713564575e-05


def anm_turn(quaternion: tuple[float, ...]) -> tuple[bytes, bytes]:
    """Un tramo de giro de una sola clave, con su corrección."""
    x, y, z, w = quaternion
    passive = [-x, -y, -z, w]
    omitted = max(range(4), key=lambda axis: abs(passive[axis]))
    sign = -1 if passive[omitted] < 0 else 1
    head, fixes = bytearray(), bytearray()
    for axis, value in enumerate(passive):
        if axis == omitted:
            continue
        units = round(sign * value / TURN_UNIT)
        base = min(31, (units + 128) >> 8)
        code, step = next((code, step) for code, step in enumerate((1, 2, 4, 16)) if -128 <= round((units - 256 * base) / step) <= 127)
        head.append(base & 63 | code << 6)
        fixes.append(round((units - 256 * base) / step) & 255)
    head.append(omitted << 6)
    return bytes(head), bytes(fixes)


def anm_curve(keys: dict[int, tuple[float, ...]], parts: list[tuple[bytes, bytes]]) -> bytes:
    """El cuerpo de una curva: cuenta, tramos, correcciones y fotogramas."""
    frames = list(keys)
    steps = bytes(after - before for before, after in zip([0, *frames], frames))
    data = struct.pack("<H", len(keys)) + b"".join(head for head, _fix in parts) + b"".join(fix for _head, fix in parts) + steps
    return data + bytes(-len(data) % 2)


def make_anm(name: str, tracks: list[AnmKeys], *, frames: int, flags: int = 0, fps: int = 30) -> bytes:
    """Un `.anm` como los del juego, con un tramo por clave."""
    body = bytearray(16) + name.encode("latin-1") + b"\0"
    for track in tracks:
        body.append(2 | (4 if track.scale else 0) | (1 if track.named else 0) | (16 if track.fine else 0))
        if track.named:
            body += track.node.encode("latin-1") + b"\0"
        else:
            body += bytes(-len(body) % 8) + struct.pack("<Q", bod_hash(track.node))
        body += bytes(-len(body) % 2) + struct.pack("<h", 32767)
        body += anm_curve(track.turn, [anm_turn(value) for value in track.turn.values()])
        unit = 32 if track.fine else 1
        places = []
        # El juego guarda en un solo tramo la posición de un nodo que está quieto.
        still = len(set(track.place.values())) == 1
        for value in track.place.values():
            bases = [round(2 * unit * item) for item in value]
            fixes = [round((unit * item - base / 2) / 0.032) for item, base in zip(value, bases)]
            head = struct.pack("<H3h", len(track.place) if still else 1, *bases)
            places.append((b"" if still and places else head, struct.pack("<3b", *fixes)))
        body += anm_curve(track.place, places)
        if track.scale:
            body += anm_curve(track.scale, [(struct.pack("<3e", *value), b"") for value in track.scale.values()])
    body[:16] = b"ANM\x01\x00" + struct.pack("<BHII", fps, frames, len(body) - 16, flags)
    return bytes(body)


def turn_about(axis: int, degrees: float) -> tuple[float, ...]:
    """El giro de un nodo sobre uno de sus ejes, como cuaternión."""
    rotation = [0.0, 0.0, 0.0]
    rotation[axis] = degrees
    return node_quaternion(Node("", -1, (0.0, 0.0, 0.0), tuple(rotation)))


class AnmTests(LanguageMixin, unittest.TestCase):
    def _assert_same_turn(self, got, expected, places: int = 3) -> None:
        self.assertAlmostEqual(abs(sum(a * b for a, b in zip(got, expected))), 1.0, places=places + 3)

    def test_reads_the_curves_of_each_track(self) -> None:
        turns = {0: turn_about(0, 30.0), 4: turn_about(2, -100.0), 9: turn_about(1, 170.0)}
        places = {0: (1.0, -2.25, 300.3), 9: (0.0, 0.5, -7.1)}
        data = make_anm("Run", [AnmKeys("Head", turns, places, {0: (1.0, 0.5, 2.0)}), AnmKeys("Hat", named=True)], frames=10, flags=1)
        clip = parse_anm(data)
        self.assertEqual((clip.name, clip.fps, clip.frame_count, clip.additive), ("Run", 30, 10, False))
        self.assertEqual([track.target for track in clip.tracks], [bod_hash("Head"), "Hat"])
        head = clip.tracks[0]
        self.assertEqual(head.rotation.frames, [0, 4, 9])
        for got, expected in zip(zip(*head.rotation.columns), turns.values()):
            self._assert_same_turn(got, expected)
        for got, expected in zip(zip(*head.position.columns), places.values()):
            for a, b in zip(got, expected):
                self.assertAlmostEqual(a, b, delta=0.0161)
        self.assertEqual([column[0] for column in head.scale.columns], [1.0, 0.5, 2.0])
        self.assertIsNone(clip.tracks[1].scale)
        # Se pueden leer solo las pistas que hagan falta.
        self.assertEqual([track.target for track in parse_anm(data, {"Hat"}).tracks], ["Hat"])

    def test_a_fine_track_divides_its_positions(self) -> None:
        clip = parse_anm(make_anm("Fine", [AnmKeys("Head", place={0: (1.2345, 0.0, -0.4321)}, fine=True)], frames=1))
        x, y, z = (column[0] for column in clip.tracks[0].position.columns)
        self.assertAlmostEqual(x, 1.2345, delta=0.0006)
        self.assertAlmostEqual(z, -0.4321, delta=0.0006)

    def test_a_segment_of_turns_moves_towards_the_next_one(self) -> None:
        # Dos claves que salen de la base 10 y van hacia la 14, y una tercera ya en ella.
        segments = bytes([10, 0, 0, 3 << 6 | 1, 14, 0, 0, 3 << 6 | 0])
        fixes = bytes([0, 0, 0, 5, 0, 0, 0, 0, 0])
        for flags, extra in ((2, 0), (2 | 32, 128)):
            body = bytearray(16) + b"T\0" + bytes([flags]) + bytes(5) + struct.pack("<Qh", 7, 0)
            body += struct.pack("<H", 3) + segments + fixes + bytes([0, 3, 3]) + struct.pack("<H", 0)
            body[:16] = b"ANM\x01\x00" + struct.pack("<BHII", 30, 7, len(body) - 16, 0)
            curve = parse_anm(bytes(body)).tracks[0].rotation
            units = [round(value / TURN_UNIT) for value in curve.columns[0]]
            self.assertEqual(units, [2560 + extra, 2560 + 512 + 5 + extra, 3584 + extra])

    def test_a_curve_ends_where_the_clip_does(self) -> None:
        line = Curve([0, 4, 10], [[0.0, 4.0, 10.0]])
        self.assertIs(line.until(10), line)
        self.assertEqual(line.until(4), Curve([0, 4], [[0.0, 4.0]]))
        self.assertEqual(line.until(7), Curve([0, 4, 7], [[0.0, 4.0, 7.0]]))
        self.assertEqual(Curve([3], [[5.0]]).until(1), Curve([1], [[5.0]]))
        # Los giros, por el arco más corto aunque el signo diga lo contrario.
        first, second = turn_about(2, 0.0), tuple(-value for value in turn_about(2, 120.0))
        turn = Curve([0, 8], [list(pair) for pair in zip(first, second)]).until(2)
        self._assert_same_turn([column[-1] for column in turn.columns], turn_about(2, 30.0))

    def test_the_outline_tells_lengths_and_keys(self) -> None:
        tracks = [
            AnmKeys("Head", {0: turn_about(0, 10.0), 5: turn_about(0, 20.0)}, {0: (0.0, 1.0, 12.0), 5: (0.0, 1.0, 12.0)}),
            AnmKeys("Root", place={0: (0.0, 0.0, 0.0), 5: (9.0, 0.0, 0.0)}, scale={0: (2.0, 2.0, 2.0)}),
        ]
        outline = read_outline(make_anm("Run", tracks, frames=6, flags=2))
        self.assertEqual((outline.name, outline.frame_count, outline.flags), ("Run", 6, 2))
        self.assertEqual(outline.targets, (bod_hash("Head"), bod_hash("Root")))
        self.assertEqual(outline.scaled, {bod_hash("Root")})
        # La cabeza solo gira, así que se sabe su longitud; la raíz se desplaza.
        for got, expected in zip(outline.places, (0.0, 1.0, 12.0)):
            self.assertAlmostEqual(got, expected, delta=0.0161)
        self.assertTrue(all(map(math.isnan, outline.places[3:])))
        # Una posición quieta cuenta como una clave, aunque el juego la repita.
        self.assertEqual(list(outline.keys), [2 + 1, 1 + 2 + 1])

    def test_the_outline_tells_which_nodes_move(self) -> None:
        turn, other, place = turn_about(0, 10.0), turn_about(0, 20.0), (0.0, 1.0, 12.0)
        cases = [
            ("a single key", AnmKeys("Head", {0: turn}, {0: place}), False),
            ("the same key twice", AnmKeys("Head", {0: turn, 5: turn}, {0: place, 5: place}), False),
            ("it turns", AnmKeys("Head", {0: turn, 5: other}, {0: place}), True),
            ("it goes elsewhere", AnmKeys("Head", {0: turn}, {0: place, 5: (0.0, 1.0, 13.0)}), True),
            ("it grows", AnmKeys("Head", {0: turn}, {0: place}, {0: (2.0, 2.0, 2.0)}), True),
        ]
        for label, track, expected in cases:
            with self.subTest(label):
                self.assertEqual(read_outline(make_anm("Run", [track], frames=6)).moves, bytes([expected]))

    def test_an_additive_track_is_laid_over_the_pose(self) -> None:
        pose = Node("Head", -1, (1.0, 2.0, 3.0), (0.0, 0.0, 90.0))
        turn = turn_about(0, 40.0)
        clip = parse_anm(make_anm("Flinch", [AnmKeys("Head", {0: turn}, {0: (0.5, 0.0, 0.0)})], frames=1, flags=2))
        self.assertTrue(clip.additive)
        track = compose(clip.tracks[0], pose.position, node_quaternion(pose))
        self.assertAlmostEqual(track.position.columns[0][0], 1.5, places=2)
        self.assertEqual(track.position.columns[1][0], 2.0)
        # Primero el giro del nodo y luego la diferencia, en los ejes del padre.
        self._assert_same_turn([column[0] for column in track.rotation.columns], multiply_quaternions(turn, node_quaternion(pose)))

    def test_rejects_what_does_not_add_up(self) -> None:
        good = make_anm("Run", [AnmKeys("Head", {0: turn_about(0, 10.0), 5: turn_about(0, 20.0)})], frames=6)
        repeated = bytearray(good)
        repeated[good.index(bytes([0, 5]), 40) + 1] = 0
        unknown = bytearray(good)
        unknown[20] = 0x42
        short = good[:-8]
        cases = {
            "signature": b"nada" * 8,
            "version 2": good[:3] + b"\x02" + good[4:],
            "header": good[:6] + b"\0\0" + good[8:],
            "flags 0x42": bytes(unknown),
            "repeats a frame": bytes(repeated),
            "truncated": short[:8] + struct.pack("<I", len(short) - 16) + short[12:],
        }
        for message, data in cases.items():
            with self.subTest(message), self.assertRaisesRegex(FormatError, message):
                parse_anm(data)
        set_language("es")
        with self.assertRaisesRegex(FormatError, "firma ANM"):
            read_outline(b"nada" * 8)


def hashed(nodes: list[Node]) -> list[Node]:
    """Los mismos nodos, con el hash que lleva su nombre en los archivos sintéticos."""
    return [replace(node, name_hash=bod_hash(node.name)) for node in nodes]


#: `RIG_NODES` con el nodo suelto en el que los clips guardan lo que avanzan.
MOVING_NODES = hashed(
    [Node("Node Motion", -1, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))]
    + [replace(node, parent=node.parent + 1 if node.parent >= 0 else -1) for node in RIG_NODES]
)


def still_track(node: Node, *, stretch: float = 1.0) -> AnmKeys:
    """Una pista que deja el nodo donde está, salvo que se estire."""
    return AnmKeys(node.name, {0: node_quaternion(node)}, {0: tuple(stretch * value for value in node.position)})


class ClipTests(LanguageMixin, unittest.TestCase):
    OWN = "media/characters/hero."

    def _package(self, package: str, clips: dict[str, bytes], *, named: bool = True) -> Entry:
        # Los clips de cada paquete se guardan por su ruta: hace falta otra cada vez.
        source = SCRATCH / f"clips_{self.id().rsplit('.', 1)[-1]}_{next(self.numbers)}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(make_obp([(8, name.encode(), data) for name, data in clips.items()], named=named))
        return Entry(package, 0, source.stat().st_size, source, "upak-segment")

    def setUp(self) -> None:
        super().setUp()
        self.numbers = itertools.count()
        self.puppet = make_puppet(Rig("hero", self.OWN, MOVING_NODES), {"Head"}, self.OWN)

    def _clip(self, *nodes: str, stretch: float = 1.0, others: int = 0, flags: int = 0, moving: tuple[str, ...] = ()) -> bytes:
        by_name = {node.name: node for node in MOVING_NODES}
        tracks = [still_track(by_name[name], stretch=stretch) for name in nodes]
        tracks += [AnmKeys(name, place={0: (0.0, 0.0, 0.0), 1: (90.0, 0.0, 0.0)}) for name in moving]
        tracks += [AnmKeys(f"Foe {number}", place={0: (0.0, 0.0, 40.0)}) for number in range(others)]
        return make_anm("Clip", tracks, frames=1, flags=flags)

    def test_the_puppet_knows_what_moves_it_and_what_comes_out(self) -> None:
        self.assertEqual(self.puppet.moving, {"Root", "Spine", "Head"})
        self.assertEqual({target for target in self.puppet.exported if isinstance(target, str)}, {"Node Motion", "Root", "Spine", "Head"})
        self.assertIn(bod_hash("Head"), self.puppet.exported)

    def test_a_clip_fits_the_skeleton_whose_lengths_it_repeats(self) -> None:
        body = ("Root", "Spine", "Head", "Hat")
        far, shared = "media/world/tomb.", "media/characters/hero_common."
        cases = [
            ("the same lengths, anywhere", far, self._clip(*body), True),
            ("a scene with somebody else", far, self._clip(*body, others=20), True),
            ("another skeleton with the same names", self.OWN, self._clip(*body, stretch=1.5), False),
            ("bones a little out of place", self.OWN, self._clip(*body, stretch=1.08), True),
            ("the same in the shared package", shared, self._clip(*body, stretch=1.08), True),
            ("the same in a package of others", far, self._clip(*body, stretch=1.08), False),
            ("nothing of the model moves", self.OWN, self._clip("Camera", "Hat"), False),
            ("too little to tell, but at home", self.OWN, self._clip("Node Motion", "Head"), True),
            ("too little to tell, elsewhere", far, self._clip("Node Motion", "Head"), False),
            ("with most of its nodes moving", self.OWN, self._clip("Head", "Hat", moving=("Root", "Spine", "Camera")), True),
            ("mostly about somebody else", self.OWN, self._clip("Head", others=2), False),
            ("somebody else opens it", self.OWN, self._clip(others=20, moving=("Spine", "Head")), True),
            ("somebody else opens it, elsewhere", far, self._clip(others=20, moving=("Spine", "Head")), False),
            ("somebody else moves a bit of it", self.OWN, self._clip(others=20, moving=("Head",)), False),
            ("it is there, but does nothing", self.OWN, self._clip("Spine", "Head", others=20), False),
            ("additive, at home", shared, self._clip(*body, stretch=0.0, flags=2), True),
            ("additive, elsewhere", far, self._clip(*body, stretch=0.0, flags=2), False),
        ]
        for label, package, data, expected in cases:
            with self.subTest(label):
                clips = package_clips(self._package(package, {"clip": data}))
                self.assertEqual(len(choose_among(clips)(self.puppet)), int(expected))

    def test_what_a_clip_cannot_tell_its_package_does(self) -> None:
        body = ("Root", "Spine", "Head", "Hat")
        package = self._package("media/characters/maker_common.", {
            "flinch": self._clip(*body, stretch=0.0, flags=2), "nod": self._clip("Head"), "run": self._clip(*body),
        })
        self.assertEqual(len(choose_among(package_clips(package))(self.puppet)), 3)

    def test_the_pose_of_an_open_chest_comes_with_the_clip_that_opens_it(self) -> None:
        package = self._package(self.OWN, {
            "open": self._clip(others=20, moving=("Spine", "Head")),
            "opened": self._clip("Spine", "Head", others=20),
            "walk": self._clip(others=20),
        })
        self.assertEqual(len(choose_among(package_clips(package))(self.puppet)), 2)

    def test_the_packages_of_the_model_go_first(self) -> None:
        data = {"clip": self._clip("Root", "Spine", "Head", "Hat")}
        names = ["media/world/tomb.", "media/characters/hero_common.", self.OWN]
        archives = [Archive("media.upak", SCRATCH, "upak", [self._package(name, data) for name in names])]
        found = [clips[0].folder for clips in find_clips(self.puppet, archives)]
        self.assertEqual(found, ["hero_common", "hero", "tomb"])

    def test_several_packages_are_read_at_once_and_come_in_order(self) -> None:
        data = {"clip": self._clip("Root", "Spine", "Head", "Hat")}
        packages = [self._package(f"media/world/{name}.", data) for name in "abcdef"]
        second = threading.Event()

        def read(package: Entry, *, cancel: threading.Event | None = None) -> list:
            # El primero no acaba hasta que otro hilo ha leído ya el segundo.
            if package is packages[0]:
                self.assertTrue(second.wait(10))
            found = package_clips(package, cancel=cancel)
            if package is packages[1]:
                second.set()
            return found

        archives = [Archive("media.upak", SCRATCH, "upak", packages)]
        with mock.patch("darkstractor.clips.package_clips", side_effect=read):
            found = [clips[0].folder for clips in find_clips(self.puppet, archives)]
        self.assertEqual(found, list("abcdef"))

    def test_an_error_while_reading_reaches_who_searches(self) -> None:
        archives = [Archive("media.upak", SCRATCH, "upak", [self._package(self.OWN, {"clip": self._clip("Head")})])]
        with mock.patch("darkstractor.clips.package_clips", side_effect=OSError("disk gone")):
            with self.assertRaisesRegex(OSError, "disk gone"):
                list(find_clips(self.puppet, archives))
        self.assertEqual(list(find_clips(self.puppet, [])), [])

    def test_no_module_brings_unused_libraries_into_the_executable(self) -> None:
        """PyInstaller mete todo lo que se importe, y lo que eso importe a su vez."""
        unwanted = {"asyncio", "concurrent", "http", "multiprocessing", "ssl", "urllib", "xml"}
        for path in PACKAGE.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = {alias.name.split(".")[0] for alias in node.names}
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = {(node.module or "").split(".")[0]}
                else:
                    continue
                self.assertEqual(names & unwanted, set(), path.name)

    def test_clips_are_asked_for_by_name(self) -> None:
        def clip(name: str) -> bytes:
            return make_anm(name, [still_track(MOVING_NODES[4])], frames=31)

        package = self._package(self.OWN, {name: clip(name) for name in ("Idle", "Run_F", "Run_L", "Trot")})
        archives = [Archive("media.upak", SCRATCH, "upak", [package])]
        for patterns, expected in (
            (["run_f"], ["Run_F"]), (["RUN*"], ["Run_F", "Run_L"]), (["*"], ["Idle", "Run_F", "Run_L", "Trot"]),
            (["idle", "?rot"], ["Idle", "Trot"]), (["run"], []),
        ):
            with self.subTest(patterns):
                chosen = choose_named(patterns, archives)(self.puppet)
                self.assertEqual([item.name for item in chosen], expected)
        self.assertEqual([clip.seconds for clip in package_clips(package)], [1.0] * 4)

    def test_a_package_without_names_uses_those_of_its_clips(self) -> None:
        data = make_anm("Door_Open", [still_track(MOVING_NODES[4])], frames=1)
        package = self._package(self.OWN, {"x": data, "y": b"ANM\x01 roto"}, named=False)
        # El ilegible se salta, y no estropea a los demás.
        self.assertEqual([clip.name for clip in package_clips(package)], ["Door_Open"])
        self.assertIs(package_clips(package), package_clips(package))

    def test_repeated_names_take_the_one_of_their_package(self) -> None:
        def clips(package: str) -> list:
            return package_clips(self._package(package, {"Idle": make_anm("Idle", [still_track(MOVING_NODES[4])], frames=1)}))

        found = [*clips("media/a/one."), *clips("media/a/two."), *clips("media/b/two.")]
        self.assertEqual(unique_names(found), ["Idle (one)", "Idle (two)", "Idle (two) 2"])
        self.assertEqual(unique_names(found[:1]), ["Idle"])

    def test_the_search_can_be_cancelled(self) -> None:
        cancel = threading.Event()
        cancel.set()
        archives = [Archive("media.upak", SCRATCH, "upak", [self._package(self.OWN, {"clip": self._clip("Head")})])]
        with self.assertRaises(CancelledError):
            list(find_clips(self.puppet, archives, cancel=cancel))


class GlbFilesMixin:
    """Paquetes y carpetas de salida que se borran al acabar cada test."""

    def _segment(self, name: str, members: list[tuple[int, bytes, bytes]], variant: int = 0) -> Entry:
        source = SCRATCH / f"{name.replace('/', '_')}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(make_obp(members, variant=variant))
        return Entry(f"{name}.", 0, source.stat().st_size, source, "upak-segment")

    def _output(self, name: str) -> Path:
        output = SCRATCH / name
        shutil.rmtree(output, ignore_errors=True)
        self.addCleanup(shutil.rmtree, output, ignore_errors=True)
        return output

    def _assert_points(self, got: list, expected: list, places: int = 4) -> None:
        self.assertEqual(len(got), len(expected))
        for point, wanted in zip(got, expected):
            for a, b in zip(point, wanted):
                self.assertAlmostEqual(a, b, places=places)


def pieces_of(*nodes: str, binds: dict[str, tuple[float, ...]] | None = None) -> list[tuple[int, bytes, bytes]]:
    """Un objeto sin nodos: una pieza fija por cada nodo de otro y, si se dan binds, una con huesos."""
    square = {"positions": SQUARE, "indices": SQUARE_INDICES}
    drawn = [BodObject("StaticMeshVisual", MeshName="tool", MeshID=number, RefNode=node) for number, node in enumerate(nodes)]
    meshes = [make_submesh(skinned=False, **square) for _node in nodes]
    if binds:
        drawn.append(BodObject("SkinMeshVisual", MeshName="tool", MeshID=len(nodes)))
        bones = tuple((name, index) for index, name in enumerate(binds))
        meshes.append(make_submesh(skinned=True, bones=bones, binds=binds, **square))
    return [(1, b"tool", make_bod(BodObject("Object3D", Visuals=drawn))), (2, b"tool", make_model(meshes))]


class GlbExportTests(GlbFilesMixin, LanguageMixin, unittest.TestCase):
    def _export(self, name: str, members: list[tuple[int, bytes, bytes]], *, variant: int = 0, index: int = 0, others: tuple[Entry, ...] = ()):
        segment = self._segment(name, members, variant)
        archives = [Archive("media.upak", segment.source, "upak", [segment, *others])]
        result = export_glb(list_obp_members(segment)[index], archives, self._output(f"salida_{name.replace('/', '_')}"))
        return result, read_glb(result.path.read_bytes())

    def test_a_static_model_changes_axes_winding_and_v(self) -> None:
        result, glb = self._export(
            "glb_estatico",
            [(2, b"wall", make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material="Stone")]))],
        )
        document, _binary = glb
        self.assertEqual(result.path.name, "wall.glb")
        self.assertEqual((result.rig, result.joints), (None, 0))
        self.assertNotIn("skins", document)
        primitive = document["meshes"][0]["primitives"][0]
        attributes = primitive["attributes"]
        self.assertEqual(sorted(attributes), ["NORMAL", "POSITION", "TEXCOORD_0"])
        self.assertEqual(glb_accessor(glb, attributes["POSITION"]), [to_gltf(point) for point in SQUARE])
        self.assertEqual(glb_accessor(glb, attributes["NORMAL"]), [to_gltf(vertex_normal(index)) for index in range(4)])
        self.assertEqual(glb_accessor(glb, attributes["TEXCOORD_0"]), [(vertex_uv(index)[0], vertex_uv(index)[1] + 1) for index in range(4)])
        self.assertEqual([item[0] for item in glb_accessor(glb, primitive["indices"])], [0, 2, 1, 0, 3, 2])
        self.assertEqual(document["materials"][primitive["material"]]["name"], "Stone")
        bounds = document["accessors"][attributes["POSITION"]]
        self.assertEqual((bounds["min"], bounds["max"]), ([-1.0, 5.0, -1.0], [1.0, 5.0, 1.0]))

    def test_bones_leave_every_vertex_where_the_model_has_it(self) -> None:
        influences = [
            ((0.5, 0.5, 0.0, 0.0), (0, 1, 0, 0)),
            ((0.2, 0.2, 0.0, 0.0), (1, 0, 0, 0)),
            ((0.25, 0.25, 0.5, 0.0), (1, 1, 0, 0)),
            ((0.0, 0.0, 0.0, 0.0), (1, 0, 0, 0)),
        ]
        poses = {
            "same_pose": rig_binds("Head", "Spine"),
            "one_moved": {**rig_binds("Head", shift=4.0), **rig_binds("Spine")},
            "all_moved": rig_binds("Head", "Spine", shift=40.0),
        }
        for label, binds in poses.items():
            for variant in (0, 1):
                with self.subTest(label, variant=variant):
                    result, glb = self._export(
                        f"glb_huesos_{label}_{variant}",
                        [(2, b"body", skinned_model(binds, influences=influences)), (1, b"body", make_bod(rig_object(RIG_NODES, "body")))],
                        variant=variant,
                    )
                    document, _binary = glb
                    self.assertEqual(result.rig.name, "body")
                    self._assert_points(glb_points(glb, "body_00"), [to_gltf(point) for point in SQUARE])
                    attributes = document["meshes"][0]["primitives"][0]["attributes"]
                    weights = glb_accessor(glb, attributes["WEIGHTS_0"])
                    self._assert_points(weights, [(0.5, 0.5, 0, 0), (0.5, 0.5, 0, 0), (0.5, 0.5, 0, 0), (1, 0, 0, 0)], 6)
                    # Todo el esqueleto va en la lista, también lo que no mueve vértices.
                    self.assertEqual(len(document["skins"][0]["joints"]), result.joints)
                    names = [document["nodes"][joint]["name"] for joint in document["skins"][0]["joints"]]
                    joints = glb_accessor(glb, attributes["JOINTS_0"])
                    self.assertEqual([names[joint] for joint in joints[0][:2]], ["Head", "Spine"])
                    self.assertEqual(names[joints[3][0]], "Spine")

    def test_the_skeleton_can_come_from_a_shared_character_package(self) -> None:
        shared = self._segment("media/characters/hero_common", [(1, b"hero_base", make_bod(rig_object(RIG_NODES)))])
        elsewhere = self._segment("media/world/props", [(1, b"aaa", make_bod(rig_object(RIG_NODES)))])
        result, glb = self._export(
            "media/items/armor", [(2, b"helmet", skinned_model(rig_binds("Head")))], others=(elsewhere, shared)
        )
        self.assertEqual((result.rig.name, result.rig.package), ("hero_base", "media/characters/hero_common."))
        self._assert_points(glb_points(glb, "helmet_00"), [to_gltf(point) for point in SQUARE])

    def test_the_scale_reaches_the_vertices_and_the_bones(self) -> None:
        members = [
            (2, b"body", make_model([
                make_submesh(
                    skinned=True, positions=SQUARE, indices=SQUARE_INDICES,
                    bones=(("Head", 0), ("Spine", 1)), binds=rig_binds("Head", "Spine"),
                    influences=[((0.5, 0.5, 0.0, 0.0), (0, 1, 0, 0))] * 4,
                ),
                make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES),
            ])),
            (1, b"body", make_bod(BodObject(
                "Object3D",
                Skeleton=rig_object(RIG_NODES).properties["Skeleton"],
                Visuals=[
                    BodObject("SkinMeshVisual", MeshName="body", MeshID=0),
                    BodObject("StaticMeshVisual", MeshName="body", MeshID=1, RefNode="Camera"),
                ],
            ))),
        ]
        segment = self._segment("glb_escala", members)
        entry = list_obp_members(segment)[1]
        glb = read_glb(export_glb(entry, [], self._output("salida_glb_escala"), scale=0.25).path.read_bytes())
        self._assert_points(glb_points(glb, "body_00"), [to_gltf(tuple(0.25 * value for value in point)) for point in SQUARE])
        expected = [to_gltf((0.25 * x, 0.25 * (y - 100.0), 0.25 * z)) for x, y, z in SQUARE]
        self._assert_points(glb_points(glb, "Camera"), expected)
        head = glb_worlds(glb[0])["Head"]
        wanted = to_gltf(tuple(0.25 * value for value in transform_point(node_transforms(RIG_NODES)["Head"], (0.0, 0.0, 0.0))))
        self._assert_points([transform_point(head, (0.0, 0.0, 0.0))], [wanted])

    def test_a_model_whose_skeleton_is_nowhere_keeps_its_bones(self) -> None:
        result, glb = self._export("glb_sin_esqueleto", [(2, b"body", skinned_model(rig_binds("Head", "Spine")))])
        self.assertIsNone(result.rig)
        self.assertEqual(result.joints, 2)
        self._assert_points(glb_points(glb, "body_00"), [to_gltf(point) for point in SQUARE])

    def test_an_object_hangs_each_static_piece_from_its_node(self) -> None:
        result, glb = self._export(
            "glb_objeto",
            [
                (1, b"statue", make_bod(sample_object())),
                (2, b"statue", make_model([
                    make_submesh(skinned=False, positions=[(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)], indices=[0, 1, 2], material="Stone"),
                    make_submesh(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, bones=(("Arm", 1),), binds={"Arm": bind_of(IDENTITY)}),
                ])),
            ],
        )
        document, _binary = glb
        self.assertEqual(result.scene.missing, ["elsewhere #0"])
        names = [node["name"] for node in document["nodes"] if "mesh" in node]
        self.assertEqual(sorted(names), ["statue_00", "statue_01"])
        self._assert_points(glb_points(glb, "statue_01"), [to_gltf(point) for point in SQUARE])
        # Arm es también un hueso, y el .2 lo tiene en el origen: la pieza va con él.
        arm = next(node for node in document["nodes"] if node["name"] == "Arm")
        self.assertEqual([document["nodes"][child]["name"] for child in arm["children"]], ["statue_00"])
        self._assert_points(glb_points(glb, "statue_00"), [to_gltf(point) for point in ((1, 0, 0), (0, 1, 0), (0, 0, 1))])

    def test_a_static_object_puts_the_mesh_in_the_node_itself(self) -> None:
        _result, glb = self._export(
            "glb_objeto_estatico",
            [
                (1, b"statue", make_bod(BodObject(
                    "Object3D",
                    Skeleton=sample_object().properties["Skeleton"],
                    Visuals=[
                        BodObject("StaticMeshVisual", MeshName="statue", MeshID=0, RefNode="Arm"),
                        BodObject("StaticMeshVisual", MeshName="statue", MeshID=1, RefNode="Arm"),
                    ],
                ))),
                (2, b"statue", make_model([
                    make_submesh(skinned=False, positions=[(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)], indices=[0, 1, 2]),
                    make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES),
                ])),
            ],
        )
        expected = [(10.0, 1.0, 5.0), (9.0, 0.0, 5.0), (10.0, 0.0, 6.0)]
        self._assert_points(glb_points(glb, "Arm"), [to_gltf(point) for point in expected])
        self._assert_points(glb_points(glb, "statue_01"), [to_gltf((10.0 - y, x, 5.0 + z)) for x, y, z in SQUARE])

    def test_a_blade_hangs_from_a_bone_of_who_carries_it(self) -> None:
        hero = self._segment("media/characters/hero", [(1, b"hero", make_bod(rig_object(RIG_NODES)))])
        members = pieces_of("Hat", binds=rig_binds("Head", shift=50.0))
        result, glb = self._export("media/items/weapons", members, others=(hero,))
        document, _binary = glb
        self.assertEqual((result.rig.name, result.joints, result.loose_parts), ("hero", 2, 0))
        # El mango está modelado lejos de la mano, y la hoja sigue en su punta.
        self._assert_points(glb_points(glb, "tool_01"), [to_gltf(point) for point in SQUARE])
        moved = [transform_point(node_transforms(RIG_NODES)["Hat"], point) for point in SQUARE]
        self._assert_points(glb_points(glb, "tool_00"), [to_gltf((x + 50.0, y, z)) for x, y, z in moved])
        joints = [document["nodes"][joint] for joint in document["skins"][0]["joints"]]
        self.assertEqual([joint["name"] for joint in joints], ["Head", "Hat"])
        self.assertEqual([document["nodes"][child]["name"] for child in joints[1]["children"]], ["tool_00"])

    def test_an_enemy_made_of_pieces_comes_out_assembled(self) -> None:
        hero = self._segment("media/characters/hero_common", [(1, b"hero", make_bod(rig_object(RIG_NODES)))])
        nodes = ("Head", "Spine", "Camera")
        result, glb = self._export("media/characters/golem", pieces_of(*nodes), others=(hero,))
        document, _binary = glb
        self.assertEqual((result.rig.name, result.joints, result.loose_parts), ("hero", 3, 0))
        # Ninguna malla usa el esqueleto, pero sin él Blender no haría un armazón.
        self.assertFalse(any("skin" in node for node in document["nodes"]))
        skin, = document["skins"]
        self.assertEqual({document["nodes"][joint]["name"] for joint in skin["joints"]}, set(nodes))
        # El visor las pone en el mismo sitio.
        segment = self._segment("media/characters/golem", pieces_of(*nodes))
        entry = list_obp_members(segment)[0]
        scene = load_scene(entry)
        self.assertEqual(scene.hooks, set(nodes))
        self.assertTrue(all(part.transform is None for part in scene.parts))
        place_parts(scene, entry, [Archive("media.upak", segment.source, "upak", [segment, hero])])
        for number, node in enumerate(nodes):
            with self.subTest(node):
                expected = [transform_point(node_transforms(RIG_NODES)[node], point) for point in SQUARE]
                self._assert_points(glb_points(glb, f"tool_{number:02d}"), [to_gltf(point) for point in expected])
                part = scene.parts[number]
                matrix = tuple(tuple(part.transform[4 * column + row] for column in range(4)) for row in range(4))
                self._assert_points([transform_point(matrix, point) for point in SQUARE], expected)
                self.assertAlmostEqual(part.bounds[0], min(x for x, _y, _z in expected), places=4)

    def test_a_piece_whose_node_is_nowhere_is_told(self) -> None:
        segment = self._segment("media/characters/lost", pieces_of("Nobody", "Node Motion"))
        archives = [Archive("media.upak", segment.source, "upak", [segment])]
        log: list[str] = []
        batch = export_glbs(list_obp_members(segment)[:1], archives, self._output("salida_glb_perdida"), log=log.append)
        glb = read_glb(batch.written[0].read_bytes())
        # Node Motion está en casi todos los esqueletos: colgar de él no es estar perdida.
        self.assertIn("tool.o3d has 1 parts whose node is in no skeleton: they come out at the origin", log)
        for name in ("tool_00", "tool_01"):
            self._assert_points(glb_points(glb, name), [to_gltf(point) for point in SQUARE])
        self.assertNotIn("skins", glb[0])

    def test_what_gltf_forbids_is_corrected(self) -> None:
        data = bytearray(make_model([
            make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES),
            make_submesh(skinned=False, positions=SQUARE, indices=[]),
        ]))
        geometry = struct.unpack_from("<I", data, 0)[0]
        first = geometry + 8 + 2 * len(SQUARE_INDICES)
        struct.pack_into("<f", data, first, float("nan"))
        struct.pack_into("<3f", data, first + 12 * 4, 0.0, 0.0, 0.0)
        struct.pack_into("<3f", data, first + 12 * 4 + 48, 0.0, 3.0, 4.0)
        _result, glb = self._export("glb_raro", [(2, b"odd", bytes(data))])
        document, _binary = glb
        # Una submalla sin triángulos no puede ser una malla de glTF.
        self.assertEqual(len(document["meshes"]), 1)
        attributes = document["meshes"][0]["primitives"][0]["attributes"]
        self.assertEqual(glb_accessor(glb, attributes["POSITION"])[0], (0.0, 5.0, -1.0))
        for x, y, z in glb_accessor(glb, attributes["NORMAL"]):
            self.assertAlmostEqual(math.sqrt(x * x + y * y + z * z), 1.0, places=6)

    def test_more_than_255_joints_use_two_bytes(self) -> None:
        nodes = [Node("Root", -1, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))]
        nodes += [Node(f"B{index}", 0, (float(index), 0.0, 0.0), (0.0, 0.0, 0.0)) for index in range(300)]
        worlds = node_transforms(nodes)
        submeshes = []
        for start in (0, 150):
            names = [f"B{index}" for index in range(start, start + 150)]
            submeshes.append(make_submesh(
                skinned=True, positions=SQUARE, indices=SQUARE_INDICES,
                bones=tuple((name, start + index) for index, name in enumerate(names)),
                binds={name: bind_of(worlds[name]) for name in names},
                influences=[((1.0, 0.0, 0.0, 0.0), (149, 0, 0, 0))] * 4,
            ))
        _result, glb = self._export("glb_muchos", [(2, b"many", make_model(submeshes)), (1, b"many", make_bod(rig_object(nodes)))])
        document, _binary = glb
        self.assertEqual(len(document["skins"]), 1)
        kinds = [document["accessors"][mesh["primitives"][0]["attributes"]["JOINTS_0"]]["componentType"] for mesh in document["meshes"]]
        self.assertEqual(kinds, [5121, 5123])
        self._assert_points(glb_points(glb, "many_01"), [to_gltf(point) for point in SQUARE])

    def _image(self, glb: tuple[dict, bytes], texture: dict) -> tuple[int, int, int, bytes]:
        """Ancho, alto, tipo de color y filas de la imagen de una textura."""
        document, binary = glb
        image = document["images"][document["textures"][texture["index"]]["source"]]
        self.assertEqual(image["mimeType"], "image/png")
        view = document["bufferViews"][image["bufferView"]]
        self.assertNotIn("target", view)
        return png_contents(binary[view["byteOffset"] : view["byteOffset"] + view["byteLength"]])

    def _textured(self, name: str, materials: dict[str, BodObject], textures: dict[str, bytes], **options: object):
        """Exporta un cuadrado por material, con esas texturas en su paquete."""
        model = make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material=item) for item in materials])
        members = [(2, b"square", model)]
        members += [(5, key.encode(), make_bod(item)) for key, item in materials.items()]
        members += [(6, key.encode(), item) for key, item in textures.items()]
        segment = self._segment(name, members)
        result = export_glb(list_obp_members(segment)[0], [], self._output(f"salida_{name}"), **options)
        glb = read_glb(result.path.read_bytes())
        return result, glb, {item["name"]: item for item in glb[0]["materials"]}

    @staticmethod
    def _material(shader: str, colour: str, normal: str | None = None, **flags: int) -> BodObject:
        parameters = {"DiffuseMap1": BodObject("TextureParameter", Value=colour)}
        if normal:
            parameters["NormalMap1"] = BodObject("TextureParameter", Value=normal)
        return BodObject("Material", ShaderName=shader, **flags, Parameters=BodMap(parameters))

    def test_materials_carry_their_textures_inside(self) -> None:
        # Un hueco de media fila en el alfa: en el pelo recorta; en la pared, no.
        holed = make_dds_file(bc3_block(255, 0, [1] * 8 + [0] * 8, RED565, RED565, [0] * 16), fourcc=b"DXT5")
        flat = make_dds_file(solid_bc1(0x841F, 1))
        result, glb, materials = self._textured(
            "glb_texturas",
            {
                "Hair": self._material("d2_character", "Holed", "Flat"),
                "Wall": self._material("diffspec_norm", "holed", "flat", CullMode=1),
                "Wing": self._material("d2_character_2sided", "Holed"),
                "Cloth": self._material("diffspec_norm", "Holed", CullMode=0),
                "Lost": self._material("diffspec_norm", "nowhere", "nowhere_norm"),
            },
            {"Holed": holed, "Flat": flat},
        )
        self.assertEqual((result.materials, result.textured), (5, 4))
        hair, wall, wing, cloth, lost = (materials[name] for name in ("Hair", "Wall", "Wing", "Cloth", "Lost"))
        self.assertEqual((hair["alphaMode"], hair["alphaCutoff"]), ("MASK", 0.5))
        self.assertNotIn("alphaMode", wall)
        self.assertEqual([item.get("doubleSided", False) for item in (hair, wall, wing, cloth, lost)], [False, False, True, True, False])
        width, height, colour_type, rows = self._image(glb, hair["pbrMetallicRoughness"]["baseColorTexture"])
        self.assertEqual((width, height, colour_type), (4, 4, 6))
        self.assertEqual((rows[1:5], rows[-4:]), (b"\xff\x00\x00\x00", b"\xff\x00\x00\xff"))
        _width, _height, colour_type, rows = self._image(glb, wall["pbrMetallicRoughness"]["baseColorTexture"])
        self.assertEqual((colour_type, rows[1:4]), (2, b"\xff\x00\x00"))
        # Cada imagen va una sola vez por uso: con hueco, opaca y de normales.
        self.assertEqual(len(glb[0]["images"]), 3)
        self.assertEqual(hair["normalTexture"], wall["normalTexture"])
        self.assertEqual(wing["pbrMetallicRoughness"]["baseColorTexture"], hair["pbrMetallicRoughness"]["baseColorTexture"])
        self.assertNotIn("baseColorTexture", lost["pbrMetallicRoughness"])
        self.assertNotIn("normalTexture", lost)

    def test_a_mask_without_holes_stays_opaque(self) -> None:
        full = make_dds_file(bc3_block(255, 255, [0] * 16, RED565, RED565, [0] * 16), fourcc=b"DXT5")
        _result, glb, materials = self._textured("glb_sin_huecos", {"Skin": self._material("d2_character", "Full")}, {"Full": full})
        self.assertNotIn("alphaMode", materials["Skin"])
        self.assertEqual(self._image(glb, materials["Skin"]["pbrMetallicRoughness"]["baseColorTexture"])[2], 2)

    def test_an_unreadable_texture_does_not_stop_the_export(self) -> None:
        result, glb, materials = self._textured(
            "glb_textura_rota", {"Skin": self._material("d2_character", "Bad", "Bad")}, {"Bad": b"DDS nada"}
        )
        self.assertEqual((result.materials, result.textured), (1, 0))
        self.assertNotIn("images", glb[0])
        self.assertNotIn("normalTexture", materials["Skin"])

    def test_large_textures_are_reduced(self) -> None:
        texture = make_dds_file(solid_bc1(0x07E0, 4) + solid_bc1(RED565, 1), width=8, height=8, mipmaps=2)
        for side, expected in ((8, 8), (4, 4)):
            with self.subTest(side=side):
                _result, glb, materials = self._textured(
                    f"glb_lado_{side}", {"Skin": self._material("diff", "Big")}, {"Big": texture}, max_side=side
                )
                self.assertEqual(self._image(glb, materials["Skin"]["pbrMetallicRoughness"]["baseColorTexture"])[0], expected)

    def test_the_progress_grows_with_the_pixels_of_the_textures(self) -> None:
        seen: list[float] = []
        self._textured(
            "glb_progreso",
            {"A": self._material("diff", "Big", "Small"), "B": self._material("diff", "Big", "Bad")},
            {
                "Big": make_dds_file(solid_bc1(RED565, 9), width=12, height=12),
                "Small": make_dds_file(solid_bc1(RED565, 1)),
                "Bad": b"DDS nada",
            },
            progress=seen.append,
        )
        # Primero la lectura; luego 144 píxeles de 160, el resto y la ilegible, que no cuenta.
        self.assertEqual(len(seen), 4)
        for got, expected in zip(seen, (0.05, 0.05 + 0.95 * 0.9, 1.0, 1.0)):
            self.assertAlmostEqual(got, expected)

    def test_a_batch_goes_on_after_a_failure_and_never_steps_on_itself(self) -> None:
        good = make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)] * 2)
        lonely = BodObject("Object3D", Visuals=[BodObject("StaticMeshVisual", MeshName="elsewhere", MeshID=0)])
        # El objeto deja fuera la segunda submalla de su modelo: no son lo mismo.
        statue = BodObject("Object3D", Visuals=[BodObject("StaticMeshVisual", MeshName="wall", MeshID=0)])
        segment = self._segment("glb_tanda", [(1, b"wall", make_bod(statue)), (1, b"lonely", make_bod(lonely)), (2, b"wall", good)])
        entries = list_obp_members(segment)
        for policy, again in (("rename", 2), ("overwrite", 2), ("skip", 0)):
            with self.subTest(policy=policy):
                output = self._output(f"salida_glb_tanda_{policy}")
                log: list[str] = []
                steps: list[tuple[int, float]] = []
                batch = export_glbs(
                    entries, [], output, policy=policy, log=log.append,
                    progress=lambda position, fraction: steps.append((position, fraction)),
                )
                # wall.o3d y wall.2 dan el mismo nombre: el segundo no pisa al primero.
                self.assertEqual([path.name for path in batch.written], ["wall.glb", "wall_1.glb"])
                self.assertEqual([entry.name for entry, _error in batch.failed], [entries[1].name])
                self.assertTrue(any("lonely.o3d was not exported" in line for line in log))
                self.assertEqual(steps, sorted(steps))
                self.assertEqual(steps[-1], (2, 1.0))
                self.assertEqual(len(export_glbs(entries, [], output, policy=policy).written), again)

    def test_a_model_that_its_object_draws_whole_is_not_repeated(self) -> None:
        square = make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)
        empty = make_submesh(skinned=False, positions=[], indices=[])
        # La submalla 1 es el nivel de detalle de la 0, y la 2 está vacía.
        statue = BodObject("Object3D", Visuals=[
            BodObject("StaticMeshVisual", MeshName="Wall", MeshID=0, LODMeshID=[0, 1]),
            BodObject("StaticMeshVisual", MeshName="other", MeshID=0),
        ])
        segment = self._segment("glb_entero", [
            (1, b"wall", make_bod(statue)), (2, b"wall", make_model([square, square, empty])), (2, b"other", make_model([square])),
        ])
        members = list_obp_members(segment)
        log: list[str] = []
        steps: list[tuple[int, float]] = []
        batch = export_glbs(
            members, [], self._output("salida_glb_entero"), log=log.append,
            progress=lambda position, fraction: steps.append((position, fraction)),
        )
        # other.2 también sale en el objeto, pero con otro nombre: se exporta aparte.
        self.assertEqual([path.name for path in batch.written], ["wall.glb", "other.glb"])
        self.assertTrue(any(line.startswith("wall.2 is not exported again") for line in log))
        self.assertIn((1, 1.0), steps)
        # Pedido él solo, sale como siempre.
        alone = export_glbs(members[1:2], [], self._output("salida_glb_entero_solo"))
        self.assertEqual([path.name for path in alone.written], ["wall.glb"])

    def test_a_batch_stops_when_it_is_cancelled(self) -> None:
        segment = self._segment("glb_cancelado", [(2, b"wall", make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)]))])
        output = self._output("salida_glb_cancelado")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(CancelledError):
            export_glbs(list_obp_members(segment), [], output, cancel=cancel)
        self.assertFalse(output.exists())

    def test_the_normal_map_points_up_and_recovers_its_blue(self) -> None:
        def turned(*pixels: tuple[int, int, int]) -> list[tuple[int, ...]]:
            image = dds.DecodedImage(len(pixels), 1, bytes(value for pixel in pixels for value in pixel), b"\x00" * len(pixels), 0, 1, None)
            result = gltf_normal_map(image)
            self.assertIsNone(result.alpha)
            return [tuple(result.rgb[start : start + 3]) for start in range(0, len(result.rgb), 3)]

        # Liso, con su azul y con el gris de Z2_FlatGray.
        self.assertEqual(turned((128, 128, 255), (128, 128, 118)), [(128, 127, 255)] * 2)
        # Hacia abajo en el juego es hacia arriba en glTF, y el rojo no cambia.
        (red, green, blue), = turned((204, 230, 0))
        self.assertEqual((red, green), (204, 25))
        length = math.sqrt(sum((value / 127.5 - 1) ** 2 for value in (red, green, blue)))
        self.assertAlmostEqual(length, 1.0, places=2)
        # Lo que no cabe en una normal unitaria se queda sin componente hacia fuera.
        self.assertEqual(turned((255, 255, 255)), [(255, 0, 128)])

    def test_it_follows_the_policy_for_duplicates_and_leaves_no_partial_file(self) -> None:
        segment = self._segment("glb_repetido", [(2, b"wall", make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)]))])
        entry = list_obp_members(segment)[0]
        output = self._output("salida_glb_repetido")
        first = export_glb(entry, [], output).path
        self.assertEqual(export_glb(entry, [], output).path.name, "wall_1.glb")
        self.assertEqual(export_glb(entry, [], output, policy="overwrite").path, first)
        self.assertIsNone(export_glb(entry, [], output, policy="skip"))
        with mock.patch("darkstractor.export_glb.os.replace", side_effect=OSError), self.assertRaises(OSError):
            export_glb(entry, [], output)
        self.assertEqual(sorted(path.name for path in first.parent.iterdir()), ["wall.glb", "wall_1.glb"])


class SceneSkeletonTests(GlbFilesMixin, LanguageMixin, unittest.TestCase):
    """Qué huesos enseña el visor de cada escena, de quién cuelgan y dónde están."""

    def _skeleton(self, name: str, members: list[tuple[int, bytes, bytes]], *others: Entry) -> tuple[Scene, SceneSkeleton]:
        segment = self._segment(name, members)
        archives = [Archive("media.upak", segment.source, "upak", [segment, *others])]
        entry = list_obp_members(segment)[0]
        scene = load_scene(entry)
        place_parts(scene, entry, archives)
        return scene, scene_skeleton(scene, entry, archives)

    def _assert_shown(self, skeleton: SceneSkeleton, parents: dict[str, str | None], used: set[str], shown: set[str]) -> None:
        joints = skeleton.joints
        self.assertEqual({joint.name: joints[joint.parent].name if joint.parent >= 0 else None for joint in joints}, parents)
        self.assertEqual({joints[position].name for position in skeleton.used}, used)
        self.assertEqual({joints[position].name for position in skeleton.shown}, shown)

    def _places(self, skeleton: SceneSkeleton) -> dict[str, tuple[float, float, float]]:
        return {joint.name: skeleton.origin(position) for position, joint in enumerate(skeleton.joints)}

    def test_a_model_shows_its_bones_and_those_above_them(self) -> None:
        _scene, skeleton = self._skeleton(
            "huesos_modelo", [(2, b"body", skinned_model(rig_binds("Head"))), (1, b"rig", make_bod(rig_object(RIG_NODES)))]
        )
        # El sombrero está en el esqueleto, pero el modelo no lo usa. La cámara, ni eso.
        chain = {"Root": None, "Spine": "Root", "Head": "Spine", "Hat": "Head"}
        self._assert_shown(skeleton, chain, {"Head"}, {"Root", "Spine", "Head"})
        worlds = node_transforms(RIG_NODES)
        for name, place in self._places(skeleton).items():
            self._assert_points([place], [transform_point(worlds[name], (0.0, 0.0, 0.0))])

    def test_a_piece_on_another_branch_brings_its_node(self) -> None:
        drawn = BodObject(
            "Object3D",
            Skeleton=rig_object(RIG_NODES).properties["Skeleton"],
            Visuals=[
                BodObject("SkinMeshVisual", MeshName="body", MeshID=0),
                BodObject("StaticMeshVisual", MeshName="body", MeshID=1, RefNode="Camera"),
            ],
        )
        square = {"positions": SQUARE, "indices": SQUARE_INDICES}
        meshes = [
            make_submesh(skinned=True, bones=(("Spine", 0),), binds=rig_binds("Spine"), **square),
            make_submesh(skinned=False, **square),
        ]
        scene, skeleton = self._skeleton("huesos_otra_rama", [(1, b"body", make_bod(drawn)), (2, b"body", make_model(meshes))])
        # La cámara es del propio objeto: `hooks` no la nombra y aun así tiene que salir.
        self.assertEqual(scene.hooks, frozenset())
        parents = {"Camera": None, "Root": None, "Spine": "Root", "Head": "Spine", "Hat": "Head"}
        self._assert_shown(skeleton, parents, {"Camera", "Spine"}, {"Camera", "Root", "Spine"})

    def test_an_object_without_bones_shows_the_nodes_of_its_pieces(self) -> None:
        drawn = BodObject(
            "Object3D",
            Skeleton=sample_object().properties["Skeleton"],
            Visuals=[BodObject("StaticMeshVisual", MeshName="door", MeshID=0, RefNode="Arm")],
        )
        door = make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)])
        _scene, skeleton = self._skeleton("huesos_puerta", [(1, b"door", make_bod(drawn)), (2, b"door", door)])
        # La raíz no coloca nada, pero sin ella no se vería de quién cuelga la hoja.
        self._assert_shown(skeleton, {"Root": None, "Arm": "Root"}, {"Arm"}, {"Root", "Arm"})
        self._assert_points([self._places(skeleton)["Arm"]], [(10.0, 0.0, 5.0)])

    def test_pieces_that_hang_from_another_skeleton_show_that_one(self) -> None:
        hero = self._segment("media/characters/hero", [(1, b"hero", make_bod(rig_object(RIG_NODES)))])
        scene, skeleton = self._skeleton("media/characters/golem", pieces_of("Head", "Camera"), hero)
        parents = {"Camera": None, "Root": None, "Spine": "Root", "Head": "Spine", "Hat": "Head"}
        self._assert_shown(skeleton, parents, {"Head", "Camera"}, {"Camera", "Root", "Spine", "Head"})
        # Cada pieza está donde su nodo: los huesos caen sobre el modelo.
        places = self._places(skeleton)
        for part in scene.parts:
            self._assert_points([part.transform[12:15]], [places[part.node]])

    def test_a_weapon_shows_its_bones_where_it_is_modelled(self) -> None:
        hero = self._segment("media/characters/hero", [(1, b"hero", make_bod(rig_object(RIG_NODES)))])
        members = pieces_of("Hat", binds=rig_binds("Head", shift=50.0))
        _scene, skeleton = self._skeleton("media/items/weapons", members, hero)
        self._assert_shown(skeleton, {"Head": None, "Hat": "Head"}, {"Head", "Hat"}, {"Head", "Hat"})
        x, y, z = transform_point(node_transforms(RIG_NODES)["Head"], (0.0, 0.0, 0.0))
        self._assert_points([self._places(skeleton)["Head"]], [(x + 50.0, y, z)])

    def test_there_may_be_nothing_to_show(self) -> None:
        _scene, skeleton = self._skeleton("huesos_perdidos", pieces_of("Nobody"))
        self._assert_shown(skeleton, {}, set(), set())


def pose_glb(glb: tuple[dict, bytes], clip: str, seconds: float) -> tuple[dict, bytes]:
    """El mismo GLB con sus nodos como los deja un clip en ese instante, según glTF."""
    document, binary = glb
    posed = copy.deepcopy(document)
    animation = next(item for item in document["animations"] if item["name"] == clip)
    for channel in animation["channels"]:
        sampler = animation["samplers"][channel["sampler"]]
        times = [item[0] for item in glb_accessor(glb, sampler["input"])]
        values = glb_accessor(glb, sampler["output"])
        assert len(times) == len(values) and times == sorted(set(times))
        after = next((position for position, time_ in enumerate(times) if time_ > seconds), None)
        if after is None:
            value = values[-1]
        elif after == 0:
            value = values[0]
        else:
            first, second = values[after - 1], values[after]
            near = (seconds - times[after - 1]) / (times[after] - times[after - 1])
            if channel["target"]["path"] == "rotation":
                cosine = sum(a * b for a, b in zip(first, second))
                angle = math.acos(min(1.0, abs(cosine)))
                if angle > 1e-6:
                    left, right = math.sin((1 - near) * angle) / math.sin(angle), math.sin(near * angle) / math.sin(angle)
                    value = [a * left + b * math.copysign(right, cosine) for a, b in zip(first, second)]
                else:
                    value = first
            else:
                value = [a * (1 - near) + b * near for a, b in zip(first, second)]
        posed["nodes"][channel["target"]["node"]][channel["target"]["path"]] = list(value)
    return posed, binary


class GlbAnimationTests(GlbFilesMixin, LanguageMixin, unittest.TestCase):
    INFLUENCES = [((0.5, 0.5, 0.0, 0.0), (0, 1, 0, 0))] * 4

    def _animate(self, clips: dict[str, bytes], *, binds: dict | None = None, scale: float = 1.0, members=None, index: int = 0):
        name = f"glb_{self.id().rsplit('.', 1)[-1]}_{next(self.numbers)}"
        binds = binds or rig_binds("Head", "Spine")
        members = members or [
            (2, b"body", skinned_model(binds, influences=self.INFLUENCES)),
            (1, b"body", make_bod(rig_object(MOVING_NODES, "body"))),
        ]
        segment = self._segment(name, [*members, *((8, clip.encode(), data) for clip, data in clips.items())])
        archives = [Archive("media.upak", segment.source, "upak", [segment])]
        result = export_glb(
            list_obp_members(segment)[index], archives, self._output(f"salida_{name}"),
            scale=scale, clips=choose_named(["*"], archives),
        )
        return result, read_glb(result.path.read_bytes())

    def setUp(self) -> None:
        super().setUp()
        self.numbers = itertools.count()

    def _posed(self, **changes: tuple) -> dict[str, tuple]:
        """Las matrices del esqueleto con esos nodos en otra posición y otro giro."""
        nodes = []
        for node in MOVING_NODES:
            position, rotation = changes.get(node.name, (None, None))
            nodes.append(replace(node, position=position or node.position, rotation=rotation or node.rotation))
        return node_transforms(nodes)

    def _assert_pose(self, glb, worlds: dict[str, tuple], binds: dict, places: int = 1) -> None:
        """Cada vértice, a medias entre la cabeza y la espalda, donde lo pone el juego."""
        expected = []
        for point in SQUARE:
            moved = []
            for bone in ("Head", "Spine"):
                values = binds[bone]
                inverse = tuple(tuple(values[4 * column + row] for column in range(4)) for row in range(4))
                moved.append(transform_point(multiply(worlds[bone], inverse), point))
            expected.append(to_gltf(tuple((a + b) / 2 for a, b in zip(*moved))))
        self._assert_points(glb_points(glb, "body_00"), expected, places)

    def test_a_clip_poses_every_vertex_as_the_game_does(self) -> None:
        clip = make_anm("Bow", [
            still_track(MOVING_NODES[2]),
            AnmKeys("Spine", {0: turn_about(2, 0.0), 30: turn_about(2, 120.0)}, {0: MOVING_NODES[3].position}),
            AnmKeys("Head", {0: turn_about(0, 0.0)}, {0: (0.0, 1.0, 12.0), 15: (0.0, 1.0, 22.0), 30: (0.0, 1.0, 22.0)}),
        ], frames=31)
        poses = {
            "same_pose": rig_binds("Head", "Spine"),
            "one_moved": {**rig_binds("Head", shift=4.0), **rig_binds("Spine")},
            "all_moved": rig_binds("Head", "Spine", shift=40.0),
        }
        for label, binds in poses.items():
            result, glb = self._animate({"bow": clip}, binds=binds)
            with self.subTest(label):
                self.assertEqual((result.clips, result.loose_tracks), (1, 0))
                # En reposo sigue donde estaba, y lleva los nodos de los que cuelga.
                self._assert_points(glb_points(glb, "body_00"), [to_gltf(point) for point in SQUARE])
                self.assertIn("Root", glb_worlds(glb[0]))
                self.assertEqual("Hat" in glb_worlds(glb[0]), label != "all_moved")
            for seconds, turn, height in ((0.0, 0.0, 12.0), (0.25, 30.0, 17.0), (0.75, 90.0, 22.0), (1.0, 120.0, 22.0)):
                with self.subTest(label, seconds=seconds):
                    worlds = self._posed(Spine=(None, (0.0, 0.0, turn)), Head=((0.0, 1.0, height), (0.0, 0.0, 0.0)))
                    self._assert_pose(pose_glb(glb, "Bow", seconds), worlds, binds)

    def test_what_a_clip_leaves_out_takes_the_pose_of_the_object(self) -> None:
        binds = {**rig_binds("Head", shift=40.0), **rig_binds("Spine", shift=15.0)}
        clips = {
            "nod": make_anm("Nod", [AnmKeys("Head", {0: turn_about(0, 50.0)}, {0: (0.0, 1.0, 12.0)}, {0: (2.0, 2.0, 2.0)})], frames=1),
            "turn": make_anm("Turn", [AnmKeys("Spine", {0: turn_about(1, 50.0)}, {0: (0.0, 0.0, 10.0)})], frames=1),
        }
        turned = self._posed(Spine=(None, (0.0, 50.0, 0.0)))
        # La cabeza está modelada en otro sitio, así que también en un clip que no la nombra.
        _result, glb = self._animate({"turn": clips["turn"]}, binds=binds)
        self._assert_pose(pose_glb(glb, "Turn", 0.0), turned, binds)
        _result, glb = self._animate(clips, binds=binds)
        self._assert_pose(pose_glb(glb, "Turn", 0.0), turned, binds)
        # Los dos clips llevan los mismos canales: al cambiar de uno a otro no queda nada del anterior.
        channels = [
            sorted((channel["target"]["node"], channel["target"]["path"]) for channel in animation["channels"])
            for animation in glb[0]["animations"]
        ]
        self.assertEqual(channels[0], channels[1])
        self.assertEqual(sum(path == "scale" for _node, path in channels[0]), 1)

    def test_the_motion_of_the_character_is_kept_apart(self) -> None:
        clip = make_anm("Run", [
            still_track(MOVING_NODES[4]), AnmKeys("Node Motion", place={0: (0.0, 0.0, 0.0), 30: (10.0, 300.0, 5.0)}),
        ], frames=31)
        _result, glb = self._animate({"run": clip}, scale=0.5)
        names = [glb[0]["nodes"][joint]["name"] for joint in glb[0]["skins"][0]["joints"]]
        self.assertIn("Node Motion", names)
        half = glb_worlds(pose_glb(glb, "Run", 0.5)[0])
        self._assert_points([transform_point(half["Node Motion"], (0.0, 0.0, 0.0))], [to_gltf((2.5, 75.0, 1.25))], 2)
        # El cuerpo se queda en el sitio, y sin clips ese nodo no sale.
        self._assert_points([transform_point(half["Root"], (0.0, 0.0, 0.0))], [to_gltf((0.0, 0.0, 15.0))])
        self.assertNotIn("Node Motion", glb_worlds(self._animate({})[1][0]))

    def test_a_clip_lasts_what_it_says(self) -> None:
        clips = {
            "late": make_anm("Late", [AnmKeys("Head", {0: turn_about(2, 0.0), 40: turn_about(2, 80.0)}, {0: (0.0, 1.0, 12.0), 40: (0.0, 1.0, 12.0)})], frames=31),
            "still": make_anm("Still", [still_track(MOVING_NODES[4])], frames=16),
        }
        _result, glb = self._animate(clips)
        document = glb[0]
        for animation, seconds in zip(document["animations"], (1.0, 0.5)):
            inputs = [document["accessors"][sampler["input"]] for sampler in animation["samplers"]]
            self.assertAlmostEqual(max(item["max"][0] for item in inputs), seconds)
            for item, sampler in zip(inputs, animation["samplers"]):
                times = [value[0] for value in glb_accessor(glb, sampler["input"])]
                self.assertEqual((item["min"], item["max"]), ([times[0]], [times[-1]]))
                self.assertNotIn("interpolation", sampler)
        # A los 30 fotogramas de 40, la cabeza ha dado tres cuartas partes del giro.
        head = next(node for node in pose_glb(glb, "Late", 1.0)[0]["nodes"] if node["name"] == "Head")
        self.assertAlmostEqual(2 * math.degrees(math.acos(abs(head["rotation"][3]))), 60.0, places=1)

    def test_turns_never_change_sign_between_keys(self) -> None:
        turns = {frame: turn_about(frame % 2, 40.0 * frame) for frame in range(0, 12)}
        _result, glb = self._animate({"spin": make_anm("Spin", [AnmKeys("Head", turns, {0: (0.0, 1.0, 12.0)})], frames=12)})
        animation, = glb[0]["animations"]
        longest = max(animation["samplers"], key=lambda sampler: glb[0]["accessors"][sampler["output"]]["count"])
        values = glb_accessor(glb, longest["output"])
        self.assertEqual(len(values), 12)
        for first, second in zip(values, values[1:]):
            self.assertGreaterEqual(sum(a * b for a, b in zip(first, second)), 0.0)

    def test_an_additive_clip_is_laid_over_the_pose_of_the_object(self) -> None:
        clip = make_anm("Flinch", [AnmKeys("Head", {0: turn_about(0, 25.0)}, {0: (0.0, 0.0, 4.0)})], frames=1, flags=2)
        _result, glb = self._animate({"flinch": clip})
        worlds = self._posed()
        head, spine = MOVING_NODES[4], worlds["Spine"]
        move = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 1.0), (0.0, 0.0, 1.0, 16.0), IDENTITY[3])
        turn = node_matrix(Node("", -1, (0.0, 0.0, 0.0), (25.0, 0.0, 0.0)))
        own = node_matrix(Node("", -1, (0.0, 0.0, 0.0), head.rotation))
        worlds["Head"] = multiply(spine, multiply(move, multiply(turn, own)))
        self._assert_pose(pose_glb(glb, "Flinch", 0.0), worlds, rig_binds("Head", "Spine"))

    def test_the_last_track_of_a_repeated_node_counts(self) -> None:
        clip = make_anm("Twice", [still_track(MOVING_NODES[4]), AnmKeys("Head", place={0: (0.0, 1.0, 50.0)}), AnmKeys("Nobody")], frames=1)
        result, glb = self._animate({"twice": clip})
        head = next(node for node in pose_glb(glb, "Twice", 0.0)[0]["nodes"] if node["name"] == "Head")
        self._assert_points([head["translation"]], [to_gltf((0.0, 1.0, 50.0))], 2)
        targets = [(channel["target"]["node"], channel["target"]["path"]) for channel in glb[0]["animations"][0]["channels"]]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertEqual(result.loose_tracks, 1)

    def test_a_static_object_moves_with_its_nodes(self) -> None:
        door = BodObject(
            "Object3D",
            Skeleton=rig_object(MOVING_NODES).properties["Skeleton"],
            Visuals=[BodObject("StaticMeshVisual", MeshName="door", MeshID=0, RefNode="Head")],
        )
        members = [
            (1, b"door", make_bod(door)),
            (2, b"door", make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)])),
        ]
        clip = make_anm("Open", [
            AnmKeys("Head", {0: turn_about(2, 0.0), 30: turn_about(2, 90.0)}, {0: (0.0, 1.0, 12.0)}),
            AnmKeys("Node Motion", place={0: (0.0, 0.0, 0.0), 30: (0.0, 0.0, 80.0)}),
        ], frames=31)
        result, glb = self._animate({"open": clip}, members=members)
        motion = glb_worlds(pose_glb(glb, "Open", 0.5)[0])["Node Motion"]
        self._assert_points([transform_point(motion, (0.0, 0.0, 0.0))], [to_gltf((0.0, 0.0, 40.0))])
        self.assertEqual((result.clips, result.joints), (1, 0))
        world = self._posed(Head=(None, (0.0, 0.0, 45.0)))["Head"]
        self._assert_points(glb_points(pose_glb(glb, "Open", 0.5), "Head"), [to_gltf(transform_point(world, point)) for point in SQUARE], 1)

    def test_a_piece_follows_the_hand_of_who_carries_it(self) -> None:
        clip = make_anm("Swing", [
            still_track(MOVING_NODES[2]),
            AnmKeys("Spine", {0: turn_about(2, 0.0), 30: turn_about(2, 120.0)}, {0: MOVING_NODES[3].position}),
            still_track(MOVING_NODES[4]),
        ], frames=31)
        hero = (1, b"hero", make_bod(rig_object(MOVING_NODES)))
        world = self._posed(Spine=(None, (0.0, 0.0, 60.0)))["Hat"]
        expected = [to_gltf(transform_point(world, point)) for point in SQUARE]
        for label, binds in (("only a piece", None), ("with a handle", rig_binds("Head", shift=40.0))):
            with self.subTest(label):
                result, glb = self._animate({"swing": clip}, members=[*pieces_of("Hat", binds=binds), hero])
                self.assertEqual((result.rig.name, result.clips, result.loose_parts), ("hero", 1, 0))
                self._assert_points(glb_points(pose_glb(glb, "Swing", 0.5), "tool_00"), expected, 1)

    def test_only_the_models_a_clip_fits_carry_it(self) -> None:
        wall = make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)])
        clip = make_anm("Nod", [still_track(MOVING_NODES[4])], frames=1)
        segment = self._segment("glb_tanda_animada", [
            (2, b"body", skinned_model(rig_binds("Head"))), (2, b"wall", wall),
            (1, b"rig", make_bod(rig_object(MOVING_NODES))), (8, b"nod", clip),
        ])
        archives = [Archive("media.upak", segment.source, "upak", [segment])]
        models = list_obp_members(segment)[:2]
        found = [(clip.name, size) for part in find_animations(models, archives) for clip, size in part]
        self.assertEqual([name for name, _size in found], ["Nod"])
        self.assertGreater(found[0][1], 0)
        chosen = [clip for part in find_animations(models, archives) for clip, _size in part]
        log: list[str] = []
        output = self._output("salida_glb_tanda_animada")
        batch = export_glbs(models, archives, output, clips=choose_among(chosen), log=log.append)
        counts = [len(read_glb(path.read_bytes())[0].get("animations", [])) for path in batch.written]
        self.assertEqual(counts, [1, 0])
        self.assertIn("body.2 carries 1 animations", log)
        self.assertTrue(any(line.startswith("wall.2 carries no animations") for line in log))


def animated_sample(name: str) -> Archive:
    """Un contenedor con un modelo con huesos, su esqueleto y dos animaciones."""
    source = SCRATCH / f"{name}.upak"
    clips = [
        (8, clip.encode(), make_anm(clip, [still_track(MOVING_NODES[4])], frames=31, flags=flags))
        for clip, flags in (("Nod", 0), ("Wink", 2))
    ]
    source.write_bytes(
        make_obp([(2, b"body", skinned_model(rig_binds("Head"))), (1, b"rig", make_bod(rig_object(MOVING_NODES))), *clips])
    )
    segment = Entry(f"media/{name}.", 0, source.stat().st_size, source, "upak-segment")
    return Archive("media.upak", source, "upak", [segment], note="note.manifest")


def glb_sample(name: str) -> Archive:
    """Un contenedor con un modelo, un objeto sin mallas a mano y una textura."""
    source = SCRATCH / f"{name}.upak"
    source.write_bytes(
        make_obp(
            [
                (1, b"lonely", make_bod(BodObject("Object3D", Visuals=[BodObject("StaticMeshVisual", MeshName="elsewhere", MeshID=0)]))),
                (2, b"wall", make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES)])),
                (6, b"paint", make_dds_file(solid_bc1(RED565, 1))),
            ]
        )
    )
    segment = Entry(f"media/{name}.", 0, source.stat().st_size, source, "upak-segment")
    return Archive("media.upak", source, "upak", [segment], note="note.manifest")


class GlbCommandTests(LanguageMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.archive = glb_sample("glb_orden")
        self.addCleanup(self.archive.path.unlink, missing_ok=True)
        self.output = SCRATCH / "salida_glb_orden"
        shutil.rmtree(self.output, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.output, ignore_errors=True)

    def _run(self, *argv: str, command: str = "glb") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        output = ["--output", str(self.output)] if command == "glb" else []
        with mock.patch.object(cli, "scan_game", return_value=[self.archive]):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = cli.main(["--lang", "en", command, *output, *argv])
                except SystemExit as stop:
                    code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_exports_what_matches_and_tells_what_it_could_not(self) -> None:
        code, out, _err = self._run("--filter", "glb_orden", "--scale", "0.5")
        self.assertEqual(code, 0)
        written = list(self.output.rglob("*"))
        self.assertEqual([path.name for path in written if path.is_file()], ["wall.glb"])
        self.assertIn("lonely.o3d was not exported", out)
        self.assertIn("GLB wall.glb: 0 of 1 materials with texture", out)
        self.assertIn("Done: 1 files", out)
        glb = read_glb(written[-1].read_bytes())
        self.assertEqual(glb_points(glb, "wall_00")[0], (0.5, 2.5, -0.5))

    def test_lists_the_animations_and_exports_those_asked_for(self) -> None:
        self.archive = animated_sample("glb_orden_animada")
        self.addCleanup(self.archive.path.unlink, missing_ok=True)
        code, out, _err = self._run("--filter", "glb_orden", command="clips")
        self.assertEqual(code, 0)
        header, *rows = out.splitlines()
        self.assertEqual(header, "[media/glb_orden_animada/body.2]")
        self.assertEqual([row.split()[0] for row in rows], ["Nod", "Wink"])
        self.assertIn("1.00 s  glb_orden_animada", rows[0])
        self.assertTrue(rows[1].endswith("(additive)"))
        for argv, expected in ((("--clips", "nod"), ["Nod"]), (("--clips", "n*", "--clips", "w*"), ["Nod", "Wink"]), ((), [])):
            with self.subTest(argv):
                code, out, _err = self._run("--filter", "glb_orden", "--inner-filter", "body", "--overwrite", *argv)
                self.assertEqual(code, 0)
                written, = self.output.rglob("*.glb")
                document, _binary = read_glb(written.read_bytes())
                self.assertEqual([item["name"] for item in document.get("animations", [])], expected)
                self.assertEqual("animations" in out, bool(expected))

    def test_duplicates_are_renamed_or_overwritten(self) -> None:
        for argv, expected in (((), 1), ((), 2), (("--overwrite",), 2)):
            self._run("--filter", "glb_orden", "--inner-filter", "WALL", *argv)
            self.assertEqual(len(list(self.output.rglob("*.glb"))), expected)

    def test_errors_end_with_code_2(self) -> None:
        cases = {
            "no .2 or .o3d matches": ("--filter", "glb_orden", "--inner-filter", "paint"),
            "no model could be exported (1 failed)": ("--filter", "glb_orden", "--inner-filter", "lonely"),
            "greater than 0": ("--filter", "glb_orden", "--scale", "0"),
            "invalid choice": ("--filter", "glb_orden", "--texture-size", "777"),
        }
        for message, argv in cases.items():
            with self.subTest(message):
                code, _out, err = self._run(*argv)
                self.assertEqual(code, 2)
                self.assertIn(message, err)
        code, _out, err = self._run("--filter", "glb_orden", command="clips")
        self.assertEqual(code, 2)
        self.assertIn("no animation fits", err)


class ExportWindowTests(WindowMixin, LanguageMixin, unittest.TestCase):
    """El botón «Exportar GLB…», de la lista al archivo. Se saltan si no hay Tk."""

    def setUp(self) -> None:
        super().setUp()
        self.appdata = SCRATCH / "appdata_exportar"
        self.output = SCRATCH / "salida_exportar"
        for folder in (self.appdata, self.output):
            shutil.rmtree(folder, ignore_errors=True)
            self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.archive = glb_sample("glb_ventana")
        self.addCleanup(self.archive.path.unlink, missing_ok=True)
        patches = [
            mock.patch.dict(os.environ, {"APPDATA": str(self.appdata)}),
            mock.patch("darkstractor.gui.looks_like_game", return_value=False),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        messages = mock.patch("darkstractor.gui.messagebox")
        self.messagebox = messages.start()
        self.addCleanup(messages.stop)
        from darkstractor.gui import DarkstractorApp

        try:
            self.app = DarkstractorApp("en")
        except tk.TclError as error:
            self.skipTest(f"Tk no disponible: {error}")
        self.addCleanup(self._close)
        self.app.output_var.set(str(self.output))
        self._open(self.archive)

    def _open(self, archive: Archive) -> None:
        """Abre el único paquete de un contenedor."""
        self.app._load_archives([archive])
        # La selección del contenedor llega como evento: después, cerraría el paquete.
        self.app.update()
        self.app.entry_tree.selection_set("0")
        self.app.explore_selected()

    def _close(self) -> None:
        if self.app.worker:
            self.app.worker.join(10)
        self.app.update_idletasks()
        # Los temporizadores pendientes protestan si la ventana ya no existe.
        for timer in self.app.tk.splitlist(self.app.tk.call("after", "info")):
            self.app.after_cancel(timer)
        self.app._on_close()

    def _wait(self) -> None:
        limit = time.monotonic() + 10
        while str(self.app.export_button.cget("state")) == "disabled" and time.monotonic() < limit:
            self.app.update()
            time.sleep(0.01)
        self.assertEqual(str(self.app.export_button.cget("state")), "normal")

    def _dialog(self) -> ExportDialog:
        return next(child for child in self.app.winfo_children() if isinstance(child, ExportDialog))

    def _choose(self, *names: str) -> None:
        wanted = [str(index) for index, entry in enumerate(self.app.visible_entries) if entry.name.rsplit("/", 1)[-1] in names]
        self.app.entry_tree.selection_set(wanted)
        self.app.export_selected()

    def test_the_viewer_draws_the_pieces_in_their_place(self) -> None:
        entry = self.app.visible_entries[0]
        with (
            mock.patch.object(self.app, "_viewer"),
            mock.patch("darkstractor.gui.load_scene") as load,
            mock.patch("darkstractor.gui.place_parts") as place,
            mock.patch("darkstractor.gui.load_textures"),
        ):
            self.app._load_model(entry)
            self.app.model_thread.join(10)
        place.assert_called_once_with(load.return_value, entry, self.app.archives)
        # Lo que se leyó no es un modelo de verdad: que no llegue al visor.
        while not self.app.messages.empty():
            self.app.messages.get()

    def _until(self, done, seconds: float = 10.0) -> None:
        """Atiende a la ventana hasta que se cumpla ``done``."""
        limit = time.monotonic() + seconds
        while not done() and time.monotonic() < limit:
            self.app.update()
            time.sleep(0.01)
        self.assertTrue(done())

    def _viewer(self):
        """El visor, si este equipo da un contexto de OpenGL, y un modelo que abrir."""
        try:
            self.app._viewer().texture_options()
        except GLUnavailable as error:
            self.skipTest(f"OpenGL no disponible: {error}")
        return self.app.model_window, next(entry for entry in self.app.visible_entries if entry.name.endswith("wall.2"))

    def test_another_model_opens_while_the_bones_of_the_first_are_searched(self) -> None:
        window, entry = self._viewer()
        late, own = (scene_skeleton(boned_square(), entry, []) for _ in range(2))
        release = threading.Event()
        searched: list[Scene] = []

        def search(scene: Scene, *_args) -> SceneSkeleton:
            searched.append(scene)
            if len(searched) == 1:
                release.wait(10)
                return late
            return own

        with (
            mock.patch("darkstractor.gui.scene_skeleton", side_effect=search),
            mock.patch.object(window, "set_skeleton", wraps=window.set_skeleton) as arrived,
        ):
            self.app._load_model(entry)
            self._until(lambda: searched)
            # El modelo ya se ve, y su esqueleto sigue buscándose.
            self.assertIs(window.scene, searched[0])
            self.assertEqual(window.bones_button.cget("text"), "Looking for bones…")
            self.app._load_model(entry)
            self._until(lambda: arrived.call_count == 1)
            self.assertIs(window.scene, searched[1])
            self.assertIs(window.skeleton, own)
            release.set()
            self._until(lambda: arrived.call_count == 2)
        self.assertIs(window.skeleton, own)

    def test_a_skeleton_that_cannot_be_read_is_told_in_the_log(self) -> None:
        window, entry = self._viewer()
        with mock.patch("darkstractor.gui.scene_skeleton", side_effect=FormatError("bad bone")):
            self.app._load_model(entry)
            self._until(lambda: window.scene is not None and not window.finding_bones)
        self.assertIn(f"Could not read the skeleton of {entry.name}: bad bone", self.app.log_window.get("1.0", "end"))
        self.assertEqual(str(window.bones_button.cget("state")), "disabled")
        self.messagebox.showinfo.assert_not_called()

    def test_the_viewer_bar_fits_in_the_narrowest_window(self) -> None:
        window = self.app._viewer()
        window.deiconify()
        window.geometry("%dx%d" % window.minsize())
        # La lista de huesos, como cuando ya está abierta y se busca otro esqueleto.
        window.show_bones = window.finding_bones = True
        panel = window.bone_list
        for code in SUPPORTED_LANGUAGES:
            set_language(code)
            self.app._apply_language()
            with self.subTest(language=code):
                panel.count_label.configure(text=t("viewer.bones", shown=621, total=621))
                window.update()
                for widget in (panel.count_label, panel.whole_check):
                    self.assertGreaterEqual(widget.winfo_width(), widget.winfo_reqwidth())
                self.assertGreater(panel.tree.winfo_height(), 60)
            for key in ("viewer.show_bones", "viewer.hide_bones", "viewer.finding_bones"):
                for textures in ("viewer.show_textures", "viewer.hide_textures"):
                    with self.subTest(language=code, bones=key, textures=textures):
                        window.bones_button.configure(text=t(key))
                        window.texture_button.configure(text=t(textures))
                        window.update()
                        # El último es el primero que se quedaría sin sitio.
                        self.assertGreaterEqual(window.export_button.winfo_width(), window.export_button.winfo_reqwidth())

    def test_exports_the_selected_model_with_the_chosen_scale(self) -> None:
        self._choose("wall.2", "paint.dds")
        dialog = self._dialog()
        dialog.scale_var.set("nada")
        dialog.accept()
        self.assertIn("greater than 0", dialog.error_var.get())
        self.assertTrue(dialog.winfo_exists())
        dialog.scale_var.set("0,5")
        dialog.side_box.current(0)
        dialog.accept()
        self.assertEqual(str(self.app.export_button.cget("state")), "disabled")
        self._wait()
        written, = self.output.rglob("*.glb")
        self.assertEqual(glb_points(read_glb(written.read_bytes()), "wall_00")[0], (0.5, 2.5, -0.5))
        self.assertEqual(self.app.status_var.get(), "Export finished")
        self.assertIn("Files written: 1", self.messagebox.showinfo.call_args.args[1])
        self.assertIn("1 selected entries are neither", self.app.log_window.get("1.0", "end"))
        # Las opciones se recuerdan para la próxima vez.
        with mock.patch.object(self.app, "destroy"):
            self.app._on_close()
        saved = load_settings(self.appdata / "Darkstractor" / "config.json")
        self.assertEqual((saved["glb_scale"], saved["glb_texture_side"]), (0.5, 512))

    def _animated_dialog(self, name: str) -> ExportDialog:
        """El diálogo de un modelo con animaciones, cuando ya las ha encontrado."""
        archive = animated_sample(name)
        self.addCleanup(archive.path.unlink, missing_ok=True)
        self._open(archive)
        self._choose("body.2")
        dialog = self._dialog()
        limit = time.monotonic() + 10
        while dialog._searching and time.monotonic() < limit:
            self.app.update()
            time.sleep(0.01)
        self.assertEqual(dialog.found_var.get(), "2 that fit")
        return dialog

    def _rows(self, dialog: ExportDialog) -> list[str]:
        tree = dialog.tree
        return [tree.item(row, "text") for parent in tree.get_children() for row in (parent, *tree.get_children(parent))]

    def test_the_animations_are_ticked_in_a_list_that_can_be_filtered(self) -> None:
        dialog = self._animated_dialog("glb_ventana_lista")
        self.assertEqual(self._rows(dialog), ["☐ glb_ventana_lista  (2)", "☐ Nod", "☐ Wink  (additive)"])
        self.assertIn("None chosen", dialog.chosen_var.get())
        dialog.filter_var.set("wi")
        self.assertEqual(self._rows(dialog), ["☐ glb_ventana_lista  (1)", "☐ Wink  (additive)"])
        # «Todas» son las que se ven, y lo marcado sigue así al quitar el filtro.
        dialog.all_button.invoke()
        dialog.filter_var.set("")
        self.assertEqual(self._rows(dialog), ["☐ glb_ventana_lista  (2)", "☐ Nod", "☑ Wink  (additive)"])
        self.assertIn("1 chosen, about", dialog.chosen_var.get())
        package, = dialog.tree.get_children()
        dialog._toggle(package)
        self.assertEqual([text[0] for text in self._rows(dialog)], ["☑"] * 3)
        dialog._toggle(package)
        self.assertEqual(dialog.chosen, set())

    def test_the_ticked_animations_go_into_the_file(self) -> None:
        dialog = self._animated_dialog("glb_ventana_clips")
        first = dialog.tree.get_children(dialog.tree.get_children()[0])[0]
        dialog.tree.focus(first)
        dialog._on_space(None)
        dialog.accept()
        self._wait()
        written, = self.output.rglob("*.glb")
        document, _binary = read_glb(written.read_bytes())
        self.assertEqual([item["name"] for item in document["animations"]], ["Nod"])
        self.assertIn("body.2 carries 1 animations", self.app.log_window.get("1.0", "end"))

    def test_a_search_that_fails_says_why_and_lets_export(self) -> None:
        with mock.patch("darkstractor.gui.find_animations", side_effect=OSError("disk gone")):
            self._choose("wall.2")
            dialog = self._dialog()
            limit = time.monotonic() + 10
            while dialog._searching and time.monotonic() < limit:
                self.app.update()
                time.sleep(0.01)
        self.assertIn("disk gone", dialog.error_var.get())
        self.assertEqual(dialog.found_var.get(), "None that fits")
        dialog.accept()
        self._wait()
        self.assertEqual(len(list(self.output.rglob("*.glb"))), 1)

    def test_closing_the_window_stops_the_search(self) -> None:
        seen: list[threading.Event] = []

        def endless(_entries, _archives, *, cancel):
            seen.append(cancel)
            while not cancel.wait(0.01):
                yield []

        with mock.patch("darkstractor.gui.find_animations", side_effect=endless):
            self._choose("wall.2")
            dialog = self._dialog()
            self.assertIn("Looking for", dialog.found_var.get())
            dialog.destroy()
        self.assertTrue(seen[0].is_set())

    def test_opening_a_package_keeps_saying_what_it_holds(self) -> None:
        status = self.app.status_var.get()
        self.assertIn("internal resources", status)
        limit = time.monotonic() + 0.4
        while time.monotonic() < limit:
            self.app.update()
            time.sleep(0.01)
        self.assertEqual(self.app.status_var.get(), status)
        # El filtro sigue refrescando la lista al dejar de escribir.
        self.app.filter_var.set("wall")
        limit = time.monotonic() + 5
        while len(self.app.visible_entries) != 1 and time.monotonic() < limit:
            self.app.update()
            time.sleep(0.01)
        self.assertEqual(len(self.app.visible_entries), 1)

    def test_a_failure_among_several_is_counted(self) -> None:
        self._choose("wall.2", "lonely.o3d")
        self._dialog().accept()
        self._wait()
        text = self.messagebox.showwarning.call_args.args[1]
        self.assertIn("Files written: 1", text)
        self.assertIn("Not exported: 1", text)

    def test_the_only_model_that_fails_says_why(self) -> None:
        self._choose("lonely.o3d")
        self._dialog().accept()
        self._wait()
        self.assertIn("no mesh to draw", self.messagebox.showerror.call_args.args[1])

    def test_without_a_model_it_explains_where_they_are(self) -> None:
        self._choose("paint.dds")
        self.assertIn(".o3d objects", self.messagebox.showinfo.call_args.args[1])
        self.assertFalse(any(isinstance(child, ExportDialog) for child in self.app.winfo_children()))

    def test_cancelling_leaves_no_file_and_says_so(self) -> None:
        started, release = threading.Event(), threading.Event()

        def slow(entries, *_args, cancel, progress, **_options):
            progress(0, 0.5)
            started.set()
            release.wait(10)
            raise CancelledError(t("error.export_cancelled"))

        with mock.patch("darkstractor.gui.export_glbs", side_effect=slow):
            self._choose("wall.2")
            self._dialog().accept()
            self.assertTrue(started.wait(10))
            self.app._refresh_progress()
            self.assertEqual(self.app.status_var.get(), "50.0%  •  wall.2  (1 of 1)")
            self.app.cancel()
            self.app._refresh_progress()
            # El progreso ya no tapa el aviso de que se está cancelando.
            self.assertIn("Cancelling", self.app.status_var.get())
            release.set()
            self._wait()
        self.assertEqual(self.app.status_var.get(), "Export cancelled")

    def _textures(self, name: str) -> None:
        """Abre un paquete con dos texturas y las elige."""
        texture = make_dds_file(solid_bc1(RED565, 1))
        source = SCRATCH / f"{name}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(make_obp([(6, b"first", texture), (6, b"second", texture)]))
        segment = Entry(f"media/{name}.", 0, source.stat().st_size, source, "upak-segment")
        self._open(Archive("media.upak", source, "upak", [segment], note="note.manifest"))
        self.app.entry_tree.selection_set(self.app.entry_tree.get_children())

    def _extracted(self) -> list[str]:
        return sorted(path.name for path in self.output.rglob("*") if path.is_file())

    def test_the_png_box_saves_them_and_is_remembered(self) -> None:
        self._textures("png_ventana")
        self.assertFalse(self.app.png_var.get())
        self.app.extract_selected()
        self._wait()
        self.assertEqual(self._extracted(), ["first.dds", "second.dds"])
        shutil.rmtree(self.output)
        self.app.png_check.invoke()
        with mock.patch("darkstractor.gui.estimate_output_bytes", return_value=0) as reserve:
            self.app.extract_selected()
            self._wait()
        self.assertTrue(reserve.call_args.kwargs["png"])
        self.assertEqual(self._extracted(), ["first.dds", "first.png", "second.dds", "second.png"])
        self.assertEqual(self.app.status_var.get(), "Extraction complete")
        self.assertIn("Files written: 4", self.messagebox.showinfo.call_args.args[1])
        self.assertIn("Texture second.png: 4x4", self.app.log_window.get("1.0", "end"))
        with mock.patch.object(self.app, "destroy"):
            self.app._on_close()
        self.assertIs(load_settings(self.appdata / "Darkstractor" / "config.json")["png"], True)

    def test_the_conversion_shows_its_progress_and_can_be_cancelled(self) -> None:
        self._textures("png_ventana_avance")
        self.app.png_check.invoke()
        started, release = threading.Semaphore(0), threading.Semaphore(0)
        decode = dds.decode_whole

        def slow(data: bytes):
            started.release()
            release.acquire(timeout=10)
            return decode(data)

        # Por si algo falla antes: que el hilo no se quede esperando.
        self.addCleanup(release.release, 2)
        with mock.patch("darkstractor.service.dds.decode_whole", side_effect=slow):
            self.app.extract_selected()
            for percent, name in (("20.0", "first.dds  (1 of 2)"), ("60.0", "second.dds  (2 of 2)")):
                self.assertTrue(started.acquire(timeout=10))
                self.app._refresh_progress()
                self.assertEqual(self.app.status_var.get(), f"{percent}%  •  Converting to PNG: {name}")
                share = float(self.app.progress.cget("value")) / float(self.app.progress.cget("maximum"))
                self.assertAlmostEqual(100 * share, float(percent), places=1)
                if percent == "20.0":
                    release.release()
            release.release()
            self._wait()
            self.assertEqual(self.app.status_var.get(), "Extraction complete")
            # Otra vez, y se cancela con la primera a medias: esa se acaba.
            shutil.rmtree(self.output)
            self.app.extract_selected()
            self.assertTrue(started.acquire(timeout=10))
            self.app._refresh_progress()
            self.app.cancel()
            self.app._refresh_progress()
            self.assertEqual(self.app.status_var.get(), "Cancelling once the current texture is done…")
            release.release()
            self._wait()
        self.assertEqual(self.app.status_var.get(), "Extraction cancelled")
        self.assertEqual(self._extracted(), ["first.dds", "first.png", "second.dds"])

    def test_the_options_fit_in_the_narrowest_window(self) -> None:
        self.app.geometry("940x620")
        for code in SUPPORTED_LANGUAGES:
            set_language(code)
            self.app._apply_language()
            self.app.update()
            self.assertEqual(self.app.winfo_width(), 940)
            for name in (
                "auto_unpack_check", "png_check", "if_exists_label", "collision_box",
                "cancel_button", "extract_all_button", "extract_selected_button",
            ):
                with self.subTest(language=code, widget=name):
                    widget = getattr(self.app, name)
                    self.assertGreaterEqual(widget.winfo_width(), widget.winfo_reqwidth())
                    self.assertGreaterEqual(widget.winfo_height(), widget.winfo_reqheight())

    def test_the_filter_still_fits_in_the_narrowest_window(self) -> None:
        self.app.geometry("940x620")
        for code in SUPPORTED_LANGUAGES:
            with self.subTest(language=code):
                set_language(code)
                self.app._apply_language()
                self.app.update()
                self.assertGreaterEqual(self.app.filter_label.winfo_width(), self.app.filter_label.winfo_reqwidth())
                self.assertGreater(self.app.filter_entry.winfo_width(), 50)

    def test_the_viewer_exports_what_it_shows(self) -> None:
        self.app.model_entry = next(entry for entry in self.app.visible_entries if entry.name.endswith("wall.2"))
        window = self.app._viewer()
        self.assertEqual(window.export_button.cget("text"), "Export GLB…")
        window.export_button.invoke()
        dialog = next(child for child in window.winfo_children() if isinstance(child, ExportDialog))
        dialog.accept()
        self.assertEqual(str(window.export_button.cget("state")), "disabled")
        self._wait()
        self.assertEqual(str(window.export_button.cget("state")), "normal")
        self.assertEqual([path.name for path in self.output.rglob("*.glb")], ["wall.glb"])


class SceneTests(LanguageMixin, unittest.TestCase):
    def _members(self, name: str, variant: int = 0) -> list[Entry]:
        source = SCRATCH / f"{name}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(
            make_obp([(1, b"statue", make_bod(sample_object())), (2, b"statue", statue_model())], variant=variant)
        )
        return list_obp_members(Entry(f"{name}.", 0, source.stat().st_size, source, "upak-segment"))

    def test_a_model_is_drawn_as_it_is_stored(self) -> None:
        members = self._members("escena_modelo")
        scene = load_scene(members[1])
        self.assertEqual(scene.name, "statue.2")
        self.assertEqual(len(scene.parts), 3)
        self.assertTrue(all(part.transform is None for part in scene.parts))
        self.assertEqual(scene.parts[0].bounds, (0.0, 0.0, 0.0, 1.0, 1.0, 1.0))
        self.assertEqual(scene.vertex_count, 10)

    def test_an_object_places_its_static_meshes_on_their_node(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                scene = load_scene(self._members(f"escena_objeto_{variant}", variant)[0])
                self.assertEqual(scene.name, "statue.o3d")
                self.assertEqual([part.label for part in scene.parts], ["statue #0: Stone", "statue #1: Skin"])
                self.assertEqual(scene.missing, ["elsewhere #0"])
                static, skinned = scene.parts
                self.assertIsNotNone(static.transform)
                self.assertIsNone(skinned.transform)
                expected = (9.0, 0.0, 5.0, 10.0, 1.0, 6.0)
                for got, wanted in zip(static.bounds, expected):
                    self.assertAlmostEqual(got, wanted, places=5)

    def test_an_object_without_meshes_says_so(self) -> None:
        source = SCRATCH / "escena_vacia.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(make_obp([(1, b"empty", make_bod(BodObject("Object3D", Visuals=[])))]))
        member = list_obp_members(Entry("escena_vacia.", 0, source.stat().st_size, source, "upak-segment"))[0]
        with self.assertRaises(DarkstractorError):
            load_scene(member)


def boned_square(*nodes: Node, used: str | None = "Tip") -> Scene:
    """Dos cuadrados, uno algo por debajo del otro, que cuelgan de un nodo.

    El de debajo se dibuja el último: sin prueba de profundidad taparía al otro.
    """
    below = [(x + 0.5, y, z - 0.2) for x, y, z in SQUARE]
    scene = scene_from_model("square.2", parse_model(make_model([
        make_submesh(skinned=False, positions=positions, indices=SQUARE_INDICES, material=material)
        for positions, material in ((SQUARE, "Red"), (below, "Stone"))
    ])))
    still = (0.0, 0.0, 0.0)
    scene.nodes = list(nodes) or [Node("Root", -1, (0.0, 0.0, 3.0), still), Node("Tip", 0, (0.5, 0.0, 1.5), still), Node("Idle", 0, still, still)]
    for part in scene.parts:
        part.node = used
    return scene


class ViewerTests(WindowMixin, LanguageMixin, unittest.TestCase):
    """Necesitan un contexto de OpenGL: se saltan si este equipo no lo da."""

    def setUp(self) -> None:
        super().setUp()
        try:
            import tkinter

            self.root = tkinter.Tk()
        except Exception as error:  # noqa: BLE001 - sin pantalla no hay nada que probar
            self.skipTest(f"Tk no disponible: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from darkstractor.viewer3d import ModelWindow

        self.window = ModelWindow(self.root)
        try:
            self.window.ensure_context()
        except GLUnavailable as error:
            self.skipTest(f"OpenGL no disponible: {error}")

    def _pixels(self) -> bytes:
        import ctypes

        window = self.window
        window.update()
        # Tras intercambiar los búferes se lee el fotograma anterior: se dibuja dos veces.
        window._draw()
        window._draw()
        g = window.context.gl
        width, height = window.surface.winfo_width(), window.surface.winfo_height()
        buffer = (ctypes.c_ubyte * (width * height * 3))()
        g.glPixelStorei(gl.GL_PACK_ALIGNMENT, 1)
        g.glReadPixels(0, 0, width, height, gl.GL_RGB, gl.GL_UNSIGNED_BYTE, ctypes.addressof(buffer))
        self.assertEqual(g.glGetError(), gl.GL_NO_ERROR)
        return bytes(buffer)

    def _lit(self, pixels: bytes) -> int:
        # El fondo tiene 15 de rojo; la malla gris, aun solo con la luz
        # ambiente, pasa de 60.
        return sum(1 for value in pixels[0::3] if value > 40)

    def test_draws_a_model_and_hides_a_part(self) -> None:
        model = parse_model(
            make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material="Stone")])
        )
        self.window.show(scene_from_model("square.2", model))
        self.assertEqual(self.window.info_var.get(), "4 vertices  •  2 triangles")
        drawn = self._lit(self._pixels())
        self.assertGreater(drawn, 100)
        self.window.set_visible(0, False)
        self.assertEqual(self._lit(self._pixels()), 0)
        self.assertIn("0 of 4 vertices", self.window.info_var.get())

    def test_wireframe_draws_fewer_pixels_than_solid(self) -> None:
        model = parse_model(
            make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material="Stone")])
        )
        self.window.show(scene_from_model("square.2", model))
        solid = self._lit(self._pixels())
        self.window.toggle_wireframe()
        wire = self._lit(self._pixels())
        self.assertGreater(wire, 0)
        self.assertLess(wire, solid)

    def _show_boned(self, scene: Scene, textures: TextureSet | None = None) -> SceneSkeleton:
        """Abre una escena con sus huesos ya encontrados."""
        skeleton = scene_skeleton(scene, None, [])
        self.window.show(scene, textures)
        self.window.set_skeleton(scene, skeleton)
        return skeleton

    def _painted(self, pixels: bytes, colour: tuple[float, float, float]) -> int:
        """Cuántos píxeles tienen ese color, sin contar los del borde suavizado."""
        found = -1
        for channel, value in enumerate(colour):
            # Un 1 donde el canal es el pedido. Con enteros enormes no hay que ir píxel a píxel.
            near = bytes(abs(level - 255 * value) <= 1 for level in range(256))
            found &= int.from_bytes(pixels[channel::3].translate(near), "little")
        return found.bit_count()

    def test_a_line_joins_each_bone_to_the_one_it_hangs_from(self) -> None:
        skeleton = scene_skeleton(boned_square(), None, [])
        bones = viewer3d.bone_arrays(skeleton, skeleton.shown)
        vertices = [(item[:3], item[3:]) for item in struct.iter_unpack("<6f", bones.data)]
        self.assertEqual((bones.lines, bones.points, bones.chosen, len(vertices)), (2, 2, 0, 4))
        root, tip = (0.0, 0.0, 3.0), (0.5, 0.0, 4.5)
        self.assertEqual([place for place, _colour in vertices], [root, tip, root, tip])
        # La línea va del color del que cuelga, y el usado se pinta el último.
        for (_place, got), wanted in zip(vertices, [viewer3d.USED_BONE_COLOUR] * 2 + [viewer3d.OTHER_BONE_COLOUR, viewer3d.USED_BONE_COLOUR]):
            for a, b in zip(got, wanted):
                self.assertAlmostEqual(a, b, places=6)

    def _pointer(self, *places: tuple[float, float], button: int = 1) -> None:
        """Pulsa el botón en el primer punto de la vista, pasa por los demás y lo suelta."""
        surface = self.window.surface
        for kind, (x, y) in zip([f"ButtonPress-{button}"] + [f"B{button}-Motion"] * len(places), places):
            surface.event_generate(f"<{kind}>", x=round(x), y=round(y))
        surface.event_generate(f"<ButtonRelease-{button}>", x=round(places[-1][0]), y=round(places[-1][1]))
        self.window.update()

    def _spot(self, position: int) -> tuple[float, float]:
        """El píxel en el que cae un hueso."""
        self.window.update()
        self.window._draw()
        point = self.window.skeleton.origin(position)
        return self.window._on_screen(point, self.window.surface.winfo_width(), self.window.surface.winfo_height())

    def _chosen(self) -> tuple[int | None, tuple[str, ...]]:
        """El hueso elegido y las filas marcadas en la lista."""
        return self.window.bone_list.chosen, self.window.bone_list.tree.selection()

    def test_a_click_chooses_the_nearest_bone_and_another_far_away_none(self) -> None:
        self._show_boned(boned_square())
        # Con los huesos ocultos, un clic no elige nada.
        self.window.toggle_bones()
        root, tip = self._spot(0), self._spot(1)
        self.window.toggle_bones()
        self._pointer(tip)
        self.assertEqual(self._chosen(), (None, ()))
        self.window.toggle_bones()
        self.window.update()
        # Entre los dos hay más de 20 píxeles: cada uno tiene su terreno.
        self.assertGreater(math.dist(root, tip), 25)
        self._pointer((tip[0] + 6, tip[1] - 6))
        self.assertEqual(self._chosen(), (1, ("1",)))
        self.assertEqual(self.window.bones.chosen, 1)
        self._pointer((root[0] - 9, root[1]))
        self.assertEqual(self._chosen(), (0, ("0",)))
        self._pointer((root[0] - 12, root[1]))
        self.assertEqual(self._chosen(), (None, ()))
        self.assertEqual(self.window.bones.chosen, 0)

    def test_dragging_turns_the_model_and_does_not_choose(self) -> None:
        self._show_boned(boned_square())
        self.window.toggle_bones()
        x, y = self._spot(1)
        yaw = self.window.yaw
        # La mano que tiembla no gira el modelo ni estropea el clic.
        self._pointer((x, y), (x + 2, y + 1), (x + 3, y))
        self.assertEqual((self.window.yaw, self._chosen()[0]), (yaw, 1))
        self._pointer((5, 5))
        self.assertIsNone(self._chosen()[0])
        # Volver al punto de partida no lo convierte en un clic.
        self._pointer((x, y), (x + 3, y), (x + 40, y), (x, y))
        self.assertEqual((self.window.yaw, self._chosen()[0]), (yaw, None))
        self._pointer((x, y), (x + 40, y))
        self.assertAlmostEqual(self.window.yaw, (yaw + 40 * viewer3d.ROTATE_SPEED) % 360)
        self.assertIsNone(self._chosen()[0])
        x, y = self._spot(1)
        self._pointer((x, y), button=3)
        self.assertIsNone(self._chosen()[0])

    def test_of_the_bones_in_one_place_the_one_that_the_model_uses_is_chosen(self) -> None:
        still = (0.0, 0.0, 0.0)
        around = {"Over": (0.0, 0.0, 4.5), "Tip": still, "Under": still}
        self._show_boned(boned_square(*(Node(name, number - 1, place, still) for number, (name, place) in enumerate(around.items()))))
        self.window.toggle_bones()
        self.window.bone_list.whole_check.invoke()
        x, y = self._spot(1)
        self.assertEqual(self._spot(0), self._spot(2))
        self._pointer((x + 3, y))
        self.assertEqual(self._chosen(), (1, ("1",)))
        # Que lo use el modelo solo desempata: si otro está más cerca, es ese.
        still = (0.0, 0.0, 0.0)
        self._show_boned(boned_square(Node("Near", -1, (0.0, 0.0, 4.5), still), Node("Tip", 0, (0.0, 0.0, 0.04), still)))
        near, tip = self._spot(0), self._spot(1)
        self.assertTrue(4 < math.dist(near, tip) < viewer3d.PICK_DISTANCE)
        self._pointer(near)
        self.assertEqual(self._chosen(), (0, ("0",)))

    def test_the_list_goes_to_the_bone_chosen_in_the_view(self) -> None:
        chain = [Node(f"Bone_WithALongName_{number:02d}", number - 1, (-1.0, 0.0, 5.0) if not number else (0.03, 0.0, 0.0), (0.0, 0.0, 0.0)) for number in range(60)]
        self._show_boned(boned_square(*chain, used=chain[-1].name))
        self.window.toggle_bones()
        tree = self.window.bone_list.tree
        self.window.update()
        tree.item("3", open=False)
        self._pointer(self._spot(59))
        chosen, rows = self._chosen()
        self.assertGreater(chosen, 55)
        # Se abre lo que estaba plegado y la fila queda a la vista, con su nombre.
        self.assertTrue(tree.item("3", "open"))
        self.assertTrue(tree.bbox(rows[0]))
        first, last = (edge * tree.column("#0", "width") for edge in tree.xview())
        left, right = self.window.bone_list._extent(chosen)
        self.assertGreaterEqual(left, first - 1)
        self.assertLessEqual(right, last + 1)

    def _bone_rows(self, parent: str = "") -> list[tuple[str, str]]:
        """Cada fila de la lista de huesos, de arriba abajo, con el nombre de su padre."""
        tree = self.window.bone_list.tree
        above = tree.item(parent, "text") if parent else ""
        return [pair for row in tree.get_children(parent) for pair in ((tree.item(row, "text"), above), *self._bone_rows(row))]

    def test_the_bones_are_listed_as_a_tree_and_the_box_brings_the_rest(self) -> None:
        still, panel = (0.0, 0.0, 0.0), self.window.bone_list
        tree = {"Root": -1, "Idle": 0, "Tip": 0, "Camera": -1}
        scene = boned_square(*(Node(name, parent, (0.0, 0.0, 2.0), still) for name, parent in tree.items()))
        scene.parts[1].node = "Camera"
        self._show_boned(scene)
        # Con los huesos ocultos, el panel queda como siempre: solo las piezas.
        self.assertEqual(len(self.window.side.panes()), 1)
        self.window.toggle_bones()
        self.window.update()
        self.assertGreater(panel.winfo_height(), self.window.side.sashpos(0))
        few = [("Root", ""), ("Tip", "Root"), ("Camera", "")]
        self.assertEqual((self._bone_rows(), panel.count_label.cget("text")), (few, "BONES (3 of 4)"))
        before = self.window.bones
        panel.whole_check.invoke()
        everything = [("Root", ""), ("Idle", "Root"), ("Tip", "Root"), ("Camera", "")]
        self.assertEqual((self._bone_rows(), panel.count_label.cget("text")), (everything, "BONES (4 of 4)"))
        self.assertEqual([row for row in "0123" if panel.tree.item(row, "tags")], ["0", "1"])
        self.assertEqual(self.window.bones.points, before.points + 1)
        # Al quitar los demás se pierde lo elegido, si era uno de ellos.
        panel.tree.selection_set("1")
        self.window.update()
        self.assertEqual((panel.chosen, self.window.bones.chosen), (1, 1))
        panel.whole_check.invoke()
        self.assertEqual((panel.chosen, self._bone_rows()), (None, few))
        self.assertEqual(self.window.bones, before)
        self.window.toggle_bones()
        self.assertEqual(len(self.window.side.panes()), 1)

    def test_the_choice_survives_the_language_but_not_another_model(self) -> None:
        still, panel = (0.0, 0.0, 0.0), self.window.bone_list
        chain = [Node(f"B{number}", number - 1, (0.0, 0.0, 0.1), still) for number in range(60)]
        self._show_boned(boned_square(*chain, used="B59"))
        self.window.toggle_bones()
        self.window.update()
        panel.tree.selection_set("50")
        panel.tree.see("50")
        self.window.update()
        self.assertGreater(panel.tree.yview()[0], 0.0)
        set_language("es")
        self.window.apply_language()
        self.window.update()
        self.assertEqual((panel.chosen, panel.tree.selection()), (50, ("50",)))
        self.assertEqual(panel.count_label.cget("text"), "HUESOS (60 de 60)")
        self.assertEqual(panel.whole_check.cget("text"), "Esqueleto entero")
        self._show_boned(boned_square(*chain, used="B59"))
        self.window.update()
        self.assertEqual((panel.chosen, panel.tree.selection(), self.window.bones.chosen), (None, (), 0))
        self.assertEqual((panel.tree.yview()[0], panel.tree.xview()[0]), (0.0, 0.0))

    def test_the_chosen_bone_stands_out_with_what_it_hangs_from_and_what_hangs_from_it(self) -> None:
        still = (0.0, 0.0, 0.0)
        places = {"Root": -1, "Spine": 0, "Arm": 1, "Hand": 2, "Finger": 3, "Leg": 0}
        nodes = [Node(name, parent, (0.4, 0.0, 0.3) if parent >= 0 else (-1.0, 0.0, 4.4), still) for name, parent in places.items()]
        scene = boned_square(*nodes, used="Hand")
        skeleton = scene_skeleton(scene, None, [])
        everything = range(len(nodes))
        bones = viewer3d.bone_arrays(skeleton, everything, 2)
        self.assertEqual((bones.lines, bones.points, bones.chosen), (10, 5, 1))
        colours = [tuple(round(value, 2) for value in item[3:]) for item in struct.iter_unpack("<6f", bones.data)]
        # Lo que cuelga manda sobre si el modelo lo usa, y la cadena se pinta la última.
        wanted = [viewer3d.OTHER_BONE_COLOUR] + [viewer3d.BELOW_BONE_COLOUR] * 2 + [viewer3d.ABOVE_BONE_COLOUR] * 2
        self.assertEqual(colours[:10:2], wanted)
        self.assertEqual(colours[10:], [*wanted, viewer3d.CHOSEN_BONE_COLOUR])
        self.window.show(scene)
        self.window.set_skeleton(scene, skeleton)
        self.window.toggle_bones()
        self.window.bone_list.tree.selection_set("2")
        pixels = self._pixels()
        for colour in (viewer3d.ABOVE_BONE_COLOUR, viewer3d.BELOW_BONE_COLOUR):
            self.assertGreater(self._painted(pixels, colour), 5)
        # Su punto es más ancho que los demás, que no llegan a 30 píxeles.
        width, height = self.window.surface.winfo_width(), self.window.surface.winfo_height()
        x, y = map(round, self.window._on_screen(skeleton.origin(2), width, height))
        rows = [3 * ((height - 1 - line) * width + x - 7) for line in range(y - 7, y + 8)]
        self.assertGreater(self._painted(b"".join(pixels[row : row + 45] for row in rows), viewer3d.CHOSEN_BONE_COLOUR), 45)
        self.window.bone_list.tree.selection_set(())
        self.assertEqual(self._painted(self._pixels(), viewer3d.CHOSEN_BONE_COLOUR), 0)

    def _written(self, pixels: bytes, bone: float) -> list[int]:
        """Las columnas con texto blanco, contadas desde el centro del hueso elegido."""
        width = self.window.surface.winfo_width()
        white = [place % width - bone for place in range(len(pixels) // 3) if pixels[3 * place : 3 * place + 3] == b"\xff" * 3]
        return sorted(round(column) for column in white if abs(column) > viewer3d.CHOSEN_POINT_SIZE / 2 + 1)

    def test_the_name_of_the_chosen_bone_goes_on_the_side_where_it_fits(self) -> None:
        skeleton = self._show_boned(boned_square())
        self.window.toggle_bones()
        self.window.bone_list.tree.selection_set("1")
        self.window.update()
        size = width, height = self.window.surface.winfo_width(), self.window.surface.winfo_height()
        margin = viewer3d.NAME_GAP + viewer3d.NAME_MARGIN[0]
        wide = self.window.name_font.measure("Tip")
        per_pixel = 2 * self.window.distance * math.tan(math.radians(viewer3d.FIELD_OF_VIEW / 2)) / height
        for target, side in ((20, 1), (width - 20, -1)):
            with self.subTest(side=side):
                # Se arrima el hueso a un borde, corrigiendo lo que cambia la perspectiva.
                for _ in range(4):
                    self.window._draw()
                    # Tras dibujar, las matrices activas son las de los huesos.
                    bone, _y = self.window._on_screen(skeleton.origin(1), *size)
                    self.window.pan = (self.window.pan[0] + (target - bone) * per_pixel, 0.0)
                self.window.redraw()
                pixels = self._pixels()
                self.assertAlmostEqual(bone, target, delta=2)
                columns = [side * column for column in self._written(pixels, bone)]
                self.assertGreater(len(columns), 20)
                self.assertGreaterEqual(min(columns), margin - 1)
                self.assertLessEqual(max(columns), margin + wide + 1)
        # El hueso sale de la vista, y con él su nombre.
        self.window.pan = (3 * self.window.radius, 0.0)
        self.window.redraw()
        pixels = self._pixels()
        self.assertIsNone(self.window._on_screen(skeleton.origin(1), *size))
        self.assertEqual(self._painted(pixels, viewer3d.CHOSEN_BONE_COLOUR), 0)

    def test_a_name_at_the_edge_of_the_view_is_not_cut(self) -> None:
        name, size = "Bone_WithQuiteALongNameIndeed_01", (400, 300)
        wide = self.window.name_font.measure(name) + 2 * viewer3d.NAME_MARGIN[0]
        for x, y in ((0.0, 0.0), (399.0, 0.0), (0.0, 299.0), (399.0, 299.0), (200.0, 150.0)):
            with self.subTest(x=x, y=y):
                left, top, right, bottom = self.window._name_box(name, (x, y), *size)
                self.assertEqual(right - left, wide)
                self.assertTrue(0 <= left and right <= size[0] and 0 <= top and bottom <= size[1])

    def test_nothing_covers_the_view_and_takes_its_clicks(self) -> None:
        # El nombre lo escribe OpenGL: un widget encima se quedaría los clics y la rueda.
        self._show_boned(boned_square())
        self.window.toggle_bones()
        self.window.bone_list.tree.selection_set("1")
        self.window.update()
        self.assertEqual(self.window.bone_list.chosen, 1)
        self.assertEqual(self.window.surface.winfo_children(), [])

    def test_hiding_the_bones_gives_back_the_same_image(self) -> None:
        g = self.window.context.gl
        # Este alfa pasa el recorte, pero se notaría si la mezcla se quedara activa.
        texture = make_dds_file(bc3_block(200, 200, [0] * 16, RED565, RED565, [0] * 16), fourcc=b"DXT5")
        for direct in (True, False):
            # Sin display lists se dibuja con los arrays: ahí se vería uno de color que sobrara.
            lists = mock.patch.object(g, "glGenLists", return_value=0) if direct else contextlib.nullcontext()
            image = prepare_texture("red", texture, TextureOptions(False, 2048), cutout=True)
            with lists:
                self._show_boned(boned_square(), TextureSet({"red": image}, 2))
            # Las dos vistas, antes de dibujar ningún hueso: después ya podrían llevar el fallo.
            before = {}
            for wireframe in (True, False):
                if self.window.wireframe != wireframe:
                    self.window.toggle_wireframe()
                before[wireframe] = self._pixels()
            for wireframe, plain in before.items():
                with self.subTest(direct=direct, wireframe=wireframe):
                    if self.window.wireframe != wireframe:
                        self.window.toggle_wireframe()
                    self.window.bones_button.invoke()
                    shown = self._pixels()
                    # Con uno elegido se dibujan además su punto y su nombre.
                    self.window.bone_list.tree.selection_set("1")
                    self.assertNotEqual(self._pixels(), shown)
                    self.window.bones_button.invoke()
                    self.assertEqual(self._pixels(), plain)
                    self.window.bone_list.tree.selection_set(())
                    self.assertGreater(self._painted(shown, viewer3d.USED_BONE_COLOUR), 30)
                    self.assertGreater(self._painted(shown, viewer3d.OTHER_BONE_COLOUR), 5)
                    # El modelo se atenúa: lo más claro se acerca al fondo, que tiene 15 de rojo.
                    # El margen es para el OpenGL por software, que redondea peor.
                    brightest = max(plain[0::3])
                    dimmed = collections.Counter(new for old, new in zip(plain[0::3], shown[0::3]) if old == brightest)
                    self.assertAlmostEqual(dimmed.most_common(1)[0][0], 0.6 * brightest + 0.4 * 15, delta=3)

    def test_a_skeleton_much_larger_than_the_model_is_drawn_whole(self) -> None:
        # Mirando hacia +Y, el nodo está 300 radios por detrás y algo más arriba.
        still = (0.0, 0.0, 0.0)
        self._show_boned(boned_square(Node("Tip", -1, (0.0, 600.0, 100.0), still)))
        self.window.yaw = self.window.pitch = 0.0
        self.window.toggle_bones()
        self.assertGreater(self._painted(self._pixels(), viewer3d.USED_BONE_COLOUR), 10)

    def test_the_bones_are_built_once_and_not_in_every_frame(self) -> None:
        with mock.patch("darkstractor.viewer3d.bone_arrays", wraps=viewer3d.bone_arrays) as build:
            self._show_boned(boned_square())
            self.window.toggle_bones()
            for _ in range(3):
                self.window.yaw += 10
                self._pixels()
        self.assertEqual(build.call_count, 1)

    def test_framing_does_not_count_the_bones(self) -> None:
        self._show_boned(boned_square())
        near = (self.window.center, self.window.radius)
        self._show_boned(boned_square(Node("Tip", -1, (0.0, 600.0, 100.0), (0.0, 0.0, 0.0))))
        self.window.frame()
        self.assertEqual((self.window.center, self.window.radius), near)

    def _bones_button(self) -> tuple[str, str]:
        button = self.window.bones_button
        return button.cget("text"), str(button.cget("state"))

    def test_the_bones_button_keeps_its_state_for_the_next_model(self) -> None:
        first, second, bare = boned_square(), boned_square(), boned_square(used=None)
        self.assertEqual(self._bones_button(), ("Show bones", "disabled"))
        self.window.show(first)
        self.assertEqual(self._bones_button(), ("Looking for bones…", "disabled"))
        self.window.set_skeleton(first, scene_skeleton(first, None, []))
        self.assertEqual(self._bones_button(), ("Show bones", "normal"))
        self.window.bones_button.invoke()
        self.assertEqual(self._bones_button(), ("Hide bones", "normal"))
        # En uno que no tiene no hay nada que ocultar, pero el siguiente los enseña.
        self._show_boned(bare)
        self.assertEqual(self._bones_button(), ("Show bones", "disabled"))
        self.window.show(second)
        self.assertEqual(self._bones_button(), ("Looking for bones…", "disabled"))
        self.assertEqual(self._painted(self._pixels(), viewer3d.USED_BONE_COLOUR), 0)
        self.window.set_skeleton(second, scene_skeleton(second, None, []))
        self.assertEqual(self._bones_button(), ("Hide bones", "normal"))
        self.assertGreater(self._painted(self._pixels(), viewer3d.USED_BONE_COLOUR), 30)

    def test_a_skeleton_that_comes_late_is_dropped(self) -> None:
        first, second = boned_square(), boned_square()
        late = scene_skeleton(first, None, [])
        self.window.show(first)
        self.window.show(second)
        self.window.set_skeleton(first, late)
        self.assertIsNone(self.window.skeleton)
        self.assertEqual(self._bones_button(), ("Looking for bones…", "disabled"))
        own = scene_skeleton(second, None, [])
        self.window.set_skeleton(second, own)
        self.window.set_skeleton(first, late)
        self.assertIs(self.window.skeleton, own)

    def test_texts_follow_the_language(self) -> None:
        self._show_boned(boned_square())
        set_language("es")
        self.window.apply_language()
        self.assertEqual(self.window.bones_button.cget("text"), "Mostrar huesos")
        self.window.toggle_bones()
        self.assertEqual(self.window.bones_button.cget("text"), "Ocultar huesos")
        self.assertEqual(self.window.frame_button.cget("text"), "Encuadrar")
        self.assertEqual(self.window.mode_button.cget("text"), "Alambre")
        self.assertEqual(self.window.texture_button.cget("text"), "Ocultar texturas")

    def _red_share(self, pixels: bytes) -> float:
        lit = [(pixels[i], pixels[i + 1], pixels[i + 2]) for i in range(0, len(pixels), 3) if pixels[i] > 40]
        red = [pixel for pixel in lit if pixel[0] > 2 * pixel[1] + 10 and pixel[0] > 2 * pixel[2] + 10]
        return len(red) / max(len(lit), 1)

    def test_draws_the_colour_texture_both_compressed_and_decoded(self) -> None:
        model = parse_model(
            make_model([make_submesh(skinned=False, positions=SQUARE, indices=SQUARE_INDICES, material="Stone")])
        )
        texture = make_dds_file(solid_bc1(RED565, 1))
        supported = self.window.texture_options()
        for compressed in sorted({False, supported.compressed}):
            with self.subTest(compressed=compressed):
                options = TextureOptions(compressed, supported.max_side)
                image = prepare_texture("red", texture, options, cutout=False)
                self.assertEqual(bool(image.compressed_format), compressed)
                self.window.show(scene_from_model("square.2", model), TextureSet({"stone": image}, 1))
                self.assertIn("1 of 1 materials with texture", self.window.info_var.get())
                self.assertGreater(self._red_share(self._pixels()), 0.9)
                self.window.toggle_textures()
                self.assertLess(self._red_share(self._pixels()), 0.1)
                self.window.toggle_textures()


class TextureTests(unittest.TestCase):
    def test_compressed_textures_go_as_they_are(self) -> None:
        # Dos niveles: 8x8 en verde y 4x4 en rojo.
        texture = make_dds_file(solid_bc1(0x07E0, 4) + solid_bc1(RED565, 1), width=8, height=8, mipmaps=2)
        image = prepare_texture("green", texture, TextureOptions(True, 2048), cutout=False)
        self.assertEqual(image.compressed_format, gl.GL_COMPRESSED_RGB_S3TC_DXT1_EXT)
        self.assertEqual((image.width, image.height), (8, 8))
        self.assertEqual(image.data, solid_bc1(0x07E0, 4))
        smaller = prepare_texture("green", texture, TextureOptions(True, 4), cutout=False)
        self.assertEqual((smaller.width, smaller.height, smaller.data), (4, 4, solid_bc1(RED565, 1)))

    def test_without_s3tc_the_texture_is_decoded(self) -> None:
        image = prepare_texture("red", make_dds_file(solid_bc1(RED565, 1)), TextureOptions(False, 2048), cutout=True)
        self.assertEqual(image.compressed_format, 0)
        self.assertEqual(image.data[:3], b"\xff\x00\x00")
        self.assertEqual(len(image.data), 4 * 4 * 3)
        self.assertFalse(image.cutout)

    def test_alpha_cuts_only_where_the_material_says_so(self) -> None:
        block = bc3_block(255, 0, [1] * 8 + [0] * 8, RED565, RED565, [0] * 16)
        texture = make_dds_file(block, fourcc=b"DXT5")
        for compressed in (True, False):
            with self.subTest(compressed=compressed):
                options = TextureOptions(compressed, 2048)
                self.assertTrue(prepare_texture("hair", texture, options, cutout=True).cutout)
                self.assertFalse(prepare_texture("wall", texture, options, cutout=False).cutout)
        self.assertTrue(uses_cutout({"ShaderName": "d2_character_2sided"}))
        self.assertTrue(uses_cutout({"ShaderName": "diffspec_norm_1bit"}))
        self.assertFalse(uses_cutout({"ShaderName": "diffspec_norm_normdetail"}))
        self.assertFalse(uses_cutout({}))


class TextureLookupTests(LanguageMixin, unittest.TestCase):
    """Material → .bmat → DiffuseMap1 → DDS, en el paquete o en toda la instalación."""

    def _package(self, name: str, members: list[tuple[int, bytes, bytes]], variant: int = 0) -> tuple[Entry, list[Entry]]:
        source = SCRATCH / f"{name}.upak"
        self.addCleanup(source.unlink, missing_ok=True)
        source.write_bytes(make_obp(members, variant=variant))
        segment = Entry(f"{name}.", 0, source.stat().st_size, source, "upak-segment")
        return segment, list_obp_members(segment)

    def _model(self) -> bytes:
        return make_model(
            [make_submesh(skinned=True, positions=SQUARE, indices=SQUARE_INDICES, material="Base_MaskA01", bones=(("Bone_Head", 1),))]
        )

    def test_finds_material_and_texture_in_the_same_package(self) -> None:
        for variant in (0, 1):
            with self.subTest(variant=variant):
                segment, members = self._package(
                    f"texturas_{variant}",
                    [
                        (2, b"death_head", self._model()),
                        (5, b"Base_MaskA01", make_bod(sample_material())),
                        (6, b"Base_Mask_Diff", make_dds_file(solid_bc1(RED565, 1))),
                    ],
                    variant,
                )
                scene = load_scene(members[0])
                found = load_textures(scene, members[0], [], TextureOptions(True, 2048))
                self.assertEqual(found.materials, 1)
                self.assertEqual(sorted(found.by_material), ["base_maska01"])
                self.assertEqual(found.by_material["base_maska01"].name, "base_mask_diff")
                # d2_character recorta por alfa, pero esta DXT1 no tiene.
                self.assertFalse(found.by_material["base_maska01"].cutout)

    def test_looks_in_the_rest_of_the_installation(self) -> None:
        model_segment, members = self._package("texturas_modelo", [(2, b"death_head", self._model())])
        shared_segment, _shared = self._package(
            "texturas_comunes",
            [
                (5, b"Base_MaskA01", make_bod(sample_material())),
                (6, b"Base_Mask_Diff", make_dds_file(solid_bc1(RED565, 1))),
            ],
        )
        archives = [Archive("test.upak", shared_segment.source, "upak", [model_segment, shared_segment])]
        scene = load_scene(members[0])
        self.assertEqual(load_textures(scene, members[0], [], TextureOptions(True, 2048)).found, 0)
        found = load_textures(scene, members[0], archives, TextureOptions(False, 2048))
        self.assertEqual(found.found, 1)
        self.assertEqual(found.by_material["base_maska01"].data[:3], b"\xff\x00\x00")

    def test_the_normal_map_only_comes_when_asked_for(self) -> None:
        _segment, members = self._package(
            "texturas_normales",
            [
                (2, b"death_head", self._model()),
                (5, b"Base_MaskA01", make_bod(sample_material())),
                (6, b"Base_Mask_Diff", make_dds_file(solid_bc1(RED565, 1))),
                (6, b"base_mask_norm", make_dds_file(solid_bc1(0x841F, 1))),
            ],
        )
        scene = load_scene(members[0])
        found = find_textures(scene, members[0], [])
        self.assertEqual(sorted(found.files), ["base_mask_diff"])
        self.assertIsNone(found.materials["base_maska01"].normal)
        found = find_textures(scene, members[0], [], normals=True)
        self.assertEqual(sorted(found.files), ["base_mask_diff", "base_mask_norm"])
        look = found.materials["base_maska01"]
        self.assertEqual((look.colour, look.normal, look.cutout, look.two_sided), ("base_mask_diff", "base_mask_norm", True, False))


class CliColumnsTests(LanguageMixin, unittest.TestCase):
    """Las columnas de la CLI se alinean por columnas de terminal, no por caracteres."""

    def test_display_width_counts_wide_characters_twice(self) -> None:
        self.assertEqual(cli.display_width("dds"), 3)
        self.assertEqual(cli.display_width("模型"), 4)
        self.assertEqual(cli.display_width("类型 13"), 7)
        self.assertEqual(cli.display_width("："), 2)
        # Una marca combinante no ocupa columna propia.
        self.assertEqual(cli.display_width("e\u0301"), 1)

    def test_pad_fills_up_to_the_width_and_never_cuts(self) -> None:
        self.assertEqual(cli.pad("模型", 6), "模型  ")
        self.assertEqual(cli.display_width(cli.pad("模型", 16)), 16)
        self.assertEqual(cli.pad("animation", 4), "animation")

    def test_members_rows_line_up_in_every_language(self) -> None:
        # El nombre del miembro empieza en la misma columna sea cual sea el
        # idioma y el tipo, también con un tipo traducido al chino.
        name = "media/characters/death/death.2"
        starts = set()
        for language in SUPPORTED_LANGUAGES:
            set_language(language)
            for kind in ("obp-model", "obp-dds", "obp-type-13"):
                with self.subTest(language=language, kind=kind):
                    line = cli.member_line(kind, 381_859, name)
                    self.assertTrue(line.endswith(name))
                    starts.add(cli.display_width(line[: -len(name)]))
        # Tipo en 16 columnas, un espacio, tamaño en 10 y dos espacios.
        self.assertEqual(starts, {16 + 1 + 10 + 2})

    def test_scan_rows_keep_their_columns(self) -> None:
        line = cli.archive_line("media.upak", "upak", 1138, 7_150_000_000)
        self.assertEqual(line, f"{'media.upak':24} {'upak':8} {1138:7}  {cli.human_size(7_150_000_000):>10}")


if __name__ == "__main__":
    unittest.main()
