"""OutputPlugin: one master list, one numbering, for everything written into a plugin."""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools.output_plugin import OutputPlugin  # noqa: E402

KINDS = {'starfield.esm': 'full', 'fsf.esm': 'full', 'dlc.esm': 'full', 'tiny.esm': 'small',
         'mid.esm': 'medium'}


@pytest.fixture(autouse=True)
def kinds(monkeypatch):
    from fsftools import formids
    monkeypatch.setattr(formids, 'master_kind', lambda name, plugins: KINDS[name.lower()])


def new(own_refs=None):
    return OutputPlugin.new(None, object(), ['Starfield.esm', 'FSF.esm'], 'tests', own_refs=own_refs)


def record(sig, value, *subs):
    from esplib import Record
    from esplib.utils import FormID
    rec = Record(sig, FormID(value))
    for s, data in subs:
        rec.add_subrecord(s, data)
    return rec


def test_masters_are_numbered_by_kind():
    out = new()
    assert out.add_master('Tiny.esm') == 2
    assert out.add_master('Mid.esm') == 3
    assert out.add_master('DLC.esm') == 4
    assert out.add_master('tiny.ESM') == 2, 'a master is matched whatever its case'
    assert out.at(2, 0x801) == 0xFE000801
    assert out.at(3, 0x1234) == 0xFD001234
    assert out.at(4, 0x1234) == 0x02001234, 'the third full master'
    assert out.own(0x900) == 0xFE001900, 'FE + the count of small masters'


def test_a_refused_record_takes_back_its_masters():
    out = new()
    with pytest.raises(ValueError):
        with out.tentative():
            out.add_master('DLC.esm')
            raise ValueError('refused')
    assert out.masters == ['Starfield.esm', 'FSF.esm']
    with out.tentative():
        out.add_master('DLC.esm')
    assert out.masters == ['Starfield.esm', 'FSF.esm', 'DLC.esm']


def test_a_small_master_after_own_references_is_refused():
    """The crowd's references to its own records would point at nothing."""
    out = new()
    out.own(0x800)
    out.add_master('DLC.esm')                     # a full master moves nothing
    with pytest.raises(RuntimeError, match='Tiny.esm'):
        out.add_master('Tiny.esm')
    assert 'Tiny.esm' not in out.masters


def test_a_small_master_moves_own_records_it_knows_the_references_to():
    out = new(own_refs=('RNAM',))
    flst = record('FLST', out.own(0x802))
    hdpt = record('HDPT', out.own(0x801), ('RNAM', struct.pack('<I', out.own(0x802))),
                  ('TNAM', struct.pack('<I', 0x00012345)))
    out.add_record(flst)
    out.add_record(hdpt)
    out.add_master('Tiny.esm')
    assert (int(hdpt.form_id.value), int(flst.form_id.value)) == (0xFE001801, 0xFE001802)
    assert struct.unpack('<I', hdpt.get_subrecord('RNAM').data)[0] == 0xFE001802
    assert struct.unpack('<I', hdpt.get_subrecord('TNAM').data)[0] == 0x00012345


def test_a_record_outside_the_masters_is_refused():
    from types import SimpleNamespace
    out = new()
    source = OutputPlugin.new(Path('Other.esm'), object(), ['Starfield.esm', 'DLC.esm'], 'tests').plugin
    rec = SimpleNamespace(form_id=SimpleNamespace(value=0x01000900), plugin=source, editor_id='X')
    with pytest.raises(ValueError, match='DLC.esm'):
        out.ref_to(rec)
    out.add_master('DLC.esm')
    assert out.ref_to(rec) == 0x02000900


def test_saved_whole_with_the_starfield_light_flag(tmp_path):
    out = new()
    out.add_record(record('FLST', 0, ('EDID', b'X\0')))
    out.save(tmp_path / 'Out.esm')
    data = (tmp_path / 'Out.esm').read_bytes()
    assert struct.unpack_from('<I', data, 8)[0] & 0x301 == 0x101


def test_a_light_plugin_out_of_room_is_not_saved(tmp_path):
    out = new()
    out.plugin.header.next_object_id = 0x1001       # past FFF
    with pytest.raises(ValueError, match='light plugin'):
        out.save(tmp_path / 'Out.esm')
    assert not (tmp_path / 'Out.esm').exists()
