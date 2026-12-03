"""fsftools.records: the subrecord helpers every module shares."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fsftools import records  # noqa: E402


class Sub:
    def __init__(self, data: bytes):
        self.data = data


class Hdpt:
    def __init__(self, **subs):
        self.subs = {k: Sub(v) for k, v in subs.items()}

    def get_subrecord(self, sig):
        return self.subs.get(sig)


def test_strings_are_written_and_read_as_utf8():
    name = 'Æsir_Brûlée'
    data = records.zstr(name)
    assert data == name.encode('utf-8') + b'\0'
    assert records.text(Sub(data)) == name


def test_no_subrecord_reads_as_none():
    assert records.text(None) is None
    assert records.part_type(Hdpt()) is None
    assert records.part_type(None) is None
    assert records.part_flags(Hdpt()) == 0


def test_part_type_and_flags():
    hair = Hdpt(PNAM=records.u32(records.PART_HAIR), DATA=bytes([records.FLAG_PLAYABLE | records.FLAG_FEMALE]))
    assert records.part_type(hair) == records.PART_HAIR
    assert records.part_flags(hair) == records.FLAG_PLAYABLE | records.FLAG_FEMALE
    assert records.part_type(Hdpt(PNAM=b'\1')) is None, "a short PNAM isn't a type"
