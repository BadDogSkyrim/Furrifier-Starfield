"""Loose .mesh files that take the place of the game's own.

A nif made from a vanilla one keeps vanilla's .mesh paths until it's given its own. Exported like
that, its reshaped .mesh lands at vanilla's path, and a loose file beats the archives: every vanilla
nif that names the mesh gets the new shape too. Nothing looks wrong on the custom race; it's the
humans' item that changes."""
import json
import os
import re
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

import numpy as np

from fsftools.hair_fit import mesh_arrays
from fsftools.load_order import IMPLICIT_MASTERS, OFFICIAL_MASTERS
from pyn.sf_files import ba2_names

# A re-export rounds again, so small differences aren't changes.
SAME_POSITION = 0.0001      # metres
SAME_UV = 0.002
SAME_WEIGHT = 0.02
SAME_NORMAL = 0.9           # cosine

# Every vanilla .mesh is named by a hash, folder and file, and a nif holds the name as plain text.
HASH_NAME = re.compile(rb'[0-9a-f]{20}[\\/][0-9a-f]{20}', re.I)

# The vanilla nifs searched for who uses a mesh: what a race mod copies from. All 50,000 would take minutes.
VANILLA_NIF_FOLDERS = ('actors', 'clothes')


@dataclass
class Replaced:
    """A loose .mesh at a vanilla path."""
    name: str                                   # as a nif names it, lowercased: hash\hash
    path: str
    mod: Optional[str] = None                   # the mod that installed it, if Vortex says
    changes: Optional[List[str]] = None         # None: no vanilla copy to compare with
    used_by: List[str] = field(default_factory=list)            # loose nifs
    vanilla_users: List[str] = field(default_factory=list)      # vanilla nifs


def _normals(data, m):
    at, n = m['normal']
    v = np.frombuffer(data, '<u4', n, at)
    out = np.stack([((v >> k) & 1023) / 511.5 - 1 for k in (0, 10, 20)], 1)
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def _weights(data, m, bones):
    """Vertices x bones. How many weights a vertex has room for doesn't matter, nor their order."""
    at, n = m['weight']
    out = np.zeros((m['num_verts'], bones))
    if n:
        pairs = np.frombuffer(data, '<u2', n * 2, at).reshape(m['num_verts'], -1, 2)
        rows = np.repeat(np.arange(m['num_verts']), pairs.shape[1])
        np.add.at(out, (rows, pairs[:, :, 0].ravel()), pairs[:, :, 1].ravel() / 65535.0)
    return out


def _bones(data, m):
    at, n = m['weight']
    return int(np.frombuffer(data, '<u2', n * 2, at)[::2].max()) + 1 if n else 0


def changes(new: bytes, old: bytes) -> List[str]:
    """What differs between two .mesh files that the eye could see. Empty: the same geometry."""
    a, pos_a, tris_a = mesh_arrays(new)
    b, pos_b, tris_b = mesh_arrays(old)
    if a['num_verts'] != b['num_verts']:
        return [f"a different mesh ({a['num_verts']} vertices, vanilla has {b['num_verts']})"]
    out = []
    moved = float(np.linalg.norm(pos_a - pos_b, axis=1).max()) if len(pos_a) else 0.0
    if moved > SAME_POSITION:
        out.append(f"shape (vertices moved up to {moved * 100:.1f} cm)")
    if not np.array_equal(tris_a, tris_b):
        out.append('triangles')
    uv_a, uv_b = (np.frombuffer(d, '<f2', m['uv1'][1] * 2, m['uv1'][0]).astype(np.float64)
                  for d, m in ((new, a), (old, b)))
    if len(uv_a) != len(uv_b) or (np.abs(uv_a - uv_b) > SAME_UV).any():
        out.append('UVs')
    # Moving vertices turns their normals: only worth saying when the shape is vanilla's.
    if moved <= SAME_POSITION:
        n_a, n_b = _normals(new, a), _normals(old, b)
        if len(n_a) != len(n_b) or ((n_a * n_b).sum(1) < SAME_NORMAL).mean() > 0.05:
            out.append('normals')
    bones = max(_bones(new, a), _bones(old, b))
    if bones:
        w_a, w_b = _weights(new, a, bones), _weights(old, b, bones)
        if (np.abs(w_a - w_b) > SAME_WEIGHT).any():
            # A .mesh numbers its bones by the nif's list. An export may list them in another order:
            # right in its own nif, but vanilla's nif then hands each weight to the wrong bone.
            reordered = (np.abs(np.sort(w_a, 1) - np.sort(w_b, 1)) <= SAME_WEIGHT).all()
            out.append("bones in another order (wrong bones in vanilla's nif)" if reordered else 'bone weights')
    return out


def vanilla_meshes(folder) -> Set[str]:
    """The .mesh files in the archives of the game's own plugins, Data-relative and lowercased."""
    own = {os.path.splitext(n)[0].lower() for n in IMPLICIT_MASTERS + OFFICIAL_MASTERS}
    out: Set[str] = set()
    for fn in os.listdir(folder):
        if fn.lower().endswith('.ba2') and fn.split(' - ')[0].lower() in own:
            try:
                out |= {n for n in ba2_names(os.path.join(folder, fn)) if n.endswith('.mesh')}
            except (OSError, struct.error):
                pass
    return out


def _files(top, ext):
    # followlinks: in an --overlay view, whole folders are junctions.
    for folder, _dirs, names in os.walk(top, followlinks=True):
        for n in names:
            if n.lower().endswith(ext):
                yield os.path.join(folder, n)


def installed_by(folder) -> Dict[str, str]:
    """{Data-relative path, lowercased: mod} from Vortex's deployment lists, if there are any."""
    out = {}
    for fn in os.listdir(folder):
        if fn.lower().startswith('vortex.deployment') and fn.lower().endswith('.json'):
            try:
                with open(os.path.join(folder, fn), encoding='utf-8') as f:
                    out.update({x['relPath'].lower().replace('/', '\\'): x['source']
                                for x in json.load(f)['files']})
            except (OSError, ValueError, KeyError, TypeError):
                pass
    return out


def _add_users(found: Dict[str, Replaced], root, tops, attr):
    for top in tops:
        for path in _files(os.path.join(root, 'meshes', top), '.nif'):
            with open(path, 'rb') as f:
                names = {m.decode().lower().replace('/', '\\') for m in HASH_NAME.findall(f.read())}
            for n in names & found.keys():
                getattr(found[n], attr).append(os.path.relpath(path, root))


def find_replaced(data) -> List[Replaced]:
    """Every loose .mesh of the game's Data (data[0]) that sits at a vanilla path. The other --data
    folders, unpacked vanilla assets, give the original to compare with."""
    root = data[0]
    vanilla = vanilla_meshes(root)
    mods = installed_by(root)
    found = {}
    for path in _files(os.path.join(root, 'geometries'), '.mesh') if vanilla else ():
        rel = os.path.relpath(path, root).lower().replace('/', '\\')
        if rel not in vanilla:
            continue
        r = Replaced(rel[len('geometries\\'):-len('.mesh')], path, mods.get(rel))
        original = next((p for p in (os.path.join(d, *rel.split('\\')) for d in data[1:])
                         if os.path.exists(p)), None)
        if original:
            with open(path, 'rb') as f, open(original, 'rb') as g:
                new, old = f.read(), g.read()
            try:
                r.changes = changes(new, old) if new != old else []
            except (struct.error, ValueError, IndexError):
                r.changes = ["can't be read"]
        found[r.name] = r
    if found:
        _add_users(found, root, [''], 'used_by')
        for d in data[1:]:
            _add_users(found, d, VANILLA_NIF_FOLDERS, 'vanilla_users')
    return sorted(found.values(), key=lambda r: r.name)
