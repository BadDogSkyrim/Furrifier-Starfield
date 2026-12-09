"""Small helpers for reading and writing subrecords, and the record constants several modules share.

Starfield's non-localized strings are UTF-8. Every string written goes through `zstr`, and every
string read through `text`, so the two agree.
"""
import struct
from typing import Optional

# AVMD group kinds (the TNAM a tint group's AVMD carries)
KIND_SIMPLE = 1
KIND_COMPLEX = 2
KIND_MODULATION = 3

# HDPT PNAM part types (sf1 HDPT definition)
PART_FACE = 1
PART_HAIR = 3
PART_FACIAL_HAIR = 4
PART_JEWELRY = 7

# HDPT DATA flags
FLAG_PLAYABLE = 0x01
FLAG_MALE = 0x02
FLAG_FEMALE = 0x04
FLAG_EXTRA_PART = 0x08


def zstr(s: str) -> bytes:
    """A zero-terminated string subrecord's data."""
    return s.encode('utf-8') + b'\0'


def text(sub) -> Optional[str]:
    """A string subrecord's value; None for no subrecord."""
    if sub is None:
        return None
    return bytes(sub.data).rstrip(b'\0').decode('utf-8', 'replace')


def u32(v: int) -> bytes:
    return struct.pack('<I', v)


def unpack_u32(data: bytes, at: int = 0) -> int:
    """Four bytes of `data` as an unsigned int."""
    return struct.unpack_from('<I', bytes(data), at)[0]


def read_u32(sub) -> int:
    """A subrecord's first four bytes as an unsigned int."""
    return unpack_u32(sub.data)


def part_type(hdpt) -> Optional[int]:
    """A head part's type (its PNAM: PART_FACE, PART_HAIR...); None if it has none."""
    pnam = hdpt.get_subrecord('PNAM') if hdpt is not None else None
    if pnam is None or len(pnam.data) < 4:
        return None
    return read_u32(pnam)


def part_flags(hdpt) -> int:
    """A head part's DATA flags (FLAG_PLAYABLE...); 0 if it has none."""
    data = hdpt.get_subrecord('DATA')
    return data.data[0] if data is not None and data.data else 0
