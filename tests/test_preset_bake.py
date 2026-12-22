"""preset_bake: the checks and the install, on made-up folders. Which NPCs get baked, and the bakes
themselves, need the race plugins and are checked by running sf_bakepresets.py."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fsftools import preset_bake  # noqa: E402

TEX = Path('Textures/Actors/Character/FaceCustomization/FSF.esm')
GEOM = Path('Meshes/Actors/Character/FaceGenData/FaceGeom/FSF.esm')


def write(path: Path, data: bytes = b'x'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def TEST_MISSING_TINTS(tmp_path):
    """A tint whose texture isn't in Data is named; one that is, isn't."""
    write(tmp_path / 'Textures/Actors/X/here_color.dds')
    change = SimpleNamespace(tints=[SimpleNamespace(texture=r'Textures\Actors\X\here_color.dds'),
                                    SimpleNamespace(texture=r'Textures\Actors\X\gone_color.dds')])
    assert preset_bake.missing_tints(change, tmp_path) == [r'Textures\Actors\X\gone_color.dds']


def TEST_MOD_HOLDING(tmp_path):
    """The mod with the plugin; with two, the one named after it; with two and neither named, an error."""
    write(tmp_path / 'FSF' / 'FSF.esm')
    write(tmp_path / 'Furry_Starfield_0.5' / 'FSF.esm')
    write(tmp_path / 'FSFPlayer_Hyena' / 'FSFPlayer_HYENA.esm')
    assert preset_bake.mod_holding(tmp_path, 'FSF.esm').name == 'FSF'
    assert preset_bake.mod_holding(tmp_path, 'FSFPlayer_HYENA.esm').name == 'FSFPlayer_Hyena'
    assert preset_bake.mod_holding(tmp_path, 'Nope.esm') is None
    write(tmp_path / 'A' / 'Two.esm')
    write(tmp_path / 'B' / 'Two.esm')
    with pytest.raises(ValueError):
        preset_bake.mod_holding(tmp_path, 'Two.esm')


def TEST_INSTALL(tmp_path):
    """New files are copied; a file already there is backed up and rewritten in place (a hardlink to
    it sees the new bytes); a mesh already there is kept; another mod's FaceGen for the same NPC is
    moved to the backup, and its FaceGen for other NPCs stays."""
    out, mods, backup = tmp_path / 'out', tmp_path / 'mods', tmp_path / 'backup'
    write(out / 'FSF' / TEX / '00000A75_Color.dds', b'new colour')
    write(out / 'FSF' / TEX / '00000A75_ao.dds', b'new ao')
    write(out / 'FSF' / GEOM / '00000A75.NIF', b'new nif')
    write(out / 'FSF' / 'Geometries/aa/bb.mesh', b'mesh')
    write(mods / 'FSF' / 'FSF.esm')
    old = write(mods / 'FSF' / 'textures/actors/character/facecustomization/fsf.esm/00000A75_Color.dds',
                b'old colour')
    write(mods / 'FSF' / 'geometries/aa/bb.mesh', b'mesh')
    deployed = tmp_path / 'Data' / '00000A75_Color.dds'
    deployed.parent.mkdir()
    os.link(old, deployed)
    write(mods / 'Prebuilt' / 'FSFNPC.esm')
    stale = write(mods / 'Prebuilt' / GEOM / '00000A75.NIF', b'ck nif')
    other = write(mods / 'Prebuilt' / GEOM / '00012345.NIF', b'npc nif')

    counts = preset_bake.install(out, mods, backup, log=lambda *a: None)

    assert counts == {'new': 2, 'replaced': 1, 'meshes kept': 1, 'set aside': 1}
    assert old.read_bytes() == b'new colour' and deployed.read_bytes() == b'new colour'
    assert (backup / 'FSF' / TEX / '00000A75_Color.dds').read_bytes() == b'old colour'
    assert (mods / 'FSF' / TEX / '00000A75_ao.dds').read_bytes() == b'new ao'
    assert not stale.exists() and (backup / 'Prebuilt' / GEOM / '00000A75.NIF').read_bytes() == b'ck nif'
    assert other.exists()
