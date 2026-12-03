"""The furrifier's view of the load order: where Data is, swapping in a just-written plugin, and the
human NPCs. Reading the load order itself is fsftools.load_order."""
import struct
from pathlib import Path
from typing import List

from esplib import Plugin, PluginSet

from fsftools.load_order import GROUPS, find_race, no_string_tables, winning_records


def discover_data_dir() -> Path:
    """Find Starfield's Data directory."""
    try:
        from esplib.game_discovery import find_game
        info = find_game('sf1')
        if info and info.get('data_dir'):
            return Path(info['data_dir'])
    except Exception:
        pass
    # Fallback: common Steam path
    candidate = Path(r'C:\steam\steamapps\common\Starfield\Data')
    if candidate.is_dir():
        return candidate
    raise FileNotFoundError("Cannot find Starfield Data directory")


def use_plugin_file(plugins: PluginSet, order: List[str], path: Path):
    """Load the plugin at `path` into the set, last in the load order, in place of any loaded copy
    of the same name (a deployed copy older than the one just written). `order` is updated too."""
    no_string_tables()
    path = Path(path)
    plugin = Plugin.load(str(path), only_signatures=GROUPS)
    plugin.plugin_set = plugins
    names = plugins.load_order.plugins
    for i in reversed(range(len(names))):
        if names[i].lower() == path.name.lower():
            plugins._plugins.pop(names[i], None)
            del names[i]
    order[:] = [n for n in order if n.lower() != path.name.lower()] + [path.name]
    names.append(path.name)
    plugins._plugins[path.name] = plugin
    plugins._loaded_full[path.name] = True
    plugins.invalidate()
    return plugin


def _is_wildlife_template(plugins: PluginSet, npc) -> bool:
    """A planet's wildlife template: HumanRace is only Bethesda's placeholder. Its traits come from
    a biome marker (BMMO), which the planet fills with one of its creatures."""
    acbs, tpta = npc.get_subrecord('ACBS'), npc.get_subrecord('TPTA')
    if acbs is None or tpta is None or len(acbs.data) < 16:
        return False
    if not struct.unpack_from('<H', acbs.data, 14)[0] & 1:      # Traits isn't taken from the template
        return False
    target = plugins.resolve_form_id(tpta.get_form_id(0), npc.plugin)
    return target is not None and target.signature == 'BMMO'


def enumerate_human_npcs(plugins: PluginSet, order: List[str] = None, verbose: bool = False):
    """Yield (npc_record, race_edid) for all HumanRace, ChildRace and HumanCrowdRace NPCs, leaving
    out wildlife templates."""
    target_races = {}
    for name in ('HumanRace', 'ChildRace', 'HumanCrowdRace'):
        race = find_race(plugins, name, order)
        if race:
            target_races[id(race)] = name

    count = 0
    for npc in winning_records(plugins, 'NPC_', order):
        race = plugins.resolve_reference(npc, 'RNAM')
        if race is None:
            continue
        race_edid = target_races.get(id(race))
        if race_edid and not _is_wildlife_template(plugins, npc):
            count += 1
            yield npc, race_edid

    if verbose:
        print(f'  Found {count} human/crowd NPCs')
