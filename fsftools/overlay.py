"""A folder that reads as the game's Data with another folder's files laid over it: --overlay.

Like a mod that's installed but not deployed. The view is built from links, so nothing is copied:
a file is a hard link (or, across volumes, a symlink), a folder no file of the overlay touches is a
directory junction to the real one. Only folders on the overlay's paths are real.

An overlay can also *replace* mods: files present in those mod folders (a mod manager's staging
folders) are hidden from Data, so the view sees the overlay's version of the mod and never the
deployed one. A test snapshot of a mod uses this so a file missing from the snapshot fails loudly
instead of being read live.

The overlay folder may hold `overlay.toml` with `replaces = ["C:/.../Mods/FSF", ...]`, and
`hide = ["FSFNPC.esm", ...]`: Data paths hidden by name, whichever mod deploys them.

Clearing a view unlinks its links; it never follows one, so Data and the overlay are untouched. A
view holds a marker file, and a folder without one is never cleared.

A view is kept between runs while nothing it was built from has changed: the marker records the
build's settings and the modification time of every folder the build walked (a folder's time
changes when a file is added, removed or renamed in it). Files reached through a link need no
watching: they're the real files.
"""
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import tomllib
from pathlib import Path

CONFIG = 'overlay.toml'
MARKER = '.fsftools_view.json'
VIEW_FORMAT = 1                 # bump when _build changes what a view holds
LOCK_WAIT = 600                 # seconds to wait for another process building the same view


def _is_link(path) -> bool:
    """A symlink or a junction (any reparse point), read from the entry itself, never followed.
    DirEntry.is_junction only exists from Python 3.12; before that a junction looks like a folder."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _clear(folder):
    with os.scandir(folder) as it:
        for e in it:
            if _is_link(e.path):
                try:
                    os.unlink(e.path)         # a file link, or a symlink
                except OSError:
                    os.rmdir(e.path)          # a junction or directory symlink: the link only
            elif e.is_dir(follow_symlinks=False):
                _clear(e.path)
            else:
                os.unlink(e.path)             # a hard link: the original keeps its data
    os.rmdir(folder)


def clear_view(view):
    """Remove a view: unlink every link, recurse only into real folders. A folder that isn't a
    view (no marker) is refused, unless it's empty."""
    view = Path(view)
    if not view.exists() and not view.is_symlink():
        return
    if _is_link(view):
        os.rmdir(view) if view.is_dir() else os.unlink(view)
        return
    if os.listdir(view) and not (view / MARKER).is_file():
        raise ValueError(f"{view} is not a view this tool built (no {MARKER}): not clearing it. "
                         f"Delete it by hand if it should go.")
    _clear(view)


def _junction(target: Path, link: Path):
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, OSError):
        os.symlink(target, link, target_is_directory=True)


def _link_file(target: Path, link: Path):
    try:
        os.link(target, link)
    except OSError:
        try:
            os.symlink(target, link)
        except OSError:
            shutil.copy2(target, link)


def _listing(folder: Path) -> dict:
    """{lowercase name: name} of a folder's entries, {} if it isn't one."""
    try:
        return {n.lower(): n for n in os.listdir(folder)}
    except (FileNotFoundError, NotADirectoryError):
        return {}


def _name_tree(paths) -> dict:
    """{'fsfnpc.esm': None, 'meshes': {'actors': {...}}}: the named paths, lowercase, as a tree."""
    tree = {}
    for p in paths:
        parts = [x.lower() for x in str(p).replace('\\', '/').split('/') if x]
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if node is None:
                break
        else:
            node[parts[-1]] = None
    return tree


def _build(base: Path, over: Path, hidden: list, dest: Path, named=None, watched=None):
    """dest = base with over laid on top, minus what any hidden folder holds and the named paths
    (a _name_tree) -- all case-blind. Only Data's own files are hidden; the overlay's always show.
    watched: {folder: mtime_ns} gets every folder read, so a later run can tell the view is stale."""
    dest.mkdir(parents=True, exist_ok=True)
    named = named or {}
    if watched is not None:
        for folder in (base, over, *hidden):
            if folder is not None:
                watched[str(folder)] = os.stat(folder).st_mtime_ns
    live = _listing(base) if base else {}
    mine = _listing(over) if over else {}
    hide = [_listing(h) for h in hidden]
    for key in sorted(set(live) | set(mine)):
        if key in mine:
            o = over / mine[key]
            b = base / live[key] if key in live else None
            name = mine[key]
            if o.is_dir():
                sub_hidden = [h / hl[key] for h, hl in zip(hidden, hide) if key in hl and (h / hl[key]).is_dir()]
                if b is not None and b.is_dir():
                    _build(b, o, sub_hidden, dest / name, named.get(key), watched)
                else:
                    _junction(o, dest / name)
            else:
                _link_file(o, dest / name)
            continue
        b, name = base / live[key], live[key]
        if key in named and named[key] is None:
            continue                                # a named file (or folder): hidden
        holders = [h / hl[key] for h, hl in zip(hidden, hide) if key in hl]
        below = named.get(key)
        if not holders and not below:
            (_junction if b.is_dir() else _link_file)(b, dest / name)
        elif b.is_dir():
            _build(b, None, [h for h in holders if h.is_dir()], dest / name, below, watched)
        # else: a file a replaced mod holds -- hidden


def load_config(overlay):
    """(mod folders the overlay replaces, Data paths it hides), from its overlay.toml."""
    path = Path(overlay) / CONFIG
    if not path.is_file():
        return [], []
    with open(path, 'rb') as f:
        cfg = tomllib.load(f)
    return [Path(p) for p in cfg.get('replaces', [])], list(cfg.get('hide', []))


def overlay_roots(roots, overlay, log=print):
    """For a tool's --overlay: `roots` (data folders, Data first) with the first that exists
    swapped for its merged view. Returns (roots, rebase), where rebase(path) moves a path under
    that Data folder into the view and leaves any other path alone."""
    roots = [str(r) for r in roots]
    i = next((n for n, r in enumerate(roots) if os.path.isdir(r)), None)
    if i is None:
        raise FileNotFoundError(f"no data folder to overlay among {roots}")
    data = os.path.normcase(os.path.abspath(roots[i]))
    view = merged_view(roots[i], overlay)
    log(f"Overlay: {overlay} over {roots[i]}, read through {view}")
    roots[i] = str(view)

    def rebase(path):
        p = os.path.abspath(str(path))
        if os.path.normcase(p).startswith(data + os.sep):
            return os.path.join(str(view), p[len(data) + 1:])
        return str(path)
    return roots, rebase


def merged_view(data, overlay, replaces=None, hide=None, where=None) -> Path:
    """Build (or rebuild) the view of `data` with `overlay` over it, and return its folder.

    replaces: mod folders whose files are hidden from data; default from overlay.toml.
    hide: paths relative to Data hidden by name, whichever mod deploys them (a furrifier output
        plugin, say); default from overlay.toml. Cheap: unlike a replaced mod, nothing is walked.
    where: the view's folder; default a temp folder named for data and overlay."""
    data, overlay = Path(data).resolve(), Path(overlay).resolve()
    if not overlay.is_dir():
        raise FileNotFoundError(f"overlay {overlay} isn't a folder")
    cfg_replaces, cfg_hide = load_config(overlay)
    replaces = [Path(r) for r in (cfg_replaces if replaces is None else replaces)]
    hide = cfg_hide if hide is None else hide
    if where is None:
        key = hashlib.sha1(f"{data}|{overlay}".lower().encode()).hexdigest()[:12]
        where = Path(tempfile.gettempdir()) / 'fsftools_overlay' / key
    where = Path(where)
    settings = {'format': VIEW_FORMAT, 'data': str(data), 'overlay': str(overlay),
                'replaces': sorted(str(r) for r in replaces), 'hide': sorted(hide)}
    if _current(where, settings):
        return where
    with _lock(where):
        if _current(where, settings):         # another process built it while we waited
            return where
        clear_view(where)
        where.mkdir(parents=True)
        _write_marker(where, settings, None)  # a view from here on, even if the build stops
        watched = {}
        _build(data, overlay, [r for r in replaces if r.is_dir()], where, _name_tree(hide), watched)
        _write_marker(where, settings, watched)
    return where


def _write_marker(where: Path, settings: dict, watched):
    (where / MARKER).write_text(json.dumps({'settings': settings, 'watched': watched}), encoding='utf-8')


def _current(where: Path, settings: dict) -> bool:
    """The view at `where` was built with these settings, finished, and nothing it read has changed."""
    try:
        marker = json.loads((where / MARKER).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if marker.get('settings') != settings or not marker.get('watched'):
        return False
    try:
        return all(os.stat(f).st_mtime_ns == t for f, t in marker['watched'].items())
    except OSError:
        return False


class _lock:
    """One process builds a view at a time; the rest wait, then find it built. A lock left by a
    process that died is taken over after LOCK_WAIT."""
    def __init__(self, where: Path):
        self.path = where.with_name(where.name + '.lock')

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    stale = time.time() - os.stat(self.path).st_mtime > LOCK_WAIT
                except OSError:
                    continue                  # released between the two calls
                if stale or time.monotonic() - start > LOCK_WAIT:
                    try:
                        os.unlink(self.path)
                    except OSError:
                        pass
                    continue
                time.sleep(0.5)

    def __exit__(self, *exc):
        try:
            os.unlink(self.path)
        except OSError:
            pass
