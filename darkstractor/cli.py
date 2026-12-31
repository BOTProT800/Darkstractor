# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

from __future__ import annotations

import argparse
import codecs
import sys
import unicodedata
from pathlib import Path, PurePosixPath

from . import __version__
from .clips import Clip, choose_named
from .errors import DarkstractorError
from .export_glb import TEXTURE_MAX_SIDE, TEXTURE_SIDES, export_glbs, find_animations
from .gui import DEFAULT_GAME, MODEL_KINDS
from .i18n import SUPPORTED_LANGUAGES, get_language, resolve_language, set_language, t
from .models import Archive, Entry
from .settings import load_settings, parse_scale
from .service import (
    ensure_free_space,
    estimate_output_bytes,
    extract_entries,
    human_size,
    kind_label,
    list_obp_members,
    scan_game,
)


def use_utf8_when_redirected() -> None:
    """Escribe en UTF-8 la salida que no va a una consola.

    En la consola de Windows Python ya escribe en Unicode, pero si la salida va
    a un archivo o a una tubería usa la página de códigos del sistema (cp1252
    en Europa y América), que no tiene ideogramas: un texto en chino lanzaría
    ``UnicodeEncodeError`` en mitad de la extracción. Cada flujo conserva su
    manejo de errores, porque ``reconfigure`` lo devolvería a "strict".
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        encoding = getattr(stream, "encoding", None)
        if reconfigure is None or not encoding or codecs.lookup(encoding).name == "utf-8":
            continue
        reconfigure(encoding="utf-8", errors=stream.errors)


def display_width(text: str) -> int:
    """Columnas que ocupa ``text`` en una terminal.

    Los ideogramas y las formas de ancho completo ocupan dos columnas, y las
    marcas combinantes ninguna. ``str.ljust`` y ``{:16}`` cuentan caracteres,
    así que un tipo en chino descuadraba las columnas que van detrás.
    """
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def pad(text: str, width: int) -> str:
    """``text`` con espacios a la derecha hasta ocupar ``width`` columnas."""
    return text + " " * max(0, width - display_width(text))


def archive_line(name: str, kind: str, entries: int, size: int) -> str:
    """Una fila de ``scan``."""
    return f"{pad(name, 24)} {pad(kind, 8)} {entries:7}  {human_size(size):>10}"


def member_line(kind: str, size: int, name: str) -> str:
    """Una fila de ``members``: el tipo va en el idioma activo."""
    return f"{pad(kind_label(kind), 16)} {human_size(size):>10}  {name}"


def clip_line(clip: Clip) -> str:
    """Una fila de ``clips``: lo primero es el nombre, tal como lo pide ``--clips``."""
    kind = f"  ({t('export.clips_additive')})" if clip.additive else ""
    return f"{pad(clip.name, 44)} {clip.seconds:7.2f} s  {clip.folder}{kind}"


def initial_language(argv: list[str] | None = None) -> str:
    """Idioma con el que se construye la CLI: ``--lang``, lo guardado o inglés.

    argparse fija los textos de ayuda al construir el parser, así que ``--lang``
    hay que leerlo antes, con un parser mínimo que no valida nada: un valor
    inválido lo rechaza después el parser de verdad, con su mensaje de error.
    """
    early = argparse.ArgumentParser(add_help=False)
    early.add_argument("--lang", nargs="?")
    known, _rest = early.parse_known_args(argv)
    if known.lang in SUPPORTED_LANGUAGES:
        return known.lang
    return resolve_language(load_settings().get("language"))


def scale_argument(text: str) -> float:
    scale = parse_scale(text)
    if scale is None:
        raise argparse.ArgumentTypeError(t("cli.bad_scale"))
    return scale


def find_models(archives: list[Archive], archive: str | None, package: str, name: str) -> list[Entry]:
    """Los ``.2`` y ``.o3d`` de los paquetes que coinciden con los filtros."""
    found: list[Entry] = []
    for container in archives:
        if archive and container.name.casefold() != archive.casefold():
            continue
        for entry in container.entries:
            if entry.kind != "upak-segment" or package.casefold() not in entry.name.casefold():
                continue
            try:
                members = list_obp_members(entry)
            except DarkstractorError:
                continue
            found.extend(
                member
                for member in members
                if member.kind in MODEL_KINDS and name.casefold() in PurePosixPath(member.name).name.casefold()
            )
    return found


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="darkstractor", description=t("cli.description"))
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--lang", choices=tuple(SUPPORTED_LANGUAGES), help=t("cli.lang_help"))
    subparsers = parser.add_subparsers(dest="command")

    scan = subparsers.add_parser("scan", help=t("cli.scan_help"))
    scan.add_argument("--game", type=Path, default=DEFAULT_GAME)

    members = subparsers.add_parser("members", help=t("cli.members_help"))
    members.add_argument("--game", type=Path, default=DEFAULT_GAME)
    members.add_argument("--archive", default="media.upak")
    members.add_argument("--filter", required=True, help=t("cli.members_filter_help"))

    extract = subparsers.add_parser("extract", help=t("cli.extract_help"))
    extract.add_argument("--game", type=Path, default=DEFAULT_GAME)
    extract.add_argument("--output", type=Path, required=True)
    extract.add_argument("--archive", help=t("cli.archive_help"))
    extract.add_argument("--filter", default="", help=t("cli.filter_help"))
    extract.add_argument("--inner-filter", help=t("cli.inner_filter_help"))
    extract.add_argument("--raw", action="store_true", help=t("cli.raw_help"))
    extract.add_argument("--png", action="store_true", help=t("cli.png_help"))
    extract.add_argument("--overwrite", action="store_true")
    extract.add_argument(
        "--skip-space-check",
        action="store_true",
        help=t("cli.skip_space_help"),
    )

    glb = subparsers.add_parser("glb", help=t("cli.glb_help"))
    glb.add_argument("--game", type=Path, default=DEFAULT_GAME)
    glb.add_argument("--output", type=Path, required=True)
    glb.add_argument("--archive", help=t("cli.archive_help"))
    glb.add_argument("--filter", required=True, help=t("cli.glb_filter_help"))
    glb.add_argument("--inner-filter", default="", help=t("cli.glb_inner_help"))
    glb.add_argument("--scale", type=scale_argument, default=1.0, help=t("cli.scale_help"))
    glb.add_argument(
        "--texture-size",
        type=int,
        choices=TEXTURE_SIDES,
        default=TEXTURE_MAX_SIDE,
        help=t("cli.side_help", side=TEXTURE_MAX_SIDE),
    )
    glb.add_argument("--clips", action="append", metavar="NAME", help=t("cli.glb_clips_help"))
    glb.add_argument("--overwrite", action="store_true")

    clips = subparsers.add_parser("clips", help=t("cli.clips_help"))
    clips.add_argument("--game", type=Path, default=DEFAULT_GAME)
    clips.add_argument("--archive", help=t("cli.archive_help"))
    clips.add_argument("--filter", required=True, help=t("cli.glb_filter_help"))
    clips.add_argument("--inner-filter", default="", help=t("cli.clips_inner_help"))

    return parser


def main(argv: list[str] | None = None) -> int:
    use_utf8_when_redirected()
    set_language(initial_language(argv))
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        from .gui import main as gui_main

        gui_main(get_language())
        return 0
    try:
        archives = scan_game(args.game)
        if args.command == "scan":
            for archive in archives:
                size = archive.path.stat().st_size if archive.path.is_file() else sum(entry.size for entry in archive.entries)
                print(archive_line(archive.name, archive.kind, len(archive.entries), size))
            return 0

        if args.command == "members":
            found = False
            for archive in archives:
                if archive.name.casefold() != args.archive.casefold():
                    continue
                for entry in archive.entries:
                    if entry.kind != "upak-segment" or args.filter.casefold() not in entry.name.casefold():
                        continue
                    found = True
                    print(f"[{entry.name}]")
                    for member in list_obp_members(entry):
                        print(member_line(member.kind, member.size, member.name))
            if not found:
                parser.error(t("cli.no_package"))
            return 0

        if args.command in ("glb", "clips"):
            models = find_models(archives, args.archive, args.filter, args.inner_filter)
            if not models:
                parser.error(t("cli.no_models"))

        if args.command == "clips":
            found = False
            for model in models:
                clips = [clip for part in find_animations([model], archives) for clip, _size in part]
                if clips:
                    found = True
                    print(f"[{model.name}]")
                    print(*map(clip_line, clips), sep="\n")
            if not found:
                raise DarkstractorError(t("cli.no_clips"))
            return 0

        if args.command == "glb":
            batch = export_glbs(
                models,
                archives,
                args.output,
                policy="overwrite" if args.overwrite else "rename",
                scale=args.scale,
                max_side=args.texture_size,
                clips=choose_named(args.clips, archives) if args.clips else None,
                log=print,
            )
            if batch.failed and not batch.written:
                raise DarkstractorError(t("cli.glb_none", count=len(batch.failed)))
            print(t("cli.done", count=len(batch.written)))
            return 0

        selected = []
        for archive in archives:
            if args.archive and archive.name.casefold() != args.archive.casefold():
                continue
            selected.extend(entry for entry in archive.entries if args.filter.casefold() in entry.name.casefold())
        if not selected:
            parser.error(t("cli.no_entry"))
        if args.inner_filter:
            inner = []
            for entry in selected:
                if entry.kind != "upak-segment":
                    continue
                try:
                    members = list_obp_members(entry)
                except DarkstractorError:
                    continue
                inner.extend(
                    member
                    for member in members
                    if args.inner_filter.casefold() in member.name.casefold()
                )
            selected = inner
            if not selected:
                parser.error(t("cli.no_inner"))
        if not args.skip_space_check:
            try:
                ensure_free_space(
                    args.output, estimate_output_bytes(selected, auto_unpack=not args.raw, png=args.png)
                )
            except DarkstractorError as exc:
                # La reserva multiplica por 3 lo empaquetado porque zlib puede
                # expandirse mucho. Es deliberadamente pesimista, así que tiene
                # que poder ignorarse en vez de bloquear una extracción viable.
                raise DarkstractorError(t("cli.space_hint", error=exc)) from exc
        results = extract_entries(
            selected,
            args.output,
            auto_unpack=not args.raw,
            png=args.png,
            policy="overwrite" if args.overwrite else "rename",
            log=print,
        )
        print(t("cli.done", count=len(results)))
        return 0
    except DarkstractorError as exc:
        parser.exit(2, f"error: {exc}\n")
