"""Loading the race TOMLs and the scheme: what a mistake in them turns into. No game needed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.config import load_races  # noqa: E402

HEAD = '[race]\neditorid = "R"\nplugin = "p.esm"\n'


def race(tmp_path, body):
    folder = tmp_path / 'races'
    folder.mkdir(exist_ok=True)
    (folder / 'r.toml').write_text(HEAD + body, encoding='utf-8')
    return load_races(folder)['R']


def test_a_tint_layer_needs_options(tmp_path):
    """A layer with nothing to pick from used to crash the run (a modulo by zero, deep in the NPC
    loop). It's a startup problem naming the layer."""
    r = race(tmp_path, '[[tint_layers]]\nslot = "Complexion1"\nprobability = 0.5\n')
    assert any('Complexion1' in p and 'options' in p for p in r.problems), r.problems


def test_a_layer_switched_off_needs_no_options(tmp_path):
    """probability = 0 with options = [] is how a race turns a slot off (the hyena's Complexion1)."""
    r = race(tmp_path, '[[tint_layers]]\nslot = "Complexion1"\nprobability = 0\noptions = []\n')
    assert r.problems == []


def test_show_an_adult_with_no_phenotype(tmp_path):
    """A race with no breeds (or a breed with no phenotypes for the sex) gives its adults no
    phenotype. --show prints valid TOML for one, with no phenotype line and no morph table, instead
    of 'phenotype = null' and a crash."""
    import tomllib
    from types import SimpleNamespace
    from fsftools.npc_design import show
    r = race(tmp_path, '')
    change = SimpleNamespace(
        npc_editorid='Adult', new_race_edid='R', phenotype=None, breed_name=None, new_ston=2,
        kept_hair=[], unfitted_hair=[], head_parts=[], facial_hair_color=None, hair_color='Black',
        eye_color='Blue', source=None, tints=[], face_regions=[], morph_groups={})
    text = show(change, {'R': r}, child=False)
    design = tomllib.loads(text)['npcs']['Adult']
    assert 'phenotype' not in design and 'morphs' not in design
    assert design['race'] == 'R' and design['skin_tone'] == 2 and design['facial_hair'] == 'none'


def test_a_tint_layer_probability_is_a_chance(tmp_path):
    r = race(tmp_path, '[[tint_layers]]\nslot = "Dermaesthetic"\nprobability = 50\noptions = ["a"]\n')
    assert any('Dermaesthetic' in p and 'probability' in p for p in r.problems), r.problems


# --- unknown and missing keys --------------------------------------------------------------------

def test_an_unknown_key_in_race_is_named(tmp_path):
    """The wolf TOML had `Ears = { min = 0.75, max = 1.0 }` under [race]: a morph range in the
    wrong table, silently doing nothing. It's a problem, and says where a morph range goes."""
    r = race(tmp_path, 'Ears = { min = 0.75, max = 1.0 }\nskin_tone = [0]\n')
    ears = [p for p in r.problems if 'Ears' in p]
    assert ears and 'morph_defaults' in ears[0], r.problems
    assert any('skin_tone' in p and 'skin_tones' in p for p in r.problems), r.problems


def test_unknown_keys_in_every_table_are_named(tmp_path):
    r = race(tmp_path, '[hairs]\ninclude = []\n'
                       '[[tint_layers]]\nslot = "A"\noptions = ["a"]\nchanse = 0.5\n'
                       '[[breeds]]\nname = "b"\nwieght = 3\n')
    text = '\n'.join(r.problems)
    for word in ('hairs', 'chanse', 'wieght'):
        assert word in text, (word, r.problems)


def test_a_race_without_editorid_names_its_file(tmp_path):
    import pytest
    from fsftools.errors import FurrifyError
    (tmp_path / 'Nameless.toml').write_text('[race]\nplugin = "p.esm"\n', encoding='utf-8')
    with pytest.raises(FurrifyError, match='Nameless.toml.*editorid'):
        load_races(tmp_path)


def test_a_layer_without_slot_or_a_breed_without_name_is_a_problem(tmp_path):
    r = race(tmp_path, '[[tint_layers]]\noptions = ["a"]\n[[breeds]]\nweight = 3\n')
    text = '\n'.join(r.problems)
    assert 'slot' in text and 'name' in text, r.problems


def test_a_wrongly_typed_value_is_a_problem(tmp_path):
    r = race(tmp_path, 'skin_tones = "0-9"\nfacial_hair = 50\n')
    text = '\n'.join(r.problems)
    assert 'skin_tones' in text and 'facial_hair' in text, r.problems


# --- one rule for the sexes ----------------------------------------------------------------------

def test_x_serves_both_sexes_and_x_male_or_x_female_overrides(tmp_path):
    r = race(tmp_path, 'skin_tones = [0, 1, 2]\nskin_tones_male = [5]\n'
                       'extra_parts = ["Tongue"]\nextra_parts_female = ["FemTongue"]\n'
                       'facial_hair = 0.5\nfacial_hair_female = 0\n'
                       '[[breeds]]\nname = "b"\nskin_tone_override = [7]\nskin_tone_override_female = [8]\n')
    assert r.tones_for('MALE') == [5] and r.tones_for('female') == [0, 1, 2]
    assert r.extra_parts_for('MALE') == ['Tongue'] and r.extra_parts_for('FEMALE') == ['FemTongue']
    assert r.facial_hair_chance('MALE') == 0.5 and r.facial_hair_chance('FEMALE') == 0
    b = r.breeds[0]
    assert r.tones_for('MALE', b) == [7] and r.tones_for('FEMALE', b) == [8]
    assert r.problems == []


def test_an_unset_facial_hair_chance_is_always(tmp_path):
    r = race(tmp_path, '')
    assert r.facial_hair_chance('MALE') == 1.0 and r.facial_hair_set('MALE') is None


def test_phenotypes_can_be_a_table(tmp_path):
    a = race(tmp_path, '[[breeds]]\nname = "b"\nphenotypes_male = [["m1", 30], ["m2", 70]]\n').breeds[0]
    b = race(tmp_path, '[[breeds]]\nname = "b"\nphenotypes_male = { m1 = 30, m2 = 70 }\n').breeds[0]
    assert a.phenotypes_male == b.phenotypes_male == [['m1', 30], ['m2', 70]]


def test_a_morph_chance_is_0_to_1(tmp_path):
    """Every chance in the files is 0-1. A morph range's chance was a percent; 50 is now a problem
    that says what to write."""
    ok = race(tmp_path, '[morph_defaults.male_x_md1]\nChin = { chance = 0.5 }\n')
    assert ok.problems == [] and ok.morph_defaults['male_x_md1']['Chin'].chance == 0.5
    old = race(tmp_path, '[morph_defaults.male_x_md1]\nChin = { chance = 50 }\n')
    assert any('0.5' in p and 'chance' in p for p in old.problems), old.problems


def test_a_morph_chance_of_1_always_rolls_and_0_never():
    from fsftools.config import MorphRange
    from fsftools.furrify_npc import roll_morph
    assert all(roll_morph(MorphRange(chance=1.0), f'npc{i}', 'k') is not None for i in range(50))
    assert all(roll_morph(MorphRange(chance=0.0), f'npc{i}', 'k') is None for i in range(50))


# --- the scheme ----------------------------------------------------------------------------------

def scheme(tmp_path, text):
    from fsftools.config import load_scheme
    (tmp_path / 'scheme.toml').write_text(text, encoding='utf-8')
    return load_scheme(tmp_path / 'scheme.toml')


def test_an_unknown_scheme_table_is_an_error(tmp_path):
    import pytest
    from fsftools.errors import FurrifyError
    with pytest.raises(FurrifyError, match='npc_assignment'):
        scheme(tmp_path, '[npc_assignment]\nX = "R"\n')


def test_exclude_npcs_lost_under_a_table_says_where_it_goes(tmp_path):
    """TOML files a key under the last [table]: exclude_npcs below [proportions] is a race named
    exclude_npcs. The error says to move it, or to use [exclude]."""
    import pytest
    from fsftools.errors import FurrifyError
    with pytest.raises(FurrifyError, match=r'\[exclude\]'):
        scheme(tmp_path, '[proportions]\nR = 1\nexclude_npcs = ["A"]\n')


def test_an_exclude_table(tmp_path):
    s = scheme(tmp_path, 'exclude_npcs = ["A"]\n[exclude]\nnpcs = ["B"]\n')
    assert s.exclude_npcs == ['A', 'B']


def test_scheme_names_are_checked_against_the_races_and_classes(tmp_path):
    from fsftools.config import check_names
    s = scheme(tmp_path, 'exclude_npcs = ["Gone"]\n[proportions]\nR = 1\nTypoRace = 1\nHumanRace = 1\n'
                         '[[class_probabilities]]\nclass = "CLASS_NOPE"\nR = 1\n'
                         '[npc_assignments]\nA = "OtherTypo"\nH = "HumanRace"\n'
                         '[npcs.Gone]\nskin_tone = 1\n')
    problems = check_names(s, {'R': race(tmp_path, '')}, {'CLASS_CITIZEN', 'CLASS_SKIP'})
    text = '\n'.join(problems)
    for word in ('TypoRace', 'CLASS_NOPE', 'OtherTypo', 'Gone'):
        assert word in text, (word, problems)
    assert not any(p.startswith(('[proportions]: HumanRace', "H's race")) for p in problems), problems


def test_a_human_pin_outside_a_family_stays_human(tmp_path):
    from fsftools.config import SchemeConfig
    from fsftools.probability import RaceAssigner
    s = SchemeConfig(proportions={'R': 100}, npc_assignments={'H': 'HumanRace'})
    a = RaceAssigner(s, {'R': race(tmp_path, '')})
    assert a.assign('H', 'CLASS_CITIZEN') is None and a.assign('X', 'CLASS_CITIZEN')[0] == 'R'


def test_the_old_human_spelling_reads_as_humanrace(tmp_path):
    """_HUMAN, the scheme's word for "leave it human" until 2026-12-03, still works; a table that
    weighs both spellings is a mistake."""
    import pytest
    from fsftools.errors import FurrifyError
    s = scheme(tmp_path, '[proportions]\nR = 1\n_HUMAN = 3\n'
                         '[[class_probabilities]]\nclass = "CLASS_X"\n_HUMAN = 2\n'
                         '[npc_assignments]\nH = "_HUMAN"\n[npcs.D]\nrace = "_HUMAN"\n')
    assert s.proportions == {'R': 1, 'HumanRace': 3}
    assert s.class_probabilities['CLASS_X'] == {'HumanRace': 2}
    assert s.npc_assignments == {'H': 'HumanRace', 'D': 'HumanRace'}
    assert s.npcs['D'].race == 'HumanRace'
    with pytest.raises(FurrifyError, match='same'):
        scheme(tmp_path, '[proportions]\nHumanRace = 1\n_HUMAN = 3\n')


# --- scars ---------------------------------------------------------------------------------------

def test_scars_name_a_folder_and_what_to_do_when_one_is_missing(tmp_path):
    """[scars] folder: where the race's scar textures are; missing: a key to use for a scar the
    folder lacks (unset: the scar is dropped)."""
    r = race(tmp_path, '[scars]\nfolder = "Textures\\\\Actors\\\\FSFCanine\\\\scars"\nmissing = "Scar_01"\n')
    assert r.problems == []
    assert r.scars_folder == 'Textures\\Actors\\FSFCanine\\scars' and r.scars_missing == 'Scar_01'
    plain = race(tmp_path, '')
    assert plain.scars_folder is None and plain.scars_missing is None


def test_scars_need_a_folder_and_know_their_keys(tmp_path):
    r = race(tmp_path, '[scars]\nmissing = "Scar_01"\nfolder_ = "x"\n')
    text = '\n'.join(r.problems)
    assert 'folder_' in text and 'needs folder' in text, r.problems
