"""Bake the FaceGen of each furry race's chargen NPCs: its presets and the player records.

    python sf_bakepresets.py --out DIR [--race FSFHyenaRace ...] [--install MODS] [--backup DIR]

For each race (default: every race config with a player plugin, its tint_plugin), the race's
presets, its player plugin's preset list, and Player and the plugin's other Chargen* records are
baked as their records stand, with the furrifier's FaceGen pipeline (the CK's own bake of these can
come out wrong). See fsftools/preset_bake.py for which NPCs and where each bake belongs.

The bakes land in DIR/<plugin>/, one folder for each plugin that holds a winning record: FSF for
presets nothing overrides, FSFPlayer_HYENA for what that plugin overrides, and so on.

--install MODS copies each of those into the mod folder under MODS that holds the plugin, backing
up what it replaces (to --backup, default beside DIR), and moves any other mod's FaceGen for the
same NPCs -- old bakes that would conflict -- into the backup too. Deploy afterwards.

An NPC that can't be baked (no head parts, a tint texture that doesn't exist) is skipped and listed.
"""
import argparse
import shutil
import sys
from pathlib import Path

from fsftools.config import load_races
from fsftools.plugin_loader import discover_data_dir
from fsftools.preset_bake import bake_race, default_backup, install

TOOLS_DATA = Path('FSFTools') / 'furrify'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--out', type=Path, required=True, help='Folder for the bakes (emptied first)')
    p.add_argument('--race', action='append', default=[], help='Race EditorID (repeatable; default: all)')
    p.add_argument('--data', type=Path, default=None, help='Game Data directory (default: auto-discover)')
    p.add_argument('--races', type=Path, default=None,
                   help=f'Directory of per-race TOML definitions. Default: Data\\{TOOLS_DATA}\\races')
    p.add_argument('--install', type=Path, metavar='MODS', default=None,
                   help='Mods folder: put each bake in the mod that holds its plugin')
    p.add_argument('--backup', type=Path, default=None,
                   help='Where --install keeps what it replaces (default: beside --out)')
    args = p.parse_args()

    data = Path(args.data or discover_data_dir())
    races = load_races(args.races or data / TOOLS_DATA / 'races')
    wanted = [r.lower() for r in args.race]
    unknown = set(wanted) - {e.lower() for e in races}
    if unknown:
        sys.exit(f"no race config for {', '.join(sorted(unknown))}; have {', '.join(races)}")
    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True)

    skipped = 0
    for edid, cfg in races.items():
        if (wanted and edid.lower() not in wanted) or not cfg.tint_plugin:
            continue
        print(f'{edid} (player plugin {cfg.tint_plugin})')
        result = bake_race(cfg, data, args.out)
        for holder, names in result.baked.items():
            print(f'  {holder}: {len(names)} baked: {", ".join(names)}')
        for line in result.skipped:
            print(f'  SKIPPED {line}')
        skipped += len(result.skipped)

    if args.install:
        backup = args.backup or default_backup(args.out)
        counts = install(args.out, args.install, backup)
        print(f'Installed: {counts}; replaced files are in {backup}')
    print(f'Done. {skipped} skipped.' if skipped else 'Done.')


if __name__ == '__main__':
    main()
