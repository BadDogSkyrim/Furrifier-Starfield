"""Building the races into the main race plugin (FSF.esm): new species copied from existing ones
(race_copy), then the child races (child_race), in that order, into one output. sf_races.py is its
command line.

A species copy needs its source in the main plugin; a child race needs its adult race there, a new
species' included. Doing both in one pass, in that order, means nothing has to be swapped into the
game between them. Both are safe to rerun: an earlier copy or child race is updated in place,
under its own FormIDs.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from fsftools.errors import FurrifyError

# Keys a species config must have, and the tables they're in ('' the top level).
SPECIES_KEYS = (('', 'plugin'), ('', 'player_from'), ('', 'player_to'), ('', 'races'),
                ('copy', 'records'), ('shared', 'records'))


@dataclass
class Built:
    """What build() made: the plugins to write, by file name, and what each step did."""
    plugins: Dict[str, object] = field(default_factory=dict)     # file name -> esplib Plugin
    species: List[dict] = field(default_factory=list)            # copy_species reports, with 'config', 'path'
    children: dict = None                                        # add_child_races's report, or None


def species_config(path: Path) -> dict:
    """A species config (race_copies/*.toml), its missing keys a FurrifyError."""
    import tomllib
    try:
        with open(path, 'rb') as f:
            cfg = tomllib.load(f)
    except OSError as e:
        raise FurrifyError(f"species config {path}: {e.strerror}") from None
    except tomllib.TOMLDecodeError as e:
        raise FurrifyError(f"{Path(path).name}: {e}") from None
    missing = [f"[{table}] {key}" if table else key for table, key in SPECIES_KEYS
               if key not in (cfg.get(table, {}) if table else cfg)]
    if missing:
        raise FurrifyError(f"{Path(path).name}: missing {', '.join(missing)}")
    return cfg


def build(data: Path, species: List[Path], races_dir: Path = None, children: bool = True) -> Built:
    """Copy each species (its config, race_copies/*.toml) into the main plugin, then add the child races the race
    TOMLs in `races_dir` ask for. Every species config must name the same main plugin; with none,
    the main plugin is the child races' adults'."""
    from esplib import Plugin

    from fsftools.child_race import ChildRaceError, add_child_races, load_vanilla, specs_from_races
    from fsftools.config import load_races
    from fsftools.load_order import no_string_tables
    from fsftools.race_copy import copy_species
    no_string_tables()                # the tools read string tables themselves (load_order)
    data = Path(data)
    configs = [(Path(p), species_config(p)) for p in species]
    specs = []
    if children:
        if races_dir is None:
            raise FurrifyError("the child races come from the race TOMLs: give their folder")
        races = list(load_races(races_dir).values())
        try:
            specs = specs_from_races(races)
        except ChildRaceError as e:
            raise FurrifyError(str(e)) from None
        adult_plugins = {r.plugin for r in races if r.child_race_editorid}
    names = {cfg['plugin'] for _, cfg in configs} | (adult_plugins if specs else set())
    if len({n.lower() for n in names}) > 1:
        raise FurrifyError(f"the species configs and child races name more than one main plugin: {sorted(names)}")
    if not names:
        raise FurrifyError("nothing to build: no species config, and no race TOML names a child_race_editorid")
    name = names.pop()
    out = Built()
    main = out.plugins[name] = Plugin.load(str(data / name))
    for path, cfg in configs:
        player = Plugin.load(str(data / cfg['player_from']))
        try:
            report = copy_species(main, player, cfg)
        except (KeyError, ValueError) as e:
            raise FurrifyError(f"{path.name}: {e}") from None
        out.plugins[cfg['player_to']] = player
        out.species.append(dict(report, config=cfg, path=path))
    if specs:
        try:
            out.children = add_child_races(main, load_vanilla(data), specs)
        except ChildRaceError as e:
            raise FurrifyError(str(e)) from None
    return out
