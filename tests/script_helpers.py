"""Helpers shared by the script tests (test_racecheck, test_tintbake...)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fsftools  # noqa: F401,E402 -- puts pyn and esplib on the path
from pyn.pynifly import NifFile  # noqa: E402,F401


FIXTURES = str(ROOT / 'tests' / 'fixtures' / 'pynifly')
OUT = str(ROOT / 'tests' / 'out')
os.makedirs(OUT, exist_ok=True)


def _fake_sf_mesh(weights):
    """A Starfield .mesh whose skin is `weights`: one [(bone, u16 weight)...] per vertex. Only
    what the readers look at is real: the header, empty uv/colour/normal/tangent sections, the
    weights."""
    import struct
    nv, wpv = len(weights), len(weights[0])
    out = struct.pack('<II', 2, 3) + struct.pack('<3H', 0, 1, 2)
    out += struct.pack('<fII', 1.0, wpv, nv) + bytes(nv * 6)
    for _section in ('uv1', 'uv2', 'color', 'normal', 'tangent'):
        out += struct.pack('<I', 0)
    out += struct.pack('<I', nv * wpv) + b''.join(struct.pack('<HH', b, w) for v in weights for b, w in v)
    return out


def _unweighted_crowd_head(d):
    """A crowd head NIF and its _faceBones companion under d, as sf_racecheck and sf_tintbake
    read them, on a mesh with 3 of 5 vertices weighted (the 2 others: no weight at all). Returns
    the head's path under Meshes."""
    import shutil
    src = os.path.join(FIXTURES, 'crowd_head_af_md1.nif')
    rel = 'Actors/UW_Crowd/Head.nif'
    for name in ('Head', 'Head_faceBones'):
        dst = os.path.join(d, 'meshes', 'Actors', 'UW_Crowd', name + '.nif')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    full = [(1, 65535), (0, 0)]
    mesh = _fake_sf_mesh([full, full, [(0, 0), (0, 0)], full, [(0, 0), (0, 0)]])
    for mp in NifFile(src).shapes[0].mesh_paths():
        path = os.path.join(d, 'geometries', *mp.replace('\\', '/').split('/')) + '.mesh'
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'wb').write(mesh)
    return rel
