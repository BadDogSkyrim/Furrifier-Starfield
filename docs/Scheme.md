# scheme.toml: reference

The scheme says which NPCs become which race, and how the furrifier runs. It lives in
`Data\FSFTools\furrify\scheme.toml` (or wherever `--scheme` points). Like the race TOMLs it's
checked when the run starts: an unknown table or key, a weight that isn't a number, or a race or
class that doesn't exist stops the run with every mistake listed.

Weights are relative: 40 and 60 are 40% and 60%, and a race alone means all of them. `HumanRace`
means "leave it human": give it a weight to leave some NPCs human, or pin an NPC to it. Nothing is
written for such an NPC, so it stays exactly as vanilla has it, and a child stays `ChildRace`.
(`_HUMAN`, the older spelling, still works.)

## Which race

### `[proportions]`

The default weights: for crowds, and for any class with no `[[class_probabilities]]` of its own.

```toml
[proportions]
FSFFoxRace = 100
FSFHyenaRace = 100
HumanRace = 20
```

### `[[class_probabilities]]`

Weights for one class of NPC. The classes come from `builtin.toml`'s rules (`CLASS_UC_MILITARY`,
`CLASS_CRIMSON`...); an NPC no rule matches is `CLASS_CITIZEN`.

```toml
[[class_probabilities]]
class = "CLASS_CRIMSON"
FSFFoxRace = 30
FSFHyenaRace = 60
```

### `[npc_assignments]`

Pins: an NPC always gets this race, and so does its family. `HumanRace` keeps it human.

```toml
[npc_assignments]
Companion_Andreja = "FSFWolfRace"
```

### Leaving NPCs alone

```toml
[exclude]
npcs = ["Companion_Vasco", "UC_Guard_*"]
```

`exclude_npcs = [...]` does the same, but only above the first `[table]`: below one, TOML files
it under that table, and the run stops to say so.

## Who shares a race

The furrifier finds families itself: surnames (the ones `builtin.toml` lists), quest copies of
one person (Sam Coe at the Lodge and on your crew), and children by their EditorID
(`..._Daughter` beside `..._Mother`). Each group shares a race. These tables add to it:

| Table | What it says |
|---|---|
| `[families]` | `Coe = ["Crew_SamCoe", "Crew_CoraCoe"]`: these share a race and breed, and each looks different |
| `[aliases]` | `Sam = ["Crew_SamCoe", "LC_SamCoe"]`: one person, sharing everything |
| `[parents]` | `Child_EditorID = "Parent_EditorID"`: a child the EditorIDs don't place |

A pin on any member moves the whole group. A child's own pin wins over its parent.

## One NPC's look

`[npcs.<EditorID>]` sets any part of one NPC's look by hand: see
[Designing_NPCs.md](Designing_NPCs.md).

## `[run]`

The flags your usual run takes, so it's just `python sf_furrify.py`.

```toml
[run]
keep_hair = true
hair = true
facegen = true
out = "C:/Modding/Starfield/Mods/FSF_test"
assets = "C:/Modding/Starfield/00StarfieldAssets"
log = "C:/Modding/Starfield/Mods/FSF_test/furrify.log"
```

| Setting | Kind | The flag |
|---|---|---|
| `keep_hair`, `hair`, `facegen`, `crowd_skeleton`, `crowd_test`, `ears_fixed`, `verbose` | true or false | `--keep-hair`, `--hair`... |
| `out`, `assets`, `log`, `plugins_txt` | path | `--out`, `--assets`, `--log`, `--plugins-txt` |

A flag on the command line wins, and each switch has a `--no-` form to turn off one `[run]`
turns on: `--no-facegen`. A relative path is relative to the scheme as the furrifier reads it,
usually the deployed copy in Data, so absolute paths are safer. What finds the scheme itself
(`--data`, `--overlay`, `--scheme`, `--races`, `--plugin`) can't be in it.

`hair = true` implies `keep_hair`: the fitted hair is for wearing.

## The end of a run

The last line says how it went: `Done: no warnings.`, or how many WARNING lines there were, or
how many NPCs weren't written (each listed as `NOT WRITTEN:` with its reason). A WARNING that
starts `Load order issue:` means another mod changed a record the furrifier needed to change: it
left that record alone, and the line says what that costs. A mistake
in the files is one `ERROR:` line instead, and exit code 2; `--verbose` adds the traceback. The
long listings (families, quest copies, children, sample NPCs) go to the log file, and to the
screen with `--verbose`.
