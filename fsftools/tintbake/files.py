"""The files a bake reads and writes: textures, nifs pointed at another material, and .mat
documents with another colour texture."""
import copy
import json
import os
import struct
import zlib

from pyn.sf_files import nif_header_strings
from pyn.sf_materials import material_id

from fsftools import uvpaint
from fsftools.bodies import BODY_NAMES
from fsftools.tintbake.recipe import Recipe, RecipeError, under
from fsftools.tintbake.variants import FACEBONES


def composite(base, layers):
    """Lay `layers` over `base` (H x W x 3, sRGB 0..1), bottom first, blending in linear space, as
    FaceGen does (fsftools.tint: one compositor for both).

    Each layer is (image, colour, intensity). A colour image (colour None) is laid on by its own
    alpha; a mask (one channel) blends `colour` (sRGB rgba) in by mask x intensity x its alpha."""
    from fsftools import tint
    painted = [(img, None if color is None else tint.srgb_to_linear(color[:3]),
                intensity * (1.0 if color is None else color[3])) for img, color, intensity in layers]
    return tint.linear_to_srgb(tint.lay(tint.image_to_linear(base[..., :3]), painted))


def find_texture(r: Recipe, path):
    """A texture the recipe or the race names, as a file: an existing path, else a path under
    the data folders. The .png beside a .dds is preferred: it is the source the .dds was made
    from, and Pillow reads every PNG but not every DDS."""
    candidates = [path] if os.path.isabs(path) else \
        [r.path(path)] + [os.path.join(d, path.replace('\\', os.sep)) for d in r.data]
    for c in candidates:
        png = os.path.splitext(c)[0] + '.png'
        if os.path.exists(png):
            return png
        if os.path.exists(c):
            return c
    raise RecipeError(f"texture not found: {path}")


def load_texture(r: Recipe, path, cache):
    if path not in cache:
        cache[path] = uvpaint.load_image(find_texture(r, path))
    return cache[path]


def check_head_weights(r: Recipe, nifs, log=print):
    """Warn about each head nif, and its _faceBones companion, whose .mesh has vertices with no
    skin weight. The game can't place them -- a companion with unweighted hands shows no hands --
    and every variant baked from the head inherits them."""
    from pyn.pynifly import NifFile
    from pyn.sf_files import mesh_unweighted
    for nif in nifs:
        folder, name = os.path.split(nif)
        want = os.path.splitext(name)[0].lower() + FACEBONES + '.nif'
        companion = next((os.path.join(folder, f) for f in os.listdir(folder) if f.lower() == want), None)
        for path in [nif] + ([companion] if companion else []):
            try:
                shapes = NifFile(path).shapes
            except Exception as e:
                log(f"  WARNING: {path}: could not be read: {e}")
                continue
            bad = {}
            for s in shapes:
                for mp in s.mesh_paths():
                    mesh = r.data_file('Geometries', mp + '.mesh') if mp else None
                    counts = mesh_unweighted(mesh) if mesh else None
                    if counts and counts[0]:
                        bad[mp] = counts
            if bad:
                log(f"  WARNING: {os.path.basename(path)}: vertices with no skin weight, which the "
                    f"game can't place: " + '; '.join(f"{z} of {n} in {mp}.mesh" for mp, (z, n) in bad.items()))


def nif_material(path):
    """The material path a crowd-head nif's shape uses: the header string that names a .mat."""
    b = open(path, 'rb').read()
    mats = [s for _, s in nif_header_strings(b)[1] if s.lower().endswith('.mat')]
    if len(mats) != 1:
        raise RecipeError(f"{path}: expected one material, found {mats}")
    return mats[0]


def retarget_nif(src, dst, old_mat, new_mat):
    """Copy a nif, pointing its shape at another material.

    Two things name the material: the header string, which only moves the strings after it,
    and the shape's MaterialID, a CRC of the path, which is patched in place. Nothing else is
    rewritten, so the copy keeps the original's .mesh, skin, morph and BoneTrn exactly."""
    b = bytearray(open(src, 'rb').read())
    old_id, new_id = struct.pack('<I', material_id(old_mat)), struct.pack('<I', material_id(new_mat))
    if b.count(old_id) != 1:
        raise RecipeError(f"{src}: MaterialID {old_id.hex()} found {b.count(old_id)} times")
    b[b.index(old_id):b.index(old_id) + 4] = new_id

    max_off, strings = nif_header_strings(b)
    hits = [(o, s) for o, s in strings if s == old_mat]
    if len(hits) != 1:
        raise RecipeError(f"{src}: material string {old_mat!r} found {len(hits)} times")
    o, _ = hits[0]
    enc = new_mat.encode('utf-8')
    b[o:o + 4 + len(old_mat.encode('utf-8'))] = struct.pack('<I', len(enc)) + enc
    longest = max(len(s.encode('utf-8')) for _, s in strings if s != old_mat)
    struct.pack_into('<I', b, max_off, max(longest, len(enc)))
    with open(dst, 'wb') as f:
        f.write(b)


def write_body_nifs(bodies, out, meshes_rel, name, new_mat):
    """A variant's nifs: each body type's head and its _facebones companion, pointing at the
    variant's material `new_mat`. Returns {body type: nif path under Meshes}."""
    written = {}
    for body, src in sorted(bodies.items()):
        old_mat = nif_material(src)
        nif_rel = os.path.join(meshes_rel, name + body + '.nif').replace(os.sep, '\\')
        dst = under(out, 'Meshes', nif_rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        retarget_nif(src, dst, old_mat, new_mat)
        stem = os.path.splitext(src)[0]
        companion = next((stem + s for s in (FACEBONES + '.nif', '_faceBones.nif')
                          if os.path.exists(stem + s)), None)
        if companion:
            retarget_nif(companion, under(out, 'Meshes', meshes_rel, name + body + FACEBONES + '.nif'),
                         old_mat, new_mat)
        written[BODY_NAMES[body]] = nif_rel
    return written


def same_path(a, b):
    return a.replace('/', '\\').lower() == b.replace('/', '\\').lower()


def derive_material(doc, filename, color, old=None):
    """A copy of a .mat document at `filename` whose colour texture is `color`.

    The colour texture is the slot-0 texture, or, in a material with several (a body material
    keeps a mask in a second layer's slot 0), the one whose path is `old`.

    The copy's own objects get new `res:` ids the way vanilla's crowd materials differ from
    each other: same namespace (words 2 and 3), new first word. References into the imported
    templates keep theirs. Two loose materials that defined the same ids with different
    textures would be asking the game which one wins."""
    doc = copy.deepcopy(doc)
    own = {o['ID'] for o in doc['Objects'] if 'ID' in o}
    remap = {}
    for rid in own:
        _, w1, w2, w3 = rid.split(':')
        crc = zlib.crc32(f"{filename.lower()}|{rid}".encode()) & 0xffffffff
        remap[rid] = f"res:{crc:08X}:{w2}:{w3}"

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, str) and x in remap:
            return remap[x]
        return x
    doc = walk(doc)
    doc['Filename'] = filename

    found = 0
    for obj in doc['Objects']:
        for comp in obj.get('Components', []):
            if comp.get('Type') == 'BSMaterial::MRTextureFile' and comp.get('Index') == 0 \
                    and (old is None or same_path(comp['Data']['FileName'], old)):
                comp['Data']['FileName'] = color
                found += 1
    if found != 1:
        raise RecipeError(f"{filename}: the base material has {found} colour textures"
                          f"{' named ' + old if old else ''}, not 1")
    return doc


def colour_texture(doc):
    for obj in doc['Objects']:
        for comp in obj.get('Components', []):
            if comp.get('Type') == 'BSMaterial::MRTextureFile' and comp.get('Index') == 0:
                return comp['Data']['FileName']
    raise RecipeError("the base material has no colour texture")


def albedo_texture(doc, who):
    """A layered material's albedo: layer 0's material's texture set, slot 0.

    A body material has another slot-0 texture, the mask on its blender, so "the slot-0
    texture" is ambiguous; the layer chain isn't."""
    objs = {o['ID']: o for o in doc['Objects'] if 'ID' in o}

    def link(obj, kind, index=0):
        for c in (obj or {}).get('Components', []):
            if c.get('Type') == kind and c.get('Index') == index:
                return objs.get(c['Data'].get('ID'))
        return None

    root = next((o for o in doc['Objects'] if 'ID' not in o), None)
    tset = link(link(link(root, 'BSMaterial::LayerID'), 'BSMaterial::MaterialID'),
                'BSMaterial::TextureSetID')
    for c in (tset or {}).get('Components', []):
        if c.get('Type') == 'BSMaterial::MRTextureFile' and c.get('Index') == 0:
            return c['Data']['FileName']
    raise RecipeError(f"{who}: no colour texture in layer 0 (layer -> material -> texture set)")


def game_rel(path, top):
    """`path` relative to its `top` folder (Meshes, Materials, Textures), backslashed."""
    bits = os.path.normpath(path).split(os.sep)
    low = [x.lower() for x in bits]
    if top.lower() not in low:
        raise RecipeError(f"{path} is not under a {top} folder")
    i = len(low) - 1 - low[::-1].index(top.lower())
    return '\\'.join(bits[i + 1:])


def load_material(r: Recipe, mat_rel, who):
    path = r.data_file(mat_rel)
    if path is None:
        raise RecipeError(f"{who}: material {mat_rel} not found under the data folders")
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_material(out, mat_game, doc):
    path = under(out, mat_game)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, indent=2)
