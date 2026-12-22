"""A game file, found the way the game finds it: loose in Data, else in the archives.

Where a file is looked for, first found wins:
  1. `first`, a folder given per call: the run's own output, not yet deployed;
  2. loose in Data;
  3. the archives, the last loaded first: each plugin's own ("<plugin> - Main.ba2",
     "<plugin> - Textures01.ba2"...) in reverse load order, then the base game's, which are the
     ones Starfield.ini's [Archive] lists name;
  4. `assets`, unpacked vanilla (--assets): a fallback. Unpacked once, it can be older than the
     archives (a patch archive the unpacking missed), so the archives win.

An archived file is extracted once into a temp folder for the run, so code that needs a file on
disk (PyNifly, image readers) gets a path. The archives are opened the first time a file isn't
loose, so a run with everything loose never opens one. An archive that can't be read is skipped,
with a warning.

One GameFiles per Data folder: `use(data_dir, order)` sets it up for a run, and `get(data_dir)`
returns it (made from the game's active load order if `use` wasn't called).
"""
import atexit
import configparser
import os
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from esplib.ba2 import Ba2Reader


def _key(rel) -> str:
    return str(rel).replace('/', '\\').strip('\\').lower()


def _game_ini() -> Optional[Path]:
    """The installed game's Starfield.ini, or None."""
    try:
        from esplib.game_discovery import find_game
        game = find_game('sf1')
    except Exception:
        return None
    return Path(game.exe_path).parent / 'Starfield.ini' if game else None


def base_archives(data_dir) -> List[str]:
    """The base game's archives, in the order Starfield.ini's [Archive] lists name them: the ini
    beside Data, else the installed game's (a view of Data, as the tests use, has none beside it).
    Falls back to every "Starfield - *.ba2" in Data when no ini can be read."""
    data_dir = Path(data_dir)
    ini = data_dir.parent / 'Starfield.ini'
    if not ini.is_file():
        ini = _game_ini()
    names = []
    if ini is not None and ini.is_file():
        parser = configparser.ConfigParser(strict=False, interpolation=None)
        try:
            parser.read(ini, encoding='utf-8-sig')
            if parser.has_section('Archive'):
                for _, value in parser.items('Archive'):
                    names += [n.strip() for n in value.split(',') if n.strip().lower().endswith('.ba2')]
        except configparser.Error:
            names = []
    if not names:
        names = sorted(p.name for p in data_dir.glob('Starfield - *.ba2'))
    seen, out = set(), []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


def plugin_archives(data_dir, plugin: str) -> List[str]:
    """A plugin's own archives: "<stem>.ba2" and "<stem> - *.ba2"."""
    stem = os.path.splitext(os.path.basename(plugin))[0]
    found = [p.name for p in Path(data_dir).glob(f'{stem} - *.ba2')]
    if (Path(data_dir) / f'{stem}.ba2').is_file():
        found.insert(0, f'{stem}.ba2')
    return sorted(set(found), key=found.index)


class GameFiles:
    def __init__(self, data_dir, order: List[str], base: Optional[List[str]] = None,
                 assets=None):
        self.data_dir = Path(data_dir)
        self.order = list(order)
        self.base = base_archives(self.data_dir) if base is None else list(base)
        self.assets = Path(assets) if assets else None
        self.warnings: List[str] = []
        self._index: Optional[Dict[str, Ba2Reader]] = None
        self._readers: List[Ba2Reader] = []
        self._cache: Optional[Path] = None

    # ----- the archives ----------------------------------------------------------------------

    def archive_names(self) -> List[str]:
        """Every archive read, lowest priority first."""
        names = list(self.base)
        seen = {n.lower() for n in names}
        for plugin in self.order:
            for n in plugin_archives(self.data_dir, plugin):
                if n.lower() not in seen:     # Starfield.esm's are the base game's
                    seen.add(n.lower())
                    names.append(n)
        return names

    def _archives(self) -> Dict[str, Ba2Reader]:
        if self._index is None:
            self._index = {}
            for name in self.archive_names():
                path = self.data_dir / name
                if not path.is_file():
                    continue
                try:
                    reader = Ba2Reader(path).open()
                except (ValueError, OSError) as e:
                    self.warnings.append(f"Can't read {name}, skipped: {e}")
                    print(f"  WARNING: can't read {name}, skipped: {e}")
                    continue
                self._readers.append(reader)
                for f in reader.list_files():
                    self._index[_key(f)] = reader   # later archives win
        return self._index

    def close(self):
        for r in self._readers:
            r.close()
        self._readers = []
        self._index = None
        if self._cache is not None:
            shutil.rmtree(self._cache, ignore_errors=True)
            self._cache = None

    # ----- lookups ---------------------------------------------------------------------------

    def _loose(self, rel, first=None) -> Optional[Path]:
        rel = Path(str(rel).replace('\\', '/'))
        for root in ([Path(first)] if first is not None else []) + [self.data_dir]:
            if (root / rel).is_file():
                return root / rel
        return None

    def _unpacked(self, rel, assets=None) -> Optional[Path]:
        assets = Path(assets) if assets is not None else self.assets
        if assets is not None and (assets / str(rel).replace('\\', '/')).is_file():
            return assets / str(rel).replace('\\', '/')
        return None

    def exists(self, rel, first=None, assets=None) -> bool:
        return (self._loose(rel, first) is not None or _key(rel) in self._archives()
                or self._unpacked(rel, assets) is not None)

    def read_bytes(self, rel, first=None, assets=None) -> bytes:
        found = self._loose(rel, first)
        if found is not None:
            return found.read_bytes()
        reader = self._archives().get(_key(rel))
        if reader is not None:
            return reader.read_file(_key(rel))
        found = self._unpacked(rel, assets)
        if found is None:
            raise FileNotFoundError(f"{rel} isn't in Data or its archives")
        return found.read_bytes()

    def path(self, rel, first=None, assets=None) -> Path:
        """A file on disk holding `rel`: loose, extracted from its archive, or in the unpacked
        assets (`assets` here, else the GameFiles'). When it is nowhere, the path it would have
        loose in Data, so opening it raises as a missing file does."""
        found = self._loose(rel, first)
        if found is not None:
            return found
        reader = self._archives().get(_key(rel))
        if reader is None:
            found = self._unpacked(rel, assets)
            return found if found is not None else self.data_dir / str(rel).replace('\\', '/')
        if self._cache is None:
            self._cache = Path(tempfile.mkdtemp(prefix='fsf_game_files_'))
            atexit.register(shutil.rmtree, self._cache, True)
        out = self._cache / _key(rel).replace('\\', '/')
        if not out.is_file():
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(reader.read_file(_key(rel)))
        return out

    def list_dir(self, folder) -> Dict[str, str]:
        """{lowercased name: name} of the files directly in `folder`, loose and archived."""
        prefix = _key(folder) + '\\'
        out = {}
        for k in self._archives():
            if k.startswith(prefix) and '\\' not in k[len(prefix):]:
                name = k[len(prefix):]
                out[name] = name
        for root in [self.data_dir] + ([self.assets] if self.assets else []):
            where = root / str(folder).replace('\\', '/')
            if where.is_dir():
                out.update({f.name.lower(): f.name for f in where.iterdir() if f.is_file()})
        return out


_by_data: Dict[str, GameFiles] = {}


def _dir_key(data_dir) -> str:
    return os.path.normcase(os.path.abspath(str(data_dir)))


def use(data_dir, order: List[str], assets=None) -> GameFiles:
    """Set up the game files for a run on `data_dir` with this load order."""
    key = _dir_key(data_dir)
    if key in _by_data:
        _by_data[key].close()
    _by_data[key] = GameFiles(data_dir, order, assets=assets)
    return _by_data[key]


def get(data_dir) -> GameFiles:
    """The game files `use` set up for `data_dir`; without one, the game's active load order's."""
    key = _dir_key(data_dir)
    if key not in _by_data:
        from fsftools.load_order import active_order
        try:
            order = active_order(data_dir)
        except FileNotFoundError:
            order = []
        _by_data[key] = GameFiles(data_dir, order)
    return _by_data[key]
