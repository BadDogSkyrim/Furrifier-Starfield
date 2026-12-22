# Starfield Furrifier: release notes

## v0.5.0 (2026-12-22)

The first release of the Starfield furrifier as a program you can run: no Python, no Blender.

The furrifier makes Starfield's people furry. It reads your load order, decides which NPCs become
foxes, hyenas or wolves (or stay human), and writes a plugin that changes them. It also fits the
game's hairstyles to the furry heads, gives the crowds furry heads and outfits, and bakes every
changed NPC's face.

Furry Starfield's NPCs download is the same thing, already run on the base game. Run the furrifier
yourself if your load order has mods that add or change NPCs, or if you want different choices:
more wolves, no hyenas in the UC, a particular NPC as a fox.

### What you need

- **Furry Starfield 0.5** from Nexus, installed and enabled. It holds the races, and the files the
  furrifier works from: `Data\FSFTools\furrify`.
- Its requirements: SFSE and Character Creation Extended.
- Windows, 64-bit.

Don't use the furrifier's output and Furry Starfield's NPCs download together: both are
`FSFNPC.esm` and `FSFHair.esm`. Pick one.

### Running it

1. Unzip `sf_furrify-v0.5.0.zip` anywhere. Keep the folder together: the exe needs `_internal`
   and `texconv.exe` beside it.
2. Open a command prompt in that folder and run it, sending its output to a new, empty folder:

   ```
   sf_furrify.exe --out "C:\Games\FurrifierOutput" --log "C:\Games\FurrifierOutput\furrify.log"
   ```

3. Install that folder as a mod in your mod manager (with Vortex: drag it onto the Mods page, or
   zip it first) and enable `FSFNPC.esm` and `FSFHair.esm`, after Furry Starfield's own plugins.

Without `--out` it writes straight into the game's Data folder. That works, but your mod manager
won't know about the files, and a later run will overwrite them.

The run reads the load order of your current game setup, so deploy the profile you play before
running it, and run it again after adding or removing mods that change NPCs or outfits.

The last line says how it went. `WARNING` lines are worth reading; the log has all of them.

### Choosing who becomes what

Everything is set in `Data\FSFTools\furrify\scheme.toml`, which Furry Starfield installs: how
many of each race, per kind of NPC (UC military, Crimson Fleet, citizens...), NPCs pinned to a
race or left human, NPCs left out. Its `[run]` table holds the usual options, so a bare
`sf_furrify.exe` does a full run: hair fitting, faces and crowds included.

Edit a copy rather than the installed file, and point the furrifier at it with
`--scheme "C:\path\to\scheme.toml"`: a mod manager will put its own copy back.

The guides are in the `docs` folder:
- `Scheme.md`: everything in scheme.toml;
- `Designing_NPCs.md`: setting one NPC's look by hand, and `--show <EditorID>`, which prints an
  NPC's rolled look for you to edit;
- `Race_TOML.md` and `Crowd_Race_Instructions.md`: for making races of your own.

`sf_furrify.exe --help` lists every option.

### Notes

- Furry Starfield packs its files in BA2 archives. The furrifier reads them, and the game's own,
  where the game does: loose files first, then each plugin's archives in load order.
- A full run takes about 15 minutes (base game and DLC: 1600 NPCs, 1500 hairs fitted, 1560
  faces baked), and its output needs about **15 GB** of disk: the faces are written uncompressed,
  as the Creation Kit writes them. Furry Starfield's NPCs download is smaller because its faces are
  compressed.
- Tested with Vortex. Mod Organizer 2 is untested.
- `texconv.exe` is Microsoft's DirectXTex texture converter (MIT license), used for the face
  textures.
