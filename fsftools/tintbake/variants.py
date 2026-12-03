"""The variants a recipe allows: its heads and their body types and beards, every combination of
skin tone and option, their names and weights, and the stable sample that gets baked."""
import fnmatch
import hashlib
import itertools
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fsftools.bodies import BODY_NAMES, split_body
from fsftools.tintbake.options import DERMAESTHETIC, STACK, TEETH, Color, Options, color_code, mask_colors
from fsftools.tintbake.recipe import BeardSpec, Layer, Recipe, RecipeError

FACEBONES = '_facebones'

# An option `weights` doesn't name weighs this. Weights are relative, so naming one option 80
# and another 20 makes them 80:20, and an unnamed third sits between them at 50.
DEFAULT_WEIGHT = 50


@dataclass
class Variant:
    """One crowd-head variant: its name and everything baked into it."""
    name: str                        # base + the beard's code
    base: str                        # the name without the beard: names its texture, material, nifs
    stem: str                        # its head's name
    head: str                        # the head's nif (the average body, if there is one)
    bodies: Dict[str, str]           # body suffix -> the head's nif
    tone: int
    layers: List[Tuple[Optional[str], str, Optional[Color]]] = field(default_factory=list)
    #                                  (slot, texture, mask colour or None), bottom first
    eye: Optional[str] = None
    teeth: Optional[str] = None
    beard: Optional[str] = None
    beard_nifs: Dict[str, str] = field(default_factory=dict)   # body suffix -> the beard's nif
    breed: Optional[str] = None
    weight: float = 1


# --- heads ------------------------------------------------------------------------------------

def _is_pattern(path):
    return any(c in os.path.basename(path) for c in '*?[')


def heads_folder(heads):
    """The folder the heads are in: `heads` itself, or a pattern's folder."""
    return os.path.dirname(heads) if _is_pattern(heads) else heads


def find_heads(heads) -> List[str]:
    """The crowd-head nifs `heads` names: every nif in a folder, or those a pattern on the file
    names matches (any case). Never the _facebones companions."""
    folder = heads_folder(heads)
    pattern = os.path.basename(heads).lower() if _is_pattern(heads) else '*'
    names = sorted(f for f in os.listdir(folder)
                   if f.lower().endswith('.nif')
                   and not os.path.splitext(f)[0].lower().endswith(FACEBONES)
                   and fnmatch.fnmatch(f.lower(), pattern))
    if not names:
        raise RecipeError(f"no head nifs in {heads}")
    return [os.path.join(folder, f) for f in names]


def group_heads(paths) -> Dict[str, Dict[str, str]]:
    """{head name: {body suffix: path}}: a head's body types are one head. Vanilla ships every
    crowd head as <head>.nif (average), <head>_thin.nif and <head>_overweight.nif (fsftools.bodies)."""
    out = {}
    for path in paths:
        head, body = split_body(os.path.splitext(os.path.basename(path))[0])
        bodies = out.setdefault(head, {})
        if body in bodies:
            raise RecipeError(f"{head} has two {BODY_NAMES[body]} nifs: {bodies[body]}, {path}")
        bodies[body] = path
    return out


def find_beards(heads_folder, cfg: BeardSpec, head_names) -> Dict[str, Dict[str, Dict[str, str]]]:
    """{head: {beard: {body suffix: path}}} from the heads folder's beard folder.

    A beard is exported per head and body type -- a crowd head's jaw and chin are in its mesh,
    and nothing morphs a beard to fit -- named <head>_<beard>[_thin|_overweight].nif. The head
    is the longest known head name followed by '_', so md1 and md10 don't collide."""
    folder = os.path.join(heads_folder, cfg.folder)
    if not os.path.isdir(folder):
        return {}
    # Every head in the folder, so a beard fitted to a head this recipe doesn't bake (another
    # recipe's, with `heads` a pattern) is passed over rather than refused.
    mine = {h.lower() for h in head_names}
    try:
        every = set(group_heads(find_heads(heads_folder))) | set(head_names)
    except RecipeError:                  # no head nifs on disk: only the ones named
        every = set(head_names)
    by_len = sorted(every, key=len, reverse=True)
    out = {}
    for f in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(f)
        if ext.lower() != '.nif' or stem.lower().endswith(FACEBONES):
            continue
        name, body = split_body(stem)
        head = next((h for h in by_len if name.lower().startswith(h.lower() + '_')), None)
        if head is None:
            raise RecipeError(f"{os.path.join(folder, f)}: names no head in {heads_folder} "
                              f"(beards are <head>_<beard>.nif)")
        if head.lower() not in mine:
            continue
        beard = name[len(head) + 1:]
        bodies = out.setdefault(head, {}).setdefault(beard, {})
        if body in bodies:
            raise RecipeError(f"{head}'s {beard} has two {BODY_NAMES[body]} nifs: "
                              f"{bodies[body]}, {os.path.join(folder, f)}")
        bodies[body] = os.path.join(folder, f)
    return out


# --- options ------------------------------------------------------------------------------------

def is_mask(path):
    return os.path.splitext(path)[0].lower().endswith('_mask')


def layer_options(r: Recipe, ly: Layer, opts: Options, tone):
    """A layer's options for one skin tone: [(label, path)], the label what `weights` names --
    the race's label, or a `files` entry's file name without its extension."""
    if ly.files is not None:
        return [(os.path.splitext(os.path.basename(f))[0], r.path(f)) for f in ly.files]
    if ly.slot not in opts.stack and ly.slot != DERMAESTHETIC:
        raise RecipeError(f"{ly.slot!r} is not a slot in {STACK}")
    return opts.layer(ly.slot, tone)


def option_weights(weights, labels, what, known=None):
    """The weight of each of `labels` from `weights` ({Label: n}): unnamed options DEFAULT_WEIGHT,
    0 never. Labels match case-insensitively; one the options don't have (`known`, default
    `labels`) is refused, as is a weight that isn't a number >= 0."""
    given = weights or {}
    known = {k.lower() for k in (known if known is not None else labels)}
    unknown = [k for k in given if k.lower() not in known]
    if unknown:
        raise RecipeError(f"{what}: weights name {', '.join(unknown)}, which isn't an option; "
                          f"the options are {', '.join(labels)}")
    for k, w in given.items():
        if isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0:
            raise RecipeError(f"{what}: weight of {k} must be a number >= 0, not {w!r}")
    low = {k.lower(): w for k, w in given.items()}
    return [low.get(lab.lower(), DEFAULT_WEIGHT) for lab in labels]


def layer_choices(r: Recipe, ly: Layer, opts: Options, tone):
    """A layer's choices for one skin tone: [(code, path or None, colour or None, weight)],
    leaving out the ones weighted 0.

    The code is the option's 1-based place in the race's list (0 for "none", whose label in
    `weights` is "none"); a mask layer's is that plus a letter for the colour, and its colours
    share the option's weight."""
    found = layer_options(r, ly, opts, tone)
    labels = (['none'] if ly.optional else []) + [lab for lab, _ in found]
    # A dermaesthetic's options differ by tone, so a label is known if any tone offers it.
    known = {'none'} | {lab for t in range(len(opts.tones)) for lab, _ in layer_options(r, ly, opts, t)}
    weights = dict(zip(labels, option_weights(ly.weights, labels, f"layer {ly.code}", known)))
    out = [('0', None, None, weights['none'])] if ly.optional else []
    for i, (label, path) in enumerate(found, 1):
        code, w = f"{i}", weights[label]
        if is_mask(path):
            out += [(code + color_code(j), path, c, w)
                    for j, (_, c) in enumerate(mask_colors(ly, opts))]
        else:
            out.append((code, path, None, w))
    return [ch for ch in out if ch[3] > 0]


# --- beards -------------------------------------------------------------------------------------

def _unit(seed, tag, name):
    """A stable number in [0, 1) from the seed and a name: the same pick every run."""
    h = hashlib.sha256(f"{seed}:{tag}:{name}".encode()).digest()
    return int.from_bytes(h[:8], 'big') / 2 ** 64


def beard_choice(r: Recipe, stem, bodies, beards, base):
    """The variant `base`'s beard: (code, beard name or None, {body suffix: nif}).

    With [beards], about `chance` of a head's variants get one of its fitted beards -- 1 all,
    0 none -- picked stably from the base name, so the same recipe gives the same beards."""
    cfg = r.beards
    if cfg is None:
        return None, None, {}
    mine = sorted((beards or {}).get(stem, {}).items())
    for beard, nifs in mine:
        missing = [BODY_NAMES[b] for b in bodies if b not in nifs]
        if missing:
            raise RecipeError(f"{stem}'s beard {beard} has no {', '.join(missing)} nif; a beard "
                              f"is fitted per body type")
    if not mine or _unit(r.seed, 'beard', base) >= cfg.chance:
        return cfg.code + '0', None, {}
    beard, nifs = mine[int(_unit(r.seed, 'which', base) * len(mine))]
    return cfg.code + beard, beard, nifs


# --- the space ----------------------------------------------------------------------------------

def variant_space(r: Recipe, opts: Options, heads, beards=None, log=print) -> List[Variant]:
    """Every variant the recipe allows.

    `beards` is find_beards(): with a [beards] table each variant also gets a beard or none
    (beard_choice). The beard doesn't change the texture, so `base` -- the name without the
    beard -- names the baked texture, material and nifs. At chance 1 a head with no beard
    fitted is left out, with a warning to `log`; none left at all is an error."""
    tones = r.tones if r.tones is not None else list(range(len(opts.tones)))
    bad = [t for t in tones if not 0 <= t < len(opts.tones)]
    if bad:
        raise RecipeError(f"skin tone(s) {bad} out of range 0..{len(opts.tones) - 1}")
    for b in r.breeds or ():
        bad = [t for t in b.tones if not 0 <= t < len(opts.tones)]
        if bad:
            raise RecipeError(f"{r.race_config}: breed {b.name}'s {r.sex} tone(s) {bad} are past "
                              f"the race's {len(opts.tones)} face skin tones")

    def weighted(table, options, what):
        ws = option_weights(table.weights, [lab for lab, _ in options], what)
        return [(f"{i}", p, w) for i, ((_, p), w) in enumerate(zip(options, ws), 1) if w > 0]

    eyes = weighted(r.eyes, opts.eyes, '[eyes]')
    if not eyes:
        raise RecipeError("no eye colours to choose from")
    teeth = [(None, None, 1)]
    if r.uses_teeth():
        teeth = weighted(r.teeth, opts.teeth, '[teeth]')
        if not teeth:
            raise RecipeError(f"a part is painted 'teeth' but {TEETH} offers nothing to choose")

    out = []
    cfg = r.beards
    skipped = []
    for stem, bodies in group_heads(heads).items():
        if cfg is not None and cfg.chance >= 1 and not (beards or {}).get(stem):
            skipped.append(stem)
            continue
        head = bodies.get('', next(iter(bodies.values())))      # the average, if there is one
        for tone in tones:
            combos = [[]]
            for ly in r.layers:
                choices = layer_choices(r, ly, opts, tone)
                if not choices:
                    raise RecipeError(f"layer {ly.code} has no options for skin tone {tone}")
                combos = [c + [(ly, ch)] for c in combos for ch in choices]
            for combo in combos:
                for (eye_code, eye, eye_w), (teeth_code, tooth, teeth_w) in itertools.product(eyes, teeth):
                    # The option codes run together (d1c1e5t1): a code is letters, an option
                    # number digits, so they still read apart, and names stay short.
                    codes = [ly.code + ch[0] for ly, ch in combo]
                    codes.append(r.eyes.code + eye_code)
                    if teeth_code:
                        codes.append(r.teeth.code + teeth_code)
                    base = f"{stem}_sk{tone}_{''.join(codes)}"
                    beard_code, beard, beard_nifs = beard_choice(r, stem, bodies, beards, base)
                    breed = None
                    if r.breeds is not None:
                        breed = r.breed_of(base + (beard_code or ''), tone)
                        if breed is None:
                            continue
                    weight = eye_w * teeth_w
                    for _, ch in combo:
                        weight *= ch[3]
                    out.append(Variant(
                        name=base + (beard_code or ''), base=base, stem=stem, head=head, bodies=bodies,
                        tone=tone, layers=[(ly.slot, ch[1], ch[2]) for ly, ch in combo if ch[1]],
                        eye=eye, teeth=tooth, beard=beard, beard_nifs=beard_nifs, breed=breed,
                        weight=weight))
    if r.breeds is not None:
        made = {v.stem for v in out}
        none = [s for s in group_heads(heads) if s not in made and s not in skipped]
        if none:
            raise RecipeError(
                f"{', '.join(none)}: no breed in {r.race_config} takes this head in the recipe's "
                f"tones -- its crowd_heads must match the head's variant names (e.g. "
                f"{none[0]}_sk0_...), and the breed's {r.sex} tones must meet the recipe's")
    if skipped:
        if not out:
            raise RecipeError(f"no head has a beard in {cfg.folder}, and the recipe gives "
                              f"every variant one (chance = 1)")
        log(f"WARNING: left out {', '.join(skipped)}: no beard in {cfg.folder}, and the "
            f"recipe gives every variant one (chance = 1)")
    return out


def pick(variants: List[Variant], limit, seed) -> List[Variant]:
    """`limit` variants, a weighted pick by each variant's weight.

    Random-looking but stable: each name hashes under `seed` to a number u in [0, 1), and the
    `limit` lowest -ln(1 - u) / weight win -- a weighted draw without replacement, the same set
    every time. -ln(1 - u) rises with u, so when the weights are equal it keeps the names that
    hash lowest, as the unweighted pick did. Adding a head or an option only brings in the few
    new names that beat the old ones, instead of reshuffling."""
    def key(v):
        u = int.from_bytes(hashlib.sha256(f"{seed}:{v.name}".encode()).digest(), 'big') / 2 ** 256
        return -math.log1p(-u) / v.weight
    return sorted(sorted(variants, key=key)[:limit], key=lambda v: v.name)
