"""sf_races build: a species copy and the child races into one FSF.esm, on the snapshot's FSF.esm,
the tests' species config (the fox copied to the hyena again, which updates it) and race TOMLs."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsfdata import RACE_COPIES, RACES, game_data  # noqa: E402

CHILDREN = ('FSFFoxChildRace', 'FSFHyenaChildRace')


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / 'sf_races.py'), 'build', *map(str, args),
                           '--data', str(game_data()), '--races', str(RACES)],
                          capture_output=True, text=True, cwd=ROOT)


def races(path):
    from esplib import Plugin
    from fsftools.load_order import no_string_tables
    no_string_tables()
    return {r.editor_id for r in Plugin.load(str(path), only_signatures={'RACE'})}


@pytest.fixture(scope='module')
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp('races')
    proc = run(RACE_COPIES / 'FSFHyena.toml', '--out', out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return out, proc.stdout


def test_one_build_copies_the_species_and_makes_every_child_race(built):
    out, said = built
    assert sorted(p.name for p in out.iterdir()) == ['FSF.esm', 'FSFPlayer_HYENA.esm']
    got = races(out / 'FSF.esm')
    assert {'FSFFoxRace', 'FSFHyenaRace', *CHILDREN} <= got, sorted(got)
    assert 'FSFHyena.toml: FSFHyenaRace' in said and 'Child races added to' in said, said


def test_no_children_leaves_them_out(tmp_path):
    proc = run(RACE_COPIES / 'FSFHyena.toml', '--out', tmp_path, '--no-children')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    got = races(tmp_path / 'FSF.esm')
    assert 'FSFHyenaRace' in got and not set(CHILDREN) & got, sorted(got)


def test_children_alone(tmp_path):
    proc = run('--out', tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ['FSF.esm']
    assert set(CHILDREN) <= races(tmp_path / 'FSF.esm')


def test_a_config_mistake_is_one_error_line(tmp_path):
    bad = tmp_path / 'Bad.toml'
    bad.write_text('plugin = "FSF.esm"\nplayer_from = "FSFPlayer_FOX.esm"\n', encoding='utf-8')
    proc = run(bad, '--out', tmp_path / 'out')
    assert proc.returncode == 2
    lines = [x for x in proc.stdout.splitlines() if x.startswith('ERROR')]
    assert len(lines) == 1 and 'Bad.toml' in lines[0] and 'player_to' in lines[0] and '[copy] records' in lines[0], \
        proc.stdout
    assert 'Traceback' not in proc.stdout + proc.stderr
    assert not (tmp_path / 'out').exists(), 'nothing written'


def test_never_into_the_game_data(tmp_path):
    proc = run('--out', game_data())
    assert proc.returncode == 2 and "Data folder" in proc.stdout, proc.stdout
