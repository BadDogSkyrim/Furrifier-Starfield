"""furrify_npc.plan_npc: one NPC's race, child race, breed, tone and phenotype, and its design, in
one place. Stubs only: no game."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools import furrify_npc  # noqa: E402
from fsftools.furrify_npc import DesignError, plan_npc  # noqa: E402



class Assigner:
    def __init__(self, result):
        self.result = result

    def assign(self, edid, cls):
        return self.result

    def assign_skin_tone(self, edid, race, breed, sex, below=None):
        return 3 if below is None else below - 1

    def assign_phenotype(self, edid, race, breed, sex):
        return f'{sex}_{breed}_rolled'


RACES = {'FoxRace': SimpleNamespace(child_race_editorid='FoxChildRace',
                                    breeds=[SimpleNamespace(name='Red'), SimpleNamespace(name='Arctic')]),
         'WolfRace': SimpleNamespace(child_race_editorid=None, breeds=[])}
APPEARANCES = {'FoxRace': 'fox looks'}


class Plugins:
    def __init__(self, *races):
        self.races = races

    def get_record_by_edid(self, sig, edid):
        return object() if edid in self.races else None


@pytest.fixture
def looks(monkeypatch):
    """What plan_npc hands plan_individual_furrification."""
    calls = []

    def plan(npc, appearance, breed, tone, phenotype, assigner, **kw):
        calls.append(dict(appearance=appearance, breed=breed, tone=tone, phenotype=phenotype, **kw))
        return 'change'
    monkeypatch.setattr(furrify_npc, 'plan_individual_furrification', plan)
    monkeypatch.setattr('fsftools.load_order.npc_sex', lambda npc: 'FEMALE')
    return calls


def plan(result, child=False, design=None, plugins=Plugins('FoxChildRace'), appearances=APPEARANCES):
    return plan_npc(object(), 'Someone', 'CLASS_CITIZEN', child, Assigner(result), RACES, appearances,
                    plugins, design=design)


def design(**kw):
    return SimpleNamespace(**{**dict(breed=None, skin_tone=None, phenotype=None, hair=None), **kw})


def test_the_odds_leave_an_adult_and_a_child_human(looks):
    assert (plan(None).race, plan(None).skipped) == ('HumanRace', 'human')
    assert plan(None, child=True).race == 'ChildRace'
    assert not looks


def test_a_child_takes_its_races_child_race(looks):
    got = plan(('FoxRace', 'Red'), child=True)
    assert (got.race, got.change) == ('FoxChildRace', 'change')
    assert looks[0]['child_race'] == 'FoxChildRace' and looks[0]['phenotype'] is None, 'no face shaping'


def test_a_child_whose_race_has_no_child_race_stays_human(looks):
    for result, plugins in ((('WolfRace', None), Plugins()), (('FoxRace', 'Red'), Plugins())):
        got = plan(result, child=True, plugins=plugins)
        assert (got.race, got.skipped, got.adult_race) == ('ChildRace', 'no_child_race', result[0])
    assert not looks


def test_a_race_without_config_is_counted_but_not_furrified(looks):
    got = plan(('WolfRace', None))
    assert (got.race, got.skipped, got.change) == ('WolfRace', 'no_config', None)


def test_the_rolls(looks):
    got = plan(('FoxRace', 'Red'))
    assert got.change == 'change' and got.race == 'FoxRace'
    assert (looks[0]['breed'], looks[0]['tone'], looks[0]['phenotype']) == ('Red', 3, 'FEMALE_Red_rolled')
    assert looks[0]['keep_hair_from'] is None


def test_a_design_replaces_the_rolls(looks):
    plan(('FoxRace', 'Red'), design=design(breed='Arctic', skin_tone=7, phenotype='mine', hair='keep'))
    call = looks[0]
    assert (call['breed'], call['tone'], call['phenotype']) == ('Arctic', 7, 'mine')
    assert call['keep_hair_from'] is not None, "a design's hair = 'keep' keeps it"
    assert call['design'] is not None


def test_a_designed_breed_rolls_its_own_phenotype(looks):
    plan(('FoxRace', 'Red'), design=design(breed='Arctic'))
    assert looks[0]['phenotype'] == 'FEMALE_Arctic_rolled'


def test_a_designed_phenotype_never_shapes_a_childs_face(looks):
    plan(('FoxRace', 'Red'), child=True, design=design(phenotype='mine'))
    assert looks[0]['phenotype'] is None


def test_a_childs_tone_past_its_child_lists_end_is_rolled_within_it(looks):
    """A child's tone indexes its child race's list (RaceAppearance.child_tones), not the adult's."""
    short = {'FoxRace': SimpleNamespace(child_tones={'FEMALE': (2, 'Kids')})}
    plan(('FoxRace', 'Red'), child=True, appearances=short)
    assert looks[0]['tone'] == 1
    roomy = {'FoxRace': SimpleNamespace(child_tones={'FEMALE': (8, 'Kids')})}
    plan(('FoxRace', 'Red'), child=True, appearances=roomy)
    plan(('FoxRace', 'Red'), appearances=short)
    assert [c['tone'] for c in looks[1:]] == [3, 3], "within the list, and an adult's, are kept"


def test_a_designed_breed_the_race_lacks_is_a_mistake(looks):
    with pytest.raises(DesignError, match='Red, Arctic'):
        plan(('FoxRace', 'Red'), design=design(breed='Fennec'))
