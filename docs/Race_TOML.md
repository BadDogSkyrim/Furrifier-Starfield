# The race TOMLs: reference

One file per furry race, in `Data\FSFTools\furrify\races\` (or the folder `--races` names). The
furrifier reads every `*.toml` there. sf_tintbake reads the same file through a recipe's
`race_config`, for the tones, breeds and beard chance.

Everything is checked when the furrifier starts. An unknown key or table, a value of the wrong
kind, or a name the race's plugins don't have stops the run, with every mistake listed at once.

Three rules hold throughout:

- **Chances are 0 to 1.** 1.0 is always, 0 never, 0.25 a quarter of the NPCs.
- **Weights are relative.** 40 and 60 are 40% and 60%. 0 leaves something out without deleting it.
- **Per-sex settings:** `X` serves both sexes, and `X_male` or `X_female` overrides it for one
  sex. `skin_tones = [0, 1, 2]` with `skin_tones_female = [0, 1]` gives males 0-2 and females 0-1.

## `[race]`

| Key | Kind | What it is |
|---|---|---|
| `editorid` | name, **required** | the race's EditorID |
| `plugin` | name, **required** | the plugin that defines it (`FSF.esm`) |
| `crowd_race_editorid` | name | its crowd race, if it has crowds |
| `child_race_editorid` | name | its child race, made by `sf_races build` (`<X>Race` → `<X>ChildRace`). It starts with the adult's head parts; a child head of its own (one part for boys and girls, performance morphs with HideEar, the adult UV layout, its race list naming the child race) goes on the child race in the CK, and a rebuild keeps it. Children wear the child race's parts (not `extra_parts`: a child's tongue is an extra part of its mouth), and the child hairs are fitted to its head, named for it: `FSFFoxChild_Head` → `FSFFoxChild_Male_Child_Hair_Bob`. Its face colour: the game builds a child's face at runtime (no FaceGen; `--facegen` skips children) and swaps the head material's colour for the NPC's skin-tone entry of the list the race's FSTT names, only if the colour is in that list. So give the child race an FSTT group of its own whose `male_default` and `female_default` name one list, and give the child head a material of its own whose colour is that list's entry 0. A rebuild keeps the FSTT; a child's skin tone counts in that list; `sf_racecheck` warns when either is off |
| `child_skin_editorid` | name | the child race's skin, shared by the races that name it: vanilla's child pieces (the jumpsuit body, the child hands) and the adult skins' pieces in the slots those leave empty (tails) |
| `crowd_manifests` | list of paths | sf_tintbake's `*.variants.json`, at least one per sex; a sex's several (one per UV layout) are merged. Relative to this file |
| `tint_plugin` | path or plugin name | the player plugin holding the race's own tint lists; read, never a master. A path relative to this file, an absolute path, or a plugin name looked for in Data |
| `skin_tones` (`_male`, `_female`) | list of numbers | the skin tones NPCs may roll, counted from 0. Default `[0]` |
| `extra_parts` (`_male`, `_female`) | list of names | head parts the race's HEAD list doesn't carry (a tongue) |
| `facial_hair` (`_male`, `_female`) | chance | the chance an NPC gets a facial-hair part. Unset is always, when the race has any. A miss also drops a vanilla beard. The crowd heads bake their beards at the same chance |

A facial-hair part is a candidate only when its RNAM lists the race or its crowd race.

## `[hair]`

The hair fitted to this race's head (`--hair`), as EditorID globs, matched in any case.

| Key | What it picks |
|---|---|
| `include` | the human hairs to fit; empty is all of them |
| `exclude` | hairs left out even when `include` matches |
| `crowd_include`, `crowd_exclude` | the same, for crowd hair and hat armors |

### Hand-edited hair

To keep a fitted hair you've edited by hand, give it a record of your own, in the race's plugin
(`FSF.esm`), under the EditorID the fit gives it (`FSFCanine_Male_Hair_Back_Buzz`). The hair stage
then leaves it alone. It doesn't fit it, writes no record for it in `FSFHair.esm`, and never deletes
or rewrites its files, even at the fitted paths. It still adds your record to the character creator's
hair list. The log says `<EditorID>: hand-made (FSF.esm), not fitted`.

Your record needs its own race list in `FSF.esm`. It can't use `FSFHair.esm`'s: `FSFHair.esm` loads
after `FSF.esm`, with `FSF.esm` as a master. Files at a path of your own (`Hair\Male\Edited\`) are
safest. At the fitted path they survive, but if you drop your record the next run fits the hair
again over them.

An extra part (a hair tie) goes with its hair: a hand-made hair names its own.

## `[scars]`

Where the race's scar textures are. An NPC keeps its own scar, drawn with the race's textures.

| Key | What it is |
|---|---|
| `folder` | **required**: the folder of the race's scar textures, relative to Data. Races can share one |
| `missing` | the scar to give an NPC whose own scar has no texture in the folder. Unset drops it |

```toml
[scars]
folder = "Textures\\Actors\\FSFCanine\\faces\\chargen\\postblenddetails\\scars"
```

A scar's textures are named for its key as vanilla's are: `<key>_color.dds`, with `_normal`,
`_ao` and `_rough` beside it (`scar_acrossnose_color.dds` for `Scar_AcrossNose`). The folder has
a scar if it has the `_color` texture. The furrifier warns at startup about a scar missing any of
the other three; the bake leaves those maps unscarred.

- **Kept:** the NPC's scar is written with its own key and strength, and the folder's `_color`
  texture as its path.
- **Dropped:** a scar the folder has no texture for is left off, or replaced by `missing`. The log
  says how many of each, by key, in an `INFO` line.
- **No `[scars]`:** the race's NPCs lose their scars.
- **FaceGen:** the bake lays the scar into the face's colour, normal, AO and roughness maps. An NPC
  with a scar gets maps of its own instead of sharing the phenotype's. The AO and roughness match
  the CK's bake; the normals are close but not exact.
- **Faces the game builds at runtime** (the player, children) don't read this folder. They use
  the game's scar groups (`SimpleGroup_Scars_color` and so on), whichever plugin overrides them last.

An NPC's design can set or remove its scar: `tints.Scars` (Designing_NPCs.md).

## `[[tint_layers]]`

One table per tint slot the race paints.

| Key | Kind | What it is |
|---|---|---|
| `slot` | name, **required** | the AVM slot (`Dermaesthetic`, `Complexion1`, `ComplexionMask1`) |
| `options` | list of names | keys of the slot's Simple group to pick from |
| `probability` | chance | how often an NPC gets the layer. Default 1.0. `probability = 0` with `options = []` leaves the slot off |
| `intensity` | 0.0-2.0 | a multiplier on the layer's opacity. 1.0 (the default) is the texture as painted, vanilla's usual; 2.0 doubles it |
| `colors` | list of names | for a mask slot, which keys of its Modulation group to colour from; empty is all of them |

## `[morph_defaults.<phenotype>]`

How each face region's morph is rolled, per phenotype. The key written on the NPC is
`<phenotype>_<region>`, and it must be one of the race's morph keys.

```toml
[morph_defaults.male_fox_md1]
Chin = { min = 0.5, max = 1.0 }
Neck = { chance = 0.5, min = 0.0, max = 0.5, skew = "low" }
```

| Setting | What it does |
|---|---|
| `chance` | 0-1, default 1.0. A miss leaves the key unwritten |
| `min`, `max` | the value's range, within 0-1. Default 0-1 |
| `skew` | `"even"` (the default), `"low"` (towards min) or `"high"` (towards max) |

A region not listed isn't written. That matters for textures too: a region's weight picks its
normal, rough and colour maps, and with no key it gets `<sex>_default`'s.

## `[[breeds]]`

Kinds within the race (red fox, fennec). Every NPC of the race rolls one.

| Key | Kind | What it is |
|---|---|---|
| `name` | name, **required** | |
| `weight` | weight | default 50 |
| `phenotypes_male`, `phenotypes_female` | weights | the face types it may roll: `{ male_wolf_md1 = 50, male_wolf_md2 = 50 }` (or `[["male_wolf_md1", 50], ...]`) |
| `skin_tone_override` (`_male`, `_female`) | list of numbers | the breed's tones, in place of the race's |
| `crowd_heads` | list of globs | which crowd variants are this breed's, by name |

A breed changes the race's morph ranges region by region:

```toml
[breeds.morphs.male_fox_md1]
Ears = { min = 0.5, max = 0.8 }
```

and can add keys from another phenotype of the same sex, scaled so a region's total stays within
1.0. Here a fennec breed's males get some of the red fox's nose:

```toml
[breeds.blend.male_fox_md1]
Nose = { min = 0.2, max = 0.4 }      # male_fox_md1_Nose, on males whose own phenotype is another
```
