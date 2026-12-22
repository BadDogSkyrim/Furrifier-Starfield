# Plan: the furrifier reads the game's archives

**Status:** approved and built 2026-12-22 (esplib reader, `fsftools/game_files.py`, tests); exe test on the kit profile next. Blocks the V0.5 release: the mod is going up, but
won't be released until the furrifier exe works on an installed kit.

## The problem

The furrifier reads every asset as a loose file in Data. The V0.5 kit packs FSF into
`FSF - Main.ba2` and `FSF - Textures.ba2`; only `Data\FSFTools` stays loose. On a player's
install, a plain run stops at once:

    ERROR: FSFWolfRace: crowd ruffs need Meshes\Actors\FSFCanine\Mesh\NoModel.nif in Data ...

(the exe, run against the kit profile, 2026-12-22). Behind that check, more of the run reads
loose files that are now packed. Vanilla files were never loose, so `--facegen` with a kept vanilla
hair, and `--hair`, already needed `--assets` (unpacked vanilla), even in dev.

## Goal

The exe works on a kit install with no extra setup: a plain run, `--facegen` and `--hair`, with no
`--assets`. Loose files still win over archives, as in the game.

## Part 1: esplib reads Starfield BA2s

`esplib.ba2.Ba2Reader` follows the Fallout 4 layout (already on esplib's TODO):

- Headers: version 2 and later have 8 more bytes after the first 24; version 3 has another 4, the
  compression method. The records start after the full header.
- Version 3 compresses with LZ4 block (method 3); version 2 (what Archive2 writes, and so our own
  BA2s) with zlib. esplib already depends on `lz4`.
- DX10: the chunk records as Starfield writes them, and the DDS rebuilt with esplib's
  `_build_dx10_dds_header`. A working reader is in
  `C:\Modding\Wright\sf_null_region_shade\scripts\sfba2x.py`.
- Loading string tables skips, with a warning, an archive it can't read. One bad archive no longer
  stops a plugin load.

Tests in esplib:
- a small version-2 archive made by Archive2 (GNRL and DX10), checked byte for byte against the
  files it was made from;
- vanilla version-3 archives read live, a GNRL nif and a DX10 texture (skipped without the game);
- the FO4 tests unchanged.

## Part 2: one way to get a game file in FSFTools

A new `fsftools/game_files.py`, built on the FO4 furrifier's `AssetResolver` (loose first, then
archives, opened lazily, one bad archive skipped). Where a file is looked for, first wins:

1. the run's own output folder (a fitted hair not yet deployed), as `find_asset`'s `first` does now;
2. loose in Data (or the `--overlay` view);
3. the archives, in reverse load order: each active plugin's `<plugin> - *.ba2` from the last
   plugin back, then the base game's own archives;
4. `--assets`, if given: a fallback (decided 12-22: an unpacked copy can be older than a patch
   archive, so the archives win).

What it offers:
- `exists(rel)`, `read_bytes(rel)`, `list_dir(folder)` (loose and archived names together, for the
  scars folder);
- `path(rel)` for code that needs a file on disk (pyn's `NifFile`): an archived file is extracted
  once into a temp folder for the run.

The archives are indexed the first time a file isn't loose, so a dev run with everything loose
never opens one.

Every loose-file read becomes a `game_files` call:

| Where | Reads |
|---|---|
| `crowd_builder.py:92` | `NoModel.nif` check |
| `crowd_builder.py:467-479` | crowd head morph.dat, nif, `.mesh` |
| `crowd_builder.py:795-836` | crowd skeleton source nifs (`--crowd-skeleton`), test batch |
| `race_data.py:289` | tint textures "not loose in Data" warning |
| `race_data.py:301` | scars folder listing |
| `race_data.py:63` | race TOML paths that point into Data |
| `facegen.py:175` `find_asset` and its callers | head part nifs, meshes, morphs, tint textures, FCT masks |
| `facegen.py:550` | FCT region masks folder |
| `hair_stage.py:211` | source hairs, heads |
| `preset_bake.py:89` | the tint pre-check |

Messages that say "in Data" or "loose in Data" change to say "in Data or its archives".

## Tests

The tests keep their own data. Today the FSF snapshot (`tests/fixtures/fsf`) is loose.

- **Unit:** a resolver over a temp Data folder holding a loose file and an archive with the same
  file and others. The loose file wins, the archived ones are found, `list_dir` merges both, and a
  later plugin's archive wins over an earlier one's.
- **Functional, the one that matters:** pack a cut of the FSF snapshot into a BA2 (Archive2), run
  the furrifier on a few NPCs with `--facegen` through the packed overlay, and compare with the
  same run on the loose snapshot. The plugin and every FaceGen file must be byte-identical.
- **Vanilla from archives:** the human FaceGen tests and the hair-fit tests run once without
  `--assets`, reading vanilla from the game's BA2s, and match their results with it.

## The exe

Then rebuild `sf_furrify.spec` and test it on the kit profile, as a player has it: a plain run,
`--facegen` and `--hair`, no `--assets`, output in a scratch folder. Then the release notes.

## Questions for Bad Dog

1. **Archive order.** Is "plugins' own archives by load order, then the base game's" right, or do
   you know of a mod that names its archives some other way and that the furrifier would need to
   read? [It should use the load order of the game.]
2. **`--assets`.** Once vanilla is read from the archives, `--assets` is only a speed-up (unpacked
   files skip the decompress). Keep it, or drop it? I'd keep it: the tests use it, and it costs
   nothing. [keep it]
3. **Speed.** Starfield's texture archives are large. I'll time a full `--facegen` run from the
   archives against one from `--assets`, and report before going further if it is much slower. [OK]
