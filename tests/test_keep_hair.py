"""--keep-hair: a furrified NPC keeps its own hair part; --assets finds vanilla files out of BA2s."""
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.facegen import find_asset  # noqa: E402
from fsftools.furrify_npc import npc_hair_parts  # noqa: E402


class Sub:
    def __init__(self, sig, data):
        self.signature, self.data = sig, data

    def get_form_id(self, offset=0):
        return struct.unpack_from('<I', self.data, offset)[0]

    def get_uint32(self):
        return struct.unpack_from('<I', self.data)[0]


class Rec:
    def __init__(self, edid, subs):
        self.editor_id, self.subrecords, self.plugin = edid, subs, None

    def get_subrecord(self, sig):
        return next((s for s in self.subrecords if s.signature == sig), None)

    def get_subrecords(self, sig):
        return [s for s in self.subrecords if s.signature == sig]


def hdpt(edid, kind):
    return Rec(edid, [Sub('PNAM', struct.pack('<I', kind))])


class Plugins:
    def __init__(self, by_id):
        self.by_id = by_id

    def resolve_form_id(self, form_id, plugin):
        return self.by_id.get(form_id)

    def get_record_by_edid(self, sig, edid):
        return next((r for r in self.by_id.values() if r.editor_id == edid), None)


def test_kept_hair_is_the_fitted_one_when_there_is_one():
    """With a head prefix, a human hair is swapped for the copy fitted to that head (by EditorID,
    as hair_stage names it); a hair with no fitted copy stays as it is."""
    parts = {1: hdpt('Human_Female_Hair_Bob', 3), 2: hdpt('Human_Female_Hair_Bun', 3),
             3: hdpt('FSFCanine_Female_Hair_Bob', 3), 4: hdpt('ModHair_Spiky', 3),
             5: hdpt('FSFCanine_ModHair_Spiky', 3)}
    npc = Rec('SomeNPC', [Sub('PNAM', struct.pack('<I', i)) for i in (1, 2, 4)])
    kept = npc_hair_parts(npc, Plugins(parts), fitted_prefix='FSFCanine')
    assert [p.editor_id for p in kept] == ['FSFCanine_Female_Hair_Bob', 'Human_Female_Hair_Bun',
                                           'FSFCanine_ModHair_Spiky']
    assert [p.editor_id for p in npc_hair_parts(npc, Plugins(parts))] == \
        ['Human_Female_Hair_Bob', 'Human_Female_Hair_Bun', 'ModHair_Spiky'], "no prefix: as before"


def test_a_childs_hair_is_found_by_its_copy_not_its_name():
    """The hair stage fits a child hair once per sex, whatever it's called (ChildRace's list says
    which are children's). A modded child hair not named Human_Child_ was kept human."""
    parts = {1: hdpt('Mod_Kid_Braids', 3), 2: hdpt('FSFCanine_Female_Mod_Kid_Braids', 3),
             3: hdpt('Human_Child_Hair_Bob', 3), 4: hdpt('FSFCanine_Male_Child_Hair_Bob', 3)}
    npc = Rec('SomeKid', [Sub('PNAM', struct.pack('<I', i)) for i in (1, 3)])
    assert [p.editor_id for p in npc_hair_parts(npc, Plugins(parts), 'FSFCanine', 'FEMALE')] == \
        ['FSFCanine_Female_Mod_Kid_Braids', 'Human_Child_Hair_Bob'], 'no female copy of Bob'
    assert [p.editor_id for p in npc_hair_parts(npc, Plugins(parts), 'FSFCanine', 'MALE')] == \
        ['Mod_Kid_Braids', 'FSFCanine_Male_Child_Hair_Bob']


def test_only_the_hair_part_is_kept():
    parts = {1: hdpt('HumanFemaleHead', 1), 2: hdpt('Hair_Bob', 3), 3: hdpt('Brows_Thin', 6),
             4: hdpt('Beard_Full', 4), 5: hdpt('Hair_Bun', 3)}
    npc = Rec('SomeNPC', [Sub('PNAM', struct.pack('<I', i)) for i in (1, 2, 3, 4, 99)])
    assert [p.editor_id for p in npc_hair_parts(npc, Plugins(parts))] == ['Hair_Bob']
    assert npc_hair_parts(Rec('Bald', []), Plugins(parts)) == [], "no head parts: nothing to keep"


def child_race():
    """ChildRace's head sections: a part list for boys (MNAM), then one for girls (FNAM)."""
    def head(i):
        return Sub('HEAD', struct.pack('<I', i))
    return Rec('ChildRace', [Sub('EDID', b'ChildRace\0'), Sub('MNAM', b''), head(10), head(11),
                             Sub('FNAM', b''), head(20), head(21)])


def kid(edid, female, parts=()):
    return Rec(edid, [Sub('ACBS', struct.pack('<I', 1 if female else 0)), Sub('RNAM', struct.pack('<I', 99))]
               + [Sub('PNAM', struct.pack('<I', i)) for i in parts])


def race_world():
    return Plugins({99: child_race(),
                    10: hdpt('Human_Child_Head_Boy', 1), 11: hdpt('Human_Child_Hair_Afro_Curls', 3),
                    20: hdpt('Human_Child_Head_Girl', 1), 21: hdpt('Human_Child_Hair_Whitney_Curls', 3),
                    30: hdpt('Human_Child_Head_CoraCoe', 1), 31: hdpt('Human_Child_Hair_Bob', 3),
                    40: hdpt('FSFFox_Child_Female_Child_Hair_Whitney_Curls', 3),
                    41: hdpt('FSFFox_Child_Male_Child_Hair_Afro_Curls', 3)})


def test_an_npc_without_hair_wears_its_races_default_for_its_sex():
    """The game gives an NPC with no hair part of its own its race's default hair for its sex (the
    race's head section). Cora Coe has her own head but no hair, so in vanilla she wears ChildRace's
    girl hair, Whitney Curls; we dropped it and left her bald. 93 NPCs were (2026-12-24)."""
    world = race_world()
    cora = kid('COM_CoraCoe', True, [30])
    assert [p.editor_id for p in npc_hair_parts(cora, world)] == ['Human_Child_Hair_Whitney_Curls']
    assert [p.editor_id for p in npc_hair_parts(cora, world, 'FSFFox_Child', 'FEMALE')] == \
        ['FSFFox_Child_Female_Child_Hair_Whitney_Curls'], 'and swapped for its fitted copy'
    comrak = kid('SFBGS001_MQ05_ComrakAbbas', False)
    assert [p.editor_id for p in npc_hair_parts(comrak, world, 'FSFFox_Child', 'MALE')] == \
        ['FSFFox_Child_Male_Child_Hair_Afro_Curls'], 'no head parts at all: the same'


def test_an_npcs_own_hair_wins_over_its_races_default():
    world = race_world()
    assert [p.editor_id for p in npc_hair_parts(kid('Bobbed', True, [30, 31]), world)] == ['Human_Child_Hair_Bob']


def test_assets_folder_is_searched_after_data(tmp_path):
    data, assets = tmp_path / 'Data', tmp_path / 'Assets'
    for root in (data, assets):
        (root / 'Meshes' / 'Hair').mkdir(parents=True)
    (data / 'Meshes' / 'Hair' / 'loose.nif').write_bytes(b'data')
    (assets / 'Meshes' / 'Hair' / 'loose.nif').write_bytes(b'assets')
    (assets / 'Meshes' / 'Hair' / 'vanilla.nif').write_bytes(b'assets')
    assert find_asset(Path('Meshes/Hair/loose.nif'), data, assets) == data / 'Meshes' / 'Hair' / 'loose.nif'
    assert find_asset(Path('Meshes/Hair/vanilla.nif'), data, assets) == assets / 'Meshes' / 'Hair' / 'vanilla.nif'
    assert find_asset(Path('Meshes/Hair/vanilla.nif'), data, None) == data / 'Meshes' / 'Hair' / 'vanilla.nif', \
        "no assets folder: the data path, as before"
    with pytest.raises(FileNotFoundError):
        find_asset(Path('Meshes/Hair/nowhere.nif'), data, assets).read_bytes()
