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


# --- [run]: the usual flags, in the scheme ---------------------------------------------------------

def test_the_scheme_s_run_table_gives_the_usual_flags(tmp_path):
    """One file says what to do and how to run it: [run] in scheme.toml. A flag given on the
    command line wins, and --no-<flag> turns off one [run] turns on."""
    from sf_furrify import with_run_defaults
    run = {'keep_hair': True, 'facegen': True, 'out': 'Out', 'assets': 'C:/Assets'}
    args = with_run_defaults(parse_args([]), run, tmp_path)
    assert args.keep_hair and args.facegen and not args.hair
    assert args.out == tmp_path / 'Out', 'relative to the scheme'
    assert args.assets == Path('C:/Assets')
    args = with_run_defaults(parse_args(['--no-facegen', '--out', 'Elsewhere']), run, tmp_path)
    assert not args.facegen and args.out == Path('Elsewhere')


def test_hair_in_run_implies_keep_hair(tmp_path):
    from sf_furrify import with_run_defaults
    assert with_run_defaults(parse_args([]), {'hair': True}, tmp_path).keep_hair


def test_an_unknown_run_key_is_an_error(tmp_path):
    import pytest
    from fsftools.errors import FurrifyError
    from sf_furrify import with_run_defaults
    with pytest.raises(FurrifyError, match='facegne.*facegen'):
        with_run_defaults(parse_args([]), {'facegne': True}, tmp_path)
    with pytest.raises(FurrifyError, match='facegen'):
        with_run_defaults(parse_args([]), {'facegen': 'yes'}, tmp_path)


def test_the_scheme_keeps_its_run_table(tmp_path):
    from fsftools.config import load_scheme
    (tmp_path / 'scheme.toml').write_text('[run]\nfacegen = true\n[proportions]\nR = 1\n', encoding='utf-8')
    assert load_scheme(tmp_path / 'scheme.toml').run == {'facegen': True}


# --- the last line ---------------------------------------------------------------------------------

def test_the_run_ends_with_one_line_saying_how_it_went():
    from fsftools.report import summary
    assert summary(0, 0, 0) == 'Done: no warnings.'
    assert summary(0, 3, 0).startswith('Done, with 3 warnings')
    assert 'WARNING' in summary(0, 3, 0)
    line = summary(1, 0, 2)
    assert line.startswith('Done, but 2 NPCs were not written') and 'NOT WRITTEN' in line


def test_warning_lines_are_counted(capsys):
    from fsftools import report
    with report.counting() as c:
        print('  WARNING: a')
        print('fine')
        print('  WARNING: Load order issue: b\n  WARNING: c')
    assert c.warnings == 3


def test_there_is_one_word_for_a_warning():
    """WARNING everywhere: no ISSUE lines, and the summary names only WARNING (Bad Dog, 12-14:
    'Done, with 1 warnings' when the one was an ISSUE line he didn't find)."""
    from fsftools import report
    assert report.FLAGS == ('WARNING',)
    assert 'ISSUE' not in report.summary(0, 1, 0) + report.summary(0, 1, 2)
    src = (ROOT / 'sf_furrify.py').read_text(encoding='utf-8')
    assert 'ISSUE:' not in src


def test_banner_says_what_kind_of_run():
    """The start-of-run banner: unmissable when scrolling back, and says what this run is."""
    from sf_furrify import banner
    for argv, want in ((([]), 'full run'),
                       (['--dry-run'], 'dry run'),
                       (['--only', 'Sarah*'], 'full run, only Sarah*'),
                       (['--show', 'SarahMorgan'], 'show SarahMorgan (dry run)'),
                       (['--hair-only'], 'hair fit only')):
        text = banner(parse_args(argv))
        assert 'SF FURRIFIER' in text and '#' * 72 in text
        assert f"##   {want}\n" in text, (argv, text)
