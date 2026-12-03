"""What a race offers a crowd head, read from the load order: skin tones, tint layers and their
options, eye and teeth colours, the Modulation colour groups, and its tail."""
import os
import struct
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from fsftools import avm as A
from fsftools import uvpaint
from fsftools.tint import linear_to_srgb
from fsftools.tintbake.recipe import Layer, Recipe, RecipeError

DERMAESTHETIC = A.DERMAESTHETIC
CHARGEN_DERMAESTHETIC = A.CHARGEN_DERMAESTHETIC
STACK = 'PostBlendFaceCustomizationLayers'
EYE_COLOR = 'EyeColor'
TEETH = 'TeethCustomization'

Color = Tuple[float, float, float, float]     # sRGB rgba, 0..1


@dataclass
class RaceTail:
    """The tail on a race's skin and the race's body skin tones (race_tail)."""
    addon: str                       # the tail addon's EditorID
    nif: str                         # its model for the recipe's sex, under Meshes
    body_tones: List[List[str]]      # per sex (BSTT order), the body texture per skin tone


@dataclass
class Options:
    """What a race offers, as texture paths relative to the data folders."""
    tones: List[Tuple[str, str]]                 # (face, hands) by skin-tone index
    slots: Dict[str, List[Tuple[str, str]]]      # the tint groups, by name: [(label, path)]
    derm: List[List[Tuple[str, str]]]            # the dermaesthetic options per skin-tone index
    eyes: List[Tuple[str, str]]
    stack: List[str]                             # the tint slots, in stack order
    tail: Optional[RaceTail] = None              # when the recipe asks for tails
    teeth: List[Tuple[str, str]] = field(default_factory=list)
    colors: Dict[str, List[Tuple[str, Color]]] = field(default_factory=dict)  # Modulation groups, by TNAM and EDID

    def layer(self, slot, tone):
        if slot == DERMAESTHETIC:
            return self.derm[tone] if tone < len(self.derm) else []
        return self.slots.get(slot, [])


def for_sex(values, sex):
    """The value for `sex` from a race field the record repeats per sex (HSTT, BSTT): male
    first, then female. One value serves both."""
    if not values:
        return None
    return values[1] if sex == 'female' and len(values) > 1 else values[0]


def race_tint_plugins(race_config):
    """(the race's own tint_plugin or None, every race's tint plugin as lowercase file names),
    from the furrifier's race TOMLs: race_config and the others in its folder."""
    own, every = None, set()
    folder = os.path.dirname(os.path.abspath(race_config))
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith('.toml'):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, 'rb') as f:
                tint = tomllib.load(f).get('race', {}).get('tint_plugin')
        except (OSError, tomllib.TOMLDecodeError):
            continue
        if tint:
            every.add(os.path.basename(tint).lower())
            if os.path.normcase(path) == os.path.normcase(os.path.abspath(race_config)):
                own = tint
    return own, every


def _text(rec, sig):
    sr = rec.get_subrecord(sig) if rec is not None else None
    return sr.get_string() if sr is not None else None


def read_options(r: Recipe) -> Options:
    """Read the race's skin tones and tint options from the load order.

    Every AVMD group is found by name, the last plugin to define a name winning, so this reads
    what the game would. The player plugins are the exception: one per race, each replacing the
    global tint groups, and only one deployed. With a race_config, every race's tint_plugin leaves
    the load order and this race's own is laid over the rest, so the bake doesn't depend on which
    player plugin is active."""
    from fsftools import load_order as lo
    from fsftools.race_data import avm_index
    order = lo.order_for_plugin(r.data, r.plugin) if r.plugin else lo.active_order(r.data)
    own = None
    if r.race_config:
        own, every = race_tint_plugins(r.race_config)
        order = [n for n in order if n.lower() not in every]
    plugins = lo.load_plugins(r.data, order)
    race = lo.find_race(plugins, r.race)
    if race is None:
        raise RecipeError(f"race {r.race!r} is not in the load order")
    avm = avm_index(plugins)
    if own:
        path = own if os.path.isabs(own) else r.data_file(own)
        if not path or not os.path.isfile(path):
            raise RecipeError(f"{r.race_config}: tint plugin {own} not found; give its path if "
                              f"it isn't deployed")
        from esplib import Plugin
        avm.lay_over(Plugin.load(path, only_signatures={'AVMD'}))

    def simple(name):
        g = avm.get((A.AVM_SIMPLE, name))
        return [(lab, path) for lab, path in A.simple_entries(g) if path] if g else []

    fstt = avm.get((A.AVM_COMPLEX, _text(race, 'FSTT')))
    if fstt is None:
        raise RecipeError(f"{r.race}: face skin tones (FSTT) don't resolve")
    face_grp = A.complex_children(fstt, avm).get(r.phenotype)
    if face_grp is None:
        raise RecipeError(f"{r.race}'s face skin tones have no {r.phenotype!r}")
    faces = [p for _, p in A.simple_entries(face_grp)]
    hands = [p for _, p in simple(for_sex([sr.get_string() for sr in race.get_subrecords('HSTT')], r.sex))]
    if len(hands) != len(faces):
        raise RecipeError(f"{len(faces)} face skin tones but {len(hands)} hands tones")

    derm_filter = avm.get((A.AVM_COMPLEX, CHARGEN_DERMAESTHETIC))
    derm = []
    if derm_filter is not None:
        # The filter's entries are positional, one per skin-tone index, whatever they're called.
        derm = [[(lab, p) for lab, p in A.simple_entries(g) if p] if g else []
                for g in A.complex_children(derm_filter, avm).values()]

    stack_grp = avm.get((A.AVM_COMPLEX, STACK))
    stack = A.avm_entries(stack_grp) if stack_grp else []
    slots = {name: simple(name) for name in stack}
    colors = {}
    for (kind, name), g in avm.items():
        if kind == A.AVM_MODULATION:
            colors[name] = modulation_entries(g)
            if g.editor_id:
                colors[g.editor_id] = colors[name]
    opts = Options(list(zip(faces, hands)), slots, derm, simple(EYE_COLOR), stack,
                   teeth=simple(TEETH), colors=colors)
    if r.tail is not None:
        opts.tail = race_tail(plugins, r, simple)
    return opts


def race_tail(plugins, r: Recipe, simple) -> RaceTail:
    """The tail on a race's skin, found by its body slot, and the race's body skin tones.

    Crowds have no skin tones, so a crowd head bakes its tone in; a tail has to come in the
    same tone. This finds the tail addon the player race wears and the body-tone textures its
    material can be switched between."""
    from fsftools.load_order import find_race
    t = r.tail
    race = find_race(plugins, t.race or r.race)
    if race is None:
        raise RecipeError(f"tail race {t.race or r.race!r} is not in the load order")
    skin = plugins.resolve_form_id(race.get_subrecord('WNAM').get_form_id(), race.plugin)
    bit = 1 << t.slot
    for sr in skin.get_subrecords('MODL'):
        arma = plugins.resolve_form_id(sr.get_form_id(), skin.plugin)
        bo = arma.get_subrecord('BO64') if arma is not None else None
        if bo is not None and struct.unpack('<Q', bytes(bo.data))[0] & bit:
            break
    else:
        raise RecipeError(f"{race.editor_id}'s skin {skin.editor_id} has no addon on body slot {t.slot}")
    # The addon's model for this recipe's sex (male and female tails can differ), unless the
    # recipe names its own.
    model = t.nif or _text(arma, 'MOD3' if r.sex == 'female' else 'MOD2')
    tones = [[p for _, p in simple(sr.get_string())] for sr in race.get_subrecords('BSTT')]
    return RaceTail(arma.editor_id, model, tones)


def modulation_entries(rec) -> List[Tuple[str, Color]]:
    """A Modulation group's colours as [(LNAM, sRGB rgba)], in order."""
    out = []
    for sr in rec.subrecords:
        if sr.signature == 'LNAM':
            out.append([sr.get_string(), None])
        elif sr.signature == 'NNAM' and out and out[-1][1] is None and sr.size == 4:
            out[-1][1] = nnam_color(bytes(sr.data))
    return [(lab, c) for lab, c in out if c is not None]


def nnam_color(b) -> Color:
    """An AVMD NNAM as an sRGB rgba tuple. The bytes are x, B, G, R, already linear, and x is
    not alpha (measured against the CK's FaceGen bakes)."""
    lin = np.array([b[3], b[2], b[1]], np.float32) / 255
    return tuple(float(c) for c in linear_to_srgb(lin)) + (1.0,)


def parse_color(spec) -> Color:
    c = uvpaint.parse_flat(spec)
    return c if len(c) == 4 else c[:3] + (1.0,)


def mask_colors(ly: Layer, opts: Options) -> List[Tuple[str, Color]]:
    """A mask layer's colours, [(label, sRGB rgba)].

    `colors` is a list of #rrggbb, or the name (TNAM or EDID) of a Modulation group. Left out,
    the slot's own Modulation group -- the one with the slot's name -- as the game pairs them.
    Group names are case-sensitive, as they are to the game."""
    colors = ly.colors
    where = f"layer {ly.code}"
    if colors is None:
        found = opts.colors.get(ly.slot) if ly.slot else None
        if not found:
            raise RecipeError(f"{where}: a mask needs colours; give `colors` (a Modulation group's "
                              f"name, or a list of #rrggbb)"
                              + (f" -- slot {ly.slot} has no Modulation group" if ly.slot else ""))
        return found
    if isinstance(colors, str):
        found = opts.colors.get(colors)
        if not found:
            raise RecipeError(f"{where}: `colors` names {colors!r}, which is no Modulation group "
                              f"with colours in the load order")
        return found
    if not isinstance(colors, list) or not colors:
        raise RecipeError(f"{where}: `colors` is a Modulation group's name or a list of "
                          f'colours, colors = ["#rrggbb", ...], not {colors!r}')
    out = []
    for c in colors:
        try:
            out.append((c, parse_color(c)))
        except (ValueError, TypeError):
            raise RecipeError(f"{where}: `colors` has {c!r}, which isn't a colour") from None
    return out


def color_code(j) -> str:
    """The letters naming colour j: a..z, then aa, ab... -- vanilla's ComplexionMask2 has 29."""
    s = ''
    j += 1
    while j:
        j, rem = divmod(j - 1, 26)
        s = 'abcdefghijklmnopqrstuvwxyz'[rem] + s
    return s
