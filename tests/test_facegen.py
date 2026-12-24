"""The FaceGen bake, checked against output the Creation Kit wrote for the same inputs.

tests/fixtures/ck_bake holds a copy of the CK's files from 2026-11-05, so re-baking in the CK can't
move the target. The source assets come from the FSF snapshot. Whole-NPC comparisons against the CK
are in test_facegen_presets.py.
"""
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
from fsfdata import BUILTIN, RACES, SCHEME, game_data  # noqa: E402
sys.path.insert(0, str(ROOT))
from fsftools import facegen, records  # noqa: E402
import tt  # noqa: E402
from fsftools.load_order import load_plugins, order_for_plugin  # noqa: E402

CK = ROOT / 'tests' / 'fixtures' / 'ck_bake'
DERM05 = r'Textures\Actors\FSFFox\faces\chargen\postblenddetails\dermaesthetic\male_fox_derm05_color.dds'
COMPLEX04 = r'Textures\Actors\FSFFox\faces\chargen\postblenddetails\complexion\Complexion04_color.dds'
DETAILS04 = r'Textures\Actors\FSFFox\faces\chargen\postblenddetails\complexion\Details04_mask.dds'
SK3 = r'Textures\Actors\FSFFox\faces\chargen\male_fox_sk3_color.dds'
SK5 = r'Textures\Actors\FSFFox\faces\chargen\male_fox_sk5_color.dds'
MOLES_LIGHT = bytes([150, 4, 24, 71])
NO_COLOR = b'\0\0\0\0'


@pytest.fixture(scope='module')
def world():
    data = game_data()
    order = order_for_plugin(data, 'FSF.esm')
    return dict(data=data, plugins=load_plugins(data, order))


def read_color(path):
    b = Path(path).read_bytes()
    assert b[84:88] == b'DX10' and struct.unpack_from('<I', b, 128)[0] == 29, 'R8G8B8A8_UNORM_SRGB'
    h, w = struct.unpack_from('<II', b, 12)
    return np.frombuffer(b, np.uint8, h * w * 4, 148).reshape(h, w, 4)[..., :3] / 255.0


def color_error(world, name, base, layers):
    got = facegen.composite_face(world['data'], base, layers, {})
    return np.abs(got / 255.0 - read_color(CK / f'{name}_Color.dds'))


def test_children_get_no_facegen():
    """Vanilla ships no FaceGen for any of its 51 ChildRace NPCs and the game never reads ours (a
    red test face never showed, 12-03): it builds a child's face at runtime. Baking them is waste."""
    from types import SimpleNamespace
    adult = SimpleNamespace(new_race_edid='FoxRace', npc_editorid='Mama')
    kid = SimpleNamespace(new_race_edid='FoxChildRace', npc_editorid='Bobby')
    appearances = {'FoxRace': SimpleNamespace(cfg=SimpleNamespace(child_race_editorid='FoxChildRace'))}
    assert facegen.split_children([adult, kid], appearances) == ([adult], [kid])
    with tempfile.TemporaryDirectory() as td:
        assert facegen.bake_all([kid], appearances, None, td, td, log=lambda *a: None) == (0, [])
        assert not list(Path(td).iterdir())


def test_colour_layers_match_the_ck(world):
    e = color_error(world, '00005999', SK3, [(DERM05, NO_COLOR, 64), (COMPLEX04, NO_COLOR, 64)])
    assert e.max() < 0.01, e.max()


def test_mask_colour_matches_the_ck(world):
    e = color_error(world, '00003A09', SK5,
                    [(DERM05, NO_COLOR, 64), (COMPLEX04, NO_COLOR, 64), (DETAILS04, MOLES_LIGHT, 64)])
    assert e.max() < 0.01, e.max()


def test_a_mask_with_no_colour_paints_black(world):
    """A mask (an R8 `_mask`, no alpha) with NNAM 00000000 isn't invisible: it paints black through
    the mask, as the CK baked the hyena male preset's Complexion_Ears (2026-11-21)."""
    bare = facegen.composite_face(world['data'], SK3, [], {}).astype(int)
    got = facegen.composite_face(world['data'], SK3, [(DETAILS04, NO_COLOR, 64)], {}).astype(int)
    mask = facegen._load(world['data'], DETAILS04, {})[..., 0]
    assert mask.max() > 0.25, "the mask paints somewhere"
    assert np.abs(got - bare)[mask == 0].max() <= 1, "untouched outside the mask"
    full = mask >= mask.max() - 1e-6
    # Black laid on in linear light at the mask's strength (0.3 here): about 0.85 of the sRGB value.
    assert got[full].mean() < bare[full].mean() * 0.9, "darkened where the mask is strongest"


def test_an_intensity_above_64_strengthens_the_layer(world):
    """Above 64 (intensity 1.0) there is no cap: the layer's alpha is multiplied past what the
    texture paints, then clipped at opaque. Measured 2026-12-01 against the game's own bakes of 60
    vanilla NPCs: the best-fitting strength tracks INTV/64 up to 128 (88 -> 1.40, 128 -> 2.00;
    capped at 1, the INTV 128 layer is 12.6 levels off, uncapped 1.2)."""
    mask = facegen._load(world['data'], DETAILS04, {})[..., 0]
    bare = facegen.composite_face(world['data'], SK3, [], {}).astype(int)
    half = facegen.composite_face(world['data'], SK3, [(DETAILS04, MOLES_LIGHT, 64)], {}).astype(int)
    full = facegen.composite_face(world['data'], SK3, [(DETAILS04, MOLES_LIGHT, 128)], {}).astype(int)
    partial = (mask > 0.1) & (mask < 0.4)
    assert partial.sum() > 100
    moved_half = np.abs(half - bare)[partial].mean()
    moved_full = np.abs(full - bare)[partial].mean()
    assert moved_full > moved_half * 1.5, (moved_half, moved_full)
    assert np.abs(full - half)[mask == 0].max() <= 1, "untouched outside the mask"


VANILLA_SCALP = r'textures\actors\human\faces\chargen\postblenddetails\scalp\croppedbang_cap_mask.dds'


@tt.requires_assets('SF')
def test_a_layer_only_in_the_unpacked_assets_is_found():
    """A kept human hair's scalp mask (its NAM3) is vanilla, so in a BA2: the bake reads it from
    --assets, as it reads vanilla meshes. Data stops a full furrify run otherwise (2026-11-23)."""
    data = game_data()
    assert not (data / VANILLA_SCALP.replace('\\', '/')).exists(), 'only in the BA2'
    got = facegen._load(data, VANILLA_SCALP, {}, assets=Path(tt.SF_ASSETS))
    assert got.ndim == 3 and got.shape[0] > 0
    face = facegen.composite_face(data, SK3, [(VANILLA_SCALP, NO_COLOR, 63)], {}, assets=Path(tt.SF_ASSETS))
    assert face.shape[-1] == 3


def test_a_layer_only_in_the_archives_is_found():
    """The same scalp mask with no --assets: read from vanilla's BA2, it paints the same face. The
    archive holds it as R8_UNORM, one channel; the unpacked file has a legacy 8-bit red header,
    read as RGB with green and blue 0. A mask paints through its red, which is the same."""
    data = game_data()
    from_archive = facegen._load(data, VANILLA_SCALP, {})
    assert from_archive.ndim == 3 and from_archive.shape[0] > 0
    face = facegen.composite_face(data, SK3, [(VANILLA_SCALP, NO_COLOR, 63)], {})
    if Path(tt.SF_ASSETS).is_dir():
        unpacked = facegen._load(data, VANILLA_SCALP, {}, assets=Path(tt.SF_ASSETS))
        assert np.array_equal(from_archive[..., 0], unpacked[..., 0])
        assert np.array_equal(face, facegen.composite_face(data, SK3, [(VANILLA_SCALP, NO_COLOR, 63)], {},
                                                           assets=Path(tt.SF_ASSETS)))


def test_a_kept_hair_paints_no_follicle_mask():
    """A kept human hair's NAM3 mask is drawn on the human face's UVs: on a furry face it would land
    in the wrong place, so only the race's own parts paint masks (Bad Dog, 2026-11-23)."""
    class P:
        def __init__(self, edid):
            self.editor_id = edid
    ruff, hair, head = P('FSFFox_Male_Ruff02'), P('Human_Male_Hair_Shaggy'), P('FSFCanine_Male_Head')
    assert facegen.mask_painting_parts([head, ruff, hair], {'Human_Male_Hair_Shaggy'}) == [head, ruff]


def test_a_facial_hairs_follicle_mask_is_painted_in_its_colour(world):
    """A facial hair's NAM3 names a mask in the BeardFollicleMask group; the NPC's FHCL names its
    colour in the Modulation group of the same name. The hyena male preset's ruff, in vanilla White.
    (Measured on the CK's bake of the preset, 2026-11-21: painted at the mask's strength, and the
    colour's first byte is the roughness laid on with it.) Stand-in records with vanilla's White:
    which parts carry a NAM3 is FSF's to change."""
    from fsftools.records import KIND_MODULATION, KIND_SIMPLE
    group = _Rec('SimpleGroup_BeardFollicleMask', LNAM=b'Ruff_mask\0', VNAM=b'ruff_mask.dds\0', NNAM=b'')
    colours = _Rec('Modulation_BeardFollicleMask', LNAM=b'White\0', NNAM=bytes.fromhex('c9868c8d'))
    avm = {(KIND_SIMPLE, 'BeardFollicleMask'): group, (KIND_MODULATION, 'BeardFollicleMask'): colours}
    head = _Rec('Head', PNAM=struct.pack('<I', 1))
    ruff = _Rec('Ruff', PNAM=struct.pack('<I', 4), NAM3=b'Ruff_mask\0')
    bare = _Rec('Ruff_NoMask', PNAM=struct.pack('<I', 4))
    npc = _Rec('Npc', FHCL=b'White\0')
    assert facegen.follicle_layers([head, ruff, bare], npc, avm) == [('ruff_mask.dds', bytes.fromhex('c9868c8d'))]
    assert facegen.follicle_layers([_Rec('Ruff_Unknown', PNAM=struct.pack('<I', 4), NAM3=b'Other\0')], npc, avm) == [], \
        "a key with no entry paints nothing"


class _Sub:
    def __init__(self, signature, data):
        self.signature, self.data = signature, data


class _Rec:
    """Just enough of a record for follicle_layers."""
    def __init__(self, editor_id, **subs):
        self.editor_id = editor_id
        self.subs = {k: _Sub(k, v) for k, v in subs.items()}
        self.subrecords = list(self.subs.values())

    def get_subrecord(self, sig):
        return self.subs.get(sig)


def test_a_follicle_mask_with_no_hair_colour_paints_black():
    """An NPC with no HCOL still gets its hair's scalp mask, in black: Bethesda's bake of
    male_as_md1_scan (000FA522) is 0,0,0 under its CroppedBang cap mask (measured 2026-11-22)."""
    from fsftools.records import KIND_MODULATION, KIND_SIMPLE
    group = _Rec('SimpleGroup_HairFollicleMask', LNAM=b'Cap\0', VNAM=b'cap_mask.dds\0', NNAM=b'')
    colours = _Rec('Modulation_HairFollicleMask', LNAM=b'Jet\0', NNAM=bytes.fromhex('c9020203'))
    avm = {(KIND_SIMPLE, 'HairFollicleMask'): group, (KIND_MODULATION, 'HairFollicleMask'): colours}
    hair = _Rec('Hair', PNAM=struct.pack('<I', 3), NAM3=b'Cap\0')
    assert facegen.follicle_layers([hair], _Rec('NoColour'), avm) == [('cap_mask.dds', b'\0\0\0\0')]
    assert facegen.follicle_layers([hair], _Rec('Jet', HCOL=b'Jet\0'), avm) == [
        ('cap_mask.dds', bytes.fromhex('c9020203'))]


def test_a_follicle_colour_with_no_roughness_byte_leaves_roughness():
    """Under the black of a missing hair colour the CK's roughness is the bare face's."""
    rough = np.full((2, 2), 128.0)
    mask = np.ones((2, 2, 3), np.float32)
    assert (facegen.follicle_rough(rough, [(mask, b'\0\0\0\0')]) == 128).all()


def test_a_follicle_mask_lays_its_roughness_on():
    rough = np.full((4, 4), 255.0)
    mask = np.zeros((4, 4, 3), np.float32)
    mask[0, 0], mask[1, 1] = 1.0, 0.5
    got = facegen.follicle_rough(rough, [(mask, bytes.fromhex('c9868c8d'))])
    assert got[0, 0] == pytest.approx(0xc9) and got[1, 1] == pytest.approx((255 + 0xc9) / 2)
    assert got[2, 2] == 255


def test_colour_file_has_the_cks_layout(tmp_path):
    img = np.zeros((1024, 1024, 3), np.uint8)
    path = tmp_path / 'x_Color.dds'
    facegen.write_color_dds(path, img)
    ck = (CK / '00005999_Color.dds').read_bytes()
    mine = path.read_bytes()
    assert len(mine) == len(ck)
    assert mine[:148] == ck[:148]


def decode_png(path, work):
    """A DDS's pixels through texconv, which reads every format the bake writes."""
    from PIL import Image
    from fsftools.texconv import find_texconv
    subprocess.run([find_texconv(), '-nologo', '-y', '-ft', 'png', '-f', 'R8G8B8A8_UNORM',
                    '-o', str(work), str(path)], capture_output=True, text=True)
    return np.asarray(Image.open(Path(work) / (Path(path).stem + '.png')).convert('RGB'), np.float64)


def test_morph_groups_pick_the_regions_maps(world, tmp_path):
    """At bake time this NPC had keys only in Chin and Ears. Those regions and the null area get the
    phenotype's maps; the rest get male_default's. Searching all 1024 region choices finds exactly this."""
    race = world['plugins'].get_record_by_edid('RACE', 'FSFFoxRace')
    fctp = next(s.data.rstrip(b'\0').decode() for s in race.subrecords if s.signature == 'FCTP')
    regions = ['Cheeks', 'Chin', 'Ears', 'Eyes', 'Forehead', 'Jaw', 'Mouth', 'Neck', 'Nose']
    maps = facegen.FaceMaps(world['data'], fctp, regions, tmp_path)
    keys = {'male_fox_md1_Chin': 1.0, 'male_fox_md1_Ears': 1.0, 'Strong': 0.3}
    weights = maps.region_weights('male_fox_md1', 'male_default', keys)
    assert set(weights) == {'male_fox_md1', 'male_default'}, 'body keys are not regions'
    rough = maps.blend('rough', weights)
    ck_rough = decode_png(CK / '00005999_rough.dds', tmp_path)
    assert np.abs(rough[..., 0] - ck_rough[..., 0]).mean() < 0.5
    normal = maps.blend('normal', weights)
    ck_normal = decode_png(CK / '00005999_Normal.dds', tmp_path)
    assert np.abs(normal[..., :2] - ck_normal[..., :2]).mean() < 5.5
    wrong = maps.blend('normal', maps.region_weights('male_fox_md1', 'male_default', {}))
    assert np.abs(normal[..., :2] - ck_normal[..., :2]).mean() < np.abs(wrong[..., :2] - ck_normal[..., :2]).mean() - 2


def test_identical_maps_blend_to_identical_bytes(world, tmp_path):
    """The fox's AO is the same for phenotype and default, so every NPC's AO should be one file."""
    race = world['plugins'].get_record_by_edid('RACE', 'FSFFoxRace')
    fctp = next(s.data.rstrip(b'\0').decode() for s in race.subrecords if s.signature == 'FCTP')
    regions = ['Cheeks', 'Chin', 'Ears', 'Eyes', 'Forehead', 'Jaw', 'Mouth', 'Neck', 'Nose']
    maps = facegen.FaceMaps(world['data'], fctp, regions, tmp_path)
    a = maps.blend('ao', maps.region_weights('male_fox_md1', 'male_default', {'male_fox_md1_Ears': 0.91}))
    b = maps.blend('ao', maps.region_weights('male_fox_md1', 'male_default', {'male_fox_md1_Nose': 0.17}))
    assert np.array_equal(a, b)


def test_a_fractional_key_shares_its_region_with_default(world, tmp_path):
    race = world['plugins'].get_record_by_edid('RACE', 'FSFFoxRace')
    fctp = next(s.data.rstrip(b'\0').decode() for s in race.subrecords if s.signature == 'FCTP')
    regions = ['Cheeks', 'Chin', 'Ears', 'Eyes', 'Forehead', 'Jaw', 'Mouth', 'Neck', 'Nose']
    maps = facegen.FaceMaps(world['data'], fctp, regions, tmp_path)
    half = maps.region_weights('male_fox_md1', 'male_default', {'male_fox_md1_Ears': 0.5})
    full = maps.region_weights('male_fox_md1', 'male_default', {'male_fox_md1_Ears': 1.0})
    none = maps.region_weights('male_fox_md1', 'male_default', {})
    ears = maps.masks['Ears'] > 0.9
    assert ears.any()
    a, b, c = (x['male_fox_md1'][ears].mean() for x in (none, half, full))
    assert a < b < c
    assert abs(b - (a + c) / 2) < 0.02
    total = sum(half.values())
    covered = sum(maps.masks.values()) > 0
    assert np.abs(total[covered] - 1).max() < 1e-4


def mesh_paths(nif_bytes):
    return [m.group(0).decode() for m in re.finditer(rb'[0-9a-f]{20}\\[0-9a-f]{20}', nif_bytes)]


def part_named(world, edid):
    hdpt = world['plugins'].get_record_by_edid('HDPT', edid)
    assert hdpt is not None, edid
    return hdpt


def shape_names(nif_bytes):
    """Shape names in the order the CK wrote them, from the block list."""
    return facegen.read_nif(nif_bytes).shape_names()


def without_shape_flag(data):
    """The nif with the one bit the CK sets on some shapes and not others cleared."""
    out = bytearray(data)
    nif = facegen.read_nif(data)
    o = data.index(nif.blocks[0][1])
    for kind, block in nif.blocks:
        if kind == 'BSGeometry':
            at = o + facegen._geometry_fields(block)['flags']
            out[at:at + 4] = struct.pack('<I', struct.unpack_from('<I', data, at)[0] & ~0x00080000)
        o += len(block)
    return bytes(out)


def mesh_sections(data):
    return facegen.split_mesh(data)


def test_unmorphed_part_stays_close_to_the_ck(world):
    """An eye has no morphs, but the CK still nudges its vertices a little."""
    source = facegen.load_part_source(world['data'], part_named(world, 'FSFCanine_Male_RightEye'), world['plugins'])
    baked = facegen.bake_mesh(source, {'male_fox_md1_Ears': 1.0})
    ck = (CK / 'eye_M01.mesh').read_bytes()
    mine, theirs = mesh_sections(baked.data), mesh_sections(ck)
    assert len(baked.data) == len(ck)
    for section in ('head', 'uv', 'weights', 'tail'):
        assert mine[section] == theirs[section], section
    assert np.abs(np.frombuffer(mine['pos'], '<i2').astype(int) - np.frombuffer(theirs['pos'], '<i2').astype(int)).max() <= 10
    for section in ('normals', 'tangents'):
        assert not (np.frombuffer(mine[section], '<u4') >> 30).any(), 'w cleared, as the CK does'
    assert baked.name.replace('\\', '') == __import__('hashlib').sha1(baked.data).hexdigest()



def hair_cloth(nif, edid):
    """The BSClothExtraData blocks among a FaceGen shape's extra data."""
    for kind, block in nif.blocks:
        if kind == 'BSGeometry' and nif.strings[struct.unpack_from('<I', block)[0]] == edid:
            return [nif.blocks[r] for r in facegen._geometry_fields(block)['extras']
                    if nif.blocks[r][0] == 'BSClothExtraData']
    raise AssertionError(f'no shape {edid}')


def test_a_cloth_hairs_cloth_goes_on_its_facegen_shape(world):
    """The CK copies a cloth hair's BSClothExtraData, which hangs off the hair nif's root, onto the
    hair's FaceGen shape unchanged. Without it the game draws the Choppy Bob, whose ends are skinned
    to cloth bones alone, not at all (Sarah, Julia Yang, 12-24)."""
    edid = 'Human_Female_Hair_Choppy_Bob'
    source = facegen.load_part_source(world['data'], part_named(world, edid), world['plugins'])
    ours = facegen.read_nif(facegen.build_nif([(edid, source, facegen.bake_mesh(source, {}))]))
    ck = facegen.read_nif((CK / 'fsftest' / 'Meshes' / 'Actors' / 'Character' / 'FaceGenData' / 'FaceGeom'
                           / 'FSFTest.esm' / '00000809.NIF').read_bytes())
    want = hair_cloth(ck, edid)
    assert len(want) == 1
    assert hair_cloth(ours, edid) == want


def test_a_part_without_cloth_gets_no_cloth_block(world):
    source = facegen.load_part_source(world['data'], part_named(world, 'FSFCanine_Male_RightEye'), world['plugins'])
    nif = facegen.read_nif(facegen.build_nif([('FSFCanine_Male_RightEye', source, facegen.bake_mesh(source, {}))]))
    assert 'BSClothExtraData' not in nif.types and hair_cloth(nif, 'FSFCanine_Male_RightEye') == []


def test_a_morph_that_does_not_fit_its_mesh_names_the_part(world, tmp_path):
    """A part whose chargen morph.dat was made for another mesh stops the bake with a message naming
    the part, the morph and the nif, not an IndexError from deep in the bake. Here the male head's
    morph folder (in the run's output, which wins) holds the female head's morph."""
    male, female = part_named(world, 'FSFCanine_Male_Head'), part_named(world, 'FSFCanine_Female_Head')

    def tcmp(hdpt):
        mrph = world['plugins'].resolve_reference(hdpt, 'MNAM')
        return records.text(mrph.get_subrecord('TCMP'))

    wrong = facegen.find_asset(Path(tcmp(female)) / 'morph.dat', world['data'], None)
    here = tmp_path / tcmp(male).replace('\\', '/') / 'morph.dat'
    here.parent.mkdir(parents=True)
    here.write_bytes(wrong.read_bytes())
    with pytest.raises(ValueError) as e:
        facegen.load_part_source(world['data'], male, world['plugins'], first=tmp_path)
    message = str(e.value)
    assert 'FSFCanine_Male_Head' in message and tcmp(male) in message, message
    assert records.text(male.get_subrecord('MODL')) in message, message

def run_cli(out_dir, *only):
    plugin = out_dir / 'mod' / 'test.esm'          # the FaceGen goes beside it
    cmd = [sys.executable, str(ROOT / 'sf_furrify.py'), '--data', str(game_data()), '--plugin', 'FSF.esm', '--out', str(plugin),
           '--scheme', str(SCHEME), '--builtin', str(BUILTIN),
           '--races', str(RACES), '--facegen']
    for n in only:
        cmd += ['--only', n]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)


@pytest.fixture(scope='module')
def baked_run():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        run = run_cli(out, 'Companion_SamCoe', 'FC_Neon_GenericCustomerM01', 'FC_Neon_GenericCustomerM02',
                      'Companion_SarahMorgan')
        assert run.returncode == 0, run.stdout + run.stderr
        yield out / 'mod', run.stdout


def geom_dir(mod):
    return mod / 'Meshes' / 'Actors' / 'Character' / 'FaceGenData' / 'FaceGeom' / 'Starfield.esm'


def tex_dir(mod):
    return mod / 'Textures' / 'Actors' / 'Character' / 'FaceCustomization' / 'Starfield.esm'


def test_cli_writes_the_cks_file_set(baked_run):
    mod, _ = baked_run
    for name in ('00005999', '00003A09', '00003A0A'):
        assert (geom_dir(mod) / f'{name}.NIF').exists(), name
        for suffix, ck_name in (('Color', '_Color'), ('Normal', '_Normal'), ('ao', '_ao'), ('rough', '_rough')):
            path = tex_dir(mod) / f'{name}_{suffix}.dds'
            assert path.stat().st_size == (CK / f'00005999{ck_name}.dds').stat().st_size, path.name
            assert path.read_bytes()[:128] == (CK / f'00005999{ck_name}.dds').read_bytes()[:128], path.name


def test_cli_meshes_exist_and_differ_only_where_morphed(baked_run):
    mod, _ = baked_run
    paths = {}
    for name in ('00005999', '00003A09'):
        nif = (geom_dir(mod) / f'{name}.NIF').read_bytes()
        paths[name] = dict(zip(shape_names(nif), mesh_paths(nif)))
        for mesh in paths[name].values():
            assert (mod / 'Geometries' / (mesh + '.mesh')).exists(), mesh
    a, b = paths['00005999'], paths['00003A09']
    assert a['FSFCanine_Male_Head'] != b['FSFCanine_Male_Head'], 'different morph values'
    assert a['FSFCanine_Male_RightEye'] == b['FSFCanine_Male_RightEye'], 'eyes have no morphs'


def test_cli_says_when_it_cannot_bake_an_npc(baked_run):
    """Sarah is female; until the race's face tones list her phenotype, a bake would be black."""
    mod, log = baked_run
    baked = (geom_dir(mod) / '00005983.NIF').exists()
    assert baked or ('Companion_SarahMorgan' in log and 'FSFFoxFaceSkinTones' in log), log

def test_shared_maps_leave_links_for_the_mod_manager(tmp_path, monkeypatch):
    """NTFS allows 1024 names per file, and a hardlink deploy adds one per staged name, so a group sharing one
    file must stay at half that or less."""
    monkeypatch.setattr(facegen, 'LINKS_PER_FILE', 3)
    cache = {}
    for i in range(10):
        facegen._link_or_write(cache, tmp_path / f'{i:08X}_ao.dds', lambda p: Path(p).write_bytes(b'same'))
    files = sorted(tmp_path.glob('*_ao.dds'))
    assert len(files) == 10
    assert all(f.read_bytes() == b'same' for f in files)
    assert max(f.stat().st_nlink for f in files) == 3
    assert not list(tmp_path.glob('*.tmp'))


def test_link_cap_leaves_room_for_a_deploy():
    assert facegen.LINKS_PER_FILE * 2 <= 1024


def test_normals_of_npcs_sharing_a_local_id_stay_apart(tmp_path):
    """Two NPCs from different plugins can share a local ID (two light plugins both start at
    0x800), so their maps share a file name in different plugin folders. The scratch PNGs were
    named after the file, so in one texconv batch the second overwrote the first."""
    from PIL import Image
    from fsftools.texconv import find_texconv
    a = np.zeros((64, 64, 3), np.float32) + (255, 128, 0)
    b = np.zeros((64, 64, 3), np.float32) + (0, 128, 255)
    dests = [tmp_path / 'A.esm' / '00000800_Normal.dds', tmp_path / 'B.esm' / '00000800_Normal.dds']
    for d in dests:
        d.parent.mkdir()
    work = tmp_path / 'work'
    work.mkdir()
    facegen.write_normals([(dests[0], a), (dests[1], b)], work)
    reds = []
    for d in dests:
        subprocess.run([find_texconv(), '-nologo', '-y', '-ft', 'png', '-f', 'R8G8B8A8_UNORM',
                        '-o', str(tmp_path), str(d)], check=True, capture_output=True)
        reds.append(np.asarray(Image.open(tmp_path / '00000800_Normal.png'))[..., 0].mean())
    assert reds[0] > reds[1] + 100, reds
