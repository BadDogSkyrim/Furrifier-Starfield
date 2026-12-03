"""Copy several parts' textures onto one mesh made by joining them.

A Starfield crowd head is head, eyes, mouth, tongue and hands joined into one mesh with one
texture set, its UVs repacked. This builds that texture set from the parts' own textures, in two
stages:

MAP, once, inside Blender. Select the parts, make the joined mesh active, open this file in the
Text Editor and Run Script. Every triangle of the joined mesh is matched to the part triangle it
is a copy of, and the result is written to "<active object>.uvmap.npz" next to the .blend. Beside
it goes "<active object>.paint.ps1", the paint commands for this set of objects: AO, colour,
normal and rough (and metal if a part has one), each part's texture the file its material uses.
Run it from PowerShell, after filling in any <placeholder> where a material has no such file.

    Headless: blender <file.blend> --background --python uv_transfer.py --
                  map --target CrowdHead --parts CanineMaleHead "RightEye:0:LOD0" ... [--out x.npz]

PAINT, once per texture type, with ordinary Python (numpy + Pillow):

    python uv_transfer.py paint --map CrowdHead.uvmap.npz --out CrowdHead_color.png
        --part "CanineMaleHead=male_fox_color.png" --part "Hands_3rd_M:0:LOD0=#b07a4a" ...

    --part NAME=FILE|#hex   one per part in the map, any order. FILE is .png or .dds; #rrggbb,
                            #rrggbbaa or #gg is a flat colour, for a part with no such texture.
    --size N                output size; defaults to the largest input texture.
    --normal                the textures are normal maps: each pixel is turned with its triangle.
    --opengl                ... OpenGL normal maps (green up). Starfield's are DirectX (green down).
    --pad N                 extend each island's colour N pixels outward (default 16).
    --bits 8|16             PNG bit depth (default 8; 16 with --normal).
"""
import argparse
import os
import sys

import numpy as np

try:
    import bpy
    if not hasattr(bpy, 'context'):   # a stray `bpy` folder in site-packages, not Blender
        bpy = None
except ImportError:
    bpy = None


class MapError(Exception):
    """The joined mesh has faces that match no part. `faces` holds their polygon indices."""
    def __init__(self, msg, faces):
        super().__init__(msg)
        self.faces = faces


# --- Map (Blender) -------------------------------------------------------------------------------

def _world_verts(obj):
    """The mesh's own vertices (no modifiers) in world space."""
    me = obj.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    M = np.array(obj.matrix_world, np.float64)
    return co.reshape(-1, 3).astype(np.float64) @ M[:3, :3].T + M[:3, 3]


def _loop_uvs(obj):
    me = obj.data
    if me.uv_layers.active is None:
        raise MapError(f"{obj.name} has no UV map", [])
    uv = np.empty(len(me.loops) * 2, np.float32)
    me.uv_layers.active.data.foreach_get('uv', uv)
    return uv.reshape(-1, 2).astype(np.float64)


def _material_indices(obj):
    me = obj.data
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('material_index', mi)
    return mi


def part_list(objects):
    """The parts the objects make: one per object, or one per material in use when an object's
    faces use several (each material has its own texture). Returns [(name, object, material
    index or None for the whole object)]; a split part is named "<object>:<material>"."""
    out = []
    for o in objects:
        used = sorted(set(_material_indices(o).tolist()))
        if len(used) < 2:
            out.append((o.name, o, None))
            continue
        for i in used:
            mat = o.data.materials[i] if i < len(o.data.materials) else None
            out.append((f"{o.name}:{mat.name if mat else f'slot{i}'}", o, i))
    return out


def build_map(target, parts, tol=1e-3):
    """Match every triangle of `target` to the triangle of one of `parts` it is a copy of.

    A target triangle matches when its three corners sit, within `tol`, on vertices of a single
    face of one part object; each corner then takes the UV that face gives its vertex, so seams
    come out right. That face's material says which part it is (see part_list). Faces deleted
    from the target don't matter. Raises MapError naming the target faces that match nothing.
    Returns the map as a dict of arrays: `parts` (names), `part` (index per triangle), `tgt_uv`
    and `src_uv` (triangle x corner x uv)."""
    from mathutils.kdtree import KDTree

    plist = part_list(parts)
    names = [n for n, _o, _i in plist]
    obj_names = [p.name for p in parts]
    part_of = []   # per object: material index -> part index
    for p in parts:
        ids = {i: k for k, (_n, o, i) in enumerate(plist) if o is p}
        part_of.append(ids)
    pmats = [_material_indices(p) for p in parts]
    pverts, puvs, ploops, pfaces_of = [], [], [], []
    for p in parts:
        me = p.data
        pverts.append(_world_verts(p))
        puvs.append(_loop_uvs(p))
        lv = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get('vertex_index', lv)
        starts = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get('loop_start', starts)
        totals = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get('loop_total', totals)
        ploops.append((lv, starts, totals))
        faces_of = [[] for _ in range(len(me.vertices))]
        for f, (s, n) in enumerate(zip(starts, totals)):
            for v in lv[s:s + n]:
                faces_of[v].append(f)
        pfaces_of.append(faces_of)

    offsets = np.cumsum([0] + [len(v) for v in pverts])
    kd = KDTree(int(offsets[-1]))
    for pi, co in enumerate(pverts):
        for vi, c in enumerate(co):
            kd.insert(c, int(offsets[pi] + vi))
    kd.balance()

    def owner(gid):
        pi = int(np.searchsorted(offsets, gid, side='right') - 1)
        return pi, gid - int(offsets[pi])

    me = target.data
    tco = _world_verts(target)
    tuv = _loop_uvs(target)
    if hasattr(me, 'calc_loop_triangles'):
        me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tri_v = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get('vertices', tri_v)
    tri_l = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get('loops', tri_l)
    tri_p = np.empty(nt, np.int32)
    me.loop_triangles.foreach_get('polygon_index', tri_p)
    tri_v, tri_l = tri_v.reshape(-1, 3), tri_l.reshape(-1, 3)

    cand = {}   # target vertex -> {(part, part vertex)}

    def candidates(v):
        if v not in cand:
            cand[v] = {owner(gid) for _co, gid, _d in kd.find_range(tco[v], tol)}
        return cand[v]

    part = np.empty(nt, np.int16)
    src = np.empty((nt, 3, 2))
    failed = {}
    for t in range(nt):
        cs = [candidates(int(v)) for v in tri_v[t]]
        faces = None
        for c in cs:
            fs = {(pi, f) for pi, pv in c for f in pfaces_of[pi][pv]}
            faces = fs if faces is None else faces & fs
        if not faces:
            failed.setdefault(int(tri_p[t]), t)
            continue
        pi, f = min(faces)
        lv, starts, totals = ploops[pi]
        s, n = starts[f], totals[f]
        for k, c in enumerate(cs):
            loop = next(s + j for j in range(n) if (pi, int(lv[s + j])) in c)
            src[t, k] = puvs[pi][loop]
        ids = part_of[pi]
        part[t] = ids[None] if None in ids else ids[int(pmats[pi][f])]

    if failed:
        msg = [f"{len(failed)} face(s) of {target.name} don't sit on any part's face:"]
        for fi in list(failed)[:5]:
            c = tco[me.polygons[fi].vertices].mean(axis=0)
            _co, gid, dist = kd.find(c)
            msg.append(f"  face {fi} at ({c[0]:.3f}, {c[1]:.3f}, {c[2]:.3f}), "
                       f"{dist:.3f} from {obj_names[owner(gid)[0]]}")
        raise MapError("\n".join(msg), sorted(failed))

    return {'parts': np.array(names), 'part': part, 'tgt_uv': tuv[tri_l], 'src_uv': src,
            'target': np.array(target.name)}


# The same two as fsftools.uvpaint's, which paints with them: this file runs inside Blender, where
# FSFTools may not be on the path (tests/test_uv_transfer.py checks they agree).
def _uv_linear(src, tgt):
    """Per triangle, the 2x2 map taking source-UV edges to target-UV edges, or None if flat."""
    Es = np.stack([src[:, 1] - src[:, 0], src[:, 2] - src[:, 0]], axis=-1)
    Et = np.stack([tgt[:, 1] - tgt[:, 0], tgt[:, 2] - tgt[:, 0]], axis=-1)
    ok = np.abs(np.linalg.det(Es)) > 1e-14
    A = np.zeros_like(Es)
    A[ok] = Et[ok] @ np.linalg.inv(Es[ok])
    return A, ok


def _rotations(A):
    """The rotation (or reflection) part of each 2x2 map: the nearest orthogonal matrix."""
    U, _S, Vt = np.linalg.svd(A)
    return U @ Vt


def map_report(m):
    """Per part: triangle count, typical UV scale and rotation, mirrored count."""
    A, ok = _uv_linear(m['src_uv'], m['tgt_uv'])
    R = _rotations(A)
    det = np.linalg.det(A)
    rep = {}
    for pi, name in enumerate(m['parts']):
        sel = (m['part'] == pi) & ok
        if not sel.any():
            rep[str(name)] = {'triangles': int((m['part'] == pi).sum()), 'scale': 0.0,
                              'scale_range': (0.0, 0.0), 'rotation': 0, 'mirrored': 0}
            continue
        scale = np.sqrt(np.abs(det[sel]))
        ang = np.round(np.degrees(np.arctan2(R[sel, 1, 0], R[sel, 0, 0]))).astype(int) % 360
        vals, counts = np.unique(ang, return_counts=True)
        rep[str(name)] = {'triangles': int((m['part'] == pi).sum()),
                          'scale': float(np.median(scale)),
                          'scale_range': (float(np.percentile(scale, 5)),
                                          float(np.percentile(scale, 95))),
                          'rotation': int(vals[np.argmax(counts)]),
                          'mirrored': int((det[sel] < 0).sum())}
    return rep


def write_map(path, m):
    np.savez_compressed(path, **m)


# Which sockets carry each texture type: an SF Layer group's inputs, or Blender's own nodes.
_CHANNELS = {
    'color':  ({'Albedo', 'Base Color'}, {'BSDF_DIFFUSE': 'Color'}),
    'normal': ({'Normal Tex'}, {'NORMAL_MAP': 'Color'}),
    'rough':  ({'Roughness'}, {}),
    'metal':  ({'Metallic'}, {}),
    'ao':     ({'AO'}, {}),
}


def _images_feeding(sock):
    """Image nodes upstream of a socket, through anything but group nodes (a group's inputs are
    reached directly, as sockets of their own)."""
    found, seen, todo = set(), set(), [sock]
    while todo:
        s = todo.pop()
        for link in s.links:
            n = link.from_node
            if n.name in seen:
                continue
            seen.add(n.name)
            if n.type == 'TEX_IMAGE':
                if n.image is not None:
                    found.add(n.image)
            elif n.type != 'GROUP':
                todo.extend(i for i in n.inputs if i.is_linked)
    return found


# Starfield import stamps each SF Layer node with its layer index; 0 is the base layer.
_SF_LAYER_KEY = 'pyn_sf_layer'


def material_textures(obj, index=None):
    """{channel: (file path or None, note)} from the object's materials, or just the one in
    slot `index`. Where a Starfield material's layers feed a channel from several images (skin's
    detail layers: pores, cheeks, lips), the lowest layer's image is the one used."""
    # {channel: {layer index, or None off any SF layer: images}}
    images = {ch: {} for ch in _CHANNELS}
    mats = obj.data.materials if index is None else obj.data.materials[index:index + 1]
    for mat in mats:
        if mat is None or not mat.node_tree:
            continue
        for n in mat.node_tree.nodes:
            layer = n.get(_SF_LAYER_KEY) if n.type == 'GROUP' else None
            for ch, (names, by_type) in _CHANNELS.items():
                socks = [i for i in n.inputs if i.name in names and i.is_linked]
                if n.type in by_type and by_type[n.type] in n.inputs:
                    socks.append(n.inputs[by_type[n.type]])
                for s in socks:
                    images[ch].setdefault(layer, set()).update(_images_feeding(s))
    out = {}
    for ch, by_layer in images.items():
        by_layer = {k: v for k, v in by_layer.items() if v}
        ims = set().union(*by_layer.values()) if by_layer else set()
        note = ''
        layered = sorted(k for k in by_layer if k is not None)
        if len(ims) > 1 and layered and len(by_layer[layered[0]]) == 1:
            ims = by_layer[layered[0]]
            skipped = sorted({i.name for k in by_layer if k != layered[0] for i in by_layer[k]} - {i.name for i in ims})
            note = f"layer {layered[0]}'s map; detail layers' skipped: {', '.join(skipped)}"
        if len(ims) == 1:
            im = next(iter(ims))
            path = bpy.path.abspath(im.filepath) if im.filepath else ''
            out[ch] = (os.path.normpath(path), note) if path and os.path.isfile(path) else \
                (None, f"image {im.name} has no file on disk")
        elif ims:
            out[ch] = (None, "several images: " + ", ".join(sorted(i.name for i in ims)))
        else:
            out[ch] = (None, "nothing plugged in")
    return out


# The layers the script paints, in its order, with their headings. Metal only when a part has one.
_LAYERS = [('ao', 'AO'), ('color', 'Color'), ('normal', 'Normal'), ('rough', 'Rough'), ('metal', 'Metal')]


def paint_script(map_path, target, parts):
    """A PowerShell script: one paint command per texture layer, each part's texture the file its
    material uses. A part with no such file gets a <placeholder>, and a comment says why."""
    script = os.path.abspath(__file__) if os.path.isfile(__file__) else 'uv_transfer.py'
    folder = os.path.dirname(map_path)
    plist = part_list(parts)
    tex = {name: material_textures(o, i) for name, o, i in plist}
    lines = [f"# Paint commands for {target.name}, written by uv_transfer.py with the map.",
             "# Textures come from the parts' materials; fill in any <placeholder>.", ""]
    for ch, heading in _LAYERS:
        if ch == 'metal' and not any(tex[name][ch][0] for name, _o, _i in plist):
            continue
        out = os.path.join(folder, f"{_safe_name(target.name)}_{ch}.png")
        cmd = [f'python "{script}" paint']
        if ch == 'normal':
            cmd.append('--normal')
        cmd += [f'--map "{map_path}"', f'--out "{out}"']
        lines.append(f"# {heading}:")
        for name, _o, _i in plist:
            path, note = tex[name][ch]
            cmd.append(f'--part "{name}={path or f"<{name} {ch}>"}"')
            if note:
                lines.append(f"#   {name}: {note}")
        lines.append(" `\n".join(cmd))
        lines.append("")
    return "\n".join(lines)


def write_paint_script(map_path, target, parts):
    """paint_script beside the map, as <map name>.paint.ps1. Returns its path."""
    path = map_path[:-len(".uvmap.npz")] if map_path.endswith(".uvmap.npz") else os.path.splitext(map_path)[0]
    path += ".paint.ps1"
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(paint_script(map_path, target, parts))
    return path


def print_report(m, map_path=None, target=None, parts=None):
    print(f"uv_transfer: {len(m['part'])} triangles of {m['target']} mapped")
    for name, r in map_report(m).items():
        lo, hi = r['scale_range']
        print(f"  {name}: {r['triangles']} triangles, scale {r['scale']:.3f} "
              f"({lo:.3f}-{hi:.3f}), rotated {r['rotation']} deg, {r['mirrored']} mirrored")
    if map_path:
        script = write_paint_script(map_path, target, parts)
        print(f"Map written to {map_path}")
        print(f"Paint script written to {script}\n")
        print(paint_script(map_path, target, parts))
        return script


def _safe_name(name):
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


def select_faces(obj, faces):
    """Select exactly these faces, with their edges and vertices, so Edit Mode shows them in
    any select mode. Everything else is deselected."""
    me = obj.data
    sel = np.zeros(len(me.polygons), bool)
    sel[list(faces)] = True
    starts = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('loop_start', starts)
    totals = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('loop_total', totals)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get('vertex_index', lv)
    le = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get('edge_index', le)
    in_sel = np.zeros(len(me.loops), bool)
    for f in faces:
        in_sel[starts[f]:starts[f] + totals[f]] = True
    vsel = np.zeros(len(me.vertices), bool)
    vsel[lv[in_sel]] = True
    esel = np.zeros(len(me.edges), bool)
    esel[le[in_sel]] = True
    me.polygons.foreach_set('select', sel)
    me.vertices.foreach_set('select', vsel)
    me.edges.foreach_set('select', esel)
    me.update()


def run_in_blender():
    """Text Editor: the active object is the target, the other selected meshes are the parts."""
    if bpy.context.mode != 'OBJECT':
        raise RuntimeError("uv_transfer: switch to Object Mode first")
    target = bpy.context.view_layer.objects.active
    parts = [o for o in bpy.context.selected_objects if o is not target and o.type == 'MESH']
    if target is None or target.type != 'MESH' or not parts:
        raise RuntimeError("uv_transfer: select the parts, then make the joined mesh active")
    folder = os.path.dirname(bpy.data.filepath) or os.getcwd()
    map_path = os.path.join(folder, _safe_name(target.name) + ".uvmap.npz")
    try:
        m = build_map(target, parts)
    except MapError as e:
        if e.faces:
            select_faces(target, e.faces)
            print(f"{e}\nThose faces are selected in {target.name}; no map written.")
        raise
    write_map(map_path, m)
    script = print_report(m, map_path, target, parts)

    def draw(menu, _context):
        menu.layout.label(text=f"Map: {map_path}")
        menu.layout.label(text=f"Paint script: {script}")
    try:
        bpy.context.window_manager.popup_menu(draw, title="uv_transfer", icon='INFO')
    except Exception:   # no window: run from a script with no UI
        pass


def run_headless(argv):
    ap = argparse.ArgumentParser(prog="uv_transfer.py -- map")
    ap.add_argument('command', choices=['map'])
    ap.add_argument('--target', required=True)
    ap.add_argument('--parts', nargs='+', required=True)
    ap.add_argument('--out')
    ap.add_argument('--tol', type=float, default=1e-3)
    a = ap.parse_args(argv)
    target = bpy.data.objects[a.target]
    parts = [bpy.data.objects[n] for n in a.parts]
    m = build_map(target, parts, a.tol)
    out = a.out or os.path.join(os.path.dirname(bpy.data.filepath),
                                _safe_name(target.name) + ".uvmap.npz")
    write_map(out, m)
    print_report(m, out, target, parts)


# --- Paint ---------------------------------------------------------------------------------------


# --- Image files ---------------------------------------------------------------------------------


def paint_main(argv):
    ap = argparse.ArgumentParser(prog="uv_transfer.py paint",
                                 description="Paint a joined mesh's texture from its parts'.")
    ap.add_argument('--map', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--part', action='append', default=[], metavar='NAME=FILE|#hex')
    ap.add_argument('--size', type=int)
    ap.add_argument('--normal', action='store_true')
    ap.add_argument('--opengl', action='store_true')
    ap.add_argument('--pad', type=int, default=16)
    ap.add_argument('--bits', type=int, choices=[8, 16])
    a = ap.parse_args(argv)

    m = read_map(a.map)
    textures = {}
    for spec in a.part:
        name, sep, value = spec.partition('=')
        if not sep:
            ap.error(f"--part needs NAME=FILE or NAME=#colour: {spec}")
        if value.startswith('<'):
            ap.error(f"fill in the texture for {name}: {value}")
        textures[name] = parse_flat(value) if value.startswith('#') else load_image(value)
    try:
        img = paint(m, textures, a.size, a.normal, a.opengl, a.pad)
    except ValueError as e:
        ap.error(str(e))
    bits = a.bits or (16 if a.normal else 8)
    save_image(img, a.out, bits)
    print(f"Wrote {a.out}: {img.shape[1]}x{img.shape[0]}, {img.shape[2]} channel(s), {bits}-bit")


def _paint_side():
    """fsftools/uvpaint.py, loaded by its path: it needs only numpy and Pillow, and inside Blender
    the fsftools package mustn't be imported (it would put PyNifly on the path a second time).
    None where it can't be found: run from Blender's Text Editor, the map side needs none of it."""
    import importlib.util
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fsftools', 'uvpaint.py')
        spec = importlib.util.spec_from_file_location('_fsftools_uvpaint', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (NameError, OSError, ImportError):
        return None


_uvpaint = _paint_side()
if _uvpaint is not None:
    load_image, paint, parse_flat, read_map, save_image = (
        _uvpaint.load_image, _uvpaint.paint, _uvpaint.parse_flat, _uvpaint.read_map, _uvpaint.save_image)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'paint':
        paint_main(sys.argv[2:])
    elif bpy is not None:
        args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
        if args:
            run_headless(args)
        else:
            run_in_blender()
    else:
        print(__doc__)
