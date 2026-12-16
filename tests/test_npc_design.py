"""Designing one NPC's look in the scheme: [npcs.<EditorID>] (C:/tmp/npc_design/plan.md).

Every test runs the furrifier on the game's NPCs. A design must change exactly the parts it names
and leave every other byte of the NPC as the plain run writes it.
"""
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools.config import load_scheme  # noqa: E402
from tests import tt  # noqa: E402
from tests.fsfdata import BUILTIN, SCHEME, child_view, with_kinds  # noqa: E402
from tests.test_child_hair import hair_only, races_with, records  # noqa: E402

SARAH, SAM, LODGE_SAM, GIRL = ('Companion_SarahMorgan', 'Companion_SamCoe', 'LC165_Lodge_SamCoe',
                              'EncChildFaceF02')
NPCS = [SARAH, SAM, LODGE_SAM, GIRL]
HAIRS = ['Human_Female_Hair_Choppy_Bob', 'Human_Male_Hair_Mullet', 'Human_Female_Hair_Bob',
         'Human_Child_Hair_Ponytail_HairMesh']

DESIGN = """
[npcs.Companion_SarahMorgan]
breed = "arctic_fox"
phenotype = "female_fox_md2"
skin_tone = 2
hair = "Human_Female_Hair_Bob"
facial_hair = "FSFFox_Fem_Ruff02"
facial_hair_color = "Platinum"
hair_color = "Copper"
eye_color = "Red"

[npcs.Companion_SarahMorgan.tints]
Dermaesthetic = "none"
Complexion1 = { option = "Complexion04", intensity = 1.4 }
ComplexionMask1 = { option = "Complexion_Muzzle", color = "Freckles_Dark" }

[npcs.Companion_SarahMorgan.morphs]
Chin = 0.6
Ears = 0
female_fennec_md1_Nose = 0.25

[npcs.LC165_Lodge_SamCoe]
facial_hair = "none"
eye_color = "Grey"

[npcs.EncChildFaceF02]
skin_tone = 1
hair_color = "Black"
"""


def scheme_with(tmp: Path, name: str, extra: str) -> Path:
    path = tmp / name
    path.write_text(SCHEME.read_text(encoding='utf-8') + '\n' + extra, encoding='utf-8')
    return path


@pytest.fixture(scope='module')
def world(tmp_path_factory):
    """A data view with the child races and the hairs fitted; the races folder that fits them."""
    if not Path(tt.SF_ASSETS).is_dir():
        pytest.fail(f'asset folder missing: {tt.SF_ASSETS}')
    tmp = tmp_path_factory.mktemp('design')
    data, races, hair = child_view(tmp), races_with(tmp, HAIRS), tmp / 'hair'
    hair_only(data, hair, races)
    return tmp, data, races, hair


def furrify(world, name, scheme, *extra, npcs=NPCS):
    """(returncode, the output plugin's path, log)."""
    import shutil
    tmp, data, races, hair = world
    out = tmp / name
    shutil.copytree(hair, out)               # the fitted hair beside the output: --hair fits nothing more
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(out / 'FSFNPC.esm'), '--scheme', str(scheme), '--builtin', str(BUILTIN),
           '--races', str(races), '--assets', tt.SF_ASSETS, '--hair', '--keep-hair',
           *extra, *[x for e in npcs for x in ('--only', e)]]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    return proc.returncode, out / 'FSFNPC.esm', proc.stdout + proc.stderr


def npcs_of(path):
    plugin, _ = records(path)
    return plugin, {r.editor_id: r for r in plugin if r.signature == 'NPC_'}


@pytest.fixture(scope='module')
def plain(world):
    code, out, log = furrify(world, 'plain', SCHEME)
    assert code == 0, log
    return npcs_of(out)


@pytest.fixture(scope='module')
def designed(world):
    code, out, log = furrify(world, 'designed', scheme_with(world[0], 'designed.toml', DESIGN))
    assert code == 0, log
    return npcs_of(out) + (log,)


def text(sub) -> str:
    return bytes(sub.data).rstrip(b'\0').decode()


def subs(npc, skip=()):
    return [(s.signature, bytes(s.data)) for s in npc.subrecords if s.signature not in skip]


def strings(npc, sig):
    return [text(s) for s in npc.get_subrecords(sig)]


def morphs(npc):
    return dict(zip(strings(npc, 'BMPN'), (struct.unpack('<f', bytes(s.data))[0] for s in npc.get_subrecords('BMPV'))))


def part_names(plugin, npc, world):
    from esplib import Plugin

    from fsftools import formids
    _, data, _, _ = world
    found = {}
    for path in (data / 'FSF.esm', data / 'Starfield.esm', Path(plugin.file_path).parent / 'FSFHair.esm'):
        from fsftools.load_order import no_string_tables
        no_string_tables()
        p = with_kinds(Plugin.load(str(path), only_signatures={'HDPT'}))
        for r in p.get_records_by_signature('HDPT'):
            if formids.is_own(int(r.form_id.value), p):
                found[(path.name.lower(), formids.object_id(int(r.form_id.value), p))] = r.editor_id
    out = set()
    for s in npc.get_subrecords('PNAM'):
        home, ident = formids.decode(int.from_bytes(bytes(s.data), 'little'), plugin)
        out.add(found.get((home.lower(), ident)))
    return out


# --- the scheme file ---------------------------------------------------------------------------

def test_the_scheme_reads_a_design(tmp_path):
    s = load_scheme(scheme_with(tmp_path, 's.toml', DESIGN))
    sarah = s.npcs[SARAH]
    assert (sarah.skin_tone, sarah.hair, sarah.facial_hair, sarah.eye_color) == \
        (2, 'Human_Female_Hair_Bob', 'FSFFox_Fem_Ruff02', 'Red')
    assert sarah.tints['Dermaesthetic'].option == 'none'
    assert (sarah.tints['Complexion1'].option, sarah.tints['Complexion1'].intensity) == ('Complexion04', 90)
    assert sarah.tints['ComplexionMask1'].color == 'Freckles_Dark'
    assert sarah.morphs == {'Chin': 0.6, 'Ears': 0.0, 'female_fennec_md1_Nose': 0.25}
    assert s.npcs[LODGE_SAM].facial_hair == 'none'


def test_a_designed_race_is_a_pin(tmp_path):
    s = load_scheme(scheme_with(tmp_path, 's.toml', '[npcs.X]\nrace = "FSFHyenaRace"\n'))
    assert s.npc_assignments['X'] == 'FSFHyenaRace'


@pytest.mark.parametrize('bad, says', [
    ('[npc_assignments]\nX = "FSFFoxRace"\n[npcs.X]\nrace = "FSFHyenaRace"\n', 'both'),
    ('[npcs.X]\nskin_tones = 3\n', 'skin_tones'),
    ('[npcs.X.tints]\nComplexion1 = { option = "a", strength = 3 }\n', 'strength'),
    ('[npcs.X.morphs]\nChin = 1.5\n', 'Chin'),
    ('[npcs.X.tints]\nComplexion1 = { option = "a", intensity = 100 }\n', '0.0-2.0'),
])
def test_scheme_mistakes_are_caught_when_read(tmp_path, bad, says):
    path = tmp_path / 's.toml'
    path.write_text(bad, encoding='utf-8')
    with pytest.raises(ValueError, match=says):
        load_scheme(path)


def test_a_race_tint_intensity_is_a_multiplier(tmp_path):
    """The race TOML's tint intensity is the scheme's: 1.0 is the texture as painted (the plugin's 64,
    vanilla's usual and the default), 2.0 the most it stores (128). The old 1-128 scale is a problem."""
    from fsftools.config import load_races
    head = '[race]\neditorid = "R"\nplugin = "p.esm"\n'
    layers = ('[[tint_layers]]\nslot = "A"\nintensity = 2.0\n'
              '[[tint_layers]]\nslot = "B"\n'
              '[[tint_layers]]\nslot = "C"\nintensity = 64\n')
    (tmp_path / 'r.toml').write_text(head + layers, encoding='utf-8')
    race = load_races(tmp_path)['R']
    assert [t.intensity for t in race.tint_layers[:2]] == [128, 64]
    assert any('intensity' in p and '0.0-2.0' in p for p in race.problems), race.problems


# --- what a design writes ----------------------------------------------------------------------

def test_sarah_gets_what_her_design_names(designed, world):
    plugin, npcs, log = designed
    sarah = npcs[SARAH]
    assert sarah.get_subrecord('STON').data[0] == 2
    assert struct.unpack('<I', bytes(sarah.get_subrecord('FMRI').data))[0] == 3        # female_fox_md2
    parts = part_names(plugin, sarah, world)
    assert {'FSFCanine_Female_Hair_Bob', 'FSFFox_Fem_Ruff02'} <= parts, parts
    assert 'FSFCanine_Female_Hair_Choppy_Bob' not in parts
    assert (strings(sarah, 'FHCL'), strings(sarah, 'HCOL'), strings(sarah, 'ECOL')) == \
        (['Platinum'], ['Copper'], ['Red'])
    assert strings(sarah, 'TNAM') == ['Complexion1', 'ComplexionMask1']
    assert strings(sarah, 'QNAM') == ['Complexion04', 'Complexion_Muzzle']
    assert struct.unpack('<I', bytes(sarah.get_subrecords('INTV')[0].data))[0] == 90
    m = morphs(sarah)
    assert m['female_fox_md2_Chin'] == pytest.approx(0.6)
    assert 'female_fox_md2_Ears' not in m
    assert m['female_fennec_md1_Nose'] == pytest.approx(0.25)
    assert all(k.startswith(('female_fox_md2_', 'female_fennec_md1_')) for k in m), m
    assert f'{SARAH} designed: ' in log and 'breed' in log.split(f'{SARAH} designed: ')[1].splitlines()[0]


def test_a_copy_wears_its_copys_design(designed, plain, world):
    """The Lodge Sam's design reaches companion Sam: no beard, grey eyes; the rest as rolled. Undesigned,
    the Lodge one is left to his template, which is companion Sam."""
    plugin, npcs, _ = designed
    base_plugin, base = plain
    assert LODGE_SAM not in base
    before = part_names(base_plugin, base[SAM], world)
    for who in (SAM, LODGE_SAM):
        assert strings(npcs[who], 'ECOL') == ['Grey'], who
        after = part_names(plugin, npcs[who], world)
        assert after < before and all('Ruff' in p for p in before - after), (who, before - after)
    assert subs(npcs[SAM], skip={'PNAM', 'FHCL', 'ECOL'}) == subs(base[SAM], skip={'PNAM', 'FHCL', 'ECOL'})


def test_a_child_takes_tone_and_hair_colour_and_nothing_else_changes(designed, plain):
    _, npcs, _ = designed
    _, base = plain
    girl = npcs[GIRL]
    assert girl.get_subrecord('STON').data[0] == 1 and strings(girl, 'HCOL') == ['Black']
    assert subs(girl, skip={'STON', 'HCOL'}) == subs(base[GIRL], skip={'STON', 'HCOL'})


# --- mistakes ----------------------------------------------------------------------------------

BAD = """
[npcs.Companion_SarahMorgan]
phenotype = "female_wolf_md1"
facial_hair = "FSFFox_Male_Ruff01"
eye_color = "Plaid"

[npcs.Companion_SarahMorgan.tints]
Complexion2 = "Complexion01"
ComplexionMask1 = { option = "Complexion_Muzzle", color = "Tartan" }

[npcs.EncChildFaceF02]
facial_hair = "FSFFox_Fem_Ruff01"

[npcs.Companion_SamCoe]
eye_color = "Blue"
"""


def test_every_mistake_is_reported_with_the_choices(world):
    code, _, log = furrify(world, 'bad', scheme_with(world[0], 'bad.toml', BAD + '\n[npcs.LC165_Lodge_SamCoe]\neye_color = "Grey"\n'),
                           '--dry-run')
    assert code == 2, log
    for says in ('female_wolf_md1', 'female_fox_md2',               # the bad phenotype, and the choices
                 'FSFFox_Male_Ruff01', 'FSFFox_Fem_Ruff03',          # a male ruff on her; her choices
                 'Plaid', 'Hazel',                                   # eye colour, and the choices
                 'Complexion2', 'ComplexionMask1',                   # a slot the race doesn't tint
                 'Tartan', 'Freckles_Dark',
                 f'{GIRL}: a child',                                 # a child takes no facial hair
                 f'{LODGE_SAM}'):                                    # copies designed two ways
        assert says in log, (says, log[-3000:])


def test_a_design_for_an_npc_that_is_not_human_says_what_it_is(world):
    """A design naming an NPC whose winning record isn't human says so, naming the plugin and the
    race -- not that the NPC doesn't exist. Bad Dog's FSF_trial.esp made Companion_SamCoe a wolf,
    and the warning sent him looking for a vanilla EditorID that was there all along (12-14)."""
    robot = 'COM_Quest_SamCoe_Q01_Dumas_AutopilotAI'      # vanilla, AutopilotRace
    extra = f'\n[npcs.{robot}]\neye_color = "Grey"\n\n[npcs.FSFTest_NoSuchNPC]\neye_color = "Grey"\n'
    code, _, log = furrify(world, 'nothuman', scheme_with(world[0], 'nothuman.toml', extra),
                           '--dry-run', npcs=[SAM])
    assert code == 0, log
    line = next((x for x in log.splitlines() if robot in x), '')
    assert all(s in line for s in ('Starfield.esm', 'AutopilotRace', 'not a human NPC')), log[-3000:]
    assert 'names no NPC' not in line, line
    assert '[npcs.FSFTest_NoSuchNPC] names no NPC in the load order' in log, log[-3000:]


# --- --show ------------------------------------------------------------------------------------

def test_show_prints_a_design_that_reproduces_the_roll(world, plain):
    code, _, shown = furrify(world, 'show', SCHEME, '--show', SARAH, '--show', GIRL, npcs=[])
    assert code == 0, shown
    block = shown[shown.index(f'[npcs.{SARAH}]'):]
    block = block[:block.index('# end of --show')]
    for key in ('phenotype', 'skin_tone', 'hair', 'facial_hair', 'eye_color', '.tints]', '.morphs]'):
        assert key in block, (key, block)
    code, out, log = furrify(world, 'again', scheme_with(world[0], 'shown.toml', block))
    assert code == 0, log
    _, again = npcs_of(out)
    _, base = plain
    for who in (SARAH, GIRL):
        assert subs(again[who]) == subs(base[who]), who
