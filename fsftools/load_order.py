"""The load order, and the plugins in it: the one implementation every tool uses.

`data` may be one folder or a list of them (the first that exists is the data folder; the rest are
looked in for plugins too).
"""
import os
from typing import Callable, List, Optional

import esplib.plugin
from esplib import LoadOrder, Plugin, PluginSet

# Every record type a tool follows. A type left out isn't parsed, and a reference into it won't
# resolve.
GROUPS = {
    'RACE', 'NPC_', 'ARMO', 'ARMA', 'MRPH', 'HDPT',
    'AVMD', 'FLST', 'OTFT', 'LVLI',
    'FACT', 'KYWD',  # NPC classification
    'GBFM',          # crowd regions
    'BMMO',          # biome markers: wildlife templates take their traits from one
    'LVLN',          # leveled lists of NPCs: many take their look from one (npc_templates)
    'PERK',          # Skill_Incapacitation, which must spare furry children (child_race)
}

# What the game loads before anything in Plugins.txt, in this order, whether or not it is listed
# there. Starfield.esm, then the official masters: xEdit's wbOfficialDLC in wbDefinitionsSF1.pas,
# which is the authority here; Bethesda documents no such list.
IMPLICIT_MASTERS = ['Starfield.esm']
OFFICIAL_MASTERS = ['ShatteredSpace.esm', 'Constellation.esm', 'OldMars.esm', 'SFBGS003.esm',
                    'SFBGS004.esm', 'SFBGS006.esm', 'SFBGS007.esm', 'SFBGS008.esm',
                    'SFBGS00D.esm', 'SFBGS047.esm', 'SFBGS050.esm',
                    'BlueprintShips-Starfield.esm', 'BlueprintShips-SFBGS050.esm']


def no_string_tables():
    """Starfield.esm is flagged localized, so esplib goes looking for its string tables and dies in
    the BA2 reader (Starfield's archive header isn't the Fallout 4 one esplib knows). The tools
    read string tables themselves (string_table.py), so esplib's step is skipped."""
    esplib.plugin.Plugin._load_string_tables = lambda self: None


def _dirs(data) -> List[str]:
    return [str(data)] if isinstance(data, (str, os.PathLike)) else [str(d) for d in data]


def _find(data, name) -> Optional[str]:
    """A plugin's path: `name` itself if it's a path, else the first data folder holding it."""
    if os.path.isabs(name):
        return name if os.path.exists(name) else None
    return next((os.path.join(d, name) for d in _dirs(data) if os.path.exists(os.path.join(d, name))), None)


def plugin_masters(data, name) -> List[str]:
    """A plugin's own master list, from its header alone; [] if it can't be found."""
    no_string_tables()
    path = _find(data, name)
    return list(Plugin.load(path, only_signatures=set()).header.masters) if path else []


def order_for_plugin(data, plugin) -> List[str]:
    """`plugin` and every master it needs, recursively, masters first. A patch whose only master is
    a mod still needs the mod's own masters, or nothing the mod overrides resolves."""
    order, seen = [], set()

    def gather(name):
        key = os.path.basename(name).lower()
        if key in seen:
            return
        seen.add(key)
        for m in plugin_masters(data, name):
            gather(m)
        order.append(os.path.basename(name))

    gather(str(plugin))
    return order


def _game_files():
    from esplib.game_discovery import find_game
    game = find_game('sf1')
    return (game.plugins_txt(), game.ccc_file()) if game else (None, None)


def active_order(data, plugins_txt=None, ccc_file=None) -> List[str]:
    """The game's active load order: Starfield.esm, the official masters, the Creation Club list,
    then the entries Plugins.txt marks active ('*'), in its order. Only plugins that are in `data`
    (Starfield.esm aside), each once. `plugins_txt` and `ccc_file` default to the installed game's;
    ccc_file='' means none."""
    if plugins_txt is None or ccc_file is None:
        game_txt, game_ccc = _game_files()
        plugins_txt = game_txt if plugins_txt is None else plugins_txt
        ccc_file = game_ccc if ccc_file is None else ccc_file
    if plugins_txt is None or not os.path.exists(plugins_txt):
        raise FileNotFoundError(f"Starfield's Plugins.txt was not found ({plugins_txt}); name a plugin instead")

    order = list(IMPLICIT_MASTERS)
    have = {n.lower() for n in order}

    def add(name):
        name = name.strip()
        if name and name.lower() not in have and _find(data, name):
            order.append(name)
            have.add(name.lower())

    for name in OFFICIAL_MASTERS:
        add(name)
    if ccc_file and os.path.exists(ccc_file):
        with open(ccc_file, encoding='utf-8', errors='replace') as f:
            for line in f:
                add(line)
    with open(plugins_txt, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if line.startswith('*'):
                add(line[1:])
    return order


def load_plugins(data, order: List[str], groups=GROUPS, fallback_dir=None,
                 missing: Optional[Callable[[str], None]] = None, progress: bool = False) -> PluginSet:
    """Every plugin in `order`, as an esplib PluginSet; only the `groups` record types are parsed.
    A plugin that can't be loaded is passed to `missing`, and the rest load without it."""
    no_string_tables()
    data_dir = next((d for d in _dirs(data) if os.path.isdir(d)), None)
    plugins = PluginSet(LoadOrder.from_list(order, data_dir=data_dir, game_id='sf1',
                                            fallback_dir=str(fallback_dir) if fallback_dir else None))
    bar = None
    if progress:
        from fsftools.progress import Progress
        bar = Progress('Loading plugins', len(order)).__enter__()
    try:
        for name in order:
            if bar:
                bar.update(0, name)
            if plugins.load_plugin(name, only_signatures=groups) is None and missing:
                missing(name)
            if bar:
                bar.update(1, name)
    finally:
        if bar:
            bar.__exit__(None, None, None)
    return plugins


def winning_records(plugins, sig: str, order: Optional[List[str]] = None) -> list:
    """The winning copy of every `sig` record, once each, in the order the records first appear.
    With `order`, only those plugins are read."""
    if order is None:
        sources = list(plugins)
    else:
        sources = [p for p in (plugins.get_plugin(n) for n in order) if p is not None]
    out, seen = [], set()
    for plugin in sources:
        for rec in plugin.get_records_by_signature(sig):
            win = plugins.resolve_form_id(rec.form_id, plugin) or rec
            if id(win) not in seen:
                seen.add(id(win))
                out.append(win)
    return out


def find_race(plugins, edid: str, order: Optional[List[str]] = None):
    """The winning RACE whose EditorID is `edid` (the last in the load order to use it), or None."""
    return next((r for r in reversed(winning_records(plugins, 'RACE', order)) if r.editor_id == edid), None)


def npc_sex(npc) -> str:
    """'MALE' or 'FEMALE', from ACBS flag bit 0."""
    acbs = npc.get_subrecord('ACBS')
    if acbs is None:
        return 'MALE'
    return 'FEMALE' if acbs.get_uint32() & 1 else 'MALE'
