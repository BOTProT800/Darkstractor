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
- Saves the extracted DDS textures as PNG too, when asked to: at full resolution, with their alpha
  channel, and with every face of a cubemap.
- Understands the `.2` model geometry — submeshes, materials, bone palettes and vertex streams —
  and the BOD property trees of `.o3d` objects and `.bmat` materials. Every model under `media/`
  is read; the `.2` files under `maps/` use other variants and are not.
- Converts every extracted `.2` model to Wavefront OBJ, with a `.mtl` that points to the colour
  texture of each material, so it opens in Blender or any other 3D tool.
- Exports `.2` models and `.o3d` objects to GLB (binary glTF 2.0) when asked to: one file with
  the mesh, its skeleton and weights, and the colour textures and normal maps inside. The
  skeleton is found by itself, even when it lives in another package, and an `.o3d` comes out
  assembled, each static piece on its node, even when that node is a bone of whoever carries it.
- Finds the animations that fit a model among the 6 865 `.anm` clips of the game, and puts the
  ones you choose in its GLB with their original keys: for characters, for weapons, which follow
  the hand that holds them, and for objects without bones, such as doors and chests.
- Shows `.2` models and `.o3d` objects in a 3D viewer inside the interface, drawn with OpenGL
  through `ctypes`: rotate, pan and zoom with the mouse, solid or wireframe, and every part can
  be hidden. An `.o3d` is assembled as the game does it, each static piece moved onto its node,
  and every material wears its colour texture, found through its `.bmat`.
- Shows in that viewer the bones of a model and which one each of them hangs from: drawn over the
  model, even where the mesh would hide them, and listed as a tree. Objects without bones, such as
  doors, chests and constructs, show the nodes that move their pieces.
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
   can be ticked off to hide it. **Show bones** dims it, draws its bones on top and lists them
   under the parts. Click a bone, in the view or in the list, to see its name, in yellow what it
   hangs from and in orange what hangs from it; a click away from all of them clears the choice.
   The list starts with the bones that the model uses and the ones above them;
   **Whole skeleton** adds the rest, in grey.
6. Choose the output folder and press **Extract selection**.
7. To take a character, a weapon or an object to Blender with its skeleton and textures, select
   its `.o3d` or its `.2` — several at once if you like — and press **Export GLB…**, in the list
   or in the 3D viewer. A small window asks for the scale and the largest texture size, and both
   are remembered. The progress bar advances with the textures, and **Cancel** stops the export
   without leaving a half-written file. In Blender: **File > Import > glTF 2.0**, and
   **Material Preview** to see the textures.
8. That same window lists the animations that fit the model, by package, as it finds them: the
   first ones at once, and the whole game in about ten seconds the first time. Tick the ones you
   want; the filter helps to choose, and **All** and **None** act on what it shows. With none
   ticked the model comes out without animations. In Blender each one is an action: pick it in
   the **Action Editor**. Set the scene to 30 fps before importing, so that every key falls on a
   whole frame.

The **Split internal resources** option extracts each member under its own name. Turning it off
keeps the secondary segments as `.obp`.

The **Also save DDS textures as PNG** option leaves a `.png` next to each extracted `.dds`, which is
kept. It starts off, and it is remembered. The textures of each package are converted after reading
it: the bar keeps room for them, and the line below says which one it is on. It takes a while, about
a second per million pixels, so it is best used on what you need and not on the whole game.
**Cancel** stops once the current texture is done.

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

Extract a package and save its textures as PNG too:

```powershell
python -m darkstractor extract --output .\extraction --archive media.upak --filter media/characters/death. --png
```

Export the models and objects of a package to GLB, or only those whose name contains a text:

```powershell
python -m darkstractor glb --output .\models --filter characters/belial --inner-filter belial.o3d
```

`--filter` is looked for in the path of the package and is required; `--inner-filter`, in the name
of the `.2` or the `.o3d`. `--scale 0.03` multiplies the game's units by 0.03, and
`--texture-size` (512, 1024, 2048 or 4096) is the largest side of the textures, 2048 by default.
A model that fails is reported and the rest go on.

List the animations that fit a model, and export it with some of them:

```powershell
python -m darkstractor clips --filter characters/belial --inner-filter belial.o3d
python -m darkstractor glb --output .\models --filter characters/belial --inner-filter belial.o3d --clips "Run_*" --clips Idle
```

`--clips` takes the whole name of an animation, in upper or lower case, with `*` and `?` as
wildcards, and can be repeated; `--clips "*"` takes them all. Each model only gets the ones that
fit it.

Use `--raw` to keep UPAK segments as `.obp`, and `--overwrite` to overwrite existing files, also
with `glb`. By default, duplicates get a numeric suffix.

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
  type 4 → collision data (sometimes a Havok tagfile); type 5 → `.bmat`; type 6 → `.dds`, plus
  `<name>.png` next to it if you ask for it.
- Type 8 → `.anm`; type 9 → `.bnk`; type 12 → `.gfx`; types 11/15/20 → `.smf`, `.sam` and `.loc`.
- `anim_streams.upak` → numbered zlib streams; the extension identifiable from the header is
  preserved.
- Type 9 → the `.bnk` itself plus `<name>_wem/<id>.wem` with the audio it carries inside.
- `video` → exact `.bik` and `.sub` copies.
- `scripts.obsp`, `worlds.bin`, `worldnodes32.bin`, `worldnodes64.bin` → exact copies; each one
  is listed as its own container, under its real name.

An export to GLB is not part of the extraction: it writes `<name>.glb` in the folder the resource
would be extracted to, and nothing else. A `.2` and the `.o3d` with its name usually hold the same
model; when both are exported together and the `.o3d` draws the whole `.2`, only the `.o3d` comes
out.

## Known limitations

- The 3D viewer needs OpenGL, which every Windows has: with a graphics driver it uses the card,
  and without one Microsoft's software renderer, which is slow on large scenery. If no context
  can be created at all, the viewer says so and suggests exporting the model to GLB instead.
  It shows the rest pose, without animations, and an `.o3d` only draws the meshes that live in
  its own package: the rest are counted under the view.
- The viewer only uses the colour texture: no normal, specular or emissive maps, no blending
  and no shader effects, so ghosts, fire and other effects look solid. Alpha only cuts holes
  in the character shaders, where it is a mask (hair, capes, cloth). When the graphics driver
  has no S3TC, the textures are decoded in Python at up to 512 px, as in the preview. The first
  model whose material or texture lives in another package builds a name index of the whole
  installation, which takes a second or two.
- The viewer only shows the bones, in their rest pose: it does not move them, nor tell how much
  each one pulls on the mesh. They come from the same skeleton as those of the GLB, so what is said
  below about how it is chosen goes for the viewer too. In a construct every piece hangs straight
  from the root, because the game has it so. Twenty objects have no bone or node to show, and in
  them the button stays disabled. The first skeleton of a session takes about two seconds to find,
  but the model does not wait for it.
- The extraction writes models as `.2` and as OBJ, in their rest pose: OBJ has no skeleton, so
  bones and weights are not carried over. Static meshes are written in the space of the node they
  hang from, as the `.2` stores them: a model made of several pieces that its `.o3d` moves into
  place — gibs, about a quarter of the scenery — comes out with those pieces stacked at the
  origin. Characters, weapons and most objects are not affected, and neither is the GLB of the
  `.o3d`, which places every piece.
- There is no FBX export, and GLB files take the colour texture and the normal map of each
  material, but not its shine, its glowing parts or its effects, so ghosts and fire come out
  solid, as in the viewer.
- No file says which animations belong to a model. An animation is taken as its own when it
  repeats the lengths of its bones, or, if it moves too little to tell, when it is in the same
  package. A scene between two characters is listed for both, and each one takes only its part;
  so is the one in which Death opens a chest.
- The body of a character moves in place, as the game stores it. How far it walks is in a loose
  bone, `Node Motion`: copy its movement to the armature, or use it as the root motion node of an
  engine.
- An animation carries the keys of the game: positions, turns and scales. It does not carry the
  cloth and hair that the game simulates, which only follow the bones they hang from, nor the
  values that its effects read. 64 animations are additive, such as flinches and the shapes of the mouth: the game adds them to whatever the
  character is doing, and here they come out added to its rest pose.
- A model with hundreds of animations makes a heavy file: the 1 007 of Death take 50 MB. They are
  written in about ten seconds, but Blender needs almost a minute to open them.
- GLB files keep the game's units unless told otherwise, and glTF reads them as metres: Death
  comes out more than 60 m tall. A scale of 0.03 leaves him at almost 2 m.
- Exporting to GLB takes its time, because the textures are decoded in Python: about three
  seconds for one of 2048 px. A character has a handful; some pieces of scenery, more than a
  hundred, so a smaller texture size helps there.
- Some characters come in several files: Absolom's torso, for instance, is in `absolom_body.o3d`
  and not in `absolom.o3d`, and the lid of the common chest, in `chest_normal_attachments.o3d` and
  `chest_normal_attachments_b.o3d`. Exported with the same scale and the same animations, they fit
  together. An `.o3d` only exports the meshes that live in its own package, as in the viewer; if
  there is none, it cannot be exported.
- The skeleton of a model is chosen by its bones, because no file says which one it is: the one
  that has them all and agrees best with their pose. In the whole game a single model with bones
  (`visual_armleg.2`) has none, and its bones come out without a hierarchy. Most weapons are
  modelled at the origin and not in Death's hand, so they carry only their own bones. With
  animations they also bring the ones they hang from, from the root to the hand. A weapon made only
  of pieces without bones, such as the claws, comes out where the hand is.
- Fifteen objects, most of them legendary pickups, hang from a node that is in no file. Their
  pieces come out at the origin, and the log says so.
- The `.mtl` names the colour texture as a `.dds` file in the same folder. It is found there when
  the texture lives in the same package as the model and that package was extracted too;
  otherwise extract the texture by name. The `.2` files under `maps/` are not converted, neither
  to OBJ nor to GLB.
- Saving the textures as PNG takes its time, because they are decoded in Python: just under a second
  for one of 1024 px, three for one of 2048 px, about fifteen for one of 4096 px, and about two and
  a half hours for the 15 254 of the game. Together the PNG files take about as much space as the
  DDS files.
- The PNG has the pixels as they are stored. Normal maps keep the Direct3D convention of the game,
  with the green channel pointing down, unlike in a GLB. A cubemap comes out as a single image with
  its six faces in a row, +X, −X, +Y, −Y, +Z and −Z from left to right, and a colour table, with its
  32 slices in a row. In 88 textures, nearly all of them maps and notices of the interface, there
  are transparent areas that their header does not declare: they come out black, as in the preview.
- A PNG that is already there is only replaced when existing files are overwritten; otherwise it is
  left as it is, and the log says so. The `.mtl` files point to the `.dds`, not to the PNG.
- `.wem` files stay in the original Wwise format. To interpret them by event or to play dynamic
  music, wwiser and vgmstream are recommended.
- The preview draws DDS textures only, and never above 2048 px on a side: larger textures (the
  game goes up to 4096 px) are shown reduced, though they are extracted whole. Of a cubemap or a
  colour table it only shows the first face or slice. It does not read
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
