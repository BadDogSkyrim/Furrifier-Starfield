"""Scars: an NPC keeps its own scar, with the textures of the race's [scars] folder.

A scar is a Complex-group tint layer (MNAM 2) under the slot `Scars`; its key (QNAM) names it, and
VNAM is its colour texture. The test races' fox gets a [scars] folder of the test's own, in an
overlay: vanilla's Burn_EzekielRightCheek textures, copied there, and nothing else. So
Crew_Elite_Ezekiel keeps his scar and LvlCrimsonFleet_Boss_Male's Scar_LipLeftHeavy is missing.
"""
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import tt  # noqa: E402
from tests.fsfdata import BUILTIN, RACES, SCHEME, game_data  # noqa: E402

FOLDER = 'Textures\\Actors\\FSFTest\\Scars'
VANILLA = Path(tt.SF_ASSETS) / 'textures/actors/human/faces/chargen/postblenddetails/scars'
KEPT, MISSING = 'Burn_EzekielRightCheek', 'Scar_LipLeftHeavy'
EZEKIEL, BOSS = 'Crew_Elite_Ezekiel', 'LvlCrimsonFleet_Boss_Male'
CHANNELS = ('color', 'normal', 'ao', 'rough')


@pytest.fixture(scope='module')
def scar_data(tmp_path_factory):
    """game_data() with the test's scar folder over it: Ezekiel's scar's four textures, and
    Scar_01's colour alone (no NPC here has it: a scar the race would bake flat)."""
    from fsftools.overlay import merged_view
    tmp = tmp_path_factory.mktemp('scars')
    folder = tmp / 'over' / FOLDER.replace('\\', '/')
    folder.mkdir(parents=True)
    for channel in CHANNELS:
        shutil.copy(VANILLA / f'{KEPT.lower()}_{channel}.dds', folder)
    shutil.copy(VANILLA / 'scar_01_color.dds', folder)
    return tmp, merged_view(game_data(), tmp / 'over', replaces=[], hide=[], where=tmp / 'view')


def races_with_scars(tmp: Path, scars: str) -> Path:
    """The test races, the fox with a [scars] table; crowd manifests made absolute."""
    folder = tmp / f'races_{abs(hash(scars))}'
    folder.mkdir(exist_ok=True)
    for src in RACES.glob('*.toml'):
        text = src.read_text(encoding='utf-8')
        text = re.sub(r'"(\.\./[^"]+)"', lambda m, here=src.parent: f'"{(here / m.group(1)).resolve().as_posix()}"', text)
        if src.stem == 'FSFFoxRace':
            text += '\n[scars]\n' + scars
        (folder / src.name).write_text(text, encoding='utf-8')
    return folder


def furrify(data: Path, races: Path, out: Path, *npcs):
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(out), '--scheme', str(SCHEME), '--builtin', str(BUILTIN), '--races', str(races)]
    for n in npcs:
        cmd += ['--only', n]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    from esplib import Plugin
    from fsftools.load_order import no_string_tables
    no_string_tables()
    return {r.editor_id: r for r in Plugin.load(str(out)).get_records_by_signature('NPC_')}, proc.stdout


def tint_entries(npc):
    """[(MNAM, TNAM, QNAM, VNAM, INTV)] from the NPC's tint array."""
    subs = npc.subrecords
    out = []
    for i, s in enumerate(subs):
        if s.signature == 'MNAM' and i + 5 < len(subs) and subs[i + 1].signature == 'TNAM':
            t = [bytes(subs[i + k].data) for k in range(6)]
            out.append((struct.unpack('<I', t[0])[0], t[1].rstrip(b'\0').decode(), t[2].rstrip(b'\0').decode(),
                        t[3].rstrip(b'\0').decode(), struct.unpack('<I', t[5])[0]))
    return out


def scars(npc):
    return [e for e in tint_entries(npc) if e[1] == 'Scars']


def test_an_npc_keeps_its_scar_and_one_the_folder_lacks_is_dropped(scar_data):
    tmp, data = scar_data
    npcs, log = furrify(data, races_with_scars(tmp, f'folder = "{FOLDER}"\n'.replace('\\', '\\\\')),
                        tmp / 'drop.esm', EZEKIEL, BOSS)
    assert scars(npcs[EZEKIEL]) == [(2, 'Scars', KEPT, f'{FOLDER}\\{KEPT.lower()}_color.dds', 64)], \
        'his own key and strength, the race folder\'s texture, a Complex entry'
    assert scars(npcs[BOSS]) == [], 'the folder has no Scar_LipLeftHeavy'
    assert re.search(r'INFO.*scar.*Scar_LipLeftHeavy', log), log
    assert all(e[0] == 1 for e in tint_entries(npcs[EZEKIEL]) if e[1] != 'Scars'), 'the rest stay Simple'
    warned = [line for line in log.splitlines() if 'scar_01' in line.lower()]
    assert warned and all(w in warned[0] for w in ('normal', 'ao', 'rough')), log
    assert not [line for line in log.splitlines() if KEPT.lower() in line.lower() and 'WARN' in line], log


def test_a_missing_scar_takes_the_races_fallback(scar_data):
    tmp, data = scar_data
    races = races_with_scars(tmp, f'folder = "{FOLDER}"\nmissing = "{KEPT}"\n'.replace('\\', '\\\\'))
    npcs, _ = furrify(data, races, tmp / 'fallback.esm', BOSS)
    assert scars(npcs[BOSS]) == [(2, 'Scars', KEPT, f'{FOLDER}\\{KEPT.lower()}_color.dds', 37)], \
        'the fallback key, at his own scar\'s strength'


def test_a_race_without_scars_drops_them(scar_data):
    tmp, data = scar_data
    npcs, log = furrify(data, RACES, tmp / 'none.esm', EZEKIEL)
    assert scars(npcs[EZEKIEL]) == []
    # Says why: the race has no [scars] at all -- not that its folder lacks the texture, which
    # sent Bad Dog looking for textures he had made (12-14).
    line = next((x for x in log.splitlines() if 'INFO' in x and 'scar' in x), '')
    assert re.search(r'no \[scars\].*FSF\w*Race.*Burn_EzekielRightCheek', line), log
    assert 'no texture' not in line, line


def test_a_fallback_the_folder_lacks_is_a_problem(scar_data):
    tmp, data = scar_data
    races = races_with_scars(tmp, f'folder = "{FOLDER}"\nmissing = "Scar_Nowhere"\n'.replace('\\', '\\\\'))
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(tmp / 'bad.esm'), '--scheme', str(SCHEME), '--builtin', str(BUILTIN),
           '--races', str(races), '--only', BOSS]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode != 0 and 'Scar_Nowhere' in proc.stdout + proc.stderr, proc.stdout + proc.stderr


def test_a_design_sets_or_removes_a_scar(scar_data):
    """tints.Scars in an NPC's design: a key gives the NPC that scar, at the strength of its own
    (1.0 = 64 when it had none); 'none' takes its scar away."""
    tmp, data = scar_data
    scheme = tmp / 'scheme_scars.toml'
    scheme.write_text(SCHEME.read_text(encoding='utf-8')
                      + f'\n[npcs.{BOSS}.tints]\nScars = "{KEPT}"\n'
                      + f'\n[npcs.{EZEKIEL}.tints]\nScars = "none"\n', encoding='utf-8')
    races = races_with_scars(tmp, f'folder = "{FOLDER}"\n'.replace('\\', '\\\\'))
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(data), '--plugin', 'FSF.esm',
           '--out', str(tmp / 'design.esm'), '--scheme', str(scheme), '--builtin', str(BUILTIN),
           '--races', str(races), '--only', BOSS, '--only', EZEKIEL]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    from esplib import Plugin
    npcs = {r.editor_id: r for r in Plugin.load(str(tmp / 'design.esm')).get_records_by_signature('NPC_')}
    assert scars(npcs[BOSS]) == [(2, 'Scars', KEPT, f'{FOLDER}\\{KEPT.lower()}_color.dds', 37)]
    assert scars(npcs[EZEKIEL]) == []


# --- the bake ------------------------------------------------------------------------------------

@pytest.fixture(scope='module')
def ezekiel(tmp_path_factory):
    """Crew_Elite_Ezekiel as he stands, baked by us with his scar and without it, and the game's own
    bake of him, each map decoded to 0..1."""
    from dataclasses import replace
    from fsftools import facegen
    from fsftools.config import load_races
    from fsftools.furrify_npc import change_from_npc
    from fsftools.load_order import load_plugins
    from fsftools.race_data import RaceAppearance, avm_index
    from test_facegen import decode_png
    assets = Path(tt.SF_ASSETS)
    tmp = tmp_path_factory.mktemp('ezekiel')
    order = ['Starfield.esm']
    plugins = load_plugins(game_data(), order)
    base = avm_index(plugins, order)
    appearances = {e: RaceAppearance(c, plugins, base, assets)
                   for e, c in load_races(ROOT / 'tests' / 'fixtures' / 'vanilla_races').items()}
    change = change_from_npc(plugins.get_record_by_edid('NPC_', EZEKIEL), plugins)
    assert [t.option for t in change.tints if t.slot == 'Scars'] == [KEPT]
    plain = replace(change, tints=[t for t in change.tints if t.slot != 'Scars'])
    maps = {}
    for name, c in (('scarred', change), ('plain', plain)):
        out = tmp / name
        count, problems = facegen.bake_all([c], appearances, plugins, assets, out, log=lambda *a: None, assets=assets)
        assert count == 1 and not problems, problems
        tex = out / 'Textures/Actors/Character/FaceCustomization/Starfield.esm'
        maps[name] = {m: decode_png(tex / f'0017A867_{m}.dds', tmp) / 255 for m in ('Color', 'Normal', 'ao', 'rough')}
    ck = assets / 'textures/actors/character/facecustomization/starfield.esm'
    maps['ck'] = {m: decode_png(ck / f'0017a867_{m.lower()}.dds', tmp) / 255 for m in ('Color', 'Normal', 'ao', 'rough')}
    alpha = decode_alpha(VANILLA / f'{KEPT.lower()}_color.dds', tmp)
    accent = decode_alpha(Path(tt.SF_ASSETS) / 'textures/actors/human/faces/chargen/postblenddetails/accents'
                          / 'accents_roughface_color.dds', tmp)
    return maps, (alpha > 0.3) & (accent < 0.02)


def decode_alpha(path, work):
    from PIL import Image
    from fsftools.texconv import find_texconv
    subprocess.run([find_texconv(), '-nologo', '-y', '-ft', 'png', '-f', 'R8G8B8A8_UNORM', '-o', str(work), str(path)],
                   capture_output=True, text=True)
    import numpy as np
    return np.asarray(Image.open(Path(work) / (Path(path).stem + '.png')).convert('RGBA'), np.float64)[..., 3] / 255


def error(maps, name, m, where, channels):
    import numpy as np
    return float(np.abs(maps[name][m][..., channels] - maps['ck'][m][..., channels])[where].mean())


@pytest.mark.parametrize('m', ['ao', 'rough'])
def test_the_scar_goes_into_ao_and_roughness_as_the_ck_bakes_it(ezekiel, m):
    """In the scar (and out of his accent layer), the CK's AO and roughness are the scar's laid
    over the face's by the scar colour's alpha (measured on Ezekiel, 2026-12-07: off by 0.002 and
    0.004 where leaving it out is off by 0.04 and 0.06)."""
    maps, where = ezekiel
    assert error(maps, 'plain', m, where, slice(0, 1)) > 0.03, 'without the scar: far off'
    assert error(maps, 'scarred', m, where, slice(0, 1)) < 0.01


def test_the_scar_brings_the_normal_map_closer_to_the_cks(ezekiel):
    """The normal map: the same lay-on is an approximation (no simple blend fits the CK's), but it
    must be closer than leaving the scar out."""
    maps, where = ezekiel
    assert error(maps, 'scarred', 'Normal', where, slice(0, 2)) < error(maps, 'plain', 'Normal', where, slice(0, 2))

