"""The tests of sf_racecheck, moved here from PyNifly's pynifly_tests.py with the script.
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


@TT.requires_assets('SF')
def TEST_SF_RACECHECK_SHADER_SETTINGS():
    """sf_racecheck catches a shader model whose settings component is missing -- through
    the material's INHERITANCE CHAIN, not from the file alone.

    A few shader models are driven by a settings component that carries their whole reason
    to exist: `Eye1Layer` gets the iris parallax depths from `EyeSettingsComponent`. Without
    it the material still parses, still resolves every texture, and still previews correctly
    in the Creation Kit, but the part is invisible in game. That cost a full debugging
    session on the fox eyes.

    The pairings are measured over every vanilla `.mat` and each is exceptionless:

        Eye1Layer   -> EyeSettingsComponent     8/8
        1LayerMouth -> MouthSettingsComponent   2/2
        Hair1Layer  -> HairSettingsComponent   11/11

    The check has to follow inheritance or it is worse than useless: only 0.3% of authored
    materials name their own shader model, so reading the local file alone misses the model
    on nearly everything -- and would then condemn a derived material that correctly
    inherits both halves. Both directions are asserted here:

      * vanilla `left_eye.mat` inherits Eye1Layer from its template and must stay SILENT,
        even though the word `Eye1Layer` appears nowhere in it;
      * a FLAT material naming Eye1Layer with no settings -- exactly the shape PyNifly used
        to export -- must FAIL.
    """
    import json
    import tempfile
    import sf_racecheck

    faces = os.path.join(TT.SF_ASSETS, 'materials', 'Actors', 'Human', 'Faces')
    CASES = [
        (os.path.join(faces, 'left_eye.mat'), 'Eye1Layer', 'EyeSettingsComponent'),
        (os.path.join(faces, 'Teeth', 'NNTeeth.mat'), '1LayerMouth', 'MouthSettingsComponent'),
    ]

    def findings(mat_rel, data_dir):
        rep = sf_racecheck.Report()
        sf_racecheck.check_material(rep, [data_dir], mat_rel, None, set())
        return rep

    def said(rep, level, word):
        return [m for lv, _area, m, _d in rep.findings if lv == level and word in m]

    for src, model, comp in CASES:
        assert TT.is_eq(os.path.exists(src), True, f"authored fixture is there: {src}")
        doc = json.load(open(src, encoding='utf-8'))

        # The authored file does NOT name its shader model -- the template does. This is
        # what the flattened CDB dump used to hide.
        assert TT.is_eq(
            any(c['Type'].endswith('ShaderModelComponent')
                for c in doc['Objects'][0].get('Components', [])),
            False, f"{os.path.basename(src)} inherits its shader model")

        # CONTROL: the real material in its real tree, where the chain resolves.
        rel = os.path.relpath(src, TT.SF_ASSETS)
        assert TT.is_eq(said(findings(rel, TT.SF_ASSETS), sf_racecheck.FAIL, comp), [],
                        f"a correct {model} material is not flagged")

        # The failure case: flat, self-declared model, settings dropped.
        with tempfile.TemporaryDirectory() as d:
            probe = os.path.join('materials', 'probe.mat')
            os.makedirs(os.path.join(d, 'materials'))
            flat = {"Version": 1, "Objects": [{"Components": [
                {"Type": "BSComponentDB::CTName", "Index": 0, "Data": {"Name": "probe"}},
                {"Type": "BSMaterial::ShaderModelComponent", "Index": 0,
                 "Data": {"FileName": model}}]}]}
            with open(os.path.join(d, probe), 'w', encoding='utf-8') as f:
                json.dump(flat, f)
            hits = said(findings(probe, d), sf_racecheck.FAIL, comp)
            assert TT.is_eq(len(hits), 1, f"flat {model} with no {comp} is a FAIL")
            assert TT.is_eq(model in hits[0], True, "the message names the shader model")

    # CONTROL: a model that needs no settings block is never flagged, or every ordinary
    # material in the mod turns into a failure.
    with tempfile.TemporaryDirectory() as d:
        probe = os.path.join('materials', 'plain.mat')
        os.makedirs(os.path.join(d, 'materials'))
        with open(os.path.join(d, probe), 'w', encoding='utf-8') as f:
            json.dump({"Version": 1, "Objects": [{"Components": [
                {"Type": "BSMaterial::ShaderModelComponent",
                 "Index": 0, "Data": {"FileName": "BaseMaterial"}}]}]}, f)
        assert TT.is_eq(said(findings(probe, d), sf_racecheck.FAIL, 'SettingsComponent'), [],
                        "a model with no required settings block is left alone")


@TT.requires_assets('SF')
def TEST_SF_RACECHECK_SKIN_VERTEX_ALPHA():
    """sf_racecheck fails a skin material that takes its opacity from vertex colour.

    On a skin shader model, AlphaSettings `Blender { UseVertexColor true }` makes the whole
    shape invisible on a character -- even where vertex alpha is 1.0 -- while the Creation
    Kit's armor preview still draws it. Texture opacity on the same material works. Found in
    game on the fox race's body and tail (2026-10-12), twice, and vanilla agrees: no skin
    material has any alpha component, and vertex-colour opacity appears only on standard and
    decal models.

    A body material inherits its shader model, so the check follows the Import chain: the
    probe here is shaped like the fox body, deriving from vanilla `Naked_M_Body.mat`
    (BodySkin2Layer) and adding only an alpha component.
    """
    import json
    import tempfile
    import sf_racecheck

    body = r'Data\MATERIALS\Actors\Human\Naked_Body\Male\Naked_M_Body.mat'

    def alpha(use_vertex_color):
        return {"Type": "BSMaterial::AlphaSettingsComponent", "Index": 0, "Data": {
            "HasOpacity": "true", "AlphaTestThreshold": "0.5",
            "Blender": {"Type": "BSMaterial::AlphaBlenderSettings",
                        "Data": {"UseVertexColor": use_vertex_color,
                                 "VertexColorChannel": "Alpha"}}}}

    def fails(doc):
        with tempfile.TemporaryDirectory() as d:
            probe = os.path.join('materials', 'probe.mat')
            os.makedirs(os.path.join(d, 'materials'))
            with open(os.path.join(d, probe), 'w', encoding='utf-8') as f:
                json.dump(doc, f)
            rep = sf_racecheck.Report()
            sf_racecheck.check_material(rep, [d, TT.SF_ASSETS], probe, None, set())
            return [m for lv, _a, m, _d in rep.findings
                    if lv == sf_racecheck.FAIL and 'vertex' in m.lower()]

    def derived(use_vertex_color):
        return {"Version": 1, "Import": [body], "Objects": [{"Parent": body, "Components": [
            {"Type": "BSComponentDB::CTName", "Index": 0, "Data": {"Name": "probe"}},
            alpha(use_vertex_color)]}]}

    hits = fails(derived("true"))
    assert TT.is_eq(len(hits), 1, "skin material with vertex-colour opacity is a FAIL")
    assert TT.is_eq('BodySkin2Layer' in hits[0], True, "the message names the inherited model")

    # CONTROL: texture opacity on the same skin material works in game.
    assert TT.is_eq(fails(derived("false")), [], "texture opacity on skin is fine")

    # CONTROL: vertex-colour opacity is how vanilla decals work.
    decal = {"Version": 1, "Objects": [{"Components": [
        {"Type": "BSMaterial::ShaderModelComponent", "Index": 0,
         "Data": {"FileName": "1LayerStandard"}}, alpha("true")]}]}
    assert TT.is_eq(fails(decal), [], "vertex-colour opacity on a standard model is fine")


@TT.requires_assets('SF')
def TEST_SF_RACECHECK_MATERIAL_PATH_ABSOLUTE():
    """A material named by an absolute path -- a shape's, or the .mat's own Filename -- isn't
    found in game, though it's on the modder's disk, so nothing else here noticed. Bad Dog's child
    hands, 12-04: exported naming C:\\Modding\\...\\Mods\\FSF\\Materials\\...\\canine_child_default.mat,
    and in game they took no skin tone. A leading backslash isn't absolute (vanilla's nifs have
    '\\materials\\...')."""
    import json
    import tempfile
    import sf_racecheck

    rel = r'Materials\FSFTest\Hands\child_hands.mat'

    def fails(data_dir, mat, filename):
        path = os.path.join(data_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'Version': 1, 'Filename': filename, 'Objects': [{'Components': []}]}, f)
        rep = sf_racecheck.Report()
        sf_racecheck.check_material(rep, [data_dir], mat, None, set())
        return [m for lv, _a, m, _d in rep.findings if lv == sf_racecheck.FAIL]

    with tempfile.TemporaryDirectory() as d:
        absolute = os.path.join(d, rel)
        got = fails(d, absolute, absolute)
        assert TT.is_eq(len(got), 2, f"the shape's path and the .mat's Filename: {got}")
        assert TT.is_true(all('absolute' in m for m in got), str(got))
        assert TT.is_eq(fails(d, rel, rel), [], "relative is right")
        assert TT.is_eq(fails(d, '\\' + rel, rel), [], "a leading backslash isn't absolute")
        assert TT.is_eq(len(fails(d, rel, absolute)), 1, "the .mat's Filename alone")


def TEST_SF_RACECHECK_MATERIAL_EXISTS():
    """sf_racecheck fails a body part whose material exists nowhere.

    A material that isn't a loose file used to get only an info line ("compiled into the
    .cdb?"), so a misnamed material on the hands or body passed silently. Vanilla materials
    really are compiled into the game's materialsbeta.cdb, so the check looks there too:

      * a vanilla material in the .cdb but not loose is fine -- no FAIL;
      * a material in neither is a FAIL;
      * with no .cdb to consult, a missing loose file can't be judged -- a WARN.
    """
    import tempfile
    import sf_racecheck

    cdb_src = os.path.join(TT.SF_ASSETS, 'materials', 'materialsbeta.cdb')
    assert TT.is_eq(os.path.exists(cdb_src), True, "vanilla materialsbeta.cdb is unpacked")
    vanilla = r'Materials\Actors\Human\Faces\left_eye.mat'
    nosuch = r'Materials\FSFTest\Hands\NoSuchHands.mat'

    def levels(data_dir, mat_rel):
        rep = sf_racecheck.Report()
        sf_racecheck.check_material(rep, [data_dir], mat_rel, None, set())
        return {lv for lv, _area, _m, _d in rep.findings}

    with tempfile.TemporaryDirectory() as tmp:
        # No loose materials here at all -- only the compiled database.
        os.makedirs(os.path.join(tmp, 'materials'))
        try:
            os.link(cdb_src, os.path.join(tmp, 'materials', 'materialsbeta.cdb'))
        except OSError:
            import shutil
            shutil.copy(cdb_src, os.path.join(tmp, 'materials', 'materialsbeta.cdb'))

        assert TT.is_eq(sf_racecheck.FAIL in levels(tmp, vanilla), False,
                        "a vanilla material compiled into the .cdb is not flagged")
        assert TT.is_eq(sf_racecheck.FAIL in levels(tmp, nosuch), True,
                        "a material that exists nowhere is a FAIL")

    with tempfile.TemporaryDirectory() as empty:
        found = levels(empty, nosuch)
        assert TT.is_eq((sf_racecheck.FAIL in found, sf_racecheck.WARN in found), (False, True),
                        "with no .cdb to consult, a missing loose material is a WARN")

        # The finding says which nifs use the material: it's checked once, and every user is listed.
        rep, seen = sf_racecheck.Report(), {}
        for user in (r'Actors\FSFTest\Hands_M.nif (Hands)', r'Actors\FSFTest\Hands_F.nif (Hands)'):
            sf_racecheck.check_material(rep, [empty], nosuch, None, seen, user=user)
        details = [d for _lv, _area, m, d in rep.findings if nosuch in m]
        assert TT.is_eq(len(details), 1, "one finding for the material")
        assert TT.is_eq([line for line in details[0] if line.startswith('used by')],
                        [r'used by Actors\FSFTest\Hands_M.nif (Hands)', r'used by Actors\FSFTest\Hands_F.nif (Hands)'],
                        "each nif using it")

    # A mod's copy of a vanilla nif (a fitted hair) naming the material vanilla's nif names: the
    # material is vanilla's, probably in a DLC database this tool doesn't read. Only INFO, naming the
    # vanilla nif. The archives are faked: the vanilla nif's name, readable in the unpacked assets.
    dlc = r'\materials\actors\dlc001\human\hair\sfbgs001_short_hair_shared.mat'
    vanilla_nif = r'meshes\actors\dlc001\human\mesh\hairs\back_buzz\back_buzz_f.nif'
    with tempfile.TemporaryDirectory() as mod:
        data = [mod, TT.SF_ASSETS]
        sf_racecheck._archive_names[tuple(data)] = {vanilla_nif}
        sf_racecheck._vanilla_nifs.pop(tuple(data), None)

        def check(nif):
            rep = sf_racecheck.Report()
            sf_racecheck.check_material(rep, data, dlc, None, {}, user=nif, nif=nif)
            return rep.findings

        found = check(r'Actors\fsfcanine\Hair\Female\Back_Buzz_F.nif')
        assert TT.is_eq([lv for lv, *_ in found], [sf_racecheck.INFO], "vanilla's material: only INFO")
        assert TT.is_eq(any(vanilla_nif in line for line in found[0][3]), True, "naming the vanilla nif")
        assert TT.is_eq([lv for lv, *_ in check(r'Actors\fsfcanine\Hair\Female\Other_F.nif')],
                        [sf_racecheck.FAIL], "no vanilla nif of that name: still a FAIL")


@TT.requires_assets('SF')
def TEST_SF_RACECHECK_SKINNED():
    """sf_racecheck fails a head-part or body NIF with an unskinned shape.

    A Starfield head part is placed by its skin -- an eye rides its eye bone. Exported with
    no armature binding, the shape gets its position baked into its transform and no bones,
    and the game has nothing to attach it with: the fox female right eye simply didn't show.
    Every one of the 427 vanilla head-part and skin-addon NIFs is fully skinned, so an
    unskinned shape is always a mistake here.
    """
    import sf_racecheck

    data = [TT.SF_ASSETS]
    skinned = r"meshes\actors\human\characterassets\female\righteye.nif"
    unskinned = r"meshes\setdressing\outpost\harvesterflora\harvesterflora02\outpostharvesterflora01_dirt02.nif"

    def fails(rel):
        rep = sf_racecheck.Report()
        reader = sf_racecheck.make_nif_reader(None)
        reader(rep, data, os.path.join(TT.SF_ASSETS, rel), rel)
        return [m for lv, _area, m, _d in rep.findings if lv == sf_racecheck.FAIL and 'skinned' in m]

    assert TT.is_eq(fails(skinned), [], "a vanilla eye, skinned to its eye bone, passes")
    assert TT.is_eq(len(fails(unskinned)), 1, "an unskinned shape is a FAIL")


def TEST_SF_RACECHECK_SKIN_FLAG_SLOT():
    """sf_racecheck fails a skin addon whose skin flag doesn't match its slot.

    The skin-tone swap picks the texture by the addon's record flag: Is Skin (0x80) gets the
    race's body tone (BSTT), Is Skin Hands (0x100) the hands tone (HSTT). A fox tail flagged
    Is Skin Hands took the hands texture at body-texture UVs and showed the wrong colour in
    game; flagged Is Skin, like Felid's tails, it takes the body tone.

    Vanilla pairs them without exception: all 3 Is Skin Hands addons are in the hands slot
    (`BO64` bit 6), and none of the 14 Is Skin addons are.
    """
    import sf_racecheck as R

    def fails(flags, bo64):
        rep = R.Report()
        R.check_skin_flag_slot(rep, 'probe', flags, bo64)
        return [m for lv, _a, m, _d in rep.findings if lv == R.FAIL]

    # The fox tail as it was: Is Skin Hands, slots 15 and 31.
    assert TT.is_eq(len(fails(R.ARMA_IS_SKIN_HANDS, 0x80008000)), 1,
                    "a tail flagged Is Skin Hands is a FAIL")
    # A hands addon flagged as body skin would take the body texture.
    assert TT.is_eq(len(fails(R.ARMA_IS_SKIN, 0x40)), 1, "hands flagged Is Skin is a FAIL")
    # CONTROLS, as vanilla flags them: AA_Naked_Hands, AA_Naked_Body, a clothing skin part.
    assert TT.is_eq(fails(R.ARMA_IS_SKIN_HANDS, 0x40), [], "vanilla hands pass")
    assert TT.is_eq(fails(R.ARMA_IS_SKIN, 0x8), [], "vanilla body passes")
    assert TT.is_eq(fails(R.ARMA_IS_SKIN, 0x400), [], "a clothing skin part passes")
    assert TT.is_eq(fails(0, 0x40), [], "an unflagged addon isn't this check's business")


def TEST_SF_RACECHECK_VANILLA_MISMATCH():
    """sf_racecheck warns, not fails, on oddities a mod can't fix or does on purpose.

    - A body morph whose vertex count differs from its model is a FAIL when either is the mod's
      own: a remeshed body pointing at vanilla's morph. When both are in vanilla's human tree
      it's a WARN.
      FSFCanine_AA_Naked_Tail names vanilla's Naked_M_1st.nif (1582 verts) as its 1st person
      model, with vanilla's male chargen body morph (6464): Bethesda's pairing, not the mod's.
    - A head part with no MODL is a WARN: FSFCanine_MF_Hair_None has none on purpose, to blank
      the hair (Bad Dog, 2026-10-19)."""
    import tempfile
    import sf_racecheck as R

    class Sub:
        def __init__(self, s):
            self.s = s

        def get_string(self):
            return self.s

    class Rec:
        def __init__(self, edid, **subs):
            self.editor_id, self.subs = edid, subs

        def get_subrecord(self, sig):
            return Sub(self.subs[sig]) if sig in self.subs else None

    class Morph:
        num_vertices = 6464

    def levels(rep):
        return [lv for lv, _a, _m, _d in rep.findings]

    with tempfile.TemporaryDirectory() as d:
        for m in ('Meshes/Morphs/Human/Male/Chargen/Body', 'Meshes/Morphs/RC/Male/Body'):
            os.makedirs(os.path.join(d, m))
            open(os.path.join(d, m, 'morph.dat'), 'wb').close()
        saved = R.model_mesh_verts, R.MorphFile
        R.model_mesh_verts = lambda data, rel: 1582
        R.MorphFile = type('MF', (), {'from_file': staticmethod(lambda f: Morph())})
        try:
            def morph_check(model, morph_dir):
                rep = R.Report()
                R.check_body_morph(rep, [d], 'probe', 'male 1st person',
                                   Rec('m', TCMP=morph_dir), model)
                return levels(rep)

            assert TT.is_eq(morph_check('Actors\\Human\\Mesh\\Naked_Body\\Naked_M_1st.nif',
                                        'Meshes\\Morphs\\Human\\Male\\Chargen\\Body'),
                            [R.INFO], "vanilla model + vanilla morph is only INFO")
            assert TT.is_eq(morph_check('Actors\\RC\\Mesh\\Body_M.nif',
                                        'Meshes\\Morphs\\Human\\Male\\Chargen\\Body'),
                            [R.FAIL], "own model + vanilla morph is a FAIL")
            assert TT.is_eq(morph_check('Actors\\Human\\Mesh\\Naked_Body\\Naked_M_1st.nif',
                                        'Meshes\\Morphs\\RC\\Male\\Body'),
                            [R.FAIL], "vanilla model + own morph is a FAIL")
        finally:
            R.model_mesh_verts, R.MorphFile = saved

    rep = R.Report()
    R.check_head_nif(rep, 'unused', Rec('FSFCanine_MF_Hair_None'), None)
    assert TT.is_eq(levels(rep), [R.WARN], "a head part with no MODL is a WARN")


def TEST_SF_RACECHECK_ARMOR_RACE_FIT():
    """sf_racecheck passes a skin addon that fits the race only through its Armor Race.

    FSFFoxCrowdRace's skin carries vanilla AA_Clothes_Crowd_Sweater_01_NOTPLAYABLE, which lists
    HumanCrowdRace and MannequinRace but not the fox race. HumanCrowdRace is the fox race's Armor
    Race, and the crowd foxes render in game wearing that sweater (2026-10-18), so the match
    through the Armor Race is enough. An addon that fits neither is still a FAIL."""
    import sf_racecheck as R

    class Race:
        def __init__(self, edid):
            self.editor_id = self.form_id = edid

    class Arma:
        editor_id, flags = 'AA_Clothes_Crowd_Sweater_01_NOTPLAYABLE', 0

        def get_subrecord(self, sig):
            return None

    fox, crowd, mannequin = Race('FSFFoxCrowdRace'), Race('HumanCrowdRace'), Race('MannequinRace')

    def fails(armor_race, fits):
        saved = R.arma_races
        R.arma_races = lambda arma, plugins: fits
        try:
            rep = R.Report()
            R.check_body_addon(rep, [], fox, Arma(), armor_race, None, None, None, sexes=())
        finally:
            R.arma_races = saved
        return [m for lv, _a, m, _d in rep.findings if lv == R.FAIL]

    assert TT.is_eq(fails(crowd, [crowd, mannequin]), [], "fits through the Armor Race: passes")
    assert TT.is_eq(fails(crowd, [fox]), [], "fits the race itself: passes")
    assert TT.is_eq(len(fails(crowd, [mannequin])), 1, "fits neither: FAIL")
    assert TT.is_eq(len(fails(None, [crowd])), 1, "no Armor Race, not the race: FAIL")


def TEST_SF_RACECHECK_CROWD_RACE():
    """sf_racecheck doesn't hold a crowd race to the chargen rules.

    A crowd race is HumanCrowdRace, or a race whose Armor Race is HumanCrowdRace (FSFFoxCrowdRace).
    Its head, eyes and arms are one mesh carried by the head armor in the NPC's outfit, so it has
    no head parts, no separate hands, no tint layers, skin tones or face textures. Vanilla's own
    crowd skin, Skin_Crowd_Base_Body_NOTPLAYABLE, has a single addon (the sweater)."""
    import sf_racecheck as R

    class Sub:
        def get_form_id(self):
            return type('F', (), {'value': 1})()

    class Rec:
        def __init__(self, edid, subs=()):
            self.editor_id, self.form_id, self.subs, self.plugin = edid, edid, set(subs), None

        def get_subrecord(self, sig):
            return Sub() if sig in self.subs else None

        def get_subrecords(self, sig):
            return [Sub()] if sig in self.subs else []

    crowd = Rec('HumanCrowdRace')
    fox_crowd, fox, human = Rec('FSFFoxCrowdRace', ['RNAM', 'WNAM']), Rec('FSFFoxRace', ['RNAM']), \
        Rec('HumanRace')
    skin = Rec('FSFox_Skin_Crowd_Base_Body_NOTPLAYABLE', ['MODL'])

    class Plugins:
        def resolve_reference(self, rec, sig):
            return {('FSFFoxCrowdRace', 'RNAM'): crowd, ('FSFFoxRace', 'RNAM'): human,
                    ('FSFFoxCrowdRace', 'WNAM'): skin}.get((rec.editor_id, sig))

        def resolve_form_id(self, fid, plugin):
            return None

        def __iter__(self):                 # no plugins: no other race shares the skin
            return iter(())

    plugins = Plugins()
    assert TT.is_true(R.is_crowd_race(crowd, plugins), "HumanCrowdRace is a crowd race")
    assert TT.is_true(R.is_crowd_race(fox_crowd, plugins), "Armor Race HumanCrowdRace: crowd")
    assert TT.is_true(not R.is_crowd_race(fox, plugins), "Armor Race HumanRace: not a crowd")
    assert TT.is_true(not R.is_crowd_race(human, plugins), "HumanRace: not a crowd")

    def one_addon_warnings(crowd_race):
        rep = R.Report()
        R.check_body(rep, [], fox_crowd, plugins, None, None, crowd=crowd_race)
        return [m for lv, _a, m, _d in rep.findings if lv == R.WARN and 'only 1' in m]

    assert TT.is_eq(len(one_addon_warnings(False)), 1, "a chargen race's one-addon skin warns")
    assert TT.is_eq(one_addon_warnings(True), [], "a crowd race's one-addon skin is normal")


def TEST_SF_RACECHECK_SPACESUIT_KEYWORD():
    """A race shows spacesuits only if it is HumanRace, HumanCorpseRace or ChildRace, or carries
    the keyword RaceAllowShowSpacesuit (Starfield.esm's ActorShouldShowSpacesuit condition). A
    custom race without it leaves every NPC dressed by a space outfit naked, and the player's suit
    invisible -- FSFFoxRace, found in game 2026-11-10. Crowd races don't wear spacesuits."""
    import sf_racecheck as R

    class Kw:
        def __init__(self, edid):
            self.editor_id = edid

    class Kwda:
        def __init__(self, ids):
            self.ids = ids

        def get_form_id_array(self):
            return self.ids

    class Race:
        def __init__(self, edid, keywords):
            self.editor_id, self.plugin = edid, None
            self.kwda = Kwda(keywords) if keywords is not None else None

        def get_subrecord(self, sig):
            return self.kwda if sig == 'KWDA' else None

    class Plugins:
        def resolve_form_id(self, fid, plugin):
            return Kw(fid) if fid != 'unresolvable' else None

    def fails(race, crowd=False):
        rep = R.Report()
        R.check_spacesuit(rep, race, Plugins(), crowd)
        return [m for lv, a, m, _d in rep.findings if lv == R.FAIL and a == 'spacesuit']

    assert TT.is_eq(len(fails(Race('FSFFoxRace', ['ActorTypeNPC', 'ActorTypeHuman']))), 1,
                    "a custom race without the keyword fails")
    assert TT.is_eq(len(fails(Race('FSFFoxRace', None))), 1, "no keywords at all fails")
    assert TT.is_eq(len(fails(Race('FSFFoxRace', ['unresolvable']))), 1,
                    "an unresolvable keyword is not the spacesuit one")
    assert TT.is_eq(fails(Race('FSFFoxRace', ['ActorTypeNPC', 'RaceAllowShowSpacesuit'])), [],
                    "the keyword passes")
    assert TT.is_eq(fails(Race('HumanRace', [])), [], "HumanRace passes by name")
    assert TT.is_eq(fails(Race('FSFFoxCrowdRace', []), crowd=True), [],
                    "crowd races aren't held to it")


def TEST_SF_RACECHECK_CROWD_HEADS():
    """sf_racecheck follows a crowd race's heads: NPC -> outfit -> leveled lists -> head armor ->
    addons -> NIFs, and checks their meshes, materials, textures and _faceBones companions.

    Found on the female fox crowd (2026-10-19): the heads named CrowdHeadF_normal/_rough/_ao.dds,
    which existed only as .png (no normal map in game), and the _faceBones companion was a
    chargen face rig with the arms weighted to the biceps only (no hands in game). The game
    draws a crowd head from its companion, which must be a plain copy of the head.

    A missing texture is a FAIL when it is neither loose nor in any BA2 of the data folders;
    one in an archive is vanilla's and fine. Problems shared by many heads (forty variants on one
    material set) are reported once, with the count."""
    import shutil
    import struct
    import tempfile
    import sf_racecheck as R
    from esplib import Plugin

    CROWD = 'Actors/RC_Crowd'
    fixture = FIXTURES

    def put(d, rel, data=b''):
        path = os.path.join(d, *rel.replace('\\', '/').split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'wb').write(data)
        return path

    def fake_ba2(path, names):
        table = b''.join(struct.pack('<H', len(n)) + n.encode() for n in names)
        open(path, 'wb').write(struct.pack('<4sI4sIQ', b'BTDX', 2, b'GNRL', len(names), 24) + table)

    def u32(v):
        return v.to_bytes(4, 'little')

    def fid(rec):
        return rec.form_id.value

    with tempfile.TemporaryDirectory() as d:
        crowd_nif = os.path.join(fixture, 'crowd_head_af_md1.nif')
        for name, src in (('Head_A', crowd_nif), ('Head_A_faceBones', crowd_nif),
                          ('Head_B', crowd_nif), ('Head_B_faceBones', 'felidmalehead.nif'),
                          ('Tail', crowd_nif)):
            dst = put(d, f'meshes/{CROWD}/{name}.nif')
            shutil.copyfile(src if os.sep in src else os.path.join(fixture, src), dst)
        for mp in NifFile(crowd_nif).shapes[0].mesh_paths():
            put(d, f'geometries/{mp}.mesh')
        tex = 'Data\\\\Textures\\\\Actors\\\\RC\\\\crowd\\\\'
        put(d, 'Materials/Actors/Human/Crowd/Crowd_af_md1.mat', (
            '{"Objects": [{"Components": ['
            '{"Type": "BSMaterial::MRTextureFile", "Data": {"FileName": "' + tex + 'head_color.dds"}},'
            '{"Type": "BSMaterial::MRTextureFile", "Data": {"FileName": "' + tex + 'head_normal.dds"}},'
            '{"Type": "BSMaterial::MRTextureFile", "Data": {"FileName": '
            '"Data\\\\Textures\\\\Actors\\\\Human\\\\crowd\\\\vanilla_metal.dds"}}]}]}').encode())
        put(d, 'Textures/Actors/RC/crowd/head_color.dds')
        fake_ba2(os.path.join(d, 'Starfield - Textures01.ba2'),
                 ['textures/actors/human/crowd/vanilla_metal.dds'])

        p = Plugin.new_plugin(os.path.join(d, 'RCCrowd.esm'), masters=[], game='fo4', is_esm=True)

        def rec(sig, edid, *subs):
            r = p.new_record(sig, edid)
            for s, data in subs:
                r.add_subrecord(s, data)
            return r

        def model(rel):
            return (rel.replace('/', '\\') + '\0').encode()

        head, tail = ('BO64', (1 << 2).to_bytes(8, 'little')), ('BO64', (1 << 15).to_bytes(8, 'little'))
        aa_a = rec('ARMA', 'AA_Head_A', head, ('MOD2', model(f'{CROWD}/Head_A.nif')),
                   ('MOD3', model(f'{CROWD}/Head_F.nif')))
        aa_b = rec('ARMA', 'AA_Head_B', head, ('MOD2', model(f'{CROWD}/Head_B.nif')))
        aa_t = rec('ARMA', 'AA_Tail', tail, ('MOD2', model(f'{CROWD}/Tail.nif')))
        arm_a = rec('ARMO', 'Head_A', head, ('MODL', u32(fid(aa_a))), ('MODL', u32(fid(aa_t))))
        arm_b = rec('ARMO', 'Head_B', head, ('MODL', u32(fid(aa_b))))
        sub = rec('LVLI', 'LL_Sub', ('LVLO', u32(1) + u32(fid(arm_b)) + u32(1)))
        heads = rec('LVLI', 'LL_Heads', ('LVLO', u32(1) + u32(fid(arm_a)) + u32(1)),
                    ('LVLO', u32(1) + u32(fid(sub)) + u32(1)))
        outfit = rec('OTFT', 'Outfit', ('INAM', u32(fid(heads))))
        rec('NPC_', 'Npc_M', ('ACBS', bytes(16)), ('DOFT', u32(fid(outfit))))
        rec('NPC_', 'Npc_F', ('ACBS', b'\1' + bytes(15)), ('DOFT', u32(fid(outfit))))
        p.save_as(os.path.join(d, 'RCCrowd.esm'))

        assert TT.is_eq(R.ba2_names(os.path.join(d, 'Starfield - Textures01.ba2')),
                        {'textures\\actors\\human\\crowd\\vanilla_metal.dds'},
                        "a BA2's names, lowercased with backslashes")

        plugins = R.load_plugins(R.Report(), [d], ['RCCrowd.esm'])
        npcs = R.winning_records(plugins, 'NPC_')
        models = R.crowd_head_models(plugins, npcs)
        found = {(sx, rel.replace('\\', '/').split('/')[-1], info['head'])
                 for (sx, rel), info in models.items()}
        assert TT.is_eq(found, {('MALE', 'Head_A.nif', True), ('MALE', 'Head_B.nif', True),
                                ('MALE', 'Tail.nif', False), ('FEMALE', 'Head_F.nif', True)},
                        "every addon of every head armor, nested lists too, by NPC sex")

        rep = R.Report()
        R.check_crowd_heads(rep, [d], models)
        fails = [f"{m} {dt}" for lv, _a, m, dt in rep.findings if lv == R.FAIL]
        assert TT.is_eq(len(fails), 3, f"three problems: {fails}")
        missing_tex = [f for f in fails if 'head_normal.dds' in f]
        assert TT.is_true(len(missing_tex) == 1 and '(3 crowd models)' in missing_tex[0],
                          f"one finding for a texture three models share: {missing_tex}")
        assert TT.is_true(any('face rig' in f and 'Head_B_faceBones' in f for f in fails),
                          f"a companion skinned to face bones fails: {fails}")
        assert TT.is_true(any('not on disk' in f and 'Head_F.nif' in f for f in fails),
                          f"a missing female head model fails: {fails}")
        assert TT.is_true(not any('vanilla_metal' in f for _l, _a, m, dt in rep.findings
                                  for f in [f"{m} {dt}"]),
                          "a texture in a BA2 is vanilla's: not reported")


def TEST_SF_RACECHECK_UNWEIGHTED():
    """sf_racecheck fails a crowd head whose mesh -- its own or its _faceBones companion's -- has
    vertices with no skin weight."""
    import tempfile
    import sf_racecheck as R
    with tempfile.TemporaryDirectory() as d:
        rel = _unweighted_crowd_head(d)
        rep = R.Report()
        R.check_crowd_heads(rep, [d], {('FEMALE', rel): {'head': True, 'armors': {'Head'}}})
        hits = [f"{m} {dt}" for lv, _a, m, dt in rep.findings if lv == R.FAIL and 'skin weight' in m]
        assert TT.is_eq(len(hits), 1, f"one finding: {hits}")
        assert TT.is_true('2 of 5' in hits[0], f"says how many: {hits[0]}")


def TEST_SF_RACECHECK_OFFICIAL_PLUGINS():
    """sf_racecheck loads every official plugin the game does, in xEdit's order.

    The list is xEdit's wbOfficialDLC (wbDefinitionsSF1.pas). Ours was a copy from before
    SFBGS00D, SFBGS047, SFBGS050 and BlueprintShips-SFBGS050 joined it. SFBGS047 is light, so
    the plugin builder counted one light plugin too few ahead of FSFNPC_Fox.esm and wrote
    FE006800 to the batch file where the game has FE007800 (Bad Dog, 2026-10-20)."""
    import tempfile
    import sf_racecheck

    xedit = ['ShatteredSpace.esm', 'Constellation.esm', 'OldMars.esm', 'SFBGS003.esm',
             'SFBGS004.esm', 'SFBGS006.esm', 'SFBGS007.esm', 'SFBGS008.esm', 'SFBGS00D.esm',
             'SFBGS047.esm', 'SFBGS050.esm', 'BlueprintShips-Starfield.esm',
             'BlueprintShips-SFBGS050.esm']
    with tempfile.TemporaryDirectory() as d:
        for name in ['Starfield.esm'] + xedit + ['FSFNPC_Fox.esm']:
            open(os.path.join(d, name), 'wb').close()
        plugins_txt = os.path.join(d, 'Plugins.txt')
        with open(plugins_txt, 'w') as f:
            f.write('# comment\n*FSFNPC_Fox.esm\n')
        order = sf_racecheck.load_order_names([d], plugins_txt=plugins_txt, ccc_file='')
    assert TT.is_eq(order, ['Starfield.esm'] + xedit + ['FSFNPC_Fox.esm'],
                    "the game's own plugins in xEdit's order, then Plugins.txt's")


def TEST_SF_RACECHECK_LOAD_ORDER():
    """sf_racecheck reads a whole load order, and the latest override of a record wins.

    Two ways to say what to load:
      * --plugin P: P and every master it needs, RECURSIVELY. A patch that names only the mod
        as its master still needs the mod's own master, or nothing the mod overrides resolves.
      * no --plugin: the game's active load order from Plugins.txt, implicit masters first.

    And every lookup -- --race included -- goes by the winning override across that whole
    order. Before this, the race had to live in --plugin itself, so a player plugin that only
    overrides a race defined elsewhere could not be checked at all.

    The plugins are tiny ones built here with esplib: a race in a master, overridden by a mod,
    then by a second mod later in the load order. Each copy marks itself in FCTP. They are
    written in Fallout 4's record format because esplib has no Starfield writer; this test is
    about load order and overrides, which work the same way, not about record layouts.
    """
    import tempfile
    import sf_racecheck
    from esplib import Plugin, Record
    from esplib.utils import FormID

    def write(d, name, masters, race_mark, is_esm=False, extra=None):
        p = Plugin.new_plugin(os.path.join(d, name), masters=masters, game='fo4', is_esm=is_esm)
        if race_mark is not None:
            if masters:
                # An override: the race's formID in its master's index slot (master 0).
                rec = Record('RACE', FormID(0x000800))
                rec.add_subrecord('EDID', 'RCTestRace')
                p.add_record(rec)
            else:
                rec = p.new_record('RACE', 'RCTestRace', form_id=0x800)
            rec.add_subrecord('FCTP', race_mark.encode('cp1252') + b'\0')
        if extra:
            extra(p)
        p.save_as(os.path.join(d, name))

    def mark(rec):
        return sf_racecheck.text(rec, 'FCTP')

    with tempfile.TemporaryDirectory() as d:
        write(d, 'RCMaster.esm', [], 'master', is_esm=True)
        write(d, 'RCMod.esm', ['RCMaster.esm'], 'mod', is_esm=True)
        # The patch names ONLY the mod -- RCMaster must be found through RCMod's header.
        write(d, 'RCPatch.esp', ['RCMod.esm'], None,
              extra=lambda p: p.new_record('GLOB', 'RCPatchMarker'))
        write(d, 'RCOther.esp', ['RCMaster.esm'], 'other')

        # --- --plugin: the plugin and its masters, recursively, masters first ----------
        order = sf_racecheck.load_order_names([d], plugin='RCPatch.esp')
        assert TT.is_eq(order, ['RCMaster.esm', 'RCMod.esm', 'RCPatch.esp'],
                        "the patch's masters, found recursively")
        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [d], order)
        race = sf_racecheck.find_race(plugins, 'RCTestRace')
        assert race is not None, "a race defined in a master is found by EDID"
        assert TT.is_eq(mark(race), 'mod', "the latest override in this order wins")

        # --- no --plugin: the active load order from Plugins.txt -------------------------
        txt = os.path.join(d, 'Plugins.txt')
        with open(txt, 'w', encoding='utf-8') as f:
            f.write("# a comment\n*RCMaster.esm\n*RCMod.esm\nRCDisabled.esp\n"
                    "*RCPatch.esp\n*RCOther.esp\n")
        order = sf_racecheck.load_order_names([d], plugins_txt=txt)
        assert TT.is_eq(order[0], 'Starfield.esm', "the implicit master leads")
        assert TT.is_eq(order[1:], ['RCMaster.esm', 'RCMod.esm', 'RCPatch.esp', 'RCOther.esp'],
                        "active plugins in Plugins.txt order; inactive ones left out")
        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [d], order)
        race = sf_racecheck.find_race(plugins, 'RCTestRace')
        assert TT.is_eq(mark(race), 'other', "the last plugin to override the race wins")

        # Every winning RACE, once each, however many plugins override it.
        races = sf_racecheck.winning_records(plugins, 'RACE')
        assert TT.is_eq([mark(r) for r in races], ['other'], "one winner per record")

        # CONTROL: an EDID nobody defines is not found.
        assert sf_racecheck.find_race(plugins, 'NoSuchRace') is None, "unknown race -> None"


def TEST_SF_RACECHECK_AVM_GROUPS():
    """sf_racecheck checks every AVMD group a mod defines or overrides: each entry of a Complex
    group must name a group that exists, and each texture a Simple group names must exist.

    These are global lists found by name, so a broken entry fails silently for everyone. Bad
    Dog's override of ComplexGroup_PostBlendFaceCustomizationLayers pointed the Dermaesthetic
    slot at SimpleGroup_FSFFoxDermaesthetic, which no plugin defines.

    Vanilla ships 4 of the stack's 26 entries unresolvable (TattooColorMap, ...), so an entry
    the same group's vanilla copy also can't resolve is not the mod's fault: noted, not failed.
    Textures only vanilla's own records name are in BA2s and aren't looked for."""
    import tempfile
    import sf_racecheck as R
    from esplib import Plugin

    TEX = 'textures/actors/rctest/present_color.dds'

    def group(p, edid, kind, name, entries):
        rec = p.new_record('AVMD', edid)
        rec.add_subrecord('MNAM', kind.to_bytes(4, 'little'))
        rec.add_subrecord('TNAM', name.encode() + b'\0')
        for key, target in entries:
            rec.add_subrecord('LNAM', key.encode() + b'\0')
            if target is not None:
                rec.add_subrecord('VNAM', target.encode() + b'\0')

    def findings(rep, level):
        return [m + ' ' + str(d) for lv, _a, m, d in rep.findings if lv == level]

    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, *TEX.split('/')[:-1]))
        open(os.path.join(d, *TEX.split('/')), 'wb').close()

        base = Plugin.new_plugin(os.path.join(d, 'RCBase.esm'), masters=[], game='fo4',
                                 is_esm=True)
        group(base, 'SimpleGroup_Dermaesthetic', R.AVM_SIMPLE, 'Dermaesthetic',
              [('derm_vanilla', 'textures/actors/human/in_a_ba2_color.dds')])
        group(base, 'ComplexGroup_Stack', R.AVM_COMPLEX, 'Stack',
              [('Dermaesthetic', 'SimpleGroup_Dermaesthetic'),
               ('TattooTint', 'SimpleGroup_TattooTint')])           # broken in "vanilla" too
        base.save_as(os.path.join(d, 'RCBase.esm'))

        mod = Plugin.new_plugin(os.path.join(d, 'RCMod.esm'), masters=['RCBase.esm'],
                                game='fo4', is_esm=True)
        group(mod, 'ComplexGroup_Stack', R.AVM_COMPLEX, 'Stack',     # new, so it shadows (warned)
              [('Dermaesthetic', 'SimpleGroup_FoxDermaesthetic'),     # the mod's own break
               ('TattooTint', 'SimpleGroup_TattooTint'),
               ('Complexion1', None)])                                # no VNAM: by LNAM
        group(mod, 'SimpleGroup_Complexion1', R.AVM_SIMPLE, 'Complexion1',
              [('present', TEX), ('gone', 'textures/actors/rctest/gone_color.dds'),
               ('vanilla_path', 'textures/actors/human/in_a_ba2_color.dds')])
        group(mod, 'ComplexGroup_Good', R.AVM_COMPLEX, 'Good',
              [('a', 'SimpleGroup_Complexion1'), ('b', 'SimpleGroup_Dermaesthetic')])
        mod.save_as(os.path.join(d, 'RCMod.esm'))

        rep = R.Report()
        plugins = R.load_plugins(rep, [d], ['RCBase.esm', 'RCMod.esm'])
        official = {'rcbase.esm'}
        own = [r for r in R.winning_records(plugins, 'AVMD') if R.plugin_name(r) not in official]
        r = R.Report()
        R.check_avm_groups(r, [d], plugins, own, official)

        fails = findings(r, R.FAIL)
        assert TT.is_eq(len(fails), 2, f"two problems the mod made: {fails}")
        assert TT.is_true(any('SimpleGroup_FoxDermaesthetic' in f and 'Stack' in f
                              and 'SimpleGroup_Dermaesthetic' in f for f in fails),
                          f"the broken stack entry, and what vanilla has there: {fails}")
        assert TT.is_true(any('gone_color.dds' in f for f in fails),
                          f"the Simple group's missing texture: {fails}")
        allfound = ' '.join(findings(r, R.FAIL) + findings(r, R.WARN))
        assert TT.is_true('TattooTint' not in allfound,
                          "an entry vanilla's copy can't resolve either is not the mod's fault")
        assert TT.is_true('in_a_ba2' not in allfound, "a texture vanilla names is in a BA2")
        assert TT.is_true('Good' not in allfound, "a group whose entries all resolve is clean")


def TEST_SF_RACECHECK_AVM_NEW_RECORD_SHADOWING_VANILLA():
    """A mod's NEW AVMD record with a vanilla group's EDID, or its kind and name, doesn't replace
    it: the game keeps using vanilla's. Found 12-04: FSFPlayer_FOX's Modulation_ComplexionMask1 and
    Modulation_CHARGEN_ComplexionMask1 were new records, and chargen offered vanilla's human
    colours; the hyena and wolf plugins override vanilla's records. An override is fine, and so
    is a new group with a name of its own."""
    import tempfile
    import sf_racecheck as R
    from esplib import Plugin

    def group(p, edid, kind, name):
        rec = p.new_record('AVMD', edid)
        rec.add_subrecord('MNAM', kind.to_bytes(4, 'little'))
        rec.add_subrecord('TNAM', name.encode() + b'\0')
        rec.add_subrecord('LNAM', b'Black\0')
        rec.add_subrecord('NNAM', b'\xfa\x05\x05\x05')
        return rec

    with tempfile.TemporaryDirectory() as d:
        base = Plugin.new_plugin(os.path.join(d, 'RCBase.esm'), masters=[], game='fo4', is_esm=True)
        mod1 = group(base, 'Modulation_ComplexionMask1', R.AVM_MODULATION, 'ComplexionMask1')
        group(base, 'Modulation_Complexion1', R.AVM_MODULATION, 'Complexion1')
        group(base, 'SimpleGroup_HairFollicleMask_AVMDEXT', R.AVM_SIMPLE, 'HairFollicleMask_AVMDEXT')
        base.save_as(os.path.join(d, 'RCBase.esm'))
        mod = Plugin.new_plugin(os.path.join(d, 'RCMod.esm'), masters=['RCBase.esm'], game='fo4', is_esm=True)
        group(mod, 'Modulation_ComplexionMask1', R.AVM_MODULATION, 'ComplexionMask1')   # new: shadows
        group(mod, 'Modulation_Odd', R.AVM_MODULATION, 'Complexion1')                   # new: same kind+name
        group(mod, 'Modulation_FoxOwn', R.AVM_MODULATION, 'FoxOwn')                     # new, its own name
        # An _AVMDEXT group extends the group it's named for; several plugins each add one (Shattered
        # Space's HairFollicleMask_AVMDEXT, FSF.esm's), and it works in game.
        group(mod, 'SimpleGroup_FSFHairFollicleMask_AVMDEXT', R.AVM_SIMPLE, 'HairFollicleMask_AVMDEXT')
        over = mod1.copy()                                                              # an override
        mod.add_record(over)
        mod.save_as(os.path.join(d, 'RCMod.esm'))

        rep = R.Report()
        plugins = R.load_plugins(rep, [d], ['RCBase.esm', 'RCMod.esm'])
        official = {'rcbase.esm'}
        own = [r for r in R.winning_records(plugins, 'AVMD') if R.plugin_name(r) not in official]
        r = R.Report()
        R.check_avm_groups(r, [d], plugins, own, official)
        warns = [m for lv, a, m, _d in r.findings if lv == R.WARN and a == 'tint groups']
        assert TT.is_eq(sorted(warns), sorted([
            "Modulation_ComplexionMask1 (rcmod.esm): a new record with vanilla's EditorID "
            "Modulation_ComplexionMask1 -- the game keeps using vanilla's",
            "Modulation_Odd (rcmod.esm): a new Modulation group named Complexion1, as vanilla's "
            "Modulation_Complexion1 is -- the game keeps using vanilla's"]), str(r.findings))


def TEST_SF_RACECHECK_AVM_VNAM_IS_EDID():
    """A Complex entry's VNAM names its target group by EDITOR ID, not by '<Kind>_' + TNAM.

    Vanilla can't tell the two apart: its EDIDs are always '<Kind>_' + TNAM where anything points
    at them. Bad Dog's fox dermaesthetic filter pointed at SimpleGroup_..._SkinTone1..9 -- the
    TNAMs -- while the groups' EDIDs were zero-padded ...SkinTone01..09. In game, tones 2-10
    had no dermaesthetic options at all, while 1 and 11-13 (whose EDIDs matched) did; pointing
    the filter at the EDIDs fixed every tone. sf_racecheck passed it, resolving by TNAM."""
    import tempfile
    import sf_racecheck as R
    from esplib import Plugin

    def group(p, edid, kind, name, entries):
        rec = p.new_record('AVMD', edid)
        rec.add_subrecord('MNAM', kind.to_bytes(4, 'little'))
        rec.add_subrecord('TNAM', name.encode() + b'\0')
        for key, target in entries:
            rec.add_subrecord('LNAM', key.encode() + b'\0')
            rec.add_subrecord('VNAM', target.encode() + b'\0')

    with tempfile.TemporaryDirectory() as d:
        p = Plugin.new_plugin(os.path.join(d, 'RCMod.esm'), masters=[], game='fo4', is_esm=True)
        group(p, 'SimpleGroup_chargen_FoxDermTone0', R.AVM_SIMPLE, 'chargen_FoxDermTone0', [])
        group(p, 'SimpleGroup_chargen_FoxDermTone01', R.AVM_SIMPLE, 'chargen_FoxDermTone1', [])
        group(p, 'ComplexGroup_Chargen_Dermaesthetic', R.AVM_COMPLEX, 'Chargen_Dermaesthetic',
              [('chargen_DermaestheticSkinTone0', 'SimpleGroup_chargen_FoxDermTone0'),
               ('chargen_DermaestheticSkinTone1', 'SimpleGroup_chargen_FoxDermTone1')])  # TNAM
        p.save_as(os.path.join(d, 'RCMod.esm'))

        rep = R.Report()
        plugins = R.load_plugins(rep, [d], ['RCMod.esm'])
        avm = R.avm_index(plugins)
        filt = avm[(R.AVM_COMPLEX, 'Chargen_Dermaesthetic')]

        kids = R.complex_children(filt, avm)
        assert TT.is_eq(kids['chargen_DermaestheticSkinTone0'].editor_id,
                        'SimpleGroup_chargen_FoxDermTone0', "EDID == <Kind>_TNAM resolves")
        assert TT.is_true(kids['chargen_DermaestheticSkinTone1'] is None,
                          "a VNAM naming only the target's TNAM resolves to nothing")

        r = R.Report()
        R.check_avm_groups(r, [d], plugins, R.winning_records(plugins, 'AVMD'), set())
        fails = [m + ' ' + str(det) for lv, _a, m, det in r.findings if lv == R.FAIL]
        assert TT.is_eq(len(fails), 1, f"one broken filter entry: {fails}")
        assert TT.is_true('chargen_DermaestheticSkinTone1' in fails[0]
                          and 'SimpleGroup_chargen_FoxDermTone01' in fails[0],
                          f"names the entry and the EDID it should use: {fails}")


def TEST_SF_RACECHECK_FACE_TEXTURE_SIZES():
    """sf_racecheck fails a face whose textures aren't all one size.

    The creator re-composites the face whenever a tint layer changes, from the race's FCTP base
    maps and the tint options the stack's slots offer. Bad Dog, in game 2026-10-18: base maps
    and overlays at mixed sizes turned the face black on the first dermaesthetic change; all at
    1024 worked, and all at 2048 worked too. So the rule is one size, any size -- vanilla's are
    all 1024 only because they match. An option in a stack slot's Chargen_ twin counts too."""
    import struct
    import tempfile
    import sf_racecheck as R
    from esplib import Plugin

    FCTP = 'actors/rc/faces/chargen'

    def dds(d, rel, size):
        path = os.path.join(d, *rel.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        head = bytearray(128)
        head[:4] = b'DDS '
        struct.pack_into('<5I', head, 4, 124, 0, size, size, 0)    # size, flags, height, width
        open(path, 'wb').write(bytes(head))

    def group(p, edid, kind, name, entries):
        rec = p.new_record('AVMD', edid)
        rec.add_subrecord('MNAM', kind.to_bytes(4, 'little'))
        rec.add_subrecord('TNAM', name.encode() + b'\0')
        for key, target in entries:
            rec.add_subrecord('LNAM', key.encode() + b'\0')
            rec.add_subrecord('VNAM', target.encode() + b'\0')

    def run(d, derm_size, chargen_size):
        for m in ('sk0_color', 'normal', 'rough', 'ao'):
            dds(d, f'textures/{FCTP}/male_rc_md1_{m}.dds', 2048)
        dds(d, 'textures/actors/rc/derm/a_derm_color.dds', derm_size)
        dds(d, 'textures/actors/rc/derm/b_derm_color.dds', chargen_size)
        p = Plugin.new_plugin(os.path.join(d, 'RCFace.esm'), masters=[], game='fo4', is_esm=True)
        group(p, 'ComplexGroup_Stack', R.AVM_COMPLEX, R.STACK_TNAM,
              [('Dermaesthetic', 'SimpleGroup_Dermaesthetic')])
        group(p, 'SimpleGroup_Dermaesthetic', R.AVM_SIMPLE, 'Dermaesthetic',
              [('a', 'textures/actors/rc/derm/a_derm_color.dds')])
        group(p, 'SimpleGroup_Chargen_Dermaesthetic', R.AVM_SIMPLE, 'Chargen_Dermaesthetic',
              [('b', 'textures/actors/rc/derm/b_derm_color.dds')])
        p.save_as(os.path.join(d, 'RCFace.esm'))
        plugins = R.load_plugins(R.Report(), [d], ['RCFace.esm'])
        rep = R.Report()
        R.check_face_texture_sizes(rep, [d], FCTP, R.avm_index(plugins))
        return rep

    with tempfile.TemporaryDirectory() as d:
        rep = run(d, 2048, 2048)
        assert TT.is_eq([f for f in rep.findings if f[0] == R.FAIL], [],
                        "base maps and options all 2048: clean")
    with tempfile.TemporaryDirectory() as d:
        rep = run(d, 4096, 2048)
        fails = [m + ' ' + str(dt) for lv, _a, m, dt in rep.findings if lv == R.FAIL]
        assert TT.is_eq(len(fails), 1, f"a 4096 dermaesthetic among 2048 base maps: {fails}")
        assert TT.is_true("SimpleGroup_Dermaesthetic (" in fails[0] and '4096' in fails[0]
                          and '2048' in fails[0],
                          f"names the group, its size, and the face maps' size: {fails}")
    with tempfile.TemporaryDirectory() as d:
        rep = run(d, 2048, 1024)
        fails = [m + ' ' + str(dt) for lv, _a, m, dt in rep.findings if lv == R.FAIL]
        assert TT.is_true(fails and 'SimpleGroup_Chargen_Dermaesthetic' in fails[0],
                          f"an option offered only through the Chargen_ twin counts: {fails}")
    with tempfile.TemporaryDirectory() as d:
        dds(d, f'textures/{FCTP}/female_rc_md1_normal.dds', 1024)
        rep = run(d, 2048, 2048)
        fails = [m + ' ' + str(dt) for lv, _a, m, dt in rep.findings if lv == R.FAIL]
        assert TT.is_true(any('FCTP' in f and 'normal' in f for f in fails),
                          f"the race's own face maps must agree with each other: {fails}")


def TEST_SF_RACECHECK_FOLLICLE_MASK():
    """sf_racecheck checks that a hair or beard head part's NAM3 mask resolves to a texture.

    NAM3 is not a filename. It is a KEY: the Simple AVMD group `HairFollicleMask` (hair, PNAM
    3) or `BeardFollicleMask` (facial hair, PNAM 4) lists `LNAM key / VNAM texture path`
    pairs, and the engine looks the part's NAM3 up there. A mask that's only a .dds on disk
    -- however vanilla-like its folder and name -- does nothing. That's how FSFFox's
    `JawRuff_mask` silently failed.

    Vanilla extends a group without overriding it: Shattered Space adds a separate Simple
    group `HairFollicleMask_AVMDEXT`, and its DLC hair parts' keys resolve ONLY there. So
    `<group>_AVMDEXT` counts as part of the group.

    Measured over every vanilla hair/beard part: 115 NAM3 keys, all exact-case matches, all
    in the group for their part type. Eyebrows (PNAM 6) use NAM3 for a colour group instead,
    and are left alone.
    """
    import tempfile
    import sf_racecheck
    from esplib import Plugin

    HAIR, BEARD, BROW = 3, 4, 6
    MASK_REL = 'textures/actors/rctest/scalp/present_mask.dds'

    def group(p, edid, name, entries):
        rec = p.new_record('AVMD', edid)
        rec.add_subrecord('MNAM', (1).to_bytes(4, 'little'))      # Simple
        rec.add_subrecord('TNAM', name.encode() + b'\0')
        for key, path in entries:
            rec.add_subrecord('LNAM', key.encode() + b'\0')
            rec.add_subrecord('VNAM', path.encode() + b'\0')

    def part(p, edid, pnam, nam3):
        rec = p.new_record('HDPT', edid)
        rec.add_subrecord('PNAM', pnam.to_bytes(4, 'little'))
        if nam3 is not None:
            rec.add_subrecord('NAM3', nam3.encode() + b'\0')

    def findings(rep, level):
        return [(m, d) for lv, _area, m, d in rep.findings if lv == level]

    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, *MASK_REL.split('/')[:-1]))
        open(os.path.join(d, *MASK_REL.split('/')), 'wb').close()

        p = Plugin.new_plugin(os.path.join(d, 'RCHair.esm'), masters=[], game='fo4',
                              is_esm=True)
        group(p, 'SimpleGroup_HairFollicleMask', 'HairFollicleMask',
              [('Hair_Present_Mask', MASK_REL), ('Hair_Missing_Mask', 'textures/rctest/gone.dds'),
               ('Hair_WrongGroup_Mask', MASK_REL)])
        group(p, 'SimpleGroup_BeardFollicleMask_AVMDEXT', 'BeardFollicleMask_AVMDEXT',
              [('Beard_Ext_Mask', MASK_REL)])
        part(p, 'RCHairGood', HAIR, 'Hair_Present_Mask')
        part(p, 'RCBeardViaExt', BEARD, 'Beard_Ext_Mask')
        part(p, 'RCHairNoFile', HAIR, 'Hair_Missing_Mask')
        part(p, 'RCBeardWrongGroup', BEARD, 'Hair_WrongGroup_Mask')
        part(p, 'RCBeardUnlisted', BEARD, 'JawRuff_mask')
        part(p, 'RCHairCase', HAIR, 'hair_present_mask')
        part(p, 'RCHairNone', HAIR, ' NONE')
        part(p, 'RCHairNoNam3', HAIR, None)
        part(p, 'RCBrow', BROW, 'EyebrowColor')
        p.save_as(os.path.join(d, 'RCHair.esm'))

        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [d], ['RCHair.esm'])
        avm = sf_racecheck.avm_index(plugins)
        parts = {h.editor_id: h for h in sf_racecheck.winning_records(plugins, 'HDPT')}

        def check(edid):
            r = sf_racecheck.Report()
            sf_racecheck.check_follicle_mask(r, [d], parts[edid], avm, official=set())
            return r

        r = check('RCHairGood')
        assert TT.is_eq(findings(r, sf_racecheck.FAIL) + findings(r, sf_racecheck.WARN), [],
                        "a hair key in HairFollicleMask with its texture on disk is clean")
        r = check('RCBeardViaExt')
        assert TT.is_eq(findings(r, sf_racecheck.FAIL) + findings(r, sf_racecheck.WARN), [],
                        "a beard key found only in BeardFollicleMask_AVMDEXT resolves")

        r = check('RCBeardUnlisted')
        fails = findings(r, sf_racecheck.FAIL)
        assert TT.is_eq(len(fails), 1, "a NAM3 key no group lists is a FAIL")
        assert 'JawRuff_mask' in fails[0][0] and 'BeardFollicleMask' in str(fails[0]), \
            f"the failure names the key and the group to add it to: {fails}"

        r = check('RCBeardWrongGroup')
        fails = findings(r, sf_racecheck.FAIL)
        assert TT.is_eq(len(fails), 1, "a beard key listed only in the HAIR group is a FAIL")
        assert 'HairFollicleMask' in str(fails[0]), \
            f"the failure says where the key actually is: {fails}"

        r = check('RCHairNoFile')
        fails = findings(r, sf_racecheck.FAIL)
        assert TT.is_eq(len(fails), 1, "a mod's mask entry pointing at a missing file is a FAIL")
        assert 'textures/rctest/gone.dds' in str(fails[0]), f"names the missing path: {fails}"

        r = check('RCHairCase')
        assert TT.is_eq(len(findings(r, sf_racecheck.FAIL)), 0, "case-only match isn't a FAIL")
        assert TT.is_eq(len(findings(r, sf_racecheck.WARN)), 1,
                        "but vanilla always matches case exactly, so it's a WARN")

        for edid in ('RCHairNone', 'RCHairNoNam3', 'RCBrow'):
            r = check(edid)
            assert TT.is_eq(r.findings, [], f"{edid}: no mask to check, nothing reported")

    # CONTROL, on the real game: every vanilla hair and beard part resolves, the Shattered
    # Space ones through HairFollicleMask_AVMDEXT. Vanilla textures are in BA2s, so the
    # official plugins' entries are not looked for on disk.
    if os.path.exists(os.path.join(TT.SF_DATA, 'Starfield.esm')):
        order = ['Starfield.esm'] + sf_racecheck.OFFICIAL_MASTERS
        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [TT.SF_DATA], order)
        avm = sf_racecheck.avm_index(plugins)
        official = sf_racecheck.official_plugins(order)
        checked = 0
        for h in sf_racecheck.winning_records(plugins, 'HDPT'):
            r = sf_racecheck.Report()
            sf_racecheck.check_follicle_mask(r, [TT.SF_DATA], h, avm, official)
            assert TT.is_eq(findings(r, sf_racecheck.FAIL) + findings(r, sf_racecheck.WARN),
                            [], f"vanilla {h.editor_id} is clean")
            checked += bool(r.findings)
        assert TT.is_ge(checked, 115, "every vanilla hair/beard mask was actually checked")


def TEST_SF_RACECHECK_COLOR_KEYS():
    """sf_racecheck checks a hair or beard colour group's keys against the vanilla colour names.

    A part's NAM2 names a Simple AVMD group of colours. Bad Dog's fox beard group had White,
    Platinum and Aqua: the first two rendered, Aqua rendered black. Changing its path from
    backslashes to forward slashes did nothing; renaming the key to AquaPurple fixed it, with
    the same texture. Platinum points at his own texture, so the key matters and the texture
    doesn't. Vanilla's Modulation_FacialHair_Shared is the reference list.
    """
    import tempfile
    import sf_racecheck
    from esplib import Plugin

    HAIR, BEARD, BROW = 3, 4, 6
    TEX = 'textures/rctest/colour.dds'

    def simple(p, name, keys):
        rec = p.new_record('AVMD', 'SimpleGroup_' + name)
        rec.add_subrecord('MNAM', (1).to_bytes(4, 'little'))
        rec.add_subrecord('TNAM', name.encode() + b'\0')
        for key in keys:
            rec.add_subrecord('LNAM', key.encode() + b'\0')
            rec.add_subrecord('VNAM', TEX.encode() + b'\0')

    def part(p, edid, pnam, nam2):
        rec = p.new_record('HDPT', edid)
        rec.add_subrecord('PNAM', pnam.to_bytes(4, 'little'))
        rec.add_subrecord('NAM2', nam2.encode() + b'\0')

    def findings(rep, level):
        return [(m, d) for lv, _area, m, d in rep.findings if lv == level]

    with tempfile.TemporaryDirectory() as d:
        p = Plugin.new_plugin(os.path.join(d, 'RCColor.esm'), masters=[], game='fo4', is_esm=True)
        mod = p.new_record('AVMD', 'Modulation_FacialHair_Shared')
        mod.add_subrecord('MNAM', (3).to_bytes(4, 'little'))
        mod.add_subrecord('TNAM', b'FacialHair_Shared\0')
        for key in ('White', 'Platinum', 'AquaPurple'):
            mod.add_subrecord('LNAM', key.encode() + b'\0')
            mod.add_subrecord('NNAM', (0).to_bytes(4, 'little'))
        simple(p, 'RCBeardGood', ['White', 'Platinum', 'AquaPurple'])
        simple(p, 'RCBeardBad', ['White', 'Platinum', 'Aqua'])
        simple(p, 'RCHairBad', ['Mauve'])
        simple(p, 'RCBeardCase', ['aquapurple'])
        simple(p, 'RCBrowOdd', ['Mauve'])
        part(p, 'RCGood', BEARD, 'RCBeardGood')
        part(p, 'RCBad1', BEARD, 'RCBeardBad')
        part(p, 'RCBad2', BEARD, 'RCBeardBad')
        part(p, 'RCHair', HAIR, 'RCHairBad')
        part(p, 'RCCase', BEARD, 'RCBeardCase')
        part(p, 'RCBrow', BROW, 'RCBrowOdd')
        part(p, 'RCNoGroup', BEARD, 'RCNoSuchGroup')
        p.save_as(os.path.join(d, 'RCColor.esm'))

        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [d], ['RCColor.esm'])
        avm = sf_racecheck.avm_index(plugins)
        parts = {h.editor_id: h for h in sf_racecheck.winning_records(plugins, 'HDPT')}

        def check(*edids, index=avm, official=frozenset()):
            r = sf_racecheck.Report()
            sf_racecheck.check_color_keys(r, [parts[e] for e in edids], index, official)
            return r

        r = check('RCGood')
        assert TT.is_eq(findings(r, sf_racecheck.FAIL) + findings(r, sf_racecheck.WARN), [],
                        "a group using only listed keys is clean")

        r = check('RCBad1', 'RCBad2')
        fails = findings(r, sf_racecheck.FAIL)
        assert TT.is_eq(len(fails), 1, "a bad key is reported once, however many parts share it")
        assert "'Aqua'" in fails[0][0] and 'RCBeardBad' in fails[0][0], \
            f"the failure names the key and the group: {fails}"
        assert 'Modulation_FacialHair_Shared' in str(fails[0]), f"names the list: {fails}"
        assert 'RCBad1' in str(fails[0]) and 'RCBad2' in str(fails[0]), f"names the parts: {fails}"

        r = check('RCHair')
        assert TT.is_eq(len(findings(r, sf_racecheck.FAIL)), 1, "hair uses the same list")

        r = check('RCCase')
        assert TT.is_eq(len(findings(r, sf_racecheck.FAIL)), 0, "case-only match isn't a FAIL")
        assert TT.is_eq(len(findings(r, sf_racecheck.WARN)), 1, "but it is a WARN")

        r = check('RCBrow')
        assert TT.is_eq(r.findings, [], "eyebrows aren't covered")

        r = check('RCBad1', official={'rccolor.esm'})
        assert TT.is_eq(findings(r, sf_racecheck.FAIL), [], "the game's own groups aren't judged")

        r = check('RCNoGroup')
        warns = findings(r, sf_racecheck.WARN)
        assert TT.is_eq(len(warns), 1, "a NAM2 naming no Simple group can't be checked: WARN")
        assert 'RCNoSuchGroup' in warns[0][0], f"the warning names the group: {warns}"

        without = {k: v for k, v in avm.items() if k[0] != sf_racecheck.AVM_MODULATION}
        r = check('RCBad1', 'RCHair', index=without)
        assert TT.is_eq(findings(r, sf_racecheck.FAIL), [], "no reference list, nothing to fail")
        assert TT.is_eq(len(findings(r, sf_racecheck.WARN)), 1, "says so once")

    # CONTROL, on the real game: every vanilla hair and beard part's group passes, judged as if
    # it were a mod's.
    if os.path.exists(os.path.join(TT.SF_DATA, 'Starfield.esm')):
        order = ['Starfield.esm'] + sf_racecheck.OFFICIAL_MASTERS
        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [TT.SF_DATA], order)
        avm = sf_racecheck.avm_index(plugins)
        r = sf_racecheck.Report()
        sf_racecheck.check_color_keys(r, sf_racecheck.winning_records(plugins, 'HDPT'), avm, set())
        assert TT.is_eq(findings(r, sf_racecheck.FAIL) + findings(r, sf_racecheck.WARN), [],
                        "vanilla hair and beard colour groups are clean")
        assert TT.is_ge(len(findings(r, sf_racecheck.OK)), 9, "vanilla groups were really checked")


def TEST_SF_RACECHECK_PART_MORPHS():
    """sf_racecheck checks every head part's morphs, not just the face's.

    A morph.dat whose keys are all empty has zero records and crashes the CK
    (MorphRenderPass "invalid buffers"); FSFFox_Ruff01 shipped one and nothing caught it, because
    only the race's Face part was checked. Some empty keys among real ones are normal on a
    beard or hair (vanilla beards have 9+), so those aren't reported.
    """
    import tempfile
    import sf_racecheck
    from esplib import Plugin
    from pyn.sf_morph import MorphFile

    BEARD, FACE = 4, 1

    def morph(d, rel, names, deltas):
        full = os.path.join(d, *rel.split('\\'))
        os.makedirs(full)
        MorphFile.from_deltas(names, 4, deltas).to_file(os.path.join(full, 'morph.dat'))

    def part(p, edid, pnam, chargen=None, perf=None):
        rec = p.new_record('HDPT', edid)
        rec.add_subrecord('PNAM', pnam.to_bytes(4, 'little'))
        if chargen or perf:
            m = p.new_record('MRPH', edid + 'Morph')
            if chargen:
                m.add_subrecord('TCMP', chargen.encode() + b'\0')
            if perf:
                m.add_subrecord('TMPP', perf.encode() + b'\0')
            rec.add_subrecord('MNAM', m.form_id.value.to_bytes(4, 'little'))

    def findings(rep, level):
        return [(m, dt) for lv, _area, m, dt in rep.findings if lv == level]

    real = {'jawOpen': {0: (0.0, 0.0, 1.0)}}
    with tempfile.TemporaryDirectory() as d:
        morph(d, 'Meshes\\Morphs\\RC\\chargen\\Empty', ['Overweight', 'Thin'], {})
        morph(d, 'Meshes\\Morphs\\RC\\performance\\Partial', ['jawOpen', 'lipPress'], real)
        morph(d, 'Meshes\\Morphs\\RC\\chargen\\Partial', ['Overweight', 'Thin'],
              {'Thin': {1: (1.0, 0.0, 0.0)}})
        os.makedirs(os.path.join(d, 'Meshes', 'Morphs', 'RC', 'chargen', 'NoDat'))

        p = Plugin.new_plugin(os.path.join(d, 'RCMorph.esm'), masters=[], game='fo4',
                              is_esm=True)
        part(p, 'RCRuffEmpty', BEARD, chargen='Meshes\\Morphs\\RC\\chargen\\Empty',
             perf='Meshes\\Morphs\\RC\\performance\\Partial')
        part(p, 'RCRuffPartial', BEARD, chargen='Meshes\\Morphs\\RC\\chargen\\Partial',
             perf='Meshes\\Morphs\\RC\\performance\\Partial')
        part(p, 'RCRuffNoDat', BEARD, chargen='Meshes\\Morphs\\RC\\chargen\\NoDat')
        part(p, 'RCRuffNoMorph', BEARD)
        part(p, 'RCFace', FACE, chargen='Meshes\\Morphs\\RC\\chargen\\Empty')
        p.save_as(os.path.join(d, 'RCMorph.esm'))

        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [d], ['RCMorph.esm'])
        parts = {h.editor_id: h for h in sf_racecheck.winning_records(plugins, 'HDPT')}

        def check(edid):
            r = sf_racecheck.Report()
            sf_racecheck.check_part_morphs(r, [d], parts[edid], plugins)
            return r

        r = check('RCRuffEmpty')
        fails = findings(r, sf_racecheck.FAIL)
        assert TT.is_eq(len(fails), 1, f"a zero-record chargen morph.dat is one FAIL: {fails}")
        assert 'RCRuffEmpty' in str(fails[0]) and 'CK' in str(fails[0]), \
            f"the failure names the part and says it crashes the CK: {fails}"

        r = check('RCRuffPartial')
        assert TT.is_eq(findings(r, sf_racecheck.FAIL) + findings(r, sf_racecheck.WARN), [],
                        "some empty keys among real ones are normal on a beard")

        r = check('RCRuffNoDat')
        fails = findings(r, sf_racecheck.FAIL)
        assert TT.is_eq(len(fails), 1, f"a TCMP folder with no morph.dat is a FAIL: {fails}")

        for quiet in ('RCRuffNoMorph', 'RCFace'):
            r = check(quiet)
            assert TT.is_eq(r.findings, [], f"{quiet}: nothing to check here "
                                            f"(no morph; the face has its own check)")

        # Paths the game can't use, though the files are there. A trailing slash made a
        # bridge piercing invisible in game; a path without "Meshes\" misbehaved too. All
        # 1,167 vanilla morph paths start with Meshes\ and none ends in a slash.
        p2 = Plugin.new_plugin(os.path.join(d, 'RCPaths.esm'), masters=[], game='fo4',
                               is_esm=True)
        part(p2, 'RCSlash', BEARD, chargen='Meshes\\Morphs\\RC\\chargen\\Partial\\',
             perf='Meshes/Morphs/RC/performance/Partial')
        part(p2, 'RCNoMeshes', BEARD, chargen='Morphs\\RC\\chargen\\Partial',
             perf='Meshes\\Morphs\\RC\\performance\\Partial')
        p2.save_as(os.path.join(d, 'RCPaths.esm'))
        rep2 = sf_racecheck.Report()
        plugins2 = sf_racecheck.load_plugins(rep2, [d], ['RCPaths.esm'])
        parts2 = {h.editor_id: h for h in sf_racecheck.winning_records(plugins2, 'HDPT')}
        for edid, words in (('RCSlash', 'slash'), ('RCNoMeshes', 'Meshes')):
            r = sf_racecheck.Report()
            sf_racecheck.check_part_morphs(r, [d], parts2[edid], plugins2)
            fails = findings(r, sf_racecheck.FAIL)
            assert TT.is_eq(len(fails), 1, f"{edid}: one FAIL, for the chargen path: {fails}")
            assert edid in str(fails[0]) and words in str(fails[0]) \
                and 'chargen' in str(fails[0]), f"{edid}: the failure says what's wrong: {fails}"

        # The face's check uses the same rule.
        r = sf_racecheck.Report()
        sf_racecheck.check_morphs(r, [d], plugins2.resolve_reference(parts2['RCSlash'], 'MNAM'),
                                  None, None)
        assert 'slash' in str(findings(r, sf_racecheck.FAIL)), \
            f"the face's check catches a trailing slash: {r.findings}"

        # The face's own check catches a zero-record file too, not only its empty keys.
        r = sf_racecheck.Report()
        sf_racecheck.check_morphs(r, [d], plugins.resolve_reference(parts['RCFace'], 'MNAM'),
                                  None, None)
        assert 'CK' in str(findings(r, sf_racecheck.FAIL)), \
            f"the face's zero-record morph.dat says it crashes the CK: {r.findings}"

        # A face with SOME empty keys renders: the fox heads ship 2 empty squint keys and are
        # visible. Only a zero-record file was ever proven fatal. INFO, naming the keys.
        face = p.new_record('MRPH', 'RCFacePartialMorph')
        face.add_subrecord('TCMP', b'Meshes\\Morphs\\RC\\chargen\\Partial\0')
        face.add_subrecord('TMPP', b'Meshes\\Morphs\\RC\\performance\\Partial\0')
        r = sf_racecheck.Report()
        sf_racecheck.check_morphs(r, [d], face, None, None)
        assert TT.is_eq(findings(r, sf_racecheck.FAIL), [],
                        "some empty keys on a face are not a failure")
        assert TT.is_eq(findings(r, sf_racecheck.WARN), [], "some empty keys are not a warning")
        w = str(findings(r, sf_racecheck.INFO))
        assert 'lipPress' in w and 'Overweight' in w and 'INVISIBLE' not in w, \
            f"one note per file naming the empty keys, without the invisibility claim: {w}"


def TEST_SF_RACECHECK_CHARGEN_OPTIONS():
    """sf_racecheck warns about a playable head part chargen never offers.

    The creator lists only what's on HeadPartsChargenOptionsMale [FLST:0003D9AF] / ...Female
    [0003D9B0]; a part's own Valid Races list just says who may wear it. FSFFox_Male_Ruff04
    rendered fine and couldn't be picked, because it wasn't on the male list. Extra parts (pulled
    in by another part) and types the creator doesn't list (faces, teeth) aren't expected there.
    """
    import tempfile
    import sf_racecheck
    from esplib import Plugin

    HAIR, BEARD, FACE = 3, 4, 1
    # sf1.pas HDPT DATA: {3} Is Extra Part, {4} Use Solid Tint.
    PLAYABLE, MALE, FEMALE, EXTRA, SOLID_TINT = 0x01, 0x02, 0x04, 0x08, 0x10

    def part(p, edid, pnam, flags):
        rec = p.new_record('HDPT', edid)
        rec.add_subrecord('DATA', bytes([flags]))
        rec.add_subrecord('PNAM', pnam.to_bytes(4, 'little'))
        return rec

    def warns(rep):
        return [(m, d) for lv, _area, m, d in rep.findings if lv == sf_racecheck.WARN]

    with tempfile.TemporaryDirectory() as d:
        p = Plugin.new_plugin(os.path.join(d, 'RCOpts.esm'), masters=[], game='fo4', is_esm=True)
        listed = part(p, 'RCRuffListed', BEARD, PLAYABLE | MALE)
        part(p, 'RCRuffUnlisted', BEARD, PLAYABLE | MALE)
        part(p, 'RCHairFemUnlisted', HAIR, PLAYABLE | FEMALE)
        part(p, 'RCRuffXP', BEARD, PLAYABLE | MALE | EXTRA)
        part(p, 'RCRuffSolidTint', BEARD, PLAYABLE | MALE | SOLID_TINT)
        part(p, 'RCRuffNotPlayable', BEARD, MALE)
        part(p, 'RCFace', FACE, PLAYABLE | MALE)
        added = part(p, 'RCHairAdded', HAIR, PLAYABLE | MALE)
        male = p.new_record('FLST', 'HeadPartsChargenOptionsMale')
        male.add_subrecord('LNAM', listed.form_id.value.to_bytes(4, 'little'))
        p.new_record('FLST', 'HeadPartsChargenOptionsFemale')
        # A list of its own that adds to the male list (ANAM "Add To List"), as FSFHair's do.
        adds = p.new_record('FLST', 'RCAddsToMale')
        adds.add_subrecord('LNAM', added.form_id.value.to_bytes(4, 'little'))
        adds.add_subrecord('ANAM', male.form_id.value.to_bytes(4, 'little'))
        p.save_as(os.path.join(d, 'RCOpts.esm'))

        rep = sf_racecheck.Report()
        plugins = sf_racecheck.load_plugins(rep, [d], ['RCOpts.esm'])
        parts = sf_racecheck.winning_records(plugins, 'HDPT')

        r = sf_racecheck.Report()
        sf_racecheck.check_chargen_options(r, parts, plugins)
        w = warns(r)
        assert TT.is_eq(len(w), 2, f"one warning per sex with something missing: {w}")
        text = str(w)
        assert 'RCRuffUnlisted' in text and 'HeadPartsChargenOptionsMale' in text, text
        assert 'RCRuffSolidTint' in text, "a solid-tint part is no extra part: " + text
        assert 'RCHairFemUnlisted' in text and 'HeadPartsChargenOptionsFemale' in text, text
        for quiet in ('RCRuffListed', 'RCRuffXP', 'RCRuffNotPlayable', 'RCFace', 'RCHairAdded'):
            assert quiet not in text, f"{quiet} isn't expected on the list: {text}"

        r = sf_racecheck.Report()
        sf_racecheck.check_chargen_options(r, parts, plugins, sexes=('MALE',))
        assert 'RCHairFemUnlisted' not in str(warns(r)), "--sex male leaves the female list alone"


def TEST_SF_RACECHECK_PHENOTYPE_MAPS():
    """sf_racecheck names the missing face maps of a non-default phenotype.

    Each phenotype needs <phenotype>_normal/_rough/_ao.dds in the race's FCTP folder, found by
    filename only. The warning used to say only "3 map(s) missing ... 1 phenotypes affected",
    which left the user to work out which phenotype and which files (FSFFox's fennec)."""
    import tempfile
    import sf_racecheck
    from esplib import Plugin

    fctp = r'actors\rctest\faces\chargen'
    with tempfile.TemporaryDirectory() as d:
        face = os.path.join(d, 'textures', *fctp.split('\\'))
        os.makedirs(face)
        have = [f"{p}{s}" for p in ('male_default', 'male_fox_md1')
                for s in sf_racecheck.FCTP_SUFFIXES]
        have += ['male_fennec_md1_rough.dds', 'FCT_null_mask.dds']
        for f in have:
            open(os.path.join(face, f), 'wb').close()

        p = Plugin.new_plugin(os.path.join(d, 'RCFace.esm'), masters=[], game='fo4', is_esm=True)
        rec = p.new_record('RACE', 'RCFaceRace')
        rec.add_subrecord('FCTP', fctp.encode() + b'\0')
        p.save_as(os.path.join(d, 'RCFace.esm'))
        plugins = sf_racecheck.load_plugins(sf_racecheck.Report(), [d], ['RCFace.esm'])
        race = sf_racecheck.find_race(plugins, 'RCFaceRace')

        rep = sf_racecheck.Report()
        sf_racecheck.check_face_textures(
            rep, [d], race, {'male_default', 'male_fox_md1', 'male_fennec_md1'}, set())
        warns = [(m, d_) for lv, _a, m, d_ in rep.findings if lv == sf_racecheck.WARN
                 and 'non-default phenotype' in m]
        assert TT.is_eq(len(warns), 1, "one warning for the missing phenotype maps")
        text = str(warns[0])
        for f in ('male_fennec_md1_normal.dds', 'male_fennec_md1_ao.dds'):
            assert f in text, f"the warning names {f}: {warns[0]}"
        assert 'male_fennec_md1_rough.dds' not in text, "a map that exists isn't listed"
        assert 'male_fox_md1' not in text, "a complete phenotype isn't listed"
        assert TT.is_eq([m for lv, _a, m, _d in rep.findings if lv == sf_racecheck.FAIL], [],
                        "the default phenotype is complete, so nothing fails")


@TT.requires_assets('SF')
def TEST_SF_RACECHECK_VANILLA_MESHES_REPLACED():
    """sf_racecheck lists loose .mesh files that sit at a vanilla path with other contents.

    Found 2026-12-16: helmets made from vanilla ones and exported without a mesh_path of their own
    wrote their reshaped .mesh over vanilla's name, so the human UC pilot, Va'ruun and Mercury
    helmets took the furry shape. It says what changed, which mod nif still uses the mesh (or that
    none does, so it's a leftover), and which vanilla nif loads it. A re-exported copy that's the
    same but for its bytes does no harm and isn't a warning."""
    import json
    import shutil
    import struct
    import tempfile
    import numpy as np
    import sf_racecheck as R
    from fsftools import vanilla_meshes as VM
    from fsftools.facegen import _mesh_layout
    from fsftools.hair_fit import mesh_arrays, write_mesh

    crowd = os.path.join(FIXTURES, 'crowd_head_af_md1.nif')
    lod0, lod1, _same, lod3 = NifFile(crowd).shapes[0].mesh_paths()

    def rel(name):
        return os.path.join('geometries', *name.split('\\')) + '.mesh'

    def vanilla(name):
        with open(os.path.join(TT.SF_ASSETS, rel(name)), 'rb') as f:
            return f.read()

    def section(data, name):
        at, n = _mesh_layout(data)[name]
        return slice(at, at + n * 4)

    def rolled(data, name):
        out = bytearray(data)
        s = section(data, name)
        out[s] = np.roll(np.frombuffer(data[s], '<u4'), 7).tobytes()
        return bytes(out)

    old = vanilla(lod0)
    _m, pos, _tris = mesh_arrays(old)
    assert TT.is_eq(VM.changes(old, old), [], "a copy has no changes")
    assert TT.is_eq(VM.changes(old + b'\0', old), [], "nor does one differing past the geometry")
    nudged = write_mesh(old, pos + np.array([0.00002, 0, 0]))
    assert TT.is_eq(VM.changes(nudged, old), [], "a rounding difference isn't a change")
    moved = write_mesh(old, pos * 0.9)
    assert TT.is_eq([c.split()[0] for c in VM.changes(moved, old)], ['shape'], "vertices moved")
    assert TT.is_eq(VM.changes(rolled(old, 'uv1'), old), ['UVs'], "UVs changed")
    assert TT.is_eq(VM.changes(rolled(old, 'normal'), old), ['normals'], "normals changed")
    assert TT.is_eq(VM.changes(rolled(old, 'weight'), old), ['bone weights'], "weights changed")
    s = section(old, 'weight')
    pairs = np.frombuffer(old[s], '<u2').reshape(-1, 2).copy()
    pairs[:, 0] = pairs[:, 0].max() - pairs[:, 0]
    reordered = VM.changes(old[:s.start] + pairs.tobytes() + old[s.stop:], old)
    assert TT.is_true(len(reordered) == 1 and 'another order' in reordered[0],
                      f"the same weights on renumbered bones: {reordered}")
    other = VM.changes(vanilla(lod1), old)
    assert TT.is_true(len(other) == 1 and 'different mesh' in other[0], f"another mesh: {other}")

    def put(root, path, data):
        path = os.path.join(root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)

    def fake_ba2(path, names):
        table = b''.join(struct.pack('<H', len(n)) + n.encode() for n in names)
        with open(path, 'wb') as f:
            f.write(struct.pack('<4sI4sIQ', b'BTDX', 2, b'GNRL', len(names), 24) + table)

    with tempfile.TemporaryDirectory() as d:
        data, assets = os.path.join(d, 'Data'), os.path.join(d, 'Assets')
        for n in (lod0, lod1, lod3):
            put(assets, rel(n), vanilla(n))
        os.makedirs(os.path.join(assets, 'meshes', 'actors'))
        shutil.copyfile(crowd, os.path.join(assets, 'meshes', 'actors', 'human_head.nif'))
        put(data, rel(lod0), moved)
        put(data, rel(lod1), vanilla(lod1) + b'\0')
        put(data, rel('FSF\\Mine'), moved)
        put(data, rel('11111111111111111111\\22222222222222222222'), moved)
        fake_ba2(os.path.join(data, 'Starfield - Meshes01.ba2'),
                 [rel(n).replace(os.sep, '/') for n in (lod0, lod1, lod3)])
        fake_ba2(os.path.join(data, 'SomeMod - Main.ba2'),
                 ['geometries/11111111111111111111/22222222222222222222.mesh'])
        with open(os.path.join(data, 'vortex.deployment.json'), 'w') as f:
            json.dump({'files': [{'relPath': rel(lod0).replace(os.sep, '\\'), 'source': 'MyMod'}]}, f)

        def run(folders):
            rep = R.Report()
            R.check_vanilla_meshes(rep, folders)
            return rep, [(m, '\n'.join(dt)) for lv, _a, m, dt in rep.findings if lv == R.WARN]

        rep, warns = run([data, assets])
        assert TT.is_eq(len(warns), 1, f"one warning: {warns}")
        msg, detail = warns[0]
        assert TT.is_true('no loose nif uses' in msg and msg.startswith('1 '), f"a leftover: {msg}")
        assert TT.is_true(lod0 in detail and 'shape' in detail and 'MyMod' in detail
                          and 'human_head.nif' in detail, f"what, whose and who loads it: {detail}")
        assert TT.is_true(lod1 not in detail and '2222' not in detail and 'Mine' not in detail,
                          f"only the changed vanilla mesh: {detail}")
        assert TT.is_eq(sum('unchanged' in m for lv, _a, m, _d in rep.findings if lv == R.INFO), 1,
                        "the harmless copy is a note")

        put(data, os.path.join('meshes', 'clothes', 'fox_head.nif'), open(crowd, 'rb').read())
        _rep, warns = run([data, assets])
        assert TT.is_true(len(warns) == 1 and 'your nifs use' in warns[0][0]
                          and 'fox_head.nif' in warns[0][1], f"still in use, and by what: {warns}")

        _rep, warns = run([data])
        assert TT.is_true(len(warns) == 1 and warns[0][0].startswith('2 ')
                          and 'unpacked' in warns[0][1], f"nothing to compare with: {warns}")

        for n in (lod0, lod1):
            os.remove(os.path.join(data, rel(n)))
        rep, warns = run([data, assets])
        assert TT.is_eq((warns, [lv for lv, *_ in rep.findings]), ([], [R.OK]), "nothing replaced")
