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


def pytest_configure(config):
    if not config.getoption('--fast'):
        return
    os.environ[FAST] = '1'
    import fsftools.plugin_loader as plugin_loader

    def no_game(*_args, **_kwargs):
        pytest.skip("reads the game's Data (--fast)", allow_module_level=True)
    plugin_loader.discover_data_dir = no_game
