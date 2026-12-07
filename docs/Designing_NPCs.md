# Designing an NPC

The furrifier rolls each NPC's look from the scheme and the race TOMLs. To set parts of one NPC's
look by hand, give it a table in `scheme.toml`:

```toml
[npcs.Crew_SarahMorgan]
skin_tone = 4
hair = "Human_Female_Hair_Bob"
eye_color = "Green"

[npcs.Crew_SarahMorgan.tints]
Complexion1 = { option = "Complexion03", intensity = 0.6 }      # 1.0 = as painted
ComplexionMask1 = { option = "Complexion_Muzzle", color = "Freckles_Dark" }

[npcs.Crew_SarahMorgan.morphs]
Chin = 0.6
```

Every key is optional. Anything you leave out is rolled exactly as it would be without the
design, so setting one part changes only that part.

## Start from what it rolls

```
python sf_furrify.py --keep-hair --show Crew_SarahMorgan
```

`--show` prints the NPC's look as a ready-made table, with every part filled in. Paste it into
the scheme, delete the lines you're happy with, and edit the rest. It writes nothing, so give it
your usual flags (`--keep-hair`) to see what your run makes. It takes more than one NPC:
`--show A --show B`.

## The keys

| Key | What it sets | Choices |
|---|---|---|
| `race` | the race, as `[npc_assignments]` does: it moves the NPC's family too | a race EditorID; for a child, the adult race |
| `breed` | the breed, even one weighted 0 | the race TOML's breeds |
| `phenotype` | the face type | the race's phenotypes for the NPC's sex |
| `skin_tone` | the skin tone, counted from 0 as in the race TOMLs | 0 up to the phenotype's tone count |
| `hair` | the hair | a hair EditorID, `"keep"` (its own) or `"none"` |
| `facial_hair` | the beard or ruff | one of the race's facial hairs for the sex, or `"none"` |
| `facial_hair_color` | the beard's colour | that beard's colour group |
| `hair_color` | the hair colour | that hair's colour group |
| `eye_color` | the eye colour | the `EyeColor` group |
| `tints.<slot>` | one tint layer | `"none"`, an option name, or `{ option, intensity, color }` |
| `morphs.<key>` | one face morph, 0.0 to 1.0 (0 removes it) | a region of the NPC's phenotype (`Chin`), or a full key from another phenotype of the same sex (`female_fennec_md1_Nose`) |

- **Hair:** a vanilla hair name (`Human_Female_Hair_Bob`) is turned into its copy fitted to the
  race's head. The hair must be fitted already: add it to the race TOML's `[hair] include` and run
  with `--hair`.
- **Hair and eye colour** are never rolled. An NPC keeps its own vanilla colours unless the
  design sets them.
- **Tints:** only the slots the race TOML has `[[tint_layers]]` for. A designed tint ignores the
  layer's chance. `intensity` multiplies the layer's opacity, as in the race TOMLs: 1.0 lays it on
  as its texture paints it (vanilla's usual, and the default), 0.5 at half that. Above 1.0 pushes
  it toward solid, up to 2.0, which doubles the opacity, so any part painted half-opaque or more
  goes fully opaque and the soft edges harden. Without `intensity` it takes the layer's. Without
  `color`, a mask slot's colour is rolled.
- **Scars:** `tints.Scars` when the race TOML has `[scars]`: a scar's key (`"Scar_AcrossNose"`) the
  race's scar folder has, or `"none"` to remove the NPC's own. Without `intensity` it takes the
  strength of the NPC's own scar, or 1.0 if it had none.
- **Morphs:** a region's total can't pass 1.0. Rolled blends shrink to fit beside the values you
  set.

## Rules

- **Mistakes stop the run.** A name the race doesn't have is an error that lists what it does
  have, and every mistake is listed at once. A design for an EditorID that isn't in the load order
  is only a warning.
- **Quest copies share a design.** Copies are one person (Sam Coe at the Lodge and on your crew),
  so a design on either copy is both copies'. Designing two copies differently is an error.
- **A race in both places is an error.** Pin the race in `[npc_assignments]` or in the design, not
  both. `--show` comments out the race line for an NPC that's already pinned.
- **Children** take race, breed, skin tone, hair, hair colour, eye colour and tints. A child race
  has no phenotype, morphs or facial hair, so setting those on a child is an error. A child's
  `skin_tone` counts in its child race's tone list (see `child_race_editorid` in Race_TOML.md).
- **The log lists designed NPCs** under "Designed NPCs", with the keys each one set.
- **`--facegen`** bakes whatever the design gives, hair colour included. It leaves children out:
  the game builds a child's face at runtime and never reads its FaceGen.
