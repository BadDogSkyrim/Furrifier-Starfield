"""Build the Furry Starfield release kits from the mod folders.

    python build_fsf_kit.py [main|npcs|all] [--no-archive] [--keep-stage]

Two downloads:

    main  Furry_Starfield_<version>.7z, a FOMOD: FSF.esm and its archives, the furrifier's data
          (FSFTools, loose), and a choice of player race (Fox, Hyena, Wolf or Human).
    npcs  Furry_Starfield_NPCs_<version>.7z, no FOMOD: FSFNPC.esm and FSFHair.esm with their
          archives, from the furrifier's release run.

Game assets go into "<plugin> - Main.ba2" and "<plugin> - Textures.ba2", made with the Creation
Kit's Archive2 (esplib's writer only does Fallout 4's format). An archive over MAX_ARCHIVE_MB is
split the way vanilla splits its own: "- Textures01.ba2", "- Textures02.ba2"... Baked FaceGen maps
(the NPCs', the presets', the player's) are written uncompressed, as the CK writes them; here they
are compressed to the formats vanilla ships its own in, on the way into the archive. The mod
folders aren't changed.

Each player race's FOMOD folder holds its plugin and "<plugin> - Main.ba2" / "- Textures.ba2": the
FaceGen for the vanilla player records and the presets that plugin overrides.

The FOMOD's ModuleConfig.xml and info.xml are static, in kit/fomod: this script fills the folders
they name and never rewrites them. PNGs and other work files stay out of the kits.
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

from fsftools.texconv import (BATCH, DDPF_RGB, DDS_MAGIC, OFF_BITCOUNT, OFF_FOURCC, OFF_PF_FLAGS,
                              dds_encoding, find_texconv)

DDPF_LUMINANCE = 0x20000

VERSION = '0.5'

MODS = Path(r'C:\Modding\Starfield\Mods')
KITS = Path(r'C:\Modding\Starfield\Kits')
STAGE = KITS / '_stage'
FOMOD_SRC = Path(__file__).resolve().parent / 'kit' / 'fomod'

ARCHIVE2 = Path(r'C:\Steam\steamapps\common\Starfield\Tools\Archive2\Archive2.exe')
SEVEN_ZIP = Path(r'C:\Program Files\7-Zip\7z.exe')
MAX_ARCHIVE_MB = 4000          # vanilla's parts stop at 4 GB

# The main kit.
BASE_MOD = 'FSF'
CORE = 'Core'
# FOMOD option -> (kit folder, plugin). The mod holds the plugin and its FaceGen.
PLAYER_RACES = {
    'Fox': ('Fox', 'FSFPlayer_FOX.esm'),
    'Hyena': ('Hyena', 'FSFPlayer_HYENA.esm'),
    'Wolf': ('Wolf', 'FSFPlayer_WOLF.esm'),
}
PLAYER_MODS = {'Fox': 'FSFPlayer_Fox', 'Hyena': 'FSFPlayer_Hyena', 'Wolf': 'FSFPlayer_Wolf'}

# The NPC kit: the furrifier's release run. Its archives go with FSFNPC.esm, which masters FSFHair.
NPC_MOD = 'FSF_PrebuiltNPC'
NPC_PLUGINS = ['FSFHair.esm', 'FSFNPC.esm']
NPC_ARCHIVE = 'FSFNPC'

TOOLS = 'FSFTools'
MAIN_EXTS = {'.nif', '.mesh', '.dat', '.mat'}
LOOSE_SKIP_EXTS = {'.npz', '.ps1', '.png', '.log', '.bak'}

# The scheme's [run] keys that hold paths on this machine.
RUN_PATHS = ('out', 'log', 'assets')

# Baked FaceGen: the CK writes these uncompressed; vanilla ships them compressed.
FACEGEN_DIR = ('textures', 'actors', 'character', 'facecustomization')
FACE_FORMATS = {'_color': 'BC1_UNORM_SRGB', '_ao': 'BC4_UNORM', '_rough': 'BC4_UNORM'}
UNCOMPRESSED = {('dx10', 29), ('dx10', 28), ('legacy', 8), ('legacy', 32)}


def excluded(rel: Path) -> bool:
    """A path a release never carries: anything in or named xxx..."""
    return any(part.lower().startswith('xxx') for part in rel.parts)


def ships_loose(rel: Path) -> bool:
    """True for a file of the FSFTools tree (path relative to it) that ships."""
    return not excluded(rel) and rel.suffix.lower() not in LOOSE_SKIP_EXTS


def archive_kind(rel: Path):
    """'textures', 'main' or None (not archived) for a file of a mod folder."""
    if excluded(rel) or len(rel.parts) < 2 or rel.parts[0].lower() == TOOLS.lower():
        return None
    ext = rel.suffix.lower()
    if ext == '.dds':
        return 'textures'
    if ext in MAIN_EXTS:
        return 'main'
    return None


def strip_run_paths(text: str):
    """(text, count): the scheme with [run]'s machine paths commented out."""
    out, section, count = [], None, 0
    for line in text.splitlines(keepends=True):
        head = re.match(r'\s*\[([^\]]+)\]', line)
        if head:
            section = head.group(1).strip()
        elif section == 'run' and re.match(rf'\s*({"|".join(RUN_PATHS)})\s*=', line):
            line = '# ' + line
            count += 1
        out.append(line)
    return ''.join(out), count


def face_format(path: Path, root: Path):
    """The format to compress a baked FaceGen map to, or None to ship it as it is."""
    rel = path.relative_to(root)
    parts = tuple(p.lower() for p in rel.parts)
    if parts[:len(FACEGEN_DIR)] != FACEGEN_DIR or path.suffix.lower() != '.dds':
        return None
    stem = path.stem.lower()
    fmt = next((f for suffix, f in FACE_FORMATS.items() if stem.endswith(suffix)), None)
    if fmt is None or dds_encoding(path) not in UNCOMPRESSED:
        return None
    return fmt


# --- staging -----------------------------------------------------------------------------------

def needs_retag(path: Path) -> bool:
    """True for a legacy 8bpp DDS whose pixel format says RGB. That's vanilla's own header for a
    chargen mask, and what the furrifier's tools write, but Archive2 silently leaves such a file
    out of an archive. Flagged LUMINANCE it goes in, as R8_UNORM either way: an archive keeps the
    format, not the header."""
    if path.suffix.lower() != '.dds':
        return False
    with open(path, 'rb') as f:
        head = f.read(148)
    if len(head) < 148 or head[:4] != DDS_MAGIC or head[OFF_FOURCC:OFF_FOURCC + 4] != b'\0\0\0\0':
        return False
    flags, = struct.unpack_from('<I', head, OFF_PF_FLAGS)
    bits, = struct.unpack_from('<I', head, OFF_BITCOUNT)
    return bits == 8 and flags == DDPF_RGB


def stage_file(src: Path, dest: Path) -> bool:
    """Put `src` at `dest`: a hardlink, or a retagged copy (see needs_retag). True if retagged."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if needs_retag(src):
        data = bytearray(src.read_bytes())
        struct.pack_into('<I', data, OFF_PF_FLAGS, DDPF_LUMINANCE)
        dest.write_bytes(bytes(data))
        return True
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)
    return False


def stage_assets(mod: Path, stage: Path, compress: bool):
    """Hardlink the mod's archivable assets into `stage` at their own paths, compressing baked
    FaceGen maps on the way when `compress`. Returns {kind: count}."""
    if stage.exists():
        shutil.rmtree(stage)
    counts = {'main': 0, 'textures': 0, 'compressed': 0, 'retagged': 0, 'left out': 0}
    jobs = {}                               # (folder, format) -> [source]
    for path in sorted(mod.rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(mod)
        kind = archive_kind(rel)
        if kind is None:
            counts['left out'] += 1
            continue
        counts[kind] += 1
        fmt = face_format(path, mod) if compress and kind == 'textures' else None
        if fmt:
            jobs.setdefault((rel.parent, fmt), []).append(path)
        else:
            counts['retagged'] += stage_file(path, stage / rel)
    if jobs:
        counts['compressed'] = compress_faces(jobs, stage)
    return counts


def compress_faces(jobs, stage: Path) -> int:
    texconv = find_texconv()
    if texconv is None:
        sys.exit('texconv.exe not found; set TEXCONV')
    total = sum(len(v) for v in jobs.values())
    done = 0
    for (folder, fmt), sources in jobs.items():
        out = stage / folder
        out.mkdir(parents=True, exist_ok=True)
        for i in range(0, len(sources), BATCH):
            batch = sources[i:i + BATCH]
            # -srgb on both sides: no gamma conversion, the colour map stays the colour it was.
            cmd = [texconv, '-nologo', '-y', '-dx10', '-srgb', '-f', fmt, '-o', str(out),
                   *(str(s) for s in batch)]
            result = subprocess.run(cmd, capture_output=True, text=True)
            missing = [s for s in batch if not (out / s.name).is_file()]
            if result.returncode or missing:
                sys.exit(f'texconv failed on {len(missing)} of {len(batch)} in {out}:\n'
                         f'{result.stdout}{result.stderr}')
            done += len(batch)
            print(f'\r  compressing FaceGen maps: {done}/{total}', end='', flush=True)
    print()
    return total


# --- packing -----------------------------------------------------------------------------------

def archive2(folders, archive: Path, fmt: str, root: Path):
    """Pack `folders` (under `root`) into `archive` with Archive2, splitting past MAX_ARCHIVE_MB."""
    listing = archive.with_suffix('.txt')
    cmd = [str(ARCHIVE2), ','.join(str(f) for f in folders), f'-create={archive}',
           f'-format={fmt}', f'-root={root}', '-compression=Default',
           f'-maxSizeMB={MAX_ARCHIVE_MB}', f'-outputOrderingFile={listing}', '-quiet']
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode:
        sys.exit(f'Archive2 failed on {archive.name}:\n{result.stdout}{result.stderr}')
    # Archive2 leaves out a file it can't read without saying so: count what went in.
    packed = {line.strip().lower().replace('\\', '/') for line in
              listing.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()}
    listing.unlink()
    staged = {p.relative_to(root).as_posix().lower() for f in folders for p in f.rglob('*')
              if p.is_file()}
    lost = sorted(staged - packed)
    if lost:
        sys.exit(f'Archive2 left {len(lost)} of {len(staged)} files out of {archive.name}, '
                 f'such as {lost[:5]}')


def pack(stage: Path, dest: Path, stem: str):
    """The stage's Textures folder into "<stem> - Textures.ba2", everything else into
    "<stem> - Main.ba2". Returns the archives written."""
    dest.mkdir(parents=True, exist_ok=True)
    tops = sorted(p for p in stage.iterdir() if p.is_dir())
    textures = [p for p in tops if p.name.lower() == 'textures']
    general = [p for p in tops if p.name.lower() != 'textures']
    if general:
        archive2(general, dest / f'{stem} - Main.ba2', 'General', stage)
    if textures:
        archive2(textures, dest / f'{stem} - Textures.ba2', 'DDS', stage)
    return sorted(dest.glob(f'{stem} - *.ba2'))


def copy_tools(src: Path, dest: Path) -> int:
    """The FSFTools tree's shipping files, loose, with the scheme's machine paths taken out."""
    n = 0
    for path in sorted(src.rglob('*')):
        rel = path.relative_to(src)
        if not path.is_file() or not ships_loose(rel):
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if rel.as_posix().lower() == 'furrify/scheme.toml':
            text, count = strip_run_paths(path.read_text(encoding='utf-8'))
            with open(target, 'w', encoding='utf-8', newline='') as f:
                f.write(text)
            print(f'  scheme.toml: {count} machine path(s) commented out')
        else:
            shutil.copy2(path, target)
        n += 1
    return n


def fresh(folder: Path):
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)


def report(archives):
    for a in archives:
        print(f'  {a.stat().st_size / 2**20:9.1f} MB  {a.name}')


# --- kits --------------------------------------------------------------------------------------

def build_main(keep_stage: bool) -> Path:
    kit = KITS / 'Furry_Starfield'
    print(f'=== {kit}')
    fresh(kit)
    shutil.copytree(FOMOD_SRC, kit / 'fomod')

    base = MODS / BASE_MOD
    core = kit / CORE
    stage = STAGE / BASE_MOD
    counts = stage_assets(base, stage, compress=True)
    print(f'  {BASE_MOD}: {counts}')
    report(pack(stage, core, Path(BASE_MOD).stem))
    shutil.copy2(base / 'FSF.esm', core / 'FSF.esm')
    print(f'  {TOOLS}: {copy_tools(base / TOOLS, core / TOOLS)} files')
    if not keep_stage:
        shutil.rmtree(stage)

    # A race folder: its plugin, and its own archives (the player and preset FaceGen it bakes),
    # named after the plugin so the game loads them with it.
    for option, (folder, plugin) in PLAYER_RACES.items():
        mod = MODS / PLAYER_MODS[option]
        stage = STAGE / PLAYER_MODS[option]
        counts = stage_assets(mod, stage, compress=True)
        stray = counts['left out'] - 1            # the plugin itself is never archived
        if stray:
            others = [p for p in mod.rglob('*') if p.is_file() and p.name != plugin
                      and archive_kind(p.relative_to(mod)) is None]
            sys.exit(f'{mod} has {stray} file(s) this kit would leave out, such as {others[:3]}')
        print(f'  {option}: {counts}')
        dest = kit / folder
        dest.mkdir()
        if stage.exists():
            report(pack(stage, dest, Path(plugin).stem))
            if not keep_stage:
                shutil.rmtree(stage)
        shutil.copy2(mod / plugin, dest / plugin)
    return kit


def build_npcs(keep_stage: bool) -> Path:
    kit = KITS / 'Furry_Starfield_NPCs'
    print(f'=== {kit}')
    fresh(kit)
    mod = MODS / NPC_MOD
    stage = STAGE / NPC_MOD
    counts = stage_assets(mod, stage, compress=True)
    print(f'  {NPC_MOD}: {counts}')
    report(pack(stage, kit, NPC_ARCHIVE))
    for plugin in NPC_PLUGINS:
        shutil.copy2(mod / plugin, kit / plugin)
    print(f'  {TOOLS}: {copy_tools(mod / TOOLS, kit / TOOLS)} files')
    if not keep_stage:
        shutil.rmtree(stage)
    return kit


def seven_zip(kit: Path, name: str):
    out = KITS / name
    if out.exists():
        out.unlink()
    print(f'  7z {out.name} ...')
    result = subprocess.run([str(SEVEN_ZIP), 'a', '-t7z', '-mx=5', '-mmt=on', str(out), '*'],
                            cwd=kit, capture_output=True, text=True)
    if result.returncode:
        sys.exit(f'7z failed:\n{result.stdout}{result.stderr}')
    print(f'  {out.stat().st_size / 2**20:9.1f} MB  {out.name}')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('which', nargs='?', default='all', choices=['main', 'npcs', 'all'])
    p.add_argument('--no-archive', action='store_true', help="build the kit folders, but no .7z")
    p.add_argument('--keep-stage', action='store_true', help=f"keep {STAGE} afterwards, to look at")
    args = p.parse_args()
    for tool in (ARCHIVE2, SEVEN_ZIP):
        if not tool.is_file():
            sys.exit(f'{tool} not found')
    start = time.perf_counter()
    if args.which in ('main', 'all'):
        kit = build_main(args.keep_stage)
        if not args.no_archive:
            seven_zip(kit, f'Furry_Starfield_{VERSION}.7z')
    if args.which in ('npcs', 'all'):
        kit = build_npcs(args.keep_stage)
        if not args.no_archive:
            seven_zip(kit, f'Furry_Starfield_NPCs_{VERSION}.7z')
    print(f'Done in {time.perf_counter() - start:.0f}s')


if __name__ == '__main__':
    main()
