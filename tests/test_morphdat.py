"""fsftools.morphdat reads a morph.dat as pyn.sf_morph does, value for value."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fsftools  # noqa: E402,F401
from fsftools import morphdat  # noqa: E402
from tests import tt  # noqa: E402


def pyn_records(path):
    """{(vertex, key name): (pos, normal code, tangent code)} as pyn reads them."""
    from pyn.sf_morph import MorphFile, _half_to_float, _marker_bits
    mf = MorphFile.from_file(str(path))
    out = {}
    for v, (start, marker) in enumerate(mf.offsets):
        for i, k in enumerate(_marker_bits(marker)):
            r = mf.records[start + i]
            out[(v, mf.morph_names[k])] = (tuple(_half_to_float(x) for x in r[:3]), r[4], r[5])
    return mf, out


@tt.requires_assets('SF')
def test_morphdat_reads_what_pyn_reads():
    path = Path(tt.SF_ASSETS) / 'Meshes' / 'Morphs' / 'Actors' / 'human' / 'female' / 'chargen' / 'femalehead' / 'morph.dat'
    if not path.exists():
        path = next((Path(tt.SF_ASSETS) / 'Meshes' / 'Morphs').rglob('morph.dat'))
    mf, want = pyn_records(path)
    md = morphdat.read(path)
    assert md.names == mf.morph_names and md.num_verts == mf.num_vertices
    got = {}
    for k, name in enumerate(md.names):
        v, r = md.key(k)
        for vi, ri in zip(v, r):
            got[(int(vi), name)] = ri
    assert set(got) == set(want)
    codes = morphdat.udec(np.array([w[1] for w in want.values()], np.uint32))
    rows = np.array([got[key] for key in want])
    assert np.array_equal(md.pos[rows], np.array([w[0] for w in want.values()]))
    assert np.array_equal(md.normal[rows], codes)
