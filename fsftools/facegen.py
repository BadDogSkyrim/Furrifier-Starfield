"""Bake NPC FaceGen without the Creation Kit: the head nif, its meshes and its four textures.

What this writes was worked out by comparing against the CK's own output (tests/test_facegen.py
holds that comparison), under a mod folder laid out like Data:

    Meshes\\Actors\\Character\\FaceGenData\\FaceGeom\\<plugin>\\<id>.NIF
    Textures\\Actors\\Character\\FaceCustomization\\<plugin>\\<id>_{Color,Normal,ao,rough}.dds
    Geometries\\<20 hex>\\<20 hex>.mesh

<plugin> is the plugin that defines the NPC and <id> its local FormID, as the CK names them.

The nif holds one shape per head part, its skin copied from the part's own nif. Each part's mesh
is its source mesh with the NPC's chargen morphs and body weights applied, named by the SHA-1 of
its bytes, so parts that come out identical share one file.

The NPC's morph groups also pick the textures. Each FCT_<region>_mask paints its region with the maps
of whichever phenotypes have a key there, at the key's weight, and with <sex>_default for the rest;
FCT_null_mask paints the NPC's phenotype. The normal, rough, ao and base colour are all blended that
way, then the tint layers are laid over the colour in linear space. A region with no morph key
therefore gets the default maps, however little its key would move the vertices.

Not reproduced exactly: the CK also nudges every part's vertices, morphed or not (about 0.03 mm on
an eye, 0.5 mm near the neck), and sets a flag bit on some shapes and not others, with no rule found.
"""
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from fsftools import records, safe_write
from fsftools.errors import FurrifyError
from fsftools.records import KIND_COMPLEX, KIND_MODULATION, KIND_SIMPLE, PART_FACIAL_HAIR, PART_HAIR
from fsftools.tint import FULL_INTENSITY, layer_strength  # noqa: F401 -- FaceGen's names for them

FLT_MAX = b'\xff\xff\x7f\x7f'
MIPS = 5                   # the CK writes 5 of a 1024 face's 11 levels
# The face maps' folder (under Textures) for a race without FCTP: HumanRace has none.
DEFAULT_FCTP = r'actors\human\faces\chargen'


# ----- nif reading -----------------------------------------------------------------------------

@dataclass
class Nif:
    types: List[str]
    strings: List[str]
    blocks: List[Tuple[str, bytes]]

    def shape_names(self) -> List[str]:
        return [self.strings[struct.unpack_from('<I', b)[0]] for t, b in self.blocks if t == 'BSGeometry']


def read_nif(data: bytes) -> Nif:
    """The block list of a Starfield nif. Blocks stay as bytes: their sizes are in the header."""
    o = data.index(b'\n') + 1 + 4 + 1 + 4
    count = struct.unpack_from('<I', data, o)[0]
    o += 8
    # The export-info strings vary in layout, so find the type list by its shape.
    for o in range(o, min(o + 1024, len(data) - 8)):
        num_types, first = struct.unpack_from('<HI', data, o)
        if 0 < num_types < 128 and 3 < first < 64 and data[o + 6:o + 8] in (b'BS', b'Ni', b'bh'):
            break
    else:
        raise ValueError('no block type list found')
    o += 2
    types = []
    for _ in range(num_types):
        n = struct.unpack_from('<I', data, o)[0]
        types.append(data[o + 4:o + 4 + n].decode('latin1'))
        o += 4 + n
    index = struct.unpack_from(f'<{count}H', data, o)
    o += 2 * count
    sizes = struct.unpack_from(f'<{count}I', data, o)
    o += 4 * count
    num_strings = struct.unpack_from('<I', data, o)[0]
    o += 8
    strings = []
    for _ in range(num_strings):
        n = struct.unpack_from('<I', data, o)[0]
        strings.append(data[o + 4:o + 4 + n].decode('latin1'))
        o += 4 + n
    o += 4          # groups
    blocks = []
    for i in range(count):
        blocks.append((types[index[i]], data[o:o + sizes[i]]))
        o += sizes[i]
    return Nif(types, strings, blocks)


# ----- mesh ------------------------------------------------------------------------------------

def _mesh_layout(data: bytes):
    """Offsets of a .mesh's sections, through the weights. See Library meshes.md section 2."""
    _, num_indices = struct.unpack_from('<II', data)
    o = 8 + num_indices * 2
    scale, _, num_verts = struct.unpack_from('<fII', data, o)
    o += 12
    pos = o
    o += num_verts * 6
    counts = {}
    for name in ('uv1', 'uv2', 'color', 'normal', 'tangent', 'weight'):
        n = struct.unpack_from('<I', data, o)[0]
        counts[name] = (o + 4, n)
        o += 4 + n * 4
    return dict(scale=scale, num_indices=num_indices, num_verts=num_verts, pos=pos, end=o, **counts)


def split_mesh(data: bytes) -> Dict[str, bytes]:
    """A .mesh cut where a bake can differ. A section is what the bake must keep or may change."""
    m = _mesh_layout(data)
    normal, tangent = m['normal'], m['tangent']
    return {'head': data[:m['pos']], 'pos': data[m['pos']:m['pos'] + m['num_verts'] * 6],
            'uv': data[m['pos'] + m['num_verts'] * 6:normal[0]],
            'normals': data[normal[0]:normal[0] + normal[1] * 4],
            'tangents': data[tangent[0]:tangent[0] + tangent[1] * 4],
            'weights': data[tangent[0] + tangent[1] * 4:m['end']], 'tail': data[m['end']:]}


@dataclass
class MorphKey:
    verts: np.ndarray
    pos: np.ndarray       # metres
    normal: np.ndarray
    tangent: np.ndarray


@dataclass
class PartSource:
    """A head part's nif blocks, source mesh and chargen morphs."""
    edid: str
    geometry: bytes
    skin_attach: bytes
    integer_data: bytes
    instance: bytes
    bone_data: bytes
    shader: bytes
    material: str
    mesh: bytes
    tri_size: int
    num_verts: int
    morphs: Dict[str, MorphKey] = field(default_factory=dict)
    cloth: Optional[bytes] = None    # the nif's BSClothExtraData block, if it has cloth


@dataclass
class BakedMesh:
    name: str           # <20 hex>\<20 hex>
    tri_size: int
    num_verts: int
    data: bytes


def _udec(u: np.ndarray) -> np.ndarray:
    return np.stack([((u >> s) & 1023) / 511.5 - 1.0 for s in (0, 10, 20)], axis=-1)


def _load_morphs(path: Path) -> Dict[str, MorphKey]:
    """A morph.dat's keys, each with only the vertices it moves (fsftools.morphdat)."""
    from fsftools import morphdat
    md = morphdat.read(path)
    out = {}
    for k, name in enumerate(md.names):
        v, r = md.key(k)
        if len(v):
            out[name] = MorphKey(v, md.pos[r], md.normal[r], md.tangent[r])
    return out


def find_asset(rel: Path, data_dir: Path, assets: Optional[Path], first: Optional[Path] = None) -> Path:
    """A game file: in `first` (this run's output, not yet deployed), else loose in Data, else in the
    archives (extracted for the run), else in the unpacked vanilla assets (--assets); see
    game_files. The Data path when none has it, so reading it raises."""
    if first is not None and (Path(first) / rel).exists():
        return Path(first) / rel
    loose = Path(data_dir) / rel
    if loose.exists():
        return loose
    from fsftools import game_files
    return game_files.get(data_dir).path(rel, assets=assets)


def load_part_source(data_dir: Path, hdpt, plugins, assets: Optional[Path] = None,
                     first: Optional[Path] = None) -> PartSource:
    """Read a head part's own nif and mesh. Fox parts are loose; a vanilla part (a kept hair) is in
    a BA2, so it's read from the unpacked assets; a fitted hair may be in the run's output (`first`),
    not yet deployed. Missing from all raises."""
    data_dir = Path(data_dir)
    modl = records.text(hdpt.get_subrecord('MODL'))
    nif = read_nif(find_asset(Path('Meshes') / modl, data_dir, assets, first).read_bytes())
    found = [i for i, (t, _) in enumerate(nif.blocks) if t == 'BSGeometry']
    if len(found) != 1:
        raise ValueError(f"{hdpt.editor_id}: {modl} has {len(found)} shapes; expected one")
    geo = nif.blocks[found[0]][1]
    fields = _geometry_fields(geo)
    extras = {nif.blocks[r][0]: nif.blocks[r][1] for r in fields['extras']}
    mesh_len = struct.unpack_from('<I', geo, fields['mesh'] + 12)[0]
    mesh_name = geo[fields['mesh'] + 16:fields['mesh'] + 16 + mesh_len].decode('latin1')
    tri_size, num_verts = struct.unpack_from('<II', geo, fields['mesh'])
    mesh = find_asset(Path('Geometries') / (mesh_name + '.mesh'), data_dir, assets, first).read_bytes()
    instance = nif.blocks[fields['skin']][1]
    shader = nif.blocks[fields['shader']][1]
    cloth = [b for t, b in nif.blocks if t == 'BSClothExtraData']
    if len(cloth) > 1:
        raise ValueError(f"{hdpt.editor_id}: {modl} has {len(cloth)} cloth blocks; expected one at most")
    source = PartSource(
        edid=hdpt.editor_id, geometry=geo, skin_attach=extras['SkinAttach'],
        integer_data=extras['NiIntegerExtraData'], instance=instance,
        bone_data=nif.blocks[struct.unpack_from('<I', instance, 4)[0]][1], shader=shader,
        material=nif.strings[struct.unpack_from('<I', shader)[0]], mesh=mesh,
        tri_size=tri_size, num_verts=num_verts, cloth=cloth[0] if cloth else None)
    mnam = hdpt.get_subrecord('MNAM')
    if mnam is not None:
        mrph = plugins.resolve_reference(hdpt, 'MNAM')
        tcmp = mrph.get_subrecord('TCMP') if mrph is not None else None
        path = find_asset(Path(records.text(tcmp)) / 'morph.dat', data_dir, assets, first) if tcmp is not None else None
        if path is not None and path.exists():
            from pyn.sf_morph import MorphFile
            morph_verts = MorphFile.from_file(str(path)).num_vertices
            if morph_verts != num_verts:
                raise ValueError(f"{hdpt.editor_id}: its chargen morph {records.text(tcmp)}\\morph.dat has {morph_verts} "
                                 f"vertices, but its nif {modl} (mesh {mesh_name}) has {num_verts}. The morph was "
                                 f"made for another mesh: export the part and its morphs together.")
            source.morphs = _load_morphs(path)
    return source


def _geometry_fields(geo: bytes) -> Dict:
    """Where a BSGeometry's fields sit: the name, extras, then fixed-size fields up to the refs."""
    num_extra = struct.unpack_from('<I', geo, 4)[0]
    extras = list(struct.unpack_from(f'<{num_extra}I', geo, 8))
    o = 8 + num_extra * 4
    flags = o + 4           # controller, then flags
    xform = flags + 4
    refs = xform + 13 * 4 + 4 + 40    # transform, collision, bounds
    skin, shader, alpha = struct.unpack_from('<III', geo, refs)
    mesh = refs + 12
    if geo[mesh] != 1:
        raise ValueError('first mesh slot is empty')
    return dict(extras=extras, flags=flags, xform=xform, refs=refs, skin=skin, shader=shader, alpha=alpha,
                mesh=mesh + 1)


def bake_mesh(source: PartSource, weights: Dict[str, float]) -> BakedMesh:
    """The source mesh with morphs applied and its LOD and cull data gone, named by its SHA-1."""
    data = source.mesh
    m = _mesh_layout(data)
    active = [(source.morphs[k], w) for k, w in weights.items() if w and k in source.morphs]

    positions = np.frombuffer(data, '<i2', m['num_verts'] * 3, m['pos']).reshape(-1, 3).astype(np.float64)
    normal_off, normal_n = m['normal']
    tangent_off, tangent_n = m['tangent']
    normals = np.frombuffer(data, '<u4', normal_n, normal_off).copy()
    tangents = np.frombuffer(data, '<u4', tangent_n, tangent_off).copy()

    pos_bytes = data[m['pos']:m['pos'] + m['num_verts'] * 6]
    normals &= 0x3FFFFFFF         # the CK clears the 2-bit w on both
    tangents &= 0x3FFFFFFF
    if active:
        factor = 32767 / m['scale']
        n_vec, t_vec = _udec(normals), _udec(tangents)
        touched = np.zeros(m['num_verts'], bool)
        for key, w in active:
            positions[key.verts] += key.pos * w * factor
            n_vec[key.verts] += key.normal * w
            t_vec[key.verts] += key.tangent * w
            touched[key.verts] = True
        pos_bytes = np.rint(positions).clip(-32768, 32767).astype('<i2').tobytes()
        normals[touched] = _encode_udec(n_vec[touched])
        tangents[touched] = _encode_udec(t_vec[touched])

    out = b''.join((data[:m['pos']], pos_bytes, data[m['pos'] + m['num_verts'] * 6:normal_off],
                    normals.astype('<u4').tobytes(), data[normal_off + normal_n * 4:tangent_off],
                    tangents.astype('<u4').tobytes(), data[tangent_off + tangent_n * 4:m['end']],
                    b'\0\0\0\0'))
    digest = hashlib.sha1(out).hexdigest()
    return BakedMesh(digest[:20] + '\\' + digest[20:], m['num_indices'], m['num_verts'], out)


def _encode_udec(vectors: np.ndarray) -> np.ndarray:
    unit = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
    codes = np.floor((unit + 1) * 511.5).astype(np.int64).clip(0, 1023).astype(np.uint32)
    return codes[:, 0] | (codes[:, 1] << 10) | (codes[:, 2] << 20)


# ----- nif writing -----------------------------------------------------------------------------

_NIF_HEADER = b'Gamebryo File Format, Version 20.2.0.7\n\x07\x00\x02\x14\x01\x0c\x00\x00\x00'
# The last 13 bytes are a length-prefixed string of junk, and vary between the CK's own files.
_NIF_STREAM = struct.pack('<I', 175) + b'\x01\x00\x03\x00\x00\x00\x01\x00' \
    + b'\x0c\xfe\xff\xff\xff\xff\xff\xff\xff\xc0\x82\x15\x00'
_NIF_TYPES = ['BSFaceGenNiNode', 'BSGeometry', 'SkinAttach', 'NiIntegerExtraData',
              'BSSkin::Instance', 'BSSkin::BoneData', 'BSLightingShaderProperty', 'BSClothExtraData']
_CLOTH = 7
_ROOT_NAME = 'BSFaceGenNiNodeSkinned'
_IDENTITY = struct.pack('<13f', 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1)


def build_nif(shapes: List[Tuple[str, PartSource, BakedMesh]]) -> bytes:
    """The FaceGen nif: a root, then six blocks per shape in the CK's order, seven for a part with
    cloth. The CK moves a hair's cloth block from its nif's root onto the shape, after the shape's
    other extra data, unchanged: the game needs it to draw the cloth bones' vertices."""
    strings = [_ROOT_NAME]

    def intern(s: str) -> int:
        if s not in strings:
            strings.append(s)
        return strings.index(s)

    blocks = [(0, b'')]
    children = []
    for edid, source, mesh in shapes:
        base = len(blocks)
        children.append(base)
        name = intern(edid)
        skin_name = intern('SkinBMP')
        material_name = intern('MaterialID')
        material = intern(source.material)

        path = f'Geometries\\{mesh.name}.mesh'.encode('latin1')
        f = _geometry_fields(source.geometry)
        flags = struct.unpack_from('<I', source.geometry, f['flags'])[0] | 0x00080000
        extras = [base + 1, base + 2] + ([base + 3] if source.cloth is not None else [])
        skin = base + 1 + len(extras)
        geometry = b''.join((
            struct.pack('<I', name), struct.pack(f'<I{len(extras)}I', len(extras), *extras),
            source.geometry[8 + len(f['extras']) * 4:f['flags']],
            struct.pack('<I', flags), source.geometry[f['xform']:f['refs']],
            struct.pack('<IIi', skin, skin + 2, -1), b'\x01',
            struct.pack('<IIII', mesh.tri_size, mesh.num_verts, 0x40, len(path)), path, b'\0\0\0'))
        bones = struct.unpack_from('<I', source.skin_attach, 4)[0]
        instance = b''.join((struct.pack('<III', 0, skin + 1, bones), struct.pack('<i', -1) * bones,
                             struct.pack('<I', bones), struct.pack('<fff', 0, 1, 1) * bones))
        blocks += [(1, geometry),
                   (2, struct.pack('<I', skin_name) + source.skin_attach[4:]),
                   (3, struct.pack('<I', material_name) + source.integer_data[4:])]
        if source.cloth is not None:
            blocks.append((_CLOTH, source.cloth))
        blocks += [(4, instance),
                   (5, source.bone_data),
                   (6, struct.pack('<IIi', material, 0, -1))]

    root = b''.join((struct.pack('<IIi', 0, 0, -1), struct.pack('<I', 0x0000000E), _IDENTITY, struct.pack('<i', -1),
                     struct.pack('<I', len(children)), struct.pack(f'<{len(children)}I', *children), b'\x01\x00'))
    blocks[0] = (0, root)

    types = _NIF_TYPES if any(t == _CLOTH for t, _ in blocks) else _NIF_TYPES[:_CLOTH]
    out = [_NIF_HEADER, struct.pack('<I', len(blocks)), _NIF_STREAM, struct.pack('<H', len(types))]
    for t in types:
        out += [struct.pack('<I', len(t)), t.encode('latin1')]
    out.append(struct.pack(f'<{len(blocks)}H', *[t for t, _ in blocks]))
    out.append(struct.pack(f'<{len(blocks)}I', *[len(b) for _, b in blocks]))
    encoded = [s.encode('latin1') for s in strings]
    out.append(struct.pack('<II', len(encoded), max(len(s) for s in encoded)))
    for s in encoded:
        out += [struct.pack('<I', len(s)), s]
    out.append(struct.pack('<I', 0))
    out += [b for _, b in blocks]
    out.append(struct.pack('<II', 1, 0))
    return b''.join(out)


# ----- colour ----------------------------------------------------------------------------------

def _load(data_dir: Path, path: str, cache: Dict, assets: Optional[Path] = None,
          first: Optional[Path] = None) -> np.ndarray:
    """A texture, found as find_asset finds it: a vanilla one (a kept hair's scalp mask) may be only
    in the unpacked assets."""
    from fsftools import uvpaint
    if path not in cache:
        found = find_asset(Path(path.replace('\\', '/')), data_dir, assets, first)
        cache[path] = uvpaint.load_image(str(found))
    return cache[path]


def composite_face(data_dir, base, layers: List[Tuple[str, bytes, int]], cache: Dict,
                   assets: Optional[Path] = None, first: Optional[Path] = None) -> np.ndarray:
    """The baked colour as H x W x 3 uint8. Layers are (texture, NNAM bytes, INTV), bottom first.

    base is a texture path, or {path: H x W weight} to blend several. A colour texture (RGBA) lays
    on by its own alpha. A mask (an R8 `_mask`, no alpha; or any layer with a non-zero NNAM) paints
    the NNAM's colour through its red: the bytes are x, B, G, R, already linear, and the x byte
    isn't an alpha. NNAM 00000000 on a mask is black, not invisible. The compositing is
    fsftools.tint's, shared with sf_tintbake.
    """
    from fsftools import tint
    if isinstance(base, dict):
        out = sum(tint.image_to_linear(_load(data_dir, p, cache, assets, first)[..., :3]) * w[..., None]
                  for p, w in base.items())
    else:
        out = tint.image_to_linear(_load(data_dir, base, cache, assets, first)[..., :3])
    painted = []
    for path, color, intensity in layers:
        image = _load(data_dir, path, cache, assets, first)
        mask = color != b'\0\0\0\0' or image.shape[-1] < 4
        painted.append((image, tint.nnam_linear(color) if mask else None, layer_strength(intensity)))
    return np.rint(tint.linear_to_srgb(tint.lay(out, painted)) * 255).astype(np.uint8)


# Head parts that paint the face through their NAM3: part type (HDPT PNAM) -> (mask group, colour sub).
FOLLICLE_GROUPS = {PART_FACIAL_HAIR: ('BeardFollicleMask', 'FHCL'), PART_HAIR: ('HairFollicleMask', 'HCOL')}


def mask_painting_parts(parts, kept_hair) -> List:
    """The parts whose follicle masks are painted: not a kept human hair, whose mask is drawn for
    the human face's UVs and would land in the wrong place on the race's face."""
    return [h for h in parts if h.editor_id not in kept_hair]


def follicle_layers(parts, npc, avm) -> List[Tuple[str, bytes]]:
    """(mask texture, NNAM colour) for each part whose NAM3 names a follicle mask.

    NAM3 is a key in the Simple group for the part's type (or its `_AVMDEXT` extension), matched
    exactly; a key with no entry paints nothing, as in the CK. The colour is the NPC's hair colour
    sub (FHCL for facial hair, HCOL for hair) looked up in the Modulation group of the same name.
    """
    from fsftools.race_data import group_entries
    out = []
    for hdpt in parts:
        nam3, pnam = hdpt.get_subrecord('NAM3'), hdpt.get_subrecord('PNAM')
        if nam3 is None or pnam is None:
            continue
        group = FOLLICLE_GROUPS.get(records.part_type(hdpt))
        if group is None:
            continue
        name, colour_sig = group
        masks = {}
        for edid in (name, name + '_AVMDEXT'):
            rec = avm.get((KIND_SIMPLE, edid))
            if rec is not None:
                masks.update(group_entries(rec))
        texture = masks.get(records.text(nam3), (None, b''))[0]
        if not texture:
            continue
        # No colour (no HCOL, or a name the group lacks) paints black, as a mask with NNAM 0 does.
        colour_sub = npc.get_subrecord(colour_sig)
        modulation = avm.get((KIND_MODULATION, name))
        colour = group_entries(modulation).get(records.text(colour_sub)) \
            if colour_sub is not None and modulation is not None else None
        out.append((texture, bytes(colour[1]) if colour is not None else b'\0\0\0\0'))
    return out


def follicle_rough(rough: np.ndarray, masks: List[Tuple[np.ndarray, bytes]]) -> np.ndarray:
    """The roughness (0-255) with each follicle mask's colour's first byte laid on by the mask. A
    first byte of 0 (no colour) leaves the roughness as it is."""
    for image, colour in masks:
        if not colour[0]:
            continue
        from fsftools.tint import sized
        a = sized(image, *rough.shape)[..., 0]
        rough = rough * (1 - a) + colour[0] * a
    return rough


def _dds_header(h: int, w: int) -> bytes:
    """The CK's header for a colour face: DX10, R8G8B8A8_UNORM_SRGB, MIPS levels."""
    head = bytearray(148)
    head[:4] = b'DDS '
    struct.pack_into('<IIIIII', head, 4, 124, 0x0002100F, h, w, w * 4, 1)
    struct.pack_into('<I', head, 28, MIPS)
    struct.pack_into('<II4s', head, 76, 32, 4, b'DX10')
    struct.pack_into('<I', head, 108, 0x00401008)
    struct.pack_into('<IIIII', head, 128, 29, 3, 0, 1, 0)
    return bytes(head)


def write_color_dds(path, image: np.ndarray):
    """H x W x 3 uint8 to a DDS with MIPS levels; each level averages the one above."""
    h, w = image.shape[:2]
    rgba = np.dstack([image, np.full((h, w), 255, np.uint8)])
    parts = [_dds_header(h, w), rgba.tobytes()]
    level = rgba.astype(np.float32)
    for _ in range(MIPS - 1):
        level = (level[::2, ::2] + level[1::2, ::2] + level[::2, 1::2] + level[1::2, 1::2]) / 4
        parts.append(np.rint(level).astype(np.uint8).tobytes())
    safe_write.write_bytes(path, b''.join(parts))


# ----- region-blended maps -----------------------------------------------------------------------

_R8_HEADER = bytes.fromhex(
    '444453207c0000000f1002000004000000040000000400000100000005000000'
    '0000000000000000000000000000000000000000000000000000000000000000'
    '00000000000000000000000020000000000002000000000008000000ff000000'
    '0000000000000000000000000810400000000000000000000000000000000000'
)
assert len(_R8_HEADER) == 128


def _texconv():
    from fsftools.texconv import find_texconv
    found = find_texconv()
    if not found:
        raise FurrifyError('texconv.exe not found; set TEXCONV')
    return found


def read_map(source: Path, work_dir: Path) -> np.ndarray:
    """A face map (normal, AO, roughness: BC5 or R8) as H x W x 3 float 0-255, through texconv,
    which reads every format the CK writes."""
    run = subprocess.run([_texconv(), '-nologo', '-y', '-ft', 'png', '-f', 'R8G8B8A8_UNORM',
                          '-o', str(work_dir), str(source)], capture_output=True, text=True)
    made = Path(work_dir) / (Path(source).stem + '.png')
    if run.returncode != 0 or not made.exists():
        raise FurrifyError(f"texconv could not read {source}: {run.stdout}")
    from PIL import Image
    with Image.open(made) as im:
        out = np.asarray(im.convert('RGB'), np.float32)
    made.unlink()
    return out


# A scar is a Complex tint layer: its VNAM is the colour texture, and its other channels lie beside
# it, named for the map (vanilla's scars, and a race's [scars] folder, name them so).
SCAR_MAPS = {'normal': '_normal.dds', 'ao': '_ao.dds', 'rough': '_rough.dds'}


def scar_layers(change) -> List[Tuple[str, int]]:
    """(colour texture, INTV) of each scar the NPC has."""
    from fsftools.race_data import SCAR_COLOR, SCAR_SLOT
    return [(t.texture, t.intensity) for t in change.tints
            if t.kind == KIND_COMPLEX and t.slot == SCAR_SLOT and t.texture.lower().endswith(SCAR_COLOR)]


def lay_scars(image: np.ndarray, which: str, scars: List[Tuple[str, int]], ctx) -> np.ndarray:
    """A face map (H x W x 3, 0-255) with each scar's map of the same kind laid over it by the
    scar colour's alpha at the scar's strength: how the CK bakes a scar into AO and roughness
    (measured on Crew_Elite_Ezekiel, 2026-12-07). Its normals fit no simple blend; this one brings
    them closer to the CK's than leaving the scar out. A scar with no such map leaves it as it is."""
    from fsftools import tint
    from fsftools.race_data import SCAR_COLOR
    h, w = image.shape[:2]
    out = image
    for colour, intensity in scars:
        path = colour[:-len(SCAR_COLOR)] + SCAR_MAPS[which]
        try:
            found = find_asset(Path(path.replace('\\', '/')), ctx.data_dir, ctx.assets, ctx.out_dir)
        except FileNotFoundError:
            found = None
        if found is None or not Path(found).exists():
            continue
        key = ('map', path.lower())
        if key not in ctx.textures:
            ctx.textures[key] = read_map(found, ctx.work)
        detail = tint.sized(ctx.textures[key], h, w)
        rgba = _load(ctx.data_dir, colour, ctx.textures, ctx.assets, ctx.out_dir)
        alpha = tint.sized(rgba, h, w)[..., 3:4] if rgba.shape[-1] == 4 else np.ones((h, w, 1), np.float32)
        alpha = np.minimum(alpha * layer_strength(intensity), 1.0)
        out = out * (1 - alpha) + detail * alpha
    return out


class FaceMaps:
    """A race's FCT masks and phenotype maps, decoded once each and blended per NPC."""

    def __init__(self, data_dir: Path, fctp: str, regions: List[str], work_dir: Path):
        self.data_dir = Path(data_dir)
        self.folder = Path('Textures') / fctp
        self.regions = list(regions)
        self.work_dir = Path(work_dir)
        self.images: Dict[str, np.ndarray] = {}
        self.masks = {r: self._read(f'FCT_{r}_mask.dds')[..., 0] / 255.0 for r in self.regions + ['null']}

    def _read(self, name: str) -> np.ndarray:
        if name not in self.images:
            source = find_asset(self.folder / name, self.data_dir, None)
            if not source.exists():
                raise FileNotFoundError(source)
            self.images[name] = read_map(source, self.work_dir)
        return self.images[name]

    def has_maps(self, phenotype: str) -> bool:
        from fsftools import game_files
        files = game_files.get(self.data_dir)
        return all(files.exists(self.folder / f'{phenotype}_{s}.dds') for s in ('ao', 'rough', 'normal'))

    def region_weights(self, phenotype: str, default: str, morphs: Dict[str, float]) -> Dict[str, np.ndarray]:
        """{phenotype: H x W weight} summing to 1 wherever any mask covers."""
        keyed = {}
        for key, value in morphs.items():
            who, _, region = key.rpartition('_')
            # A phenotype with no maps (vanilla's male_eu_md3) doesn't count: its share of the region
            # goes to the default, as in the CK's bake.
            if region in self.masks and region != 'null' and who and self.has_maps(who):
                keyed.setdefault(region, {})
                keyed[region][who] = keyed[region].get(who, 0.0) + value
        shape = self.masks['null'].shape
        out = {default: np.zeros(shape, np.float32)}
        out[phenotype] = out.get(phenotype, 0) + self.masks['null'].astype(np.float32)
        for region in self.regions:
            mask = self.masks[region].astype(np.float32)
            rows = keyed.get(region, {})
            used = sum(rows.values())
            for who, value in rows.items():
                out[who] = out.get(who, np.zeros(shape, np.float32)) + mask * (value / max(used, 1.0))
            out[default] += mask * max(0.0, 1.0 - used)
        total = np.maximum(sum(out.values()), 1e-6)
        return {who: w / total for who, w in out.items()}

    def blend(self, suffix: str, weights: Dict[str, np.ndarray]) -> np.ndarray:
        """The map for one NPC as H x W x 3 float. Phenotypes with no such map are skipped."""
        images = [(self._read(f'{who}_{suffix}.dds'), w) for who, w in weights.items()]
        if all(np.array_equal(images[0][0], image) for image, _ in images[1:]):
            return images[0][0]       # floating point would otherwise make each NPC's bytes differ
        out = None
        for image, w in images:
            part = image * w[..., None]
            out = part if out is None else out + part
        return out


def _mips(level: np.ndarray) -> List[bytes]:
    parts = [np.rint(level).astype(np.uint8).tobytes()]
    for _ in range(MIPS - 1):
        level = (level[::2, ::2] + level[1::2, ::2] + level[::2, 1::2] + level[1::2, 1::2]) / 4
        parts.append(np.rint(level).astype(np.uint8).tobytes())
    return parts


def write_r8_dds(path, channel: np.ndarray):
    """One channel to the CK's legacy R8 layout, as for _ao and _rough."""
    safe_write.write_bytes(path, _R8_HEADER + b''.join(_mips(channel)))


def write_normals(jobs: List[Tuple[Path, np.ndarray]], work_dir: Path, batch: int = 40):
    """BC5 through texconv, in batches: a source PNG per job, then one call per batch."""
    from PIL import Image
    for i in range(0, len(jobs), batch):
        group = jobs[i:i + batch]
        made = []
        for n, (dest, image) in enumerate(group):
            # By position, not the file's name: NPCs from different plugins can share a name.
            png = work_dir / f'normal_{n:04}.png'
            rgb = np.rint(image).astype(np.uint8)
            Image.fromarray(rgb).save(png)
            made.append(png)
        run = subprocess.run([_texconv(), '-nologo', '-y', '-m', str(MIPS), '-f', 'BC5_SNORM', '-dx9', '-srgb',
                              '-o', str(work_dir), *[str(p) for p in made]], capture_output=True, text=True)
        for (dest, _), png in zip(group, made):
            done = png.with_suffix('.dds')
            if run.returncode != 0 or not done.exists():
                raise FurrifyError(f"texconv failed on {png}: {run.stdout}")
            with safe_write.replacing(dest) as scratch:
                shutil.move(str(done), str(scratch))
            png.unlink()


# Names one shared map may have. NTFS stops at 1024, and a hardlink deploy (Vortex, MO2's) adds one name per
# staged name, so a group has to stay at half that or the deploy fails ("The OS is reporting an error without
# details"). Past it, the next NPC starts a new group.
LINKS_PER_FILE = 500


def _link_or_write(cache: Dict[str, Path], dest: Path, write):
    """Write a map, hard-linking NPCs whose bytes come out the same (the AO usually does)."""
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, suffix='.tmp') as tmp:
        scratch = Path(tmp.name)
    try:
        write(scratch)
        digest = hashlib.sha1(scratch.read_bytes()).hexdigest()
    except BaseException:
        scratch.unlink()
        raise
    if dest.exists():
        dest.unlink()
    shared = cache.get(digest)
    if shared is not None and shared.exists() and os.stat(shared).st_nlink < LINKS_PER_FILE:
        scratch.unlink()
        try:
            os.link(shared, dest)
            return
        except OSError:
            pass
        with safe_write.replacing(dest) as copy:
            shutil.copyfile(shared, copy)
    else:
        scratch.replace(dest)
        cache[digest] = dest


# ----- the bake --------------------------------------------------------------------------------

def _face_tones(race, avm) -> Dict[str, List[str]]:
    """{phenotype: texture per skin tone} through the race's FSTT complex group."""
    fstt = next((records.text(s) for s in race.subrecords if s.signature == 'FSTT'), None)
    group = avm.get((KIND_COMPLEX, fstt))
    out = {}
    if group is None:
        return out
    pairs, key = [], None
    for s in group.subrecords:
        if s.signature == 'LNAM':
            key = records.text(s)
        elif s.signature == 'VNAM' and key:
            pairs.append((key, records.text(s)))
            key = None
    for phenotype, target in pairs:
        simple = avm.get((KIND_SIMPLE, target.split('_', 1)[-1]))
        if simple is None:
            continue
        textures, current = [], False
        for s in simple.subrecords:
            if s.signature == 'LNAM':
                current = True
            elif s.signature == 'VNAM' and current:
                textures.append(records.text(s))
                current = False
        out[phenotype] = textures
    return out


def _with_extra_parts(parts: List, plugins) -> List:
    """Each part, then the parts its HNAM pulls in, once each."""
    seen, out = set(), []

    def add(hdpt):
        if hdpt is None or hdpt.editor_id in seen:
            return
        seen.add(hdpt.editor_id)
        out.append(hdpt)
        for s in hdpt.get_subrecords('HNAM'):
            add(plugins.resolve_form_id(s.get_form_id(0), hdpt.plugin))

    for part in parts:
        add(part)
    return out


def _weights(change) -> Dict[str, float]:
    """The morph keys for this NPC: its morph groups, plus body weights the head also follows."""
    weights = dict(change.morph_groups)
    mwgt = change.source.get_subrecord('MWGT')
    if mwgt is not None and len(mwgt.data) == 12:
        weights.update(zip(('Thin', 'Strong', 'Overweight'), struct.unpack('<3f', mwgt.data)))
    return weights


@dataclass
class FaceGenContext:
    """What one bake shares across NPCs: where it reads and writes, and what it has already read
    (part sources, face tones, textures, region maps) or written (meshes, linked maps)."""
    data_dir: Path
    out_dir: Path
    plugins: object
    work: Path                            # scratch for texconv
    assets: Optional[Path] = None
    sources: Dict[str, Optional[PartSource]] = field(default_factory=dict)   # by HDPT EditorID
    tones: Dict[str, Tuple[Dict[str, List[str]], Optional[str]]] = field(default_factory=dict)
    textures: Dict = field(default_factory=dict)          # _load's cache
    face_maps: Dict[str, 'FaceMaps'] = field(default_factory=dict)
    written: set = field(default_factory=set)             # mesh names written
    shared: Dict[str, Path] = field(default_factory=dict)  # _link_or_write's cache
    normals: List[Tuple[Path, np.ndarray]] = field(default_factory=list)   # waiting for texconv
    problems: List[str] = field(default_factory=list)
    missing: Dict[Tuple[str, Optional[str]], List[str]] = field(default_factory=dict)

    def race_tones(self, appearance):
        """({phenotype: texture per skin tone}, the race's FSTT), read once per race."""
        edid = appearance.cfg.editorid
        if edid not in self.tones:
            race = appearance.race
            fstt = next((records.text(s) for s in race.subrecords if s.signature == 'FSTT'), None)
            self.tones[edid] = (_face_tones(race, appearance.avm), fstt)
        return self.tones[edid]

    def maps(self, appearance) -> 'FaceMaps':
        edid = appearance.cfg.editorid
        if edid not in self.face_maps:
            fctp = next((records.text(s) for s in appearance.race.subrecords if s.signature == 'FCTP'),
                        DEFAULT_FCTP)
            self.face_maps[edid] = FaceMaps(self.data_dir, fctp, appearance.regions, self.work)
        return self.face_maps[edid]

    def part_source(self, hdpt, kept) -> Optional[PartSource]:
        """A head part's meshes and morphs, read once. A kept hair that can't be read is left out
        (it's an experiment), noted in problems; any other part's failure stops the bake."""
        if hdpt.editor_id not in self.sources:
            try:
                self.sources[hdpt.editor_id] = load_part_source(self.data_dir, hdpt, self.plugins,
                                                                self.assets, self.out_dir)
            except (OSError, ValueError) as e:
                if hdpt.editor_id not in kept:
                    raise
                self.sources[hdpt.editor_id] = None
                self.problems.append(f"kept hair {hdpt.editor_id} left out of the bake: {e}"
                                     + ("" if self.assets else " (give --assets for vanilla parts)"))
        return self.sources[hdpt.editor_id]

    def flush_normals(self, at_least: int = 1):
        if len(self.normals) >= at_least:
            write_normals(self.normals, self.work)
            self.normals = []


@dataclass
class FacePlan:
    """One NPC's bake, from its records: nothing read from disk yet."""
    change: object
    appearance: object
    phenotype: str                        # a child's: the sex's default
    default: str                          # the sex's default phenotype
    bases: List[str]                      # the phenotype's texture per skin tone
    tones: Dict[str, List[str]]           # every phenotype's, for the region blend
    home: str                             # the plugin the NPC is defined in
    ident: str                            # its object ID, as FaceGen files are named
    parts: List                           # its head parts, extra parts included
    kept: set                             # EditorIDs of its kept hair (and their extra parts)


def plan_npc_face(change, appearance, ctx: FaceGenContext) -> Optional[FacePlan]:
    """What to bake for one NPC, or None when it can't be (noted in ctx.missing or ctx.problems)."""
    from fsftools import formids
    from fsftools.formid_remap import defining_plugin
    tones, fstt = ctx.race_tones(appearance)
    who = change.npc_editorid
    default = ('female' if change.sex == 'FEMALE' else 'male') + '_default'
    phenotype = change.phenotype or default          # a child has none: the default all over
    bases = tones.get(phenotype)
    if bases is None:
        ctx.missing.setdefault((phenotype, fstt), []).append(who)
        return None
    if change.new_ston >= len(bases):
        ctx.problems.append(f"{who}: skin tone {change.new_ston} is past the {len(bases)} of {phenotype}")
        return None
    return FacePlan(
        change, appearance, phenotype, default, bases, tones,
        home=defining_plugin(change.source, ctx.plugins).file_path.name,
        ident=f'{formids.object_id(int(change.source.form_id.value), change.source.plugin):08X}',
        parts=_with_extra_parts(change.head_parts, ctx.plugins),
        kept={h.editor_id for h in _with_extra_parts(change.kept_hair, ctx.plugins)})


def bake_geometry(plan: FacePlan, ctx: FaceGenContext) -> List:
    """The NPC's head nif and the meshes it names, each mesh written once. Returns the parts baked."""
    weights = _weights(plan.change)
    shapes, baked = [], []
    for hdpt in plan.parts:
        if hdpt.get_subrecord('MODL') is None:
            continue
        source = ctx.part_source(hdpt, plan.kept)
        if source is None:
            continue
        mesh = bake_mesh(source, weights)
        if mesh.name not in ctx.written:
            path = ctx.out_dir / 'Geometries' / (mesh.name.replace('\\', os.sep) + '.mesh')
            safe_write.write_bytes(path, mesh.data)
            ctx.written.add(mesh.name)
        shapes.append((hdpt.editor_id, source, mesh))
        baked.append(hdpt)
    nif = ctx.out_dir / 'Meshes' / 'Actors' / 'Character' / 'FaceGenData' / 'FaceGeom' / plan.home / f'{plan.ident}.NIF'
    safe_write.write_bytes(nif, build_nif(shapes))
    return baked


def bake_textures(plan: FacePlan, baked_parts: List, ctx: FaceGenContext):
    """The NPC's colour, AO, roughness and normal maps. Normals wait in ctx for texconv."""
    change, appearance = plan.change, plan.appearance
    tex = ctx.out_dir / 'Textures' / 'Actors' / 'Character' / 'FaceCustomization' / plan.home
    tex.mkdir(parents=True, exist_ok=True)
    maps = ctx.maps(appearance)
    region = maps.region_weights(plan.phenotype, plan.default, change.morph_groups)
    bases = {}
    for phenotype, weight in region.items():
        listed = plan.tones.get(phenotype) or plan.bases
        path = listed[min(change.new_ston, len(listed) - 1)]
        bases[path] = bases[path] + weight if path in bases else weight
    # Follicle masks (a hair's or beard's NAM3) paint on top of the tints, at full strength.
    follicles = follicle_layers(mask_painting_parts(baked_parts, plan.kept), change.source, appearance.avm)
    layers = [(t.texture, t.color, t.intensity) for t in change.tints]
    layers += [(path, colour, FULL_INTENSITY) for path, colour in follicles]
    write_color_dds(tex / f'{plan.ident}_Color.dds',
                    composite_face(ctx.data_dir, bases, layers, ctx.textures, ctx.assets, ctx.out_dir))
    scars = scar_layers(change)        # a scarred NPC's maps are its own, not the phenotype's
    for suffix in ('ao', 'rough'):
        channel = maps.blend(suffix, region)
        channel = (lay_scars(channel, suffix, scars, ctx) if scars else channel)[..., 0]
        if suffix == 'rough' and follicles:
            channel = follicle_rough(channel, [(_load(ctx.data_dir, p, ctx.textures, ctx.assets, ctx.out_dir), c)
                                              for p, c in follicles])
        _link_or_write(ctx.shared, tex / f'{plan.ident}_{suffix}.dds', lambda p, c=channel: write_r8_dds(p, c))
    normal = maps.blend('normal', region)
    ctx.normals.append((tex / f'{plan.ident}_Normal.dds', lay_scars(normal, 'normal', scars, ctx) if scars else normal))
    ctx.flush_normals(at_least=40)


def split_children(changes, appearances) -> Tuple[list, list]:
    """(adults, children) of the changes. The game never reads a child's FaceGen -- vanilla ships
    none for its ChildRace NPCs -- and builds the face at runtime from the head part, its material
    colour swapped for the STON entry of the child race's FSTT list. So children aren't baked."""
    kids = {a.cfg.child_race_editorid for a in appearances.values() if a.cfg.child_race_editorid}
    return ([c for c in changes if c.new_race_edid not in kids],
            [c for c in changes if c.new_race_edid in kids])


def bake_all(changes, appearances, plugins, data_dir, out_dir, log=print,
             assets: Optional[Path] = None) -> Tuple[int, List[str]]:
    """Bake every planned adult NPC under out_dir; children are left out (split_children).
    Returns (baked, problems)."""
    from fsftools.progress import Progress
    changes, _children = split_children(changes, appearances)
    baked = 0
    with tempfile.TemporaryDirectory() as td, Progress('FaceGen', len(changes)) as bar:
        ctx = FaceGenContext(Path(data_dir), Path(out_dir), plugins, Path(td), assets)
        for change in changes:
            bar.update(1, change.npc_editorid)
            appearance = appearances[change.new_race_edid]
            plan = plan_npc_face(change, appearance, ctx)
            if plan is None:
                continue
            bake_textures(plan, bake_geometry(plan, ctx), ctx)
            baked += 1
        ctx.flush_normals()
    for (phenotype, fstt), names in ctx.missing.items():
        ctx.problems.append(f"{len(names)} NPCs not baked: {phenotype} is not an entry of the race's face "
                            f"skin tones ({fstt}), and the CK bakes those with a black base. "
                            f"First few: {', '.join(names[:5])}")
    return baked, ctx.problems
