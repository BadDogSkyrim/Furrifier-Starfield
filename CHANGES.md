# FSFTools changes

## Unreleased

The tools have a home of their own: `sf_racecheck`, `sf_tintbake`, `uv_transfer` and
`sf_texconv` came here from PyNifly's `scripts` folder, joining the furrifier. They find PyNifly
through `fsftools/deps.py`: the `PYNIFLY` environment variable, a development checkout, or the
PyNifly extension installed in Blender. esplib comes from pip.

- **The furrifier reads the game's archives.** Every file it needs, FSF's own and vanilla's, is
  found loose in Data or in the BA2s, as the game finds it: loose first, then the archives of the
  plugins in load order, the last loaded first, then the base game's. So it works on an installed
  kit, where FSF is packed, and `--facegen` and `--hair` no longer need `--assets`, which is now
  a fallback looked in after the archives: an unpacked copy can be older than a patch archive
  (MeshesPatch.ba2 changes 138 vanilla human nifs). Needs esplib with Starfield BA2 reading (versions 2 and 3, LZ4).
- **The furrifier as an exe.** `sf_furrify.spec` builds `dist/sf_furrify-v<version>.zip` with
  PyInstaller: the exe with Python, PyNifly and esplib inside, texconv beside it, and the docs.
  `fsftools.__version__` is its version, and the run banner shows it.
- **New: `sf_bakepresets`** bakes the FaceGen of each race's chargen NPCs: its presets and the
  player records its player plugin overrides (Player, ChargenFemalePlayer, the `_Swap` twins). The
  CK's own bake of these can come out wrong: a female hyena preset had a human-shaped shade over the
  head. Each bake goes with the plugin holding the NPC's winning record, so a player plugin ships its
  own faces; `--install` puts them in those mod folders and sets aside other mods' old bakes of the
  same NPCs. An NPC it can't bake, with no head parts or a tint texture that isn't there, is listed.

- **New: `sf_cleanup`** finds the nif, mesh, mat, dds and morph.dat files in a mod folder that no
  active plugin uses, following every nif and material. It only reports, unless told to `--move` them
  to an Unused folder (`--put-back` undoes that) or `--delete` them. It knows the files the game loads
  under names it makes up: FCT masks, `_thin`, `_overweight` and `_facebones` nifs, and NPCs' faces.
  It says when an inactive plugin uses some of the files, and stops if a plugin is empty or isn't the
  one deployed.
- **Fitted hair follows the race's own head, and nothing else.** For each expression and body-shape
  key the race's head has, a fitted hair now moves exactly as that head does. It used to add
  whatever Bethesda had tuned for the human head, which on a furry head mostly stretched the hair.
  Keys only the hair has (`Hat`) are kept. Every hair is fitted again on the next run.
- **Hairs already made for a race's head aren't fitted to it again.** A hand-made hair whose race
  list names HumanRace too was taken for a human hair, giving an `FSFCanine_FSFCanine_...` copy
  moved twice. The next run drops those copies.
- **`sf_racecheck` finds meshes that replace vanilla ones.** A nif made from a vanilla one and
  exported without a `mesh_path` of its own writes its `.mesh` over vanilla's name, and the human
  item changes shape with it. The check looks at every loose `.mesh` in Data, and says what changed,
  which mod it came from (with Vortex), which nifs use it, or that none does and it can be deleted.
  Give `--data` a folder of unpacked vanilla assets to compare with.
- **Clearer furrifier messages.** A run starts with a large banner saying when and what kind of
  run it is. Problems are all `WARNING` lines; one starting `Load order issue:` means another mod
  changed a record the furrifier needed, so it was left alone. Scars dropped because a race TOML
  has no `[scars]` are reported apart from scars its folder has no texture for. A design that
  isn't used says why: no such NPC, or a winning record that isn't human.
- **Generic NPCs vary again.** Many NPCs take their race, sex and face from a template, usually a
  list of faces, and their own record holds only a placeholder. The furrifier gave each of them the
  placeholder's look, so all 14 hireable specialists were women with the same hair. They're now left
  to their template when everyone it leads to is furrified, and the output plugin is much smaller.
  An NPC you design or pin in the scheme still gets its own look, and so does a family member or
  child whose template is an unrelated face.
- **Records whose reflection data can't be carried over are refused.** Some Starfield subrecords
  (`REFL` and the like) hold references that can't be renumbered. Vanilla records with them copy as
  before. One from another plugin, such as Shattered Space's Redeemed spacesuits, used to be copied
  with references pointing at the wrong file; now it's an error naming the plugin.
- **`sf_racecheck`: four findings are information, not warnings:** vanilla's own mismatched body
  and morph pairing, some morph keys with no displacement, source art beside the face textures,
  and a material vanilla's nif names that isn't in the base game's database.
- **NPCs keep their jewelry, in the race's own pieces.** A race TOML's `jewelry_prefix`
  (`"FSFCanine"`) names its jewelry set: a vanilla piece an NPC wears is swapped for the piece
  named like a fitted hair (`Human_Female_Jewelry_Hoops_F` -> `FSFCanine_Female_Jewelry_Hoops_F`).
  A piece with no copy in the load order is dropped, and the run lists those by piece with how many
  NPCs lost each, so you can see which to make next. A race without the key drops jewelry, as
  before. Children get none.
- **Design an NPC's look in the scheme.** An `[npcs.<EditorID>]` table sets any of race, breed,
  phenotype, skin tone, hair and facial hair and their colours, eye colour, tint layers and face morphs;
  what it leaves out is rolled as before. `--show <EditorID>` prints the NPC's rolled look as a
  table to paste in and edit. Names are checked against the race, and every mistake is listed with
  the choices. Quest copies share a design. See `docs/Designing_NPCs.md`.
- **Tint intensity is a multiplier on the layer's opacity,** in both the race TOMLs'
  `[[tint_layers]]` and the scheme's designs, in place of the plugin's raw INTV (1-128). 1.0 lays
  the layer on as its texture paints it (vanilla's usual INTV 64, and still the default); 0.5 is
  half as strong; up to 2.0 (INTV 128) pushes it toward solid. A number on the old scale is now an
  error, so an `intensity = 64` needs changing to `1.0`.
- **The FaceGen bake draws tints above 1.0 stronger.** It stopped at INTV 64, treating that as the
  most. The game's own bakes of vanilla NPCs show a higher intensity keeps pushing the layer until
  it's opaque: 2.0 doubles the texture's opacity. Rebake with `--facegen` for NPCs with tints above
  1.0.
- **Furrified children get FaceGen.** With `--facegen`, a child crashed the bake; it now bakes
  from its race's default face.
- **FormIDs are written the Starfield way.** A Starfield plugin numbers its masters by kind: full
  masters among themselves, its own records at the count of full masters, a small (light) master as
  `FE…` and a medium one as `FD…`. The tools wrote every master by its position, as Skyrim and
  Fallout 4 do, so once FSFNPC.esm mastered the small FSFHair.esm (or the medium SFBGS003.esm),
  every reference after it pointed one or more plugins off: the NPCs' hair read as SFBGS00D's
  records in xEdit and the CK, and overrides of NPCs from the DLCs and mods missed their NPCs.
  esplib now reads and writes the Starfield numbering, and every FSFTools reader and writer goes
  through `fsftools/formids.py`. **Rerun the furrifier** to rewrite FSFNPC.esm and FSFHair.esm.
- **The hair plugin's records are numbered for a light plugin.** FSFHair.esm numbered its new
  records after vanilla's chargen lists, which it overrides (3D9B1 and up). A light plugin's own
  records must be 800-FFF, so the game and the CK read the NPCs' hair as other records: no hair
  in the CK, a REFR in xEdit. A rerun renumbers an existing plugin's records into the range, and
  the NPCs furrified in the same run use the new numbers. After `--hair-only`, rerun the
  furrifier so the NPCs follow.
- **`--hair` puts the fitted hair on the NPCs.** It now implies `--keep-hair`. Alone it used to
  fit the hair and leave every furrified NPC bald.
- **Facial hair has a chance, and stays within its race.** A race's TOML can set
  `facial_hair_male` and `facial_hair_female` (0-1) in `[race]`. An NPC who misses gets no
  facial-hair part, and loses any vanilla beard. Unset is always, as before. A part is a candidate
  only if its RNAM lists the race or its crowd race, so a part with no RNAM is never picked, and a
  hyena no longer draws parts made for the fox alone. A chance above 0 with no parts to pick stops
  the run at startup.
  - The crowd heads follow the same chance: sf_tintbake reads `facial_hair_<sex>` from the
    recipe's `race_config` as its `[beards] percent` (0.7 is 70). Set there, the recipe must not
    set `percent` as well. Unset, the recipe's `percent` works as before.
- **sf_furrify's output goes in one folder.** `--out` is that folder, or a plugin in it: a folder
  gets `FSFNPC.esm`, a plugin name alone still goes in Data, and no `--out` is Data as before.
  Everything a run writes goes there. So **`--facegen` and `--crowd-skeleton` no longer take a
  folder**: they're switches, and write into the output folder. A name without a plugin extension
  is now a folder, not a plugin to add `.esm` to.
- **`--hair` fits the human hair to each race's head** before the NPCs are furrified (`--hair-only`
  stops there). Each hair is reshaped so it sits on the new head as it sat on the human one, with
  its `_facebones` companion. It gets a morph key for each of the head's keys that moves it:
  Bethesda's own key plus the difference between the heads where both have it, otherwise the head's
  key copied onto the hair. The ears move the hair under every key (`--ears-fixed` stops that); the
  hair's own shape is fitted with the ears hidden.
  - Races sharing a head share the hairs: `Human_Female_Hair_Bob` becomes
    `FSFCanine_Female_Hair_Bob`, in `FSFHair.esm` in the output folder.
  - A race's TOML picks its hairs: `[hair] include = [...]`, `exclude = [...]`, EditorID globs.
  - Hairs from mods in the load order are fitted too.
  - A rerun fits only the hairs whose sources changed, and rewrites records in place under their
    FormIDs, so a player's chosen hair survives. A hair no longer wanted loses its records.
  - A hair's cloth moves with it: each particle by its nearby hair's offset, each bone plane
    with its particle, and each collision capsule's radius by how far its particles moved from
    its axis (never so far that one starts inside). The cloth bones stay at their binds, so at
    rest the hair shows as fitted.
  - The fitted hairs are offered in the character creator. The hair plugin overrides
    `HeadPartsChargenOptionsMale`/`Female` with what the active player plugin's lists hold, plus
    each sex's fitted hairs. It takes in every race's player plugin's changes but masters none, as
    only one is active, so **load the hair plugin after the player plugins**.
  - A hair's extra parts (a hair tie, beads, the buzz cut's front) are fitted with it, as one
    piece, so a tie stays on its ponytail. The fitted hair names the fitted parts.
  - A part with no morph keys of a kind gets no morph file for it: an empty `morph.dat` crashes
    the CK.
  - **Crowd hair and hats are fitted too**, when the crowds are furry. Each breed's first crowd
    head of each sex (md1 before md2) gets every crowd hair and hat, every LOD; breeds with the same
    first heads share the fit, and the breed's other heads wear it. The source is vanilla's first
    crowd head. Crowd heads have no HideEar morph, so the fit folds their ears as the race's own
    head's HideEar folds its ears, and leaves out the arms. With `--keep-hair`, each breed's heads come with
    its own copy of the outfit's hair list, of copies of the armors naming the fitted nifs.
    `[hair] crowd_include` / `crowd_exclude` pick the armors (EditorID globs). Files go in
    `Meshes\Actors\<crowd head folder>\Hair\<head>`.
- **`--log FILE`** (sf_furrify) writes everything printed to a file as well, errors and tracebacks
  included, headed by the command line.
- **The FaceGen bake finds vanilla textures in `--assets`**, as it finds vanilla meshes.
- **A head part whose chargen morph doesn't fit its mesh stops the bake with its name**, the morph
  folder and the nif, instead of an IndexError from deep in the bake. A bake that stops prints an
  `ERROR:` line, not a traceback.
- **No human scalp masks on furry faces.** A human hair's scalp mask (its `NAM3`) is drawn for the
  human face's UVs. Fitted hairs leave it out, and the bake doesn't paint a kept human hair's.
- **`--keep-hair` keeps the fitted copy** of an NPC's hair when the load order has one, and says
  how many hairs had none. The FaceGen bake reads the fitted hair from the output folder, so it
  needn't be deployed first.

- **The scheme's `[run]` table gives your usual flags**, so the usual run is just
  `python sf_furrify.py`: `keep_hair`, `hair`, `facegen`, `crowd_skeleton`, `crowd_test`,
  `ears_fixed`, `verbose` (true or false) and `out`, `assets`, `log` (paths, relative to the scheme).
  A flag on the command line wins, and each switch has a `--no-` form to turn off one `[run]`
  turns on (`--no-facegen`).
- **A run ends with one line saying how it went:** `Done: no warnings.`, or how many WARNING
  lines there were, or how many NPCs weren't written (listed as `NOT WRITTEN:` with the
  reason, the first 20 of them). The families, quest copies,
  children and sample NPCs go to the `--log` file, and to the screen with `--verbose`.
- **The crowd manifests a race TOML names are checked, and a sex may have several.** A manifest
  must be the race's own and say its sex (one without was taken for male). A sex's several
  manifests (one recipe per UV layout, as the instructions say) are merged: their tails and beard
  colours must agree. A newer manifest for the same race and sex beside one the TOML names, that
  the TOML doesn't, is a warning: FSF's fox TOML named its female recipe's manifest from before
  the recipe was renamed, and fox females wore the wolf's tails. sf_tintbake's manifests also say
  which recipe wrote them.
- **The race TOMLs and the scheme are checked at startup, every mistake listed at once**, before
  the load order is read. An unknown key or table names itself and the keys that exist (a morph
  range under `[race]` says where it belongs; `skin_tone` asks if you meant `skin_tones`). A
  missing key or a value of the wrong kind is named. The scheme's names are checked too: a race in
  `[proportions]`, `[[class_probabilities]]` or a pin with no race TOML, a class builtin.toml
  doesn't make, a design on an NPC `exclude_npcs` leaves alone. Both FSF's hyena and wolf TOMLs
  had a stray `Ears = ...` under `[race]` that never did anything.
- **Per-sex settings follow one rule: `X` serves both sexes, `X_male` or `X_female` overrides
  it.** New are `skin_tones_male`, `extra_parts` and `facial_hair` (both sexes), and a breed's
  `skin_tone_override_male`. The old keys keep working.
- **Every chance is 0-1.** A morph range's `chance` was a percent (default 100): now 0-1 (default
  1.0), and a value over 1 is an error that says what to write. sf_tintbake's `[beards] percent`
  is now `chance`, 0-1, and it reads the race TOML through the furrifier, so its tones and beard
  chance follow the same rules.
- **A breed's phenotypes can be a table**, `phenotypes_male = { male_wolf_md1 = 50,
  male_wolf_md2 = 50 }`, like every other set of weights. The list of pairs still works.
- **`tint_plugin` may be a path relative to the race TOML**, like `crowd_manifests`.
- **`[exclude] npcs = [...]`** works anywhere in the scheme. `exclude_npcs` still works above the
  first table; below one, TOML files it under that table, and that's now an error saying so.
- **`_HUMAN` as a pin** keeps an NPC human anywhere, not only inside a family.
- **A mistake in the files stops the furrifier with one `ERROR:` line**, not a Python traceback:
  a race TOML that doesn't parse (now named), a file that isn't there, texconv missing. `--verbose`
  adds the traceback.
- **A pinned child keeps its pin.** A child placed by its EditorID (`..._Daughter` beside
  `..._Mother`) took its parent's race even when `[npc_assignments]` or its design named its own.
- **A tint layer with no `options` is a startup error** naming the layer; it used to stop the run
  deep in the NPC loop. `probability = 0` with `options = []` still turns a slot off. A
  `probability` outside 0-1 is an error too.
- **`--show` works for an adult with no phenotype** (a race without breeds), and matches EditorIDs
  as `--only` does: in any case, globs included.
- **FaceGen: NPCs from different plugins with the same local ID** (two light plugins both start at
  0x800) no longer swap normal maps, or stop the bake, when they land in one batch. The warning
  for a phenotype missing from the face skin tones names the race's own group, not the fox's.
- **An NPC the writer refuses takes back the masters it added**, so the output never masters a
  plugin nothing in it uses.
- **race_copy refuses a record its renaming leaves unchanged.** Copies are found again by their
  new EditorIDs, so such a record was copied anew on every run, doubling each time.
- **An `--overlay` view is kept between runs** while nothing it was built from has changed, so a
  second run starts in a moment instead of relinking thousands of files. Two runs at once share it.
  Clearing an old view is safer: it never follows a folder link into Data, on any Python (before
  3.12 it could, and delete Data's files through it), and a folder that isn't a view is refused.
- **`--overlay DIR`** (sf_furrify, sf_racecheck, sf_tintbake): a folder laid out like Data whose
  files win over Data's, like a mod installed but not deployed. Run against an undeployed mod, or
  check FSFPlayer_HYENA while FOX is the deployed one. The tools read through a merged view made of
  links, so nothing is copied. An `overlay.toml` there (`replaces = [...]`) hides the deployed files
  of the mods it stands in for.
- **FaceGen bakes match the Creation Kit's in more cases.** Each fix was measured against a CK bake.
  - A beard's or hair's follicle mask (the head part's `NAM3`) is now painted on the face in the
    NPC's facial-hair or hair colour, and lowers roughness under it (the colour's first byte is the
    roughness). With no hair colour, the mask paints black and leaves roughness alone.
  - A mask tint with no colour (`NNAM` 00000000) paints black. It used to paint the mask itself
    over the whole face.
  - A tint's strength is `INTV`/63, not /64. 64 still means full strength.
  - A phenotype with no `_ao`/`_rough`/`_normal` maps no longer stops the bake. Its sliders are
    left out of the texture blend, so that region gets the default maps.
  - A race without `FCTP` (HumanRace) takes its face maps from `actors\human\faces\chargen`.
- **Baking an NPC as it stands reads its phenotype for its own sex.** The male and female
  phenotype tables share their ids, and a male used to get the female table's name.
- **The tests have their own NPCs**, in `tests/fixtures/fsftest/FSFTest.esm`, written by
  `tests/make_test_plugin.py`, and the CK's bake of them. FSF's own presets can change freely.
- **race_copy can run again.** On a plugin that already has the new species, it rewrites the copies
  in place under their FormIDs, instead of adding a second set with the same editor IDs. Hand edits
  to the copies are overwritten, and a copy renamed by hand comes back under the config's name.
- **The furrifier's scheme and race definitions default to `Data\FSFTools\furrify`,** where a
  mod ships them. `--scheme` and `--races` still name others. The classification rules
  (`builtin.toml`) ship with the tools.
- **Paths in a race definition are relative to the file,** so a mod's data folder works wherever
  it's deployed. `crowd_manifests = ["../../crowd/fox/CrowdHead_fox_male.variants.json"]`.
- **`sf_racecheck.py` says which nifs use a material** it reports on: each finding lists
  `used by <nif> (<shape>)` for every shape that names it. A material it can't find, that vanilla's
  nif of the same name names too (a fitted copy of a vanilla hair), is a warning naming that nif,
  not a failure: it's probably in a DLC's own material database, which the checker doesn't read.
- **`sf_racecheck.py` and `sf_tintbake.py` warn about vertices with no skin weight** in a crowd
  head or its `_faceBones` companion. The game can't place them, so those parts don't show.
- **`sf_racecheck.py` fails a race that can't show spacesuits.** Starfield shows a spacesuit
  only on HumanRace, HumanCorpseRace, ChildRace, or a race with the keyword
  `RaceAllowShowSpacesuit`; giving the race HumanRace as its Armor Race doesn't help. A custom
  race without the keyword wears no visible suit: the player's suit is invisible, and NPCs
  dressed only by a space outfit (The Hunter, Lin, the Argos miners) stand naked. Crowd
  races are exempt, as vanilla crowds don't wear spacesuits.
- **`sf_racecheck.py` resolves tint-group references by editor ID, as the game does.** A
  Complex tint group's entry names its target by editor ID. `sf_racecheck` was building the
  name from the target's group name (TNAM) instead, which only agrees when the editor ID is
  `SimpleGroup_` + TNAM. A dermaesthetic filter pointing at `…SkinTone1` when the group's
  editor ID was `…SkinTone01` passed the check, and the character creator offered no
  dermaesthetic options at those skin tones. It now fails such an entry and names the editor
  ID it should use. `sf_tintbake.py` follows the same rule.
- **`sf_racecheck.py` no longer fails a face for a few empty morph keys.** It said a declared
  key with no displacement makes the head invisible. What's actually proven is narrower: a
  `morph.dat` with no data at all crashes the CK, and that's still a failure. Some empty keys
  among real ones render fine. 246 of vanilla's 1,194 morph files have them, and a fox head
  shipping two empty squint keys shows normally. They're now a warning that names the keys,
  since those morphs won't move anything when the game drives them.
