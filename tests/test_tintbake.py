"""The tests of sf_tintbake, moved here from PyNifly's pynifly_tests.py with the script.
Each test keeps its PyNifly name and style (assert TT.is_*)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fsftools  # noqa: F401,E402 -- puts pyn and esplib on the path
from pyn.pynifly import NifFile  # noqa: E402,F401

import tt as TT  # noqa: E402

FIXTURES = str(ROOT / 'tests' / 'fixtures' / 'pynifly')
OUT = str(ROOT / 'tests' / 'out')
os.makedirs(OUT, exist_ok=True)
from script_helpers import _unweighted_crowd_head  # noqa: E402


def _tintbake():
    """Every name in fsftools/tintbake's modules, as one namespace (B.name), for reading. A test
    that stands in for a function patches the module that uses it."""
    from types import SimpleNamespace
    from fsftools.tint import srgb_to_linear
    from fsftools.tintbake import bake, files, options, recipe, variants
    names = {'srgb_to_linear': srgb_to_linear}
    for m in (recipe, options, variants, files, bake):
        names.update({k: v for k, v in vars(m).items() if not k.startswith('__')})
    return SimpleNamespace(**names)


def TEST_SF_TINTBAKE_UNWEIGHTED():
    """sf_tintbake warns, before baking, about a head whose mesh or _faceBones companion's mesh
    has vertices with no skin weight: every variant would inherit them."""
    import tempfile
    B = _tintbake()
    with tempfile.TemporaryDirectory() as d:
        rel = _unweighted_crowd_head(d)
        said = []
        B.check_head_weights(B.Recipe(data=[d]), [os.path.join(d, 'meshes', *rel.split('/'))], said.append)
        assert TT.is_eq(len(said), 2, f"the head and its companion: {said}")
        assert TT.is_true(all('2 of 5' in s for s in said), f"says how many: {said}")
        assert TT.is_true(any('faceBones' in s for s in said), f"names the companion: {said}")


def TEST_SF_TINTBAKE_COMPOSITE():
    """sf_tintbake lays tint layers over a skin tone the way the chargen face does, in linear space.

    A full-colour layer goes on by its own alpha. A mask blends one colour in by mask x intensity
    x the colour's alpha. A layer at another resolution is resized to the skin tone's."""
    import numpy as np
    B = _tintbake()
    base = np.full((4, 4, 3), 128 / 255, np.float32)     # a level a texture holds
    color = np.zeros((4, 4, 4), np.float32)
    color[..., 0] = 1.0                    # red ...
    color[0, :, 3] = 1.0                   # ... opaque on the top row
    color[1, :, 3] = 0.25                  # ... a quarter on the next
    out = B.composite(base, [(color, None, 1.0)])
    assert TT.is_eq(tuple(np.round(out[0, 0], 4)), (1.0, 0.0, 0.0), "opaque colour replaces")
    assert TT.is_eq(tuple(np.round(out[1, 0], 4)), (0.674, 0.439, 0.439), "alpha blends in linear")
    assert TT.is_eq(tuple(np.round(out[3, 0], 4)), (0.502, 0.502, 0.502), "zero alpha lets the tone through")

    mask = np.zeros((2, 2, 1), np.float32)     # half-size: resized to the tone's 4x4
    mask[...] = 1.0
    out = B.composite(base, [(mask, (0.0, 0.0, 1.0, 0.5), 1.0)])
    assert TT.is_eq(out.shape, (4, 4, 3), "a smaller layer is resized")
    assert TT.is_eq(tuple(np.round(out[2, 2], 4)), (0.3622, 0.3622, 0.8024),
                    "a mask blends its colour by the colour's alpha, in linear")
    out = B.composite(base, [(color, None, 1.0), (mask, (0.0, 0.0, 1.0, 1.0), 1.0)])
    assert TT.is_eq(tuple(np.round(out[0, 0], 4)), (0.0, 0.0, 1.0), "later layers paint over earlier ones")


def TEST_SF_TINTBAKE_BODY_TYPES():
    """sf_tintbake treats a head's body types as one head.

    Vanilla ships every crowd head three times: <head>.nif (average), <head>_thin.nif and
    <head>_overweight.nif, each with a _facebones companion. PyNifly writes one nif per '_' shape
    key, so Bad Dog's export gives _Thin, _average and _Overweight; _average, or no suffix, is the
    average. A variant is baked once -- one texture, one material -- and written out as a nif per
    body type, named the vanilla way, each pointing at that material."""
    import shutil
    import tempfile
    B = _tintbake()
    heads = [r"x\crowdf_fox_md1_average.nif", r"x\crowdf_fox_md1_Thin.nif",
             r"x\crowdf_fox_md1_Overweight.nif", r"x\Crowd_Head_Fox_md1.nif", r"x\Other_thin.nif"]
    assert TT.is_eq(B.group_heads(heads), {
        'crowdf_fox_md1': {'': heads[0], '_thin': heads[1], '_overweight': heads[2]},
        'Crowd_Head_Fox_md1': {'': heads[3]},
        'Other': {'_thin': heads[4]}}, "grouped by name without the body suffix")

    opts = B.Options(tones=[('f0', 'h0')], slots={}, derm=[[('x', 'd0_derm_color.dds')]],
                     eyes=[('Blue', 'blue.dds')], stack=['Dermaesthetic'])
    r = B.Recipe(layers=[B.Layer(slot='Dermaesthetic', code='d')])
    space = B.variant_space(r, opts, heads[:3])
    assert TT.is_eq([v.name for v in space], ['crowdf_fox_md1_sk0_d1e1'],
                    "one variant for the three body types, named without a body suffix")
    assert TT.is_eq(space[0].bodies, {'': heads[0], '_thin': heads[1], '_overweight': heads[2]},
                    "the variant carries every body type's nif")

    src = os.path.join(FIXTURES, 'crowd_head_af_md1.nif')
    new = r"Materials\Actors\FSFFox\Crowd\Variants\V1.mat"
    with tempfile.TemporaryDirectory() as d:
        bodies = {}
        for body, fn in (('', 'H_average'), ('_thin', 'H_Thin'), ('_overweight', 'H_Overweight')):
            bodies[body] = os.path.join(d, 'in', fn + '.nif')
            os.makedirs(os.path.dirname(bodies[body]), exist_ok=True)
            shutil.copyfile(src, bodies[body])
        shutil.copyfile(src, os.path.join(d, 'in', 'H_Thin_faceBones.nif'))
        written = B.write_body_nifs(bodies, os.path.join(d, 'out'), r"Actors\Fox\Variants", 'V1', new)
        assert TT.is_eq(written, {'average': r"Actors\Fox\Variants\V1.nif",
                                  'thin': r"Actors\Fox\Variants\V1_thin.nif",
                                  'overweight': r"Actors\Fox\Variants\V1_overweight.nif"},
                        "a nif per body type, named the vanilla way, by body type")
        for rel in list(written.values()) + [r"Actors\Fox\Variants\V1_thin_facebones.nif"]:
            path = os.path.join(d, 'out', 'Meshes', *rel.split('\\'))
            assert TT.is_eq(B.nif_material(path), new, f"{rel} points at the variant's material")
        assert TT.is_true(not os.path.exists(os.path.join(d, 'out', 'Meshes', 'Actors', 'Fox',
                                                          'Variants', 'V1_facebones.nif')),
                          "no companion where the source had none")


def TEST_SF_TINTBAKE_BEARDS():
    """sf_tintbake's beards: each variant gets one of its head's fitted beards, or none.

    A crowd head's jaw and chin are baked into its mesh (no chargen morphs on a crowd actor), so
    a beard is exported per head and body type, into the heads folder's Beards\\ beside them:
    <head>_<beard>[_thin|_overweight].nif. How many variants have one is the race's choice:
    `chance`, 1 always and 0 never, in between a stable pick by name. The beard is a
    record-level choice -- its colour comes from its addon's AVM group, not the face texture --
    so a variant's texture, material and nif are named by its beard-less base."""
    import tempfile
    B = _tintbake()
    opts = B.Options(tones=[('f0', 'h0')], slots={}, derm=[[('x', 'd0_derm_color.dds')]],
                     eyes=[('Blue', 'blue.dds')], stack=['Dermaesthetic'])

    def recipe(**beards):
        return B.Recipe(layers=[B.Layer(slot='Dermaesthetic', code='d')],
                        beards=B.BeardSpec(**{'code': 'b', 'chance': 1.0, 'folder': 'Beards', **beards}))

    with tempfile.TemporaryDirectory() as d:
        heads = []
        for name in ('Fox_md1', 'Fox_md1_thin', 'Fox_md10'):
            heads.append(os.path.join(d, name + '.nif'))
            open(heads[-1], 'wb').close()
        os.makedirs(os.path.join(d, 'Beards'))
        for name in ('Fox_md1_Ruff01', 'Fox_md1_Ruff01_thin', 'Fox_md1_Ruff01_faceBones',
                     'Fox_md10_Ruff02'):
            open(os.path.join(d, 'Beards', name + '.nif'), 'wb').close()

        found = B.find_beards(d, recipe().beards, ['Fox_md1', 'Fox_md10'])
        assert TT.is_eq({h: {b: sorted(bodies) for b, bodies in bs.items()} for h, bs in found.items()},
                        {'Fox_md1': {'Ruff01': ['', '_thin']}, 'Fox_md10': {'Ruff02': ['']}},
                        "paired by the longest head name; companions skipped; body types split off")

        space = B.variant_space(recipe(), opts, heads, found)
        names = sorted(v.name for v in space)
        assert TT.is_eq(names, ['Fox_md10_sk0_d1e1bRuff02', 'Fox_md1_sk0_d1e1bRuff01'],
                        "chance 1: one variant per base, every one with its head's beard")
        v = next(v for v in space if v.name == 'Fox_md1_sk0_d1e1bRuff01')
        assert TT.is_eq((v.base, v.beard), ('Fox_md1_sk0_d1e1', 'Ruff01'),
                        "the beard-less base names the texture, material and nifs")
        assert TT.is_eq(sorted(v.beard_nifs), ['', '_thin'], "the beard's nif per body type")

        never = B.variant_space(recipe(chance=0), opts, heads, found)
        assert TT.is_eq(sorted(v.name for v in never),
                        ['Fox_md10_sk0_d1e1b0', 'Fox_md1_sk0_d1e1b0'], "chance 0: no beards")
        none = never[0]
        assert TT.is_eq((none.base[-8:], none.beard, none.beard_nifs),
                        ('sk0_d1e1', None, {}), "no beard")

        many = B.Options(tones=[('f0', 'h0')], slots={}, derm=[[('x', 'd0_derm_color.dds')]],
                         eyes=[(f'E{i}', f'e{i}.dds') for i in range(40)], stack=['Dermaesthetic'])
        half = B.variant_space(recipe(chance=0.5), many, heads, found)
        bearded = [v for v in half if v.beard]
        assert TT.is_eq(len(half), 80, "still one variant per base")
        assert TT.is_true(20 <= len(bearded) <= 60, f"chance 0.5: a mix ({len(bearded)} of 80)")
        assert TT.is_eq([v.name for v in B.variant_space(recipe(chance=0.5), many, heads, found)],
                        [v.name for v in half], "the same pick every run")

        os.makedirs(os.path.join(d, 'bare'))
        bare = os.path.join(d, 'bare', 'Fox_md2.nif')
        open(bare, 'wb').close()
        said = []
        mixed = B.variant_space(recipe(), opts, heads + [bare], found, log=said.append)
        assert TT.is_true(mixed and all(v.beard for v in mixed),
                          "chance 1: a head with no beard is left out, the rest baked")
        assert TT.is_true(not any('Fox_md2' in v.name for v in mixed), "Fox_md2 left out")
        assert TT.is_true(any('Fox_md2' in s for s in said), f"and a warning names it: {said}")
        try:
            B.variant_space(recipe(), opts, [bare], found, log=said.append)
            raise AssertionError("no head with a beard at all should be refused")
        except B.RecipeError as e:
            assert TT.is_true('beard' in str(e), f"says why: {e}")
        assert TT.is_true(all(v.beard is None
                              for v in B.variant_space(recipe(chance=0.99), opts, [bare], found)),
                          "under 1, a head with no beards just goes without")
        for bad in (-0.1, 1.5, 'lots'):
            try:
                B.check_beards(B.BeardSpec(chance=bad))
                raise AssertionError(f"chance {bad!r} should be refused")
            except B.RecipeError:
                pass

        no_beards = B.Recipe(layers=[B.Layer(slot='Dermaesthetic', code='d')])
        assert TT.is_eq(B.variant_space(no_beards, opts, heads[:2])[0].name, 'Fox_md1_sk0_d1e1',
                        "no [beards]: no beard dimension, names as before")

        os.remove(os.path.join(d, 'Beards', 'Fox_md1_Ruff01_thin.nif'))
        try:
            B.variant_space(recipe(), opts, heads, B.find_beards(d, recipe().beards,
                                                                 ['Fox_md1', 'Fox_md10']))
            raise AssertionError("a beard missing a body type its head has should be refused")
        except B.RecipeError as e:
            assert TT.is_true('thin' in str(e) and 'Ruff01' in str(e), f"says which: {e}")

        open(os.path.join(d, 'Beards', 'Wolf_md1_Ruff01.nif'), 'wb').close()
        try:
            B.find_beards(d, recipe().beards, ['Fox_md1', 'Fox_md10'])
            raise AssertionError("a beard for no known head should be refused")
        except B.RecipeError as e:
            assert TT.is_true('Wolf_md1_Ruff01' in str(e), f"names the file: {e}")


def TEST_SF_TINTBAKE_TEETH():
    """sf_tintbake's teeth: a part painted "teeth" takes an option from the race's
    TeethCustomization group, a dimension like the eyes, named _t<n>.

    The mouth used to be one fixed texture named in [parts]; the fox offers Teeth_Clean and
    Teeth_Dirty. With no part painted "teeth" there's no teeth dimension and names don't change."""
    B = _tintbake()
    opts = B.Options(tones=[('f0', 'h0')], slots={}, derm=[[('x', 'd0_derm_color.dds')]],
                     eyes=[('Blue', 'blue.dds'), ('Green', 'green.dds')], stack=['Dermaesthetic'],
                     teeth=[('Teeth_Clean', 'clean.dds'), ('Teeth_Dirty', 'dirty.dds')])
    r = B.Recipe(layers=[B.Layer(slot='Dermaesthetic', code='d')],
                 parts={'Head': 'face', 'Mouth': 'teeth', 'Tongue': 'teeth'})
    space = B.variant_space(r, opts, [r"x\Crowd_Fox_md1.nif"])
    assert TT.is_eq(sorted(v.name for v in space),
                    ['Crowd_Fox_md1_sk0_d1e1t1', 'Crowd_Fox_md1_sk0_d1e1t2',
                     'Crowd_Fox_md1_sk0_d1e2t1', 'Crowd_Fox_md1_sk0_d1e2t2'],
                    "eyes x teeth, teeth after the eyes")
    v = next(v for v in space if v.name.endswith('e2t2'))
    assert TT.is_eq(v.teeth, 'dirty.dds', "the variant carries its teeth texture")

    r.teeth.weights = {'teeth_dirty': 0}
    assert TT.is_eq(sorted(v.name for v in B.variant_space(r, opts, [r"x\Crowd_Fox_md1.nif"])),
                    ['Crowd_Fox_md1_sk0_d1e1t1', 'Crowd_Fox_md1_sk0_d1e2t1'],
                    "weight 0 by label, case-insensitive: never used; numbers keep their places")

    r.teeth.weights = {'Teeth_Clean': 0, 'Teeth_Dirty': 0}
    try:
        B.variant_space(r, opts, [r"x\Crowd_Fox_md1.nif"])
        raise AssertionError("a teeth part with no teeth options should be refused")
    except B.RecipeError:
        pass

    r.parts = {'Head': 'face', 'Mouth': 'mouth.dds'}
    names = sorted(v.name for v in B.variant_space(r, opts, [r"x\Crowd_Fox_md1.nif"]))
    assert TT.is_eq(names, ['Crowd_Fox_md1_sk0_d1e1', 'Crowd_Fox_md1_sk0_d1e2'],
                    "no part painted 'teeth': no teeth dimension, names as before")


def TEST_SF_TINTBAKE_MASK_COLORS():
    """A mask layer's colours: a list of #rrggbb, a Modulation group named by TNAM or EDID, or --
    `colors` left out -- the game's rule, the Modulation group with the slot's name.

    A group name used to be split into one-letter "colours" and the bake died with "not a
    colour: l" after the variants had been listed."""
    B = _tintbake()
    # Modulation NNAM is x, B, G, R, already linear; vanilla's Pink is 00 59 4E A6.
    pink = B.nnam_color(bytes([0, 89, 78, 166]))
    assert TT.is_equiv([float(x) for x in B.srgb_to_linear(pink[:3])],(166 / 255, 78 / 255, 89 / 255),
                       "NNAM read as linear R, G, B (bytes 3, 2, 1)", e=1e-4)
    assert TT.is_eq(pink[3], 1.0, "byte 0 is not alpha")

    group = [('Black', (0.1, 0.1, 0.1, 1.0)), ('Brown', (0.4, 0.2, 0.1, 1.0)),
             ('Tan', (0.7, 0.5, 0.3, 1.0))]
    colors = {'ComplexionMask1': group, 'Modulation_ComplexionMask1': group}
    opts = B.Options(tones=[('f0', 'h0')], slots={'ComplexionMask1': [('Spots', 'spots_mask.dds')]},
                     derm=[[('x', 'd0_derm_color.dds')]], eyes=[('Blue', 'blue.dds')],
                     stack=['Dermaesthetic', 'ComplexionMask1'], teeth=[], colors=colors)
    heads = [r"x\Crowd_Fox_md1.nif"]
    r = B.Recipe(layers=[B.Layer(code='c', files=['spots_mask.dds'], colors=['#402010', '#000000'])],
                 parts={'Head': 'face'})
    names = sorted(v.name for v in B.variant_space(r, opts, heads))
    assert TT.is_eq(names, ['Crowd_Fox_md1_sk0_c1ae1', 'Crowd_Fox_md1_sk0_c1be1'],
                    "a list of colours: one option per colour")

    three = ['Crowd_Fox_md1_sk0_c1ae1', 'Crowd_Fox_md1_sk0_c1be1', 'Crowd_Fox_md1_sk0_c1ce1']
    for name in ('Modulation_ComplexionMask1', 'ComplexionMask1'):
        r.layers[0].colors = name
        space = B.variant_space(r, opts, heads)
        assert TT.is_eq(sorted(v.name for v in space), three, f"group {name!r}: its colours")
    tan = next(v for v in space if v.name.endswith('c1ce1'))
    assert TT.is_eq(tan.layers[0][2], group[2][1], "the variant carries the group's colour")

    r.layers = [B.Layer(code='c', slot='ComplexionMask1')]
    assert TT.is_eq(sorted(v.name for v in B.variant_space(r, opts, heads)), three,
                    "no `colors`: the slot's own Modulation group")

    r.layers = [B.Layer(code='c', files=['spots_mask.dds'])]
    try:
        B.variant_space(r, opts, heads)
        raise AssertionError("a mask with no colours and no slot should be refused")
    except B.RecipeError as e:
        assert TT.is_true('colors' in str(e), f"says why: {e}")

    for bad in ("Modulation_Nothing", "modulation_complexionmask1", ['#402010', 'brownish'], []):
        r.layers[0].colors = bad
        try:
            B.variant_space(r, opts, heads)
            raise AssertionError(f"colors = {bad!r} should be refused")
        except B.RecipeError as e:
            assert TT.is_true('colors' in str(e) and 'layer c' in str(e), f"says where: {e}")

    many = [(f"C{i}", (0.0, 0.0, 0.0, 1.0)) for i in range(29)]   # vanilla ComplexionMask2 has 29
    opts.colors['Many'] = many
    r.layers[0].colors = 'Many'
    codes = sorted(v.name.split('_')[-1] for v in B.variant_space(r, opts, heads))
    assert TT.is_eq(len(set(codes)), 29, "more colours than letters still name apart")
    assert TT.is_true('c1aae1' in codes, f"the 27th is 'aa': {codes[:4]}...")


def TEST_SF_TINTBAKE_RECIPE_KEYS():
    """sf_tintbake refuses a recipe table or key it doesn't know, naming the likely one.

    Unknown names were ignored: a recipe with [beard] for [beards] baked with no beards, and
    nothing said why."""
    import tempfile
    B = _tintbake()
    head = '''race = "R"\nphenotype = "male_fox_md1"\ndata = ["."]\nheads = "h"\nuvmap = "u.npz"
parts = { "Head" = "face" }\n'''

    def load(text):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'r.toml')
            with open(p, 'w', encoding='utf-8') as f:
                f.write(head + text)
            return B.load_recipe(p)

    r = load('[eyes]\ncode = "e"\nweights = { Dead = 0 }\n[[layers]]\nslot = "S"\ncode = "d"\n'
             'optional = true\n[beards]\nchance = 0.4\ncolors = "C"\n[tail]\nslot = 15\n')
    assert TT.is_eq(r.beards.chance, 0.4, "a recipe using only known names loads")

    for text, bad, hint in (('[beard]\nchance = 1\n', 'beard', 'beards'),
                            ('[eyes]\nexlcude = ["Dead"]\n', 'exlcude', None),
                            ('[[layers]]\nslot = "S"\ncode = "d"\noptinal = true\n', 'optinal', 'optional'),
                            ('limt = 40\n', 'limt', 'limit')):
        try:
            load(text)
            raise AssertionError(f"{bad!r} should be refused")
        except B.RecipeError as e:
            assert TT.is_true(bad in str(e), f"names {bad!r}: {e}")
            if hint:
                assert TT.is_true(hint in str(e), f"suggests {hint!r}: {e}")


def TEST_SF_TINTBAKE_OUT_FOLDER():
    """sf_tintbake writes to --out, or the game's Data folder (the recipe's first `data`) without it.

    A folder in the recipe meant every bake went wherever the recipe last said."""
    import tempfile
    B = _tintbake()
    head = '''race = "R"\nphenotype = "male_fox_md1"\nheads = "h"\nuvmap = "u.npz"
data = ["C:/Game/Data", "C:/Assets"]\nparts = { "Head" = "face" }\n'''

    def load(text='', **kw):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'r.toml')
            with open(p, 'w', encoding='utf-8') as f:
                f.write(head + text)
            return B.load_recipe(p, **kw)

    assert TT.is_eq(load().out, 'C:/Game/Data', "no --out: the game's Data folder")
    assert TT.is_eq(load(out=r'C:\Mods\Test').out, r'C:\Mods\Test', "--out wins")
    assert TT.is_eq(load(out='rel').out, os.path.abspath('rel'),
                    "a relative --out is from where you ran it")
    try:
        load('out = "C:/Mods/Test"\n')
        raise AssertionError("`out` in a recipe should be refused")
    except B.RecipeError as e:
        assert TT.is_true('--out' in str(e), f"says what replaced it: {e}")


def _layered_material(albedo, mask=None, layer0=True):
    """A .mat document shaped like a body material: layer 0 -> material -> texture set, whose
    slot 0 is the albedo; and a blender whose slot-0 texture is a mask. layer0=False leaves out
    the root's link to layer 0."""
    root = [{'Type': 'BSMaterial::LayerID', 'Index': 0, 'Data': {'ID': 'res:L0:0:0'}}] if layer0 else []
    objs = [{'Parent': 'Base.mat', 'Components': root + [
                {'Type': 'BSMaterial::BlenderID', 'Index': 0, 'Data': {'ID': 'res:B0:0:0'}}]},
            {'ID': 'res:L0:0:0', 'Components': [
                {'Type': 'BSMaterial::MaterialID', 'Index': 0, 'Data': {'ID': 'res:M0:0:0'}}]},
            {'ID': 'res:M0:0:0', 'Components': [
                {'Type': 'BSMaterial::TextureSetID', 'Index': 0, 'Data': {'ID': 'res:T0:0:0'}}]},
            {'ID': 'res:T0:0:0', 'Components': [
                {'Type': 'BSMaterial::MRTextureFile', 'Index': 0, 'Data': {'FileName': albedo}},
                {'Type': 'BSMaterial::MRTextureFile', 'Index': 1, 'Data': {'FileName': 'N.dds'}}]}]
    if mask:
        objs.append({'ID': 'res:B0:0:0', 'Components': [
            {'Type': 'BSMaterial::MRTextureFile', 'Index': 0, 'Data': {'FileName': mask}}]})
    return {'Objects': objs}


def _standing_in(module, stand_ins):
    """Replace names in a module for the length of a with-block."""
    import contextlib

    @contextlib.contextmanager
    def patched():
        saved = {k: getattr(module, k) for k in stand_ins}
        for k, f in stand_ins.items():
            setattr(module, k, f)
        try:
            yield
        finally:
            for k, f in saved.items():
                setattr(module, k, f)
    return patched()


def TEST_SF_TINTBAKE_TAILS_ARE_PER_RACE():
    """Two races sharing a tail bake it to different files. The wolf wears the fox's brush tail,
    and its bake wrote CanineMaleTailBrush_sk0-7 over the fox's own: most fox crowd NPCs lost
    their tail colours (Bad Dog, 2026-11-30). The race is in every baked tail's name."""
    import tempfile
    from fsftools.tintbake import bake as bake_module
    B = _tintbake()
    written = {}
    stand_ins = {
        'write_material': lambda out, mat_game, doc: written.setdefault(mat_game.lower(), doc),
        'derive_material': lambda doc, mat_game, texture, old=None: (mat_game, texture),
        'retarget_nif': lambda nif, dst, old, new: None,
    }
    with _standing_in(bake_module, stand_ins), tempfile.TemporaryDirectory() as d:
        tail = B.RaceTail('Tail_AA', r'Actors\FSFCanine\Mesh\TAIL\CanineMaleTailBrush.nif', [])
        src = B.TailSource('src.nif', r'Materials\Actors\FSFCanine\Tail\BrushMaleTail.mat', {},
                           'Data\\Textures\\Fox.dds', [rf'Textures\T_sk{t}.dds' for t in range(3)])
        fox = B.bake_tails(B.Recipe(race='FSFFoxRace', out=d), tail, [0, 1, 2], lambda *a: None, src)
        wolf = B.bake_tails(B.Recipe(race='FSFWolfRace', out=d), tail, [0, 1], lambda *a: None, src)
    assert TT.is_true(not {v.lower() for v in fox.values()} & {v.lower() for v in wolf.values()},
                      f"no tail nif is both races': {fox} {wolf}")
    assert TT.is_eq(wolf[0], r'Actors\FSFCanine\Mesh\TAIL\Variants\CanineMaleTailBrush_FSFWolfRace_sk0.nif',
                    "the race in the nif's name")
    mats = sorted(written)
    assert TT.is_eq(len(mats), 5, f"five materials, none shared: {mats}")
    assert TT.is_true(all(('fsffoxrace' in m) != ('fsfwolfrace' in m) for m in mats),
                      f"each material names its race: {mats}")


def TEST_SF_TINTBAKE_DRY_RUN_CHECKS():
    """--dry-run finds every problem the bake would stop on, before anything is written.

    The dry run used to stop after listing the variants, so a missing uv map and a bad tail
    material only showed up once a real bake started (Bad Dog, 2026-11-30, the wolf crowd
    heads). Here the pieces before the dry run are stood in for, so
    the test sees exactly what the dry run checks."""
    import tempfile
    import numpy as np
    import uv_transfer
    from fsftools.tintbake import bake as bake_module
    B = _tintbake()
    variant = B.Variant(name='V1', base='V1', stem='H', head='H.nif', bodies={'': 'H.nif'}, tone=0)
    tail = B.RaceTail('Tail_AA', r'Actors\T\Tail.nif', [[r'Textures\M_sk0.dds'], [r'Textures\F_sk0.dds']])
    now = {'tail': None, 'layer0': True}         # what this check's stand-ins give
    stand_ins = {
        'read_options': lambda r: B.Options([], {}, [], [], [], tail=now['tail']),
        'find_heads': lambda heads: ['H.nif'],
        'group_heads': lambda heads: {'H': {'': 'H.nif'}},
        'variant_space': lambda r, opts, heads, beards=None, log=print: [variant],
        'check_head_weights': lambda r, nifs, log=print: None,
        'head_info': lambda r, head: None,
        'nif_material': lambda path: r'Materials\T\Tail.mat',
        'load_material': lambda r, mat_rel, who: _layered_material(
            r'Data\Textures\Fox_sk1.dds', 'Mask.dds', layer0=now['layer0']),
    }
    with _standing_in(bake_module, stand_ins), _standing_in(
            B.Recipe, {'data_file': lambda self, *parts: 'C:/Data/' + '/'.join(parts)}), \
            tempfile.TemporaryDirectory() as d:
        def recipe(**kw):
            return B.Recipe(**{'race': 'R', 'sex': 'male', 'heads': d, 'limit': 5, 'seed': 1,
                               'uvmap': os.path.join(d, 'Head.uvmap.npz'), 'parts': {'Head': 'face'}, **kw})

        def refused(r, *words):
            try:
                B.bake(r, dry_run=True, log=lambda *a: None)
            except B.RecipeError as e:
                for w in words:
                    assert TT.is_true(w in str(e), f"the message says {w!r}: {e}")
                return
            raise AssertionError(f"the dry run should refuse: {words}")

        refused(recipe(), 'Head.uvmap.npz')
        uv_transfer.write_map(os.path.join(d, 'Head.uvmap.npz'), {'parts': np.array(['Head', 'LeftEye'])})
        refused(recipe(), 'LeftEye')
        ok = recipe(parts={'Head': 'face', 'LeftEye': 'eyes'})
        assert TT.is_eq([v.name for v in B.bake(ok, dry_run=True, log=lambda *a: None)],
                        ['V1'], "a sound recipe lists its variants")
        now.update(tail=tail, layer0=False)
        refused(ok, 'Tail.mat', 'layer 0')
        now['layer0'] = True
        assert TT.is_eq(len(B.bake(ok, dry_run=True, log=lambda *a: None)), 1,
                        "a tail with an albedo passes, whatever texture it holds")


def TEST_SF_TINTBAKE_TINT_PLUGIN():
    """sf_tintbake reads a race's tint groups from its own tint plugin, whichever player plugin is
    active.

    The player plugins (one per race) replace the GLOBAL tint groups (Complexion1...) under the
    same names, and only one is deployed. With the hyena's active, the fox recipe found the
    hyena's empty Complexion1 and stopped: "layer c has no options for skin tone 0". Every race's
    tint_plugin (from the race TOMLs beside race_config) leaves the load order, and the recipe's
    race's own is laid over the rest."""
    import tempfile
    B = _tintbake()
    import sf_racecheck as R
    with tempfile.TemporaryDirectory() as d:
        for name, plugin in (('FoxRace', 'C:/Mods/Fox/FSFPlayer_FOX.esm'), ('HyenaRace', 'FSFPlayer_HYENA.esm'),
                             ('PlainRace', None)):
            with open(os.path.join(d, name + '.toml'), 'w') as f:
                f.write('[race]\neditorid = "%s"\n' % name + (f'tint_plugin = "{plugin}"\n' if plugin else ''))
        own, every = B.race_tint_plugins(os.path.join(d, 'FoxRace.toml'))
        assert TT.is_eq(own, 'C:/Mods/Fox/FSFPlayer_FOX.esm', "the recipe's race's own tint plugin")
        assert TT.is_eq(every, {'fsfplayer_fox.esm', 'fsfplayer_hyena.esm'}, "every race's, by file name")
        assert TT.is_eq(B.race_tint_plugins(os.path.join(d, 'PlainRace.toml'))[0], None, "none given: None")

    class Sub:
        def __init__(self, v):
            self.data = v.to_bytes(4, 'little') if isinstance(v, int) else v.encode() + b'\0'

    class Rec:
        def __init__(self, edid, kind, tnam):
            self.editor_id, self.subs = edid, {'TNAM': Sub(tnam), 'MNAM': Sub(kind)}

        def get_subrecord(self, sig):
            return self.subs.get(sig)

    class Plug:
        def __init__(self, *recs):
            self.recs = recs

        def get_records_by_signature(self, sig):
            return list(self.recs) if sig == 'AVMD' else []

    avm = R.AvmIndex()
    hyena = Rec('SimpleGroup_Complexion1', R.AVM_SIMPLE, 'Complexion1')
    avm[(R.AVM_SIMPLE, 'Complexion1')] = hyena
    avm.by_edid[hyena.editor_id] = hyena
    fox = Rec('SimpleGroup_Complexion1', R.AVM_SIMPLE, 'Complexion1')
    avm.lay_over(Plug(fox))
    assert TT.is_true(avm[(R.AVM_SIMPLE, 'Complexion1')] is fox, "the race's own group wins by name")
    assert TT.is_true(avm.by_edid['SimpleGroup_Complexion1'] is fox, "and by editor ID")


def TEST_SF_TINTBAKE_RACE_CONFIG():
    """sf_tintbake's `race_config`: the furrifier's race file says which breed each head belongs
    to and that breed's tones, and the bake makes only those variants.

    The bake made every head in every tone; the plugin build then dropped the variants no breed
    takes, so most of the fennec head's sample was fox tones, thrown away. A head is a breed's
    when its crowd_heads globs match the variant names, and the tones are the furrifier's: the
    breed's skin_tone_override_female (female), its skin_tone_override, else the race's
    skin_tones_female (female) or skin_tones."""
    import tempfile
    B = _tintbake()
    race = '''[race]
editorid = "R"
plugin = "R.esm"
skin_tones = [0, 1, 2]
skin_tones_female = [0, 1]
[[breeds]]
name = "red"
weight = 90
crowd_heads = ["Crowd_Fox_*", "crowdf_fox_*"]
[[breeds]]
name = "fennec"
weight = 0
crowd_heads = ["crowdf_fennec_*"]
skin_tone_override = [3, 4]
skin_tone_override_female = [4]
[[breeds]]
name = "arctic"
weight = 0
skin_tone_override = [0]
'''
    opts = B.Options(tones=[(f'f{t}', f'h{t}') for t in range(5)], slots={},
                     derm=[[('x', 'd0_derm_color.dds')]] * 5, eyes=[('Blue', 'blue.dds')],
                     stack=['Dermaesthetic'])
    heads = [r"x\crowdf_fox_01.nif", r"x\crowdf_fennec_01.nif"]

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, 'FoxRace.toml'), 'w', encoding='utf-8') as f:
            f.write(race)

        def load(sex, extra=''):
            p = os.path.join(d, 'r.toml')
            with open(p, 'w', encoding='utf-8') as f:
                f.write(f'race = "R"\nphenotype = "{sex}_fox_md1"\ndata = ["."]\nheads = "h"\n'
                        f'uvmap = "u.npz"\nrace_config = "FoxRace.toml"\n{extra}'
                        '[eyes]\ncode = "e"\n[[layers]]\nslot = "Dermaesthetic"\ncode = "d"\n'
                        '[parts]\n"Head" = "face"\n')
            return B.load_recipe(p)

        def tones(r, hs=heads):
            out = {}
            for v in B.variant_space(r, opts, hs):
                out.setdefault(v.stem, set()).add(v.tone)
            return out

        assert TT.is_eq(tones(load('female')), {'crowdf_fox_01': {0, 1}, 'crowdf_fennec_01': {4}},
                        "female: the race's female tones, and the fennec breed's female override")
        assert TT.is_eq(tones(load('male')), {'crowdf_fox_01': {0, 1, 2}, 'crowdf_fennec_01': {3, 4}},
                        "male: the race's tones, and the fennec breed's override")
        assert TT.is_eq(tones(load('male', 'tones = [1, 3]\n')),
                        {'crowdf_fox_01': {1}, 'crowdf_fennec_01': {3}}, "the recipe's tones narrow them")
        v = B.variant_space(load('female'), opts, heads)
        assert TT.is_eq({x.stem: x.breed for x in v},
                        {'crowdf_fox_01': 'red', 'crowdf_fennec_01': 'fennec'}, "each variant knows its breed")

        try:
            B.variant_space(load('female'), opts, heads + [r"x\crowdf_wolf_01.nif"])
            raise AssertionError("a head no breed takes should be refused")
        except B.RecipeError as e:
            assert TT.is_true('crowdf_wolf_01' in str(e) and 'crowd_heads' in str(e), f"names it: {e}")

        try:
            B.variant_space(load('male', 'tones = [0]\n'), opts, heads)
            raise AssertionError("a head left with no tones should be refused")
        except B.RecipeError as e:
            assert TT.is_true('crowdf_fennec_01' in str(e), f"names it: {e}")

        import dataclasses
        no_cfg = dataclasses.replace(load('male'), breeds=None)
        assert TT.is_eq(tones(no_cfg), {'crowdf_fox_01': {0, 1, 2, 3, 4}, 'crowdf_fennec_01': {0, 1, 2, 3, 4}},
                        "without race_config, every tone, as before")

        with open(os.path.join(d, 'r2.toml'), 'w', encoding='utf-8') as f:
            f.write('race = "R"\nphenotype = "male_fox_md1"\ndata = ["."]\nheads = "h"\n'
                    'uvmap = "u.npz"\nrace_config = "Missing.toml"\n[parts]\n"Head" = "face"\n')
        try:
            B.load_recipe(os.path.join(d, 'r2.toml'))
            raise AssertionError("a race_config that isn't there should be refused")
        except B.RecipeError as e:
            assert TT.is_true('Missing.toml' in str(e), f"names it: {e}")


def TEST_SF_TINTBAKE_BEARD_CHANCE():
    """sf_tintbake's beard chance comes from the race: facial_hair_male / facial_hair_female in
    the race_config, the same chance the furrifier gives individual NPCs. One number, one place:
    a recipe that also sets [beards] chance is refused, and so is a chance the recipe can't bake
    (no [beards]). With the race's chance unset, the recipe's chance is used as before."""
    import tempfile
    B = _tintbake()
    breed = '[[breeds]]\nname = "b"\ncrowd_heads = ["*"]\n'

    with tempfile.TemporaryDirectory() as d:
        def load(sex, race_line='', beards='[beards]\n'):
            with open(os.path.join(d, 'Race.toml'), 'w', encoding='utf-8') as f:
                f.write(f'[race]\neditorid = "R"\nplugin = "R.esm"\nskin_tones = [0]\n{race_line}\n{breed}')
            p = os.path.join(d, 'r.toml')
            with open(p, 'w', encoding='utf-8') as f:
                f.write(f'race = "R"\nphenotype = "{sex}_fox_md1"\ndata = ["."]\nheads = "h"\n'
                        'uvmap = "u.npz"\nrace_config = "Race.toml"\n'
                        '[eyes]\ncode = "e"\n[[layers]]\nslot = "Dermaesthetic"\ncode = "d"\n'
                        f'[parts]\n"Head" = "face"\n{beards}')
            return B.load_recipe(p)

        def refused(why, *args, **kw):
            try:
                load(*args, **kw)
            except B.RecipeError as e:
                return str(e)
            raise AssertionError(f"should be refused: {why}")

        both = 'facial_hair_male = 0.7\nfacial_hair_female = 0.25'
        assert TT.is_eq(load('male', both).beards.chance, 0.7, "male: facial_hair_male")
        assert TT.is_eq(load('female', both).beards.chance, 0.25, "female: facial_hair_female")
        assert TT.is_eq(load('female', 'facial_hair = 0.4').beards.chance, 0.4,
                        "facial_hair serves both sexes")
        assert TT.is_eq(load('male', 'facial_hair_male = 0').beards.chance, 0, "0 is never")
        assert TT.is_eq(load('male', '', '[beards]\nchance = 0.1\n').beards.chance, 0.1,
                        "unset in the race: the recipe's own chance, as before")
        assert TT.is_eq(load('male', 'facial_hair_female = 0.5', '[beards]\nchance = 0.1\n').beards.chance, 0.1, "only the recipe's own sex counts")
        assert TT.is_true(load('male', 'facial_hair_male = 0', '').beards is None,
                          "a chance of 0 needs no [beards]")

        e = refused("set in both places", 'male', both, '[beards]\nchance = 0.1\n')
        assert TT.is_true('facial_hair' in e and 'chance' in e, f"names both: {e}")
        e = refused("a chance with no [beards] to bake it", 'male', both, '')
        assert TT.is_true('facial_hair' in e and '[beards]' in e, f"says why: {e}")
        e = refused("a chance outside 0-1", 'male', 'facial_hair_male = 1.5')
        assert TT.is_true('facial_hair_male' in e, f"names it: {e}")
        e = refused("the old percent", 'male', '', '[beards]\npercent = 30\n')
        assert TT.is_true('chance = 0.3' in e, f"says what to write: {e}")


def TEST_SF_TINTBAKE_HEADS_PATTERN():
    """sf_tintbake's `heads` is a folder (every head nif in it) or a pattern on the nif names.

    A recipe paints one UV layout, and the female fox md1, md2 and fennec heads are three meshes
    in one folder, so each recipe has to pick its own heads out of it. Beards are found beside
    the heads either way."""
    import tempfile
    B = _tintbake()
    with tempfile.TemporaryDirectory() as d:
        for n in ('crowdf_fox_01', 'crowdf_fox_01_thin', 'crowdf_fox_01_facebones', 'crowdf_fox_02',
                  'crowdf_fennec_01', 'crowdf_fennec_01_overweight'):
            open(os.path.join(d, n + '.nif'), 'wb').close()

        def names(paths):
            return sorted(os.path.basename(p) for p in paths)
        assert TT.is_eq(names(B.find_heads(d)),
                        ['crowdf_fennec_01.nif', 'crowdf_fennec_01_overweight.nif', 'crowdf_fox_01.nif',
                         'crowdf_fox_01_thin.nif', 'crowdf_fox_02.nif'], "a folder: every head")
        assert TT.is_eq(names(B.find_heads(os.path.join(d, 'CrowdF_Fennec_*.nif'))),
                        ['crowdf_fennec_01.nif', 'crowdf_fennec_01_overweight.nif'],
                        "a pattern: its heads, any case, body types included")
        assert TT.is_eq(names(B.find_heads(os.path.join(d, 'crowdf_fox_01*'))),
                        ['crowdf_fox_01.nif', 'crowdf_fox_01_thin.nif'], "no companions")
        assert TT.is_eq(B.heads_folder(os.path.join(d, 'crowdf_fox_01*')), d, "beards look beside them")
        assert TT.is_eq(B.heads_folder(d), d, "a folder is its own")

        # The heads share their Beards folder: a recipe takes its own heads' beards, passes
        # over the others', and still refuses a beard that fits no head at all.
        os.mkdir(os.path.join(d, 'Beards'))
        for n in ('crowdf_fox_01_Ruff01', 'crowdf_fennec_01_Ruff02'):
            open(os.path.join(d, 'Beards', n + '.nif'), 'wb').close()
        cfg = B.BeardSpec(folder='Beards')
        pattern = os.path.join(d, 'crowdf_fennec_*.nif')
        found = B.find_beards(B.heads_folder(pattern), cfg, list(B.group_heads(B.find_heads(pattern))))
        assert TT.is_eq({h: sorted(b) for h, b in found.items()}, {'crowdf_fennec_01': ['Ruff02']},
                        "its own heads' beards; the fox's passed over")
        open(os.path.join(d, 'Beards', 'crowdf_wolf_01_Ruff01.nif'), 'wb').close()
        try:
            B.find_beards(B.heads_folder(pattern), cfg, list(B.group_heads(B.find_heads(pattern))))
            raise AssertionError("a beard for no head in the folder should be refused")
        except B.RecipeError as e:
            assert TT.is_true('crowdf_wolf_01_Ruff01' in str(e), f"names it: {e}")

        try:
            B.find_heads(os.path.join(d, 'crowdf_wolf_*.nif'))
            raise AssertionError("a pattern matching nothing should be refused")
        except B.RecipeError as e:
            assert TT.is_true('crowdf_wolf_' in str(e), f"names it: {e}")


def TEST_SF_TINTBAKE_WEIGHTS():
    """sf_tintbake's option weights: `weights = { Label = n }` in an option table makes an option
    more or less likely in the sample; unlisted options weigh 50; 0 is never.

    A variant weighs the product of its options' weights, and the sample is a weighted pick that
    stays stable -- same recipe and seed, same set. All weights equal picks exactly the set the
    unweighted pick did, so recipes without weights don't reshuffle."""
    import hashlib
    B = _tintbake()
    opts = B.Options(tones=[('f0', 'h0'), ('f1', 'h1')], slots={'Complexion1': [('A', 'a.dds'), ('B', 'b.dds')]},
                     derm=[[('x', 'd0.dds')], [('y', 'd1.dds')]],
                     eyes=[(f'E{i}', f'e{i}.dds') for i in range(10)] + [('Dead', 'dead.dds')],
                     stack=['Dermaesthetic', 'Complexion1'],
                     teeth=[('Teeth_Clean', 'clean.dds'), ('Teeth_Dirty', 'dirty.dds'),
                            ('Teeth_Weird', 'weird.dds')])
    heads = [rf"x\Crowd_Fox_md{i}.nif" for i in range(4)]

    def recipe(**kw):
        r = B.Recipe(layers=[B.Layer(slot='Dermaesthetic', code='d'),
                             B.Layer(slot='Complexion1', code='c', optional=True)],
                     parts={'Head': 'face', 'Mouth': 'teeth'})
        for k, v in kw.items():
            getattr(r, k).weights = v
        return r

    # Unweighted: same pick as the plain hash-lowest pick.
    space = B.variant_space(recipe(), opts, heads)
    assert TT.is_true(all(v.weight == 50 ** 4 for v in space), "unlisted options weigh 50 each")
    plain = sorted(sorted(space, key=lambda v: hashlib.sha256(f"1:{v.name}".encode()).digest())[:40],
                   key=lambda v: v.name)
    assert TT.is_eq([v.name for v in B.pick(space, 40, 1)], [v.name for v in plain],
                    "equal weights: the unweighted sample, unchanged")

    # 80 / 20 / 0.
    space = B.variant_space(recipe(teeth={'Teeth_Clean': 80, 'Teeth_Dirty': 20, 'Teeth_Weird': 0}),
                            opts, heads)
    assert TT.is_true(not any(v.name.endswith('t3') for v in space), "weight 0: not in the space")
    chosen = B.pick(space, 40, 1)
    clean = sum(v.name.endswith('t1') for v in chosen)
    assert TT.is_true(clean >= 26, f"80/20 teeth: mostly clean ({clean} of 40)")
    assert TT.is_eq([v.name for v in B.pick(space, 40, 1)], [v.name for v in chosen], "stable")

    # Dead = 0 alone: the rest stay equal at 50; 'none' weighs an optional layer's no-option.
    space = B.variant_space(recipe(eyes={'Dead': 0}), opts, heads)
    assert TT.is_true(not any('e11' in v.name.split('_')[-1] for v in space), "Dead never")
    assert TT.is_true(all(v.weight == 50 ** 4 for v in space), "the other eyes stay at 50")
    r = recipe()
    r.layers[1].weights = {'none': 0}
    assert TT.is_true(not any('c0' in v.name.split('_')[-1] for v in B.variant_space(r, opts, heads)),
                      "'none' is an optional layer's label")

    for bad, why in (({'Teeth_Clen': 80}, "a label the race doesn't offer"),
                     ({'Teeth_Clean': -1}, "a negative weight"),
                     ({'Teeth_Clean': 'lots'}, "a weight that isn't a number")):
        try:
            B.variant_space(recipe(teeth=bad), opts, heads)
            raise AssertionError(f"{why} should be refused")
        except B.RecipeError:
            pass
    try:
        B.check_recipe_keys({'eyes': {'code': 'e', 'exclude': ['Dead']}})
        raise AssertionError("exclude should be refused, pointing at weights")
    except B.RecipeError as e:
        assert TT.is_true('weights' in str(e), f"says what to use instead: {e}")


def TEST_SF_TINTBAKE_VARIANTS():
    """sf_tintbake's variant space and its stable sample.

    Every tone x every layer option x every eye colour, with the dermaesthetic's options taken
    from the tone's own chargen filter. Option numbers are places in the race's own lists, so
    excluding one doesn't renumber the rest. The sample keeps the names that hash lowest: the
    same set every run, and a bigger space only swaps in names that hash lower."""
    B = _tintbake()
    opts = B.Options(tones=[('f0', 'h0'), ('f1', 'h1')],
                     slots={'Complexion1': [('A', 'c1_color.dds'), ('B', 'c2_color.dds')],
                            'ComplexionMask1': [('M', 'spots_mask.dds')]},
                     derm=[[('x', 'd0_derm_color.dds')], [('y', 'd1a_color.dds'), ('z', 'd1b_color.dds')]],
                     eyes=[('Dead', 'dead.dds'), ('Blue', 'blue.dds'), ('Green', 'green.dds')],
                     stack=['Dermaesthetic', 'ComplexionMask1', 'Complexion1'])
    r = B.Recipe(eyes=B.OptionTable('e', {'dead': 0}),
                 layers=[B.Layer(slot='Dermaesthetic', code='d'),
                         B.Layer(slot='Complexion1', code='c', optional=True)])
    space = B.variant_space(r, opts, [r"x\Crowd_Head_Fox_md1.nif"])
    names = [v.name for v in space]
    # tone 0: 1 derm x 3 complexions x 2 eyes; tone 1: 2 x 3 x 2
    assert TT.is_eq(len(space), 6 + 12, "tone x layer options x eyes")
    assert TT.is_true('Crowd_Head_Fox_md1_sk1_d2c0e3' in names, f"named by place: {names[:4]}")
    assert TT.is_true(not any(n.endswith('_e1') for n in names), "an excluded eye is never used")
    v = next(v for v in space if v.name == 'Crowd_Head_Fox_md1_sk0_d1c2e2')
    assert TT.is_eq(v.layers, [('Dermaesthetic', 'd0_derm_color.dds', None),
                                  ('Complexion1', 'c2_color.dds', None)], "the layers it composites")
    assert TT.is_eq(v.eye, 'blue.dds', "its eye colour")
    assert TT.is_true(not next(v for v in space if 'c0e' in v.name).layers[1:],
                      "'none' composites nothing")

    r.layers.append(B.Layer(slot='ComplexionMask1', code='m', colors=['#ff0000', '#00ff00']))
    masked = B.variant_space(r, opts, [r"x\H.nif"])
    assert TT.is_true(any(v.name.endswith('m1be2') for v in masked), "a mask x its colours")
    r.layers.pop()

    first = B.pick(space, 5, seed=1)
    assert TT.is_eq([v.name for v in B.pick(space, 5, seed=1)], [v.name for v in first],
                    "the same sample every run")
    assert TT.is_true([v.name for v in B.pick(space, 5, seed=2)] != [v.name for v in first],
                      "another seed, another sample")
    bigger = B.variant_space(r, opts, [r"x\Crowd_Head_Fox_md1.nif", r"x\Crowd_Head_Fox_md2.nif"])
    kept = {v.name for v in B.pick(bigger, 5, seed=1)} & {v.name for v in first}
    new = [v for v in B.pick(bigger, 5, seed=1) if v.name not in kept]
    assert TT.is_true(all('_md2_' in v.name for v in new),
                      "adding a head only swaps in some of the new head's variants")


def TEST_SF_TINTBAKE_PER_SEX():
    """A race lists its hands (HSTT) and body (BSTT) skin-tone groups once per sex, male first,
    then female. A female recipe must take the female one: the first is the male's hands."""
    B = _tintbake()
    assert TT.is_eq(B.for_sex(['FSFFox_Male_Hands', 'FSFFox_Female_Hands'], 'female'),
                    'FSFFox_Female_Hands', "female takes the second")
    assert TT.is_eq(B.for_sex(['FSFFox_Male_Hands', 'FSFFox_Female_Hands'], 'male'),
                    'FSFFox_Male_Hands', "male takes the first")
    assert TT.is_eq(B.for_sex(['Shared_Hands'], 'female'), 'Shared_Hands',
                    "a race with one group uses it for both sexes")
    assert TT.is_eq(B.for_sex([], 'male'), None, "none at all")


def TEST_SF_TINTBAKE_RETARGET_NIF():
    """A variant nif is the crowd head's nif pointing at another material, and nothing else.

    The material is named twice: a header string, and the shape's MaterialID, a CRC of the
    path. The copy must carry both, and keep the rest -- skin, mesh path, BoneTrn -- intact."""
    from pyn.sf_materials import material_id
    B = _tintbake()
    src = os.path.join(FIXTURES, "crowd_head_af_md1.nif")
    old = B.nif_material(src)
    assert TT.is_eq(old.lower(), r"materials\actors\human\crowd\crowd_af_md1.mat",
                    "the head's material, from the header strings")
    new = r"Materials\Actors\FSFFox\Crowd\Variants\Crowd_Head_Fox_md1_sk2_d1c3e5.mat"
    dst = os.path.join(OUT, r"TEST_SF_TINTBAKE_RETARGET.nif")
    B.retarget_nif(src, dst, old, new)

    a, b = NifFile(src), NifFile(dst)
    assert TT.is_eq(b.shapes[0].shader.name, new, "the shape names the new material")
    ids = {ed.name: ed.integer_data for ed in b.shapes[0].extra_data()}
    assert TT.is_eq(ids['MaterialID'], material_id(new), "MaterialID follows the path")
    assert TT.is_eq(b.shapes[0].mesh_paths(), a.shapes[0].mesh_paths(), "same .mesh files")
    assert TT.is_eq(b.shapes[0].bone_names, a.shapes[0].bone_names, "same skin")
    bt = [e for e in b.rootNode.extra_data() if e.blockname == 'BoneTranslations']
    assert TT.is_eq([n for n, _ in bt[0].translations], ['L_Eye', 'R_Eye'], "BoneTrn kept")
    raw_a, raw_b = open(src, 'rb').read(), open(dst, 'rb').read()
    assert TT.is_eq(len(raw_b) - len(raw_a), len(new) - len(old), "only the string changed size")


@TT.requires_assets('SF')
def TEST_SF_TINTBAKE_TAIL_ALBEDO():
    """A tail's colour texture is its material's albedo -- layer 0's texture set, slot 0 -- and
    the tones to bake are the recipe sex's body tones, whatever texture the tail holds now.

    The bake used to look for the tail's texture among the race's body tones, which failed when
    the wolf wore the fox's brush tail with its fox texture (Bad Dog, 2026-11-30). A body
    material has a second slot-0 texture, a mask on its blender; that one is never the albedo."""
    import json
    B = _tintbake()
    male = [rf"Textures\M_sk{i}.dds" for i in range(8)]
    female = [rf"Textures\F_sk{i}.dds" for i in range(6)]

    doc = _layered_material(r"Data\Textures\Fox_sk1.dds", r"Data\Textures\Mask.dds")
    assert TT.is_eq(B.albedo_texture(doc, 'Tail.mat'), r"Data\Textures\Fox_sk1.dds",
                    "layer 0's slot 0, not the blender's mask")
    assert TT.is_eq(B.tail_tones(doc, [male, female], 'male', 'Tail.mat'),
                    (r"Data\Textures\Fox_sk1.dds", male),
                    "a texture in no tone group is fine: the male tones replace it")
    assert TT.is_eq(B.tail_tones(doc, [male, female], 'female', 'Tail.mat')[1], female,
                    "female tones for a female tail")
    assert TT.is_eq(B.tail_tones(doc, [female], 'male', 'Tail.mat')[1], female,
                    "one group serves both sexes")
    try:
        B.albedo_texture(_layered_material("X.dds", layer0=False), 'Tail.mat')
    except B.RecipeError as e:
        assert TT.is_true('Tail.mat' in str(e), f"names the material: {e}")
    else:
        assert TT.is_true(False, "a material with no layer 0 is refused")

    # Vanilla's female body material: its albedo is the sk3 colour, beside a mask on the blender.
    body = os.path.join(TT.SF_ASSETS, 'materials', 'actors', 'human', 'naked_body', 'Female',
                        'Naked_F_Body.mat')
    with open(body, encoding='utf-8') as f:
        doc = json.load(f)
    assert TT.is_true(B.same_path(B.albedo_texture(doc, 'Naked_F_Body.mat'),
                                  r"Data\Textures\Actors\Human\Naked_Body\NakedBodyF_sk3_color.dds"),
                      "vanilla body: the skin colour, not the mask")


def TEST_SF_TINTBAKE_MATERIAL():
    """A variant material is the head's crowd material with another colour texture.

    Its own objects get new res: ids in the same namespace, the way vanilla's crowd materials
    differ from each other; references into the imported templates are left alone."""
    import json
    B = _tintbake()
    src = os.path.join(TT.SF_ASSETS, 'materials', 'actors', 'human', 'crowd', 'Crowd_af_md1.mat')
    with open(src, encoding='utf-8') as f:
        doc = json.load(f)
    fn = r"Materials\Actors\FSFFox\Crowd\Variants\V1.mat"
    color = r"Data\Textures\Actors\FSFFox\crowd\variants\V1_color.dds"
    out = B.derive_material(doc, fn, color)

    assert TT.is_eq(out['Filename'], fn, "filename")
    assert TT.is_eq(B.colour_texture(out), color, "colour texture swapped")
    own = [o['ID'] for o in doc['Objects'] if 'ID' in o]
    new = [o['ID'] for o in out['Objects'] if 'ID' in o]
    assert TT.is_true(own and not set(own) & set(new), f"own ids renewed: {own} -> {new}")
    assert TT.is_eq([i.split(':')[2:] for i in new], [i.split(':')[2:] for i in own],
                    "in the same namespace")
    text_in, text_out = json.dumps(doc), json.dumps(out)
    refs = {t for t in text_in.split('"') if t.startswith('res:')} - set(own)
    assert TT.is_true(refs and all(t in text_out for t in refs), "template references kept")
    for i, o in zip(own, new):
        assert TT.is_eq(text_in.count(i), text_out.count(o), f"every use of {i} follows it")
    assert TT.is_true(B.derive_material(doc, fn, color) == out, "deterministic")
    other = B.derive_material(doc, fn.replace('V1', 'V2'), color)
    assert TT.is_true(not {o['ID'] for o in other['Objects'] if 'ID' in o} & set(new),
                      "two variants don't share ids")

    # A body material has two slot-0 textures (the skin colour, and a mask in a second layer),
    # so the one to swap is named by path. Case and slashes don't matter.
    body = os.path.join(TT.SF_ASSETS, 'materials', 'actors', 'human', 'naked_body', 'Female',
                        'Naked_F_Body.mat')
    with open(body, encoding='utf-8') as f:
        doc = json.load(f)
    tone2 = r"Data\Textures\Actors\human\Naked_Body\NakedBodyF_sk2_color.dds"
    out = B.derive_material(doc, r"Materials\Test\Body_sk2.mat", tone2,
                            old=r"data/textures/actors/human/naked_body/nakedbodyf_sk3_color.dds")
    slot0 = [c['Data']['FileName'] for o in out['Objects'] for c in o.get('Components', [])
             if c.get('Type') == 'BSMaterial::MRTextureFile' and c.get('Index') == 0]
    assert TT.is_eq(slot0, [tone2, r"Data\Textures\Actors\Human\naked_body\NakedBodyF_mask.dds"],
                    "only the named colour texture changes")
    try:
        B.derive_material(doc, r"Materials\Test\X.mat", tone2)
        assert False, "an ambiguous colour slot must be refused"
    except B.RecipeError:
        pass


def TEST_SF_TINTBAKE_LIMIT_KEEPS_THE_MANIFEST():
    """`--limit N` bakes part of the set for a test: its manifest gets its own name, so the race's
    manifest (the whole set) isn't overwritten with N variants."""
    import sf_tintbake
    B = _tintbake()
    calls = []
    with _standing_in(sf_tintbake, {
            'load_recipe': lambda path, out=None: B.Recipe(name='CrowdHead_fox_male', limit=40),
            'bake': lambda r, force=False, dry_run=False, manifest=None: calls.append((r.limit, manifest))}):
        for argv in (['bake', 'r.toml'], ['bake', 'r.toml', '--limit', '40'], ['bake', 'r.toml', '--limit', '5']):
            assert TT.is_eq(sf_tintbake.main(argv), 0, f"{argv} runs")
    assert TT.is_eq(calls, [(40, None), (40, None), (5, 'CrowdHead_fox_male.limit5.variants.json')],
                    "only a different limit writes elsewhere")
