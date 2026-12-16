"""npc_templates: an NPC that takes its look from a template keeps doing so when everyone the template
leads to is furrified. Stubs, then vanilla's hireable specialists."""
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools.npc_templates import look_sources, template_users  # noqa: E402

TRAITS, STATS = 1, 2


class Sub:
    def __init__(self, sig, data):
        self.signature, self.data = sig, data

    def get_form_id(self, at):
        return struct.unpack_from('<I', self.data, at)[0]


class Rec:
    plugin = 'P'

    def __init__(self, form_id, edid, sig='NPC_', flags=0, tplt=None, traits=None, entries=(), race='HumanRace'):
        self.form_id, self.editor_id, self.signature, self.race = form_id, edid, sig, race
        self.subrecords = []
        if sig == 'NPC_':
            self.subrecords.append(Sub('ACBS', bytes(14) + struct.pack('<H', flags)))
        if tplt is not None:
            self.subrecords.append(Sub('TPLT', struct.pack('<I', tplt)))
        if traits is not None:
            self.subrecords.append(Sub('TPTA', struct.pack('<15I', traits, *[0] * 14)))
        self.subrecords += [Sub('LVLO', struct.pack('<III', 1, e, 1)) for e in entries]

    def get_subrecord(self, sig):
        return next(iter(self.get_subrecords(sig)), None)

    def get_subrecords(self, sig):
        return [s for s in self.subrecords if s.signature == sig]


class World:
    def __init__(self, *recs):
        self.recs = {r.form_id: r for r in recs}

    def resolve_form_id(self, fid, plugin):
        return self.recs.get(getattr(fid, 'value', fid))

    def resolve_reference(self, rec, sig):
        return SimpleNamespace(editor_id=rec.race)

    def __getitem__(self, edid):
        return next(r for r in self.recs.values() if r.editor_id == edid)


FACES = (Rec(1, 'FaceF'), Rec(2, 'FaceM'))


def names(world, edid):
    found = look_sources(world[edid], world)
    return None if found is None else sorted(r.editor_id for r in found)


def test_the_look_comes_through_lists_and_templates_of_templates():
    w = World(*FACES, Rec(3, 'Inner', 'LVLN', entries=[2]), Rec(4, 'Faces', 'LVLN', entries=[1, 3]),
              Rec(5, 'Generic', flags=TRAITS, tplt=9, traits=4), Rec(6, 'Payload', flags=TRAITS, tplt=5, traits=5))
    assert names(w, 'Payload') == ['FaceF', 'FaceM']


def test_the_default_template_is_used_when_traits_has_none_of_its_own():
    w = World(*FACES, Rec(5, 'A', flags=TRAITS, tplt=1), Rec(6, 'B', flags=TRAITS, tplt=2, traits=0))
    assert names(w, 'A') == ['FaceF']
    assert names(w, 'B') == ['FaceM']


def test_a_template_for_something_else_is_not_a_look():
    w = World(*FACES, Rec(5, 'A', flags=STATS, tplt=1, traits=1))
    assert names(w, 'A') == ['A']


@pytest.mark.parametrize('recs', [
    [Rec(5, 'A', flags=TRAITS, tplt=0x99)],                                          # not in the load order
    [Rec(5, 'A', flags=TRAITS)],                                                     # names none
    [Rec(5, 'A', flags=TRAITS, tplt=6), Rec(6, 'L', 'LVLN')],                        # an empty list
    [Rec(5, 'A', flags=TRAITS, tplt=6), Rec(6, 'L', 'LVLN', entries=[1, 0x99])],     # one entry unknown
    [Rec(5, 'A', flags=TRAITS, tplt=6), Rec(6, 'B', flags=TRAITS, tplt=5)],          # a loop
])
def test_a_template_that_cannot_be_followed_gives_nothing(recs):
    assert names(World(*FACES, *recs), 'A') is None


def users(world, planned, **kw):
    kw = {'own_look': set(), 'stay_human': set(), 'crowds': False, **kw}
    return template_users([world[e] for e in planned], world, **kw)


def crew(*extra, **face):
    return World(*FACES, Rec(4, 'Faces', 'LVLN', entries=[1, 2]), Rec(5, 'Crew', flags=TRAITS, tplt=4), *extra)


def test_it_keeps_its_template_when_everyone_there_is_furrified():
    assert users(crew(), ['Crew', 'FaceF', 'FaceM']) == {'Crew'}


def test_it_gets_its_own_look_when_someone_there_is_not():
    assert users(crew(), ['Crew', 'FaceF']) == set()


def test_someone_the_odds_left_human_is_meant_to_be():
    assert users(crew(), ['Crew', 'FaceF'], stay_human={'FaceM'}) == {'Crew'}


def test_a_design_or_pin_beats_the_template():
    assert users(crew(), ['Crew', 'FaceF', 'FaceM'], own_look={'Crew'}) == set()


def test_a_family_member_keeps_the_family_race():
    w = World(*FACES, Rec(5, 'Cora', flags=TRAITS, tplt=1), Rec(6, 'SamCopy', flags=TRAITS, tplt=7), Rec(7, 'Sam'))
    coes = {'Cora': 'surname:Coe', 'Sam': 'surname:Coe', 'SamCopy': 'surname:Coe'}
    assert users(w, ['Cora', 'SamCopy', 'Sam', 'FaceF'], groups=coes) == {'SamCopy'}


def test_a_designed_npc_in_the_middle_is_the_look():
    w = crew(Rec(6, 'Payload', flags=TRAITS, tplt=5))
    assert users(w, ['Payload', 'Crew'], own_look={'Crew'}) == {'Payload'}


def test_robots_and_crowds():
    w = World(Rec(1, 'Robot', race='RobotRace'), Rec(2, 'Extra', race='HumanCrowdRace'),
              Rec(5, 'A', flags=TRAITS, tplt=1), Rec(6, 'B', flags=TRAITS, tplt=2))
    assert users(w, ['A', 'B']) == {'A'}, 'not human: nothing to furrify'
    assert users(w, ['A', 'B'], crowds=True) == {'A', 'B'}, 'crowds are furrified through their outfits'


def test_vanilla_specialists_come_from_a_list_of_both_sexes():
    from fsfdata import game_data
    from fsftools.load_order import load_plugins, npc_sex
    plugins = load_plugins(game_data(), ['Starfield.esm'])
    npc = plugins.get_record_by_edid('NPC_', 'EncCrew_PayloadSpecialist')
    found = look_sources(npc, plugins)
    assert len(found) == 32
    assert {npc_sex(r) for r in found} == {'MALE', 'FEMALE'}
    assert all(r.editor_id.startswith('EncCitizenFace') for r in found)
