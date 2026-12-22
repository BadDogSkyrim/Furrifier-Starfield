# FSFTools

**WIP Not ready for prime time**

Tools for building furry races for Starfield, and for putting them into the game's population.
They ship with FSF (Furry Starfield), and work for any custom race. Well, theoretically, anyway. Starfield is its very own special kind of weird. Instructions to come.

| Tool | What it does |
|---|---|
| `sf_furrify.py` | Makes the NPC population furry: classifies human NPCs, assigns races by weighted probability, and writes one plugin with the NPC overrides and the crowd outfits and heads. Optionally bakes their FaceGen. |
| `sf_racecheck.py` | Audits a custom race: records, head parts, morphs, materials, textures, tint groups and crowd heads. Also lists loose meshes that replace vanilla ones. Run it first when a race misbehaves. |
| `sf_tintbake.py` | Bakes crowd-head variants. A crowd head has one texture, so the variety chargen gets from skin tones and tint layers is baked into separate textures and heads. |
| `uv_transfer.py` | Paints part textures (head, eyes, hands...) onto a joined mesh's UV layout, as crowd heads need. Runs inside Blender to make the map, and from the command line to paint. |
| `sf_texconv.py` | Converts PNG texture sets to DDS the way vanilla stores each kind. |
| `sf_races.py` | Builds the races into FSF.esm: a new species copied from an existing one (its own records copied, the rest shared), then every child race. |
| `sf_cleanup.py` | Finds the files in a mod folder that no active plugin uses, directly or through nifs and materials, and moves them out or deletes them when told to. |
| `sf_bakepresets.py` | Bakes the FaceGen of each race's chargen presets and player records, and with `--install` puts each in the mod that holds its plugin. |

## Installing

- Python 3.11 or later, with `numpy` and `Pillow`.
- [PyNifly](https://github.com/BadDogSkyrim/PyNifly) installed in Blender. The tools use its `pyn`
  library and DLL from the installed extension. Set `PYNIFLY` to a PyNifly folder to use another.
- esplib: `pip install esplib`, or set `ESPLIB` to its folder.

## Data

A race's data ships with its mod, under `Data\FSFTools`:

```
FSFTools\
  furrify\scheme.toml          which NPCs become which race
  furrify\races\<Race>.toml    each race: tones, tint layers, breeds, morph ranges, crowd manifests
  furrify\race_copies\         species copies, for sf_races build
  furrify\fit_heads\           stand-in heads for the hair fit (fit_heads.toml): the child heads with HideEar
  crowd\<race>\                sf_tintbake recipes, UV maps, paint scripts and variant manifests
```

The furrifier reads `scheme.toml` and `races` from there by default. Paths inside these files are
relative to the file, so the folder works wherever it is deployed.

## Docs

- `docs/Scheme.md`: every table of `scheme.toml`, including `[run]`, the usual flags.
- `docs/Race_TOML.md`: every key of a race TOML.
- `docs/Crowd_Race_Instructions.md`: building a crowd race, end to end.
- `docs/Designing_NPCs.md`: setting one NPC's look by hand in the scheme (`[npcs.<EditorID>]`, `--show`).
- `docs/plan_*.md`: design history: how the tools came to be. Where they disagree with the code or
  the reference pages, the code and the reference pages are right.

## Tests

```
python -m pytest                    # the tools; reads the game's Data folder
python -m pytest --fast             # only the tests that need no game: seconds
blender --background --python tests/blender/run_blender_tests.py      # uv_transfer in Blender
```

The tests never read the live mod. They keep their own race and scheme files in `tests/fixtures`,
and a snapshot of FSF (`tests/fixtures/fsf`: its plugins and the files the tests use), read through
an `--overlay` view of the game's Data that hides the deployed FSF and the furrifier's own deployed
output (FSF_test, FSF_Gameplay). Their load order is `tests/fixtures/Plugins.txt`, never the game's.
Vanilla is read live: Starfield's plugins and the unpacked assets
(`C:\Modding\Starfield\00StarfieldAssets`). The Blender tests need a PyNifly source checkout for its
test harness.

A full run stops at once if Vortex has the gameplay profile deployed (FSF_Gameplay): switch to the
test profile, or run `--fast`.

Refreshing the snapshot (`tests/make_snapshot.py`) is expected to break some tests: each is either
too specific or a real bug. The CK's FaceGen references must be re-baked from the same FSF:
`tests/fixtures/ck_bake/README.txt`. The crowd manifests and their nifs are cut down from the FSF
mod's current bake by `tests/make_crowd_fixture.py`: rerun it when the tests should follow a rebake.
