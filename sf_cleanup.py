"""Find the files in a mod folder that nothing uses, and clear them out.

    python sf_cleanup.py C:\\...\\Mods\\FSF                   report only
    python sf_cleanup.py C:\\...\\Mods\\FSF --move            move them out of the mod
    python sf_cleanup.py C:\\...\\Mods\\FSF_test --delete     delete them
    python sf_cleanup.py C:\\...\\Mods\\FSF --put-back DIR    undo a --move

Used means reached from an active plugin, through nifs and materials, or loaded by the game under a
name it makes up itself: FCT masks, _thin / _overweight / _facebones nifs, and the faces of NPCs the
folder's plugins have. Only nif, mesh, mat, dds and morph.dat files are judged. PNGs and everything
else stay where they are.

Only active plugins count. If an inactive plugin uses some of the files, the report says so, and
--move and --delete stop unless you add --ignore-inactive.

--move puts the files in an "Unused" folder beside the Mods folder, each at its own path. The mod must
be the one deployed. Deploy again in Vortex afterwards: until then the files are still in Data.
"""
import argparse
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import fsftools  # noqa: F401 -- puts esplib and pyn on the path
from fsftools.errors import FurrifyError


def mb(n) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


def group(rel: str) -> str:
    """The folder a file is counted under in the summary."""
    parts = rel.split('\\')[:-1]
    if parts[0] == 'geometries' and len(parts) > 1 and len(parts[1]) == 20:
        return 'geometries\\(generated names)'
    return '\\'.join(parts[:4])


def write_list(result, folder: Path, path: Path):
    wanted = {}
    for plugin, rels in result.inactive.items():
        for r in rels:
            wanted.setdefault(r, []).append(os.path.relpath(plugin, folder.parent))
    lines = [f"Files in {folder} that nothing uses, {datetime.now():%Y-%m-%d %H:%M}",
             f"Active plugins followed: {', '.join(result.active)}", '']
    for r in result.unused:
        note = f"   <- used by {', '.join(wanted[r])} (inactive)" if r in wanted else ''
        lines.append(f"{os.path.getsize(result.files.own[r]):>12,}  {r}{note}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def report(result, folder: Path, listing: Path):
    total = result.files.own
    print(f"\n{folder}: {len(total)} files checked, {len(result.unused)} unused "
          f"({mb(result.size())} of {mb(result.size(total))})")
    for ext in ('.nif', '.mesh', '.dat', '.mat', '.dds'):
        rels = [r for r in result.unused if r.endswith(ext)]
        if rels:
            print(f"  {ext:6}{len(rels):7} {mb(result.size(rels)):>10}")
    count, size = Counter(), Counter()
    for r in result.unused:
        count[group(r)] += 1
        size[group(r)] += result.size([r])
    if count:
        print("\nLargest folders:")
        for g, n in size.most_common(12):
            print(f"  {mb(n):>10} {count[g]:6}  {g}")
    for w in result.warnings:
        print(f"\nWARNING: {w}")
    for plugin, rels in result.inactive.items():
        print(f"\nWARNING: {os.path.relpath(plugin, folder.parent)} isn't active, and it uses {len(rels)} of the files "
              f"called unused ({mb(result.size(rels))}), such as {rels[0]}")
    print(f"\nFull list: {listing}")


def run(args) -> int:
    from fsftools import cleanup
    from fsftools.plugin_loader import discover_data_dir
    folder = Path(args.folder).resolve()
    if args.put_back:
        print(f"{cleanup.put_back(args.put_back, folder)} files put back in {folder}")
        return 0
    data = Path(args.data) if args.data else discover_data_dir()
    stamp = f"{folder.name} {datetime.now():%Y-%m-%d %H%M%S}"
    unused = Path(args.to).resolve() if args.to else folder.parent.parent / 'Unused'
    if unused == folder.parent or folder.parent in unused.parents:
        raise FurrifyError(f"--to {unused} is inside the Mods folder, where Vortex would take it for a mod")
    result = cleanup.find_unused(folder, data, args.assets, args.plugins_txt, args.ccc, say=print)
    listing = unused / f"{stamp}.txt"
    write_list(result, folder, listing)
    report(result, folder, listing)
    if not (args.move or args.delete) or not result.unused:
        return 0
    if result.inactive and not args.ignore_inactive:
        raise FurrifyError("nothing was removed: an inactive plugin uses some of these files (see above). Activate "
                           "it and deploy, or add --ignore-inactive")
    if args.move:
        to = cleanup.move_out(result, folder, unused / stamp)
        print(f"\nMoved to {to}\nTo undo: python sf_cleanup.py \"{folder}\" --put-back \"{to}\"")
    else:
        cleanup.delete(result, folder)
        print(f"\nDeleted {len(result.unused)} files")
    print("Deploy in Vortex now, so Data loses them too.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', help="the mod's folder")
    what = ap.add_mutually_exclusive_group()
    what.add_argument('--move', action='store_true', help='move the unused files out of the mod')
    what.add_argument('--delete', action='store_true', help='delete the unused files')
    what.add_argument('--put-back', metavar='DIR', help='move the files of an earlier --move back')
    ap.add_argument('--to', metavar='DIR', help='where lists and moved files go (default: Unused, beside the Mods folder)')
    ap.add_argument('--ignore-inactive', action='store_true',
                    help='remove files even if an inactive plugin uses them')
    ap.add_argument('--assets', metavar='DIR',
                    help="unpacked game assets: a file at the same path as one of these is kept (materials need this; "
                         "the game's archives don't list them)")
    ap.add_argument('--data', metavar='DIR', help='game Data folder (default: found from the install)')
    ap.add_argument('--plugins-txt', metavar='FILE', help="load order (default: the game's Plugins.txt)")
    ap.add_argument('--ccc', metavar='FILE', help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        return run(args)
    except (ValueError, OSError) as e:      # FurrifyError and its kin: a mistake to fix, one line
        print(f"\nERROR: {e}")
        return 2


if __name__ == '__main__':
    sys.exit(main())
