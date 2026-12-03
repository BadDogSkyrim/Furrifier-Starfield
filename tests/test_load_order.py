"""fsftools.load_order: the one way every tool reads the load order and its winning records.

The plugins are tiny ones built here with esplib, in Fallout 4's record format (esplib has no
Starfield writer): load order and overrides work the same way.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from esplib import Plugin, Record  # noqa: E402
from esplib.utils import FormID  # noqa: E402

from fsftools import load_order as lo  # noqa: E402


def _write(d: Path, name, masters, race_mark=None, is_esm=True):
    p = Plugin.new_plugin(str(d / name), masters=masters, game='fo4', is_esm=is_esm)
    if race_mark is not None:
        if masters:
            rec = Record('RACE', FormID(0x000800))      # an override, in master 0's slot
            rec.add_subrecord('EDID', 'RCTestRace')
            p.add_record(rec)
        else:
            rec = p.new_record('RACE', 'RCTestRace', form_id=0x800)
        rec.add_subrecord('FCTP', race_mark.encode('utf-8') + b'\0')
    p.save_as(str(d / name))


def _mark(rec):
    return rec.get_subrecord('FCTP').data.rstrip(b'\0').decode()


def test_the_active_order(tmp_path):
    for name in ('Constellation.esm', 'ShatteredSpace.esm', 'CC1.esm', 'Mod.esm', 'Disabled.esm', 'Late.esm'):
        (tmp_path / name).write_bytes(b'')
    ccc = tmp_path / 'Starfield.ccc'
    ccc.write_text('CC1.esm\nCCMissing.esm\n', encoding='utf-8')
    txt = tmp_path / 'Plugins.txt'
    txt.write_bytes(b'# comment\r\n*Mod.esm\r\nDisabled.esm\r\n*NotDeployed.esm\r\n*cc1.ESM\r\n*Late.esm\r\n')

    order = lo.active_order(tmp_path, plugins_txt=txt, ccc_file=ccc)

    assert order == ['Starfield.esm', 'ShatteredSpace.esm', 'Constellation.esm', 'CC1.esm', 'Mod.esm', 'Late.esm'], \
        "Starfield.esm always; the official masters in xEdit's order, the CC list, then Plugins.txt's " \
        "active entries; only plugins that are there, each once whatever its case"


def test_a_missing_plugins_txt_is_an_error(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        lo.active_order(tmp_path, plugins_txt=tmp_path / 'nope.txt', ccc_file='')


def test_a_plugins_order_is_its_masters_recursively(tmp_path):
    _write(tmp_path, 'RCMaster.esm', [])
    _write(tmp_path, 'RCMod.esm', ['RCMaster.esm'])
    _write(tmp_path, 'RCPatch.esp', ['RCMod.esm'], is_esm=False)      # names only the mod

    assert lo.order_for_plugin(tmp_path, 'RCPatch.esp') == ['RCMaster.esm', 'RCMod.esm', 'RCPatch.esp']
    assert lo.order_for_plugin([tmp_path], str(tmp_path / 'RCPatch.esp'))[-1] == 'RCPatch.esp', \
        "a plugin may be named by its path"


def test_the_last_override_wins_once(tmp_path):
    _write(tmp_path, 'RCMaster.esm', [], 'master')
    _write(tmp_path, 'RCMod.esm', ['RCMaster.esm'], 'mod')
    _write(tmp_path, 'RCOther.esm', ['RCMaster.esm'], 'other')
    order = ['RCMaster.esm', 'RCMod.esm', 'RCOther.esm']

    plugins = lo.load_plugins(tmp_path, order)

    races = lo.winning_records(plugins, 'RACE')
    assert [_mark(r) for r in races] == ['other'], "one winner per record, the last override"
    assert _mark(lo.find_race(plugins, 'RCTestRace')) == 'other'
    assert lo.find_race(plugins, 'NoSuchRace') is None
    assert lo.winning_records(plugins, 'RACE', []) == [], "an order limits which plugins are read"
    assert [_mark(r) for r in lo.winning_records(plugins, 'RACE', order[:1])] == ['other'], \
        "a record found in one is still its winning copy"


def test_a_new_race_later_in_the_order_wins_its_editorid(tmp_path):
    """Two plugins defining their own race under one EditorID: the later one, as the game's
    lookups find it."""
    _write(tmp_path, 'A.esm', [], 'a')
    _write(tmp_path, 'B.esm', [], 'b')
    assert _mark(lo.find_race(lo.load_plugins(tmp_path, ['A.esm', 'B.esm']), 'RCTestRace')) == 'b'


def test_a_plugin_that_cant_be_loaded_is_reported(tmp_path):
    _write(tmp_path, 'RCMaster.esm', [], 'master')
    missing = []

    plugins = lo.load_plugins(tmp_path, ['RCMaster.esm', 'Gone.esm'], missing=missing.append)

    assert missing == ['Gone.esm']
    assert lo.find_race(plugins, 'RCTestRace') is not None, "the rest still loads"


def test_a_fallback_folder_supplies_plugins_data_lacks(tmp_path):
    data, own = tmp_path / 'Data', tmp_path / 'own'
    data.mkdir()
    own.mkdir()
    _write(own, 'RCMaster.esm', [], 'master')
    plugins = lo.load_plugins(data, ['RCMaster.esm'], fallback_dir=own)
    assert lo.find_race(plugins, 'RCTestRace') is not None
