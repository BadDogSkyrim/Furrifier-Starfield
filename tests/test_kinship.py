"""Kinship: surname families, quest copies, children's parents, and the races they get.

The functional tests read the game's own NPCs (the full load order through the test view)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.config import SchemeConfig, load_builtin, load_races  # noqa: E402
from fsftools.kinship import (KinConfig, Kinship, Person, copy_groups, name_words,  # noqa: E402
                              stem_parent, surname)
from fsftools.probability import RaceAssigner  # noqa: E402
from tests.fsfdata import BUILTIN, RACES, game_data  # noqa: E402

FOX, HYENA = 'FSFFoxRace', 'FSFHyenaRace'
CFG = KinConfig(role_words={'Security', 'Captain', 'Resident'}, not_family={'Spacer King'},
                surnames={'Coe', 'King'})


def P(edid, name, sex='MALE', unique=True, child=False, beard=None):
    return Person(edid, name, sex, unique, child, 'CLASS_CITIZEN', beard)


# --- the rules, on made-up people ---------------------------------------------------------------

def test_name_words_drop_nicknames_and_suffixes():
    assert name_words('Robert "Bob" Smith Jr.') == ['Robert', 'Smith']
    assert name_words('Dr. Lorelei Da Costa (Ghost)') == ['Dr.', 'Lorelei', 'Da', 'Costa']


def test_surnames():
    assert surname('Sam Coe', CFG) == 'Coe'
    assert surname('Cora Coe Jr', CFG) == 'Coe'
    assert surname('Coe', CFG) is None, 'one word is no surname'
    assert surname('Spacer King', CFG) is None, 'not_family'
    assert surname('Akila Security', CFG) is None
    assert surname('Jane Doe', CFG) is None, 'not a listed surname'


def test_copies_need_one_name_one_sex_and_a_unique_record():
    people = {p.edid: p for p in [
        P('A1', 'Andreja', 'FEMALE'), P('A2', 'Andreja', 'FEMALE', unique=False),
        P('R1', 'Resident', 'MALE'), P('R2', 'Resident', 'MALE'),            # a role word
        P('C1', 'Customer', 'MALE'), P('C2', 'Customer', 'FEMALE'),          # both sexes: a role
        P('N1', 'Nobody', unique=False), P('N2', 'Nobody', unique=False),    # nobody Unique
    ]}
    assert copy_groups(people, CFG) == {'A1': ['A1', 'A2']}


def test_the_lead_is_the_first_unique_record():
    people = {p.edid: p for p in [P('A', 'Heller', unique=False), P('B', 'Heller'), P('C', 'Heller')]}
    assert copy_groups(people, CFG) == {'B': ['A', 'B', 'C']}


def test_stem_parents():
    adults = {'City_AC_FABQ09_Mother', 'City_NA_FABQ13_Parent', 'X_Dad02'}
    assert stem_parent('City_AC_FABQ09_Daughter', adults) == 'City_AC_FABQ09_Mother'
    assert stem_parent('City_NA_FABQ13_Kid02', adults) == 'City_NA_FABQ13_Parent'
    assert stem_parent('X_Son', adults) == 'X_Dad02'
    assert stem_parent('Y_Son', adults) is None


def test_a_copys_beard_follows_its_own_record():
    people = {p.edid: p for p in [P('A', 'Jarek', beard='Goatee'), P('B', 'Jarek', beard='Full'),
                                  P('C', 'Jarek'), P('D', 'Sam', beard='Full'), P('E', 'Sam', beard='Full')]}
    kin = Kinship(people, CFG, SchemeConfig())
    assert kin.beard_rule('A') == ('pick', 1) and kin.beard_rule('B') == ('pick', 0)
    assert kin.beard_rule('C') == 'none', 'no beard of its own while another copy has one'
    assert kin.beard_rule('D') is None and kin.beard_rule('E') is None, 'the same beard: rolled once'


def test_a_pinned_child_keeps_its_pin_over_its_parent():
    """A child placed by its EditorID stem follows its parent, unless it's pinned itself:
    [npc_assignments] (and a design's race) win, as the docs promise."""
    people = {p.edid: p for p in [P('X_Mother', 'Ann', 'FEMALE'), P('X_Daughter', 'Bea', 'FEMALE', child=True)]}
    s = SchemeConfig(proportions={HYENA: 100}, npc_assignments={'X_Daughter': FOX})
    a = RaceAssigner(s, load_races(RACES), Kinship(people, CFG, s))
    assert a.assign('X_Mother', 'CLASS_CITIZEN')[0] == HYENA
    assert a.assign('X_Daughter', 'CLASS_CITIZEN')[0] == FOX
    assert a.why['X_Daughter'] == 'pinned'


def test_different_vanilla_beards_get_different_furry_ones():
    from fsftools.furrify_npc import NpcChange, _plan_head_parts

    class Part:
        def __init__(self, edid):
            self.editor_id = edid

    class App:
        base_parts = {'MALE': []}
        facial_hair = {'MALE': [Part('b0'), Part('b1'), Part('b2')]}
        beard_colors = {}

    picks = []
    for rule in (('pick', 0), ('pick', 1)):
        c = NpcChange('x', None, 'MALE', FOX)
        _plan_head_parts(c, App, 'lead', rule)
        picks.append(c.head_parts)
    assert picks[0] != picks[1] and all(len(p) == 1 for p in picks)
    c = NpcChange('x', None, 'MALE', FOX)
    _plan_head_parts(c, App, 'lead', 'none')
    assert c.head_parts == []


# --- on the game's NPCs -------------------------------------------------------------------------

@pytest.fixture(scope='module')
def game():
    from fsftools.classify import Classifier
    from fsftools.kinship import collect_people
    from fsftools.plugin_loader import load_full_order, load_plugins
    data = game_data()
    order = [n for n in load_full_order(data) if not n.lower().startswith('fsf')]
    plugins = load_plugins(data, order)
    builtin = load_builtin(BUILTIN)
    people, _ = collect_people(plugins, order, Classifier(builtin.rules), data)
    return plugins, people, builtin


def assigner(game, **scheme):
    _, people, builtin = game
    s = SchemeConfig(proportions={FOX: 50, HYENA: 50}, **scheme)
    a = RaceAssigner(s, load_races(RACES), Kinship(people, builtin.kin, s))
    return a, (lambda e: (a.assign(e, people[e].cls) or (None,))[0])


COES = ['Companion_SamCoe', 'LC165_Lodge_SamCoe', 'FC_AC_JacobCoe', 'COM_CoraCoe', 'MQ401g_CoraCoe']
KATZ = ['UC_NA_MamaKatz', 'UC_NA_PapaKatz', 'UC_NA_BobbyKatz']


def test_a_surname_family_shares_a_race_and_breed(game):
    a, race = assigner(game)
    for family in (COES, KATZ):
        assert len({race(e) for e in family}) == 1, family
        assert len({a.assign(e, game[1][e].cls) for e in family}) == 1, family
    assert game[1]['UC_NA_BobbyKatz'].child and game[1]['COM_CoraCoe'].child


def test_role_words_make_no_family(game):
    _, people, builtin = game
    kin = Kinship(people, builtin.kin, SchemeConfig())
    for e, p in people.items():
        words = name_words(p.name)
        if words and words[-1] in ('Security', 'Captain'):
            assert e not in kin.group_of, (e, p.name)


def test_quest_copies_share_what_is_rolled(game):
    a, race = assigner(game)
    for pair in (('Companion_SamCoe', 'LC165_Lodge_SamCoe'), ('SFBGS001_JarekVaruun', 'SFBGS001_HV_AnaskoVaruun')):
        assert len({a.appearance_signature_for(e) for e in pair}) == 1, pair
        assert len({race(e) for e in pair}) == 1, pair
        r, breed = a.assign(pair[0], game[1][pair[0]].cls)
        sex = game[1][pair[0]].sex
        assert len({a.assign_skin_tone(e, r, breed, sex) for e in pair}) == 1
        assert len({a.assign_phenotype(e, r, breed, sex) for e in pair}) == 1


def test_each_copy_keeps_its_own_hair(game):
    from fsftools.furrify_npc import npc_hair_parts
    plugins = game[0]
    hairs = [[h.editor_id for h in npc_hair_parts(plugins.get_record_by_edid('NPC_', e), plugins)]
             for e in ('SFBGS001_JarekVaruun', 'SFBGS001_HV_AnaskoVaruun')]
    assert hairs[0] and hairs[1] and hairs[0] != hairs[1], hairs


def test_a_pin_moves_the_whole_family(game):
    _, race = assigner(game, npc_assignments={'Companion_SamCoe': HYENA})
    assert {race(e) for e in COES} == {HYENA}
    _, race = assigner(game, npc_assignments={'Companion_SamCoe': FOX})
    assert {race(e) for e in COES} == {FOX}


def test_disagreeing_pins_split_the_family(game):
    a, race = assigner(game, npc_assignments={'FC_AC_JacobCoe': HYENA, 'Companion_SamCoe': FOX})
    assert race('FC_AC_JacobCoe') == HYENA
    assert race('Companion_SamCoe') == FOX and race('LC165_Lodge_SamCoe') == FOX, "a pin's copies follow it"
    assert race('COM_CoraCoe') == FOX, 'the rest follow the first pin by EditorID (Companion_SamCoe)'
    assert 'surname:Coe' in a.split


def test_an_excluded_member_stays_human_alone(game):
    _, race = assigner(game, npc_assignments={'Companion_SamCoe': FOX}, exclude_npcs=['FC_AC_JacobCoe'])
    assert race('FC_AC_JacobCoe') is None and race('COM_CoraCoe') == FOX


def test_a_child_follows_its_parent_by_editorid(game):
    for pin in (FOX, HYENA):
        a, race = assigner(game, npc_assignments={'City_AC_FABQ09_Mother': pin})
        assert race('City_AC_FABQ09_Daughter') == pin
        assert 'City_AC_FABQ09_Mother' in a.why['City_AC_FABQ09_Daughter']


def test_a_human_parent_keeps_the_child_human(game):
    _, race = assigner(game, exclude_npcs=['City_AC_FABQ09_Mother'])
    assert race('City_AC_FABQ09_Daughter') is None


def test_a_parents_table_places_a_child(game):
    a, race = assigner(game, npc_assignments={'FC_AC_JacobCoe': HYENA},
                       parents={'EncChildFaceF01': 'FC_AC_JacobCoe'})
    assert race('EncChildFaceF01') == HYENA and '[parents]' in a.why['EncChildFaceF01']


def test_a_child_with_no_parent_goes_by_class(game):
    a, race = assigner(game)
    assert race('EncChildFaceF01') in (FOX, HYENA)
    assert a.why['EncChildFaceF01'] == 'by class'
