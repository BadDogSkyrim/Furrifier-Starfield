# FSFTools TODO

## Never write through an existing file (Vortex hard links)
**Status:** to do (added 2026-12-24).
Vortex deploys staged files as hard links, so writing into an existing staged file also changes the
live game's Data copy. Every output should go through `safe_write` (a new file renamed over the old).
Still writing in place: `crowd_hair.py` (~234, ~237), `hair_stage.py` (~855), and `shutil.copy2` /
`copyfile` over existing targets in `crowd_builder.py` (~827), `facegen.py` (~682) and
`preset_bake.py` (~201-207).

## Check whether the Constellation Modular Outfits mod's outfits block the tail

**Status:** to do (added 2026-12-23).

Check the outfits in "Constellation Modular Outfits - Tank Tops - Jackets - T-Shirts - Parkas"
(https://www.nexusmods.com/starfield/mods/11631) on a furry race, and see whether any of them
hide the tail. If one does, find out why from its ARMA slots, and decide whether the furrifier
should handle it.

## Chargen "human shade" without CCE: the Null face region darkens

**Status:** parked 2026-12-22; V0.5 requires Character Creation Extended. Notes, measurements and
scripts: `C:\Modding\Wright\sf_null_region_shade\NOTES.md`.

Without CCE's `bNormalizeBlendShapes`, the live chargen blend (and the CK's bake) darkens the face's
Null area, outside every FCT region, to about 0.7 on a female hyena preset: a shade with the human
outline of our FCT masks. Next: a CK experiment with test NPCs to find what sets the Null area's
weight, then fix the race data if it comes from there.

## In-game test: is NNAM required in a facial-hair colour SimpleGroup?

**Status:** waiting for Bad Dog to test (added 2026-11-26).

`SimpleGroup_FSFCanine_Crowd_Beard_Colors` was made in xEdit and five entries had no NNAM.
Wright added the five missing NNAMs, each 4 zero bytes. The canine colours didn't work until the
group was also registered in `ComplexGroup_FacialHairColor_FSFFox_AVMDEXT`, so it's still
unknown whether NNAM matters. The current FSF.esm has every NNAM.

**Test:** remove the canine group's NNAMs from a copy of FSF.esm, deploy it, and check that the
hyena beards still take the canine colours. Keep the current FSF.esm as the backup.

**Then:** a `sf_racecheck` check that every HDPT `NAM2` resolves through
`ComplexGroup_FacialHairColor` or an `_AVMDEXT` of it. That check would have caught the missing
registration. Add the NNAM rule too if the test shows it matters.

## `sf_racecheck`: check every head part's morphs, not just the face's

**Status:** done 2026-10-23 (uncommitted): `check_part_morphs` on every head part
`check_head_parts` walks; `check_morphs` (face) also FAILs a zero-record file.
TEST_SF_RACECHECK_PART_MORPHS. FSFFoxRace: all 12 parts with morphs pass.

`run()` calls `check_morphs` only for the race's own Face head part (`own_face` -> `MNAM`). Any
other head part with a morph -- facial hair, eyebrows, ears -- goes unchecked, so the empty
`FSFFox_Ruff01` morph above was only found after it crashed the CK.

**Do:** for every non-official head part valid for the race (the set `check_head_parts` already
walks), resolve `MNAM` -> MRPH and run the morph-vs-.mesh vertex count on its TCMP/TMPP morph.dat.
A morph.dat with zero records is a FAIL ("crashes the CK"). Individual empty keys on a non-face part
are normal (see the item above) -- at most an INFO count, never a WARN. The race's `MPGM`
declared-keys-must-have-data check stays face-only.

**Where:** `sf_racecheck.py` (`check_head_parts`, `check_morphs`). Test with a real-looking
head part whose morph.dat has zero records.

## Crowd-head variants: teeth options

**Status:** done 2026-10-22 (uncommitted): a part painted `"teeth"` takes a TeethCustomization
option; `[teeth]` code (default `t`) and exclude; `_t<n>` after the eye code, only when some part
uses `"teeth"`. TEST_SF_TINTBAKE_TEETH.

`sf_tintbake.py` paints every variant's mouth with one fixed texture, named in the recipe's
`[parts]`. The race offers teeth options in `TeethCustomization` (the fox has two: Teeth_Clean,
Teeth_Dirty). Make teeth a choice like the eyes: a `"teeth"` part role, options from the group,
a `[teeth]` code and exclude list, and the option in the variant name.

## Crowd bake: fennec (and other sub-species) skin tones

**Status:** parked (Bad Dog 2026-10-19, not ready to decide).

A recipe's `phenotype` picks the face skin tones every head in its `heads` folder starts from, so
`crowdf_fennec_md1` bakes with `female_fox_md1`'s tones. Fennec may be the equivalent of
Starfield's ethnicity, which would tie each sub-species to its own set of skin tones. Options when
it's time: a recipe per sub-species, or the phenotype taken from the head's name.

## Future: weights on colours (tint masks, beards)

**Status:** future (Bad Dog 2026-11-20). Not needed for the hyena; wanted mainly for beard colours.

A generic syntax for weighting colours, the way `weights = { Label = n }` weights options. Today a
mask layer's colours (a Modulation group, or a `#rrggbb` list) all take the mask option's weight,
so a recipe can't say "Rusty_black rarely" or "never Black". Beards are the bigger want: `[beards]
colors` names the Simple AVM group the addon points at, and the game picks from it at random, so
weighting there isn't a bake-time choice -- it would have to be written into the group the plugin
builder makes (repeated entries, or a trimmed group per breed). Design one syntax that serves
both: labels as the group's LNAMs (case as in the plugin), 0 = never, unnamed = 50.

## `sf_racecheck`: read every material database, not just the base game's

**Status:** to do (Bad Dog 2026-11-23: "reading all the archives might be good").

The checker looks materials up in `materials\materialsbeta.cdb` from a loose --data folder only.
The game's BA2s hold more: `materials\creations\<name>\materialsbeta.cdb` for ShatteredSpace,
SFBGS003, 007, 008, 00D, 047 and 050 (archive_names lists them). Read each out of its BA2 (GNRL
entries, zlib; see the BA2 recipe in memory) and look a material up in all of them. Then a DLC
material is found, not merely excused because vanilla's nif names it. SFBGS001's hair material
(`materials\actors\dlc001\human\hair\sfbgs001_short_hair_shared.mat`) is in none of the names
listed so far: find where it lives first.

## Tests: `tests/out` holds only the latest run's output

**Status:** to do (Bad Dog 2026-12-07).

Test output in `tests/out` is kept for Bad Dog to check, then can go. Clear it at the start of each
pytest session (a session hook in `conftest.py`), so a run's results stay until the next run.

`data_view` (the merged view of Data that `fsfdata.game_data()` reuses between runs) may stay, but
not under `tests/out`: `out` is for test output only. Move it (`fsfdata.VIEW`, `make_snapshot.py`
`VIEW`) somewhere of its own, e.g. `tests/data_view`, gitignored. It's hard links and junctions
into Data: delete the old one with `overlay.clear_view`, never a plain recursive delete.
