# Darkstractor

A graphical Python tool for exploring and extracting the contents of
**Darksiders II Deathinitive Edition** on Windows.

Darkstractor only reads. It never writes inside the game installation: every resource comes
out into the output folder you pick, and the game files are left exactly as they were.

## Features

- Reads `manifest.bin` and handles Deathinitive's 64-bit offsets.
- Indexes `media.upak` and `maps.upak`, preserving names and folders.
- Reads the internal table of Deathinitive OBP files and splits their resources out with names
  and types.
- Extracts DDS, O3D, `.2` models, BMAT, ANM, BNK, SMF, LOC, fonts and auxiliary formats directly.
- Automatically decompresses Scaleform `.zgfx` resources to `.gfx`.
- Reads the packages that ship only hashes, with no name table: their members still come out
  split, typed and in order, named `archivo_00000` and upwards.
- Handles the variant that compresses every member into its own zlib chunk, used by the large
  packages such as `armor` and `weapons`. Extracting from those seeks straight to the chosen
  member instead of walking the whole payload.
- Splits the `.wem` audio embedded in Wwise SoundBanks into a folder next to each `.bnk`, which
  is kept.
- When a variant has no usable table, recovers the whole `.bod` through zlib.
- Recovers the zlib streams of `anim_streams.upak` without depending on offzip.
- Copies `.bik` videos, subtitles and auxiliary files.
- Previews DDS textures inside the interface, without extracting them: DXT1, DXT3, DXT5, BC4,
  BC5 and the uncompressed layouts, with colour, opaque and alpha-only views.
- Understands the `.2` model geometry — submeshes, materials, bone palettes and vertex streams —
  and the BOD property trees of `.o3d` objects and `.bmat` materials. Every model under `media/`
  is read; the `.2` files under `maps/` use other variants and are not.
- Converts every extracted `.2` model to Wavefront OBJ, with a `.mtl` that points to the colour
  texture of each material, so it opens in Blender or any other 3D tool.
- Shows `.2` models and `.o3d` objects in a 3D viewer inside the interface, drawn with OpenGL
  through `ctypes`: rotate, pan and zoom with the mouse, solid or wireframe, and every part can
  be hidden. An `.o3d` is assembled as the game does it, each static piece moved onto its node,
  and every material wears its colour texture, found through its `.bmat`.
- Includes search, multiple selection, cancellation and safe policies for duplicate files.
- Interface, command line and messages in English, Spanish or Simplified Chinese, switchable
  while it runs.
- Requires no QuickBMS, no offzip and no external Python packages.

## Quick start

Requires Python 3.10 or later. In this folder run:

```powershell
python run_darkstractor.py
```

On Windows you can also double-click `Darkstractor.pyw` to start without an extra console.

If you would rather not install Python at all, download `Darkstractor.exe` from the
[Releases](https://github.com/BOTProT800/Darkstractor/releases) page and run it: it is built from
[darkstractor.spec](darkstractor.spec) and carries its own Python runtime. The
`THIRD-PARTY-NOTICES.txt` published next to it lists the third-party software inside the
executable, the exact versions and their licenses.

The default path already points to:

```text
C:\Program Files (x86)\Steam\steamapps\common\Darksiders II Deathinitive Edition
```

1. Press **Scan**.
2. Pick a container on the left.
3. Filter or select resources in the list on the right.
4. Press **Open package** — or double-click — to view and select its DDS files, models,
   materials and other internal files.
5. Double-click a DDS, a `.2` model or an `.o3d` object — or select it and press **View** — to
   look at it before deciding. A texture opens on a reduced version; **Full detail** decodes it
   at up to 2048 px. A model or an object opens in the 3D viewer: the left button rotates it,
   the right button pans, the wheel zooms, **Frame** brings it back into view, **Wireframe**
   shows its triangles, **Hide textures** leaves it in plain grey, and each part on the right
   can be ticked off to hide it.
6. Choose the output folder and press **Extract selection**.

The **Split internal resources** option extracts each member under its own name. Turning it off
keeps the secondary segments as `.obp`.

The interface starts in English. The **Language** selector in the top-right corner switches it
to Spanish or Simplified Chinese (简体中文) at once, without restarting, and the choice is
remembered. On the command line, `--lang en`, `--lang es` or `--lang zh-Hans` goes before the
subcommand and overrides the saved choice for that run. The language never changes what an
extraction produces: file and folder names stay the same in all of them. In Chinese the
interface uses Microsoft YaHei UI, a font that comes with Windows.

## Command line

Inventory:

```powershell
python -m darkstractor scan
```

Extract resources whose name contains `death`:

```powershell
python -m darkstractor extract --output .\extraction --archive media.upak --filter death
```

Inspect the contents of a package without extracting it:

```powershell
python -m darkstractor members --archive media.upak --filter ui_buttons_pc
```

Extract only one specific internal resource:

```powershell
python -m darkstractor extract --output .\extraccion --archive media.upak --filter ui_buttons_pc --inner-filter button_caps.dds
```

Use `--raw` to keep UPAK segments as `.obp`, and `--overwrite` to overwrite existing files. By
default, duplicates get a numeric suffix.

Help, messages and errors in Spanish:

```powershell
python -m darkstractor --lang es --help
```

Or in Simplified Chinese:

```powershell
python -m darkstractor --lang zh-Hans --help
```

## What each container produces

- `media.upak`, `maps.upak` → named internal resources; the whole `.bod` when the variant has no
  table, or the raw `.obp`.
- Type 1 → `.o3d`; type 2 → native `.2` model plus `<name>.obj` and `<name>.mtl` next to it;
  type 4 → collision data (sometimes a Havok tagfile); type 5 → `.bmat`; type 6 → `.dds`.
- Type 8 → `.anm`; type 9 → `.bnk`; type 12 → `.gfx`; types 11/15/20 → `.smf`, `.sam` and `.loc`.
- `anim_streams.upak` → numbered zlib streams; the extension identifiable from the header is
  preserved.
- Type 9 → the `.bnk` itself plus `<name>_wem/<id>.wem` with the audio it carries inside.
- `video` → exact `.bik` and `.sub` copies.
- `scripts.obsp`, `worlds.bin`, `worldnodes32.bin`, `worldnodes64.bin` → exact copies; each one
  is listed as its own container, under its real name.

## Known limitations

- The 3D viewer needs OpenGL, which every Windows has: with a graphics driver it uses the card,
  and without one Microsoft's software renderer, which is slow on large scenery. If no context
  can be created at all, the viewer says so and suggests extracting the model to get its OBJ.
  It shows the rest pose, without animations, and an `.o3d` only draws the meshes that live in
  its own package: the rest are counted under the view.
- The viewer only uses the colour texture: no normal, specular or emissive maps, no blending
  and no shader effects, so ghosts, fire and other effects look solid. Alpha only cuts holes
  in the character shaders, where it is a mask (hair, capes, cloth). When the graphics driver
  has no S3TC, the textures are decoded in Python at up to 512 px, as in the preview. The first
  model whose material or texture lives in another package builds a name index of the whole
  installation, which takes a second or two.
- Models come out as `.2` and as OBJ, in their rest pose: OBJ has no skeleton, so bones,
  weights and animations are not carried over, and there is no FBX or GLB export. Static meshes
  are written in the space of the node they hang from, as the `.2` stores them: a model made of
  several pieces that its `.o3d` moves into place — gibs, about a quarter of the scenery — comes
  out with those pieces stacked at the origin. Characters, weapons and most objects are not
  affected.
- The `.mtl` names the colour texture as a `.dds` file in the same folder. It is found there when
  the texture lives in the same package as the model and that package was extracted too;
  otherwise extract the texture by name. The `.2` files under `maps/` are not converted.
- `.wem` files stay in the original Wwise format. To interpret them by event or to play dynamic
  music, wwiser and vgmstream are recommended.
- The preview draws DDS textures only, and never above 2048 px on a side: larger textures (the
  game goes up to 4096 px) are shown reduced, though they are extracted whole. It does not read
  the DX10 variant (BC6H, BC7), which none of the game's textures uses. Lightmaps, normal maps
  and masks are shown as stored, so many of them do not look like pictures.
- The Simplified Chinese translation is a draft that no native speaker has reviewed yet.
  Corrections are welcome; the terms it uses are listed at the top of
  `darkstractor/locales/zh_hans.py`, so that a fix can keep them consistent.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Changelog

Notable changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## Credits

This repository distributes no third-party code or binaries: everything tracked here is original
work and uses only the Python standard library. What does come from outside is **knowledge about
the game's formats**, and that has to be acknowledged.

The readers for `manifest.bin` and OBPK are original implementations, but they derive from
descriptions published by other people: the QuickBMS scripts for Darksiders and Darksiders II
(http://quickbms.aluigi.org), the information about the manifest that those scripts credit to
DS2extract, and the ZenHAX thread that documented the later versions of the format. The zlib
stream sweep over `anim_streams.upak` was inspired by the behaviour of offzip, though it does
not use it.

Several of those sources credit no author anywhere verifiable; in `CREDITS.md` they are marked
as pending identification rather than attributed to someone by guesswork.

The full list — authors, sources, licenses, where each one was verified, and what it
contributed — lives in [CREDITS.md](CREDITS.md). It is not repeated here so the two cannot drift
apart.

## License

Darkstractor is released under the **MIT License**. The full text is in [LICENSE](LICENSE).

Copyright (c) 2026 BOTProT800

In short: you may use, copy, modify and redistribute this code, including commercially, as long
as you keep the copyright notice and the license text. The software comes with no warranty of
any kind.

This license covers **only Darkstractor's own code**. The third-party tools and sources cited in
[CREDITS.md](CREDITS.md) keep theirs. Darksiders II Deathinitive Edition, its files and its
assets belong to their respective owners: this project distributes no game content.
