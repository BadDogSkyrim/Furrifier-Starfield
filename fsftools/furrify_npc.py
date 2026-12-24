"""Individual NPC furrification — the per-record transformation logic.

Given an NPC and its assigned race/breed, produces the appearance it should have. The actual
record writes are in plugin_writer.py; this module is pure logic + data.
"""
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fsftools.config import INTV_PER_UNIT as FULL_INTV, MorphRange
from fsftools.errors import FurrifyError
from fsftools import records
from fsftools.probability import _stable_hash
from fsftools.race_data import SCAR_SLOT, RaceAppearance
from fsftools.records import KIND_COMPLEX, KIND_MODULATION, KIND_SIMPLE, PART_FACE, PART_HAIR, PART_JEWELRY


@dataclass
class TintEntry:
    slot: str        # TNAM
    option: str      # QNAM
    texture: str     # VNAM — the bake uses this path literally
    color: bytes     # NNAM — zero for full-colour textures
    intensity: int   # INTV
    color_name: Optional[str] = None   # the colour's key in the slot's Modulation group, for --show
    kind: int = KIND_SIMPLE            # MNAM: Simple (VNAM a texture), or Complex for a scar


@dataclass
class NpcChange:
    """Everything the plugin writer needs to transform one NPC record."""
    npc_editorid: str
    source: object               # the winning NPC_ record to copy
    sex: str                     # 'MALE' or 'FEMALE'
    new_race_edid: str
    breed_name: Optional[str] = None
    new_ston: int = 0
    head_parts: List[object] = field(default_factory=list)   # HDPT records
    facial_hair_color: Optional[str] = None                  # FHCL key, when a part needs one
    tints: List[TintEntry] = field(default_factory=list)
    phenotype: Optional[str] = None
    phenotype_id: Optional[int] = None    # FMRI id
    face_regions: List[str] = field(default_factory=list)    # FMRG names, all at full weight
    morph_groups: Dict[str, float] = field(default_factory=dict)    # BMPN key -> BMPV
    written: bool = False                # its override made it into the plugin
    kept_hair: List[object] = field(default_factory=list)    # the NPC's own hair parts (--keep-hair)
    unfitted_hair: List[str] = field(default_factory=list)   # kept hairs with no copy fitted to the head
    hair_color: Optional[str] = None     # HCOL, only when designed: otherwise the NPC keeps its own
    eye_color: Optional[str] = None      # ECOL, likewise
    designed: List[str] = field(default_factory=list)        # the keys its scheme design set
    # (key, the race's fallback key or None) for each of its scars the race's [scars] folder lacks
    dropped_scars: List[Tuple[str, Optional[str]]] = field(default_factory=list)
    no_scars_folder: bool = False        # dropped because its race has no [scars] at all
    # (vanilla piece, None or why its copy can't be worn) for each jewelry piece with no copy it can wear
    dropped_jewelry: List[Tuple[str, Optional[str]]] = field(default_factory=list)


class DesignError(FurrifyError):
    """An [npcs.<EditorID>] design names something the race doesn't have. Says what it does have."""


@dataclass
class Planned:
    """What plan_npc made of one NPC. `race`: the race it ends up with, for the counts and the log.
    `change` when it's furrified; else `skipped` says why: 'human' (the odds or a pin),
    'no_child_race' (a child whose race has none in the load order: `child_race` names what was
    looked for) or 'no_config' (its race has no config)."""
    race: str
    change: Optional[NpcChange] = None
    skipped: Optional[str] = None
    adult_race: Optional[str] = None
    child_race: Optional[str] = None


def plan_npc(npc, edid: str, cls: str, child: bool, assigner, races, appearances, plugins,
             design=None, keep_hair: bool = False, beard_rule=None) -> Planned:
    """The plan for one NPC: its race (assigner), a child's race, the breed, tone and phenotype,
    each from its design where it has one, then its looks (plan_individual_furrification). Raises
    DesignError for a design that names what the race doesn't have."""
    from fsftools.load_order import npc_sex
    assigned = assigner.assign(edid, cls)
    if assigned is None:
        return Planned('ChildRace' if child else 'HumanRace', skipped='human')
    race_edid, breed = assigned
    child_race = None
    if child:
        child_race = races[race_edid].child_race_editorid if race_edid in races else None
        if child_race is None or plugins.get_record_by_edid('RACE', child_race) is None:
            return Planned('ChildRace', skipped='no_child_race', adult_race=race_edid, child_race=child_race)
    planned = Planned(child_race or race_edid, adult_race=race_edid, child_race=child_race)
    appearance = appearances.get(race_edid)
    if appearance is None:
        planned.skipped = 'no_config'
        return planned

    if design is not None and design.breed is not None:
        names = [b.name for b in races[race_edid].breeds]
        if design.breed not in names:
            raise DesignError(f"{edid}: breed {design.breed} isn't one of {race_edid}'s: {', '.join(names)}")
        breed = design.breed
    sex = npc_sex(npc)
    skin_tone = assigner.assign_skin_tone(edid, race_edid, breed, sex)
    kids = (getattr(appearance, 'child_tones', None) or {}).get(sex) if child else None
    if kids is not None and skin_tone >= kids[0]:          # a child's tone indexes the child list
        skin_tone = assigner.assign_skin_tone(edid, race_edid, breed, sex, below=kids[0])
    phenotype = None if child else assigner.assign_phenotype(edid, race_edid, breed, sex)
    if design is not None:
        skin_tone = skin_tone if design.skin_tone is None else design.skin_tone
        phenotype = phenotype if design.phenotype is None or child else design.phenotype
    planned.change = plan_individual_furrification(
        npc, appearance, breed, skin_tone, phenotype, assigner,
        keep_hair_from=plugins if keep_hair or (design and design.hair == 'keep') else None,
        child_race=child_race, beard_rule=beard_rule, design=design, plugins=plugins)
    return planned


def plan_individual_furrification(npc_rec, appearance: RaceAppearance, breed_name: Optional[str],
                                  skin_tone: int, phenotype: Optional[str], assigner,
                                  keep_hair_from=None, child_race: Optional[str] = None,
                                  beard_rule=None, design=None, plugins=None) -> NpcChange:
    """Plan the changes for one individual NPC. Writes nothing.

    keep_hair_from: the plugins, to keep the NPC's own hair part (--keep-hair); None drops it.
    child_race: a child's race (the adult's child race). A child gets the adult race's looks
    without a beard or face shaping: pass phenotype None.
    beard_rule: a quest copy's (Kinship.beard_rule).
    design: its scheme design (config.NpcDesign). The caller has already put its race, breed,
    phenotype and skin tone in the arguments; the rest is used here in place of the rolls. Every
    mistake in it is gathered into one DesignError. plugins: the load order, for a designed hair."""
    from fsftools.load_order import npc_sex

    edid = npc_rec.editor_id or ''
    sex = npc_sex(npc_rec)
    signature = assigner.appearance_signature_for(edid)
    problems: List[str] = []

    change = NpcChange(npc_editorid=edid, source=npc_rec, sex=sex,
                       new_race_edid=child_race or appearance.cfg.editorid, breed_name=breed_name,
                       new_ston=skin_tone)
    if design is not None:
        change.designed = design.named()
        if child_race and (design.phenotype or design.morphs or design.facial_hair or design.facial_hair_color):
            problems.append("a child has no phenotype, morphs, facial hair or facial-hair colour: "
                            "take those out of its design")
            design = _without_adult_parts(design)
        if design.phenotype is not None:
            prefix = 'female_' if sex == 'FEMALE' else 'male_'
            if design.phenotype not in appearance.phenotype_ids or not design.phenotype.startswith(prefix):
                choices = sorted(p for p in appearance.phenotype_ids if p.startswith(prefix))
                problems.append(f"phenotype {design.phenotype} isn't one of the race's: {', '.join(choices)}")
                phenotype = None
        if design.skin_tone is not None:
            count, where = appearance.tone_count(sex, phenotype, child=bool(child_race))
            if design.skin_tone >= count:
                problems.append(f"skin_tone {design.skin_tone}: {where} has 0-{count - 1}")
    _plan_head_parts(change, appearance, signature, 'none' if child_race else beard_rule, design, problems,
                     child=bool(child_race))
    if design is not None and design.hair not in (None, 'keep'):
        if design.hair != 'none':
            part = _designed_hair(design.hair, plugins, appearance, sex, bool(child_race), problems)
            change.kept_hair = [part] if part is not None else []
        change.head_parts += change.kept_hair
    elif keep_hair_from is not None:
        change.kept_hair = npc_hair_parts(npc_rec, keep_hair_from, race_head_prefix(appearance, sex, bool(child_race)), sex)
        own = npc_hair_parts(npc_rec, keep_hair_from)
        change.unfitted_hair = [h.editor_id for h, o in zip(change.kept_hair, own)
                                if h is o and h.get_subrecord('MODL') is not None]   # no model: nothing to fit
        change.head_parts += change.kept_hair
    if plugins is not None and not child_race:
        worn, change.dropped_jewelry = npc_jewelry(npc_rec, plugins,
                                                   getattr(appearance.cfg, 'jewelry_prefix', None))
        change.head_parts += worn
    _plan_tints(change, appearance, signature, design, problems)
    _plan_face(change, appearance, phenotype, signature, design, problems)
    if design is not None:
        _plan_colours(change, appearance, design, problems)
    if problems:
        raise DesignError('\n'.join(f'{edid}: {p}' for p in problems))
    return change


def _without_adult_parts(design):
    from dataclasses import replace
    return replace(design, phenotype=None, morphs={}, facial_hair=None, facial_hair_color=None)


def _designed_hair(name, plugins, appearance, sex, child, problems):
    """A designed hair by EditorID: a vanilla hair goes to its copy fitted to the race's head."""
    from fsftools.hair_stage import fitted_edid
    part = plugins.get_record_by_edid('HDPT', name) if plugins is not None else None
    if records.part_type(part) != PART_HAIR:
        problems.append(f"hair {name} isn't a hair head part in the load order")
        return None
    prefix = race_head_prefix(appearance, sex, child)
    if prefix and not name.lower().startswith(prefix.lower() + '_'):
        part = fitted_hair(plugins, name, prefix, sex if child else None)
        if part is None:
            problems.append(f"hair {name} has no copy fitted to the {prefix} head ({fitted_edid(name, prefix)}): "
                            f"add it to the race TOML's [hair] include and run with --hair")
    return part


def fitted_hair(plugins, source_edid: str, prefix: str, sex: Optional[str] = None):
    """The hair stage's copy of a hair fitted to the `prefix` head, or None. Given `sex`, a copy
    fitted for that sex (a child hair: hair_stage.child_edid) comes first, else the hair's one
    copy. Which kind a hair is the hair stage decided (by ChildRace's list): it's looked up, not
    guessed from the name."""
    from fsftools.hair_stage import child_edid, fitted_edid
    names = ([child_edid(source_edid, prefix, sex)] if sex else []) + [fitted_edid(source_edid, prefix)]
    return next((p for p in (plugins.get_record_by_edid('HDPT', n) for n in names) if p is not None), None)


def _plan_colours(change, appearance, design, problems):
    """Hair and eye colour are only ever designed: an NPC otherwise keeps its own."""
    from fsftools.race_data import group_entries
    avm = appearance.avm
    if design.hair_color is not None:
        keys = set()
        for hair in change.kept_hair:
            nam2 = hair.get_subrecord('NAM2')
            group = avm.get((KIND_SIMPLE, records.text(nam2))) if nam2 is not None else None
            if group is not None:
                keys |= set(group_entries(group))
        if not keys:
            group = avm.get((KIND_MODULATION, 'HairFollicleMask'))
            keys = set(group_entries(group)) if group is not None else set()
        if design.hair_color not in keys:
            problems.append(f"hair_color {design.hair_color} isn't one of the hair's colours: {', '.join(sorted(keys))}")
        else:
            change.hair_color = design.hair_color
    if design.eye_color is not None:
        group = avm.get((KIND_SIMPLE, 'EyeColor'))
        keys = set(group_entries(group)) if group is not None else set()
        if design.eye_color not in keys:
            problems.append(f"eye_color {design.eye_color} isn't in the EyeColor group: {', '.join(sorted(keys))}")
        else:
            change.eye_color = design.eye_color


def race_parts(appearance, sex: str, child: bool = False) -> list:
    """The race's head parts for this sex; a child's are its child race's, when that's loaded."""
    kids = getattr(appearance, 'child_parts', None) if child else None
    return list((kids if kids is not None else appearance.base_parts).get(sex, []))


def race_head_prefix(appearance, sex: str, child: bool = False) -> Optional[str]:
    """The prefix of the race's head for this sex (FSFCanine_Female_Head -> FSFCanine), which
    names the hair fitted to it; a child's is its child race's head's. None if it has no face part."""
    from fsftools.hair_stage import head_prefix
    for part in race_parts(appearance, sex, child):
        if records.part_type(part) == PART_FACE:
            return head_prefix(part)
    return None


def npc_hair_parts(npc_rec, plugins, fitted_prefix: Optional[str] = None,
                   sex: Optional[str] = None) -> List[object]:
    """The NPC's own hair parts (HDPT type 3). Its eyebrows and beard sit on a human face; only
    the hair is kept. With `fitted_prefix` (the race head's, e.g. FSFCanine), a hair is swapped for
    its copy fitted to that head (hair_stage), when the load order has one; a hair without one keeps
    its human shape. A child's hair is fitted once per sex: `sex` picks the copy.

    An NPC with no hair of its own wears its race's default hair for its sex, as the game gives it
    (race_default_hair)."""
    own = [part for part in (plugins.resolve_form_id(s.get_form_id(0), npc_rec.plugin)
                             for s in npc_rec.get_subrecords('PNAM'))
           if records.part_type(part) == PART_HAIR]
    out = []
    for part in own or race_default_hair(npc_rec, plugins):
        if fitted_prefix:
            part = fitted_hair(plugins, part.editor_id or '', fitted_prefix, sex) or part
        out.append(part)
    return out


def race_default_hair(npc_rec, plugins) -> List[object]:
    """The hair the game puts on an NPC with none of its own: the first hair in its race's head
    section for its sex. ChildRace gives girls Whitney Curls (Cora Coe, Sona) and boys Afro Curls;
    HumanRace gives women the Choppy Bob and men Cropped. [] if the race gives none."""
    from fsftools.hair_stage import section_parts
    from fsftools.load_order import npc_sex
    rnam = npc_rec.get_subrecord('RNAM')
    race = plugins.resolve_form_id(rnam.get_form_id(0), npc_rec.plugin) if rnam is not None else None
    if race is None:
        return []
    part = section_parts(plugins, race, PART_HAIR).get(npc_sex(npc_rec))
    return [part] if part is not None else []


def npc_jewelry(npc_rec, plugins, prefix: Optional[str]) -> Tuple[List[object], List[Tuple[str, Optional[str]]]]:
    """The race's copies of the NPC's jewelry (HDPT type 7), and what it can't wear.

    A piece's copy is named as the hair stage names fitted hair, from the race TOML's
    jewelry_prefix: Human_Female_Jewelry_Hoops_F -> FSFCanine_Female_Jewelry_Hoops_F. A piece
    already named for the prefix is its own copy. Returns (the copies, [(piece, why)]): why is None
    when there's no copy, or says what's wrong with the one there is. No prefix: no jewelry and
    nothing to report, as the race wants none."""
    from fsftools.hair_stage import fitted_edid
    if not prefix:
        return [], []
    worn, dropped = [], []
    for s in npc_rec.get_subrecords('PNAM'):
        part = plugins.resolve_form_id(s.get_form_id(0), npc_rec.plugin)
        if records.part_type(part) != PART_JEWELRY:
            continue
        edid = part.editor_id or ''
        if edid.lower().startswith(prefix.lower() + '_'):
            worn.append(part)
            continue
        name = fitted_edid(edid, prefix)
        copy = plugins.get_record_by_edid('HDPT', name)
        if copy is None:
            dropped.append((edid, None))
        elif records.part_type(copy) != PART_JEWELRY:
            dropped.append((edid, f"{name} is type {records.part_type(copy)}, not jewelry ({PART_JEWELRY})"))
        else:
            worn.append(copy)
    return worn, dropped


def _pick(options, signature: str, salt: str):
    return options[_stable_hash(f'{signature}:{salt}') % len(options)]


def _plan_head_parts(change, appearance, signature, beard_rule=None, design=None, problems=None,
                     child: bool = False):
    """The race's parts for this sex (a child's: its child race's), plus one random facial-hair part if the sex has any and the
    NPC passes the race's facial-hair chance. Every PNAM is rewritten, so a miss drops any beard.
    beard_rule (Kinship.beard_rule): 'none' gives no beard (a child, or a quest copy without one
    when another copy has one); ('pick', i) gives a copy the i-th beard on from where its group's
    roll lands, skipping the chance, so different vanilla beards get different furry ones.
    A design's facial_hair ('none' or a part) replaces all that, and its colour the colour's roll."""
    change.head_parts = race_parts(appearance, change.sex, child)
    candidates = appearance.facial_hair[change.sex]
    want = design.facial_hair if design is not None else None
    colour = design.facial_hair_color if design is not None else None
    part = None
    if want == 'none':
        if colour is not None:
            problems.append('facial_hair_color with facial_hair "none"')
        return
    if want is not None:
        part = next((p for p in candidates if p.editor_id == want), None)
        if part is None:
            problems.append(f"facial_hair {want} isn't one of the race's {change.sex.lower()} facial hairs: "
                            f"{', '.join(p.editor_id for p in candidates) or 'none'}")
            return
    elif candidates and beard_rule != 'none':
        if isinstance(beard_rule, tuple):
            start = _stable_hash(f'{signature}:hair') % len(candidates)
            part = candidates[(start + beard_rule[1]) % len(candidates)]
        else:
            chance = appearance.cfg.facial_hair_chance(change.sex)
            if chance >= 1.0 or (_stable_hash(f'{signature}:facial_hair_chance') % 1000) / 1000.0 < chance:
                part = _pick(candidates, signature, 'hair')
    if part is None:
        if colour is not None:
            problems.append("facial_hair_color, but it rolled no facial hair: set facial_hair too")
        return
    change.head_parts.append(part)
    colors = appearance.beard_colors.get(part.editor_id)
    if colour is not None:
        if colour not in (colors or []):
            problems.append(f"facial_hair_color {colour} isn't one of {part.editor_id}'s colours: "
                            f"{', '.join(colors or []) or 'none'}")
        else:
            change.facial_hair_color = colour
    elif colors:
        change.facial_hair_color = _pick(colors, signature, 'hair_color')


def _plan_tints(change, appearance, signature, design=None, problems=None):
    """One entry per configured layer that passes its probability; one layer per slot is all a slot holds.
    A designed slot takes its option ('none': no layer), colour and intensity, and skips the chance."""
    from fsftools.race_data import group_entries
    designed = design.tints if design is not None else {}
    slots = [layer.slot for layer in appearance.cfg.tint_layers]
    for slot in designed:
        if slot not in slots and not (slot == SCAR_SLOT and getattr(appearance, 'scars', None) is not None):
            problems.append(f"tints.{slot}: the race tints only {', '.join(slots)}")
    for i, layer in enumerate(appearance.cfg.tint_layers):
        d = designed.get(layer.slot)
        if d is None:
            if layer.probability < 1.0:
                if (_stable_hash(f'{signature}:tint_prob:{i}') % 1000) / 1000.0 >= layer.probability:
                    continue
            option = _pick(appearance.tints[layer.slot], signature, f'tint:{i}')
            texture, name, intensity = option.texture, option.option, layer.intensity
        elif d.option == 'none':
            continue
        else:
            group = appearance.avm.get((KIND_SIMPLE, layer.slot))
            entries = {k: v for k, v in (group_entries(group) if group is not None else {}).items() if v[0]}
            if d.option not in entries:
                problems.append(f"tints.{layer.slot}: no option {d.option}; it has {', '.join(sorted(entries))}")
                continue
            texture, name, intensity = entries[d.option][0], d.option, (layer.intensity if d.intensity is None else d.intensity)
        colors = appearance.colors.get(layer.slot)
        if d is not None and d.color is not None:
            group = appearance.avm.get((KIND_MODULATION, layer.slot))
            entries = group_entries(group) if group is not None else {}
            if d.color not in entries:
                problems.append(f"tints.{layer.slot}: no colour {d.color}; "
                                f"it has {', '.join(sorted(entries)) or 'no colours (a full-colour slot)'}")
                continue
            color, color_name = entries[d.color][1], d.color
        elif colors:
            at = _stable_hash(f'{signature}:tint_color:{i}') % len(colors)     # as _pick
            color, color_name = colors[at], appearance.color_names[layer.slot][at]
        else:
            color, color_name = b'\0\0\0\0', None
        change.tints.append(TintEntry(layer.slot, name, texture, color, intensity, color_name))
    _plan_scars(change, appearance, designed.get(SCAR_SLOT), problems)


def npc_scars(npc) -> List[TintEntry]:
    """The NPC's own scars: its tint array's Complex entries in the Scars slot."""
    return [t for t in npc_tint_entries(npc) if t.kind == KIND_COMPLEX and t.slot == SCAR_SLOT]


def npc_tint_entries(npc) -> List[TintEntry]:
    """Every entry of the NPC's tint array (MNAM TNAM QNAM VNAM NNAM INTV), in order."""
    subs = list(npc.subrecords)
    out = []
    for i, s in enumerate(subs):
        if s.signature == 'TNAM' and i + 4 < len(subs) and i > 0 and subs[i - 1].signature == 'MNAM' \
                and [x.signature for x in subs[i + 1:i + 5]] == ['QNAM', 'VNAM', 'NNAM', 'INTV']:
            out.append(TintEntry(records.text(s), records.text(subs[i + 1]), records.text(subs[i + 2]),
                                 bytes(subs[i + 3].data), struct.unpack('<I', subs[i + 4].data)[0],
                                 kind=struct.unpack('<I', subs[i - 1].data)[0]))
    return out


def _plan_scars(change, appearance, designed, problems):
    """The NPC's scar with the textures of the race's [scars] folder: its own key if the folder has
    it, else the race's fallback key, else none (the key goes in change.dropped_scars). A designed
    scar (tints.Scars) replaces it; 'none' removes it. A race with no folder keeps no scars.
    change.dropped_scars gets (key, the fallback or None) for each scar the folder lacks."""
    folder = getattr(appearance, 'scars', None)
    own = npc_scars(change.source)
    if folder is None:
        change.dropped_scars += [(t.option, None) for t in own]
        change.no_scars_folder = True
        return
    if designed is not None:
        if designed.option == 'none':
            return
        if designed.option.lower() not in folder:
            problems.append(f"tints.{SCAR_SLOT}: no scar {designed.option} in {appearance.cfg.scars_folder}")
            return
        strength = designed.intensity if designed.intensity is not None else (own[0].intensity if own else FULL_INTV)
        own = [TintEntry(SCAR_SLOT, designed.option, '', b'\0' * 4, strength, kind=KIND_COMPLEX)]
    fallback = appearance.cfg.scars_missing
    for scar in own:
        key = scar.option
        if key.lower() not in folder:
            change.dropped_scars.append((key, fallback))
            if fallback is None:
                continue
            key = fallback
        change.tints.append(TintEntry(SCAR_SLOT, key, folder[key.lower()], b'\0' * 4, scar.intensity,
                                      kind=KIND_COMPLEX))


def roll_morph(rng: MorphRange, signature: str, key: str) -> Optional[float]:
    """One NPC's value for one key, or None if it misses its chance. Same model as FFO's morphs.

    Each key hashes on its own, so changing one range leaves every other value alone.
    """
    if rng.chance < 1.0 and (_stable_hash(f'{signature}:morph_chance:{key}') % 1000) / 1000.0 >= rng.chance:
        return None
    v = (_stable_hash(f'{signature}:morph_value:{key}') % 1000000) / 1000000.0
    if rng.skew == 'low':
        v = v * v
    elif rng.skew == 'high':
        v = 1 - (1 - v) * (1 - v)
    return round(rng.min + v * (rng.max - rng.min), 3)


def _plan_face(change, appearance, phenotype, signature, design=None, problems=None):
    """The phenotype at full weight in every region, plus its rolled morph groups.

    FMRI stays at 1.0 as on the fox presets; only the vertex morphs vary. A blend adds keys from
    another phenotype of the same sex, scaled so a region's total never passes 1.0. The NPC's own
    phenotype is never scaled.

    A design's morphs replace rolls key by key: a region name is the NPC's own phenotype's, a full
    key another phenotype's blend; 0 removes the key. Rolled blends scale to fit beside them.
    """
    if phenotype is None:
        return
    change.phenotype = phenotype
    change.phenotype_id = appearance.phenotype_ids[phenotype]
    change.face_regions = list(appearance.regions)

    cfg = appearance.cfg
    breed = next((b for b in cfg.breeds if b.name == change.breed_name), None)
    ranges = dict(cfg.morph_defaults.get(phenotype, {}))
    if breed is not None:
        ranges.update(breed.morphs.get(phenotype, {}))

    own = {}
    for region, rng in ranges.items():
        value = roll_morph(rng, signature, f'{phenotype}_{region}')
        if value is not None:
            own[region] = value

    prefix = 'female_' if change.sex == 'FEMALE' else 'male_'
    fixed: Dict[str, Dict[str, float]] = {}     # region -> designed blend keys
    for key, value in (design.morphs if design is not None else {}).items():
        if key.startswith(('male_', 'female_')):
            region = key.rsplit('_', 1)[-1]
            if not key.startswith(prefix) or key not in appearance.morph_keys:
                problems.append(f"morphs.{key}: not a {prefix[:-1]} morph of the race")
                continue
            if key[:-len(region) - 1] != phenotype:
                fixed.setdefault(region, {})[key] = value
                continue
        else:
            region = key
            if f'{phenotype}_{region}' not in appearance.morph_keys:
                problems.append(f"morphs.{key}: {phenotype} has the regions {', '.join(appearance.regions)}")
                continue
        if value > 0:
            own[region] = value
        else:
            own.pop(region, None)
    change.morph_groups = {f'{phenotype}_{region}': value for region, value in own.items()}

    blends = {}
    for other, regions in (breed.blend if breed is not None else {}).items():
        if other == phenotype or not other.startswith(prefix):
            continue
        for region, rng in regions.items():
            key = f'{other}_{region}'
            if key in fixed.get(region, {}):
                continue
            value = roll_morph(rng, signature, key)
            if value is not None:
                blends.setdefault(region, []).append((key, value))
    for region in sorted(set(blends) | set(fixed)):
        chosen = {k: v for k, v in fixed.get(region, {}).items() if v > 0}
        room = 1.0 - own.get(region, 0.0) - sum(chosen.values())
        if room < -1e-6:
            problems.append(f"morphs: {region} adds up to {1.0 - room:.3f}; a region's total can't pass 1.0")
            continue
        change.morph_groups.update(chosen)
        rows = blends.get(region, [])
        total = sum(value for _, value in rows)
        scale = room / total if total > room else 1.0
        for key, value in rows:
            scaled = round(value * scale, 3)
            if scaled > 0:
                change.morph_groups[key] = scaled


def change_from_npc(npc, plugins) -> NpcChange:
    """The appearance an NPC's record already has, as an NpcChange: what the FaceGen bake needs to
    bake it as it stands (a chargen preset, say). Reads the race, tone, head parts, the Simple tint
    layers and the scar, the phenotype and the morph groups, in the layout plugin_writer writes."""
    from fsftools.load_order import npc_sex
    race = plugins.resolve_reference(npc, 'RNAM')
    if race is None:
        raise ValueError(f"{npc.editor_id}: its race doesn't resolve")
    parts = [plugins.resolve_form_id(s.get_form_id(0), npc.plugin) for s in npc.get_subrecords('PNAM')]
    subs = list(npc.subrecords)
    tints = [t for t in npc_tint_entries(npc) if t.kind == KIND_SIMPLE
             or (t.kind == KIND_COMPLEX and t.slot == SCAR_SLOT)]
    groups, regions = {}, []
    for i, s in enumerate(subs):
        if s.signature == 'BMPN' and i + 1 < len(subs) and subs[i + 1].signature == 'BMPV':
            groups[records.text(s)] = struct.unpack('<f', subs[i + 1].data)[0]
        elif s.signature == 'FMRG':
            regions.append(records.text(s))
    fmri = npc.get_subrecord('FMRI')
    phenotype_id = struct.unpack('<I', fmri.data)[0] if fmri is not None else None
    sex = npc_sex(npc)
    # The male and female phenotype tables share their ids: read the one in the NPC's sex's section
    # (after the race's last MNAM or FNAM marker).
    rsubs = list(race.subrecords)
    table, section = {}, None
    for i, s in enumerate(rsubs):
        if s.signature in ('MNAM', 'FNAM'):
            section = 'FEMALE' if s.signature == 'FNAM' else 'MALE'
        elif s.signature == 'FMRI' and section == sex and i + 1 < len(rsubs) and rsubs[i + 1].signature == 'FMRU':
            table[struct.unpack('<I', s.data)[0]] = records.text(rsubs[i + 1])
    phenotype = table.get(phenotype_id)
    if phenotype is None and groups:
        phenotype = next(iter(groups)).rsplit('_', 1)[0]
    ston = npc.get_subrecord('STON')
    return NpcChange(npc_editorid=npc.editor_id, source=npc, sex=sex, new_race_edid=race.editor_id,
                     new_ston=ston.data[0] if ston is not None else 0, head_parts=[p for p in parts if p],
                     tints=tints, phenotype=phenotype, phenotype_id=phenotype_id, face_regions=regions,
                     morph_groups=groups)
