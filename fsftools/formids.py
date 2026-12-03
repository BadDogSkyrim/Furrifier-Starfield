"""FormIDs in Starfield plugin files: which file one names, and how to write one.

A Starfield plugin numbers its masters by kind, not by position (measured on CK-written plugins,
2026-11-26; esplib Plugin.decode_form_id / encode_form_id do it):

    full master     its number among the full masters
    small master    FE + 12-bit small-master number + 12-bit object
    medium master   FD + 8-bit medium-master number + 16-bit object

and its own records as the next master of its own kind (2026-11-30, as Bethesda's plugins do:
SFBGS004 FE000xxx, SFBGS047 FE001xxx):

    full plugin     the count of full masters
    small plugin    FE + the count of small masters + 12-bit object
    medium plugin   FD + the count of medium masters + 16-bit object

Until 2026-11-30 FSFTools wrote a small plugin's own records with the count of full masters, as
some mod plugins do (GSN.esm, CM-MegaMod.esm). The game takes both, but xEdit calls that a HITME;
esplib still reads it as the plugin's own.

So a FormID's top byte is NOT the master's position once a plugin has a small or medium master
(FSFHair.esm, SFBGS003.esm...). Writing positions pointed FSFNPC.esm's hair at SFBGS00D's records.
Every FSFTools reader goes through here, and every writer through fsftools.output_plugin, so
there's one encoding.

Appending a master never changes how the earlier ones are written. The plugin's own prefix does
change, when a master of the plugin's own kind is appended (a small master, for a small plugin),
so write own references once the masters have settled.
"""
from pathlib import Path
from typing import Tuple


def file_name(plugin) -> str:
    return Path(plugin.file_path).name


def _decoded(value: int, plugin):
    """esplib's decode, its errors as ValueError: the writers refuse one NPC on a ValueError rather
    than stopping the run."""
    from esplib.exceptions import PluginError
    try:
        return plugin.decode_form_id(value)
    except PluginError as e:
        raise ValueError(str(e)) from None


def decode(value: int, plugin) -> Tuple[str, int]:
    """(the file a FormID in `plugin` belongs to, its object ID)."""
    index, obj = _decoded(value, plugin)
    return (plugin.header.masters[index] if index is not None else file_name(plugin)), obj


def home(value: int, plugin) -> str:
    """The file a FormID in `plugin` belongs to."""
    return decode(value, plugin)[0]


def object_id(value: int, plugin) -> int:
    return decode(value, plugin)[1]


def key(value: int, plugin) -> Tuple[str, int]:
    """(home file lowered, object ID): the record a FormID names, whichever file it's read from."""
    name, obj = decode(value, plugin)
    return name.lower(), obj


def is_own(value: int, plugin) -> bool:
    """Does a FormID in `plugin` name one of the plugin's own records?"""
    return _decoded(value, plugin)[0] is None


def own_records(plugin) -> list:
    return [r for r in plugin if is_own(int(r.form_id.value), plugin)]


def could_be_reference(value: int, plugin) -> bool:
    """Could this value be a reference into anything but Starfield.esm (whose index 0 never
    changes)? For telling numbers from references the field tables don't know."""
    hi = value >> 24
    if hi in (0xFE, 0xFD):
        try:
            plugin.decode_form_id(value)
        except Exception:
            return False
        return True
    # Up to the count of full masters: a full master, or (in a full plugin, or a small one written
    # the old way) the plugin's own record.
    return 1 <= hi <= plugin.full_master_count() and value & 0xFFFFFF >= 0x800


def master_kind(name: str, plugins) -> str:
    """'full', 'small' or 'medium': a master's kind, from its header in the load order (`plugins`,
    the PluginSet) or where the load order finds plugins."""
    from esplib import Plugin
    probe = Plugin()
    probe.header.version = 0.96
    probe.plugin_set = plugins
    return probe.master_kind(name)


def settle(out, plugins) -> None:
    """Tell `out` each master's kind, before it's saved: esplib stamps the plugin's own FormIDs at
    save time, and in Starfield that needs the masters' kinds. The masters are in Data,
    not beside an output written somewhere else."""
    for name in out.header.masters:
        out.set_master_kind(name, master_kind(name, plugins))
