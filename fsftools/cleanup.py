"""Which of a mod folder's files nothing uses.

Starting from the active plugins, every path is followed: plugin -> nif -> .mesh and .mat -> parent
.mat and .dds, and plugin -> morph folder -> morph.dat. Every record counts as used, whether or not
another record points to it. What isn't reached is unused.

The game also loads files nothing names, so these are used too (Unnamed):
  - FCT_*_mask.dds, always: the game makes the name from a region's. The other textures directly in
    a folder a plugin names (a race's chargen faces, its FCTP), the game finds by phenotype.
  - A nif's _thin, _overweight and _facebones companions, when the plain nif is used.
  - The rest of a texture set (X_ao, X_normal, X_rough...) when one of its maps is used: a record
    can name only X_color.
  - An NPC's face (FaceGeom and FaceCustomization, named by FormID), when one of the folder's active
    plugins has that NPC.
  - A file at the path of one in the game's archives, or the unpacked assets: it replaces that one.

Only nif, mesh, mat, dds and morph.dat files are judged (JUDGED); anything else is left alone.
"""
import glob
import os
import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from fsftools import formids
from fsftools.errors import FurrifyError
from fsftools.load_order import OFFICIAL_MASTERS, IMPLICIT_MASTERS, active_order, no_string_tables, plugin_masters

# The kinds judged, and the Data folder each is in. A file of these kinds anywhere else isn't judged.
JUDGED = {'.nif': 'meshes', '.dat': 'meshes', '.mesh': 'geometries', '.mat': 'materials', '.dds': 'textures'}
MORPH = '\\morph.dat'
BODY_TYPES = ('_thin', '_overweight')
FACEBONES = '_facebones'
FACES = ('meshes\\actors\\character\\facegendata\\facegeom\\', 'textures\\actors\\character\\facecustomization\\')
# The maps of one texture set, which the game finds beside whichever one a record names.
SET_SUFFIXES = ('color', 'normal', 'ao', 'rough', 'metal', 'opacity', 'height', 'emissive', 'transmissive', 'mask')
TEXTURE_SET = re.compile(r'(.+)_(?:%s)\.dds' % '|'.join(SET_SUFFIXES))

_COMPRESSED = 0x00040000
_TEXT = re.compile(rb'[\x20-\x7e\x80-\xff]{5,}')
_SIZED = re.compile(rb'(?=([\x04-\xff]\x00\x00\x00)[\x20-\x7e\x80-\xff]{4})')
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')


def norm(path: str) -> str:
    """A path as they're compared: lower case, backslashes, no leading Data\\."""
    p = re.sub(r'[\\/]+', r'\\', path.lower()).strip(' \\\0')
    return p[5:] if p.startswith('data\\') else p


def targets(text: str) -> List[str]:
    """The Data-relative files a string in a plugin, nif or material might name."""
    s = norm(text)
    stem, ext = os.path.splitext(s)

    def under(folder, p):
        return p if p.startswith(folder + '\\') else folder + '\\' + p
    if ext in JUDGED:
        return [under(JUDGED[ext], s)]
    if ext in ('.png', '.tga', '.tif'):         # source art named where the game loads the dds
        return [under('textures', stem) + '.dds']
    # No extension it knows: a mesh name, a morph folder (which may have a dot in it), or a path
    # with the extension left off.
    return [under('geometries', s) + '.mesh', under('meshes', s) + MORPH, under('meshes', s) + '.nif',
            under('materials', s) + '.mat', under('textures', s) + '.dds']


# ----- reading what a file names ----------------------------------------------------------------

def plugin_texts(path) -> Set[str]:
    """Every string in a plugin's records that could be a path. A plugin that can't be read to the
    end raises: a string missed is a file wrongly called unused."""
    with open(path, 'rb') as f:
        data = f.read()
    if data[:4] != b'TES4':
        raise FurrifyError(f"{path} is empty or isn't a plugin ({len(data)} bytes)")
    out, at = set(), 0
    while at < len(data):
        if at + 24 > len(data):
            raise FurrifyError(f"{path} is cut short")
        sig, size, flags = data[at:at + 4], *struct.unpack_from('<II', data, at + 4)
        if sig == b'GRUP':
            if at + size > len(data):
                raise FurrifyError(f"{path} is cut short")
            at += 24
            continue
        body = data[at + 24:at + 24 + size]
        if len(body) < size:
            raise FurrifyError(f"{path} is cut short")
        if flags & _COMPRESSED and size > 4:
            try:
                body = zlib.decompress(body[4:])
            except zlib.error as e:
                raise FurrifyError(f"{path}: a {sig.decode('latin1')} record can't be read ({e})") from None
        for m in _TEXT.finditer(body):
            t = m.group()
            if b'\\' in t or b'/' in t or b'.' in t:
                out.add(t.decode('utf-8', 'replace'))
        at += 24 + size
    return out


def nif_texts(data: bytes) -> Set[str]:
    """Every string in a nif: those stored as a u32 length and the characters, which covers mesh
    names and material paths alike. A few runs of numbers look like one; they name no file."""
    out = set()
    for m in _SIZED.finditer(data):
        at, n = m.start() + 4, data[m.start()]
        s = data[at:at + n].rstrip(b'\0')
        if len(s) >= max(4, n - 1) and min(s) >= 32:
            out.add(s.decode('utf-8', 'replace'))
    return out


def mat_texts(data: bytes) -> Set[str]:
    """Every string in a material's JSON."""
    return {s.replace('\\\\', '\\').replace('\\/', '/') for s in _QUOTED.findall(data.decode('utf-8', 'replace'))}


# ----- the files --------------------------------------------------------------------------------

def judged_files(root) -> Dict[str, str]:
    """The files under `root` this module judges: Data-relative path (normalized) -> real path."""
    out = {}
    for top in os.listdir(root):
        kinds = {e for e, folder in JUDGED.items() if folder == top.lower()}
        if not kinds:
            continue
        for d, _, names in os.walk(os.path.join(root, top)):
            for n in names:
                ext = os.path.splitext(n)[1].lower()
                if ext in kinds and (ext != '.dat' or n.lower() == 'morph.dat'):
                    path = os.path.join(d, n)
                    out[norm(os.path.relpath(path, root))] = path
    return out


def face_id(rel: str) -> Optional[Tuple[str, int]]:
    """(plugin, object ID) of the NPC a FaceGen file belongs to; None if it isn't one."""
    for folder in FACES:
        if rel.startswith(folder):
            m = re.fullmatch(r'([^\\]+)\\([0-9a-f]{8})(?:_[^\\]*)?\.(?:nif|dds)', rel[len(folder):])
            return (m.group(1), int(m.group(2), 16)) if m else None
    return None


class Files:
    """The loose files a reference can reach: the folder being cleaned, and the game's Data. The
    same path in both is followed in both, unless they're one file (Vortex hard-links them)."""

    def __init__(self, folder, data):
        self.own = judged_files(folder)
        self.places: Dict[str, List[str]] = {rel: [p] for rel, p in self.own.items()}
        for rel, p in judged_files(data).items():
            have = self.places.setdefault(rel, [])
            if not have or not os.path.samefile(have[0], p):
                have.append(p)
        self._texts: Dict[str, Set[str]] = {}

    def names(self, rel: str) -> Set[str]:
        """The files `rel` names."""
        read = {'.nif': nif_texts, '.mat': mat_texts}.get(os.path.splitext(rel)[1])
        if read is None:
            return set()
        if rel not in self._texts:
            found = set()
            for p in self.places[rel]:
                with open(p, 'rb') as f:
                    found.update(t for s in read(f.read()) for t in targets(s))
            self._texts[rel] = found & self.places.keys()
        return self._texts[rel]


class Unnamed:
    """The files the game loads though nothing names them (see the top)."""

    def __init__(self, files: Files, texts: Iterable[str], npcs: Set[Tuple[str, int]]):
        self.files = files
        folders = {norm(t) for t in texts}
        folders |= {'textures\\' + f for f in folders}
        self.always = set()
        for rel in files.places:
            folder, name = rel.rsplit('\\', 1)
            face = face_id(rel)
            if face is not None:
                # A face elsewhere in Data isn't being judged; what it names is in use.
                if face in npcs or rel not in files.own:
                    self.always.add(rel)
            elif rel.endswith('.dds') and (re.fullmatch(r'fct_.+_mask\.dds', name) or folder in folders):
                self.always.add(rel)

    def companions(self, rel: str) -> List[str]:
        """The files loaded along with `rel`: a nif's body types and facebones, and the rest of a
        texture's set (a plugin may name only the colour map)."""
        if rel.endswith('.dds'):
            m = TEXTURE_SET.fullmatch(rel)
            return [f'{m.group(1)}_{s}.dds' for s in SET_SUFFIXES] if m else []
        if not rel.endswith('.nif'):
            return []
        stem = rel[:-4]
        if stem.endswith(FACEBONES):
            return []
        out = [stem + FACEBONES + '.nif']
        if not stem.endswith(BODY_TYPES):
            out += [stem + b + '.nif' for b in BODY_TYPES]
        return out


def reachable(files: Files, texts: Iterable[str], unnamed: Unnamed) -> Set[str]:
    """Every file in use, from the strings in the plugins."""
    todo = [t for s in texts for t in targets(s)] + list(unnamed.always)
    used = set()
    while todo:
        rel = todo.pop()
        if rel in used or rel not in files.places:
            continue
        used.add(rel)
        todo += files.names(rel)
        todo += unnamed.companions(rel)
    return used


# ----- the plugins ------------------------------------------------------------------------------

def _same(a, b) -> bool:
    if os.path.samefile(a, b):
        return True
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, 'rb') as f, open(b, 'rb') as g:
        return f.read() == g.read()


def _plugins_in(folder) -> List[str]:
    return sorted(p for ext in ('esm', 'esp', 'esl') for p in glob.glob(os.path.join(glob.escape(str(folder)), '*.' + ext)))


def npc_ids(path) -> Set[Tuple[str, int]]:
    """(defining plugin lowered, object ID) of each NPC a plugin has a record for."""
    from esplib import Plugin
    no_string_tables()
    plugin = Plugin.load(str(path), only_signatures={'NPC_'})
    return {formids.key(int(r.form_id.value), plugin) for r in plugin.get_records_by_signature('NPC_')}


def archived(data, assets) -> Set[str]:
    """Every path in the game's archives. (Files in `assets` are looked up one at a time.)"""
    from pyn.sf_files import ba2_names
    out = set()
    for p in glob.glob(os.path.join(glob.escape(str(data)), '*.ba2')):
        try:
            out |= {norm(n) for n in ba2_names(p)}
        except (OSError, struct.error) as e:
            raise FurrifyError(f"{p} can't be read: {e}") from None
    return out


@dataclass
class Result:
    files: Files
    unused: List[str]                                       # Data-relative, sorted
    inactive: Dict[str, List[str]] = field(default_factory=dict)    # plugin path -> unused files it uses
    active: List[str] = field(default_factory=list)         # the plugins followed
    warnings: List[str] = field(default_factory=list)

    def size(self, rels=None) -> int:
        return sum(os.path.getsize(self.files.own[r]) for r in (self.unused if rels is None else rels))


def check_folder(folder: Path, data: Path):
    """Refuse a folder that isn't one mod's."""
    if not folder.is_dir():
        raise FurrifyError(f"{folder} isn't a folder")
    f, d = folder.resolve(), data.resolve()
    if f == d or f in d.parents or d in f.parents:
        raise FurrifyError(f"{folder} is the game's own Data; name a mod's folder")


def find_unused(folder, data, assets=None, plugins_txt=None, ccc_file=None, say=lambda msg: None) -> Result:
    """The files in the mod folder `folder` that the active load order doesn't use."""
    folder, data = Path(folder), Path(data)
    check_folder(folder, data)
    active = active_order(str(data), plugins_txt, ccc_file)
    on = {n.lower() for n in active}
    official = {n.lower() for n in IMPLICIT_MASTERS + OFFICIAL_MASTERS}

    # The folder's own plugins: what's deployed must be what's here, or the wrong load order is
    # about to judge this folder.
    own, warnings = _plugins_in(folder), []
    for p in own:
        name = os.path.basename(p)
        if name.lower() not in on:
            warnings.append(f"{name} is in this folder but isn't active: files only it uses are called unused")
        elif not _same(p, data / name):
            raise FurrifyError(f"{name} in {folder} isn't the one in {data}: another Vortex profile is deployed, "
                               "or the CK has saved since. Deploy this mod, then try again")
    followed = [n for n in active if n.lower() not in official]
    if not followed:
        raise FurrifyError("no mod plugin is active, so every file would be called unused")
    texts: Set[str] = set()
    for n in followed:
        texts |= plugin_texts(data / n)

    say('Reading the mod folder and Data')
    files = Files(folder, data)
    if not files.own:
        raise FurrifyError(f"{folder} has no meshes, geometries, materials or textures to check")
    mine = [os.path.basename(p) for p in own if os.path.basename(p).lower() in on]
    npcs = set().union(*(npc_ids(data / n) for n in (mine or followed)))
    say('Following every reference')
    unnamed = Unnamed(files, texts, npcs)
    used = reachable(files, texts, unnamed)
    replaced = archived(data, assets)
    unused = sorted(r for r in files.own if r not in used and r not in replaced
                    and not (assets and os.path.exists(os.path.join(str(assets), r))))

    result = Result(files, unused, active=followed, warnings=warnings)
    # Plugins that aren't in play but build on this folder's: the ones you may have meant to
    # activate. A same-named plugin with other contents is another profile's.
    left, names = set(unused), {os.path.basename(p).lower() for p in own}
    for p in own + [q for d in sorted(folder.parent.iterdir()) if d.is_dir() and d != folder for q in _plugins_in(d)]:
        name = os.path.basename(p).lower()
        if name in official or (name in on and _same(p, data / name)):
            continue
        try:
            if name not in names and not names & {m.lower() for m in plugin_masters(str(data), p)}:
                continue
            extra = plugin_texts(p)
        except Exception as e:
            warnings.append(f"{p} isn't active and can't be read ({e})")
            continue
        wants = sorted(left & reachable(files, extra, Unnamed(files, extra, set())))
        wants = [r for r in wants if r not in unnamed.always]
        if wants:
            result.inactive[p] = wants
    return result


# ----- removing, and putting back ---------------------------------------------------------------

def _prune(folder: Path):
    """Remove the empty folders under `folder`."""
    for d, _, _ in os.walk(folder, topdown=False):
        if d != str(folder) and not os.listdir(d):
            os.rmdir(d)


def move_out(result: Result, folder, to) -> Path:
    """Move the unused files to `to`, each at its own path."""
    folder, to = Path(folder), Path(to)
    if to.exists() and any(to.iterdir()):
        raise FurrifyError(f"{to} isn't empty")
    to.mkdir(parents=True, exist_ok=True)
    if os.stat(to).st_dev != os.stat(folder).st_dev:
        raise FurrifyError(f"{to} is on another drive; name a folder on the same one")
    for rel in result.unused:
        src = Path(result.files.own[rel])
        dst = to / src.relative_to(folder)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)
    _prune(folder)
    return to


def delete(result: Result, folder):
    for rel in result.unused:
        os.unlink(result.files.own[rel])
    _prune(Path(folder))


def put_back(moved, folder) -> int:
    """Move the files in `moved` back to `folder`. All or none: a file already there stops it."""
    moved, folder = Path(moved), Path(folder)
    if not moved.is_dir() or not folder.is_dir():
        raise FurrifyError(f"{moved if not moved.is_dir() else folder} isn't a folder")
    files = [p for p in moved.rglob('*') if p.is_file()]
    clash = [p for p in files if (folder / p.relative_to(moved)).exists()]
    if clash:
        raise FurrifyError(f"{len(clash)} files are already in {folder}, such as {clash[0].relative_to(moved)}; "
                           "nothing was moved")
    for p in files:
        dst = folder / p.relative_to(moved)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(p, dst)
    _prune(moved)
    return len(files)
