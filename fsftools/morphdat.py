"""Reading a Starfield morph.dat with numpy, a face's worth at a time.

The format is pyn.sf_morph's: a header, the key names, then a record per (vertex, key that moves
it), and a start and a 128-bit key marker per vertex. A vertex's records are its marker's set bits,
in ascending order, from its start. pyn reads it a value at a time in Python, which is most of
loading a head; this gives the same values (tests/test_morphdat.py compares).
"""
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import List

import numpy as np

HEADER = struct.Struct('<4sIII')        # magic, axes, vertices, keys
RECORD = np.dtype([('x', '<u2'), ('y', '<u2'), ('z', '<u2'), ('color', '<u2'),
                   ('normal', '<u4'), ('tangent', '<u4')])
MAX_KEYS = 128


@dataclass
class MorphData:
    names: List[str]
    num_verts: int
    pos: np.ndarray            # (records, 3) float64: each record's position delta, metres
    normal: np.ndarray         # (records, 3) decoded DEC3N
    tangent: np.ndarray        # (records, 3)
    moves: np.ndarray          # (verts, keys) bool: key k moves vertex v
    record: np.ndarray         # (verts, keys) int: the record of (v, k), where it moves

    def key(self, k: int):
        """(the vertices key k moves, their records), in vertex order."""
        v = np.nonzero(self.moves[:, k])[0]
        return v, self.record[v, k]


def udec(u: np.ndarray) -> np.ndarray:
    """DEC3N codes as vectors in -1..1."""
    return np.stack([((u >> s) & 1023) / 511.5 - 1.0 for s in (0, 10, 20)], axis=-1)


def marker_bits(markers: np.ndarray) -> np.ndarray:
    """(n, 4) uint32 markers -> (n, 128) bool: key k is bit k%32 of word k//32."""
    return ((markers[:, :, None] >> np.arange(32, dtype=np.uint32)) & 1).reshape(len(markers), -1).astype(bool)


def read(path) -> MorphData:
    from pyn.sf_morph import MAGIC
    data = Path(path).read_bytes()
    magic, _axes, verts, nkeys = HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise ValueError(f'{path}: not a morph.dat')
    at, names = HEADER.size, []
    for _ in range(nkeys):
        (n,) = struct.unpack_from('<I', data, at)
        names.append(data[at + 4:at + 4 + n].decode('utf-8'))
        at += 4 + n
    nrec, noff = struct.unpack_from('<II', data, at)
    at += 8
    rec = np.frombuffer(data, RECORD, nrec, at)
    offsets = np.frombuffer(data, '<u4', noff * 5, at + nrec * RECORD.itemsize).reshape(noff, 5)
    bits = marker_bits(offsets[:, 1:].astype(np.uint32))[:, :nkeys]
    slot = offsets[:, :1].astype(np.int64) + np.cumsum(bits, 1) - 1
    pos = np.stack([rec['x'], rec['y'], rec['z']], 1).view(np.float16).astype(np.float64)
    return MorphData(names, verts, pos, udec(rec['normal'].astype(np.uint32)),
                     udec(rec['tangent'].astype(np.uint32)), bits, slot)
