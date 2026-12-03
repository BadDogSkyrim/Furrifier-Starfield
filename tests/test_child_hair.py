"""The hair stage's child hairs: ChildRace's hairs fitted to the child races' heads.

The snapshot's FSF.esm has no child races; the fixture adds them (sf_races build) and lays that
FSF.esm over the test view. The fox child wears a head of its own (fsfdata.CHILD_HEAD, one for boys
and girls, as Bad Dog makes them); the hyena child still wears the adult canine head."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.hair_stage import CHARGEN_LISTS, child_edid, race_list_edid  # noqa: E402
from fsftools.records import FLAG_EXTRA_PART, FLAG_FEMALE, FLAG_MALE  # noqa: E402
from tests import tt  # noqa: E402
from tests.fsfdata import (BUILTIN, CHILD_HEAD, FIT_HEADS, RACES, SCHEME, child_view, game_data,  # noqa: E402
                           with_kinds)

ROOT = Path(__file__).resolve().parent.parent
CHILDREN = ['FSFFoxChildRace', 'FSFHyenaChildRace']
HAIRS = ['Human_Child_Hair_Cropped', 'Human_Child_Hair_Ponytail_HairMesh']
PREFIXES = {'FSFFoxChild': 'FSFFoxChildRace', 'FSFCanine': 'FSFHyenaChildRace'}   # head -> its child race
FITTED = [f'{prefix}_{sex}_Child_Hair_{h}' for prefix in PREFIXES for sex in ('Male', 'Female')
          for h in ('Cropped', 'Ponytail_HairMesh', 'Ponytail_HairTie')]


class R:
    def __init__(self, edid):
        self.editor_id = edid


def test_head_prefix():
    from fsftools.hair_stage import head_prefix
    assert head_prefix(R('FSFCanine_Female_Head')) == 'FSFCanine'
    assert head_prefix(R('FSFFoxChild_Head')) == 'FSFFoxChild'     # one head for boys and girls
    assert head_prefix(R('FSFWolfChildHead')) == 'FSFWolfChild'
    assert head_prefix(R('FSFOddName')) == 'FSFOddName'


def test_a_child_wears_its_child_races_parts():
    from types import SimpleNamespace

    from fsftools.furrify_npc import race_parts
    adult = SimpleNamespace(base_parts={'MALE': ['adult head']}, child_parts={'MALE': ['child head']})
    assert race_parts(adult, 'MALE') == ['adult head']
    assert race_parts(adult, 'MALE', child=True) == ['child head']
    no_child = SimpleNamespace(base_parts={'MALE': ['adult head']}, child_parts=None)  # not loaded
    assert race_parts(no_child, 'MALE', child=True) == ['adult head']


def test_child_heads_sharing_folders_get_files_of_their_own():
    """Bad Dog's child heads (12-03) share both the mesh folder and the morph folder's parent:
    meshes\\morphs\\FSFCanine\\Male\\Performance\\<head>. Each head and sex gets its own files."""
    from types import SimpleNamespace

    from esplib import SubRecord

    from fsftools.hair_stage import _claim, plan_hair

    class Part:
        editor_id = 'Human_Child_Hair_Afro_Curls'

        def get_subrecord(self, sig):
            return SubRecord('MODL', b'Actors\\Human\\Hair\\Child\\AfroCurls.nif\0') if sig == 'MODL' else None

        def get_subrecords(self, sig):
            return []
    claimed = {}
    for prefix in ('FSFFox_Child', 'FSFHyena_Child'):
        target = SimpleNamespace(morph_dirs={'performance': f'meshes\\morphs\\FSFCanine\\Male\\Performance\\{prefix}_Head'})
        for sex in ('MALE', 'FEMALE'):
            f = plan_hair(None, Part(), target, prefix, 'fsfcanine', sex, [], child=True)
            _claim(claimed, [f])                      # raises if two fits would write one file
    assert len(claimed) == 8


def test_child_hair_names():
    assert child_edid('Human_Child_Hair_Bob', 'FSFCanine', 'FEMALE') == 'FSFCanine_Female_Child_Hair_Bob'
    fox, hyena = R('FSFFoxChildRace'), R('FSFHyenaChildRace')
    assert race_list_edid('FSFCanine', [fox, hyena], [fox, hyena], child=True) == 'FSFCanine_ChildHairRaces'
    assert race_list_edid('FSFCanine', [fox], [fox, hyena], child=True) == \
        'FSFCanine_ChildHairRaces_FSFFoxChildRace'


def races_with(tmp: Path, include):
    folder = tmp / 'races'
    folder.mkdir(exist_ok=True)
    for src in RACES.glob('*.toml'):
        text = src.read_text(encoding='utf-8')
        text = re.sub(r'"(\.\./[^"]+)"', lambda m, here=src.parent: f'"{(here / m.group(1)).resolve().as_posix()}"', text)
        text += f'\n[hair]\ninclude = {list(include)!r}\n'.replace("'", '"')
        (folder / src.name).write_text(text, encoding='utf-8')
    return folder


def hair_only(data: Path, out: Path, races: Path, *extra):
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(out), '--scheme', str(SCHEME), '--builtin', str(BUILTIN), '--races', str(races),
           '--fit-heads', str(FIT_HEADS), '--assets', tt.SF_ASSETS, '--only', 'NoSuchNPC', '--hair-only', *extra]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def records(path: Path):
    from esplib import Plugin
    from fsftools.load_order import no_string_tables
    no_string_tables()
    p = with_kinds(Plugin.load(str(path)))
    return p, {(r.signature, r.editor_id): r for r in p}


def _text(sub) -> str:
    return bytes(sub.data).rstrip(b'\0').decode()


@pytest.fixture(scope='module')
def fitted(tmp_path_factory):
    if not Path(tt.SF_ASSETS).is_dir():
        pytest.fail(f'asset folder missing: {tt.SF_ASSETS}')
    tmp = tmp_path_factory.mktemp('childhair')
    data, races, out = child_view(tmp, own_head=True), races_with(tmp, HAIRS), tmp / 'mod'
    log = hair_only(data, out, races)
    return data, races, out, log


def test_child_hairs_are_fitted_once_per_sex_and_head(fitted):
    _, _, out, log = fitted
    assert '8 refitted' in log, log          # two hairs per sex and head; the tie comes with the ponytail
    assert 'FSFFoxChild MALE: 2 child hairs for FSFFoxChildRace' in log, log
    assert 'FSFFoxChild FEMALE: 2 child hairs for FSFFoxChildRace' in log, log
    assert 'FSFCanine MALE: 2 child hairs for FSFHyenaChildRace' in log, log
    _, recs = records(out / 'FSFHair.esm')
    assert {e for s, e in recs if s == 'HDPT'} == set(FITTED)


def test_child_hairs_fit_to_the_hideear_stand_ins(fitted):
    """Vanilla's child heads have no HideEar key; the fit_heads stand-ins (Bad Dog's, 2026-12-03)
    do, so the hair over a child's ears is fitted with the ears folded, as an adult's is."""
    _, _, _, log = fitted
    assert 'Human_Child_Head_Boy: fitted as ChildHeadBoy_NoEar.nif' in log, log
    assert 'Human_Child_Head_Girl: fitted as ChildHeadGirl_NoEar.nif' in log, log
    assert 'has no HideEar key' not in log, log


def test_a_stand_in_head_has_its_hideear_and_its_own_digest():
    """The stand-in's ears are what its HideEar moves, its morph folders are still the game head's
    (the fitted hairs are named by them), and its digest isn't the game head's: switching to it, or
    re-exporting it, refits."""
    from pathlib import Path
    from fsftools.hair_stage import Assets, load_fit_heads, load_head, section_heads
    from fsftools.load_order import load_plugins
    data = game_data()
    plugins = load_plugins(data, ['Starfield.esm'])
    files = Assets(data, Path(tt.SF_ASSETS))
    girl = section_heads(plugins, plugins.get_record_by_edid('RACE', 'ChildRace'))['FEMALE']
    said = []
    plain = load_head(plugins, files, girl, said.append, ('performance',))
    stand_in = load_head(plugins, files, girl, said.append, ('performance',),
                         load_fit_heads(FIT_HEADS)['Human_Child_Head_Girl'])
    assert not plain.ears.any() and any('no HideEar' in s for s in said)
    assert stand_in.ears.sum() == 1007
    assert stand_in.morph_dirs == plain.morph_dirs
    assert stand_in.digest != plain.digest


def test_a_fit_heads_mistake_is_one_error(tmp_path):
    import pytest
    from fsftools.errors import FurrifyError
    from fsftools.hair_stage import load_fit_heads
    assert load_fit_heads(tmp_path) == {}, 'no fit_heads.toml: no stand-ins'
    (tmp_path / 'fit_heads.toml').write_text('[Head]\nnif = "Gone.nif"\nperformace = "x"\n', encoding='utf-8')
    with pytest.raises(FurrifyError) as e:
        load_fit_heads(tmp_path)
    assert 'Gone.nif' in str(e.value) and 'performace' in str(e.value)


def test_child_hairs_list_only_the_child_races_wearing_the_head(fitted):
    _, _, out, _ = fitted
    plugin, recs = records(out / 'FSFHair.esm')
    from esplib import Plugin
    fsf = Plugin.load(str(fitted[0] / 'FSF.esm'), only_signatures={'RACE'})
    by = {int(r.form_id.value): r.editor_id for r in fsf}
    for prefix, child in PREFIXES.items():
        races = recs[('FLST', f'{prefix}_ChildHairRaces')]
        assert [by[int.from_bytes(bytes(s.data), 'little')] for s in races.get_subrecords('LNAM')] == [child]
        for edid in FITTED:
            if edid.startswith(prefix + '_'):
                assert int.from_bytes(bytes(recs[('HDPT', edid)].get_subrecord('RNAM').data), 'little') == \
                    int(races.form_id.value)
    assert ('FLST', 'FSFCanine_HairRaces') not in recs      # no adult hair was asked for


def test_a_child_hair_carries_its_sex(fitted):
    _, _, out, _ = fitted
    _, recs = records(out / 'FSFHair.esm')
    for edid in FITTED:
        flags = bytes(recs[('HDPT', edid)].get_subrecord('DATA').data)[0]
        sex = FLAG_MALE if '_Male_' in edid else FLAG_FEMALE
        assert flags & (FLAG_MALE | FLAG_FEMALE) == sex, edid
        assert bool(flags & FLAG_EXTRA_PART) == edid.endswith('HairTie'), edid


def test_child_hairs_have_performance_morphs_only(fitted):
    _, _, out, _ = fitted
    _, recs = records(out / 'FSFHair.esm')
    for edid in FITTED:
        hdpt = recs[('HDPT', edid)]
        model = _text(hdpt.get_subrecord('MODL'))
        sex = 'Male' if '_Male_' in edid else 'Female'
        prefix = edid.split('_')[0]           # the two heads share a folder: the paths keep them apart
        assert model.lower().startswith(f'actors\\fsfcanine\\hair\\child\\{prefix.lower()}\\{sex.lower()}\\'), model
        assert (out / 'Meshes' / model.replace('\\', '/')).is_file(), model
        mrph = recs[('MRPH', f'MORPH_{edid}')]
        assert mrph.get_subrecord('TCMP') is None, edid
        tmpp = mrph.get_subrecord('TMPP')
        if tmpp is not None:                  # a part no key moves has none (the female's tie)
            assert (out / _text(tmpp).replace('\\', '/') / 'morph.dat').is_file()
    for prefix in PREFIXES:
        assert recs[('MRPH', f'MORPH_{prefix}_Male_Child_Hair_Cropped')].get_subrecord('TMPP') is not None
    # One head serves both sexes: each sex's morphs have their own folder.
    tmpp = {_text(recs[('MRPH', f'MORPH_FSFFoxChild_{s}_Child_Hair_Cropped')].get_subrecord('TMPP'))
            for s in ('Male', 'Female')}
    assert len(tmpp) == 2, tmpp


def test_child_hairs_are_not_chargen_options(fitted):
    _, _, out, _ = fitted
    _, recs = records(out / 'FSFHair.esm')
    child_ids = {int(recs[('HDPT', e)].form_id.value) for e in FITTED}
    for rec in recs.values():
        if rec.signature == 'FLST' and int(rec.form_id.value) in CHARGEN_LISTS.values():
            assert not {int.from_bytes(bytes(s.data), 'little') for s in rec.get_subrecords('LNAM')} & child_ids


def test_a_rerun_fits_no_child_hair(fitted):
    data, races, out, _ = fitted
    before = (out / 'FSFHair.esm').read_bytes()
    log = hair_only(data, out, races)
    assert '0 refitted, 8 up to date' in log, log
    assert (out / 'FSFHair.esm').read_bytes() == before


def test_without_the_child_races_it_says_so(tmp_path):
    log = hair_only(game_data(), tmp_path / 'mod', races_with(tmp_path, HAIRS), '--dry-run')
    for child in CHILDREN:
        assert f"{child} isn't in the load order" in log, log
    assert 'child hairs' not in log


# --- the furrifier puts them on children ------------------------------------------------------

KIDS = {'UC_NA_BobbyKatz': 'FSFFoxChild_Male_Child_Hair_Cropped',            # vanilla Cropped
        'EncChildFaceF02': 'FSFFoxChild_Female_Child_Hair_Ponytail_HairMesh'}  # vanilla Ponytail


@pytest.fixture(scope='module')
def furrified(fitted):
    """The scheme makes everyone a fox; two children and an adult, keeping their hair."""
    data, races, out, _ = fitted
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(out / 'FSFNPC.esm'), '--scheme', str(SCHEME), '--builtin', str(BUILTIN),
           '--races', str(races), '--assets', tt.SF_ASSETS, '--hair', '--keep-hair', '--verbose',   # the children listing
           *[x for e in [*KIDS, 'UC_NA_MamaKatz'] for x in ('--only', e)]]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return data, out, proc.stdout


def _names(plugin, data, out, sig):
    """{(home file lowered, object id): EditorID} for `sig` records of the files plugin names."""
    from esplib import Plugin

    from fsftools import formids
    found = {}
    for path in (data / 'FSF.esm', data / 'Starfield.esm', out / 'FSFHair.esm'):
        p = with_kinds(Plugin.load(str(path), only_signatures={sig}))
        for r in p:
            if formids.is_own(int(r.form_id.value), p):
                found[(path.name.lower(), formids.object_id(int(r.form_id.value), p))] = r.editor_id
    return lambda v: found.get(tuple([formids.decode(v, plugin)[0].lower(), formids.decode(v, plugin)[1]]))


def test_children_get_the_child_race_and_their_fitted_hair(furrified):
    data, out, log = furrified
    plugin, recs = records(out / 'FSFNPC.esm')
    race = _names(plugin, data, out, 'RACE')
    part = _names(plugin, data, out, 'HDPT')
    npcs = {r.editor_id: r for r in plugin if r.signature == 'NPC_'}
    assert race(int.from_bytes(bytes(npcs['UC_NA_MamaKatz'].get_subrecord('RNAM').data), 'little')) == 'FSFFoxRace'
    for kid, hair in KIDS.items():
        npc = npcs[kid]
        assert race(int.from_bytes(bytes(npc.get_subrecord('RNAM').data), 'little')) == 'FSFFoxChildRace'
        parts = {part(int.from_bytes(bytes(s.data), 'little')) for s in npc.get_subrecords('PNAM')}
        assert hair in parts, (kid, parts)
        assert CHILD_HEAD in parts and not {'FSFCanine_Male_Head', 'FSFCanine_Female_Head'} & parts, parts
        # The race TOML's extra parts (the adult tongue) are an adult's: a child's tongue is an
        # extra part of its own mouth, on the child race.
        assert not {'FSFCanine_Male_Tongue', 'FSFCanine_Female_Tongue'} & parts, parts
        assert not any('Beard' in (p or '') or 'Ruff' in (p or '') for p in parts), parts
        assert not {s.signature for s in npc.subrecords} & {'FMRI', 'FMRG', 'BMPN'}, kid
    assert 'UC_NA_BobbyKatz -> FSFFoxChild (surname:Katz)' in log


def test_furry_children_cannot_be_incapacitated(furrified):
    """Skill_Incapacitation's Target conditions get HasKeyword ActorTypeChild != 1 beside each
    GetIsRace ChildRace != 1, and each block's count grows by one."""
    import struct

    from esplib import Plugin
    _, out, _ = furrified
    plugin, recs = records(out / 'FSFNPC.esm')
    perk = recs[('PERK', 'Skill_Incapacitation')]
    vanilla = Plugin.load(str(game_data() / 'Starfield.esm'), only_signatures={'PERK', 'KYWD', 'RACE'})
    before = vanilla.get_record_by_editor_id('Skill_Incapacitation')
    keyword = int(vanilla.get_record_by_editor_id('ActorTypeChild').form_id.value)
    child = int(vanilla.get_record_by_editor_id('ChildRace').form_id.value)

    def blocks(rec):
        """[(CITC count, [(function, param)])] for each condition block."""
        out = []
        for s in rec.subrecords:
            if s.signature == 'CITC':
                out.append((struct.unpack('<I', bytes(s.data))[0], []))
            elif s.signature in ('PRKE', 'PRKC'):
                out.append((None, []))          # uncounted
            elif s.signature == 'CTDA' and out:
                d = bytes(s.data)
                out[-1][1].append((struct.unpack_from('<H', d, 8)[0], struct.unpack_from('<I', d, 12)[0]))
        return out
    new, old = blocks(perk), blocks(before)
    assert len(new) == len(old)
    grown = 0
    for (n_new, c_new), (n_old, c_old) in zip(new, old):
        if n_old is not None:
            assert n_new == len(c_new) and n_old == len(c_old)
        if (69, child) in c_old:
            assert c_new == [x for c in c_old for x in ([c, (560, keyword)] if c == (69, child) else [c])]
            grown += 1
        else:
            assert c_new == c_old
    assert grown == 3
    full = perk.get_subrecord('FULL')
    assert len(full.data) > 4 and bytes(full.data).endswith(b'\0'), 'delocalized: the output has no strings'


@pytest.fixture(scope='module')
def faces(fitted, tmp_path_factory):
    """The two children alone, with --facegen."""
    data, races, _, _ = fitted
    out = tmp_path_factory.mktemp('childfaces')
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(out / 'FSFNPC.esm'), '--scheme', str(SCHEME), '--builtin', str(BUILTIN),
           '--races', str(races), '--assets', tt.SF_ASSETS, '--facegen',
           *[x for e in KIDS for x in ('--only', e)]]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return data, out, proc.stdout


def test_children_get_a_facegen_face(faces):
    """A child has no phenotype; it bakes from its race's <sex>_default face, not skipped."""
    from esplib import Plugin

    from fsftools import formids
    data, out, log = faces
    assert 'not baked' not in log, log
    from fsftools.load_order import no_string_tables
    no_string_tables()
    vanilla = Plugin.load(str(data / 'Starfield.esm'), only_signatures={'NPC_'})
    for kid in KIDS:
        rec = vanilla.get_record_by_editor_id(kid)
        ident = f'{formids.object_id(int(rec.form_id.value), vanilla):08X}'
        nif = out / 'Meshes' / 'Actors' / 'Character' / 'FaceGenData' / 'FaceGeom' / 'Starfield.esm' / f'{ident}.NIF'
        tex = out / 'Textures' / 'Actors' / 'Character' / 'FaceCustomization' / 'Starfield.esm'
        assert nif.exists(), (kid, nif)
        for suffix in ('Color', 'Normal', 'ao', 'rough'):
            assert (tex / f'{ident}_{suffix}.dds').exists(), (kid, suffix)
