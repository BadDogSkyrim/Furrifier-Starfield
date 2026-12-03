"""The furrifier's output numbers its masters the Starfield way, read from its raw bytes.

Starfield numbers a plugin's masters by kind (fsftools.formids): full masters among themselves,
a small master as FE + its small number + a 12-bit object, a medium one as FD + its medium number
+ a 16-bit object. A small plugin's own records are FE + its count of small masters, as Bethesda
writes them; the count of full masters, which FSFTools wrote until 2026-11-30, xEdit calls a HITME. Writing positions
instead (as Skyrim and Fallout 4 do) pointed FSFNPC.esm's hair, in the small FSFHair.esm, at
SFBGS00D's NAVM 0x8B4 (Bad Dog's xEdit, 2026-11-26), and shifted every override of a DLC NPC.

One run makes an output that masters both kinds: CF06_LvlSyndicate_Unaggressive_F01 keeps her
Cropped hair (fitted, in the small FSFHair.esm), SFBGS003_Tank is SFBGS003.esm's own NPC (a
medium plugin), and the crowd test adds the output's own records.
"""
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import tt  # noqa: E402
from tests.fsfdata import BUILTIN, PLUGINS_TXT, game_data  # noqa: E402
from tests.test_crowd_hair import ARMORS, FOX, races_taking  # noqa: E402
from tests.test_crowds import scheme  # noqa: E402

HAIR_NPC = 'CF06_LvlSyndicate_Unaggressive_F01'
DLC_NPC, DLC, DLC_OBJECT = 'SFBGS003_Tank', 'SFBGS003.esm', 0xE99


def header(path):
    """(flags, [masters]) from the raw TES4 record."""
    data = open(path, 'rb').read()
    size, flags = struct.unpack_from('<II', data, 4)
    body, masters, i = data[24:24 + size], [], 0
    while i < len(body):
        s, n = body[i:i + 4], struct.unpack_from('<H', body, i + 4)[0]
        if s == b'MAST':
            masters.append(body[i + 6:i + 6 + n].rstrip(b'\0').decode())
        i += 6 + n
    return flags, masters


def raw_records(path):
    """[(signature, EditorID, header FormID, [(subrecord, 4-byte value)])], from the bytes."""
    import zlib
    data = open(path, 'rb').read()
    out = []

    def walk(p, end):
        while p + 24 <= end:
            sig, size, flags = data[p:p + 4], *struct.unpack_from('<II', data, p + 4)
            if sig == b'GRUP':
                walk(p + 24, p + size)
                p += size
                continue
            fid = struct.unpack_from('<I', data, p + 12)[0]
            body = data[p + 24:p + 24 + size]
            if flags & 0x40000:
                body = zlib.decompress(body[4:])
            q, edid, vals = 0, None, []
            while q + 6 <= len(body):
                s, n = body[q:q + 4].decode(), struct.unpack_from('<H', body, q + 4)[0]
                d = body[q + 6:q + 6 + n]
                if s == 'EDID':
                    edid = d.rstrip(b'\0').decode()
                elif n == 4:
                    vals.append((s, struct.unpack('<I', d)[0]))
                q += 6 + n
            out.append((sig.decode(), edid, fid, vals))
            p += 24 + size
    walk(24 + struct.unpack_from('<I', data, 4)[0], len(data))
    return out


def kind(path):
    flags = header(path)[0]
    return 'small' if flags & 0x100 else 'medium' if flags & 0x400 else 'full'


@pytest.fixture(scope='module')
def output(tmp_path_factory):
    if not Path(tt.SF_ASSETS).is_dir():
        pytest.fail(f'asset folder missing: {tt.SF_ASSETS}')
    work = tmp_path_factory.mktemp('numbering')
    races = races_taking(work, ARMORS)
    (work / 'scheme.toml').write_text(scheme((FOX, 100)), encoding='utf-8')
    # The tests' full load order (no --plugin), for the DLC. Named FSFNPC.esm so the tool leaves any active
    # copy of itself out of the load order.
    out = work / 'mod' / 'FSFNPC.esm'
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(game_data()),
           '--out', str(out), '--scheme', str(work / 'scheme.toml'), '--builtin', str(BUILTIN),
           '--races', str(races), '--only', HAIR_NPC, '--only', DLC_NPC, '--crowd-test', '--hair',
           '--plugins-txt', str(PLUGINS_TXT),
           '--assets', tt.SF_ASSETS]
    run = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert run.returncode == 0, run.stdout + run.stderr
    _, masters = header(out)
    kinds = {}
    for m in masters:
        here = out.parent / m
        kinds[m] = kind(here if here.is_file() else Path(game_data()) / m)
    return out, masters, kinds, run.stdout


def numbering(masters, kinds):
    """master name lowered -> what its high byte is: ('full', n) / ('small', n) / ('medium', n)."""
    counts, slots = {'full': 0, 'small': 0, 'medium': 0}, {}
    for m in masters:
        k = kinds[m]
        slots[m.lower()] = (k, counts[k])
        counts[k] += 1
    return slots, counts['full']


def encoded(slot, obj):
    k, n = slot
    if k == 'small':
        return 0xFE000000 | n << 12 | obj
    if k == 'medium':
        return 0xFD000000 | n << 16 | obj
    return n << 24 | obj


def test_the_output_masters_a_small_and_a_medium_plugin(output):
    _, masters, kinds, log = output
    assert kinds.get('FSFHair.esm') == 'small', (masters, kinds)
    assert kinds.get(DLC) == 'medium', (masters, kinds)


def test_the_dlc_npc_is_overridden_as_its_medium_master_numbers_it(output):
    out, masters, kinds, _ = output
    slots, _ = numbering(masters, kinds)
    tank = next(r for r in raw_records(out) if r[1] == DLC_NPC)
    assert tank[2] == encoded(slots[DLC.lower()], DLC_OBJECT), f'{tank[2]:08X}'


def test_the_kept_hair_is_referenced_in_the_small_hair_plugin(output):
    out, masters, kinds, _ = output
    slots, _ = numbering(masters, kinds)
    hair_slot = slots['fsfhair.esm']
    hair = {fid & 0xFFF: (sig, edid) for sig, edid, fid, _ in raw_records(out.parent / 'FSFHair.esm')
            if sig == 'HDPT'}
    npc = next(r for r in raw_records(out) if r[1] == HAIR_NPC)
    into_hair = [v for s, v in npc[3] if s == 'PNAM' and v >> 12 == encoded(hair_slot, 0) >> 12]
    assert len(into_hair) == 1, [f'{v:08X}' for s, v in npc[3] if s == 'PNAM']
    assert hair[into_hair[0] & 0xFFF][1].endswith('Hair_Cropped'), hair[into_hair[0] & 0xFFF]


def own_numbering(path, kinds_of):
    """(the own prefix a small plugin writes, mask, the full-count form esplib used to write) for
    the small plugin at `path`: FE + its count of small masters, as Bethesda writes them (SFBGS004
    FE000xxx, SFBGS047 FE001xxx). xEdit calls the full-master count a HITME."""
    _, masters = header(path)
    slots, n_full = numbering(masters, {m: kinds_of(m) for m in masters})
    n_small = sum(1 for k, _ in slots.values() if k == 'small')
    return 0xFE000000 | n_small << 12, 0xFFFFF000, n_full


def check_own_numbering(path, kinds_of):
    """Every record is a master's or carries the own prefix, and no 4-byte value names an own
    record in the old full-count form. Returns the own records."""
    prefix, mask, n_full = own_numbering(path, kinds_of)
    recs = raw_records(path)
    own = [(sig, edid, fid) for sig, edid, fid, _ in recs if fid & mask == prefix]
    assert own, f'{path.name} has records of its own'
    objs = {fid & 0xFFF for _, _, fid in own}
    old = [(edid, f'{fid:08X}') for _, edid, fid, _ in recs if fid >> 24 == n_full]
    assert not old, f'{path.name}: own records in the full-count form: {old[:5]}'
    stale = [(edid, s, f'{v:08X}') for _, edid, _, vals in recs for s, v in vals
             if v >> 24 == n_full and v & 0xFFFFFF in objs]
    assert not stale, f'{path.name}: references in the full-count form: {stale[:5]}'
    refs = [v for _, _, _, vals in recs for _, v in vals if v & mask == prefix]
    assert refs, f'{path.name} refers to its own records'
    assert {v & 0xFFF for v in refs} <= objs, 'every own reference names an own record'
    return own


def test_own_records_take_fe_and_the_count_of_small_masters(output):
    out, masters, kinds, _ = output
    assert kind(out) == 'small'
    check_own_numbering(out, lambda m: kinds[m])


def test_the_hair_plugins_own_records_take_fe_too(output):
    out, _, _, _ = output
    hair = out.parent / 'FSFHair.esm'
    assert kind(hair) == 'small'

    def kinds_of(m):
        here = out.parent / m
        return kind(here if here.is_file() else Path(game_data()) / m)
    check_own_numbering(hair, kinds_of)


def test_a_tint_plugin_in_its_own_folder_reads(tmp_path):
    """A race's tint plugin is read from its own mod folder (Mods\\FSFPlayer_Fox\\...), where its
    master FSF.esm isn't: its masters' kinds come from the load order. Bad Dog's 11-26 run stopped:
    'FSFPlayer_FOX.esm: can't tell whether its master FSF.esm is a full, small or medium plugin'."""
    import shutil
    from types import SimpleNamespace
    from fsftools import formids
    from fsftools.hair_stage import chargen_lists, player_plugins
    from fsftools.load_order import load_plugins, order_for_plugin
    alone = tmp_path / 'FSFPlayer_Fox'
    alone.mkdir()
    shutil.copy2(Path(game_data()) / 'FSFPlayer_FOX.esm', alone / 'FSFPlayer_FOX.esm')
    plugins = load_plugins(game_data(), order_for_plugin(game_data(), 'FSF.esm'))
    players = player_plugins([SimpleNamespace(tint_plugin=str(alone / 'FSFPlayer_FOX.esm'))], game_data(),
                             plugins)
    refs = [(sr, rec) for rec in players[0].get_records_by_signature('FLST') for sr in rec.get_subrecords('LNAM')]
    assert refs, 'the player plugin overrides chargen lists'
    for sr, rec in refs:
        formids.home(struct.unpack('<I', sr.data)[0], players[0])
    chargen_lists(plugins, 'FSFHair.esm', players)


def test_every_reference_resolves_through_the_load_order(output):
    """Read back by esplib through the load order, every NPC head part is an HDPT and every
    override names its own record: the encoding read as the game reads it."""
    from fsftools.load_order import load_plugins
    from fsftools.plugin_loader import use_plugin_file
    out, masters, _, _ = output
    order = [m for m in masters if not (out.parent / m).is_file()]
    ps = load_plugins(game_data(), order)
    for m in masters:                               # this run's own plugins, in place of any deployed
        if (out.parent / m).is_file():
            use_plugin_file(ps, order, out.parent / m)
    mine = use_plugin_file(ps, order, out)
    bad = []
    for npc in mine.get_records_by_signature('NPC_'):
        for sr in npc.get_subrecords('PNAM'):
            t = ps.resolve_form_id(sr.get_form_id(), mine)
            if t is None or t.signature != 'HDPT':
                bad.append((npc.editor_id, sr.data.hex(), t and (t.signature, t.editor_id)))
    assert not bad, bad
    tank = mine.get_record_by_editor_id(DLC_NPC)
    chain = ps.get_override_chain(mine.normalize_form_id(tank.form_id))
    assert chain[0].plugin.file_path.name.lower() == DLC.lower(), [r.plugin.file_path.name for r in chain]


def _old_hair_plugin():
    """A light hair plugin as FSFTools wrote it before 2026-11-30: masters Starfield and FSF (both
    full), its own HDPT and FLST numbered 02 (the count of full masters), the HDPT's RNAM naming
    the FLST."""
    from esplib import Plugin, Record
    from esplib.utils import FormID
    out = Plugin()
    out.header.version = 0.96
    out.header.is_esl = out.header.is_esm = True
    out.header.masters = ['Starfield.esm', 'FSF.esm']
    out.header.master_sizes = [0, 0]
    for m in out.header.masters:
        out.set_master_kind(m, 'full')
    flst = Record('FLST', FormID(0x02000802))
    flst.add_subrecord('EDID', 'X_HairRaces')
    hdpt = Record('HDPT', FormID(0x02000801))
    hdpt.add_subrecord('EDID', 'X_Hair')
    hdpt.add_subrecord('RNAM', struct.pack('<I', 0x02000802))
    hdpt.add_subrecord('HNAM', struct.pack('<I', 0x00012345))      # a vanilla record: left alone
    out.add_record(flst)
    out.add_record(hdpt)
    return out, hdpt, flst


def hair_output(plugin):
    """The plugin as the hair stage opens one it wrote before: its own records written afresh."""
    from fsftools.hair_stage import OWN_REFS
    from fsftools.output_plugin import OutputPlugin
    out = OutputPlugin(plugin, None, own_refs=OWN_REFS)
    out._rewrite_own(lambda: None)
    return out


def test_an_old_hair_plugin_is_rewritten_the_bethesda_way():
    out, hdpt, flst = _old_hair_plugin()
    hair_output(out)
    assert (int(hdpt.form_id.value), int(flst.form_id.value)) == (0xFE000801, 0xFE000802)
    assert struct.unpack('<I', hdpt.get_subrecord('RNAM').data)[0] == 0xFE000802
    assert struct.unpack('<I', hdpt.get_subrecord('HNAM').data)[0] == 0x00012345


def test_a_new_small_master_moves_the_hair_plugins_own_records():
    plugin, hdpt, _ = _old_hair_plugin()
    out = hair_output(plugin)
    plugin.set_master_kind('Tiny.esm', 'small')
    out.add_master('Tiny.esm')
    assert int(hdpt.form_id.value) == 0xFE001801, f'{int(hdpt.form_id.value):08X}'
    assert struct.unpack('<I', hdpt.get_subrecord('RNAM').data)[0] == 0xFE001802
