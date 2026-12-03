"""Bake Starfield crowd-head variants from a race's skin tones and tint layers.

A crowd head can't wear tint layers: it is one merged mesh (head, eyes, mouth, arms) with one
baked texture set. So the variety a chargen face gets from its skin tone and tint layers has to
be baked into separate crowd heads. This builds them from a recipe:

    python sf_tintbake.py bake recipe.toml [--dry-run] [--force] [--out FOLDER]

For every crowd-head nif in the recipe's `heads` folder it enumerates every combination of skin
tone and tint-layer option the race offers, keeps a stable random sample of `limit` of them, and
for each one writes:

    <name>_color.dds  the face composited in the chargen head's UV space, then painted into the
                      crowd-head layout (uv_transfer) with that tone's hands and an eye colour
    <name>.mat        the head's crowd material with only the colour texture changed
    <name>.nif        the head's nif and its _facebones companion, pointing at that material.
                      They keep the head's .mesh, morph and BoneTrn, so a variant costs only
                      its texture.

A head's body types are one head: <head>.nif (or <head>_average.nif, as a '_average' shape key
exports it), <head>_thin.nif and <head>_overweight.nif share one UV layout, so each variant is
baked once and written as <name>.nif, <name>_thin.nif and <name>_overweight.nif (each with its
companion), all on the one material. The manifest lists them under "nifs", by body type.

With a [tail] table, it also writes the race's tail once per skin tone in use, its material
switched to that tone's body texture: crowds have no skin tones, so a tail that matches its head
has to be a copy too. The plugin builder gives each head armor the tail for its tone. Run one
recipe per sex: each bakes that sex's tail, and the builder puts the male tails in the tail
addons' male model and the female tails in their female model.

It writes a manifest, <recipe name>.variants.json beside the recipe, that the plugin builder reads to write the
records. Normal, rough, metal and AO are shared by every variant of a head and are not touched.

The variants go under --out, or without it the recipe's first `data` folder, the game's Data.

The recipe (TOML; relative paths are relative to the recipe file):

    race = "FSFFoxRace"
    phenotype = "male_fox_md1"        # the face skin-tone entry the faces start from
    sex = "male"                      # optional: taken from the phenotype's prefix
    plugin = "FSFPlayer_FOX.esm"      # optional: it and its masters; default the active load order
    data = ["C:/Steam/steamapps/common/Starfield/Data", "C:/Modding/Starfield/00StarfieldAssets"]
    heads = "C:/Steam/steamapps/common/Starfield/Data/Meshes/Actors/FSFFox_Crowd/Mesh/Male"
                                      # a folder (every head in it), or a pattern on the nif
                                      # names, e.g. ".../Mesh/Female/crowdf_fennec_*.nif": a
                                      # recipe paints one UV layout, so one recipe per layout
    uvmap = "CrowdHead.uvmap.npz"
    race_config = "../../furrify/races/FSFFoxRace.toml"   # relative to this recipe
                                      # optional: the furrifier's race file. Each variant is
                                      # baked only in the tones of the breed whose crowd_heads
                                      # match its name, as the plugin build will sort it; a head
                                      # no breed takes is an error
    tones = [1, 2, 3, 4]              # optional: skin-tone indices, 0-based; default all (with
                                      # race_config, narrows the breeds' tones)
    limit = 40                        # how many variants in all, across every head
    seed = 1
    size = 1024                       # colour texture size

    [parts]                           # what each part of the uv map is painted with
    "CanineMaleHead" = "face"
    "CanineLeftEye" = "eyes"
    "CanineRightEye" = "eyes"
    "CanineHands" = "hands"
    "CanineMaleMouth" = "teeth"
    "CanineMaleTongue" = "teeth"

    [[layers]]                        # composited over the skin tone in stack order
    slot = "Dermaesthetic"            # options: the tone's chargen filter, as the creator offers
    code = "d"
    [[layers]]
    slot = "Complexion1"              # options: the group of that name
    code = "c"
    optional = true                   # "none" is an option too
    weights = { none = 100 }          # optional, any option table: see Weights below

    [eyes]
    code = "e"
    weights = { Dead = 0 }            # EyeColor options; 0 = never picked

    [teeth]                           # used when a part is painted "teeth"
    code = "t"
    weights = { Teeth_Clean = 80, Teeth_Dirty = 20 }   # TeethCustomization options

    [beards]                          # optional: a beard per variant, fitted to its head
    code = "b"
    chance = 0.5                      # about how many variants have one: 1 all, 0 none.
                                      # Leave it out when race_config sets facial_hair_<sex>:
                                      # that chance is used instead (0.7 -> 70)
    folder = "Beards"                 # under `heads`: <head>_<beard>[_thin|_overweight].nif
    colors = "FSFFox_Crowd_Beard_Colors"   # the Simple AVM group its addon names (colour)

    [tail]                            # optional: a tail per skin tone, to match the heads
    race = "FSFFoxRace"               # whose skin has the tail (default: the recipe's race)
    slot = 15                         # the tail addon's body slot
    nif = "Actors/FSFCanine/Mesh/Tail/CanineMaleTail.nif"   # optional: this sex's tail, under
                                      # Meshes; default the addon's model for the recipe's sex
                                      # (MOD2 male, MOD3 female)

A part is painted with "face" (the composite), "hands" (the tone's hands texture), "eyes" (an
EyeColor option), "teeth" (a TeethCustomization option), a texture -- a file path, or a path
under the data folders -- or #rrggbb.
A layer can name `files = [...]` instead of using the race's options. A mask layer (*_mask
textures) is painted each colour of its slot's Modulation group -- the one named like the slot,
as the game pairs them -- unless `colors` names another Modulation group (by TNAM or EDID,
case-sensitive like the game) or
lists its own: `colors = ["#rrggbb", ...]`. Colours past z are named aa, ab...

Names say what is in them: Crowd_Head_Fox_md1_sk2_d1c3e5 is head Crowd_Head_Fox_md1, skin
tone 2, option 1 of layer d, option 3 of layer c (0 = none), eye colour 5; a part painted
"teeth" adds t<n>, the teeth option. With [beards] bRuff01 (or b0, none) follows; the beard
doesn't change the texture, so the texture, material and nifs are named without it. Each variant gets one of its head's beards or none,
`chance` of the time, picked stably by name.

Beards: a crowd head's jaw and chin are in its mesh, and nothing morphs a beard to fit, so each
beard is exported per head and body type into `heads`\\Beards. Its colour comes from the AVM
group its addon names (`colors`), not the face texture; the plugin builder makes the addon. Option numbers count
from 1 in the race's own lists, so they don't move when the recipe weights one 0.

Weights: `weights = { Label = n }` in [eyes], [teeth] or a [[layers]] entry makes an option more
or less likely. Labels are the race's (case doesn't matter), "none" for an optional layer's
no-option, a file's name for `files`. Weights are relative; an option not named weighs 50, and 0
means never. A variant weighs its options' weights multiplied, and the `limit` sample is a
weighted pick: the same set every run, and with no weights the same set as ever.

Layers composite the way the chargen face does, in the stack's order and in linear space: a
full-colour layer (*_color) is laid over what's below by its own alpha, and a mask layer blends
its colour in by mask x intensity. Both match the Creation Kit's FaceGen bakes. A recipe's
#rrggbb is an ordinary sRGB colour. (An NPC's NNAM is different: x, B, G, R, already linear.)
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fsftools  # noqa: F401,E402 -- puts PyNifly's pyn and esplib on the path

from fsftools.tintbake.bake import bake                       # noqa: E402
from fsftools.tintbake.recipe import RecipeError, load_recipe  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('bake', help="bake the variants a recipe describes")
    b.add_argument('recipe')
    b.add_argument('--dry-run', action='store_true', help="list the variants it would bake")
    b.add_argument('--force', action='store_true', help="re-bake textures that already exist")
    b.add_argument('--out', help="folder to write under; default the game's Data folder, the "
                                 "recipe's first `data`")
    b.add_argument('--limit', type=int,
                   help="override the recipe's limit; a smaller one picks a subset of its set. Its "
                        "manifest is <recipe>.limit<N>.variants.json, leaving the recipe's own alone")
    b.add_argument('--overlay', metavar='DIR',
                   help="a folder laid out like Data whose files win over the recipe's first "
                        "`data` folder's, like a mod installed but not deployed. Output still "
                        "goes to --out, or the real Data folder")
    a = ap.parse_args(argv)
    try:
        r = load_recipe(a.recipe, out=a.out)
        if a.overlay:
            from fsftools.overlay import overlay_roots
            r.data, rebase = overlay_roots(r.data, a.overlay)
            r.heads = rebase(r.heads)
        manifest = None
        if a.limit is not None and a.limit != r.limit:
            # A test bake of part of the set: its own manifest, so the race's stays whole.
            manifest = f"{r.name}.limit{a.limit}.variants.json"
            r.limit = a.limit
        bake(r, force=a.force, dry_run=a.dry_run, manifest=manifest)
        if manifest and not a.dry_run:
            print(f"--limit {a.limit}: the manifest is {manifest}, which the race TOML doesn't name; "
                  f"{r.name}.variants.json, the recipe's whole set, is unchanged")
    except RecipeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
