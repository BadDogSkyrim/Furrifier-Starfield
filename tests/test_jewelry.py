"""Jewelry: a furrified NPC's vanilla jewelry piece (HDPT type 7) is swapped for the race's furry
copy, named by the race TOML's jewelry_prefix as the hair stage names fitted hair
(Human_Female_Jewelry_Hoops_F -> FSFCanine_Female_Jewelry_Hoops_F). A piece with no copy is dropped
and counted in the run's report; a race with no prefix drops jewelry, as before.

The unit tests use fake records. The run tests use the tests' FSF.esm, which has no furry jewelry:
there, jewelry_prefix = "Human" makes each vanilla piece its own copy, which takes the whole path
into the written plugin; "FSFCanine" finds no copy.
"""
import re
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools.config import load_races  # noqa: E402
from fsftools.furrify_npc import NpcChange, npc_jewelry  # noqa: E402
from tests.test_keep_hair import Plugins, Rec, Sub, hdpt  # noqa: E402

PARTS = {1: hdpt('Human_Female_Head', 1), 2: hdpt('Human_Female_Jewelry_Hoops_F', 7),
         3: hdpt('FSFCanine_Female_Jewelry_Hoops_F', 7), 4: hdpt('Human_Female_Jewelry_Septum_01_F', 7),
         5: hdpt('Human_Female_Jewelry_Bridge_01_F', 7), 6: hdpt('FSFCanine_Female_Jewelry_Bridge_01_F', 3),
         7: hdpt('Human_Female_Hair_Bob', 3), 8: hdpt('FSFCanine_Female_Jewelry_Septum_02_F', 7)}


def wearing(*ids):
    return Rec('SomeNPC', [Sub('PNAM', struct.pack('<I', i)) for i in ids])


def names(parts):
    return [p.editor_id for p in parts]


def test_a_piece_with_a_furry_copy_is_swapped_for_it():
    worn, dropped = npc_jewelry(wearing(1, 2, 7), Plugins(PARTS), 'FSFCanine')
    assert names(worn) == ['FSFCanine_Female_Jewelry_Hoops_F'], 'only the jewelry; the head and hair are not its business'
    assert dropped == []


def test_a_piece_with_no_copy_is_dropped_and_named():
    worn, dropped = npc_jewelry(wearing(4), Plugins(PARTS), 'FSFCanine')
    assert worn == []
    assert dropped == [('Human_Female_Jewelry_Septum_01_F', None)], 'None: no copy, not a mistake'


def test_a_copy_that_isnt_jewelry_is_not_worn_and_says_why():
    worn, dropped = npc_jewelry(wearing(5), Plugins(PARTS), 'FSFCanine')
    assert worn == []
    [(piece, why)] = dropped
    assert piece == 'Human_Female_Jewelry_Bridge_01_F'
    assert 'FSFCanine_Female_Jewelry_Bridge_01_F' in why and 'type 3' in why, why


def test_a_piece_that_is_already_the_races_is_kept():
    """A piece already carrying the prefix (another furry mod's NPC) isn't prefixed twice."""
    worn, dropped = npc_jewelry(wearing(8), Plugins(PARTS), 'FSFCanine')
    assert names(worn) == ['FSFCanine_Female_Jewelry_Septum_02_F'] and dropped == []


def test_no_prefix_wears_nothing_and_reports_nothing():
    assert npc_jewelry(wearing(2, 4), Plugins(PARTS), None) == ([], [])


def test_the_prefix_is_read_from_race(tmp_path):
    folder = tmp_path / 'races'
    folder.mkdir()
    (folder / 'r.toml').write_text('[race]\neditorid = "R"\nplugin = "p.esm"\njewelry_prefix = "FSFCanine"\n',
                                   encoding='utf-8')
    (folder / 's.toml').write_text('[race]\neditorid = "S"\nplugin = "p.esm"\njewelry_prefix = ["FSFCanine"]\n',
                                   encoding='utf-8')
    races = load_races(folder)
    assert races['R'].jewelry_prefix == 'FSFCanine' and races['R'].problems == []
    assert races['S'].jewelry_prefix is None
    assert any('jewelry_prefix' in p for p in races['S'].problems), races['S'].problems


def test_the_report_counts_dropped_pieces(capsys):
    from sf_furrify import report_jewelry
    a, b, c = (NpcChange(n, None, 'FEMALE', 'R') for n in 'abc')
    a.dropped_jewelry = [('Human_Female_Jewelry_Septum_01_F', None)]
    b.dropped_jewelry = [('Human_Female_Jewelry_Septum_01_F', None)]
    c.dropped_jewelry = [('Human_Female_Jewelry_Bridge_01_F', 'FSFCanine_Female_Jewelry_Bridge_01_F is type 3')]
    report_jewelry([a, b, c])
    out = capsys.readouterr().out
    assert re.search(r'INFO: 2 jewelry pieces dropped.*Human_Female_Jewelry_Septum_01_F \(2\)', out), out
    assert re.search(r'WARN.*Human_Female_Jewelry_Bridge_01_F.*type 3', out), out


# ----- a run on the tests' data ------------------------------------------------------------------

ISSA, ROUGH = 'MQ105_IssaEklund', 'EncCitizenFaceM01_Rough_AltFace'
HOOPS, GAUGE = 'Human_Female_Jewelry_Hoops_F', 'Human_Male_Jewelry_Lobe_Gauge_M'


def races_with(tmp: Path, line: str) -> Path:
    """The test races with `line` added to each [race] table."""
    from tests.test_scars import races_with_scars
    folder = races_with_scars(tmp, '')
    for toml in folder.glob('*.toml'):
        text = toml.read_text(encoding='utf-8').replace('\n[scars]\n', '\n')
        toml.write_text(text.replace('[race]\n', f'[race]\n{line}\n', 1), encoding='utf-8')
    return folder


@pytest.fixture(scope='module')
def run(tmp_path_factory):
    from tests.fsfdata import game_data
    from tests.test_scars import furrify
    data = game_data()

    def go(name, line):
        tmp = tmp_path_factory.mktemp(name)
        npcs, log = furrify(data, races_with(tmp, line), tmp / f'{name}.esm', ISSA, ROUGH)
        return npcs, log, data
    return go


def parts_of(npcs, data):
    """{NPC: the EditorIDs of its type 7 parts}. The output's masters are Starfield.esm and FSF.esm."""
    from fsftools import records
    from fsftools.load_order import load_plugins, order_for_plugin
    plugins = load_plugins(data, order_for_plugin(data, 'FSF.esm'), groups=['HDPT'])
    tables = {name: {int(h.form_id.value) & 0xFFFFFF: h
                     for h in plugins.get_plugin(name).get_records_by_signature('HDPT')}
              for name in ('Starfield.esm', 'FSF.esm')}
    out = {}
    for edid, npc in npcs.items():
        masters = list(npc.plugin.header.masters)
        assert masters == ['Starfield.esm', 'FSF.esm'], masters
        ids = [int(getattr(s.get_form_id(0), 'value', s.get_form_id(0))) for s in npc.get_subrecords('PNAM')]
        found = [tables[masters[i >> 24]].get(i & 0xFFFFFF) for i in ids]
        assert None not in found, edid
        out[edid] = [p.editor_id for p in found if records.part_type(p) == 7]
    return out


def test_a_run_swaps_each_piece_for_its_copy(run):
    npcs, log, data = run('human', 'jewelry_prefix = "Human"')
    assert parts_of(npcs, data) == {ISSA: [HOOPS], ROUGH: [GAUGE]}
    assert 'jewelry' not in log.lower(), log


def test_a_run_drops_pieces_with_no_copy_and_lists_them(run):
    npcs, log, data = run('canine', 'jewelry_prefix = "FSFCanine"')
    assert parts_of(npcs, data) == {ISSA: [], ROUGH: []}
    assert re.search(rf'INFO: 2 jewelry pieces dropped.*{HOOPS} \(1\).*{GAUGE} \(1\)', log), log


def test_a_run_without_a_prefix_drops_jewelry_quietly(run):
    npcs, log, data = run('none', '')
    assert parts_of(npcs, data) == {ISSA: [], ROUGH: []}
    assert 'jewelry' not in log.lower(), log
