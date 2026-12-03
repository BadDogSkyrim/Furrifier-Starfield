"""Build the races into the main race plugin (FSF.esm): new species, then the child races.

    python sf_races.py build [SPECIES.toml ...] --out DIR [--no-children] [--races DIR] [--data DIR]

SPECIES.toml is a species copy's config (Data\\FSFTools\\furrify\\race_copies\\*.toml): a new species
copied from one the main plugin has, with its own player plugin (fsftools/race_copy.py says how).
Then each race whose race TOML names a child_race_editorid gets its child race, the new species'
included (fsftools/child_race.py). With no SPECIES.toml it only builds the child races;
--no-children leaves them out.

Both are safe to rerun: an earlier copy or child race is updated in place, under its own FormIDs.
The main plugin, and each new species' player plugin, are written to --out, never to the game's
Data folder: swap them in yourself.
"""
import argparse
import sys
from pathlib import Path

import fsftools  # noqa: F401 -- puts esplib on the path
from fsftools.errors import FurrifyError


def build(args) -> int:
    from fsftools.plugin_loader import discover_data_dir
    from fsftools.race_build import build as build_races
    data = Path(args.data) if args.data else discover_data_dir()
    out = Path(args.out)
    if out.resolve() == data.resolve():
        raise FurrifyError("--out must not be the game's Data folder; swap the plugins in yourself")
    races_dir = Path(args.races) if args.races else data / 'FSFTools' / 'furrify' / 'races'
    built = build_races(data, [Path(p) for p in args.species], races_dir, children=not args.no_children)
    out.mkdir(parents=True, exist_ok=True)
    for name, plugin in built.plugins.items():
        plugin.save(str(out / name))
    for s in built.species:
        cfg = s['config']
        print(f"{s['path'].name}: {', '.join(cfg['races'].values())} in {cfg['plugin']}: {len(s['new'])} records, "
              f"{len(s['shared'])} shared records extended, {len(s['dropped'])} source records not carried "
              f"over; {cfg['player_to']}: {len(s['player_changed'])} records")
    if built.children is not None:
        report = built.children
        for edid, fid in {**report['children'], **report['skins']}.items():
            print(f"{edid}: {fid:08X}{' (new)' if edid in report['made'] else ''}")
        print(f"Child races added to {len(report['added'])} records")
        for n in report['notes']:
            print(f"NOTE: {n}")
    print(f"Written to {out}: {', '.join(built.plugins)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='copy the species, then make the child races')
    b.add_argument('species', nargs='*', help="species copy configs (race_copies\\*.toml)")
    b.add_argument('--out', required=True, help='folder for the plugins (not the game Data)')
    b.add_argument('--no-children', action='store_true', help='leave the child races out')
    b.add_argument('--races', help='race TOML folder (default: Data\\FSFTools\\furrify\\races)')
    b.add_argument('--data', help='game Data folder (default: found from the install)')
    args = ap.parse_args(argv)
    try:
        return build(args)
    except (ValueError, OSError) as e:      # FurrifyError and its kin: a mistake to fix, one line
        print(f"ERROR: {e}")
        return 2


if __name__ == '__main__':
    sys.exit(main())
