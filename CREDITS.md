# Credits

Darkstractor is original work by **BOTProT800**, released under the MIT License
(see [LICENSE](LICENSE)). This file records everything of external origin that shaped the
project, following the policy written in [AGENTS.md](AGENTS.md).

Each entry states whether the component **is redistributed inside this repository** or is
**only detected on the system or consulted outside it**, and where its license was verified.

## Redistribution status

**This repository redistributes no third-party binaries or code.** Verified on 2026-08-26,
re-checked on 2026-08-27, on 2026-11-01, on 2026-11-27 and again on 2026-12-16, through three
separate checks:

- `git ls-files` across the whole tree: every tracked file is original code, documentation or
  configuration. There is no `vendor/` or `tools/` directory, and no binaries.
- [.gitignore](.gitignore): its only inclusion exception is `!tests/.tmp/.gitkeep`. There are no
  rules of the form `!path/something.exe` forcing an executable to be tracked.
- [pyproject.toml](pyproject.toml): `dependencies = []`. Every `import` in the package resolves
  to the Python standard library (`zlib`, `struct`, `tkinter`, `pathlib`, `threading`, `shutil`,
  `argparse`, `ctypes`...).
- The 3D viewer added on 2026-11-27 calls `user32.dll`, `gdi32.dll` and `opengl32.dll` through
  `ctypes`. They are part of Windows, loaded from the system at run time: nothing of them is
  tracked or shipped, and the graphics driver behind `opengl32.dll` is the user's own.

**The releases do redistribute third-party binaries.** From `0.5.0` on, each GitHub release
attaches `Darkstractor.exe`, which embeds the CPython runtime, with the libraries of its Windows
build, and PyInstaller's bootloader. None of it is tracked here: [darkstractor.spec](darkstractor.spec)
takes it from the build machine and writes `THIRD-PARTY-NOTICES.txt` with the exact versions, the
embedded binaries and their license texts, which ships inside the executable and next to it in
the release. See [CPython Windows runtime](#cpython-windows-runtime) and [PyInstaller](#pyinstaller).

No third-party code is linked or combined with our own in the tree, and the choice of the MIT
License conflicts with no external license, neither there nor in the released executable: its
components are under permissive licenses or, for the bootloader, under the exception that
allows it.

## Tools

### QuickBMS

- **Author(s):** **Luigi Auriemma** (`aluigi`). Checked on 2026-11-01: his own site publishes the
  tool and its scripts under that name, and the official manual carries it too. The earlier
  reticence here is lifted because the source itself states the real name; it is not inferred
  from the handle.
- **Source:** http://quickbms.aluigi.org (cited in the header of all three `.bms` scripts);
  manual at http://aluigi.altervista.org/papers/quickbms.txt
- **License:** **GPL-2.0**, checked on 2026-11-01 in the official manual, which calls it "open
  source under the GPL 2.0 license" and adds that the unmodified `quickbms.exe` may be
  distributed freely, while reusing or modifying its source requires the same or a compatible
  open-source license. Corroborated by the Arch Linux AUR package (`license=('GPL2')`).
  **Consequence for this project: its source code can never be absorbed here**, since that would
  force Darkstractor to be relicensed under the GPL. The tool is neither shipped nor invoked, so
  nothing is owed today.
- **Verified in:** nothing verifiable in the repo; the evidence is external — the official manual
  cited above, plus the URL in the headers of `darksiders.bms`, `darksiders2.bms` and
  `darksiders2_pck.bms` (commit `289318a`).
- **Redistribution:** **No.** The QuickBMS executable was never included. Only three `.bms`
  scripts written for it were, and they have been removed (see [History](#history)).
- **Added:** 2026-08-22 · **Removed from the tree:** 2026-08-25 (`c93ed7f`)
- **Use:** consulted as a reference. Never invoked at runtime.
- **Modified?:** No.
- **What it gave us:** its scripts described the structure of the game's containers and were the
  starting point for writing our own readers in Python. The project no longer needs it: the
  README says so explicitly and the code confirms it.

### offzip

- **Author(s):** not stated in the repository. Referred to by name only.
- **Source:** no URL cited in the repository.
- **License:** **Unknown — needs verification.**
- **Verified in:** nothing verifiable in the repo. It is named in the README (lines 18 and 28)
  and its behaviour is cited as a reference in the comment inside `recover_all_zlib`, in
  [darkstractor/service.py](darkstractor/service.py).
- **Redistribution:** **No.** It is not invoked as a process either.
- **Added:** 2026-08-22 (mentioned in the first commit)
- **Use:** consulted as a behavioural reference.
- **Modified?:** Not applicable.
- **What it gave us:** its policy of continuing the scan instead of aborting when it hits a
  corrupt zlib stream was mirrored in the `anim_streams.upak` sweep, implemented from scratch in
  [darkstractor/formats/zlib_stream.py](darkstractor/formats/zlib_stream.py) using the standard
  library's `zlib` module.

### wwiser and vgmstream

- **Author(s):** not stated in the repository.
- **Source:** no URL cited in the repository.
- **License:** **Unknown — needs verification.** It does not apply to this project while they
  are merely recommended.
- **Verified in:** nothing verifiable in the repo; only the README recommendation (line 176).
- **Redistribution:** **No.** They are neither bundled nor invoked.
- **Added:** 2026-08-22
- **Use:** cited as tools recommended to the end user.
- **Modified?:** Not applicable.
- **What it gave us:** they are the recommended route for interpreting the `.wem` files that
  Darkstractor extracts, a task this project does not cover.

### GitHub Actions: `actions/checkout`, `actions/setup-python`, `actions/upload-artifact`

- **Author(s):** GitHub, Inc.
- **Source:** https://github.com/actions/checkout, https://github.com/actions/setup-python and
  https://github.com/actions/upload-artifact (pinned at `v4`, `v5` and `v4` in
  [.github/workflows/tests.yml](.github/workflows/tests.yml) and
  [.github/workflows/release.yml](.github/workflows/release.yml)). The release workflow also
  calls the GitHub CLI (`gh`), which comes preinstalled on the runner image.
- **License:** declared as MIT in each upstream repository. **Needs verification** against those
  `LICENSE` files before any of their code is ever copied here.
- **Verified in:** nothing verifiable in the repo. Only the two `uses:` lines of the workflow
  reference them; no copy of their code or license exists in this tree.
- **Redistribution:** **No.** They run on GitHub's infrastructure during CI. Nothing from them is
  tracked here, and they do not ship with Darkstractor.
- **Added:** 2026-08-31
- **Where it is used:** [.github/workflows/tests.yml](.github/workflows/tests.yml) and
  [.github/workflows/release.yml](.github/workflows/release.yml)
- **Use:** invoked as CI steps. Not consulted as a reference and not adapted.
- **Modified?:** No.
- **What it gave us:** they check out the repository and install the Python matrix (3.10 to 3.13)
  on which the test suite runs. They touch none of Darkstractor's code and impose no obligation
  on what it distributes, since the released artifact never contains them.

### Blender

- **Author(s):** the Blender Foundation and the Blender contributors.
- **Source:** https://www.blender.org/
- **License:** **GNU GPL** (GPL-3.0-or-later as a whole). It does not reach this project: it only opened the files that
  Darkstractor writes.
- **Verified in:** nothing verifiable in the repo; read on 2026-12-29 in `license/license.md` of the
  installed 5.3.1.
- **Redistribution:** **No.** It is neither bundled nor invoked by Darkstractor.
- **Added:** 2026-12-29
- **Where it is used:** nowhere in the tree; it checked the output of
  [darkstractor/export_glb.py](darkstractor/export_glb.py).
- **Use:** run by hand to import exported GLB files, compare every vertex, at rest and at several
  moments of their animations, with where the game's own data puts it, and render their textures
  under a light.
- **Modified?:** No.
- **What it gave us:** the proof that the axes, the winding, the skeletons, the animations and the
  relief of the normal maps of the GLB export are right in a program other people use.

### PyInstaller

- **Author(s):** the PyInstaller Development Team.
- **Source:** https://github.com/pyinstaller/pyinstaller
- **License:** **GPL-2.0-or-later WITH a bootloader exception**, confirmed on 2026-11-27 for
  **PyInstaller 6.22.3**: its `COPYING.txt` gives "unlimited permission to link or embed
  compiled bootloader and related files into combinations with other programs" and to
  distribute them, and says the bootloader files are also under Apache-2.0. The exception is
  what allows the bootloader to be linked into an application that is not GPL; without it,
  shipping the executable would drag Darkstractor into the GPL. Since 2026-12-16 the release
  workflow pins this version (`pyinstaller==6.22.3`) and the notice of each release names it;
  moving the pin means repeating this check first.
- **Verified in:** nothing verifiable in the repo. PyInstaller is not tracked here; it is
  installed by [.github/workflows/release.yml](.github/workflows/release.yml) at build time. The
  check above read `pyinstaller-6.22.3.dist-info/licenses/COPYING.txt` and the package metadata
  in a throwaway virtual environment, used on 2026-11-27 to confirm that
  [darkstractor.spec](darkstractor.spec) still builds an executable that opens the 3D viewer.
  Re-read on 2026-12-16 in the same file of a fresh 6.22.3 install, used to build `0.5.0` locally.
- **Redistribution:** **Yes, inside the released `Darkstractor.exe`; not in the repository.**
  The executable embeds PyInstaller's bootloader, redistributed under its exception. Its
  `COPYING.txt` travels with every release in `THIRD-PARTY-NOTICES.txt`, inside the executable
  and as a release asset, next to the version used and a link to its source tag.
- **Added:** 2026-09-02
- **Where it is used:** [darkstractor.spec](darkstractor.spec) and
  [.github/workflows/release.yml](.github/workflows/release.yml)
- **Use:** invoked as a build tool; its compiled bootloader is embedded as is in the executable.
  No line of its source is copied or adapted.
- **Modified?:** No.
- **What it gave us:** a single-file Windows executable, so the tool reaches people who do not
  have Python installed. Nothing in Darkstractor imports it or depends on it at runtime.

### CPython Windows runtime

- **Author(s):** the Python Software Foundation and the CPython contributors. The libraries its
  Windows build bundles keep their own authors, named in its `LICENSE.txt` and in CPython's
  documentation.
- **Source:** the official Windows build, https://www.python.org/downloads/windows/; source at
  https://github.com/python/cpython, tag `v<version>`, whose `PCbuild/get_externals.bat` pins the
  exact version of each bundled library (for 3.12.5: bzip2 1.0.8, libffi 3.4.4, OpenSSL 3.0.13,
  Tcl/Tk 8.6.13).
- **License:** **PSF-2.0** for CPython. Its Windows `LICENSE.txt` adds the licenses of bzip2
  (BSD-style), libffi (MIT), OpenSSL 3 (Apache-2.0) and Tcl/Tk (BSD-style), and conditions on the
  Microsoft Distributable Code it links, the Visual C++ runtime. The acknowledgements for other
  incorporated software (zlib, libmpdec, liblzma...) are in
  https://docs.python.org/3.12/license.html. None requires offering source or relicensing
  Darkstractor; the Microsoft conditions are discussed in
  [Open compliance obligations](#open-compliance-obligations), point 5.
- **Verified in:** nothing verifiable in the repo. Read on 2026-12-16 in the `LICENSE.txt` of the
  CPython 3.12.5 installation that built `0.5.0` locally; `THIRD-PARTY-NOTICES.txt` reproduces
  the `LICENSE.txt` of whichever installation builds each release.
- **Redistribution:** **Yes, inside the released `Darkstractor.exe`; not in the repository.** A
  local build of `0.5.0` embedded `python312.dll` and its extension modules (`_ctypes`,
  `_tkinter`, `_hashlib`, `_decimal`...), `VCRUNTIME140.dll`, `libcrypto-3.dll`, `libffi-8.dll`,
  `zlib1.dll`, `tcl86t.dll`, `tk86t.dll` and the Tcl/Tk script library; the exact list of each
  release is in its notice. `ucrtbase.dll` and the `api-ms-win-*` API sets are excluded on
  purpose: they belong to Windows 10 and 11.
- **Added:** 2026-12-16 (the recipe existed since 2026-09-02, but no binary had been published).
- **Where it is used:** [darkstractor.spec](darkstractor.spec) and
  [.github/workflows/release.yml](.github/workflows/release.yml), which builds with Python 3.12.
- **Use:** copied as is: its binaries are embedded unmodified.
- **Modified?:** No.
- **What it gave us:** the interpreter and Tk inside the executable, so Darkstractor runs on a
  machine without Python.

### PyPA `build` and `setuptools`

- **Author(s):** the Python Packaging Authority (PyPA) contributors.
- **Source:** https://github.com/pypa/build and https://github.com/pypa/setuptools
- **License:** **MIT** for both, checked on 2026-12-16 for `build` 1.6.1 and `setuptools` 84.2.1.
- **Verified in:** nothing verifiable in the repo. Read in the `License-Expression` metadata and
  the `LICENSE` files of their `.dist-info`, in the throwaway environment that built `0.5.0`
  locally.
- **Redistribution:** **No.** They only produce the wheel and the sdist attached to each release,
  and a local build of `0.5.0` confirmed that both contain nothing but Darkstractor's own files
  and metadata. `setuptools` is pulled by `[build-system]` as `setuptools>=77`.
- **Added:** 2026-09-02, recorded here on 2026-12-16.
- **Where it is used:** [pyproject.toml](pyproject.toml) and
  [.github/workflows/release.yml](.github/workflows/release.yml)
- **Use:** invoked as build tools. No line of their code is copied or adapted.
- **Modified?:** No.
- **What it gave us:** the wheel and the source distribution of each release, built from
  `pyproject.toml`.

## Adapted code

**None in the current tree.** Not a single line in the repository is copied or adapted from a
third party. The format readers are original Python implementations; what was taken from
outside was *knowledge about the formats*, recorded in the two sections below.

## References and documentation

### DS2extract

- **Author(s):** `Sir Kane` (a handle; no real name at the source). Checked on 2026-11-01 in the
  thread below: `zardalu` writes to Sir Kane about updating DS2Extract and relays his reply, and
  `aluigi` states in the same thread that he neither wrote nor supports the tool.
- **Source:** cited in the header of `darksiders2.bms`, alongside the thread
  http://zenhax.com/viewtopic.php?t=1738&p=13332#p13332
- **License:** **Unknown — needs verification.** The thread links the tool but states no license,
  and ZenHAX is offline.
- **Verified in:** `git show 289318a:darksiders2.bms` (header, lines 1-8); authorship in the
  thread mirror https://www.zenhax.com/viewtopic.php@t=1738.html (posts of 2015-11-13 and
  2015-11-16).
- **Redistribution:** **No.** It was never in the repository.
- **Added:** 2026-08-22 (by way of `darksiders2.bms`)
- **Where it is used:** [darkstractor/formats/manifest.py](darkstractor/formats/manifest.py)
- **Use:** consulted as a reference, indirectly.
- **Modified?:** Not applicable.
- **What it gave us:** the header of `darksiders2.bms` credits DS2extract for the information
  about `manifest.bin`. **The manifest reader is our own implementation, but it derives from
  that external description of the format**: version, ten-integer header, path table with 64-bit
  hashes, and the UPAK references.

### ZenHAX thread on the Darksiders II manifests

- **Author(s):** opened by `zardalu` on 2015-11-09. The 64-bit offsets information is his post of
  2015-11-16 relaying `Sir Kane`, and `aluigi` posted the patched tool on 2016-05-13. All three
  are handles, with no real names at the source. Checked on 2026-11-01.
- **Source:** http://zenhax.com/viewtopic.php?t=1738&p=13332#p13332 — ZenHAX is offline; read
  through the mirror https://www.zenhax.com/viewtopic.php@t=1738.html
- **License:** **Unknown — needs verification** (forum terms; the site is no longer up to state
  them).
- **Verified in:** `git show 289318a:darksiders2.bms`, header; thread contents in the mirror
  above.
- **Redistribution:** **No.**
- **Added:** 2026-08-22
- **Use:** consulted as a reference.
- **What it gave us:** it documented the `manifest.bin` variant used by the later releases of the
  game, which is the one Deathinitive Edition ships.

### Audiokinetic Wwise SoundBank (`.bnk`)

- **Author(s):** Audiokinetic (the format). The section layout is publicly documented by the
  Wwise modding community — most visibly by the **wwiser** project — but **no single source was
  consulted for this implementation**, so no individual is credited here.
- **Source:** none consulted; the layout was applied from the format's public description and
  then verified against the game's own banks.
- **License:** **Unknown — needs verification.**
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-08-27
- **Where it is used:** [darkstractor/formats/bnk.py](darkstractor/formats/bnk.py)
- **Use:** original implementation.
- **What it gave us:** the chunked section layout (`BKHD`, `DIDX`, `DATA`, `HIRC`) and the fact
  that `DIDX` holds `{id, offset, size}` triples whose offsets are relative to `DATA`. That is
  what allows splitting the 6813 `.wem` embedded across the game's SoundBanks.

### OBPK container of the Darksiders engine

- **Author(s):** the description used comes from `darksiders.bms`, published by **Luigi
  Auriemma** (`aluigi`) in his own scripts directory; its header only says "Darksiders (script
  0.1.1)" and names nobody, so the attribution rests on where it is published, not on a
  signature (checked 2026-11-01).
- **Source:** `git show 289318a:darksiders.bms`; still online at
  http://aluigi.altervista.org/bms/darksiders.bms
- **License:** **None stated at the source.** Checked on 2026-11-01 in the three places where one
  could appear: the script's header, the QuickBMS scripts page and the official manual, which
  licenses only the tool and says nothing about the scripts.
- **Redistribution:** **No** in the current tree; the script was tracked until `c93ed7f`
  (see History).
- **Added:** 2026-08-22
- **Where it is used:** [darkstractor/formats/deathinitive_obp.py](darkstractor/formats/deathinitive_obp.py)
- **Use:** original implementation derived from an external description of the format.
- **What it gave us:** the `OBPK\0` identifier, the hashed name table and the folder tree.
  **The Deathinitive Edition variant with 64-bit offsets and its internal type table is our own
  work**, not covered by that script.
- **Update 2026-08-27:** the header anchors that make the table readable — the absolute end of
  the name table and the size of the metadata block that follows it — were derived here by
  comparing packages against the installed game, with no external source. They are what allows
  reading the map packages that ship only hashes and no name table. The second variant — one
  zlib chunk per member, with the table holding chunk offsets instead of sizes — was worked out
  the same way and is likewise ours.

### Scaleform GFX (`.zgfx`)

- **Author(s):** Scaleform / Autodesk (the format). Nobody is credited in the repository.
- **Source:** not cited in the repository.
- **License:** **Unknown — needs verification.**
- **Redistribution:** **No.**
- **Added:** 2026-08-22
- **Where it is used:** [darkstractor/service.py](darkstractor/service.py)
- **Use:** general knowledge of the format.
- **What it gave us:** knowing that `.zgfx` resources are zlib-compressed GFX files, which lets
  us decompress them to `.gfx` with the standard library.

### DDS container and block compression (BC1-BC5)

- **Author(s):** Microsoft (public documentation of both the container and the compression)
- **Source:** "Programming Guide for DDS",
  https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dx-graphics-dds-pguide, and
  "Texture Block Compression in Direct3D 11",
  https://learn.microsoft.com/en-us/windows/win32/direct3d11/texture-block-compression-in-direct3d-11
  (both reachable and on topic, checked 2026-11-09). Since 2026-12-30 also three pages of that
  guide: "DDS_HEADER structure",
  https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dds-header, "DDS Cube Map Example",
  https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dds-file-layout-for-cubic-environment-maps,
  and "DDS Volume Texture Example",
  https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dds-file-layout-for-volume-textures
  (checked that day).
- **License:** the format is publicly documented; **the license of that documentation belongs to
  Microsoft and has not been verified**. No text or code was copied, so it imposes no conditions
  on our own code.
- **Verified in:** nothing verifiable in the repo — only the specification was read, and the
  implementation is our own.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-08-22. Retired on 2026-08-27 with the texture-replacement pipeline, and
  reinstated on 2026-11-09 for the preview window, which needs to decode the pixels and not just
  validate the header.
- **Where it is used:** [darkstractor/formats/dds.py](darkstractor/formats/dds.py), and since
  2026-11-27 also [darkstractor/textures.py](darkstractor/textures.py), which reuses its header
  reader and mipmap selection to hand DXT levels to OpenGL as they are stored. Since 2026-12-29
  [darkstractor/export_glb.py](darkstractor/export_glb.py) decodes with it the textures it puts
  inside a GLB, and since 2026-12-30 [darkstractor/service.py](darkstractor/service.py), the ones
  it saves as PNG next to each extracted `.dds`. The previous, header-only version is
  `git show b132e3e:darkstractor/formats/dds.py`.
- **Use:** original implementation based on a publicly documented format.
- **Modified?:** Not applicable — nothing external was taken to modify.
- **What it gave us:** the 128-byte header layout (the `DDS ` magic, dimensions, mipmap count,
  the pixel-format block with its FourCC and channel masks, and the DX10 block we reject), how
  each mipmap level is laid out one after another, and the rules for decoding the blocks: the
  565 endpoints and their interpolated palette in BC1 together with its three-colour
  punch-through mode, the explicit four-bit alpha of BC2, the eight-step interpolated alpha of
  BC3, and the single- and two-channel variants BC4 and BC5. For the PNG files, the `dwCaps2` flags
  that mark a cubemap, its faces and a volume texture, the order of the faces, and where each face
  and each slice starts.

### Portable Network Graphics (PNG) specification

- **Author(s):** W3C (PNG Working Group); the Third Edition names its editors on the document
  itself.
- **Source:** "Portable Network Graphics (PNG) Specification (Third Edition)", W3C
  Recommendation of 24 June 2025, https://www.w3.org/TR/png-3/ (checked 2026-11-09).
- **License:** the specification is published under the **W3C Software and Document Notice and
  License**, linked from the document itself (https://www.w3.org/copyright/software-license-2023/,
  checked 2026-11-09). It is a permissive license, compatible with the MIT License of this
  project, and nothing of its text was copied anyway.
- **Verified in:** nothing verifiable in the repo — only the specification was read.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-11-09
- **Where it is used:** [darkstractor/formats/dds.py](darkstractor/formats/dds.py), in `to_png`,
  which since 2026-12-29 also writes the textures that
  [darkstractor/export_glb.py](darkstractor/export_glb.py) puts inside a GLB, and since 2026-12-30
  the PNG files that [darkstractor/service.py](darkstractor/service.py) saves next to each
  extracted `.dds`.
- **Use:** consulted as a reference.
- **Modified?:** Not applicable.
- **What it gave us:** how to write the minimal PNG that Tk can load from memory: the signature,
  the `IHDR`, `IDAT` and `IEND` chunks with their CRC-32, the colour types for greyscale, RGB and
  RGBA, and the per-row filter byte. It is what lets the preview reach the interface without
  writing any image to disk or depending on an external library.

### Wavefront OBJ and MTL file formats

- **Author(s):** Wavefront Technologies, later Alias|Wavefront (the formats). The OBJ text is
  the `.obj` appendix of the manual of Wavefront's Advanced Visualizer and names no individual
  author; the MTL text is an excerpt of "FILE FORMATS, Version 4.2, October 1995", whose
  documentation it credits to Diane Ramey, Linda Rose and Lisa Tyerman, as stated on the page.
  Both are mirrored by Paul Bourke.
- **Source:** https://paulbourke.net/dataformats/obj/ and https://paulbourke.net/dataformats/mtl/
  (both reachable and on topic, checked 2026-11-27).
- **License:** **Unknown — needs verification** for the OBJ text, which shows no copyright or
  license statement. The MTL text carries "Copyright 1995 Alias|Wavefront, Inc. All rights
  reserved." and no open license. Nothing of either text was copied: only the file formats are
  followed, so neither imposes conditions on our code.
- **Verified in:** nothing verifiable in the repo — only the specifications were read.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-11-27
- **Where it is used:** [darkstractor/formats/obj.py](darkstractor/formats/obj.py), called from
  `_export_models` in [darkstractor/service.py](darkstractor/service.py).
- **Use:** consulted as a reference; the writer is our own implementation.
- **Modified?:** Not applicable.
- **What it gave us:** the `v`, `vt`, `vn`, `f v/vt/vn`, `o`, `g`, `usemtl` and `mtllib`
  statements, indices that start at 1, and the rule that a face whose vertices run
  counter-clockwise faces the viewer, which is why the game's clockwise triangles are reversed
  on export; and, for the `.mtl`, `newmtl`, `Ka`, `Kd`, `Ks`, `d`, `illum` and `map_Kd`, with
  `illum 1` as plain diffuse shading. How the game's own axes, winding and V coordinate map onto
  OBJ was measured on the installed game, not taken from these pages.

### glTF 2.0 specification

- **Author(s):** The Khronos Group, 3D Formats Working Group. The document names its editors:
  Saurabh Bhatia, Patrick Cozzi, Alexey Knyazev and Tony Parisi.
- **Source:** "glTF 2.0 Specification", version 2.0.1 of 2021-10-11,
  https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html (checked 2026-12-29).
- **License:** a Khronos specification license, stated in its foreword: "Copyright 2013-2021 The
  Khronos Group Inc.", with a free copyright license to use and reproduce the unmodified
  document and no patent or trademark license. Nothing of its text was copied: only the format is
  followed, so it imposes no conditions on our code.
- **Verified in:** nothing verifiable in the repo — only the specification was read.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-12-29
- **Where it is used:** [darkstractor/formats/glb.py](darkstractor/formats/glb.py),
  [darkstractor/export_glb.py](darkstractor/export_glb.py) and
  [darkstractor/glb_animation.py](darkstractor/glb_animation.py)
- **Use:** consulted as a reference; the writer is our own implementation.
- **Modified?:** Not applicable.
- **What it gave us:** the GLB container (header, JSON and binary chunks and their padding), the
  accessors and buffer views, the axes (+Y up, the front facing +Z), the counter-clockwise
  winding, and the rules for skins: inverse bind matrices with an exact last row, joints under a
  common root, and a skinned mesh whose own node transform is ignored. For the materials: PNG
  images inside the binary chunk, textures that repeat when they name no sampler, `MASK` with its
  cutoff, `doubleSided`, and normal maps with +X right, +Y up and no use for an alpha channel.
  For the animations: samplers whose times are in seconds and declare their minimum and maximum,
  linear interpolation by default, which for rotations is spherical along the shortest arc, no
  two channels on the same property, and nodes that keep their own pose when nothing moves them.
  How the game's axes, bones, weights, normal maps and materials map onto it was measured on the
  installed game.

### Darksiders para Blender (`darksiders_blender_addon`)

- **Author(s):** BOTProT800, the author of this project.
- **Source:** https://github.com/BOTProT800/Darksiders-Blender-Addon, version 2.3.0 (commit
  `ecf3ee2`), read from a local clone.
- **License:** **MIT**, the same as this project and with the same copyright holder.
- **Verified in:** the `LICENSE` file of that clone, checked on 2026-12-29.
- **Redistribution:** **No — only consulted.** Nothing of it is tracked here.
- **Added:** 2026-12-29
- **Where it is used:** [darkstractor/formats/anm.py](darkstractor/formats/anm.py),
  [darkstractor/rigs.py](darkstractor/rigs.py),
  [darkstractor/export_glb.py](darkstractor/export_glb.py) and the string hashes kept by
  [darkstractor/formats/bod.py](darkstractor/formats/bod.py)
- **Use:** consulted as a reference; rewritten without NumPy, which this project does not use.
- **Modified?:** Not applicable.
- **What it gave us:** that the 8-byte hash stored with each BOD string is what the `.anm`
  animations use to name bones; the idea of finding the skeleton of a model by how many of its
  bones each `.o3d` covers; the whole layout of the `.anm` files (`formats/animation.py` and
  `docs/animaciones.md`): tracks, compressed turns and positions, key times and the direction of
  the quaternions, which it had checked against the routines of the game; and an independent
  evaluator of poses, against which the exported skeletons and animations were checked. The
  reader here gives the same values for all the clips of the game. That one flag marks the
  additive clips, and how they add to a pose, was worked out here. Its own `CREDITS.md` lists the
  sources it started from.

### OpenGL 1.1 specification

- **Author(s):** Mark Segal and Kurt Akeley, edited by Chris Frazier, as stated on the cover
  of the document; published by Silicon Graphics, Inc., and now hosted by the Khronos Group.
- **Source:** "The OpenGL Graphics System: A Specification (Version 1.1)", 4 March 1997,
  https://registry.khronos.org/OpenGL/specs/gl/glspec11.pdf (reachable, checked 2026-11-27 and,
  for the bones of the viewer, 2026-12-30).
- **License:** the document carries "Copyright (c) 1992-1997 Silicon Graphics, Inc." and a
  notice that forbids copying it without written consent. Nothing of its text was copied: only
  the interface it describes is used, so it imposes nothing on our code.
- **Verified in:** nothing verifiable in the repo — only the specification was read.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-11-27
- **Where it is used:** [darkstractor/gl.py](darkstractor/gl.py) and
  [darkstractor/viewer3d.py](darkstractor/viewer3d.py).
- **Use:** consulted as a reference.
- **Modified?:** Not applicable.
- **What it gave us:** section 2.8, "Vertex Arrays": `VertexPointer`, `NormalPointer` and
  `TexCoordPointer` take a stride, which is what lets the viewer hand the `.2` buffers to
  OpenGL without rearranging a single vertex, and `DrawElements` draws them from the `uint16`
  indices as stored. It also settled what OpenGL 1.1 offers on its own — display lists,
  fixed-function lighting, polygon modes — so that the viewer works with the software
  renderer that every Windows ships. For the bones drawn over the model, the same section 2.8:
  `ColorPointer` takes three floats per colour, `DrawArrays` draws lines and points straight from
  an array, and the current colour is left indeterminate when the colour array is enabled.
  Sections 3.3, 3.4 and 3.10 gave the size of points, the width of lines and the way their
  smoothed edges end up in alpha; 4.1.6, the blending that uses it and that also dims the model;
  4.1.5, that without the depth test the depth buffer is not written either; and 2.11, that
  whatever falls outside the clip volume is cut or discarded, which is why the bones have a
  projection of their own. For the name of the chosen bone: chapter 6 and section 2.10.2, that
  `GetFloatv` gives the matrices, by columns, with which its place in the view is worked out; 2.12
  and 3.7, that a bitmap takes the colour that was set when its raster position was, starts at
  that position rounded down, and is not drawn at all if it falls outside the view; and 5.4, how
  `CallLists` turns the codes of a text into display lists.

### Khronos OpenGL Registry and EXT_texture_compression_s3tc

- **Author(s):** The Khronos Group Inc. (the registry); the extension specification is
  maintained in the same registry.
- **Source:** https://github.com/KhronosGroup/OpenGL-Registry (`xml/gl.xml`) and
  https://registry.khronos.org/OpenGL/extensions/EXT/EXT_texture_compression_s3tc.txt
  (version 1.6, 15 July 2013), both reachable and on topic, checked 2026-11-27.
- **License:** `gl.xml` declares `SPDX-License-Identifier: Apache-2.0` in its header, a
  permissive license compatible with MIT. The extension text states no license that was
  checked. Nothing of either was copied.
- **Verified in:** nothing verifiable in the repo — the files were read online.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-11-27
- **Where it is used:** the constants at the top of [darkstractor/gl.py](darkstractor/gl.py), and
  the S3TC upload in [darkstractor/textures.py](darkstractor/textures.py) and
  [darkstractor/viewer3d.py](darkstractor/viewer3d.py).
- **Use:** consulted as a reference.
- **Modified?:** Not applicable.
- **What it gave us:** a cross-check of the numeric values of the OpenGL constants the viewer
  uses, and from the extension the four S3TC formats (`0x83F0` to `0x83F3`), that they are
  uploaded with `CompressedTexImage2D` — OpenGL 1.3 or `ARB_texture_compression`, so the
  function has to be fetched at run time — and that DXT1 blocks take 8 bytes and DXT3 and DXT5
  blocks 16.

### Microsoft documentation of WGL and the pixel format

- **Author(s):** Microsoft.
- **Source:** Microsoft Learn, the pages for `PIXELFORMATDESCRIPTOR`, `ChoosePixelFormat`,
  `SetPixelFormat`, `SwapBuffers`, `wglCreateContext`, `wglMakeCurrent` and
  `wglGetProcAddress` under https://learn.microsoft.com/en-us/windows/win32/api/wingdi/
  (all reachable and on topic, checked 2026-11-27), and the one for `wglUseFontBitmapsW` with the
  example in https://learn.microsoft.com/en-us/windows/win32/opengl/drawing-text-in-a-double-buffered-opengl-window
  (checked 2026-12-30). The layout of `PIXELFORMATDESCRIPTOR`, the `PFD_*` flags, the parameters
  of `CreateFontW` and the OpenGL 1.1 constants were also read from the Windows SDK headers
  installed on the development machine (`um/wingdi.h` and `um/gl/GL.h`, SDK 10.0.26100.0).
- **License:** **the license of the documentation has not been verified**; the pages showed no
  license footer. `GL.h` carries a Silicon Graphics notice that forbids copying the file: it was
  not copied. Only the values of the constants and the structure layout, which are the
  interface of Windows itself, are used.
- **Verified in:** nothing verifiable in the repo — the pages were read online and the headers
  on the development machine; neither is tracked here.
- **Redistribution:** **No — only consulted.**
- **Added:** 2026-11-27
- **Where it is used:** [darkstractor/gl.py](darkstractor/gl.py).
- **Use:** consulted as a reference.
- **Modified?:** Not applicable.
- **What it gave us:** how to put an OpenGL context on the window of a Tk frame: which DLL each
  function lives in (`ChoosePixelFormat`, `SetPixelFormat` and `SwapBuffers` in `gdi32`, the
  `wgl*` functions in `opengl32`), that a window's pixel format can be set only once — which
  is why the viewer throws away its window when the context fails — that the pixel format has
  to be chosen before `wglCreateContext`, and that functions beyond OpenGL 1.1 are reached
  through `wglGetProcAddress` with a context current. Also how to write in the view:
  `wglUseFontBitmapsW` makes one display list per letter out of the font selected in the device
  context, and `glListBase` and `glCallLists` draw a text with them.

## History

Third-party components that were once tracked in this repository and no longer are, plus
external resources that shaped code since removed. Nothing is ever deleted from this file: an
entry moves here, dated, when the material it describes stops being used.

### darksiders.bms

- **Author(s):** **Luigi Auriemma** (`aluigi`), by publication: the script is served from his own
  scripts directory (checked 2026-11-01). Its header — "Darksiders (script 0.1.1) — script for
  QuickBMS http://quickbms.aluigi.org" — declares neither author nor license.
- **License:** **None stated at the source** (see the OBPK entry for the three places checked).
- **Verified in:** `git show 289318a:darksiders.bms`; origin at
  http://aluigi.altervista.org/bms/darksiders.bms
- **Redistributed:** **Yes, from 2026-08-22 to 2026-08-25** (95 lines). Removed in `c93ed7f`.
- **Use:** copied verbatim while it was tracked; consulted as a reference afterwards.
- **Modified?:** No.
- **What it gave us:** reading OBPK containers. See the format entry above.

### darksiders2.bms

- **Author(s):** **Luigi Auriemma** (`aluigi`), stated by himself: in ZenHAX thread t=2332
  (2016-06-13) he links this script and calls it his own. Its header credits DS2extract and the
  ZenHAX thread for the manifest information, but names no author.
- **License:** **None stated at the source** (see the OBPK entry for the three places checked).
- **Verified in:** `git show 289318a:darksiders2.bms`; authorship in the mirror
  http://zenhax.com/viewtopic.php@t=2332&start=20.html, origin at
  http://aluigi.altervista.org/bms/darksiders2.bms
- **Redistributed:** **Yes, from 2026-08-22 to 2026-08-25** (131 lines). Removed in `c93ed7f`.
- **Use:** copied verbatim while it was tracked; consulted as a reference afterwards.
- **Modified?:** No.
- **What it gave us:** reading `manifest.bin` and the UPAK references. It also noted that
  `anim_streams` required offzip, a limitation Darkstractor no longer has.

### darksiders2_pck.bms

- **Author(s):** **Luigi Auriemma** (`aluigi`), by publication — see the AKPK entry below
  for what that attribution rests on and what it does not. Header: "DarkSiders II core.pck —
  script for QuickBMS http://quickbms.aluigi.org", with no author and no license.
- **License:** **None stated at the source** (checked 2026-11-01; see the AKPK entry).
- **Verified in:** `git show 289318a:darksiders2_pck.bms`; still online and byte-identical at
  http://aluigi.altervista.org/bms/darksiders2_pck.bms — md5 `e48ea10fcc071f38b1c83454cbb5d083`
  on both once line endings are normalised (344 bytes with LF here, 362 with CRLF there).
- **Redistributed:** **Yes, from 2026-08-22 to 2026-08-25** (18 lines). Removed in `c93ed7f`.
- **Use:** copied verbatim while it was tracked; consulted as a reference afterwards.
- **Modified?:** No.
- **What it gave us:** reading the AKPK container. See the AKPK format entry below, also retired.

### tasklist (Microsoft Windows)

- **Author(s):** Microsoft
- **Source:** utility shipped with Windows (`System32\tasklist.exe`)
- **License:** the user's operating system license. It does not apply to this project's code.
- **Verified in:** not applicable; it is an operating system component.
- **Redistribution:** **No — only detected on the system.** It runs as a separate process, which
  is mere aggregation and does not affect Darkstractor's license.
- **Added:** 2026-08-22
- **Where it was used:** `darkstractor/installation.py` (deleted on 2026-08-27; the last tracked
  version is `git show b132e3e:darkstractor/installation.py`)
- **Retired:** 2026-08-27. Darkstractor no longer installs or restores UPAK files, so it no
  longer needs to check whether `Darksiders2.exe` is running. `tasklist` is invoked nowhere in
  the tree and no `subprocess` call survives in the package.
- **Use:** invoked as an external process.
- **Modified?:** No.
- **What it gave us:** checking whether `Darksiders2.exe` is still running before touching an
  installed UPAK.

### Audiokinetic Wwise AKPK container

- **Author(s):** Audiokinetic (the format). The specific description used comes from
  `darksiders2_pck.bms`, published by **Luigi Auriemma** (`aluigi`) in his own scripts directory.
  Checked on 2026-11-01: the file is served from `aluigi.altervista.org/bms/`, the directory
  behind the "My scripts" list on his QuickBMS page, where externally contributed scripts are
  instead flagged as not written by him. **The file itself credits nobody** and no post naming
  its author was found, so the attribution rests on where it is published and on that author's
  own `<game>_pck.bms` naming convention, not on a signature.
- **Source:** `git show 289318a:darksiders2_pck.bms`; still online and byte-identical at
  http://aluigi.altervista.org/bms/darksiders2_pck.bms (checked 2026-11-01)
- **License:** **None stated at the source.** Checked on 2026-11-01 in the script's own header,
  the QuickBMS scripts page and the official manual, which licenses only the tool. It therefore
  stays **unverifiable**, not permissive by default.
- **Redistribution:** **No.**
- **Added:** 2026-08-22
- **Where it was used:** `darkstractor/formats/akpk.py` (deleted on 2026-11-03; the last tracked
  version is `git show 40b83d1:darkstractor/formats/akpk.py`)
- **Retired:** 2026-11-03. Darkstractor no longer lists or extracts the Wwise `.pck` packages in
  `media\sounds_streamed\PC`, so the AKPK reader was removed along with its test. Nothing in the
  tree reads that format any more. The `.bnk` SoundBanks inside the OBP packages are a different
  format and are still split (see the SoundBank entry above).
- **Use:** original implementation derived from an external description of the format.
- **What it gave us:** understanding the `AKPK` header and its entry table (name CRC, alignment
  size, size, and the multiplied offset) in order to extract the `.wem` files from `core.pck`,
  `en.pck` and `es.pck`. Endianness and language detection were our own additions.

## Open compliance obligations

1. **Licenses: the tool is settled, the scripts are not.** Audited on 2026-11-01. **QuickBMS is
   GPL-2.0** (official manual, corroborated by its AUR package), so what the earlier wording left
   as a hypothesis is now a fact: **its source code can never enter this MIT-licensed tree**,
   since that would force the whole of Darkstractor to be relicensed under the GPL. Its
   unmodified executable may be redistributed, but this project neither ships nor invokes it, so
   nothing is owed. **The three `.bms` scripts state no license anywhere** — not in their headers,
   not on the scripts page, not in the manual, which licenses only the tool. While no `.bms` is
   tracked here that imposes no obligations; **reinstating one would mean asking its author
   first**, because absent a license nothing grants the right to redistribute it, and the GPL of
   the interpreter says nothing about the scripts it reads.
2. **Authorship: identified, with one caveat.** The three scripts are attributed to **Luigi
   Auriemma** (`aluigi`), whose real name his own site publishes; `darksiders2.bms` he states as
   his own in ZenHAX t=2332. **`darksiders2_pck.bms` carries no signature**: it is attributed by
   where it is published, which is weaker than a statement, so if evidence ever turns up that
   someone else wrote it, this file must be corrected. DS2extract is `Sir Kane` and the manifest
   thread is `zardalu`, handles kept as handles because no real name appears at the source. Left
   open, outside the scope of that audit: **offzip**, **wwiser** and **vgmstream**. No code of
   theirs is here — offzip is cited only as a behavioural reference, the other two only as tools
   recommended to the user — so none of them imposes anything today.
3. **No source-code obligations.** The released executable embeds third-party binaries (point 5),
   but none under terms that require offering source: PyInstaller's bootloader is
   GPL-2.0-or-later with an exception that lets it be embedded and distributed freely (and is also
   Apache-2.0), and CPython's Windows build is under permissive licenses. What is owed is their
   license texts, shipped in `THIRD-PARTY-NOTICES.txt`, and MIT's own: anyone redistributing
   Darkstractor must keep the copyright notice and the text of [LICENSE](LICENSE).
4. **One binary bundle, audited.** No executables are tracked in the repository. The only bundle
   is the released `Darkstractor.exe`, reviewed component by component on 2026-12-16: every
   binary it embeds comes from the CPython installation that builds it, and the notice lists them
   for each release. If a packaged tool is ever tracked, its contents must be reviewed the same
   way and each component given its own notice.
5. **The Windows executable: cleared for `0.5.0`, with one point to review.** Done on
   2026-12-16. The release workflow pins PyInstaller 6.22.3, whose bootloader exception was
   confirmed. [darkstractor.spec](darkstractor.spec) writes `THIRD-PARTY-NOTICES.txt` with the
   exact versions of CPython, Tcl/Tk and PyInstaller, links to their source tags, the list of
   embedded binaries and the texts of CPython's `LICENSE.txt` and PyInstaller's `COPYING.txt`; the
   notice travels inside the executable and as a release asset, and the build stops if a license
   text is missing. `ucrtbase.dll` and the `api-ms-win-*` DLLs, which PyInstaller had picked up
   from the Windows Performance Toolkit on the build machine's `PATH`, are excluded. **To
   review:** for the Visual C++ runtime it ships (`VCRUNTIME140.dll`), CPython's license says that
   whoever redistributes it must bind end users to terms that protect it at least as much as
   Microsoft's own. The notice reproduces that clause unaltered, and Darkstractor's MIT license
   says nothing about it; any program that bundles the official CPython build inherits the same
   clause, but it is the one condition the notice alone may not settle. **Before changing the
   PyInstaller pin or the Python version of the release**, repeat the bootloader check and read
   the list of binaries in the new notice.
