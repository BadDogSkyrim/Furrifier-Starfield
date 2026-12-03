"""Refit a head part made for one head (the source) onto another (the target).

Generic: two heads in, a part in, a fitted part out. Nothing here knows about any one mod.

Everything works in one bone's space (C_Head), in metres. A raw Starfield .mesh holds its positions
in metres; the skin binds are in game units. Vanilla hair and heads bind C_Head with no offset (the
mesh is already in head space); other heads may be in model space, with the head's height in the
bind. The fit:

- Cast a ray from the bone's origin through each part vertex. Its offset is (target radius - source
  radius) along the ray, each radius being the outermost hit on that head.
- A vertex whose ray misses either head takes the mean offset of its nearest neighbours that hit.
- The offset field is smoothed over the part's own triangles, a few rounds.

Files: the fitted .mesh keeps everything but the positions and the meshlet cull boxes, which are
recomputed (one box per meshlet, its triangles taken in order; vanilla's match to 1e-8). The nif is
a byte copy with the mesh path changed and each bone's bounding sphere grown by the largest offset,
which stays a safe culling bound.
"""
import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

BONE = 'C_Head'
EPSILON = 1e-4                 # metres: smaller offsets count as none
HAVOC_SCALE_FACTOR = 69.99125  # game units per metre (PyNifly's nifconstants)


# ----- nif bytes ---------------------------------------------------------------------------------

@dataclass
class NifLayout:
    data: bytes
    types: List[str]
    block_types: List[int]
    sizes_at: int              # offset of the block-size table
    blocks_at: int             # offset of the first block
    sizes: List[int]

    def block(self, i: int) -> bytes:
        o = self.blocks_at + sum(self.sizes[:i])
        return self.data[o:o + self.sizes[i]]

    def type_of(self, i: int) -> str:
        return self.types[self.block_types[i]]

    def with_blocks(self, new: Dict[int, bytes]) -> bytes:
        """The nif with some blocks replaced; sizes updated, everything else byte for byte."""
        blocks = [new.get(i, self.block(i)) for i in range(len(self.sizes))]
        end = self.blocks_at + sum(self.sizes)
        return b''.join([self.data[:self.sizes_at], struct.pack(f'<{len(blocks)}I', *map(len, blocks)),
                         self.data[self.sizes_at + 4 * len(blocks):self.blocks_at], *blocks, self.data[end:]])


def nif_layout(data: bytes) -> NifLayout:
    """Where a Starfield nif's block table and blocks are (see facegen.read_nif)."""
    o = data.index(b'\n') + 1 + 4 + 1 + 4
    count = struct.unpack_from('<I', data, o)[0]
    o += 8
    for o in range(o, min(o + 1024, len(data) - 8)):
        num_types, first = struct.unpack_from('<HI', data, o)
        if 0 < num_types < 128 and 3 < first < 64 and data[o + 6:o + 8] in (b'BS', b'Ni', b'bh'):
            break
    else:
        raise ValueError('no block type list found')
    o += 2
    types = []
    for _ in range(num_types):
        n = struct.unpack_from('<I', data, o)[0]
        types.append(data[o + 4:o + 4 + n].decode('latin1'))
        o += 4 + n
    block_types = list(struct.unpack_from(f'<{count}H', data, o))
    o += 2 * count
    sizes_at = o
    sizes = list(struct.unpack_from(f'<{count}I', data, o))
    o += 4 * count
    num_strings = struct.unpack_from('<I', data, o)[0]
    o += 8
    for _ in range(num_strings):
        o += 4 + struct.unpack_from('<I', data, o)[0]
    num_groups = struct.unpack_from('<I', data, o)[0]
    o += 4 + 4 * num_groups
    return NifLayout(data, types, block_types, sizes_at, o, sizes)


def _geometry(nif: NifLayout) -> int:
    found = [i for i in range(len(nif.sizes)) if nif.type_of(i) == 'BSGeometry']
    if len(found) != 1:
        raise ValueError(f'{len(found)} shapes; a fitted part has one')
    return found[0]


LOD_SLOTS = 4                  # a BSGeometry's mesh slots: LOD0 and three coarser


def _mesh_slots(geo: bytes) -> List[Tuple[int, int]]:
    """(name offset, name length) of each filled mesh slot, LOD0 first. A slot is a flag byte and,
    when filled, index count, vertex count, flags, then the name."""
    from fsftools.facegen import _geometry_fields
    o = _geometry_fields(geo)['mesh'] - 1
    out = []
    for _ in range(LOD_SLOTS):
        filled = geo[o]
        o += 1
        if filled:
            n = struct.unpack_from('<I', geo, o + 12)[0]
            out.append((o + 16, n))
            o += 16 + n
    return out


def nif_mesh_names(data: bytes) -> List[str]:
    """The .mesh names of the nif's one shape, LOD0 first."""
    nif = nif_layout(data)
    geo = nif.block(_geometry(nif))
    return [geo[at:at + n].decode('latin1') for at, n in _mesh_slots(geo)]


def nif_mesh_name(data: bytes) -> str:
    """The .mesh of a nif with one LOD."""
    names = nif_mesh_names(data)
    if len(names) != 1:
        raise ValueError('more than one LOD slot')
    return names[0]


def patch_nif(data: bytes, mesh_names, grow: float) -> bytes:
    """The nif pointing at other .meshes (a name, or one per LOD slot), its bones' bounding spheres
    grown by `grow` metres."""
    nif = nif_layout(data)
    gi = _geometry(nif)
    geo = nif.block(gi)
    names = [mesh_names] if isinstance(mesh_names, str) else list(mesh_names)
    slots = _mesh_slots(geo)
    if len(names) != len(slots):
        raise ValueError(f'{len(names)} mesh names for {len(slots)} LOD slots')
    new_geo = geo
    for (at, n), mesh_name in reversed(list(zip(slots, names))):     # last first: offsets hold
        name = mesh_name.encode('latin1')
        new_geo = new_geo[:at - 4] + struct.pack('<I', len(name)) + name + new_geo[at + n:]
    from fsftools.facegen import _geometry_fields
    skin = _geometry_fields(geo)['skin']
    bone_data = struct.unpack_from('<I', nif.block(skin), 4)[0]
    bd = bytearray(nif.block(bone_data))
    num = struct.unpack_from('<I', bd)[0]
    stride = (len(bd) - 4) // num if num else 0
    if num and stride * num + 4 != len(bd):
        raise ValueError('unexpected BSSkin::BoneData layout')
    for b in range(num):
        at_r = 4 + b * stride + 12
        r = struct.unpack_from('<f', bd, at_r)[0]
        struct.pack_into('<f', bd, at_r, r + grow)
    return nif.with_blocks({gi: new_geo, bone_data: bytes(bd)})


# ----- .mesh bytes -------------------------------------------------------------------------------

def mesh_arrays(data: bytes):
    """(layout, positions in metres (n,3), triangles (m,3))."""
    from fsftools.facegen import _mesh_layout
    m = _mesh_layout(data)
    pos = np.frombuffer(data, '<i2', m['num_verts'] * 3, m['pos']).reshape(-1, 3) / 32767.0 * m['scale']
    tris = np.frombuffer(data, '<u2', m['num_indices'], 8).reshape(-1, 3).astype(np.int64)
    return m, pos.astype(np.float64), tris


def _tail(data: bytes, m) -> Tuple[int, np.ndarray, int]:
    """(offset of the meshlet count, meshlets (k,4), offset of the cull data)."""
    o = m['end']
    for _ in range(struct.unpack_from('<I', data, o)[0]):
        o += 4
        o += struct.unpack_from('<I', data, o)[0] * 2
    o += 4
    at = o
    n = struct.unpack_from('<I', data, o)[0]
    meshlets = np.frombuffer(data, '<u4', n * 4, o + 4).reshape(-1, 4)
    cull_at = o + 4 + n * 16
    if struct.unpack_from('<I', data, cull_at)[0] != n or cull_at + 4 + n * 24 != len(data):
        raise ValueError('unexpected meshlet/cull layout')
    return at, meshlets, cull_at + 4


def cull_boxes(pos: np.ndarray, tris: np.ndarray, meshlets: np.ndarray) -> np.ndarray:
    """Each meshlet's box (centre, half-extents): its primCount triangles, taken in order."""
    out = np.zeros((len(meshlets), 6), np.float32)
    start = 0
    for k, count in enumerate(meshlets[:, 2]):
        v = pos[np.unique(tris[start:start + count])]
        lo, hi = v.min(0), v.max(0)
        out[k] = np.r_[(lo + hi) / 2, (hi - lo) / 2]
        start += count
    return out


def write_mesh(data: bytes, positions: np.ndarray) -> bytes:
    """The .mesh with new positions (metres) and its cull boxes to match."""
    m, _, tris = mesh_arrays(data)
    scale = m['scale']
    peak = float(np.abs(positions).max())
    if peak > scale:
        raise ValueError(f'fitted positions reach {peak:.3f} m, past the mesh scale {scale}')
    q = np.rint(positions / scale * 32767.0).clip(-32767, 32767).astype('<i2')
    out = bytearray(data)
    out[m['pos']:m['pos'] + m['num_verts'] * 6] = q.tobytes()
    _, meshlets, cull_at = _tail(data, m)
    decoded = q.astype(np.float64) / 32767.0 * scale
    out[cull_at:] = cull_boxes(decoded, tris, meshlets).astype('<f4').tobytes()
    return bytes(out)


def mesh_name(data: bytes) -> str:
    """A .mesh's name as the game tools make it: its SHA-1, split 20\\20."""
    d = hashlib.sha1(data).hexdigest()
    return d[:20] + '\\' + d[20:]


# ----- geometry ----------------------------------------------------------------------------------

@dataclass
class Shape:
    """A one-shape nif and its .mesh, with the bone-space transform."""
    nif: bytes
    mesh: bytes
    positions: np.ndarray      # shape space, metres
    tris: np.ndarray
    rotation: np.ndarray       # shape -> bone: p_bone = scale * R @ p + translation
    scale: float
    translation: np.ndarray    # metres

    def to_bone(self, p: np.ndarray) -> np.ndarray:
        return (p @ self.rotation.T) * self.scale + self.translation

    def to_shape(self, v: np.ndarray) -> np.ndarray:
        """A bone-space vector (an offset) back into shape space."""
        return (v @ self.rotation) / self.scale


def load_shape(nif_path: Path, mesh_path_for, like: Optional[Shape] = None) -> Shape:
    """Read a one-shape nif and its mesh; `mesh_path_for(name)` finds a .mesh by its nif name.
    `like`: a shape whose mesh space this one shares (a _facebones companion, which may be skinned
    to face bones only), whose bone transform it takes if it has none of its own."""
    from pyn.pynifly import NifFile
    nif = Path(nif_path).read_bytes()
    name = nif_mesh_name(nif)
    mesh = Path(mesh_path_for(name)).read_bytes()
    _, pos, tris = mesh_arrays(mesh)
    shape = NifFile(str(nif_path)).shapes[0]
    if BONE not in list(shape.bone_names or []):
        if like is None:
            raise ValueError(f'{nif_path}: not skinned to {BONE}')
        return Shape(nif, mesh, pos, tris, like.rotation, like.scale, like.translation)
    xf = shape.get_shape_skin_to_bone(BONE)
    # The bind is in game units (PyNifly reads it as the nif holds it); the raw .mesh is metres.
    t = np.array(xf.translation[:], np.float64) / HAVOC_SCALE_FACTOR
    return Shape(nif, mesh, pos, tris, np.array(xf.rotation).reshape(3, 3), float(xf.scale), t)


def load_lods(nif_path: Path, mesh_path_for, count: Optional[int] = None) -> List[Shape]:
    """A one-shape nif's LOD meshes, LOD0 first, each a Shape with the shape's bind; the first
    `count` of them if given."""
    from pyn.pynifly import NifFile
    nif = Path(nif_path).read_bytes()
    shape = NifFile(str(nif_path)).shapes[0]
    if BONE not in list(shape.bone_names or []):
        raise ValueError(f'{nif_path}: not skinned to {BONE}')
    xf = shape.get_shape_skin_to_bone(BONE)
    t = np.array(xf.translation[:], np.float64) / HAVOC_SCALE_FACTOR
    out = []
    for name in nif_mesh_names(nif)[:count]:
        mesh = Path(mesh_path_for(name)).read_bytes()
        _, pos, tris = mesh_arrays(mesh)
        out.append(Shape(nif, mesh, pos, tris, np.array(xf.rotation).reshape(3, 3), float(xf.scale), t))
    return out


@dataclass
class Head:
    verts: np.ndarray          # bone space, metres
    tris: np.ndarray


def head_in_bone_space(shape: Shape, morph=None) -> Head:
    """The head in bone space, with one morph key (a facegen.MorphKey, e.g. HideEar) applied."""
    p = shape.positions.copy()
    if morph is not None:
        p[morph.verts] += morph.pos
    return Head(shape.to_bone(p), shape.tris)


_GRID = 8                       # cube-map cells per face edge, for radial_hits


def _cube_cells(dirs: np.ndarray, g: int = _GRID) -> np.ndarray:
    """The cube-map cell (face * g * g + row * g + column) each unit direction falls in."""
    a = np.abs(dirs)
    major = a.argmax(1)
    face = major * 2 + (dirs[np.arange(len(dirs)), major] < 0)
    other = np.array([[1, 2], [0, 2], [0, 1]])[major]
    m = np.maximum(a[np.arange(len(dirs)), major], 1e-300)[:, None]
    uv = np.take_along_axis(dirs, other, 1) / m
    cell = np.clip(((uv + 1) * 0.5 * g).astype(np.int64), 0, g - 1)
    return face * g * g + cell[:, 0] * g + cell[:, 1]


def _cell_shapes(g: int = _GRID):
    """(unit centre, angular radius) of every cube-map cell: the radius reaches its corners, with a
    margin, so a direction in the cell is never further than that from its centre."""
    centres, radii = [], []
    edges = np.linspace(-1, 1, g + 1)
    for face in range(6):
        axis, sign = divmod(face, 2)
        sign = -1.0 if sign else 1.0
        other = [i for i in range(3) if i != axis]
        for r in range(g):
            for c in range(g):
                corners = []
                for u, v in ((edges[r], edges[c]), (edges[r + 1], edges[c]),
                             (edges[r], edges[c + 1]), (edges[r + 1], edges[c + 1]),
                             ((edges[r] + edges[r + 1]) / 2, (edges[c] + edges[c + 1]) / 2)):
                    p = np.zeros(3)
                    p[axis], p[other[0]], p[other[1]] = sign, u, v
                    corners.append(p / np.linalg.norm(p))
                centre = corners.pop()
                centres.append(centre)
                radii.append(max(np.arccos(np.clip(centre @ k, -1, 1)) for k in corners) + 1e-3)
    return np.array(centres), np.array(radii)


_CELLS = _cell_shapes()


def radial_hits(head: Head, dirs: np.ndarray, chunk: int = 4096) -> np.ndarray:
    """Distance from the origin to the outermost hit on the head along each unit direction; NaN on
    a miss. Each triangle is culled by the cone round its centre that holds its corners.

    A ray's candidate triangles come from its cube-map cell (_cube_cells): those whose cone reaches
    the cell. That's a superset of the triangles whose cone holds the ray, so the cone test and the
    hit test that follow see the same pairs a test against every triangle would."""
    v0, v1, v2 = (head.verts[head.tris[:, k]] for k in range(3))
    unit = [v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12) for v in (v0, v1, v2)]
    c = unit[0] + unit[1] + unit[2]
    c /= np.maximum(np.linalg.norm(c, axis=1, keepdims=True), 1e-12)
    cos_cone = np.minimum.reduce([(u * c).sum(1) for u in unit]) - 1e-6
    cos_cone[cos_cone <= 0] = -2.0         # a cone past 90 degrees: test every ray
    e1, e2 = v1 - v0, v2 - v0

    # Each cell's triangles: those whose cone, widened by the cell's radius, reaches its centre.
    centres, radii = _CELLS
    reach = np.arccos(np.clip(cos_cone, -1, 1))[:, None] + radii[None, :]
    near = (c @ centres.T >= np.cos(np.minimum(reach, np.pi))) | (cos_cone <= -2)[:, None] | (reach >= np.pi)
    cell_tris = [np.nonzero(near[:, k])[0] for k in range(len(centres))]
    counts = np.array([len(t) for t in cell_tris])
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    flat = np.concatenate(cell_tris) if counts.sum() else np.zeros(0, np.int64)

    cells = _cube_cells(dirs)
    out = np.full(len(dirs), np.nan)
    for s in range(0, len(dirs), chunk):
        d = dirs[s:s + chunk]
        cc = cells[s:s + chunk]
        n = counts[cc]
        ri = np.repeat(np.arange(len(d)), n)
        first = np.repeat(starts[cc], n)
        ti = flat[first + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)]
        keep = (d[ri] * c[ti]).sum(1) >= cos_cone[ti]
        ri, ti = ri[keep], ti[keep]
        if not len(ri):
            continue
        dd = d[ri]
        p = np.cross(dd, e2[ti])
        det = (e1[ti] * p).sum(1)
        ok = np.abs(det) > 1e-14
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        tv = -v0[ti]
        u = (tv * p).sum(1) * inv
        q = np.cross(tv, e1[ti])
        v = (dd * q).sum(1) * inv
        t = (e2[ti] * q).sum(1) * inv
        # A ray along a shared edge must hit one of its triangles despite rounding.
        hit = ok & (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1 + 1e-7) & (t > 0)
        best = np.full(len(d), -np.inf)
        np.maximum.at(best, ri[hit], t[hit])
        best[np.isinf(best)] = np.nan
        out[s:s + chunk] = best
    return out


def _d2(p: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Squared distances, pair by pair: computed the same way wherever two points meet, so a tie
    is a tie everywhere."""
    d = p - r
    return (d * d).sum(-1)


def _first_k(qi: np.ndarray, ri: np.ndarray, d2: np.ndarray, n: int, k: int):
    """From candidate pairs, each query's k nearest by (distance, index): ((n, k) indices, (n, k)
    squared distances), -1 / inf where a query has fewer than k."""
    order = np.lexsort((ri, d2, qi))
    qi, ri, d2 = qi[order], ri[order], d2[order]
    first = np.searchsorted(qi, np.arange(n))
    rank = np.arange(len(qi)) - first[qi]
    take = rank < k
    idx = np.full((n, k), -1, np.int64)
    dist = np.full((n, k), np.inf)
    idx[qi[take], rank[take]] = ri[take]
    dist[qi[take], rank[take]] = d2[take]
    return idx, dist


def _nearest(ref: np.ndarray, pts: np.ndarray, k: int, cell: Optional[float] = None) -> np.ndarray:
    """Indices of the k nearest `ref` points to each of `pts`, nearest first, ties by index.

    A grid of cubes `cell` wide (default: about three ref points' spacing): a point's candidates are
    the ref points in the cubes within r of its own, for r = 1, 2, 4, 8. Every ref point outside
    those is at least r cubes away, so once its k-th nearest candidate is closer than that, they are
    its k nearest. Points still short after r = 8 are compared with every ref point."""
    k = min(k, len(ref))
    n = len(pts)
    out = np.full((n, k), -1, np.int64)
    if not n or not k:
        return out
    lo = ref.min(0)
    if cell is None:
        extent = np.maximum(ref.max(0) - lo, 1e-9)
        area = 2 * (extent[0] * extent[1] + extent[1] * extent[2] + extent[0] * extent[2])
        cell = 3 * float(np.sqrt(area / len(ref)))      # three spacings, as if over its box (fastest on heads)
        cell = max(cell, 1e-6)
    rc = np.floor((ref - lo) / cell).astype(np.int64)
    pc = np.floor((pts - lo) / cell).astype(np.int64)
    span = rc.max(0) + 1
    shift = np.array([1, span[0] + 64, (span[0] + 64) * (span[1] + 64)], np.int64)

    def key(c):
        return (c + 32) @ shift          # +32: neighbours of a point outside the box stay apart

    rkey = key(rc)
    order = np.argsort(rkey, kind='stable')
    rkey_sorted = rkey[order]
    todo = np.arange(n)
    for r in (1, 2, 4, 8):
        if not len(todo):
            break
        offs = np.stack(np.meshgrid(*[np.arange(-r, r + 1)] * 3, indexing='ij'), -1).reshape(-1, 3)
        qs, rs = [], []
        for o in offs:
            kq = key(pc[todo] + o)
            s, e = np.searchsorted(rkey_sorted, kq), np.searchsorted(rkey_sorted, kq, 'right')
            m = e - s
            if not m.any():
                continue
            qs.append(np.repeat(np.arange(len(todo)), m))
            rs.append(order[np.repeat(s, m) + np.arange(m.sum()) - np.repeat(np.cumsum(m) - m, m)])
        if not qs:
            continue
        qi, ri = np.concatenate(qs), np.concatenate(rs)
        d2 = _d2(pts[todo][qi], ref[ri])
        # A ref point outside the searched cubes is more than r cubes away along some axis, wherever
        # in its own cube the point is (the margin keeps rounding at a cube's edge out of it). So a
        # point is done once k candidates are nearer than that, and nothing further away can be
        # among them: those candidates aren't sorted.
        near = d2 < (r * cell) ** 2 * (1 - 1e-9)
        idx, dist = _first_k(qi[near], ri[near], d2[near], len(todo), k)
        done = np.isfinite(dist[:, -1])
        out[todo[done]] = idx[done]
        todo = todo[~done]
    for s in range(0, len(todo), 64):        # the rest: every ref point
        q = todo[s:s + 64]
        qi = np.repeat(np.arange(len(q)), len(ref))
        ri = np.tile(np.arange(len(ref)), len(q))
        idx, _ = _first_k(qi, ri, _d2(pts[q][qi], ref[ri]), len(q), k)
        out[q] = idx
    return out


def _smooth(values: np.ndarray, tris: np.ndarray, rounds: int) -> np.ndarray:
    """Average each vertex with its edge neighbours, `rounds` times (half its own, half theirs)."""
    if rounds <= 0:
        return values
    a = np.r_[tris[:, 0], tris[:, 1], tris[:, 2], tris[:, 1], tris[:, 2], tris[:, 0]]
    b = np.r_[tris[:, 1], tris[:, 2], tris[:, 0], tris[:, 0], tris[:, 1], tris[:, 2]]
    n = len(values)
    count = np.bincount(a, minlength=n).astype(np.float64)
    for _ in range(rounds):
        total = np.zeros(n)
        np.add.at(total, a, values[b])
        mean = np.where(count > 0, total / np.maximum(count, 1), values)
        values = 0.5 * values + 0.5 * mean
    return values


@dataclass
class Fit:
    offsets: np.ndarray        # bone space, metres, per part vertex
    missed: int                # vertices whose ray missed a head
    radial: np.ndarray         # the smoothed radius change per vertex


def fit_offsets(source: Head, target: Head, part_bone: np.ndarray, part_tris: np.ndarray,
                smooth: int = 3, neighbours: int = 8) -> Fit:
    """How far to move each part vertex (bone space) to sit on the target head as it sat on the source."""
    r = np.linalg.norm(part_bone, axis=1)
    dirs = part_bone / np.maximum(r, 1e-12)[:, None]
    delta = radial_hits(target, dirs) - radial_hits(source, dirs)
    missed = np.isnan(delta)
    if missed.all():
        raise ValueError('no ray hit both heads')
    if missed.any():
        near = _nearest(part_bone[~missed], part_bone[missed], neighbours)
        delta[missed] = delta[~missed][near].mean(1)
    delta = _smooth(delta, part_tris, smooth)
    delta[np.abs(delta) < EPSILON] = 0.0
    return Fit(dirs * delta[:, None], int(missed.sum()), delta)


def fitted_positions(shape: Shape, offsets_bone: np.ndarray) -> np.ndarray:
    """The shape's positions moved by bone-space offsets."""
    return shape.positions + shape.to_shape(offsets_bone)


def fit_files(shape: Shape, offsets_bone: np.ndarray) -> Tuple[bytes, str, bytes]:
    """(nif bytes, mesh name, mesh bytes) for a shape moved by the offsets."""
    mesh = write_mesh(shape.mesh, fitted_positions(shape, offsets_bone))
    name = mesh_name(mesh)
    grow = float(np.linalg.norm(offsets_bone, axis=1).max()) / shape.scale if len(offsets_bone) else 0.0
    return patch_nif(shape.nif, name, grow), name, mesh


def fit_lods(lods: List[Shape], source: Head, target: Head) -> Tuple[bytes, Dict[str, bytes], List[Fit]]:
    """A part with LODs fitted: (nif bytes, {mesh name: mesh bytes} in slot order, each mesh's Fit).
    Each LOD is fitted on its own: the offset field is the heads', so the LODs agree. A fit that
    moves nothing keeps the mesh as it was."""
    fits, names, meshes, done = [], [], {}, {}
    for s in lods:
        if s.mesh not in done:          # vanilla may put one mesh in two slots
            fit = fit_offsets(source, target, s.to_bone(s.positions), s.tris)
            mesh = write_mesh(s.mesh, fitted_positions(s, fit.offsets)) if fit.offsets.any() else s.mesh
            done[s.mesh] = mesh_name(mesh)
            meshes[done[s.mesh]] = mesh
            fits.append(fit)
        names.append(done[s.mesh])
    grow = max(float(np.linalg.norm(f.offsets, axis=1).max()) if len(f.offsets) else 0.0 for f in fits)
    return patch_nif(lods[0].nif, names, grow / lods[0].scale), meshes, fits


def companion_path(nif_path: Path) -> Optional[Path]:
    """The part's _facebones companion beside it, whatever its case; None if there isn't one."""
    nif_path = Path(nif_path)
    want = (nif_path.stem + '_facebones.nif').lower()
    if not nif_path.parent.is_dir():
        return None
    return next((p for p in nif_path.parent.iterdir() if p.name.lower() == want), None)


# ----- morphs ------------------------------------------------------------------------------------

@dataclass
class Key:
    """A morph key, dense over its mesh's vertices, in that mesh's shape space (metres)."""
    pos: np.ndarray            # (n, 3)
    normal: np.ndarray         # (n, 3) normal delta
    tangent: np.ndarray        # (n, 3) tangent delta

    def moved(self) -> np.ndarray:
        return np.linalg.norm(self.pos, axis=1) >= EPSILON


def _udec(u: np.ndarray) -> np.ndarray:
    return np.stack([((u >> s) & 1023) / 511.5 - 1.0 for s in (0, 10, 20)], axis=-1)


def _dec3n(v: np.ndarray) -> np.ndarray:
    """Encode deltas as DEC3N with w = 1, truncating as vanilla's writer does (a hair over, so a
    decoded code comes back as itself)."""
    c = ((np.clip(v, -1.0, 1.0) + 1.0) * 511.5 + 1e-6).astype(np.int64).clip(0, 1023)
    return (c[:, 0] | (c[:, 1] << 10) | (c[:, 2] << 20) | (1 << 30)).astype(np.uint32)


# morph.dat, as pyn.sf_morph reads and writes it: a header, the key names, then a record per
# (vertex, key that moves it) and a start and 128-bit key marker per vertex. Read and written here
# with numpy, a face's worth at a time; the bytes are pyn's (tests/test_hair_fit.py compares).
_MORPH_HEADER = struct.Struct('<4sIII')        # magic, axes, vertices, keys
_MORPH_RECORD = np.dtype([('x', '<u2'), ('y', '<u2'), ('z', '<u2'), ('color', '<u2'),
                          ('normal', '<u4'), ('tangent', '<u4')])
_MORPH_MAX_KEYS = 128


def _marker_bits(markers: np.ndarray) -> np.ndarray:
    """(n, 4) uint32 markers -> (n, 128) bool: key k is bit k%32 of word k//32."""
    return ((markers[:, :, None] >> np.arange(32, dtype=np.uint32)) & 1).reshape(len(markers), -1).astype(bool)


def load_keys(path: Path, num_verts: int) -> Dict[str, Key]:
    """A morph.dat as dense keys, in its file's key order."""
    from pyn.sf_morph import MAGIC
    data = Path(path).read_bytes()
    magic, _axes, verts, nkeys = _MORPH_HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise ValueError(f'{path}: not a morph.dat')
    if verts != num_verts:
        raise ValueError(f'{path}: {verts} vertices, the mesh has {num_verts}')
    at, names = _MORPH_HEADER.size, []
    for _ in range(nkeys):
        (n,) = struct.unpack_from('<I', data, at)
        names.append(data[at + 4:at + 4 + n].decode('utf-8'))
        at += 4 + n
    nrec, noff = struct.unpack_from('<II', data, at)
    at += 8
    rec = np.frombuffer(data, _MORPH_RECORD, nrec, at)
    offsets = np.frombuffer(data, '<u4', noff * 5, at + nrec * _MORPH_RECORD.itemsize).reshape(noff, 5)
    pos = np.stack([rec['x'], rec['y'], rec['z']], 1).view(np.float16).astype(np.float64)
    nrm, tan = _udec(rec['normal'].astype(np.uint32)), _udec(rec['tangent'].astype(np.uint32))
    bits = _marker_bits(offsets[:, 1:].astype(np.uint32))
    # A vertex's records are its set bits in ascending order, from its start.
    slot = offsets[:, :1].astype(np.int64) + np.cumsum(bits, 1) - 1
    out = {}
    for k, name in enumerate(names):
        v = np.nonzero(bits[:, k])[0]
        key = out[name] = Key(np.zeros((num_verts, 3)), np.zeros((num_verts, 3)), np.zeros((num_verts, 3)))
        r = slot[v, k]
        key.pos[v], key.normal[v], key.tangent[v] = pos[r], nrm[r], tan[r]
    return out


def write_keys(keys: Dict[str, Key], num_verts: int) -> bytes:
    """A morph.dat of the keys, in their order. A vertex gets a record for each key that moves it."""
    from pyn.sf_morph import MAGIC, NUM_AXIS
    names = list(keys)
    if len(names) > _MORPH_MAX_KEYS:
        raise ValueError(f'{len(names)} morph keys: a morph.dat holds {_MORPH_MAX_KEYS}')
    moved = np.stack([keys[n].moved() for n in names], 1) if names else np.zeros((num_verts, 0), bool)
    v, k = np.nonzero(moved)                   # by vertex, then key: the records' order
    rec = np.zeros(len(v), _MORPH_RECORD)
    if names:
        pos = np.stack([keys[n].pos.astype(np.float16).view(np.uint16) for n in names])    # (keys, verts, 3)
        rec['x'], rec['y'], rec['z'] = pos[k, v, 0], pos[k, v, 1], pos[k, v, 2]
        rec['normal'] = np.stack([_dec3n(keys[n].normal) for n in names])[k, v]
        rec['tangent'] = np.stack([_dec3n(keys[n].tangent) for n in names])[k, v]
    counts = moved.sum(1)
    offsets = np.zeros((num_verts, 5), '<u4')
    offsets[:, 0] = np.concatenate([[0], np.cumsum(counts)[:-1]]) if num_verts else []
    wide = np.zeros((num_verts, _MORPH_MAX_KEYS), np.uint64)
    wide[:, :moved.shape[1]] = moved
    words = (wide.reshape(num_verts, 4, 32) << np.arange(32, dtype=np.uint64)).sum(2)
    offsets[:, 1:] = words.astype('<u4')
    out = bytearray(_MORPH_HEADER.pack(MAGIC, NUM_AXIS, num_verts, len(names)))
    for n in names:
        nb = n.encode('utf-8')
        out += struct.pack('<I', len(nb)) + nb
    out += struct.pack('<II', len(rec), num_verts)
    return bytes(out) + rec.tobytes() + offsets.tobytes()


@dataclass
class Sources:
    """For each part vertex, its nearest head vertices and their inverse-distance weights."""
    index: np.ndarray          # (n, k) head vertex indices
    weight: np.ndarray         # (n, k), rows sum to 1


def sources(head_bone: np.ndarray, part_bone: np.ndarray, allowed: Optional[np.ndarray] = None,
            k: int = 4) -> Sources:
    """The k nearest allowed head vertices to each part vertex, both in bone space."""
    ids = np.arange(len(head_bone)) if allowed is None else np.nonzero(allowed)[0]
    near = _nearest(head_bone[ids], part_bone, k)
    d = np.linalg.norm(head_bone[ids][near] - part_bone[:, None, :], axis=2)
    w = 1.0 / np.maximum(d, 1e-3)
    return Sources(ids[near], w / w.sum(1, keepdims=True))


def transfer(key: Key, src: Sources, head: Shape, part: Shape) -> Key:
    """A head key copied onto the part: each part vertex takes its sources' weighted mean delta,
    turned from the head's shape space through bone space into the part's."""
    def carry(a):
        bone = head.to_bone(a) - head.to_bone(np.zeros((1, 3)))       # vectors: no translation
        # A key moves few head vertices. A part vertex none of whose sources move gets exactly 0
        # (its sources' bone rows are t - t), so only the others are summed: the same bits, less work.
        live = np.any(a != 0, axis=1)[src.index].any(1)
        mean = np.zeros((len(src.index), 3))
        mean[live] = (bone[src.index[live]] * src.weight[live][..., None]).sum(1)
        return part.to_shape(mean)
    return Key(carry(key.pos), carry(key.normal), carry(key.tangent))


def _sum(*keys: Key, signs=None) -> Key:
    signs = signs or [1] * len(keys)
    return Key(*(sum(s * getattr(k, f) for s, k in zip(signs, keys)) for f in ('pos', 'normal', 'tangent')))


def fit_keys(target_keys: Dict[str, Key], source_keys: Dict[str, Key], part_keys: Dict[str, Key],
             target_src: Sources, source_src: Sources,
             target: Shape, source: Shape, part: Shape) -> Dict[str, Key]:
    """The fitted part's keys: one for each target-head key that moves it.

    - The part and the source head both have the key: the part's own delta, plus the target's
      delta minus the source's, each copied onto the part. Bethesda's tuning stays.
    - Otherwise the target's delta copied onto the part.
    Keys only the part has (a hat key) keep the part's delta. Keys only the source head has go.
    `*_src`: the head vertices each part vertex draws on (HeadShape.sources)."""
    out = {}
    for name, tk in target_keys.items():
        moved_t = transfer(tk, target_src, target, part)
        if name in part_keys and name in source_keys:
            moved_s = transfer(source_keys[name], source_src, source, part)
            key = _sum(part_keys[name], moved_t, moved_s, signs=[1, 1, -1])
        else:
            key = moved_t
        if key.moved().any():
            out[name] = key
    for name, pk in part_keys.items():
        if name not in target_keys and name not in source_keys and pk.moved().any():
            out[name] = pk
    return out


# ----- cloth -------------------------------------------------------------------------------------

def cloth_blob(nif: bytes) -> Optional[bytes]:
    """The nif's BSClothExtraData tagfile, or None. The block is a length and the tagfile."""
    layout = nif_layout(nif)
    found = [i for i in range(len(layout.sizes)) if layout.type_of(i) == 'BSClothExtraData']
    if not found:
        return None
    if len(found) > 1:
        raise ValueError(f'{len(found)} cloth blocks')
    block = layout.block(found[0])
    n = struct.unpack_from('<I', block)[0]
    if 4 + n != len(block):
        raise ValueError('unexpected BSClothExtraData layout')
    return block[4:]


def with_cloth(nif: bytes, blob: bytes) -> bytes:
    """The nif with its cloth tagfile replaced."""
    layout = nif_layout(nif)
    i = next(i for i in range(len(layout.sizes)) if layout.type_of(i) == 'BSClothExtraData')
    return layout.with_blocks({i: struct.pack('<I', len(blob)) + blob})


def _segment_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    d = b - a
    t = np.clip(((p - a) @ d) / max(float(d @ d), 1e-12), 0.0, 1.0)
    return np.linalg.norm(p - (a + t[:, None] * d), axis=1)


@dataclass
class ClothFit:
    blob: bytes
    moved: float                  # metres: the largest particle move
    capsules: List[Tuple[str, float, float]]   # (name, old radius, new radius)


def fit_cloth(blob: bytes, part_bone: np.ndarray, offsets_bone: np.ndarray, k: int = 4) -> ClothFit:
    """The part's cloth moved with it. `part_bone`/`offsets_bone`: the part's vertices and their
    offsets, in the bone's (C_Head's) space.

    - Each particle moves by the inverse-distance mean offset of its k nearest part vertices.
    - Each bone-plane record shifts by the least of its particles' moves along the plane's normal. It
      stays one record, as in vanilla; no particle starts closer to the plane than it did, and the
      one that moved least keeps its distance.
    - A capsule's radius changes by the median change in its particles' distance from its axis, but
      never so far that a particle starts inside it that didn't before.
    - The builder recomputes the rest: skinning, links, hinges, and each driven bone's place on its
      triangle, so at rest every cloth bone stays at its bind and the part shows as fitted.
    """
    from pyn import sf_cloth, sf_cloth_build
    model = sf_cloth.read_model(blob)
    names = [b[0] for b in model.skeleton]
    binds = [np.array(m) for m in sf_cloth.bind_matrices(model.skeleton)]
    if BONE not in names:
        raise ValueError(f'the cloth has no {BONE}')
    head = binds[names.index(BONE)]
    head_inv = np.linalg.inv(head)
    moves, olds = [], []
    for sim in model.sims:
        pos = np.array(sim.positions, np.float64)
        bone_pos = pos @ head_inv[:3, :3].T + head_inv[:3, 3]
        src = sources(part_bone, bone_pos, k=k)
        o_bone = (offsets_bone[src.index] * src.weight[..., None]).sum(1)
        o_model = o_bone @ head[:3, :3].T
        olds.append(pos)
        moves.append(o_model)
        sim.positions = [tuple(p) for p in pos + o_model]
        planes = []
        for plane in sim.planes:
            n, d = np.array(plane['equation'][:3]), plane['equation'][3]
            frame = binds[names.index(plane['bone'])] if plane['bone'] in names else head
            to_plane = np.linalg.inv(frame)[:3, :3]
            shift = min((float(n @ (to_plane @ o_model[i])) for i in plane['particles']), default=0.0)
            planes.append(dict(plane, equation=tuple(n) + (d - shift,)))
        sim.planes = planes
    capsules = []
    for c, col in enumerate(model.collidables):
        if col.shape != 'capsule':
            continue
        frame = np.array(col.transform)
        to_col = np.linalg.inv(frame)
        a, b, r = np.array(col.params['start']), np.array(col.params['end']), col.params['radius']
        before, after = [], []
        for sim, old, move in zip(model.sims, olds, moves):
            if c not in sim.collidable_ids:
                continue
            bit = 1 << sim.collidable_ids.index(c)
            hit = [i for i, mask in enumerate(sim.collision_masks) if mask & bit]
            for pts, out in ((old[hit], before), (old[hit] + move[hit], after)):
                local = pts @ to_col[:3, :3].T + to_col[:3, 3]
                out.extend(_segment_distance(local, a, b))
        if not before:
            continue
        before, after = np.array(before), np.array(after)
        grow = float(np.median(after - before))
        limit = float((after - np.minimum(before - r, 0.0)).min())
        new_r = min(r + grow, limit)
        col.params = dict(col.params, radius=new_r)
        capsules.append((col.name, r, new_r))
    out = sf_cloth_build.build_cloth(model)
    moved = max((float(np.linalg.norm(m, axis=1).max()) for m in moves if len(m)), default=0.0)
    return ClothFit(out, moved, capsules)
