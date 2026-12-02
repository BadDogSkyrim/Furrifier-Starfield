"""Loading the race TOMLs and the scheme: what a mistake in them turns into. No game needed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.config import load_races  # noqa: E402

HEAD = '[race]\neditorid = "R"\nplugin = "p.esm"\n'


def race(tmp_path, body):
    (tmp_path / 'r.toml').write_text(HEAD + body, encoding='utf-8')
    return load_races(tmp_path)['R']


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
