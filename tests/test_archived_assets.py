"""The furrifier on an installed kit: FSF's files are in its BA2s, not loose. A run reading them
from the archives must make exactly what the same run makes from loose files.

The packed copy of the snapshot is made by the kit builder's own staging and packing, with the
Starfield CK's Archive2, and kept in tests/out/packed_fsf until the snapshot changes."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.fsfdata import BUILTIN, RACES, SCHEME, SNAPSHOT, TEST_PLUGIN, game_data  # noqa: E402

PACKED = ROOT / 'tests' / 'out' / 'packed_fsf'
PACKED_VIEW = ROOT / 'tests' / 'out' / 'packed_view'
MARKER = PACKED / 'snapshot.txt'
NPCS = ['MQ105_IssaEklund', 'EncCitizenFaceM01_Rough_AltFace']


def snapshot_stamp() -> str:
    m = SNAPSHOT / 'MANIFEST.txt'
    return f'{m.stat().st_mtime_ns} {m.stat().st_size}'


def packed_snapshot() -> Path:
    """The snapshot with its assets in "FSF - Main.ba2" and "FSF - Textures.ba2"."""
    import build_fsf_kit as kit
    if not kit.ARCHIVE2.is_file():
        pytest.skip("Archive2 isn't installed (the Starfield Creation Kit's Tools)")
    if MARKER.is_file() and MARKER.read_text() == snapshot_stamp():
        return PACKED
    if PACKED.exists():
        shutil.rmtree(PACKED)
    stage = ROOT / 'tests' / 'out' / 'packed_stage'
    kit.stage_assets(SNAPSHOT, stage, compress=False)
    kit.pack(stage, PACKED, 'FSF')
    shutil.rmtree(stage)
    for f in SNAPSHOT.iterdir():
        if f.suffix.lower() in ('.esm', '.esp', '.esl') or f.name == 'overlay.toml':
            os.link(f, PACKED / f.name)
    MARKER.write_text(snapshot_stamp())
    return PACKED


def packed_data() -> Path:
    """The game's Data with the packed snapshot over it, as game_data() has the loose one."""
    from fsftools.overlay import merged_view
    from fsftools.plugin_loader import discover_data_dir
    view = merged_view(discover_data_dir(), packed_snapshot(), where=PACKED_VIEW)
    linked = view / TEST_PLUGIN.name
    if TEST_PLUGIN.is_file() and not linked.exists():
        os.link(TEST_PLUGIN, linked)
    return view


def furrify(data: Path, out: Path, flags) -> str:
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(out / 'FSFNPC_test.esm'), '--scheme', str(SCHEME), '--builtin', str(BUILTIN),
           '--races', str(RACES), '--no-hair', '--no-keep-hair', *flags]
    for n in NPCS:
        cmd += ['--only', n]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def written(out: Path) -> dict:
    return {p.relative_to(out).as_posix().lower(): p.read_bytes()
            for p in out.rglob('*') if p.is_file() and p.suffix.lower() != '.log'}


def packed_view_checked() -> Path:
    packed = packed_data()
    assert not list(packed.glob('Meshes/Actors/FSFCanine/**/*.nif')), \
        "the packed view has FSF's meshes loose: it isn't testing the archives"
    return packed


def test_a_run_from_the_archives_makes_what_a_run_from_loose_files_makes(tmp_path):
    """A plain run with the crowds: the race checks, tint textures, crowd heads and ruffs."""
    packed = packed_view_checked()
    loose_log = furrify(game_data(), tmp_path / 'loose', ['--crowd-test'])
    packed_log = furrify(packed, tmp_path / 'packed', ['--crowd-test'])
    loose, packed_out = written(tmp_path / 'loose'), written(tmp_path / 'packed')
    assert sorted(packed_out) == sorted(loose), (loose_log, packed_log)
    differ = sorted(k for k in loose if loose[k] != packed_out[k])
    assert not differ, differ


def bake(data: Path, out: Path) -> dict:
    """The FaceGen of FSFTest.esm's NPCs, as test_facegen_npcs bakes them."""
    from esplib import Plugin
    from fsftools import facegen, game_files
    from fsftools.config import load_races
    from fsftools.furrify_npc import change_from_npc
    from fsftools.load_order import load_plugins, order_for_plugin
    from fsftools.race_data import RaceAppearance, avm_index, race_avm, tint_plugin_path
    from tests.make_test_plugin import NPCS as TEST_NPCS
    order = order_for_plugin(data, 'FSFTest.esm')
    plugins = load_plugins(data, order)
    game_files.use(data, order)
    base = avm_index(plugins, order)
    appearances = {}
    for edid, cfg in load_races(RACES).items():
        tint = Plugin.load(str(tint_plugin_path(cfg.tint_plugin, data)), only_signatures={'AVMD'})
        appearances[edid] = RaceAppearance(cfg, plugins, race_avm(base, tint), data)
    changes = [change_from_npc(plugins.get_record_by_edid('NPC_', npc[0]), plugins) for npc in TEST_NPCS]
    count, problems = facegen.bake_all(changes, appearances, plugins, data, out, log=lambda *a: None)
    assert count == len(changes) and not problems, problems
    return written(out)


def test_facegen_from_the_archives_is_facegen_from_loose_files(tmp_path):
    packed = packed_view_checked()
    loose = bake(game_data(), tmp_path / 'loose')
    packed_out = bake(packed, tmp_path / 'packed')
    from fsftools import game_files
    cache = game_files.get(packed)._cache
    extracted = {p.suffix.lower() for p in cache.rglob('*') if p.is_file()} if cache else set()
    assert {'.nif', '.mesh', '.dds'} <= extracted, f"the bake read only {extracted} from the archives"
    assert any('facecustomization' in k for k in loose), "nothing was baked"
    assert sorted(packed_out) == sorted(loose)
    differ = sorted(k for k in loose if loose[k] != packed_out[k])
    assert not differ, differ
