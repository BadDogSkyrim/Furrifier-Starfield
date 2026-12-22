"""build_fsf_kit: the rules that decide what ships and how, on made-up files. Packing itself needs
Archive2 and texconv and is checked by building the kit."""
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_fsf_kit as kit  # noqa: E402

FACE = 'Textures/Actors/Character/FaceCustomization/Starfield.esm'


def dds(path: Path, *, dxgi=None, bits=None):
    """A DDS header only: DX10 with `dxgi`, or legacy uncompressed with `bits` per pixel."""
    head = bytearray(148)
    head[:4] = b'DDS '
    struct.pack_into('<2I', head, 12, 1024, 1024)
    if dxgi is not None:
        head[84:88] = b'DX10'
        struct.pack_into('<I', head, 128, dxgi)
    else:
        struct.pack_into('<II', head, 88, bits, 0xFF)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(head))
    return path


def TEST_TOOLS_FILES_THAT_SHIP():
    """The furrifier's data ships loose; work files don't."""
    assert kit.ships_loose(Path('furrify/scheme.toml'))
    assert kit.ships_loose(Path('furrify/fit_heads/ChildHeadBoy_NoEar.nif'))
    assert kit.ships_loose(Path('furrify/fit_heads/morphs/head_boy/performance/morph.dat'))
    assert kit.ships_loose(Path('crowd/fox/CrowdHead_fox_male.variants.json'))
    assert not kit.ships_loose(Path('crowd/fox/CrowdHead.uvmap.npz'))
    assert not kit.ships_loose(Path('crowd/fox/CrowdHeadBuilder.ps1'))
    assert not kit.ships_loose(Path('crowd/fox/head.png'))
    assert not kit.ships_loose(Path('xxxOld/scheme.toml'))
    assert not kit.ships_loose(Path('furrify/furrify.log'))


def TEST_ARCHIVE_KIND():
    """Game assets go in the archives by kind; plugins, FSFTools and work files stay out."""
    assert kit.archive_kind(Path('Textures/Actors/x_color.dds')) == 'textures'
    assert kit.archive_kind(Path('Meshes/Actors/x.nif')) == 'main'
    assert kit.archive_kind(Path('Geometries/ab/cd.mesh')) == 'main'
    assert kit.archive_kind(Path('Meshes/morphs/x/morph.dat')) == 'main'
    assert kit.archive_kind(Path('Materials/x.mat')) == 'main'
    assert kit.archive_kind(Path('FSF.esm')) is None
    assert kit.archive_kind(Path('FSFTools/furrify/fit_heads/x.nif')) is None
    assert kit.archive_kind(Path('Textures/Actors/x_color.png')) is None
    assert kit.archive_kind(Path('Meshes/x.save')) is None
    assert kit.archive_kind(Path('Meshes/xxxsave/x.nif')) is None


def TEST_STRIP_RUN_PATHS():
    """The release scheme loses the paths that only fit this machine, and keeps the rest."""
    text = ('exclude_npcs = []\n'
            '[run]\n'
            'keep_hair = true\n'
            'out = "C:/Modding/Starfield/Mods/FSF_test"\n'
            'assets = "C:/Modding/Starfield/00StarfieldAssets"\n'
            'log = "C:/x/furrify.log"\n'
            '\n'
            '[proportions]\n'
            'out = 3\n')
    stripped, n = kit.strip_run_paths(text)
    assert n == 3
    assert 'keep_hair = true\n' in stripped
    assert '# out = "C:/Modding/Starfield/Mods/FSF_test"\n' in stripped
    assert '# assets = ' in stripped and '# log = ' in stripped
    assert '[proportions]\nout = 3\n' in stripped, "only [run] is touched"


def TEST_FACEGEN_COMPRESSION(tmp_path):
    """Baked FaceGen maps written uncompressed get vanilla's formats; anything else is left alone."""
    face = tmp_path / FACE
    assert kit.face_format(dds(face / '00005638_Color.dds', dxgi=29), tmp_path) == 'BC1_UNORM_SRGB'
    assert kit.face_format(dds(face / '00005638_ao.dds', bits=8), tmp_path) == 'BC4_UNORM'
    assert kit.face_format(dds(face / '00005638_rough.dds', bits=8), tmp_path) == 'BC4_UNORM'
    assert kit.face_format(dds(face / '00005638_Normal.dds', dxgi=84), tmp_path) is None
    assert kit.face_format(dds(face / '00005639_Color.dds', dxgi=71), tmp_path) is None, \
        "already compressed"
    other = tmp_path / 'Textures/Actors/FSFFox/faces/chargen/female_default_color.dds'
    assert kit.face_format(dds(other, dxgi=29), tmp_path) is None, "chargen stays uncompressed"


def TEST_RGB_MASKS_RETAGGED(tmp_path):
    """Archive2 silently leaves out an 8bpp DDS whose header says RGB (vanilla's convention for a
    chargen mask), and takes the same pixels flagged LUMINANCE. The staged copy is retagged; the
    mod's own file isn't touched."""
    src = dds(tmp_path / 'mod/fct_ears_mask.dds', bits=8)
    head = bytearray(src.read_bytes())
    struct.pack_into('<I', head, 80, 0x40)                    # DDPF_RGB
    src.write_bytes(bytes(head) + b'\x7f' * 16)
    assert kit.needs_retag(src)
    out = tmp_path / 'stage/fct_ears_mask.dds'
    kit.stage_file(src, out)
    staged = out.read_bytes()
    assert struct.unpack_from('<I', staged, 80)[0] == 0x20000
    assert staged[:80] == src.read_bytes()[:80] and staged[84:] == src.read_bytes()[84:]
    assert struct.unpack_from('<I', src.read_bytes(), 80)[0] == 0x40, "the mod's file is untouched"
    assert not kit.needs_retag(dds(tmp_path / 'mod/x_color.dds', dxgi=29))
    plain = dds(tmp_path / 'mod/y_mask.dds', bits=8)          # flags 0: not ours to judge
    assert not kit.needs_retag(plain)
    other = tmp_path / 'stage/y_mask.dds'
    kit.stage_file(plain, other)
    assert other.read_bytes() == plain.read_bytes()


def TEST_FOMOD_NAMES_WHAT_THE_KIT_MAKES():
    """Every folder and file ModuleConfig installs is one the builder puts in the kit."""
    tree = ET.parse(kit.FOMOD_SRC / 'ModuleConfig.xml')
    folders = {e.get('source') for e in tree.iter('folder')}
    files = {e.get('source') for e in tree.iter('file')}
    # Whole race folders: a race's plugin comes with its archives (its player and preset FaceGen).
    assert folders == {kit.CORE} | {folder for folder, _ in kit.PLAYER_RACES.values()}
    assert files == set()
    names = [p.get('name') for p in tree.iter('plugin')]
    assert names == list(kit.PLAYER_RACES) + ['Human']


def TEST_INFO_VERSION():
    """info.xml carries the version the archives are named with."""
    info = ET.parse(kit.FOMOD_SRC / 'info.xml')
    assert info.findtext('Version') == kit.VERSION
