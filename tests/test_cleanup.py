"""cleanup / sf_cleanup: a made-up game and mod folder with a used and an unused file of each kind, then
(read-only) FSF's own nifs, against PyNifly's reader."""
import os
import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import sf_cleanup  # noqa: E402
from fsftools import cleanup  # noqa: E402
from fsftools.errors import FurrifyError  # noqa: E402
from fsftools.game_paths import mesh_rel  # noqa: E402

HASHED = '0123456789abcdef0123\\0123456789abcdef0123'


def record(sig, form_id, *subs, packed=False):
    body = b''.join(s + struct.pack('<H', len(d)) + d for s, d in subs)
    if packed:
        body = struct.pack('<I', len(body)) + zlib.compress(body)
    return sig + struct.pack('<IIIIHH', len(body), 0x40000 if packed else 0, form_id, 0, 0, 0) + body


def plugin(masters, *records):
    """A full Starfield plugin's bytes. records: (signature, FormID, [strings], packed)."""
    head = [(b'HEDR', struct.pack('<fiI', 0.96, len(records), 0x800))]
    for m in masters:
        head += [(b'MAST', m.encode() + b'\0'), (b'DATA', bytes(8))]
    out = record(b'TES4', 0, *head)
    out = out[:8] + struct.pack('<I', 1) + out[12:]
    for sig, fid, texts, packed in records:
        rec = record(sig, fid, (b'EDID', b'X%X\0' % fid), *[(b'MODL', t.encode() + b'\0') for t in texts], packed=packed)
        out += b'GRUP' + struct.pack('<I4sIIHH', 24 + len(rec), sig, 0, 0, 0, 0)[:20] + rec
    return out


def nif(*names):
    return b'Gamebryo\n' + b''.join(b'\x01\x00' + struct.pack('<I', len(n)) + n.encode() + struct.pack('<I', 1) for n in names)


def mat(*names):
    return ('{"Objects":[%s]}' % ','.join('{"v":"%s"}' % n.replace('\\', '\\\\') for n in names)).encode()


USED = {
    'meshes/a/body.nif': nif('Materials\\A\\Skin.mat', 'FSF\\Body', HASHED),
    'meshes/a/body_facebones.nif': nif('FSF\\Body_fb'),         # companions nothing names, and
    'meshes/a/body_thin.nif': nif('FSF\\Body_thin'),            # what only they name
    'meshes/a/body_thin_facebones.nif': nif(),
    'meshes/a/body_overweight.nif': nif(),
    'meshes/a/packed.nif': nif(),                               # named in a compressed record
    'meshes/morphs/a/chargen/morph.dat': b'm',
    'meshes/morphs/a/earrings.nif/chargen/morph.dat': b'm',     # a folder with a dot in its name
    'geometries/FSF/Body.mesh': b'x', 'geometries/FSF/Body_fb.mesh': b'x', 'geometries/FSF/Body_thin.mesh': b'x',
    'geometries/' + HASHED.replace('\\', '/') + '.mesh': b'x',
    'materials/a/skin.mat': mat('Data\\Textures\\A\\Skin_color.DDS', 'materials\\a\\base.mat'),
    'materials/a/base.mat': mat('A/Base_normal.dds'),
    'textures/a/skin_color.dds': b'd', 'textures/a/base_normal.dds': b'd',
    'textures/a/faces/fct_chin_mask.dds': b'd',                 # in the folder the race names
    'textures/a/faces/md1_sk0_color.dds': b'd',
    'textures/z/fct_nose_mask.dds': b'd',                       # a mask, wherever it is
    'textures/vanilla/replaced.dds': b'd',                      # the game's archive has this path
    'meshes/actors/character/facegendata/facegeom/mod.esm/00000801.nif': nif('FSF\\Face'),
    'textures/actors/character/facecustomization/mod.esm/00000801_color.dds': b'd',
    'meshes/actors/character/facegendata/facegeom/starfield.esm/00000901.nif': nif(),   # an override
    'geometries/FSF/Face.mesh': b'x',
    'geometries/FSF/ForOther.mesh': b'x',                       # used by another mod's nif
    'textures/a/teeth/mouth_color.dds': b'd',                   # the plugin names only the colour;
    'textures/a/teeth/mouth_ao.dds': b'd',                      # the game finds the rest of the set
    'textures/a/teeth/mouth_normal.dds': b'd',
    'textures/a/teeth/mouth_rough.dds': b'd',
}
UNUSED = {
    'meshes/a/old.nif': nif('FSF\\Old', 'materials\\a\\old.mat'),
    'meshes/a/old_thin.nif': nif(),                             # a companion of an unused nif
    'meshes/a/old_facebones.nif': nif(),
    'meshes/morphs/a/old/morph.dat': b'm',
    'geometries/FSF/Old.mesh': b'x',
    'materials/a/old.mat': mat('A\\old_color.dds'),
    'textures/a/old_color.dds': b'd',
    'textures/a/faces/sub/old.dds': b'd',                       # below the named folder, not in it
    'meshes/actors/character/facegendata/facegeom/starfield.esm/00000999.nif': nif('FSF\\OldFace'),
    'textures/actors/character/facecustomization/starfield.esm/00000999_ao.dds': b'd',
    'geometries/FSF/OldFace.mesh': b'x',
    'textures/a/teeth/fang_ao.dds': b'd',                       # a set nothing uses
}
UNJUDGED = {'textures/a/skin_color.png': b'p', 'textures/a/old_color.png': b'p', 'FSFTools/x.toml': b't',
            'FSFTools/heads/spare.nif': nif(), 'meshes/a/regions.txt': b't', 'meshes/a/settings.dat': b's',
            'textures/a/stray.mesh': b'x'}


def key(rel):
    return rel.lower().replace('/', '\\')


def put(root, files):
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}


class Game:
    def __init__(self, tmp):
        self.mods, self.data, self.mod = tmp / 'Mods', tmp / 'Data', tmp / 'Mods' / 'Mine'
        self.data.mkdir(parents=True)
        (self.data / 'Starfield.esm').write_bytes(plugin([], (b'NPC_', 0x901, [], False), (b'NPC_', 0x999, [], False)))
        put(self.mod, {**USED, **UNUSED, **UNJUDGED, 'Mod.esm': plugin(
            ['Starfield.esm'],
            (b'ARMA', 0x01000800, ['a\\body.nif', 'meshes\\morphs\\A\\chargen', 'Meshes\\Morphs\\A\\Earrings.nif\\chargen'], False),
            (b'RACE', 0x01000802, ['A\\Faces'], False),
            (b'ARMA', 0x01000803, ['A\\Packed.nif'], True),
            (b'TXST', 0x01000804, ['A\\Teeth\\Mouth_color.dds'], False),
            (b'NPC_', 0x01000801, [], False), (b'NPC_', 0x901, [], False))})
        put(self.data, {'Mod.esm': (self.mod / 'Mod.esm').read_bytes(),
                        'Other.esm': plugin(['Starfield.esm'], (b'ARMA', 0x01000800, ['other.nif'], False)),
                        'meshes/other.nif': nif('FSF\\ForOther')})
        name = b'textures\\vanilla\\replaced.dds'            # a BTDX header and name table, no files in it
        (self.data / 'Game.ba2').write_bytes(b'BTDX' + struct.pack('<I4sIQ', 2, b'GNRL', 1, 32) + bytes(8)
                                             + struct.pack('<H', len(name)) + name)
        self.txt, self.ccc = tmp / 'Plugins.txt', tmp / 'none.ccc'
        self.activate('Mod.esm', 'Other.esm')
        self.unused_dir = tmp / 'Unused'

    def activate(self, *names):
        self.txt.write_text(''.join(f'*{n}\n' for n in names))

    def find(self, **kw):
        return cleanup.find_unused(self.mod, self.data, plugins_txt=str(self.txt), ccc_file=str(self.ccc), **kw)

    def run(self, *args):
        return sf_cleanup.main([str(self.mod), '--data', str(self.data), '--plugins-txt', str(self.txt),
                                '--ccc', str(self.ccc), *args])


@pytest.fixture
def game(tmp_path):
    return Game(tmp_path)


def test_exactly_the_unused(game):
    assert game.find().unused == sorted(key(r) for r in UNUSED)


def test_report_changes_nothing(game, capsys):
    before = snapshot(game.mods), snapshot(game.data)
    assert game.run() == 0
    assert (snapshot(game.mods), snapshot(game.data)) == before
    listed = next(game.unused_dir.glob('*.txt')).read_text()
    assert all(key(r) in listed for r in UNUSED) and not any(key(r) in listed for r in USED)
    assert f"{len(UNUSED)} unused" in capsys.readouterr().out


def test_move_and_put_back(game):
    before = snapshot(game.mod)
    assert game.run('--move') == 0
    assert snapshot(game.mod).keys() == {str(Path(r)) for r in {**USED, **UNJUDGED, 'Mod.esm': 0}}
    moved = next(p for p in game.unused_dir.iterdir() if p.is_dir())
    assert snapshot(moved) == {str(Path(r)): d for r, d in UNUSED.items()}
    assert not list(game.mod.glob('textures/a/faces/sub')), "an emptied folder is left behind"
    assert game.run('--put-back', str(moved)) == 0
    assert snapshot(game.mod) == before


def test_put_back_is_all_or_none(game):
    game.run('--move')
    moved = next(p for p in game.unused_dir.iterdir() if p.is_dir())
    put(game.mod, {'meshes/a/old.nif': b'newer'})
    before = snapshot(game.mods), snapshot(moved)
    assert game.run('--put-back', str(moved)) == 2
    assert (snapshot(game.mods), snapshot(moved)) == before


def test_delete(game):
    assert game.run('--delete') == 0
    assert snapshot(game.mod).keys() == {str(Path(r)) for r in {**USED, **UNJUDGED, 'Mod.esm': 0}}
    assert game.find().unused == [], "a second run finds more"


def test_inactive_plugin_warns_and_stops_removal(game, capsys):
    put(game.mods, {'Wolf/Wolf.esm': plugin(['Starfield.esm', 'Mod.esm'], (b'ARMA', 0x02000800, ['a\\old.nif'], False)),
                    'Stranger/Stranger.esm': plugin(['Starfield.esm'], (b'ARMA', 0x01000800, ['a\\old.nif'], False))})
    before = snapshot(game.mod)
    for how in ('--move', '--delete'):
        assert game.run(how) == 2
        assert snapshot(game.mod) == before
    out = capsys.readouterr().out
    assert 'Wolf.esm isn\'t active, and it uses 6 ' in out      # the nif, two companions, mesh, mat, dds
    assert 'Stranger' not in out                                # doesn't build on this mod
    assert game.run('--move', '--ignore-inactive') == 0


def test_another_profiles_copy_of_a_plugin(game):
    """FSF_Gameplay's FSFNPC.esm, while FSF_test's is deployed."""
    put(game.mods, {'Play/Other.esm': plugin(['Starfield.esm', 'Mod.esm'], (b'ARMA', 0x02000800, ['a\\old.nif'], False))})
    assert [Path(p).parent.name for p in game.find().inactive] == ['Play']


def test_own_plugin_inactive(game):
    game.activate('Other.esm')
    r = game.find()
    assert 'Mod.esm' in r.warnings[0]
    assert key('meshes/a/body.nif') in r.inactive[str(game.mod / 'Mod.esm')]
    assert game.run('--delete') == 2


@pytest.mark.parametrize('broken', ['empty copy here', 'other copy deployed', 'empty', 'cut short', 'bad record'])
def test_a_plugin_that_cant_be_trusted_stops_it(game, broken):
    good = (game.mod / 'Mod.esm').read_bytes()
    here, there = {'empty copy here': (b'', good), 'other copy deployed': (good, good + plugin([])),
                   'empty': (b'', b''), 'cut short': (good[:-5],) * 2,
                   'bad record': (good.replace(b'\x78\x9c', b'\0\0'),) * 2}[broken]
    assert here != good or there != good
    (game.mod / 'Mod.esm').write_bytes(here)
    (game.data / 'Mod.esm').write_bytes(there)
    before = snapshot(game.mod)
    assert game.run('--delete') == 2
    assert snapshot(game.mod) == before


def test_no_mod_plugin_active(game):
    game.activate()
    with pytest.raises(FurrifyError, match='no mod plugin'):
        game.find()


def test_folders_refused(game):
    put(game.data, {'sub/meshes/a.nif': nif()})
    for folder in (game.data, game.data / 'sub', game.data.parent, game.mod / 'missing'):
        with pytest.raises(FurrifyError):
            cleanup.find_unused(folder, game.data, plugins_txt=str(game.txt), ccc_file=str(game.ccc))
    assert game.run('--move', '--to', str(game.mods / 'Unused')) == 2


def test_unpacked_assets_mark_a_replacer(game, tmp_path):
    put(tmp_path / 'Assets', {'materials/a/old.mat': b''})
    assert key('materials/a/old.mat') not in game.find(assets=tmp_path / 'Assets').unused


def test_fsf_nifs_against_pynifly():
    """Real nifs: every mesh and material PyNifly reads from one, the string scan finds too."""
    import tt
    from pyn.pynifly import NifFile
    root = Path(tt.SF_ASSETS) / 'meshes'
    nifs = sorted((ROOT / 'tests' / 'fixtures').rglob('*.nif'))
    if root.is_dir():
        for sub in ('clothes', 'actors/human', 'actors/human_crowd'):
            nifs += sorted((root / sub).rglob('*.nif'))[::25]
    checked = 0
    for path in nifs:
        found = {t for s in cleanup.nif_texts(path.read_bytes()) for t in cleanup.targets(s)}
        for s in NifFile(str(path)).shapes:
            names = [mesh_rel(m) for m in s.mesh_paths() if m] if hasattr(s, 'mesh_paths') else []
            if s.shader and (s.shader.name or '').lower().endswith('.mat'):
                names.append(s.shader.name)
            for n in names:
                assert set(cleanup.targets(n)) <= found, f"{path}: {n}"
                checked += 1
    assert checked > 50


def test_no_path_is_compared_raw():
    assert cleanup.norm('Data/Meshes\\\\A/B.nif') == 'meshes\\a\\b.nif'
    assert cleanup.targets('C:\\x\\skin.png') == ['textures\\c:\\x\\skin.dds']
    assert os.path.splitext(cleanup.targets('FSF\\Body')[0])[1] == '.mesh'
