# Changelog

All notable changes to Darkstractor are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

`0.5.0` is the first version published as a release on GitHub. The earlier ones were never
tagged: their entries are reconstructed from the commit history, and `0.4.0` describes the state
of the tree at commit `839467e`.

## [Unreleased]

### Added

- The extraction can also save each DDS texture as PNG, next to it and with its name, including the
  suffix it gets when a duplicate is renamed. It is the **Also save DDS textures as PNG** option of
  the window, off by default and remembered, or `extract --png` on the command line. The `.dds` is
  always kept, and the `.mtl` files still point to it. Without the option, the extraction writes the
  same files as before.
- The PNG has the full resolution, without the limits of the preview, the alpha channel when the
  texture has one, and the pixels as they are stored: normal maps are not turned, unlike in a GLB.
- Cubemaps come out with their six faces in a row, from left to right: +X, −X, +Y, −Y, +Z, −Z. The
  game has 1 155 of them. Its 18 volume textures, which are colour tables, come out the same way,
  with their 32 slices.
- A texture that cannot be converted is reported in the log and does not stop the rest. A PNG that
  was already there is only replaced when existing files are overwritten.
- The progress bar keeps room for the conversion, so it is not full until the last texture is done,
  and the status names the texture it is on. Cancelling stops between one texture and the next.
- The free-space check counts the PNG files. Together they take about as much as the DDS files, and
  the largest measured took twice as much as its own. The textures are decoded in Python, so it
  takes its time: just under a second for one of 1024 px, three for one of 2048 px, and about two
  and a half hours for the 15 254 textures of the game.

## [0.7.0] - 2026-12-30

### Added

- Export of `.2` models and `.o3d` objects to GLB (binary glTF 2.0), with the **Export GLB…**
  button of the file list and of the 3D viewer, or with the new `glb` subcommand. Each file holds
  the mesh with its normals and UVs, the skeleton with its weights, and the textures. The writer
  is pure Python and adds no dependency.
- The skeleton of a model is found by its bones, in its own package or in those under
  `characters/`: 737 of the 738 models with bones have one that holds them all. At rest every
  vertex stays within 0.11 game units of where the `.2` puts it, except in five models, where it
  reaches 0.62.
- An `.o3d` is exported as the viewer draws it, each static piece on its node, which the OBJ of a
  `.2` cannot do. The node can be in the skeleton of another file: the blades of a scythe hang from
  a bone of Death, and a construct is up to 280 pieces without a single node of its own. It comes
  out with the skeleton they hang from, ready to be animated.
- The GLB carries the colour texture and the normal map of each material as PNG. Alpha cuts holes
  only where it is a mask (hair, capes, cloth), and cloth, feathers and awnings are visible from
  both sides, as their material says. Normal maps are turned from the Direct3D convention of the
  game to the one of glTF.
- A small window asks for the scale and the largest texture size before exporting, and remembers
  them. On the command line they are `--scale` and `--texture-size`.
- GLB files carry the animations you choose. The export window lists the ones that fit the model,
  by package, with a filter and the size they will add; on the command line, the new `clips`
  subcommand lists them and `glb --clips NAME` adds them, with `*` and `?` as wildcards. They are
  found by the lengths of the bones, which tells apart skeletons that share the same bone names. An
  animation with two actors, such as Death opening a chest, is listed for both.
- A reader for the `.anm` animations of the game: turns, positions and scales, in pure Python. The
  keys go into the GLB as they are, without resampling, and what the character advances is kept in
  its `Node Motion` bone. Objects without bones, such as doors and chests, move too, and the
  additive animations come out laid over the rest pose.
- With animations, a weapon also carries the bones it hangs from, so that it follows the hand of
  Death. At rest every model stays where it was.
- Several models can be exported at once: one that fails is reported in the log and does not stop
  the rest, and a `.2` that its `.o3d` already carries whole is not exported twice.
- The 3D viewer shows the bones of a model and which one each of them hangs from. The new **Show
  bones** button dims the model and draws them over it, even where the mesh would hide them: a line
  from each bone to the ones that hang from it, and a point on each. The bones that the model uses
  are blue; the ones that only have some of those below them, up to the root, are grey. Objects
  without bones, such as doors, chests and constructs, show the nodes that move their pieces. The
  skeleton is looked for once the model is on screen, so it opens as fast as before: the first one
  of a session takes about two seconds, and the rest, a few hundredths.
- With the bones on view, a list under the parts shows them as a tree, with how many there are.
  **Whole skeleton** adds the ones that the model does not use, in grey, both to the list and to
  the view. Choosing a bone, in the list or with a click in the view, marks it in white with its
  name beside it, and paints in yellow what it hangs from, up to the root, and in orange what
  hangs from it. A click away from every bone clears the choice, and dragging still turns the
  model.
- Each release on GitHub now shows Darkstractor's license, which until now only the repository
  page did: the notes end with a License section that names the MIT License and links to its
  text, and `LICENSE.txt` is attached next to `Darkstractor.exe`.

### Changed

- The buttons above the file list are only as wide as their text, so the filter keeps its place in
  the narrowest window now that there is one more.
- When OpenGL is not available, the viewer suggests exporting the model to GLB instead of
  extracting it to get its OBJ.
- The 3D viewer can be made no narrower than 660 px, instead of 560, so that its bar holds the new
  button in every language.

### Fixed

- After pressing **Cancel**, the status line keeps saying that the operation is being cancelled.
  The progress text used to cover it at once.
- After opening a package, the status line keeps saying how many resources it holds. A refresh of
  the list used to cover it a moment later.
- The 3D viewer assembles the objects whose pieces hang from the skeleton of another file, which it
  used to pile up at the origin: the constructs, the double scythes, the claws and the gauntlets
  among them, 184 in all. The first one takes about two seconds more to open.

## [0.6.0] - 2026-12-17

### Added

- Simplified Chinese (`zh-Hans`, shown as 简体中文 in the selector) for the interface, the
  command line and every message, the 3D viewer included. It is a draft that no native speaker
  has reviewed yet. In Chinese the interface uses Microsoft YaHei UI, a font that comes with
  Windows.

### Changed

- The columns of `scan` and `members` on the command line are padded by their width in the
  terminal instead of by their number of characters, so a type in Chinese, whose characters
  take two columns each, no longer pushes the size and the path out of line.
- The type column of the GUI's file list is wider (110 px instead of 95): `UPAK-SEGMENT` was cut
  off in fonts that draw Latin letters wider than Segoe UI, such as Microsoft YaHei UI.

## [0.5.0] - 2026-12-16

### Added

- The extraction progress bar now measures real progress instead of running an indeterminate
  marquee: the status line reports the percentage and the bytes read out of the total.
- The GUI remembers the installation path, the output folder, the **Split internal resources**
  option and the duplicate policy between runs, in `%APPDATA%\Darkstractor\config.json`.
- The command line checks the free space before extracting, as the GUI already did, and
  `--skip-space-check` skips that check when the reserve estimate is too pessimistic.
- Tests run on CI over Windows and Python 3.10 to 3.13.
- `manifest.bin` is covered by tests for the first time: 64-bit offsets, the 32-bit branch of
  versions before `0x0D`, resources with no pack, out-of-range indices and packs that are not
  installed.
- Every `.py` and `.pyw` carries the two SPDX header lines required by `AGENTS.md`.
- Packaging metadata in `pyproject.toml` (author, license, URLs, classifiers), a
  `darkstractor-gui` entry point that starts without a console, and this changelog.
- A standalone Windows executable, `Darkstractor.exe`, built with PyInstaller and attached to
  each release, for people who do not have Python installed. It embeds the CPython runtime and
  PyInstaller's bootloader, so every release also ships `THIRD-PARTY-NOTICES.txt`: the exact
  versions used, the list of bundled binaries and their license texts. The same file travels
  inside the executable.
- A preview window for the DDS textures inside a package: double-click one, or select it and
  press **View image**, and it is drawn without extracting anything. The decoder is pure Python
  and covers DXT1, DXT3, DXT5, BC4, BC5 and the uncompressed 8, 16, 24 and 32-bit layouts, with
  colour, opaque and alpha-only views and power-of-two zoom. It opens on a version of at most
  512 px — a mipmap when the texture has them, one pixel out of every few when it does not —
  and **Full detail** decodes it at up to 2048 px on request. Checked against all 15,254
  textures in the game: every header is read, and none uses the DX10 variant.
- `read_member_bytes` reads a single package member into memory without touching the disk: it
  seeks straight to the chunk in the per-member variant, and in the single-stream one it stops
  inflating as soon as the member is complete.
- The interface can be shown in English or Spanish. A **Language** selector in the top-right
  corner of the GUI switches it at once, without restarting: labels, buttons, dialogs, the
  status line, the summary and the preview window. The choice is saved in `config.json`. The
  command line takes a global `--lang {en,es}` that goes before the subcommand and overrides the
  saved choice; help, messages and errors follow it. What an extraction writes does not depend on
  the language: generated names such as `archivo_00000`, `sin_nombre` or the default
  `extraccion` folder stay the same in both.
- Readers for the game's model geometry and property trees, worked out from the installed game
  with no external source. `darkstractor/formats/model.py` reads a `.2` into its submeshes, each
  with its materials, its bone palette, its `uint16` indices and its vertices as bytes with their
  stride: the 92-byte layout of skinned meshes, split into four streams, and the 60-byte layout of
  static ones, with the optional 16-byte stream they sometimes carry. Checked against the game:
  all 7,622 models under `media/` are read, and 7,507 of them (98.5 %) have finite positions and
  UVs within ±64; the rest are scenery with heavily tiled UVs. The `.2` files under `maps/` use
  other variants and are rejected with a clear message. `darkstractor/formats/bod.py` turns the
  BOD trees of `.o3d` and `.bmat` files into dictionaries: all 11,980 `.o3d` and 20,064 `.bmat`
  in the game are read to the last byte.
- Extracting a `.2` model now also writes `<name>.obj` and `<name>.mtl` next to it, from the GUI
  and from `extract` alike; the `.2` is kept, as the `.bnk` is kept next to its `.wem`. Each
  submesh becomes its own object and group with its materials, with positions, normals and UVs.
  The vertical axis goes from Z to Y, the triangles are turned counter-clockwise as OBJ expects,
  and V is flipped, so the model imports upright, unmirrored and with its textures in place. The
  `.mtl` points by name to the colour texture of each material, which it finds by reading the
  material's `.bmat` in the same package — from the package itself when only the model was
  selected, in a single pass. A model that cannot be read is still extracted, and the log says
  why it got no `.obj`. The free-space reserve counts the `.obj`, which takes on average one and a
  half times the size of its `.2`. All 7,622 models under `media/` convert without errors; the
  largest, 29 MB, in about a second.
- A 3D viewer for `.2` models and `.o3d` objects: double-click one, or select it and press
  **View**. It draws with OpenGL 1.1 through `ctypes` (`user32`, `gdi32` and `opengl32`, with a
  WGL context on the window of a Tk frame), so it still needs nothing outside the standard
  library. The vertex buffers of the `.2` go to OpenGL as they are, with their stride, compiled
  once into display lists: the largest scene in the game, 373,000 vertices in 155 parts, turns
  at a millisecond per frame on a desktop card. Reading and parsing happen on a worker thread;
  only the upload runs on the interface thread. The left button rotates, the right button pans,
  the wheel zooms, **Frame** brings the model back into view and **Wireframe** toggles with
  **Solid**; the list on the right hides or shows each part, and the footer counts the vertices
  and triangles shown and names the OpenGL renderer. An `.o3d` is assembled as the game does
  it: each static mesh is moved onto its node with `Position` and `Rotation`, whose order —
  X, then Y, then Z — was worked out by matching 2,518 bones against the bind matrices in the
  `.2` files. If no OpenGL context can be created, a message says so and suggests extracting
  the model to get its `.obj`. Texts in English and Spanish.
- The 3D viewer shows the colour texture of every material, following the game's own chain:
  the material of each part leads to its `.bmat`, the `.bmat` names a texture in `DiffuseMap1`,
  and the texture is a DDS member. Both are looked up first in the model's own package and then
  in a name index of every `.bmat` and `.dds` in the installation, built the first time it is
  needed in about a second and a half. DXT1, DXT3 and DXT5 textures go to the card compressed,
  as stored, through `glCompressedTexImage2D` when the driver supports S3TC, up to 2048 px; the
  rest, or every texture without S3TC, are decoded with the preview's decoder at up to 512 px.
  All of it is prepared on the worker thread. Alpha cuts holes only in the character shaders
  (`d2_character…`) and the `…_1bit…` ones, where the game's alpha is a 0/255 mask; in the
  scenery shaders it holds the specular level and is ignored. **Hide textures** switches back
  to plain grey, and the footer counts how many materials found their texture. On a sample of
  133 real models and objects, 263 of 275 materials did.

### Changed

- **View image** is now **View**: the same button opens a texture in the preview and a model or
  an object in the 3D viewer.
- English is now the default language of the interface, also for existing installations: a
  `config.json` written by an earlier version has no saved language, so the GUI opens in English
  until Spanish is picked from the **Language** selector.
- The duplicate policy is saved in `config.json` as a key (`rename`, `skip`, `overwrite`) instead
  of the Spanish label of the drop-down. Files saved by earlier versions keep working: the old
  labels (`Renombrar`, `Omitir`, `Sobrescribir`) are read and converted, and any other value
  falls back to `rename`.
- The internal type ids of OBP members are now neutral English identifiers (`obp-model`,
  `obp-lighting`, `obp-collision`, `obp-font`, `obp-animation`, `obp-localization` and
  `obp-type-N` for unknown types); only the label shown in the **Type** column and in `members`
  is translated.

- Sweeping zlib streams is 6.6x faster: measured over the real 471 MB `anim_streams.upak`,
  3.62 s down to 0.55 s, finding the same headers. The probe reuses the open file descriptor
  instead of reopening it per candidate, resolves from memory when the window is already read,
  and the scan uses a pattern compiled from the reference rule itself.
- Starting the GUI no longer greets the user with an error dialog when the game is not at the
  default Steam path: it says what to do instead.
- The version now lives only in `darkstractor/__init__.py`; `pyproject.toml` reads it from there
  so the two cannot drift.
- `scripts.obsp` and the world `.bin` files are no longer grouped under an invented `otros`
  container with a `misc/` prefix: each one is listed as its own container with its real name,
  and it is extracted to the root of the output folder, as it sits in the game's `media\`.
- When the command line's output goes to a file or a pipe, it is now written in UTF-8 instead of
  the system code page (cp1252), which cannot hold scripts such as Chinese. Output to a console
  is unchanged.

### Fixed

- The `progress` callback reported mixed units — uncompressed bytes down some paths, compressed
  bytes down others — which made a total impossible to compute. Every path now reports bytes read
  from the source.
- An extraction request that arrived while a worker was still alive was silently dropped but
  still reset the running operation's progress state.
- An extraction that wrote nothing — every file already there with **Skip** selected — was
  mistaken for an empty scan and cleared the list of containers. Each operation now says how its
  result is handled instead of guessing from the result.
- At the minimum window size (940x620) the row with the extraction buttons was cut off, and the
  progress bar, the status line and the log did not show at all; at the default size the log
  only had room for about two lines. The list and the log now share the remaining height three
  to one, and the rows above and below them never shrink.
- The **Filter** label vanished when the file row was too narrow, as it is at the minimum
  width. The text field shrinks instead.
- The duplicate-policy drop-down drew light text on a light background and could hardly be
  read; it now uses the same dark style as the language selector.

### Removed

- The unused `ObpMember` import and the `Entry.display_size` property, neither of which was
  referenced anywhere.
- Extraction of the Wwise `.pck` packages in `media\sounds_streamed\PC` (`core.pck`, `en.pck`,
  `es.pck`): they are no longer listed as containers, and the AKPK reader
  (`darkstractor/formats/akpk.py`) and its test are gone. The audio embedded in the SoundBanks
  of the OBP packages (type 9) is still split out to `.wem`.

## [0.4.0] - 2026-08-29

- Reads `manifest.bin`, `media.upak`, `maps.upak`, the Deathinitive OBP tables, Wwise AKPK
  packages and SoundBanks, and recovers the zlib streams of `anim_streams.upak`.
- Graphical interface with search, multiple selection, cancellation and duplicate policies, plus
  a command line with `scan`, `members` and `extract`.
- Uses only the Python standard library: no QuickBMS, no offzip, no packages from PyPI.

## [0.3.0] - 2026-08-27

- The mod pipeline was removed: Darkstractor only extracts. It never writes inside the game
  installation.

## [0.2.0] - 2026-08-26

- MIT license, and `CREDITS.md` recording where the knowledge about the formats came from.

## [0.1.0] - 2026-08-22

- First working version.
