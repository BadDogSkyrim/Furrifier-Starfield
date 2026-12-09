"""Load and validate the furrifier's TOML configuration files."""
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from fsftools.errors import FurrifyError


# ── scheme.toml ─────────────────────────────────────────────────────────────

@dataclass
class TintDesign:
    """One tint slot of a designed NPC: an option key, or 'none' to leave the slot off."""
    option: str
    intensity: Optional[int] = None     # INTV 0-128, from the TOML's 0.0-2.0; None: the race layer's
    color: Optional[str] = None         # a key in the slot's Modulation group; None: rolled


@dataclass
class NpcDesign:
    """[npcs.<EditorID>]: the parts of one NPC's look set by hand. None means rolled as usual."""
    race: Optional[str] = None
    breed: Optional[str] = None
    phenotype: Optional[str] = None
    skin_tone: Optional[int] = None
    hair: Optional[str] = None          # an HDPT EditorID, 'keep' or 'none'
    facial_hair: Optional[str] = None   # an HDPT EditorID or 'none'
    hair_color: Optional[str] = None
    facial_hair_color: Optional[str] = None
    eye_color: Optional[str] = None
    tints: Dict[str, TintDesign] = field(default_factory=dict)
    morphs: Dict[str, float] = field(default_factory=dict)

    def named(self) -> List[str]:
        """The keys this design sets, for the log."""
        out = [k for k in DESIGN_KEYS if getattr(self, k) is not None]
        out += [f'tints.{slot}' for slot in self.tints] + [f'morphs.{key}' for key in self.morphs]
        return out


INTV_PER_UNIT = 64     # the plugin's INTV at intensity 1.0: the texture as painted (the game multiplies alpha by INTV/64)


def tint_intv(value) -> Optional[int]:
    """A TOML tint intensity, 0.0-2.0, as the plugin's INTV (0-128). None when it's out of range
    or not a number (the old 1-128 scale lands here)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 2.0:
        return None
    return round(value * INTV_PER_UNIT)


DESIGN_KEYS = ('race', 'breed', 'phenotype', 'skin_tone', 'hair', 'facial_hair', 'hair_color',
               'facial_hair_color', 'eye_color')
_TINT_KEYS = {'option', 'intensity', 'color'}


def _design(edid: str, raw) -> NpcDesign:
    """One [npcs.<EditorID>] table. Mistakes in its shape raise ValueError naming the NPC."""
    if not isinstance(raw, dict):
        raise ValueError(f"[npcs.{edid}] must be a table")
    unknown = set(raw) - set(DESIGN_KEYS) - {'tints', 'morphs'}
    if unknown:
        raise ValueError(f"[npcs.{edid}]: unknown key {', '.join(sorted(unknown))}; "
                         f"the keys are {', '.join(DESIGN_KEYS)}, tints, morphs")
    d = NpcDesign()
    for key in DESIGN_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if key == 'skin_tone':
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"[npcs.{edid}] skin_tone must be a whole number from 0, as in the race TOMLs")
        elif not isinstance(value, str) or not value:
            raise ValueError(f"[npcs.{edid}] {key} must be a name")
        setattr(d, key, value)
    for slot, value in raw.get('tints', {}).items():
        if isinstance(value, str):
            value = {'option': value}
        if not isinstance(value, dict) or 'option' not in value:
            raise ValueError(f"[npcs.{edid}.tints] {slot}: give an option name, or {{ option = ... }}")
        unknown = set(value) - _TINT_KEYS
        if unknown:
            raise ValueError(f"[npcs.{edid}.tints] {slot}: unknown key {', '.join(sorted(unknown))}; "
                             f"the keys are option, intensity, color")
        intensity = value.get('intensity')
        if intensity is not None:
            intv = tint_intv(intensity)
            if intv is None:
                raise ValueError(f"[npcs.{edid}.tints] {slot}: intensity = {intensity!r} must be 0.0-2.0 (1.0 = as the texture paints it)")
            intensity = intv
        d.tints[slot] = TintDesign(str(value['option']), intensity, value.get('color'))
    for key, value in raw.get('morphs', {}).items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0.0 <= value <= 1.0:
            raise ValueError(f"[npcs.{edid}.morphs] {key} must be 0.0-1.0")
        d.morphs[key] = float(value)
    return d


@dataclass
class SchemeConfig:
    """User-editable probability and assignment settings."""
    proportions: Dict[str, int] = field(default_factory=dict)
    # race_editorid or HumanRace -> relative weight: crowds, and any class with no row of its own
    class_probabilities: Dict[str, Dict[str, int]] = field(default_factory=dict)
    # class_name -> {race_editorid: weight, ...}
    npc_assignments: Dict[str, str] = field(default_factory=dict)
    # npc_editorid -> race_editorid
    families: Dict[str, List[str]] = field(default_factory=dict)
    # family_name -> [npc_editorid, ...] -- share race+breed, different appearance
    aliases: Dict[str, List[str]] = field(default_factory=dict)
    # alias_name -> [npc_editorid, ...] -- same NPC different contexts, share everything
    exclude_npcs: List[str] = field(default_factory=list)
    parents: Dict[str, str] = field(default_factory=dict)
    # child npc_editorid -> parent npc_editorid, for children kinship can't place
    npcs: Dict[str, NpcDesign] = field(default_factory=dict)
    # npc_editorid -> the parts of its look set by hand; a design's race is also a pin
    run: Dict[str, object] = field(default_factory=dict)
    # [run]: the flags a usual run takes (sf_furrify.with_run_defaults checks them)


SCHEME_KEYS = {'exclude_npcs', 'exclude', 'proportions', 'class_probabilities', 'npc_assignments',
               'families', 'aliases', 'parents', 'npcs', 'run'}
# In weights and pins: leave the NPC as vanilla has it. Nothing is written for it, so a child stays
# ChildRace. _HUMAN is the older spelling, read as HumanRace.
HUMAN = 'HumanRace'
OLD_HUMAN = '_HUMAN'


def _human(name):
    return HUMAN if name == OLD_HUMAN else name


def _weights(table, where: str, problems: List[str]) -> Dict[str, int]:
    """{race: weight} from a weights table: whole numbers from 0."""
    out = {}
    for race, value in table.items():
        if race == 'exclude_npcs':
            problems.append(f"{where}: exclude_npcs is inside this table, so TOML reads it as a race. "
                            f"Move it above the first [table], or use [exclude] npcs = [...]")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            problems.append(f"{where}: {race} = {value!r} must be a weight, a number from 0")
            continue
        if _human(race) in out:
            problems.append(f"{where}: {HUMAN} and {OLD_HUMAN} are the same; give one weight")
            continue
        out[_human(race)] = int(value)
    return out


def load_scheme(path: Path) -> SchemeConfig:
    """Load scheme.toml — user-editable probabilities and assignments. Every mistake in its shape
    is listed in one FurrifyError. Names are checked against the races later (check_names)."""
    try:
        with open(path, 'rb') as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise FurrifyError(f"{path}: {e}") from None

    cfg, problems = SchemeConfig(), []
    unknown = sorted(set(raw) - SCHEME_KEYS)
    if unknown:
        problems.append(f"unknown {'table' if any(isinstance(raw[k], dict) for k in unknown) else 'key'} "
                        f"{', '.join(unknown)}; the scheme has {', '.join(sorted(SCHEME_KEYS))}")

    cfg.proportions = _weights(raw.get('proportions', {}), '[proportions]', problems)
    for entry in raw.get('class_probabilities', []):
        cls = entry.get('class')
        if not isinstance(cls, str) or not cls:
            problems.append(f"[[class_probabilities]] {entry}: needs class = \"CLASS_...\"")
            continue
        cfg.class_probabilities[cls] = _weights({k: v for k, v in entry.items() if k != 'class'},
                                                f"[[class_probabilities]] {cls}", problems)

    cfg.npc_assignments = {k: _human(v) for k, v in raw.get('npc_assignments', {}).items()}
    cfg.families = {k: list(v) for k, v in raw.get('families', {}).items()}
    cfg.aliases = {k: list(v) for k, v in raw.get('aliases', {}).items()}
    exclude = raw.get('exclude', {})
    unknown = set(exclude) - {'npcs'}
    if unknown:
        problems.append(f"[exclude]: unknown key {', '.join(sorted(unknown))}; it has npcs = [...]")
    cfg.exclude_npcs = list(raw.get('exclude_npcs', [])) + list(exclude.get('npcs', []))
    cfg.parents = dict(raw.get('parents', {}))
    if not isinstance(raw.get('run', {}), dict):
        problems.append("run must be a [run] table")
    else:
        cfg.run = dict(raw.get('run', {}))
    for edid, table in raw.get('npcs', {}).items():
        try:
            design = cfg.npcs[edid] = _design(edid, table)
        except ValueError as e:
            problems.append(str(e))
            continue
        if design.race is not None:
            if edid in cfg.npc_assignments:
                problems.append(f"{edid} has a race in both [npc_assignments] and [npcs.{edid}]: keep one")
            design.race = _human(design.race)
            cfg.npc_assignments[edid] = design.race

    if problems:
        raise FurrifyError(f"{path}:\n  " + '\n  '.join(problems))
    return cfg


def check_names(scheme: SchemeConfig, races: Dict[str, 'RaceConfig'], classes) -> List[str]:
    """The scheme's names against what they name: races in the weights and pins are race TOMLs
    (or HumanRace), classes are builtin.toml's, and a designed NPC isn't excluded."""
    problems = []
    known = set(races) | {HUMAN}
    have = f"the races are {', '.join(sorted(races)) or 'none'} (and {HUMAN}, to leave it human)"

    def race_names(names, where):
        for name in names:
            if name not in known:
                problems.append(f"{where}: {name} isn't a race TOML's editorid; {have}")
    race_names(scheme.proportions, '[proportions]')
    for cls, weights in scheme.class_probabilities.items():
        if cls not in classes:
            problems.append(f"[[class_probabilities]] {cls} isn't a class builtin.toml makes; "
                            f"they are {', '.join(sorted(classes))}")
        race_names(weights, f"[[class_probabilities]] {cls}")
    for edid, name in scheme.npc_assignments.items():
        race_names([name], f"{edid}'s race")
    for edid in sorted(set(scheme.npcs) & set(scheme.exclude_npcs)):
        problems.append(f"[npcs.{edid}] designs an NPC exclude_npcs leaves alone: drop one or the other")
    return problems


# ── builtin.toml ────────────────────────────────────────────────────────────

@dataclass
class ClassRule:
    """One first-match classification rule."""
    class_name: str
    field: str       # RACE, FACTION, KEYWORD, EDITORID, NAME, LOCATION
    pattern: str     # glob pattern

    VALID_FIELDS = {'RACE', 'FACTION', 'KEYWORD', 'EDITORID', 'NAME', 'LOCATION'}

    def __post_init__(self):
        if self.field not in self.VALID_FIELDS:
            raise ValueError(f"Unknown classification field {self.field!r}; "
                             f"valid: {', '.join(sorted(self.VALID_FIELDS))}")


@dataclass
class BuiltinConfig:
    """Classification rules that ship with the tool."""
    rules: List[ClassRule] = field(default_factory=list)
    kin: object = None      # fsftools.kinship.KinConfig, from [kinship]


def load_builtin(path: Path) -> BuiltinConfig:
    """Load builtin.toml — classification rules."""
    with open(path, 'rb') as f:
        raw = tomllib.load(f)

    from fsftools.kinship import load_kin_config
    cfg = BuiltinConfig(kin=load_kin_config(raw))
    for entry in raw.get('class_match', []):
        cfg.rules.append(ClassRule(
            class_name=entry['class'],
            field=entry['field'].upper(),
            pattern=entry['pattern'],
        ))
    return cfg


# ── races/*.toml ────────────────────────────────────────────────────────────

@dataclass
class TintLayerDef:
    """A tint layer to apply to furrified NPCs."""
    slot: str                    # AVMD slot name (e.g. "Dermaesthetic")
    probability: float = 1.0    # 0.0-1.0, chance this layer is applied
    options: List[str] = field(default_factory=list)  # keys in the slot's Simple group
    intensity: int = 64         # INTV 0-128, from the TOML's 0.0-2.0 (default 1.0)
    colors: List[str] = field(default_factory=list)   # narrows the slot's Modulation group; empty = all


SKEWS = ('even', 'low', 'high')    # as FFO's EVEN, SKEW0, SKEW1


@dataclass
class MorphRange:
    """How one morph key is rolled for an NPC."""
    chance: float = 1.0     # 0-1; a miss leaves the key unwritten
    min: float = 0.0
    max: float = 1.0
    skew: str = 'even'


@dataclass
class BreedDef:
    """A breed sub-variant within a race (e.g. red_fox, arctic_fox)."""
    name: str
    weight: int = 50
    # Each sex's tones: skin_tone_override serves both, the _male/_female one overrides it.
    skin_tone_override: Optional[List[int]] = None
    skin_tone_override_male: Optional[List[int]] = None
    skin_tone_override_female: Optional[List[int]] = None
    # Per-sex phenotype lists: [["male_fox_md1", 50], ["male_fox_md2", 50]]. The TOML may give a
    # table instead: { male_fox_md1 = 50, male_fox_md2 = 50 }.
    phenotypes_male: Optional[List[List]] = None
    phenotypes_female: Optional[List[List]] = None
    # {phenotype: {region: range}}. morphs override the race's defaults region by region; blend adds
    # keys from a phenotype other than the NPC's own.
    morphs: Dict[str, Dict[str, MorphRange]] = field(default_factory=dict)
    blend: Dict[str, Dict[str, MorphRange]] = field(default_factory=dict)
    crowd_heads: List[str] = field(default_factory=list)    # globs on crowd variant names


def _for_sex(both, male, female, sex: str):
    """The per-sex rule of the race TOMLs: X serves both sexes, X_male or X_female overrides it."""
    own = female if sex.upper() == 'FEMALE' else male
    return both if own is None else own


@dataclass
class RaceConfig:
    """Per-race definition loaded from races/<race>.toml.

    Per-sex settings follow one rule: X serves both sexes, X_male or X_female overrides it for one."""
    editorid: str
    plugin: str
    crowd_race_editorid: Optional[str] = None
    child_race_editorid: Optional[str] = None       # made by sf_races build
    child_skin_editorid: Optional[str] = None       # its skin, shared by the races that name it
    crowd_manifests: List[str] = field(default_factory=list)    # sf_tintbake's, one per sex
    tint_plugin: Optional[str] = None    # holds the race's tint groups; read, never a master
    skin_tones: List[int] = field(default_factory=lambda: [0])    # breeds may narrow this
    skin_tones_male: Optional[List[int]] = None
    skin_tones_female: Optional[List[int]] = None
    extra_parts: List[str] = field(default_factory=list)     # parts not in RACE HEAD
    extra_parts_male: Optional[List[str]] = None
    extra_parts_female: Optional[List[str]] = None
    # Chance (0-1) an NPC gets a facial-hair part. None means unset: always, if the race has any.
    facial_hair: Optional[float] = None
    facial_hair_male: Optional[float] = None
    facial_hair_female: Optional[float] = None
    # The race's jewelry set: a vanilla piece is swapped for <prefix>_<its name past Human_>; None drops jewelry
    jewelry_prefix: Optional[str] = None
    hair_include: List[str] = field(default_factory=list)   # source hair EditorIDs/globs; empty = all
    hair_exclude: List[str] = field(default_factory=list)
    crowd_hair_include: List[str] = field(default_factory=list)   # crowd hair/hat armor EditorIDs/globs
    crowd_hair_exclude: List[str] = field(default_factory=list)
    tint_layers: List[TintLayerDef] = field(default_factory=list)
    scars_folder: Optional[str] = None   # [scars] folder: the race's scar textures, relative to Data
    scars_missing: Optional[str] = None  # [scars] missing: the key for a scar the folder lacks; None drops it
    morph_defaults: Dict[str, Dict[str, MorphRange]] = field(default_factory=dict)
    breeds: List[BreedDef] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)    # stop the run at startup
    path: Optional[Path] = None                          # the TOML it came from

    def tones_for(self, sex: str, breed: Optional['BreedDef'] = None) -> List[int]:
        """The skin tones an NPC of this sex and breed can have. Sex in either case."""
        if breed is not None:
            tones = _for_sex(breed.skin_tone_override, breed.skin_tone_override_male,
                             breed.skin_tone_override_female, sex)
            if tones is not None:
                return tones
        return _for_sex(self.skin_tones, self.skin_tones_male, self.skin_tones_female, sex)

    def extra_parts_for(self, sex: str) -> List[str]:
        return _for_sex(self.extra_parts, self.extra_parts_male, self.extra_parts_female, sex)

    def facial_hair_set(self, sex: str) -> Optional[float]:
        """The facial-hair chance this race's TOML gives the sex, or None when it gives none."""
        return _for_sex(self.facial_hair, self.facial_hair_male, self.facial_hair_female, sex)

    def facial_hair_chance(self, sex: str) -> float:
        """The chance an NPC of this sex gets a facial-hair part (unset: always). Sex in either case."""
        chance = self.facial_hair_set(sex)
        return 1.0 if chance is None else chance


# ----- checking a value's shape ------------------------------------------------------------------

def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _chance(v) -> Optional[str]:
    return None if _is_number(v) and 0 <= v <= 1 else 'must be a chance from 0 to 1 (1.0 = always)'


def _name(v) -> Optional[str]:
    return None if isinstance(v, str) and v else 'must be a name'


def _names(v) -> Optional[str]:
    return None if isinstance(v, list) and all(isinstance(x, str) and x for x in v) else 'must be a list of names'


def _tones(v) -> Optional[str]:
    ok = isinstance(v, list) and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in v)
    return None if ok else 'must be a list of skin tone numbers, counted from 0'


def _weight(v) -> Optional[str]:
    return None if _is_number(v) and v >= 0 else 'must be a weight, a number from 0'


def _table(v) -> Optional[str]:
    return None if isinstance(v, dict) else 'must be a table'


RACE_TABLES = {'race', 'hair', 'scars', 'tint_layers', 'morph_defaults', 'breeds'}
RACE_KEYS = {
    'editorid': _name, 'plugin': _name, 'crowd_race_editorid': _name, 'child_race_editorid': _name,
    'child_skin_editorid': _name, 'crowd_manifests': _names, 'tint_plugin': _name,
    'skin_tones': _tones, 'skin_tones_male': _tones, 'skin_tones_female': _tones,
    'extra_parts': _names, 'extra_parts_male': _names, 'extra_parts_female': _names,
    'facial_hair': _chance, 'facial_hair_male': _chance, 'facial_hair_female': _chance,
    'jewelry_prefix': _name,
}
SCAR_KEYS = {'folder': _name, 'missing': _name}
HAIR_KEYS = {'include': _names, 'exclude': _names, 'crowd_include': _names, 'crowd_exclude': _names}
TINT_KEYS = {'slot': _name, 'probability': _chance, 'options': _names, 'colors': _names,
             'intensity': lambda v: None}          # checked by tint_intv, with its own message
BREED_KEYS = {'name': _name, 'weight': _weight, 'crowd_heads': _names,
              'skin_tone_override': _tones, 'skin_tone_override_male': _tones,
              'skin_tone_override_female': _tones,
              'phenotypes_male': lambda v: None, 'phenotypes_female': lambda v: None,  # _phenotypes
              'morphs': _table, 'blend': _table}


def _check(table, keys: dict, where: str, problems: List[str]) -> dict:
    """The table's known keys whose values have the right shape. Every unknown key and every value
    of the wrong shape is a problem naming it."""
    if not isinstance(table, dict):
        problems.append(f"{where} must be a table")
        return {}
    out = {}
    for key, value in table.items():
        if key not in keys:
            hint = ''
            if isinstance(value, dict) and set(value) & {'min', 'max', 'chance', 'skew'}:
                hint = ' A morph range goes under [morph_defaults.<phenotype>] or [breeds.morphs.<phenotype>].'
            elif key.rstrip('s') + 's' in keys or key + 's' in keys:
                hint = f" Did you mean {key + 's' if key + 's' in keys else key.rstrip('s') + 's'}?"
            problems.append(f"{where}: unknown key {key}.{hint} The keys are {', '.join(sorted(keys))}")
            continue
        wrong = keys[key](value)
        if wrong:
            problems.append(f"{where} {key} = {value!r} {wrong}")
            continue
        out[key] = value
    return out


def _phenotypes(value, where: str, problems: List[str]) -> Optional[List[List]]:
    """A breed's phenotype weights, as [[name, weight], ...] from that list or a { name = weight } table."""
    if value is None:
        return None
    if isinstance(value, dict):
        value = [[k, v] for k, v in value.items()]
    if not (isinstance(value, list) and all(isinstance(p, list) and len(p) == 2 and isinstance(p[0], str)
                                            and _is_number(p[1]) for p in value)):
        problems.append(f"{where} must be {{ phenotype = weight, ... }} or [[\"phenotype\", weight], ...]")
        return None
    return [list(p) for p in value]


def _morph_table(raw, where: str, problems: List[str]) -> Dict[str, Dict[str, MorphRange]]:
    """Read {phenotype: {region: {chance, min, max, skew}}}, noting anything out of bounds."""
    table = {}
    if not isinstance(raw, dict):
        problems.append(f"{where} must be a table of phenotypes")
        return table
    for phenotype, regions in raw.items():
        table[phenotype] = {}
        if not isinstance(regions, dict):
            problems.append(f"{where}.{phenotype} must be a table of regions")
            continue
        for region, spec in regions.items():
            who = f"{where} {phenotype}_{region}"
            if not isinstance(spec, dict):
                problems.append(f"{who} must be {{ min = ..., max = ... }}")
                continue
            unknown = set(spec) - {'chance', 'min', 'max', 'skew'}
            if unknown:
                problems.append(f"{who}: unknown setting {sorted(unknown)}; the settings are chance, min, max, skew")
                continue
            rng = MorphRange(**spec)
            if _is_number(rng.chance) and 1 < rng.chance <= 100:
                problems.append(f"{who}: chance = {rng.chance} is a percent; chances are 0-1 now, so "
                                f"write chance = {rng.chance / 100:g}")
            elif not (_is_number(rng.chance) and 0 <= rng.chance <= 1):
                problems.append(f"{who}: chance = {rng.chance!r} must be a chance from 0 to 1")
            if not (0 <= rng.min <= 1 and 0 <= rng.max <= 1):
                problems.append(f"{who}: min {rng.min} and max {rng.max} must be within 0-1")
            elif rng.min > rng.max:
                problems.append(f"{who}: min {rng.min} is above max {rng.max}")
            if rng.skew not in SKEWS:
                problems.append(f"{who}: skew {rng.skew} is not one of {SKEWS}")
            table[phenotype][region] = rng
    return table


def _load_one_race(path: Path) -> RaceConfig:
    """Load a single race TOML file. Mistakes in it go to the config's problems, every one, so a
    run can list them all at once; a file with no editorid or plugin can't stand for a race at all
    and stops here."""
    path = Path(path)
    try:
        with open(path, 'rb') as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise FurrifyError(f"{path}: {e}") from None
    problems: List[str] = []
    for key in sorted(set(raw) - RACE_TABLES):
        problems.append(f"unknown table {key}; a race TOML has {', '.join(sorted(RACE_TABLES))}")
    r = _check(raw.get('race', {}), RACE_KEYS, '[race]', problems)
    missing = [k for k in ('editorid', 'plugin') if k not in r]
    if missing:
        raise FurrifyError(f"{path}: [race] needs {' and '.join(missing)}"
                           + (':\n  ' + '\n  '.join(problems) if problems else ''))
    hair = _check(raw.get('hair', {}), HAIR_KEYS, '[hair]', problems)
    scars = _check(raw.get('scars', {}), SCAR_KEYS, '[scars]', problems)
    if scars and 'folder' not in scars:
        problems.append('[scars] needs folder = "<the folder of the race\'s scar textures, relative to Data>"')
    cfg = RaceConfig(
        editorid=r['editorid'],
        plugin=r['plugin'],
        crowd_race_editorid=r.get('crowd_race_editorid'),
        child_race_editorid=r.get('child_race_editorid'),
        child_skin_editorid=r.get('child_skin_editorid'),
        # Relative to this TOML, so a mod's data folder works wherever it's deployed.
        crowd_manifests=[str((path.parent / m).resolve()) for m in r.get('crowd_manifests', [])],
        tint_plugin=_tint_plugin(r.get('tint_plugin'), path),
        skin_tones=list(r.get('skin_tones', [0])),
        skin_tones_male=_opt_list(r, 'skin_tones_male'),
        skin_tones_female=_opt_list(r, 'skin_tones_female'),
        extra_parts=list(r.get('extra_parts', [])),
        extra_parts_male=_opt_list(r, 'extra_parts_male'),
        extra_parts_female=_opt_list(r, 'extra_parts_female'),
        facial_hair=r.get('facial_hair'),
        facial_hair_male=r.get('facial_hair_male'),
        facial_hair_female=r.get('facial_hair_female'),
        jewelry_prefix=r.get('jewelry_prefix'),
        hair_include=list(hair.get('include', [])),
        hair_exclude=list(hair.get('exclude', [])),
        crowd_hair_include=list(hair.get('crowd_include', [])),
        crowd_hair_exclude=list(hair.get('crowd_exclude', [])),
        scars_folder=scars.get('folder'),
        scars_missing=scars.get('missing'),
        problems=problems,
        path=path,
    )

    layers = raw.get('tint_layers', [])
    for n, raw_entry in enumerate(layers if isinstance(layers, list) else []):
        label = raw_entry.get('slot') if isinstance(raw_entry, dict) else None
        entry = _check(raw_entry, TINT_KEYS, f"[[tint_layers]] {label or f'#{n + 1}'}", problems)
        if 'slot' not in entry:
            problems.append(f"[[tint_layers]] #{n + 1} needs slot = \"<the AVM slot>\"")
            continue
        slot = entry['slot']
        intv = tint_intv(entry.get('intensity', 1.0))
        if intv is None:
            problems.append(f"[[tint_layers]] {slot}: intensity = {entry['intensity']!r} "
                            f"must be 0.0-2.0 (1.0 = as the texture paints it)")
            intv = 64
        chance = entry.get('probability', 1.0)
        if not entry.get('options') and chance != 0:     # probability 0 turns the slot off
            problems.append(f"[[tint_layers]] {slot}: no options to pick from; list the keys of its "
                            f"Simple group in options = [...], or set probability = 0 to leave the slot off")
        cfg.tint_layers.append(TintLayerDef(slot=slot, probability=chance, options=entry.get('options', []),
                                            intensity=intv, colors=entry.get('colors', [])))

    cfg.morph_defaults = _morph_table(raw.get('morph_defaults', {}), 'morph_defaults', problems)

    breeds = raw.get('breeds', [])
    for n, raw_entry in enumerate(breeds if isinstance(breeds, list) else []):
        label = raw_entry.get('name') if isinstance(raw_entry, dict) else None
        entry = _check(raw_entry, BREED_KEYS, f"[[breeds]] {label or f'#{n + 1}'}", problems)
        if 'name' not in entry:
            problems.append(f"[[breeds]] #{n + 1} needs name = \"...\"")
            continue
        name = entry['name']
        cfg.breeds.append(BreedDef(
            name=name,
            weight=entry.get('weight', 50),
            skin_tone_override=_opt_list(entry, 'skin_tone_override'),
            skin_tone_override_male=_opt_list(entry, 'skin_tone_override_male'),
            skin_tone_override_female=_opt_list(entry, 'skin_tone_override_female'),
            phenotypes_male=_phenotypes(entry.get('phenotypes_male'), f"breed {name} phenotypes_male", problems),
            phenotypes_female=_phenotypes(entry.get('phenotypes_female'), f"breed {name} phenotypes_female",
                                          problems),
            morphs=_morph_table(entry.get('morphs', {}), f"breed {name}", problems),
            blend=_morph_table(entry.get('blend', {}), f"breed {name} blend", problems),
            crowd_heads=list(entry.get('crowd_heads', [])),
        ))
    return cfg


def _opt_list(table: dict, key: str) -> Optional[list]:
    """A copy of the table's list, or None when the key isn't there (a per-sex key left unset)."""
    return list(table[key]) if key in table else None


def _tint_plugin(value: Optional[str], toml: Path) -> Optional[str]:
    """A tint plugin as the TOML gives it: a path relative to the TOML when one is there, else as
    written (an absolute path, or a plugin name looked for in Data by race_data.tint_plugin_path)."""
    if not value:
        return value
    beside = (toml.parent / value)
    if not Path(value).is_absolute() and beside.is_file():
        return str(beside.resolve())
    return value


def load_races(directory) -> Dict[str, RaceConfig]:
    """Load all race definitions from a directory of TOML files.
    Returns {race_editorid: RaceConfig}."""
    directory = Path(directory)
    races = {}
    if not directory.is_dir():
        return races
    for path in sorted(directory.glob('*.toml')):
        cfg = _load_one_race(path)
        if cfg.editorid in races:
            raise FurrifyError(f"{path} and {races[cfg.editorid].path} both define {cfg.editorid}")
        races[cfg.editorid] = cfg
    return races
