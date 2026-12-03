"""`pytest --fast`: only the tests that need no game.

A test that reaches for the game's Data folder (discover_data_dir, and so fsfdata.game_data) or the
unpacked assets (tt.requires_assets) is skipped instead of run. Which tests are live is decided by
what they touch, so nothing has to be marked by hand and the split can't go stale."""
import os

import pytest

FAST = 'FSF_FAST_TESTS'


def pytest_addoption(parser):
    parser.addoption('--fast', action='store_true',
                     help="skip every test that reads the game's Data or the unpacked assets")


def deployed_gameplay_mods(data) -> list:
    """The mods from GAMEPLAY_MODS that Vortex has deployed into `data`: if any, the gameplay
    profile is active, not the test one."""
    import glob
    import json
    found = set()
    for path in glob.glob(os.path.join(str(data), 'vortex.deployment*.json')):
        try:
            with open(path, encoding='utf-8') as f:
                files = json.load(f).get('files', [])
        except (OSError, ValueError):
            continue
        found |= {e.get('source') for e in files} & set(GAMEPLAY_MODS)
    return sorted(found)


# Mods only the gameplay Vortex profile deploys. Their loose files would show through to the tests.
GAMEPLAY_MODS = ('FSF_Gameplay',)


def pytest_configure(config):
    # Every test reads plugins as the tools do, without esplib's string tables (load_order), whether
    # or not another test module happened to say so first.
    from fsftools.load_order import no_string_tables
    no_string_tables()
    if not config.getoption('--fast'):
        from fsftools.plugin_loader import discover_data_dir
        try:
            data = discover_data_dir()
        except FileNotFoundError:
            return
        gameplay = deployed_gameplay_mods(data)
        if gameplay:
            pytest.exit(f"Vortex has the gameplay profile deployed ({', '.join(gameplay)}): switch to the "
                        f"test profile, or run pytest --fast", returncode=3)
        return
    os.environ[FAST] = '1'
    import fsftools.plugin_loader as plugin_loader

    def no_game(*_args, **_kwargs):
        pytest.skip("reads the game's Data (--fast)", allow_module_level=True)
    plugin_loader.discover_data_dir = no_game
