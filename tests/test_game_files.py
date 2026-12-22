"""game_files: a game file found the way the game finds it, loose or in the archives. Made-up
Data folders, with archives written by esplib."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools import game_files  # noqa: E402
from esplib import Ba2Writer  # noqa: E402

REL = 'Meshes/Test/thing.nif'


def archive(path: Path, files: dict):
    w = Ba2Writer('GNRL')
    for rel, data in files.items():
        w.add_file(rel, data)
    path.parent.mkdir(parents=True, exist_ok=True)
    w.write(path)


def loose(data: Path, rel: str, content: bytes):
    (data / rel).parent.mkdir(parents=True, exist_ok=True)
    (data / rel).write_bytes(content)


def files(data, order=(), base=(), assets=None):
    return game_files.GameFiles(data, list(order), base=list(base), assets=assets)


def TEST_ARCHIVED_FILE_IS_FOUND(tmp_path):
    archive(tmp_path / 'Mod - Main.ba2', {REL: b'archived'})
    gf = files(tmp_path, ['Mod.esm'])
    assert gf.exists(REL)
    assert gf.read_bytes(REL) == b'archived'
    assert gf.path(REL).read_bytes() == b'archived'


def TEST_LOOSE_WINS(tmp_path):
    archive(tmp_path / 'Mod - Main.ba2', {REL: b'archived'})
    loose(tmp_path, REL, b'loose')
    gf = files(tmp_path, ['Mod.esm'])
    assert gf.path(REL) == tmp_path / REL
    assert gf.read_bytes(REL) == b'loose'


def TEST_LATER_PLUGIN_WINS(tmp_path):
    """Archives win in load order, last first; a plugin's beat the base game's."""
    archive(tmp_path / 'Base - Meshes.ba2', {REL: b'base', 'Meshes/Test/only_base.nif': b'b'})
    archive(tmp_path / 'A - Main.ba2', {REL: b'A'})
    archive(tmp_path / 'B - Main.ba2', {REL: b'B'})
    assert files(tmp_path, ['A.esm', 'B.esm'], ['Base - Meshes.ba2']).read_bytes(REL) == b'B'
    assert files(tmp_path, ['B.esm', 'A.esm'], ['Base - Meshes.ba2']).read_bytes(REL) == b'A'
    gf = files(tmp_path, [], ['Base - Meshes.ba2'])
    assert gf.read_bytes(REL) == b'base'
    assert files(tmp_path, ['A.esm'], ['Base - Meshes.ba2']).read_bytes('Meshes/Test/only_base.nif') == b'b'


def TEST_ARCHIVE_OF_INACTIVE_PLUGIN_IGNORED(tmp_path):
    archive(tmp_path / 'Off - Main.ba2', {REL: b'off'})
    gf = files(tmp_path, ['Mod.esm'])
    assert not gf.exists(REL)
    assert gf.path(REL) == tmp_path / REL


def TEST_FIRST_THEN_LOOSE_THEN_ARCHIVES_THEN_ASSETS(tmp_path):
    """--assets is the fallback: unpacked once, it can be older than the archives (a patch)."""
    data, assets, first = tmp_path / 'Data', tmp_path / 'assets', tmp_path / 'out'
    only_assets = 'Meshes/Test/only_assets.nif'
    loose(assets, only_assets, b'assets')
    loose(assets, REL, b'stale assets')
    archive(data / 'Mod - Main.ba2', {REL: b'archived'})
    gf = files(data, ['Mod.esm'], assets=assets)
    assert gf.read_bytes(REL) == b'archived'
    assert gf.read_bytes(only_assets) == b'assets'
    assert gf.path(only_assets) == assets / only_assets
    loose(data, REL, b'loose')
    assert gf.read_bytes(REL) == b'loose'
    loose(first, REL, b'first')
    assert gf.read_bytes(REL, first=first) == b'first'


def TEST_FIND_ASSET_TAKES_THE_ARCHIVE_OVER_ASSETS(tmp_path):
    from fsftools import facegen
    data, assets = tmp_path / 'Data', tmp_path / 'assets'
    loose(assets, REL, b'stale assets')
    archive(data / 'Mod - Main.ba2', {REL: b'archived'})
    game_files.use(data, ['Mod.esm'])
    assert facegen.find_asset(Path(REL), data, assets).read_bytes() == b'archived'


def TEST_CASE_AND_SLASHES_IGNORED(tmp_path):
    archive(tmp_path / 'Mod - Main.ba2', {REL: b'archived'})
    gf = files(tmp_path, ['mod.ESM'])
    assert gf.read_bytes('meshes\\TEST\\Thing.NIF') == b'archived'


def TEST_LIST_DIR_MERGES(tmp_path):
    archive(tmp_path / 'Mod - Main.ba2', {'Textures/Scars/a_color.dds': b'a',
                                          'Textures/Scars/Sub/c_color.dds': b'c'})
    loose(tmp_path, 'Textures/Scars/b_color.dds', b'b')
    gf = files(tmp_path, ['Mod.esm'])
    assert set(gf.list_dir('Textures\\Scars')) == {'a_color.dds', 'b_color.dds'}
    assert gf.list_dir('Textures/None') == {}


def TEST_BASE_ARCHIVES_FROM_INI(tmp_path):
    """The base game's archives are the ones Starfield.ini's [Archive] lists name."""
    data = tmp_path / 'Data'
    data.mkdir()
    (tmp_path / 'Starfield.ini').write_text(
        '[General]\nx=1\n[Archive]\nSResourceArchiveList=Starfield - A.ba2, Starfield - B.ba2\n'
        'sResourceIndexFileList=Starfield - C.ba2\n[Display]\ny=2\n', encoding='utf-8')
    assert game_files.base_archives(data) == ['Starfield - A.ba2', 'Starfield - B.ba2', 'Starfield - C.ba2']


def TEST_BAD_ARCHIVE_SKIPPED(tmp_path):
    (tmp_path / 'Bad - Main.ba2').write_bytes(b'BTDX' + b'\0' * 10)
    archive(tmp_path / 'Mod - Main.ba2', {REL: b'archived'})
    gf = files(tmp_path, ['Mod.esm', 'Bad.esm'])
    assert gf.read_bytes(REL) == b'archived'
    assert any('Bad - Main.ba2' in w for w in gf.warnings)


def TEST_AN_ARCHIVE_IS_READ_ONCE(tmp_path):
    """Starfield.esm's "Starfield - *.ba2" are the base game's archives too: each is opened once."""
    archive(tmp_path / 'Starfield - Meshes01.ba2', {REL: b'base'})
    gf = files(tmp_path, ['Starfield.esm', 'Mod.esm'], ['Starfield - Meshes01.ba2'])
    assert gf.archive_names() == ['Starfield - Meshes01.ba2']


def TEST_A_VIEW_OF_DATA_USES_THE_GAMES_INI(tmp_path, monkeypatch):
    """A Data folder with no Starfield.ini beside it (the tests' overlay view) takes the installed
    game's, so a patch archive still comes after the one it patches."""
    game = tmp_path / 'Game'
    (game / 'Data').mkdir(parents=True)
    (game / 'Starfield.ini').write_text(
        '[Archive]\nSResourceArchiveList=Starfield - Meshes01.ba2, Starfield - MeshesPatch.ba2, '
        'Starfield - Animations.ba2\n', encoding='utf-8')
    monkeypatch.setattr(game_files, '_game_ini', lambda: game / 'Starfield.ini')
    view = tmp_path / 'view'
    view.mkdir()
    assert game_files.base_archives(view) == ['Starfield - Meshes01.ba2', 'Starfield - MeshesPatch.ba2',
                                              'Starfield - Animations.ba2']
