"""A tintbake recipe: the TOML (sf_tintbake.py's docstring describes it), checked and read into a
Recipe. Paths in it are relative to the recipe file."""
import fnmatch
import os
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional

TAIL_SLOT = 15                       # the body slot a race's tail addon is on


class RecipeError(Exception):
    pass


# Every name a recipe may use, per table ('' the top level, 'layers' each [[layers]] entry).
# [parts] keys are the uv map's part names, so they're free. Anything else is a typo the bake
# would otherwise ignore -- [beard] for [beards] baked no beards and said nothing.
RECIPE_KEYS = {
    '': {'race', 'phenotype', 'sex', 'plugin', 'data', 'heads', 'uvmap', 'tones', 'limit',
         'seed', 'size', 'parts', 'layers', 'eyes', 'teeth', 'beards', 'tail', 'race_config'},
    'layers': {'slot', 'code', 'optional', 'files', 'colors', 'weights'},
    'eyes': {'code', 'weights'},
    'teeth': {'code', 'weights'},
    'beards': {'code', 'chance', 'folder', 'colors'},
    'tail': {'race', 'slot', 'nif'},
}


@dataclass
class OptionTable:
    """[eyes] or [teeth]: the code letter in variant names, and weights by option label."""
    code: str
    weights: Dict[str, float] = field(default_factory=dict)


@dataclass
class Layer:
    """A [[layers]] entry, composited over the skin tone in stack order."""
    code: Optional[str] = None
    slot: Optional[str] = None
    optional: bool = False           # "none" is an option too
    files: Optional[List[str]] = None    # its own options, in place of the race's
    colors: object = None            # a mask's colours: a Modulation group's name, or ["#rrggbb", ...]
    weights: Dict[str, float] = field(default_factory=dict)


@dataclass
class BeardSpec:
    """[beards]: a beard per variant, fitted to its head."""
    code: str = 'b'
    chance: Optional[float] = None   # 0..1; None until load: the race_config's, else 0.5
    folder: str = 'Beards'           # under `heads`: <head>_<beard>[_thin|_overweight].nif
    colors: Optional[str] = None     # the Simple AVM group its addon names


@dataclass
class TailSpec:
    """[tail]: a tail per skin tone, to match the heads."""
    race: Optional[str] = None       # whose skin has the tail; default the recipe's race
    slot: int = TAIL_SLOT
    nif: Optional[str] = None        # under Meshes; default the addon's model for the sex


@dataclass
class Breed:
    """A breed of the race_config with crowd_heads, for one sex."""
    name: str
    crowd_heads: List[str]           # globs on variant names
    tones: List[int]


@dataclass
class Recipe:
    race: str = ''
    phenotype: str = ''
    sex: str = 'male'
    plugin: Optional[str] = None     # it and its masters; None the active load order
    data: List[str] = field(default_factory=list)       # data folders, the game's Data first
    heads: str = ''                  # a folder, or a pattern on the nif names
    uvmap: str = ''
    tones: Optional[List[int]] = None    # skin-tone indices; None all
    limit: int = 40
    seed: int = 1
    size: int = 1024
    parts: Dict[str, str] = field(default_factory=dict)   # uv-map part -> what paints it
    layers: List[Layer] = field(default_factory=list)
    eyes: OptionTable = field(default_factory=lambda: OptionTable('e'))
    teeth: OptionTable = field(default_factory=lambda: OptionTable('t'))
    beards: Optional[BeardSpec] = None
    tail: Optional[TailSpec] = None
    race_config: Optional[str] = None    # the furrifier's race TOML
    breeds: Optional[List[Breed]] = None     # from race_config
    out: Optional[str] = None        # where the variants go
    dir: str = field(default_factory=os.getcwd)     # the recipe's folder
    name: str = ''                   # the recipe file's name, without .toml

    def path(self, p: str) -> str:
        """A path the recipe names, relative to the recipe."""
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(self.dir, p))

    def data_file(self, *parts) -> Optional[str]:
        """The first data folder's copy of a game path, or None."""
        return next((p for p in (under(d, *parts) for d in self.data) if os.path.exists(p)), None)

    def uses_teeth(self) -> bool:
        """Does any part paint with the race's teeth options? Only then are teeth a dimension, so
        a recipe that paints the mouth one fixed texture keeps its names."""
        return 'teeth' in (self.parts or {}).values()

    def breed_of(self, name: str, tone: int) -> Optional[str]:
        """The first breed whose crowd_heads match variant `name` and whose tones have `tone`, as
        the plugin builder will sort it, or None."""
        for b in self.breeds or ():
            if tone in b.tones and any(fnmatch.fnmatch(name.lower(), g.lower()) for g in b.crowd_heads):
                return b.name
        return None


def under(root, *parts) -> str:
    return os.path.join(root, *[p.replace('\\', os.sep) for p in parts])


def check_recipe_keys(raw: dict):
    """Refuse a table or key RECIPE_KEYS doesn't know, suggesting the close one."""
    import difflib

    if 'out' in raw:
        raise RecipeError("recipe: `out` is gone -- remove it; the variants go to the game's Data "
                          "folder, or the --out folder")

    def check(keys, where, known):
        for k in keys:
            if k == 'exclude' and 'weights' in known:
                raise RecipeError(f"{where}: `exclude` is replaced by weights -- give those "
                                  f"options 0, e.g. weights = {{ Dead = 0 }}")
            if k not in known:
                close = difflib.get_close_matches(k, known, n=1)
                raise RecipeError(f"{where}: unknown {k!r}"
                                  + (f" -- did you mean {close[0]!r}?" if close else
                                     f"; known: {', '.join(sorted(known))}"))

    if isinstance(raw.get('beards'), dict) and 'percent' in raw['beards']:
        p = raw['beards']['percent']
        raise RecipeError(f"[beards] percent is now chance, from 0 to 1, like every chance in the "
                          f"files: write chance = {p / 100:g}" if isinstance(p, (int, float)) else
                          "[beards] percent is now chance, from 0 to 1")
    check(raw, 'recipe', RECIPE_KEYS[''])
    for table in ('eyes', 'teeth', 'beards', 'tail'):
        if isinstance(raw.get(table), dict):
            check(raw[table], f"[{table}]", RECIPE_KEYS[table])
    for i, ly in enumerate(raw.get('layers') or [], 1):
        check(ly, f"[[layers]] #{i}", RECIPE_KEYS['layers'])


def load_recipe(path, out=None) -> Recipe:
    """The recipe at `path`. The variants go under `out`, else its first data folder."""
    with open(path, 'rb') as f:
        raw = tomllib.load(f)
    check_recipe_keys(raw)
    for key in ('race', 'phenotype', 'data', 'heads', 'uvmap', 'parts'):
        if key not in raw:
            raise RecipeError(f"recipe has no {key!r}")
    r = Recipe(race=raw['race'], phenotype=raw['phenotype'],
               dir=os.path.dirname(os.path.abspath(path)),
               name=os.path.splitext(os.path.basename(path))[0])
    r.sex = raw.get('sex', 'female' if r.phenotype.lower().startswith('female') else 'male')
    if r.sex not in ('male', 'female'):
        raise RecipeError(f"sex must be male or female, not {r.sex!r}")
    r.plugin = raw.get('plugin')
    r.data = [r.path(d) for d in raw['data']]
    r.heads, r.uvmap = r.path(raw['heads']), r.path(raw['uvmap'])
    r.tones = raw.get('tones')
    r.limit, r.seed, r.size = raw.get('limit', 40), raw.get('seed', 1), raw.get('size', 1024)
    r.parts = dict(raw['parts'])
    r.layers = [Layer(**ly) for ly in raw.get('layers', [])]
    r.eyes = OptionTable(**{'code': 'e', **raw.get('eyes', {})})
    r.teeth = OptionTable(**{'code': 't', **raw.get('teeth', {})})
    if 'beards' in raw:
        r.beards = BeardSpec(**raw['beards'])
    if 'tail' in raw:
        r.tail = TailSpec(**raw['tail'])
    r.out = os.path.abspath(out) if out else r.data[0]
    if 'race_config' in raw:
        r.race_config = r.path(raw['race_config'])
        r.breeds = race_breeds(r.race_config, r.sex)
        apply_race_beard_chance(r)
    if r.beards is not None:
        if r.beards.chance is None:
            r.beards.chance = 0.5
        check_beards(r.beards)
    codes = [ly.code for ly in r.layers] + [r.eyes.code] + ([r.teeth.code] if r.uses_teeth() else []) + \
        ([r.beards.code] if r.beards is not None else [])
    if any(not c for c in codes) or len(set(codes)) != len(codes):
        raise RecipeError(f"every layer needs its own code: {codes}")
    return r


def check_beards(cfg: BeardSpec):
    """[beards] chance is 0..1: 1 every variant has a beard, 0 none does."""
    p = cfg.chance
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 <= p <= 1:
        raise RecipeError(f"[beards] chance must be from 0 to 1, not {p!r}")


def apply_race_beard_chance(r: Recipe):
    """The race_config's facial-hair chance for the recipe's sex (facial_hair, or facial_hair_<sex>
    over it), the furrifier's chance for individual NPCs, is the crowd's too: it becomes [beards]
    chance. Set there, the recipe mustn't set chance as well, and a chance above 0 needs a [beards]
    table to bake with. Unset, the recipe's chance stands."""
    chance = race_config(r.race_config).facial_hair_set(r.sex)
    key = f"facial_hair (or facial_hair_{r.sex})"
    if chance is None:
        return
    if r.beards is None:
        if chance > 0:
            raise RecipeError(f"{r.race_config} sets {key} = {chance}, but the recipe has no "
                              f"[beards] to bake them with")
        return
    if r.beards.chance is not None:
        raise RecipeError(f"[beards] chance = {r.beards.chance}, but {r.race_config} sets "
                          f"{key} = {chance}: the chance is set in one place, so drop [beards] chance")
    r.beards.chance = chance


def race_config(path):
    """The furrifier's reading of a race TOML (fsftools.config), its mistakes as a RecipeError."""
    from fsftools.config import _load_one_race
    from fsftools.errors import FurrifyError
    if not os.path.isfile(path):
        raise RecipeError(f"race_config {path} isn't there")
    try:
        cfg = _load_one_race(path)
    except FurrifyError as e:
        raise RecipeError(f"race_config {e}") from None
    if cfg.problems:
        raise RecipeError(f"race_config {path}:\n  " + '\n  '.join(cfg.problems))
    return cfg


def race_breeds(path, sex) -> List[Breed]:
    """The breeds with crowd_heads in the furrifier's race file, for `sex`, whatever their weight:
    a breed at 0 can be baked ahead. The tones are the furrifier's own (RaceConfig.tones_for)."""
    cfg = race_config(path)
    out = [Breed(b.name, list(b.crowd_heads), list(cfg.tones_for(sex, b))) for b in cfg.breeds if b.crowd_heads]
    if not out:
        raise RecipeError(f"{path}: no breed has crowd_heads")
    return out
