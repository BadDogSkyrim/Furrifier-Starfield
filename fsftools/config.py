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
    # race_editorid or _HUMAN -> relative weight: crowds, and any class with no row of its own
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


def load_scheme(path: Path) -> SchemeConfig:
    """Load scheme.toml — user-editable probabilities and assignments."""
    with open(path, 'rb') as f:
        raw = tomllib.load(f)

    cfg = SchemeConfig()

    cfg.proportions = {k: int(v) for k, v in raw.get('proportions', {}).items()}

    # class_probabilities: list of tables -> dict keyed by class name
    for entry in raw.get('class_probabilities', []):
        cls = entry.pop('class')
        cfg.class_probabilities[cls] = {k: int(v) for k, v in entry.items()}

    cfg.npc_assignments = dict(raw.get('npc_assignments', {}))
    cfg.families = {k: list(v) for k, v in raw.get('families', {}).items()}
    cfg.aliases = {k: list(v) for k, v in raw.get('aliases', {}).items()}
    cfg.exclude_npcs = list(raw.get('exclude_npcs', []))
    cfg.parents = dict(raw.get('parents', {}))
    for edid, table in raw.get('npcs', {}).items():
        design = cfg.npcs[edid] = _design(edid, table)
        if design.race is not None:
            if edid in cfg.npc_assignments:
                raise ValueError(f"{edid} has a race in both [npc_assignments] and [npcs.{edid}]: keep one")
            cfg.npc_assignments[edid] = design.race

    return cfg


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
    chance: float = 100     # percent; a miss leaves the key unwritten
    min: float = 0.0
    max: float = 1.0
    skew: str = 'even'


@dataclass
class BreedDef:
    """A breed sub-variant within a race (e.g. red_fox, arctic_fox)."""
    name: str
    weight: int = 50
    skin_tone_override: Optional[List[int]] = None
    skin_tone_override_female: Optional[List[int]] = None    # else skin_tone_override serves both
    # Per-sex phenotype lists: [["male_fox_md1", 50], ["male_fox_md2", 50]]
    phenotypes_male: Optional[List[List]] = None
    phenotypes_female: Optional[List[List]] = None
    # {phenotype: {region: range}}. morphs override the race's defaults region by region; blend adds
    # keys from a phenotype other than the NPC's own.
    morphs: Dict[str, Dict[str, MorphRange]] = field(default_factory=dict)
    blend: Dict[str, Dict[str, MorphRange]] = field(default_factory=dict)
    crowd_heads: List[str] = field(default_factory=list)    # globs on crowd variant names


@dataclass
class RaceConfig:
    """Per-race definition loaded from races/<race>.toml."""
    editorid: str
    plugin: str
    crowd_race_editorid: Optional[str] = None
    child_race_editorid: Optional[str] = None       # made by sf_child_race
    child_skin_editorid: Optional[str] = None       # its skin, shared by the races that name it
    crowd_manifests: List[str] = field(default_factory=list)    # sf_tintbake's, one per sex
    tint_plugin: Optional[str] = None    # holds the race's tint groups; read, never a master
    skin_tones: List[int] = field(default_factory=lambda: [0])    # breeds may narrow this
    skin_tones_female: Optional[List[int]] = None                 # else skin_tones serves both
    extra_parts_male: List[str] = field(default_factory=list)     # parts not in RACE HEAD
    extra_parts_female: List[str] = field(default_factory=list)
    # Chance (0-1) an NPC gets a facial-hair part. None means unset: always, if the race has any.
    facial_hair_male: Optional[float] = None
    facial_hair_female: Optional[float] = None
    hair_include: List[str] = field(default_factory=list)   # source hair EditorIDs/globs; empty = all
    hair_exclude: List[str] = field(default_factory=list)
    crowd_hair_include: List[str] = field(default_factory=list)   # crowd hair/hat armor EditorIDs/globs
    crowd_hair_exclude: List[str] = field(default_factory=list)
    tint_layers: List[TintLayerDef] = field(default_factory=list)
    morph_defaults: Dict[str, Dict[str, MorphRange]] = field(default_factory=dict)
    breeds: List[BreedDef] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)    # reported at startup by RaceAppearance

    def tones_for(self, sex: str, breed: Optional['BreedDef'] = None) -> List[int]:
        """The skin tones an NPC of this sex and breed can have. Sex in either case."""
        female = sex.upper() == 'FEMALE'
        if breed is not None:
            if female and breed.skin_tone_override_female is not None:
                return breed.skin_tone_override_female
            if breed.skin_tone_override is not None:
                return breed.skin_tone_override
        if female and self.skin_tones_female is not None:
            return self.skin_tones_female
        return self.skin_tones

    def facial_hair_chance(self, sex: str) -> float:
        """The chance an NPC of this sex gets a facial-hair part. Sex in either case."""
        chance = self.facial_hair_female if sex.upper() == 'FEMALE' else self.facial_hair_male
        return 1.0 if chance is None else chance


def _morph_table(raw, where: str, problems: List[str]) -> Dict[str, Dict[str, MorphRange]]:
    """Read {phenotype: {region: {chance, min, max, skew}}}, noting anything out of bounds."""
    table = {}
    for phenotype, regions in raw.items():
        table[phenotype] = {}
        for region, spec in regions.items():
            who = f"{where} {phenotype}_{region}"
            unknown = set(spec) - {'chance', 'min', 'max', 'skew'}
            if unknown:
                problems.append(f"{who}: unknown setting {sorted(unknown)}")
                continue
            rng = MorphRange(**spec)
            if not 0 <= rng.chance <= 100:
                problems.append(f"{who}: chance {rng.chance} is outside 0-100")
            if not (0 <= rng.min <= 1 and 0 <= rng.max <= 1):
                problems.append(f"{who}: min {rng.min} and max {rng.max} must be within 0-1")
            elif rng.min > rng.max:
                problems.append(f"{who}: min {rng.min} is above max {rng.max}")
            if rng.skew not in SKEWS:
                problems.append(f"{who}: skew {rng.skew} is not one of {SKEWS}")
            table[phenotype][region] = rng
    return table


def _load_one_race(path: Path) -> RaceConfig:
    """Load a single race TOML file."""
    try:
        with open(path, 'rb') as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise FurrifyError(f"{path}: {e}") from None

    r = raw['race']
    cfg = RaceConfig(
        editorid=r['editorid'],
        plugin=r['plugin'],
        crowd_race_editorid=r.get('crowd_race_editorid'),
        child_race_editorid=r.get('child_race_editorid'),
        child_skin_editorid=r.get('child_skin_editorid'),
        # Relative to this TOML, so a mod's data folder works wherever it's deployed.
        crowd_manifests=[str((Path(path).parent / m).resolve()) for m in r.get('crowd_manifests', [])],
        tint_plugin=r.get('tint_plugin'),
        skin_tones=list(r.get('skin_tones', [0])),
        skin_tones_female=r.get('skin_tones_female'),
        extra_parts_male=list(r.get('extra_parts_male', [])),
        extra_parts_female=list(r.get('extra_parts_female', [])),
        facial_hair_male=r.get('facial_hair_male'),
        facial_hair_female=r.get('facial_hair_female'),
        hair_include=list(raw.get('hair', {}).get('include', [])),
        hair_exclude=list(raw.get('hair', {}).get('exclude', [])),
        crowd_hair_include=list(raw.get('hair', {}).get('crowd_include', [])),
        crowd_hair_exclude=list(raw.get('hair', {}).get('crowd_exclude', [])),
    )
    for key in ('facial_hair_male', 'facial_hair_female'):
        chance = r.get(key)
        if chance is not None and (isinstance(chance, bool) or not isinstance(chance, (int, float))
                                   or not 0 <= chance <= 1):
            cfg.problems.append(f"[race] {key} = {chance!r}: must be a number from 0 to 1")
    unknown = set(raw.get('hair', {})) - {'include', 'exclude', 'crowd_include', 'crowd_exclude'}
    if unknown:
        cfg.problems.append(f"[hair]: unknown setting {sorted(unknown)}")

    # Tint layers
    for entry in raw.get('tint_layers', []):
        intv = tint_intv(entry.get('intensity', 1.0))
        if intv is None:
            cfg.problems.append(f"[[tint_layers]] {entry['slot']}: intensity = {entry['intensity']!r} "
                                f"must be 0.0-2.0 (1.0 = as the texture paints it)")
            intv = 64
        chance = entry.get('probability', 1.0)
        if not entry.get('options') and chance != 0:     # probability 0 turns the slot off
            cfg.problems.append(f"[[tint_layers]] {entry['slot']}: no options to pick from; "
                                f"list the keys of its Simple group in options = [...], or set "
                                f"probability = 0 to leave the slot off")
        if isinstance(chance, bool) or not isinstance(chance, (int, float)) or not 0 <= chance <= 1:
            cfg.problems.append(f"[[tint_layers]] {entry['slot']}: probability = {chance!r} must be a "
                                f"chance from 0 to 1 (1.0 = always)")
        cfg.tint_layers.append(TintLayerDef(
            slot=entry['slot'],
            probability=entry.get('probability', 1.0),
            options=entry.get('options', []),
            intensity=intv,
            colors=entry.get('colors', []),
        ))

    cfg.morph_defaults = _morph_table(raw.get('morph_defaults', {}), 'morph_defaults', cfg.problems)

    for entry in raw.get('breeds', []):
        breed = BreedDef(
            name=entry['name'],
            weight=entry.get('weight', 50),
            skin_tone_override=entry.get('skin_tone_override'),
            skin_tone_override_female=entry.get('skin_tone_override_female'),
            phenotypes_male=entry.get('phenotypes_male'),
            phenotypes_female=entry.get('phenotypes_female'),
            morphs=_morph_table(entry.get('morphs', {}), f"breed {entry['name']}", cfg.problems),
            blend=_morph_table(entry.get('blend', {}), f"breed {entry['name']} blend", cfg.problems),
            crowd_heads=list(entry.get('crowd_heads', [])),
        )
        cfg.breeds.append(breed)

    return cfg


def load_races(directory) -> Dict[str, RaceConfig]:
    """Load all race definitions from a directory of TOML files.
    Returns {race_editorid: RaceConfig}."""
    directory = Path(directory)
    races = {}
    if not directory.is_dir():
        return races
    for path in sorted(directory.glob('*.toml')):
        cfg = _load_one_race(path)
        races[cfg.editorid] = cfg
    return races
