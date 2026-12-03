"""The data the tests use: frozen copies in tests/fixtures, never the mod's live files.

The race and scheme files are the tests' own. The FSF mods are a snapshot (tests/fixtures/fsf, made
by make_snapshot.py), read through an --overlay view of the game's Data that hides the live mods it
stands in for; game_data() is that view. Vanilla is still read live: it doesn't change under us."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILTIN = ROOT / 'fsftools' / 'builtin.toml'
DATA = ROOT / 'tests' / 'fixtures'
SCHEME = DATA / 'furrify' / 'scheme.toml'
RACES = DATA / 'furrify' / 'races'
RACE_COPIES = DATA / 'furrify' / 'race_copies'
FIT_HEADS = DATA / 'furrify' / 'fit_heads'          # Bad Dog's HideEar child heads (2026-12-03)
SNAPSHOT = DATA / 'fsf'
# The tests' own plugin of test NPCs (make_test_plugin.py), linked into the view beside the snapshot.
TEST_PLUGIN = DATA / 'fsftest' / 'FSFTest.esm'
VIEW = ROOT / 'tests' / 'out' / 'data_view'
# The tests' active load order: pass it as --plugins-txt to a run without --plugin.
PLUGINS_TXT = DATA / 'Plugins.txt'

_view = []


def game_data() -> Path:
    """The game's Data folder with the FSF snapshot over it. merged_view keeps the view between
    runs while nothing under it changes, and lets one process at a time build it, so concurrent
    test runs share it. Never call this at import: collection would build the view."""
    if not _view:
        from fsftools.overlay import merged_view
        from fsftools.plugin_loader import discover_data_dir
        view = merged_view(discover_data_dir(), SNAPSHOT, where=VIEW)
        if TEST_PLUGIN.is_file():
            linked = view / TEST_PLUGIN.name
            if not (linked.exists() and os.path.samefile(linked, TEST_PLUGIN)):
                if linked.exists():           # a copy in Data for a CK bake: the fixture's wins
                    linked.unlink()
                os.link(TEST_PLUGIN, linked)
        _view.append(view)
    return _view[0]


def game_order() -> list:
    """The tests' active load order over game_data(): the game's own plugins, then PLUGINS_TXT's."""
    from fsftools.load_order import active_order
    return active_order(game_data(), PLUGINS_TXT)


def with_kinds(plugin):
    """`plugin` with each master's kind (full, small, medium) read from its header -- beside the
    plugin, else in game_data() -- so fsftools.formids can decode its FormIDs. Returns it."""
    from esplib.plugin import master_kind_from_flags, read_tes4_flags
    for m in plugin.header.masters:
        here = Path(plugin.file_path).parent / m
        path = here if here.is_file() else game_data() / m
        plugin.set_master_kind(m, master_kind_from_flags(read_tes4_flags(path)[0]))
    return plugin


CHILD_HEAD = 'FSFFoxChild_Head'          # child_view(own_head=True): the fox child's own head
CHILD_HEAD_NIF = 'Actors\\fsfcanine\\CharacterAssets\\Child\\FoxChildHead.nif'
CHILD_HEAD_MORPHS = 'meshes\\morphs\\FSFFoxChild\\Performance\\FoxChildHead'


def child_view(tmp, own_head: bool = False) -> Path:
    """game_data() with an FSF.esm that has the race TOMLs' child races (sf_races build), laid over
    it in `tmp`. The snapshot's FSF.esm has none.

    own_head: FSFFoxChildRace wears a head of its own, as Bad Dog makes them in the CK: CHILD_HEAD,
    one part for boys and girls, performance morphs only, its race list naming the fox child. Its
    files are the boy's HideEar stand-in (FIT_HEADS). FSFHyenaChildRace keeps the adult head."""
    import shutil
    import struct

    from esplib import Plugin, SubRecord
    from esplib.utils import FormID

    from fsftools.child_race import _head_runs, add_child_races, load_vanilla, specs_from_races
    from fsftools.config import load_races
    from fsftools.overlay import merged_view
    from fsftools.records import FLAG_FEMALE, FLAG_MALE
    over = Path(tmp) / 'over'
    over.mkdir()
    fsf = Plugin.load(game_data() / 'FSF.esm')
    add_child_races(fsf, load_vanilla(game_data()), specs_from_races(load_races(RACES).values()))
    if own_head:
        by = {r.editor_id: r for r in fsf}
        next_id = fsf.header.next_object_id

        def new(template, edid):
            nonlocal next_id
            rec = by[template].copy()
            rec.form_id = FormID(fsf.encode_form_id(None, next_id))
            next_id += 1
            rec.get_subrecord('EDID').data = edid.encode() + b'\0'
            fsf.add_record(rec)
            return rec

        def u32(rec):
            return struct.pack('<I', int(rec.form_id.value))

        child = by['FSFFoxChildRace']
        races = new('HeadPartsFSFCanineRace', 'FSFFoxChildHeadRaces')
        races.subrecords[:] = [s for s in races.subrecords if s.signature != 'LNAM'] + [SubRecord('LNAM', u32(child))]
        mrph = new('MORPH_FSFCanine_Male_Head', 'MORPH_' + CHILD_HEAD)
        mrph.subrecords[:] = [s for s in mrph.subrecords if s.signature != 'TCMP']
        mrph.get_subrecord('TMPP').data = CHILD_HEAD_MORPHS.encode() + b'\0'
        head = new('FSFCanine_Male_Head', CHILD_HEAD)
        head.get_subrecord('MODL').data = CHILD_HEAD_NIF.encode() + b'\0'
        # No sex flags, as vanilla's child parts: flagged male+female, the CK doesn't show it.
        head.get_subrecord('DATA').data = bytes([bytes(head.get_subrecord('DATA').data)[0] & ~(FLAG_MALE | FLAG_FEMALE)])
        head.get_subrecord('RNAM').data = u32(races)
        head.get_subrecord('MNAM').data = u32(mrph)
        fsf.header.next_object_id = next_id
        faces = {int(by[e].form_id.value) for e in ('FSFCanine_Male_Head', 'FSFCanine_Female_Head')}
        for a, b in _head_runs(child).values():
            for s in child.subrecords[a:b]:
                if s.signature == 'HEAD' and struct.unpack('<I', bytes(s.data))[0] in faces:
                    s.data = u32(head)
        nif = over / 'Meshes' / CHILD_HEAD_NIF.replace('\\', '/')
        nif.parent.mkdir(parents=True)
        shutil.copy(FIT_HEADS / 'ChildHeadBoy_NoEar.nif', nif)
        shutil.copytree(FIT_HEADS / 'Geometries', over / 'Geometries')
        dat = over / CHILD_HEAD_MORPHS.replace('\\', '/') / 'morph.dat'
        dat.parent.mkdir(parents=True)
        shutil.copy(FIT_HEADS / 'morphs' / 'head_boy' / 'performance' / 'morph.dat', dat)
    fsf.save(over / 'FSF.esm')
    return merged_view(game_data(), over, replaces=[], hide=[], where=Path(tmp) / 'view')
