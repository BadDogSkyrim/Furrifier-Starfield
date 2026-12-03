"""Add a child race for each furry race to FSF.esm. See fsftools/child_race.py.

    python sf_child_race.py --out DIR [--races DIR] [--data DIR]
"""
import sys

from fsftools.child_race import ChildRaceError, add_child_races, load_vanilla, specs_from_races
from esplib import Plugin  # noqa: E402 -- fsftools puts esplib on the path


def main(argv=None):
    import argparse
    from pathlib import Path

    from fsftools.config import load_races
    from fsftools.plugin_loader import discover_data_dir
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--races', type=Path, help='race TOML folder (default: Data\\FSFTools\\furrify\\races)')
    p.add_argument('--data', type=Path, help='game Data folder (default: found from the install)')
    p.add_argument('--out', type=Path, required=True, help='folder for the new plugin (not the game Data)')
    args = p.parse_args(argv)
    data = args.data or discover_data_dir()
    races_dir = args.races or data / 'FSFTools' / 'furrify' / 'races'
    races = list(load_races(races_dir).values())
    specs = specs_from_races(races)
    if not specs:
        print(f"No race in {races_dir} names a child_race_editorid")
        return 2
    plugin_names = {r.plugin for r in races if r.child_race_editorid}
    if len(plugin_names) != 1:
        print(f"ERROR: the child races' adults are in more than one plugin: {sorted(plugin_names)}")
        return 2
    name = plugin_names.pop()
    if args.out.resolve() == Path(data).resolve():
        print("ERROR: --out must not be the game's Data folder; swap the plugin in yourself.")
        return 2
    main_plugin = Plugin.load(Path(data) / name)
    try:
        report = add_child_races(main_plugin, load_vanilla(data), specs)
    except ChildRaceError as e:
        print(f"ERROR: {e}")
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    main_plugin.save(args.out / name)
    for edid, fid in report['children'].items():
        print(f"{edid}: {fid:08X}{' (new)' if edid in report['made'] else ''}")
    for edid, fid in report['skins'].items():
        print(f"{edid}: {fid:08X}{' (new)' if edid in report['made'] else ''}")
    print(f"Child races added to {len(report['added'])} records")
    for n in report['notes']:
        print(f"NOTE: {n}")
    print(f"Written to {args.out / name}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
