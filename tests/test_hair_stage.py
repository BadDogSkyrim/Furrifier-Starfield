"""The furrifier's hair stage (sf_furrify --hair-only): which hairs, the records, reruns."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.hair_stage import fitted_edid, made_for, race_list_edid, wants  # noqa: E402
from tests import tt  # noqa: E402
from tests.fsfdata import BUILTIN, RACES, SCHEME, game_data, with_kinds  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class R:
    def __init__(self, edid):
        self.editor_id = edid


def test_wants_takes_globs_in_any_case():
    assert wants('Human_Female_Hair_Bob', [], [])
    assert wants('Human_Female_Hair_Bob', ['human_*_hair_b*'], [])
    assert not wants('Human_Female_Hair_Mullet', ['Human_*_Hair_B*'], [])
    assert not wants('Human_Female_Hair_Bob', [], ['*_Bob'])
    assert not wants('Human_Female_Hair_Bob', ['*'], ['*bob']), 'exclude wins'


def test_fitted_names():
    assert fitted_edid('Human_Female_Hair_Bob', 'FSFCanine') == 'FSFCanine_Female_Hair_Bob'
    assert fitted_edid('ModHair_Spiky', 'FSFCanine') == 'FSFCanine_ModHair_Spiky'


def test_a_hair_named_for_a_head_is_made_for_it():
    heads = {'FSFCanine', 'FSFFoxChild'}
    assert made_for('FSFCanine_Male_Hair_Bob', heads)
    assert made_for('fsfcanine_Male_Hair_Bob', heads), 'EditorIDs match in any case'
    assert made_for('FSFFoxChild_Male_Child_Hair_Bob', heads)
    assert not made_for('Human_Male_Hair_Bob', heads)
    assert not made_for('FSFCanines_Hair', heads)


def test_race_list_is_named_for_its_races_unless_all():
    fox, hyena = R('FSFFoxRace'), R('FSFHyenaRace')
    assert race_list_edid('FSFCanine', [hyena, fox], [fox, hyena]) == 'FSFCanine_HairRaces'
    assert race_list_edid('FSFCanine', [fox], [fox, hyena]) == 'FSFCanine_HairRaces_FSFFoxRace'


def test_a_companion_is_found_where_the_part_is_not(tmp_path):
    """A loose nif in Data without its _facebones companion: the companion comes from the assets."""
    from fsftools.hair_stage import Assets
    data, assets = tmp_path / 'Data', tmp_path / 'assets'
    (data / 'Meshes/Actors/Hair').mkdir(parents=True)
    (assets / 'Meshes/actors/hair').mkdir(parents=True)
    (data / 'Meshes/Actors/Hair/Tail_F.nif').write_bytes(b'loose')
    (assets / 'Meshes/actors/hair/tail_f.nif').write_bytes(b'vanilla')
    (assets / 'Meshes/actors/hair/tail_f_facebones.nif').write_bytes(b'vanilla')
    found = Assets(data, assets).companion('Actors\\Hair\\Tail_F.nif')
    assert found is not None and found.read_bytes() == b'vanilla'
    assert Assets(data, None).companion('Actors\\Hair\\Tail_F.nif') is None


def races_with(tmp: Path, include, exclude=()):
    """The test races with a [hair] table; crowd manifests made absolute so the copies work."""
    folder = tmp / 'races'
    folder.mkdir(exist_ok=True)
    for src in RACES.glob('*.toml'):
        text = src.read_text(encoding='utf-8')
        here = src.parent
        text = re.sub(r'"(\.\./[^"]+)"', lambda m, here=here: f'"{(here / m.group(1)).resolve().as_posix()}"', text)
        text += f'\n[hair]\ninclude = {list(include)!r}\nexclude = {list(exclude)!r}\n'.replace("'", '"')
        (folder / src.name).write_text(text, encoding='utf-8')
    return folder


def hair_only(out: Path, races: Path, data: Path = None):
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data or game_data()), '--plugin', 'FSF.esm',
           '--out', str(out), '--scheme', str(SCHEME), '--builtin', str(BUILTIN), '--races', str(races),
           '--assets', tt.SF_ASSETS, '--only', 'NoSuchNPC', '--hair-only']
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def records(path: Path):
    from esplib import Plugin
    from fsftools.load_order import no_string_tables
    no_string_tables()
    p = with_kinds(Plugin.load(str(path)))
    return p, {(r.signature, r.editor_id): r for r in p}


HUMAN_RACE = 0x347D                  # Starfield.esm HumanRace
HAIRS = ['Human_*_Hair_Cropped', 'Human_*_Hair_Even_Buzz_Back', 'Human_*_Hair_Flat_Top']


@pytest.fixture(scope='module')
def fitted(tmp_path_factory):
    """One --hair-only run, shared by the tests below, which run in order: rerun, then exclude."""
    if not Path(tt.SF_ASSETS).is_dir():
        pytest.fail(f'asset folder missing: {tt.SF_ASSETS}')
    tmp = tmp_path_factory.mktemp('hair')
    out = tmp / 'mod'
    log = hair_only(out, races_with(tmp, HAIRS))
    return tmp, out, log


def test_hair_only_fits_the_included_hairs(fitted):
    _, out, log = fitted
    assert '6 refitted' in log, log
    plugin, recs = records(out / 'FSFHair.esm')
    assert plugin.header.masters == ['Starfield.esm', 'FSF.esm']
    for edid in ('FSFCanine_Female_Hair_Cropped', 'FSFCanine_Male_Hair_Cropped',
                 'FSFCanine_Female_Hair_Flat_Top', 'FSFCanine_Male_Hair_Flat_Top'):
        hdpt = recs[('HDPT', edid)]
        assert hdpt.get_subrecord('NAM3') is None, "a scalp mask is drawn for the human face's UVs"
        model = hdpt.get_subrecord('MODL').data.rstrip(b'\0').decode()
        assert (out / 'Meshes' / model.replace('\\', '/')).is_file(), model
        assert ('MRPH', f'MORPH_{edid}') in recs
        mrph = recs[('MRPH', f'MORPH_{edid}')]
        for sig in ('TCMP', 'TMPP'):
            folder = mrph.get_subrecord(sig).data.rstrip(b'\0').decode().replace('\\', '/')
            assert (out / folder / 'morph.dat').is_file(), folder
    from pyn.sf_morph import MorphFile
    for (sig, edid), mrph in recs.items():      # every morph file named exists and has keys
        for sr in mrph.subrecords if sig == 'MRPH' else []:
            if sr.signature in ('TCMP', 'TMPP'):
                dat = out / sr.data.rstrip(b'\0').decode().replace('\\', '/') / 'morph.dat'
                assert dat.is_file() and MorphFile.from_bytes(dat.read_bytes()).morph_names, (edid, dat)
    races = recs[('FLST', 'FSFCanine_HairRaces')]
    assert len(races.get_subrecords('LNAM')) == 2     # fox and hyena share the canine head
    assert (out / 'FSFTools' / 'hair_fit' / 'FSFHair.json').is_file()


def own_ids(plugin):
    """{(signature, EDID): object ID} of the records a plugin defines itself."""
    from fsftools import formids
    return {(r.signature, r.editor_id): formids.object_id(int(r.form_id.value), plugin) for r in plugin
            if formids.is_own(int(r.form_id.value), plugin)}


def references_resolve(plugin):
    """Every RNAM/MNAM/HNAM/LNAM naming the plugin itself lands on one of its own records."""
    from fsftools import formids
    mine = {int(r.form_id.value) for r in plugin if formids.is_own(int(r.form_id.value), plugin)}
    bad = []
    for r in plugin:
        for sr in r.subrecords:
            if sr.signature in ('RNAM', 'MNAM', 'HNAM', 'LNAM') and len(sr.data) == 4:
                v = int.from_bytes(sr.data, 'little')
                try:
                    own = formids.is_own(v, plugin)
                except ValueError:
                    own = False
                if own and v not in mine:
                    bad.append((r.editor_id, sr.signature, f'{v:08X}'))
    return bad


def test_own_formids_are_light(fitted):
    """The hair plugin is light: its own records must be 800-FFF. They were numbered from after
    the highest FormID in the plugin, overrides included -- vanilla's chargen lists, 3D9B0 -- so
    they came out 3D9B1 and up, which the game and the CK read as other records (11-26: an NPC's
    hair was a REFR in xEdit, and no hair showed in the CK)."""
    _, out, _ = fitted
    plugin, _ = records(out / 'FSFHair.esm')
    ids = own_ids(plugin)
    assert ids and all(0x800 <= v <= 0xFFF for v in ids.values()), \
        sorted(f'{v:06X}' for v in ids.values())
    assert 0x800 <= plugin.header.next_object_id <= 0x1000


CHARGEN_LISTS = {'MALE': 0x3D9AF, 'FEMALE': 0x3D9B0}     # HeadPartsChargenOptionsMale/Female


def chargen_list(recs, fid):
    """The entries the hair plugin adds to vanilla's chargen list `fid`: its own FLST that names
    it by ANAM ("Add To List"). It never overrides the list itself: the player plugins do, and
    whichever loaded last won, so the hairs left chargen when a player plugin loaded after it."""
    assert not [r for (sig, _), r in recs.items() if sig == 'FLST' and int(r.form_id.value) == fid], \
        f'{fid:08X} is overridden'
    found = [r for (sig, _), r in recs.items() if sig == 'FLST' and r.get_subrecord('ANAM') is not None
             and int.from_bytes(r.get_subrecord('ANAM').data, 'little') == fid]
    assert len(found) == 1, f'{len(found)} lists add to {fid:08X}'
    return [int.from_bytes(s.data[:4], 'little') for s in found[0].get_subrecords('LNAM')]


def named(plugin, values):
    """FormIDs in a plugin as (the file each belongs to, object ID)."""
    from fsftools import formids
    return [formids.key(v, plugin) for v in values]


def test_fitted_hairs_are_chargen_options(fitted):
    """Each sex's fitted hairs are added to vanilla's chargen list by a list of the hair plugin's
    own, FSFHair_ChargenOptions<Sex>, with ANAM naming vanilla's (Starfield.esm is master 0). Only
    the hairs: their extra parts come with them. No player plugin is a master."""
    _, out, _ = fitted
    plugin, recs = records(out / 'FSFHair.esm')
    assert plugin.header.masters[0] == 'Starfield.esm'
    assert not [m for m in plugin.header.masters if m.lower().startswith('fsfplayer')]
    for sex, fid in CHARGEN_LISTS.items():
        mine = [int(recs[('HDPT', f'FSFCanine_{sex.capitalize()}_Hair_{h}')].form_id.value)
                for h in ('Cropped', 'Even_Buzz_Back', 'Flat_Top')]
        assert sorted(chargen_list(recs, fid)) == sorted(mine)
        assert ('FLST', f'FSFHair_ChargenOptions{sex.capitalize()}') in recs


def test_extra_parts_are_fitted_with_their_hair(fitted):
    """Even_Buzz_Back's front part is fitted too, and the fitted hair names the fitted part."""
    _, out, log = fitted
    assert 'Even_Buzz' not in log, log          # nothing skipped
    _, recs = records(out / 'FSFHair.esm')
    for sex in ('Female', 'Male'):
        hair = recs[('HDPT', f'FSFCanine_{sex}_Hair_Even_Buzz_Back')]
        part = recs[('HDPT', f'FSFCanine_{sex}_Hair_Even_Buzz_Front')]
        assert [int.from_bytes(s.data, 'little') for s in hair.get_subrecords('HNAM')] == [int(part.form_id.value)]
        assert part.get_subrecord('RNAM').data == hair.get_subrecord('RNAM').data
        model = part.get_subrecord('MODL').data.rstrip(b'\0').decode().replace('\\', '/')
        assert (out / 'Meshes' / model).is_file(), model
        assert (out / 'Meshes' / model).with_name(Path(model).stem.lower() + '_facebones.nif').is_file()
        mrph = recs[('MRPH', f'MORPH_FSFCanine_{sex}_Hair_Even_Buzz_Front')]
        assert int.from_bytes(part.get_subrecord('MNAM').data, 'little') == int(mrph.form_id.value)


def test_a_rerun_fits_nothing_and_keeps_formids(fitted):
    tmp, out, _ = fitted
    before = {k: int(r.form_id.value) for k, r in records(out / 'FSFHair.esm')[1].items()}
    log = hair_only(out, tmp / 'races')
    assert '0 refitted, 6 up to date' in log, log
    after = {k: int(r.form_id.value) for k, r in records(out / 'FSFHair.esm')[1].items()}
    assert after == before


def model_files(out, recs, edid):
    """The fitted nif of a hair and the meshes it names."""
    from fsftools.hair_fit import nif_mesh_names
    nif = out / 'Meshes' / recs[('HDPT', edid)].get_subrecord('MODL').data.rstrip(b'\0').decode().replace('\\', '/')
    return nif, [out / 'Geometries' / (n.replace('\\', '/') + '.mesh') for n in nif_mesh_names(nif.read_bytes())]


def test_a_hair_missing_a_mesh_is_refitted(fitted):
    """Up to date used to mean the nif was there: a deleted mesh stayed deleted, the hair invisible."""
    tmp, out, _ = fitted
    _, recs = records(out / 'FSFHair.esm')
    _, meshes = model_files(out, recs, 'FSFCanine_Female_Hair_Cropped')
    meshes[0].unlink()
    log = hair_only(out, tmp / 'races')
    assert '1 refitted, 5 up to date' in log, log
    assert meshes[0].is_file()


def test_an_excluded_hair_loses_its_records(fitted):
    tmp, out, _ = fitted
    before = {k: int(r.form_id.value) for k, r in records(out / 'FSFHair.esm')[1].items()}
    nif, meshes = model_files(out, records(out / 'FSFHair.esm')[1], 'FSFCanine_Female_Hair_Flat_Top')
    again = tmp / 'again'
    again.mkdir()
    log = hair_only(out, races_with(again, HAIRS, ['*Flat_Top']))
    assert '0 refitted, 4 up to date' in log, log
    assert 'files no fit uses any more deleted' in log, log
    assert not nif.exists() and not any(m.exists() for m in meshes), 'its files go with it'
    _, recs = records(out / 'FSFHair.esm')
    assert ('HDPT', 'FSFCanine_Female_Hair_Flat_Top') not in recs
    assert ('MRPH', 'MORPH_FSFCanine_Male_Hair_Flat_Top') not in recs
    assert int(recs[('HDPT', 'FSFCanine_Female_Hair_Cropped')].form_id.value) == \
        before[('HDPT', 'FSFCanine_Female_Hair_Cropped')]
    ids = chargen_list(recs, CHARGEN_LISTS['FEMALE'])
    assert int(recs[('HDPT', 'FSFCanine_Female_Hair_Cropped')].form_id.value) in ids
    assert before[('HDPT', 'FSFCanine_Female_Hair_Flat_Top')] not in ids, 'a dropped hair leaves chargen'


def test_a_hair_added_on_a_rerun_is_light(fitted):
    """Flat_Top, dropped by the test above, comes back on a rerun: its new records are numbered
    800-FFF, though the plugin now overrides vanilla's chargen lists (3D9AF, 3D9B0)."""
    tmp, out, _ = fitted
    third = tmp / 'third'
    third.mkdir()
    hair_only(out, races_with(third, HAIRS))
    plugin, recs = records(out / 'FSFHair.esm')
    assert ('HDPT', 'FSFCanine_Female_Hair_Flat_Top') in recs
    ids = own_ids(plugin)
    assert all(0x800 <= v <= 0xFFF for v in ids.values()), sorted(f'{v:06X}' for v in ids.values())
    assert references_resolve(plugin) == []


def test_a_plugin_numbered_past_the_light_range_is_repaired(fitted):
    """A hair plugin written before the fix -- own records 3D9B1 and up, next object ID after
    them -- is renumbered into 800-FFF on the next run, its references following."""
    from esplib import Plugin
    from fsftools.output_plugin import patch_sf_light_flag
    from esplib.utils import FormID
    tmp, out, _ = fitted
    path = out / 'FSFHair.esm'
    from fsftools.load_order import no_string_tables
    no_string_tables()
    from fsftools import formids
    plugin = with_kinds(Plugin.load(str(path)))
    old = plugin.full_master_count() << 24        # as FSFTools numbered its own records then
    moved = {}
    for i, r in enumerate(sorted((r for r in plugin if formids.is_own(int(r.form_id.value), plugin)),
                                 key=lambda r: int(r.form_id.value))):
        moved[int(r.form_id.value)] = old | (0x3D9B1 + i)
        r.form_id = FormID(moved[int(r.form_id.value)])
    for r in plugin:
        for sr in r.subrecords:
            if sr.signature in ('RNAM', 'MNAM', 'HNAM', 'LNAM') and len(sr.data) == 4:
                v = int.from_bytes(sr.data, 'little')
                if v in moved:
                    sr.data = moved[v].to_bytes(4, 'little')
    plugin.header.next_object_id = 0x3D9B1 + len(moved)
    plugin.save(str(path))
    patch_sf_light_flag(path)
    broken, _ = records(path)
    assert max(own_ids(broken).values()) > 0xFFF and not references_resolve(broken)

    light = tmp / 'light'
    light.mkdir(exist_ok=True)
    log = hair_only(out, races_with(light, HAIRS, ['*Flat_Top']))    # as the exclude test left it
    assert 'renumbered into the light range' in log, log
    plugin, recs = records(path)
    ids = own_ids(plugin)
    assert all(0x800 <= v <= 0xFFF for v in ids.values()), sorted(f'{v:06X}' for v in ids.values())
    assert len(set(ids.values())) == len(ids)
    assert references_resolve(plugin) == []
    assert 0x800 <= plugin.header.next_object_id <= 0x1000
    hair = recs[('HDPT', 'FSFCanine_Female_Hair_Cropped')]
    assert int.from_bytes(hair.get_subrecord('MNAM').data, 'little') == \
        int(recs[('MRPH', 'MORPH_FSFCanine_Female_Hair_Cropped')].form_id.value)


def hand_made_view(tmp: Path, edid: str, model: str, human: bool = False):
    """game_data() with an FSF.esm that defines a female hair of its own, `edid`, its model `model`,
    for the canine races: a fitted hair Bad Dog edited by hand and took into FSF.esm. `human`: its
    race list names HumanRace too, as the live mod's does. Returns the view and the record as (home file, object ID)."""
    from esplib import Plugin, SubRecord
    from esplib.utils import FormID
    from fsftools import formids
    from fsftools.overlay import merged_view
    from fsftools.records import FLAG_FEMALE, FLAG_PLAYABLE, PART_HAIR, u32, zstr
    over = tmp / 'over'
    over.mkdir()
    fsf = Plugin.load(game_data() / 'FSF.esm')
    by = {r.editor_id: r for r in fsf}
    rec = by['FSFCanine_Female_Head'].copy()
    rec.form_id = FormID(fsf.encode_form_id(None, fsf.header.next_object_id))
    fsf.header.next_object_id += 1
    rec.subrecords[:] = [SubRecord('EDID', zstr(edid)), SubRecord('MODL', zstr(model)),
                         SubRecord('DATA', bytes([FLAG_PLAYABLE | FLAG_FEMALE])), SubRecord('PNAM', u32(PART_HAIR)),
                         SubRecord('RNAM', u32(int(by['HeadPartsFSFCanineRace'].form_id.value)))]
    fsf.add_record(rec)
    races = [int.from_bytes(s.data, 'little') for s in by['HeadPartsFSFCanineRace'].get_subrecords('LNAM')]
    if human and HUMAN_RACE not in races:
        by['HeadPartsFSFCanineRace'].add_subrecord('LNAM', u32(HUMAN_RACE))
    fsf.save(over / 'FSF.esm')
    view = merged_view(game_data(), over, replaces=[], hide=[], where=tmp / 'view')
    return view, ('fsf.esm', formids.object_id(int(rec.form_id.value), fsf))


def test_a_hand_made_hair_is_left_alone(tmp_path):
    """A plugin other than the hair plugin (FSF.esm) defines a hair under the EditorID its fit would
    get: Bad Dog's, edited by hand. The stage doesn't fit it and writes no records for it; it never
    deletes or rewrites the files, even at the fitted paths; chargen offers his record. When his
    record goes, the hair is fitted again."""
    out = tmp_path / 'mod'
    races = races_with(tmp_path, ['Human_*_Hair_Cropped'])
    hair_only(out, races)
    _, recs = records(out / 'FSFHair.esm')
    edid = 'FSFCanine_Female_Hair_Cropped'
    nif, meshes = model_files(out, recs, edid)
    model = recs[('HDPT', edid)].get_subrecord('MODL').data.rstrip(b'\0').decode()
    morphs = list((out / 'meshes' / 'morphs').rglob('morph.dat'))
    nif.write_bytes(b'edited by hand')             # in place, at the fitted path

    data, his = hand_made_view(tmp_path, edid, model)
    log = hair_only(out, races, data)
    assert f'{edid}: hand-made (FSF.esm), not fitted' in log, log
    assert nif.read_bytes() == b'edited by hand'
    assert all(m.is_file() for m in meshes + morphs), 'his files stay'
    plugin, recs = records(out / 'FSFHair.esm')
    assert ('HDPT', edid) not in recs and ('MRPH', f'MORPH_{edid}') not in recs
    assert ('HDPT', 'FSFCanine_Male_Hair_Cropped') in recs
    assert named(plugin, chargen_list(recs, CHARGEN_LISTS['FEMALE'])) == [his]
    assert references_resolve(plugin) == []

    log = hair_only(out, races)                    # his record gone: fitted again
    assert '1 refitted' in log, log
    assert nif.read_bytes() != b'edited by hand'
    _, recs = records(out / 'FSFHair.esm')
    assert ('HDPT', edid) in recs


def test_a_hair_made_for_a_furry_head_is_not_a_source(tmp_path):
    """A hand-made canine hair whose race list names HumanRace too isn't a human hair: fitting it
    would move it to the canine head twice (FSFCanine_FSFCanine_Female_Hair_Cropped)."""
    out = tmp_path / 'mod'
    edid = 'FSFCanine_Female_Hair_Cropped'
    data, his = hand_made_view(tmp_path, edid, r'actors\human\mesh\hairs\cropped\cropped_f.nif', human=True)
    log = hair_only(out, races_with(tmp_path, ['*_Hair_Cropped']), data)
    plugin, recs = records(out / 'FSFHair.esm')
    hairs = {e for sig, e in recs if sig == 'HDPT'}
    assert 'FSFCanine_Male_Hair_Cropped' in hairs, log
    assert not [e for e in hairs if edid in e], hairs
    assert named(plugin, chargen_list(recs, CHARGEN_LISTS['FEMALE'])) == [his]
