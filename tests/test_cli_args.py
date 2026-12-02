"""Command-line arguments: --out is the output folder, or a plugin file in it."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sf_furrify import DEFAULT_PLUGIN, parse_args, resolve_out  # noqa: E402

DATA = Path('C:/Game/Data')


def test_no_out_is_data_and_the_default_plugin():
    assert resolve_out(None, DATA) == (DATA, DEFAULT_PLUGIN)


def test_a_plugin_file_names_the_folder_and_the_plugin():
    for name in ('My.esm', 'My.esp', 'My.esl', 'My.ESM'):
        assert resolve_out(Path('C:/Mods/FSF_test') / name, DATA) == (Path('C:/Mods/FSF_test'), name)


def test_a_folder_gets_the_default_plugin():
    assert resolve_out(Path('C:/Mods/FSF_test'), DATA) == (Path('C:/Mods/FSF_test'), DEFAULT_PLUGIN)


def test_a_dot_in_a_folder_name_is_not_an_extension():
    assert resolve_out(Path('C:/Mods/FSF.v2'), DATA) == (Path('C:/Mods/FSF.v2'), DEFAULT_PLUGIN)


def test_a_plugin_name_alone_goes_in_data():
    """As before: --out FSFNPC_test.esm writes the plugin into the game's Data folder."""
    assert resolve_out(Path('FSFNPC_test.esm'), DATA) == (DATA, 'FSFNPC_test.esm')


def test_hair_keeps_the_hair():
    """--hair implies --keep-hair: fitting the hair and putting it on no one was a trap (Bad Dog
    ran --hair alone on 11-26 and got bald NPCs)."""
    assert parse_args(['--hair']).keep_hair
    assert parse_args(['--keep-hair']).keep_hair
    assert not parse_args([]).keep_hair
    assert not parse_args(['--hair-only']).keep_hair


def test_only_and_show_match_editorids_case_blind():
    """--show companion_sarahmorgan furrified her (through --only) and then said she wasn't: --show
    compared the EditorID exactly. Both match the same way now, globs included."""
    from sf_furrify import matches
    assert matches('Companion_SarahMorgan', ['companion_sarahmorgan'])
    assert matches('Companion_SarahMorgan', ['Companion_Sarah*'])
    assert not matches('Companion_SamCoe', ['companion_sarah*'])
    assert not matches(None, ['x'])


def test_a_mistake_in_the_files_is_an_error_line_not_a_traceback(tmp_path):
    """A race TOML that doesn't parse stopped the run with a Python traceback. A user's mistake
    is one ERROR line naming the problem, and exit code 2; --verbose adds the traceback."""
    import subprocess
    races = tmp_path / 'races'
    races.mkdir()
    (races / 'Broken.toml').write_text('[race]\neditorid = "X"\nplugin = \n', encoding='utf-8')
    scheme = tmp_path / 'scheme.toml'
    scheme.write_text('[proportions]\nX = 1\n', encoding='utf-8')
    run = subprocess.run([sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(tmp_path),
                          '--scheme', str(scheme), '--races', str(races), '--dry-run'],
                         capture_output=True, text=True)
    assert run.returncode == 2, run.stdout + run.stderr
    assert 'ERROR:' in run.stdout and 'Broken.toml' in run.stdout, run.stdout
    assert 'Traceback' not in run.stdout + run.stderr
