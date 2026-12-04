"""sf_races build: a child race per furry race, on the snapshot's FSF.esm and the tests' race TOMLs."""
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from esplib import Plugin, SubRecord
from esplib.utils import FormID

from fsftools.child_race import (CHARGEN, ChildRaceError, add_child_races, load_vanilla,
                                 specs_from_races)
from fsftools.config import load_races

from fsfdata import RACES, game_data  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'tests' / 'out' / 'child_race'
ADULTS = {'FSFFoxRace': 'FSFFoxChildRace', 'FSFHyenaRace': 'FSFHyenaChildRace'}
SKIN = 'FSFCanine_Skin_Child'


def _u32(sub) -> int:
    return struct.unpack('<I', bytes(sub.data)[:4])[0]


def _u32s(sub) -> list:
    d = bytes(sub.data)
    return list(struct.unpack(f'<{len(d) // 4}I', d))


def _subs(rec, sig) -> list:
    return [bytes(s.data) for s in rec.get_subrecords(sig)]


def _fid(rec) -> int:
    return int(rec.form_id.value)


def _rec(plugin, edid):
    found = [r for r in plugin if r.editor_id == edid]
    assert len(found) == 1, f"{edid}: {len(found)} records"
    return found[0]


def _names(plugin, vanilla, fids) -> set:
    by = {_fid(r): r.editor_id for r in vanilla}
    by.update({_fid(r): r.editor_id for r in plugin})
    return {by.get(f, hex(f)) for f in fids}


def _specs():
    return specs_from_races(load_races(RACES).values())


@pytest.fixture(scope='module')
def vanilla():
    return load_vanilla(game_data())


@pytest.fixture(scope='module')
def built(vanilla):
    """FSF.esm before, after one run (saved and reloaded), and its report."""
    before = Plugin.load(game_data() / 'FSF.esm')
    fsf = Plugin.load(game_data() / 'FSF.esm')
    report = add_child_races(fsf, vanilla, _specs())
    OUT.mkdir(parents=True, exist_ok=True)
    fsf.save(OUT / 'FSF.esm')
    return before, Plugin.load(OUT / 'FSF.esm'), report


def test_the_race_tomls_name_the_child_races():
    assert {(s.adult, s.child, s.skin) for s in _specs()} == \
        {(a, c, SKIN) for a, c in ADULTS.items()}


def test_a_child_race_without_a_skin_is_an_error():
    races = list(load_races(RACES).values())
    races[0].child_skin_editorid = None
    with pytest.raises(ChildRaceError, match='child_skin_editorid'):
        specs_from_races(races)


def test_looks_come_from_the_adult(built):
    _, fsf, _ = built
    for adult, child in ADULTS.items():
        a, c = _rec(fsf, adult), _rec(fsf, child)
        for sig in ('FULL', 'SNAM', 'DESC', 'ANAM', 'NAM5', 'HEAD', 'INDX', 'BSTT', 'HSTT', 'FCTP',
                    'FSTT', 'MTNM', 'NAME', 'BO64', 'SRAC'):
            assert _subs(c, sig) == _subs(a, sig), f"{child} {sig}"


def test_a_child_race_has_no_chargen(built):
    _, fsf, _ = built
    for adult, child in ADULTS.items():
        assert {s.signature for s in _rec(fsf, adult).subrecords} & {'MPGN', 'FMRI', 'RPRM'}
        assert not {s.signature for s in _rec(fsf, child).subrecords} & CHARGEN


def test_behaviour_comes_from_childrace(built, vanilla):
    _, fsf, _ = built
    vc = vanilla.get_record_by_editor_id('ChildRace')
    for adult, child in ADULTS.items():
        c = _rec(fsf, child)
        for sig in ('DAT2', 'VTCK', 'GNAM', 'ATKD', 'ATKE', 'ATKS'):
            assert _subs(c, sig) == _subs(vc, sig), f"{child} {sig}"
        assert struct.unpack_from('<2f', bytes(c.get_subrecord('DAT2').data)) == \
            pytest.approx((0.86, 0.86))
        assert _names(fsf, vanilla, [_u32(s) for s in c.get_subrecords('SPLO')]) == \
            _names(fsf, vanilla, [_u32(s) for s in vc.get_subrecords('SPLO')])
        prps = lambda r: {bytes(r.get_subrecord('PRPS').data)[i:i + 12]                # noqa: E731
                          for i in range(0, len(r.get_subrecord('PRPS').data), 12)}
        assert prps(c) == prps(vc)


def test_keywords_are_childraces_changes_on_the_adults_own(built):
    _, fsf, _ = built
    keywords = Plugin.load(game_data() / 'Starfield.esm', only_signatures={'KYWD'})
    for adult, child in ADULTS.items():
        kws = _names(fsf, keywords, _u32s(_rec(fsf, child).get_subrecord('KWDA')))
        assert kws == {'ActorTypeHuman', 'ActorTypeChild', 'ScaleCustomCharController',
                       'ActorSocialImmune', 'ENV_AFFL_NoScanDescriptions',
                       'RaceAllowShowSpacesuit'}    # the last is the adult's own
        assert _u32(_rec(fsf, child).get_subrecord('KSIZ')) == len(kws)


def test_armor_race_is_childrace(built, vanilla):
    _, fsf, _ = built
    for child in ADULTS.values():
        assert _names(fsf, vanilla, [_u32(_rec(fsf, child).get_subrecord('RNAM'))]) == {'ChildRace'}


def test_the_child_skin_is_vanillas_and_the_adults_tails(built, vanilla):
    """Vanilla's child pieces (the jumpsuit body and the child hands: adult hands don't fit a
    child, Bad Dog 12-04), and the adult skins' pieces in the slots vanilla's child skin leaves
    empty (the tails)."""
    _, fsf, _ = built
    skin = _rec(fsf, SKIN)
    pieces = [_u32(s) for s in skin.get_subrecords('MODL')]
    assert _names(fsf, vanilla, pieces) == {
        'AA_Clothes_Akila_Child_Jumpsuit_01_NOTPLAYABLE', 'AA_Child_Hands_NOTPLAYABLE',
        'FSFCanine_AA_Naked_Tail', 'FSFHyena_AA_Naked_Tail'}
    assert len(pieces) == 4
    assert _names(fsf, vanilla, [_u32(skin.get_subrecord('RNAM'))]) == {'ChildRace'}
    for child in ADULTS.values():
        assert _u32(_rec(fsf, child).get_subrecord('WNAM')) == _fid(skin)


def test_a_skin_piece_fits_the_children_whose_adult_skin_holds_it(built, vanilla):
    _, fsf, _ = built

    def races(edid):
        a = _rec(fsf, edid)
        return _names(fsf, vanilla, [_u32(s) for s in a.subrecords if s.signature in ('RNAM', 'MODL')])
    assert 'FSFFoxChildRace' in races('FSFCanine_AA_Naked_Tail')
    assert 'FSFHyenaChildRace' not in races('FSFCanine_AA_Naked_Tail')
    assert 'FSFHyenaChildRace' in races('FSFHyena_AA_Naked_Tail')
    assert 'FSFFoxChildRace' not in races('FSFHyena_AA_Naked_Tail')


def test_every_armor_addon_and_list_naming_an_adult_names_its_child(built):
    before, fsf, _ = built
    adult_fids = {_fid(_rec(before, a)): c for a, c in ADULTS.items()}
    child_fid = {c: _fid(_rec(fsf, c)) for c in ADULTS.values()}
    expected, found = set(), set()
    for rec in before:
        if rec.signature not in ('ARMA', 'FLST'):
            continue
        sigs = ('RNAM', 'MODL') if rec.signature == 'ARMA' else ('LNAM',)
        for s in rec.subrecords:
            if s.signature in sigs and len(s.data) == 4 and _u32(s) in adult_fids:
                expected.add((rec.editor_id, adult_fids[_u32(s)]))
    for rec in fsf:
        if rec.signature not in ('ARMA', 'FLST'):
            continue
        for s in rec.subrecords:
            if s.signature in ('RNAM', 'MODL', 'LNAM') and len(s.data) == 4:
                for c, f in child_fid.items():
                    if _u32(s) == f:
                        found.add((rec.editor_id, c))
    # In the snapshot every skin piece names its adults; live, the wolf reaches the fox's tail
    # through HumanRace and gets its child there by skin (the skin-piece test).
    assert found == expected


def test_a_facial_hair_only_list_gets_no_child(vanilla):
    fsf = Plugin.load(game_data() / 'FSF.esm')
    fox = _rec(fsf, 'FSFFoxRace')
    beards = _rec(fsf, 'HeadPartsFSFCanineRace').copy()
    beards.form_id = FormID(fsf.encode_form_id(None, 0xF00))
    beards.get_subrecord('EDID').data = b'TestBeardRaces\0'
    beards.subrecords[:] = [s for s in beards.subrecords if s.signature != 'LNAM'] + \
        [SubRecord('LNAM', struct.pack('<I', _fid(fox)))]
    fsf.add_record(beards)
    hdpt = next(r for r in fsf if r.signature == 'HDPT' and r.get_subrecord('PNAM') is not None
                and r.get_subrecord('RNAM') is not None).copy()
    hdpt.form_id = FormID(fsf.encode_form_id(None, 0xF01))
    hdpt.get_subrecord('EDID').data = b'TestBeard\0'
    hdpt.get_subrecord('PNAM').data = struct.pack('<I', 4)
    hdpt.get_subrecord('RNAM').data = struct.pack('<I', _fid(beards))
    fsf.add_record(hdpt)
    report = add_child_races(fsf, vanilla, _specs())
    assert 'TestBeardRaces' not in report['added']
    assert 'HeadPartsFSFCanineRace' in report['added']


def test_running_again_changes_nothing(built, vanilla):
    _, fsf, report = built
    again = Plugin.load(OUT / 'FSF.esm')
    second = add_child_races(again, vanilla, _specs())
    assert second['made'] == [] and second['added'] == {}
    assert second['children'] == report['children'] and second['skins'] == report['skins']
    again.save(OUT / 'FSF_again.esm')
    assert (OUT / 'FSF_again.esm').read_bytes() == (OUT / 'FSF.esm').read_bytes()


def test_a_rebuild_keeps_the_childs_own_head_parts(built, vanilla):
    """The child head is put on the child race in the CK; running again mustn't put the adult's back."""
    from fsftools.child_race import _head_runs
    _, fsf, _ = built
    again = Plugin.load(OUT / 'FSF.esm')
    fox = _rec(again, 'FSFFoxChildRace')
    runs = _head_runs(fox)
    assert set(runs) == {'MALE', 'FEMALE'}
    a, b = runs['MALE']
    heads = [s for s in fox.subrecords[a:b] if s.signature == 'HEAD']
    own = _fid(next(r for r in again if r.signature == 'HDPT'))       # stands in for a CK child head
    heads[0].data = struct.pack('<I', own)
    fox.subrecords[b:b] = [SubRecord('INDX', struct.pack('<I', 9)), SubRecord('HEAD', struct.pack('<I', own))]
    want = {sex: [(s.signature, bytes(s.data)) for s in fox.subrecords[x:y]]
            for sex, (x, y) in _head_runs(fox).items()}

    report = add_child_races(again, vanilla, _specs())
    fox = _rec(again, 'FSFFoxChildRace')
    assert {sex: [(s.signature, bytes(s.data)) for s in fox.subrecords[x:y]]
            for sex, (x, y) in _head_runs(fox).items()} == want
    assert 'FSFFoxChildRace: kept its own head parts' in report['notes']
    assert not any('FSFHyenaChildRace' in n for n in report['notes'] if 'head parts' in n)
    # Everything else is still the adult's (looks) and ChildRace's (behaviour).
    adult = _rec(again, 'FSFFoxRace')
    assert _subs(fox, 'BNAM') == _subs(adult, 'BNAM') and not {s.signature for s in fox.subrecords} & CHARGEN


def _fstt(rec) -> dict:
    """Each sex's FSTT text, by the MNAM/FNAM section it sits in."""
    out, sex = {}, None
    for s in rec.subrecords:
        if s.signature in ('MNAM', 'FNAM'):
            sex = s.signature
        elif s.signature == 'FSTT':
            out[sex] = bytes(s.data)
    return out


def test_a_rebuild_keeps_the_childs_own_face_skin_tones(built, vanilla):
    """A child's face tones come from its own FSTT group (male_default and female_default on one
    list, so one head material matches both); it's set in the CK, and running again mustn't put
    the adult's back."""
    _, fsf, _ = built
    again = Plugin.load(OUT / 'FSF.esm')
    fox = _rec(again, 'FSFFoxChildRace')
    assert len(fox.get_subrecords('FSTT')) == 1          # one per race, in the female section
    own = b'FSFFoxChildFaceSkinTones\0'
    fox.get_subrecord('FSTT').data = own
    hyena = _fstt(_rec(again, 'FSFHyenaChildRace'))

    report = add_child_races(again, vanilla, _specs())
    assert _fstt(_rec(again, 'FSFFoxChildRace')) == {'FNAM': own}
    assert _fstt(_rec(again, 'FSFHyenaChildRace')) == hyena == _fstt(_rec(again, 'FSFHyenaRace'))
    assert 'FSFFoxChildRace: kept its own face skin tones (FSTT)' in report['notes']
    assert not any('FSFHyenaChildRace' in n for n in report['notes'] if 'FSTT' in n)


def test_head_runs_are_each_sexs_head_parts(built):
    from fsftools.child_race import _head_runs
    _, fsf, _ = built
    for adult in ADULTS:
        a = _rec(fsf, adult)
        runs = _head_runs(a)
        assert set(runs) == {'MALE', 'FEMALE'}
        in_runs = [s for x, y in runs.values() for s in a.subrecords[x:y] if s.signature == 'HEAD']
        assert len(in_runs) == len(a.get_subrecords('HEAD'))
        for sex, (x, y) in runs.items():
            assert a.subrecords[x - 1].signature == ('MNAM' if sex == 'MALE' else 'FNAM')


def test_new_records_are_own_and_new(built):
    before, fsf, report = built
    old = {_fid(r) for r in before}
    assert sorted(report['made']) == sorted([SKIN, *ADULTS.values()])
    for edid in report['made']:
        f = _fid(_rec(fsf, edid))
        assert f >> 24 == fsf.own_file_index() and f not in old


# --- sf_racecheck: the child-race rule and the shared skin ------------------------------------

def _racecheck(plugin_path, tmp_path):
    """sf_racecheck's PluginSet over the test view, with `plugin_path` as FSF.esm."""
    import shutil

    import sf_racecheck
    from fsftools.overlay import merged_view
    over = tmp_path / 'over'
    over.mkdir()
    shutil.copy(plugin_path, over / 'FSF.esm')
    view = merged_view(game_data(), over, replaces=[], hide=[], where=tmp_path / 'view')
    data = [str(view)]
    rep = sf_racecheck.Report()
    order = sf_racecheck.load_order_names(data, plugin=str(view / 'FSF.esm'))
    plugins = sf_racecheck.load_plugins(rep, data, order)
    return sf_racecheck, rep, plugins, sf_racecheck.official_plugins(order), data


def _said(rep, level, area):
    return [f[2] for f in rep.findings if f[0] == level and f[1] == area]


def test_a_child_race_must_be_named_for_its_adult():
    races = list(load_races(RACES).values())
    races[0].child_race_editorid = 'FSFKitRace'
    with pytest.raises(ChildRaceError, match='must be named'):
        specs_from_races(races)


def test_racecheck_pairs_each_child_with_its_adult_by_name(built, tmp_path):
    rc, rep, plugins, official, _ = _racecheck(OUT / 'FSF.esm', tmp_path)
    for adult, child in ADULTS.items():
        for race in (adult, child):
            pair = rc.child_pair(rep, rc.find_race(plugins, race), plugins)
            assert (pair[0].editor_id, pair[1].editor_id) == (adult, child)
            rc.check_child_races(rep, rc.find_race(plugins, race), plugins, official)
    assert _said(rep, rc.FAIL, 'child') == []
    assert len(_said(rep, rc.OK, 'child')) == 4


def test_racecheck_reports_a_record_naming_the_adult_but_not_the_child(built, tmp_path, vanilla):
    fsf = Plugin.load(OUT / 'FSF.esm')
    fox_child = _fid(_rec(fsf, 'FSFFoxChildRace'))
    arma = _rec(fsf, 'FSF_AA_Clothes_Vladimir_Skin')
    arma.subrecords[:] = [s for s in arma.subrecords
                          if not (s.signature == 'MODL' and _u32(s) == fox_child)]
    # A list only a beard uses names the fox and not its child: that's right.
    beards = _rec(fsf, 'HeadPartsFSFCanineRace').copy()
    beards.form_id = FormID(fsf.encode_form_id(None, fsf.header.next_object_id))
    beards.get_subrecord('EDID').data = b'TestBeardRaces\0'
    beards.subrecords[:] = [s for s in beards.subrecords if s.signature != 'LNAM'] + \
        [SubRecord('LNAM', struct.pack('<I', _fid(_rec(fsf, 'FSFFoxRace'))))]
    fsf.add_record(beards)
    hdpt = next(r for r in fsf if r.signature == 'HDPT' and r.get_subrecord('PNAM') is not None
                and r.get_subrecord('RNAM') is not None).copy()
    hdpt.form_id = FormID(fsf.encode_form_id(None, fsf.header.next_object_id + 1))
    hdpt.get_subrecord('EDID').data = b'TestBeard\0'
    hdpt.get_subrecord('PNAM').data = struct.pack('<I', 4)
    hdpt.get_subrecord('RNAM').data = struct.pack('<I', _fid(beards))
    fsf.add_record(hdpt)
    fsf.header.next_object_id += 2
    fsf.save(tmp_path / 'FSF.esm')
    rc, rep, plugins, official, _ = _racecheck(tmp_path / 'FSF.esm', tmp_path)
    rc.check_child_races(rep, rc.find_race(plugins, 'FSFFoxRace'), plugins, official)
    fails = [f for f in rep.findings if f[0] == rc.FAIL and f[1] == 'child']
    assert len(fails) == 1 and 'FSFFoxChildRace' in fails[0][2]
    assert [d for d in fails[0][3] if d.startswith(('ARMA', 'FLST'))] == \
        ['ARMA FSF_AA_Clothes_Vladimir_Skin']


def test_racecheck_leaves_an_adult_hair_list_without_the_child(built, tmp_path):
    """FSFHair.esm's FSFCanine_HairRaces names the adults only: children wear their own fitted
    child hairs, valid by lists of their own. A hair's extra parts (beads, ties) share its list. A
    list only an extra part uses (a tongue) still needs the child: a child in the adult's mouth."""
    fsf = Plugin.load(OUT / 'FSF.esm')
    fox = _fid(_rec(fsf, 'FSFFoxRace'))
    template = next(r for r in fsf if r.signature == 'HDPT' and r.get_subrecord('PNAM') is not None
                    and r.get_subrecord('RNAM') is not None and r.get_subrecord('DATA') is not None)
    next_id = fsf.header.next_object_id

    def add(rec, edid):
        nonlocal next_id
        rec.form_id = FormID(fsf.encode_form_id(None, next_id))
        next_id += 1
        rec.get_subrecord('EDID').data = edid.encode() + b'\0'
        fsf.add_record(rec)
        return rec

    def races_list(edid):
        lst = add(_rec(fsf, 'HeadPartsFSFCanineRace').copy(), edid)
        lst.subrecords[:] = [s for s in lst.subrecords if s.signature != 'LNAM'] + [SubRecord('LNAM', struct.pack('<I', fox))]
        return lst

    def part(edid, pnam, flags, lst):
        h = add(template.copy(), edid)
        h.get_subrecord('PNAM').data = struct.pack('<I', pnam)
        h.get_subrecord('DATA').data = bytes([flags])
        h.get_subrecord('RNAM').data = struct.pack('<I', _fid(lst))

    hair = races_list('TestHairRaces')
    part('TestHair', 3, 0x03, hair)
    part('TestHair_Beads', 0, 0x0B, hair)
    tongue = races_list('TestTongueRaces')
    part('TestTongue', 0, 0x0B, tongue)
    fsf.header.next_object_id = next_id
    fsf.save(tmp_path / 'FSF.esm')
    rc, rep, plugins, official, _ = _racecheck(tmp_path / 'FSF.esm', tmp_path)
    rc.check_child_races(rep, rc.find_race(plugins, 'FSFFoxRace'), plugins, official)
    fails = [f for f in rep.findings if f[0] == rc.FAIL and f[1] == 'child']
    assert len(fails) == 1, fails
    assert [d for d in fails[0][3] if d.startswith(('ARMA', 'FLST'))] == ['FLST TestTongueRaces']


def test_racecheck_wants_no_facebones_beside_a_child_hair(tmp_path):
    """Vanilla's 9 child hairs (meshes\\actors\\child\\mesh\\hairs) have no _facebones twin, and our
    fitted child hairs needn't either. An adult hair, or a child's head, still does."""
    import sf_racecheck as rc

    class Part:
        def __init__(self, edid, pnam):
            self.editor_id, self.pnam = edid, pnam

        def get_subrecord(self, sig):
            if sig == 'MODL':
                return SubRecord('MODL', f'Test\\{self.editor_id}.nif\0'.encode())
            return SubRecord('PNAM', struct.pack('<I', self.pnam)) if sig == 'PNAM' else None
    for name in ('Hair', 'Head'):
        nif = tmp_path / 'meshes' / 'Test' / f'{name}.nif'
        nif.parent.mkdir(parents=True, exist_ok=True)
        nif.write_bytes(b'')
    data = [str(tmp_path)]
    for part, child_hair, level in ((Part('Hair', 3), True, rc.INFO), (Part('Hair', 3), False, rc.FAIL)):
        rep = rc.Report()
        rc.check_head_nif(rep, data, part, None, child_hair=child_hair)
        got = [f[0] for f in rep.findings if 'facebones' in f[2].lower()]
        assert got == [level], (part.editor_id, child_hair, rep.findings)


def test_a_child_hair_is_a_hair_and_the_extra_parts_it_pulls_in():
    """Ponytail_HairTie and Even_Buzz_Front are extra parts (types 0 and 11) of fitted child hairs;
    vanilla's child ponytail_hairtie.nif has no _facebones either. A child's head and mouth aren't."""
    import sf_racecheck as rc

    class Part:
        def __init__(self, edid, pnam, extras=()):
            self.editor_id, self.pnam, self.extras = edid, pnam, extras

        def get_subrecord(self, sig):
            return SubRecord('PNAM', struct.pack('<I', self.pnam)) if sig == 'PNAM' else None

        def get_subrecords(self, sig):
            return [SubRecord('HNAM', struct.pack('<I', i)) for i in range(len(self.extras))] if sig == 'HNAM' else []
    tie, buzz, tongue = Part('Tie', 0), Part('Buzz', 11), Part('Tongue', 0)
    ponytail, buzzcut = Part('Ponytail', 3, [tie]), Part('Buzzcut', 3, [buzz])
    teeth, head = Part('Teeth', 8, [tongue]), Part('Head', 1)

    class Plugins:
        def resolve_form_id(self, fid, plugin):
            return plugin.extras[int(getattr(fid, 'value', fid))]
    for p in (ponytail, buzzcut, teeth, head, tie, buzz, tongue):
        p.plugin = p
    got = rc.child_hair_parts([ponytail, buzzcut, teeth, head, tie, buzz, tongue], Plugins())
    assert got == {id(ponytail), id(buzzcut), id(tie), id(buzz)}


def test_racecheck_wants_no_chargen_morphs_on_a_child_head(tmp_path):
    """Vanilla's child heads, teeth and eyebrows have performance morphs (TMPP) only: a child has
    no chargen. An adult head without TCMP still fails."""
    import sf_racecheck as rc

    class Mrph:
        def get_subrecord(self, sig):
            return SubRecord('TMPP', b'meshes\\morphs\\Test\\Performance\0') if sig == 'TMPP' else None
    for child, level in ((True, rc.INFO), (False, rc.FAIL)):
        rep = rc.Report()
        rc.check_morphs(rep, [str(tmp_path)], Mrph(), [], None, child=child)
        got = [f[0] for f in rep.findings if 'TCMP' in f[2]]
        assert got == [level], (child, rep.findings)


def test_racecheck_takes_a_shared_skin_piece_for_another_child(built, tmp_path):
    rc, rep, plugins, _, data = _racecheck(OUT / 'FSF.esm', tmp_path)
    rc.check_body(rep, data, rc.find_race(plugins, 'FSFFoxChildRace'), plugins, None, None)
    assert _said(rep, rc.FAIL, 'body') == []
    assert any('FSFHyena_AA_Naked_Tail: a piece for FSFHyenaChildRace' in m
               for m in _said(rep, rc.OK, 'body'))
    assert not [m for m in _said(rep, rc.WARN, 'body') if 'Armor Race' in m]


# --- sf_racecheck: a child race's own head ------------------------------------------------------

def _own_head_check(tmp_path, edit=None):
    """check_child_races over fsfdata.child_view(own_head=True): the fox child wears FSFFoxChild_Head,
    the hyena child the adult's. `edit(fsf)` changes the view's FSF.esm first."""
    import sf_racecheck as rc
    from fsfdata import child_view
    view = child_view(tmp_path, own_head=True)
    if edit is not None:
        fsf = Plugin.load(view / 'FSF.esm')
        edit(fsf)
        target = (view / 'FSF.esm').resolve()
        (view / 'FSF.esm').unlink()                   # a link into the overlay: replace, not write through
        fsf.save(view / 'FSF.esm')
        assert target.exists()
    data = [str(view)]
    rep = rc.Report()
    order = rc.load_order_names(data, plugin=str(view / 'FSF.esm'))
    plugins = rc.load_plugins(rep, data, order)
    for adult in ADULTS:
        rc.check_child_races(rep, rc.find_race(plugins, adult), plugins, rc.official_plugins(order), data)
    return rc, rep


def test_racecheck_passes_a_childs_own_head(tmp_path):
    rc, rep = _own_head_check(tmp_path)
    assert _said(rep, rc.FAIL, 'child') == [] and _said(rep, rc.WARN, 'child') == []
    ok = _said(rep, rc.OK, 'child')
    assert any(m.startswith('FSFFoxChildRace male/female head FSFFoxChild_Head: its own head') for m in ok), ok
    info = _said(rep, rc.INFO, 'child')
    assert any(m.startswith("FSFHyenaChildRace male head FSFCanine_Male_Head: the adult's head") for m in info), info


def test_racecheck_warns_of_a_child_head_flagged_male_or_female(tmp_path):
    """Bad Dog, 12-03: a child head flagged male+female doesn't show in the CK."""
    def edit(fsf):
        head = _rec(fsf, 'FSFFoxChild_Head')
        head.get_subrecord('DATA').data = bytes([bytes(head.get_subrecord('DATA').data)[0] | 0x06])
    rc, rep = _own_head_check(tmp_path, edit)
    assert _said(rep, rc.WARN, 'child') == ['FSFFoxChildRace: 1 head part(s) flagged male or female']


def test_racecheck_reports_a_child_head_whose_race_list_leaves_the_child_out(tmp_path):
    def edit(fsf):
        lst = _rec(fsf, 'FSFFoxChildHeadRaces')
        lst.get_subrecord('LNAM').data = struct.pack('<I', _fid(_rec(fsf, 'FSFHyenaChildRace')))
    rc, rep = _own_head_check(tmp_path, edit)
    fails = _said(rep, rc.FAIL, 'child')
    assert fails == ["FSFFoxChildRace male/female head FSFFoxChild_Head: its race list "
                     "(FSFFoxChildHeadRaces) doesn't name FSFFoxChildRace"], fails


# A child's face is built at runtime (vanilla ships no child FaceGen): the game swaps the head
# material's colour for the STON entry of the list the race's FSTT gives the NPC's sex -- only if
# that colour is an entry. Found in game 12-03: children showed the bare albedo until the fox
# child head had a material of its own whose colour was entry 0.

def test_racecheck_passes_a_child_head_whose_colour_is_its_tone_lists(tmp_path):
    from fsfdata import CHILD_TONE_LIST
    rc, rep = _own_head_check(tmp_path)
    ok = _said(rep, rc.OK, 'child tones')
    assert ok == [f"FSFFoxChildRace male/female head FSFFoxChild_Head: its material's colour is an "
                  f"entry of {CHILD_TONE_LIST}"], ok
    assert _said(rep, rc.WARN, 'child tones') == []


def test_a_race_knows_its_childrens_tone_lists(tmp_path):
    """RaceAppearance.child_tones: (how many, list) per sex, from the child race's FSTT defaults --
    what a child's STON indexes. The fox child has its own group, the hyena child the adult's."""
    from fsfdata import CHILD_TONE_LIST, child_view
    from fsftools.load_order import load_plugins, order_for_plugin
    from fsftools.race_data import RaceAppearance, avm_index, race_avm, tint_plugin_path
    view = child_view(tmp_path, own_head=True)
    order = order_for_plugin(view, 'FSF.esm')
    plugins = load_plugins(view, order)
    base = avm_index(plugins, order)
    cfgs = load_races(RACES)
    apps = {}
    for edid in ('FSFFoxRace', 'FSFHyenaRace'):
        tint = Plugin.load(str(tint_plugin_path(cfgs[edid].tint_plugin, view)), only_signatures={'AVMD'})
        apps[edid] = RaceAppearance(cfgs[edid], plugins, race_avm(base, tint), view)
    fox = apps['FSFFoxRace']
    assert fox.child_tones == {'MALE': (13, CHILD_TONE_LIST), 'FEMALE': (13, CHILD_TONE_LIST)}
    assert not [w for w in fox.warnings if 'rolled again' in w], "the lists are as long as the adult's"
    hyena = apps['FSFHyenaRace'].child_tones
    assert {s: name for s, (_n, name) in hyena.items()} == {
        'MALE': 'SimpleGroup_FSFHyenaFaceSkinTones_male_default',
        'FEMALE': 'SimpleGroup_FSFHyenaFaceSkinTones_female_default'}
    # A designed skin_tone for a child is held to the child list (and the body's).
    body = fox._tone_limits(fox.avm).get('FEMALE')
    assert fox.tone_count('FEMALE', None, child=True) == min([b for b in [body] if b] + [(13, CHILD_TONE_LIST)])


def test_racecheck_warns_when_boys_and_girls_take_different_tone_lists(tmp_path):
    """The adult's group, as a child race built from it has: one head's colour can't be in both."""
    def edit(fsf):
        _rec(fsf, 'FSFFoxChildRace').get_subrecord('FSTT').data = b'FSFFoxFaceSkinTones\0'
    rc, rep = _own_head_check(tmp_path, edit)
    warns = _said(rep, rc.WARN, 'child tones')
    assert warns == ["FSFFoxChildRace: its FSTT (FSFFoxFaceSkinTones) gives boys and girls different "
                     "tone lists, so one child head's colour can't be an entry of both"], warns


def test_racecheck_warns_when_a_child_heads_colour_isnt_in_its_tone_list(tmp_path):
    from fsfdata import CHILD_TONES_GROUP
    other = b'SimpleGroup_FSFFoxFaceSkinTones_female_default\0'

    def edit(fsf):
        for s in _rec(fsf, CHILD_TONES_GROUP).get_subrecords('VNAM'):
            s.data = other
    rc, rep = _own_head_check(tmp_path, edit)
    warns = _said(rep, rc.WARN, 'child tones')
    assert warns == ["FSFFoxChildRace male/female head FSFFoxChild_Head: its material's colour isn't an "
                     "entry of SimpleGroup_FSFFoxFaceSkinTones_female_default -- children show the bare "
                     "albedo, no skin tones"], warns
