"""The bake: each chosen variant's colour texture, material and nifs, the tails, and the manifest
the plugin builder reads (crowd_builder)."""
import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional

from fsftools import uvpaint
from fsftools.bodies import BODY_NAMES
from fsftools.tintbake.files import (colour_texture, composite, derive_material, game_rel, load_material,
                                     albedo_texture, check_head_weights, load_texture, nif_material,
                                     retarget_nif, write_body_nifs, write_material)
from fsftools.tintbake.options import Options, RaceTail, for_sex, parse_color, read_options
from fsftools.tintbake.recipe import Recipe, RecipeError, under
from fsftools.tintbake.variants import Variant, find_beards, find_heads, group_heads, heads_folder, pick, variant_space


@dataclass
class TailSource:
    """Everything bake_tails needs from the data folders, found without writing anything."""
    nif: str                         # the tail's nif
    mat_rel: str                     # its material, under Data
    doc: dict                        # the material
    old: str                         # the texture each tone replaces: the material's albedo
    group: List[str]                 # the body texture per skin tone, for the recipe's sex


@dataclass
class HeadInfo:
    """Where a head's variant files go, and the material they derive from."""
    mat_rel: str
    doc: dict
    meshes: str                      # under Meshes
    materials: str                   # under Data
    textures: str                    # under Data


@dataclass
class Ready:
    """What preflight found: what the bake reads before it writes."""
    uvmap: dict
    infos: Dict[str, HeadInfo]       # by head nif
    tail: Optional[TailSource]


@dataclass
class ManifestEntry:
    """A variant in the manifest. `nifs` (by body type) are the baked head; `beard_nifs` (by body
    type, under Meshes) the beard fitted to it, used as exported."""
    name: str
    head: str
    tone: int
    nif: str
    nifs: Dict[str, str]
    material: str
    texture: str
    beard: Optional[str] = None
    beard_nifs: Optional[Dict[str, str]] = None

    def to_json(self) -> dict:
        out = {'name': self.name, 'head': self.head, 'tone': self.tone, 'nif': self.nif,
               'nifs': self.nifs, 'material': self.material, 'texture': self.texture}
        if self.beard:
            out['beard'], out['beard_nifs'] = self.beard, self.beard_nifs
        return out


def tail_tones(doc, body_tones, sex, who):
    """The texture a tail's material has now, and the body tones to replace it with.

    The texture is the material's albedo, whatever it is: a race can wear another race's tail
    (the wolf wears the fox's brush tail, fox texture and all). The tones are the recipe's
    sex's, so they number what its heads do."""
    return albedo_texture(doc, who), for_sex(body_tones, sex)


def tail_source(r: Recipe, tail: RaceTail) -> TailSource:
    """The tail's nif and material, and which of its textures each tone replaces."""
    nif = r.data_file('Meshes', tail.nif)
    if nif is None:
        raise RecipeError(f"tail nif {tail.nif} not found under the data folders")
    mat_rel = nif_material(nif)
    doc = load_material(r, mat_rel, nif)
    old, group = tail_tones(doc, tail.body_tones, r.sex, mat_rel)
    return TailSource(nif, mat_rel, doc, old, group)


def bake_tails(r: Recipe, tail: RaceTail, tones, log, src: Optional[TailSource] = None) -> Dict[int, str]:
    """One copy of the race's tail per skin tone in `tones`, its material switched to that tone's
    body texture. Returns {tone: nif path under Meshes}.

    The race is in every name (Tail_FSFWolfRace_sk0.nif): races share tails, and each bakes its own
    colours. Named by tail and tone alone, the wolf's bake of the fox's brush tail overwrote the
    fox's tones 0-7 (2026-11-30)."""
    src = src or tail_source(r, tail)
    stem = os.path.splitext(os.path.basename(tail.nif))[0]
    mat_stem = os.path.splitext(os.path.basename(src.mat_rel))[0]
    out = {}
    for tone in sorted(tones):
        mat_game = os.path.join(os.path.dirname(src.mat_rel), 'Variants',
                                f"{mat_stem}_{r.race}_sk{tone}.mat").replace(os.sep, '\\')
        write_material(r.out, mat_game, derive_material(src.doc, mat_game, 'Data\\' + src.group[tone], old=src.old))
        nif_rel = os.path.join(os.path.dirname(tail.nif), 'Variants',
                               f"{stem}_{r.race}_sk{tone}.nif").replace(os.sep, '\\')
        dst = under(r.out, 'Meshes', nif_rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        retarget_nif(src.nif, dst, src.mat_rel, mat_game)
        out[tone] = nif_rel
        log(f"  tail {nif_rel}")
    return out


def head_info(r: Recipe, head) -> HeadInfo:
    mat_rel = nif_material(head)                                   # Materials\...\x.mat
    doc = load_material(r, mat_rel, head)
    color = colour_texture(doc)                                    # Data\Textures\...\x.dds
    tex_dir = os.path.dirname(color.split('\\', 1)[1] if color.lower().startswith('data\\') else color)
    return HeadInfo(mat_rel, doc, meshes=os.path.join(game_rel(os.path.dirname(head), 'Meshes'), 'Variants'),
                    materials=os.path.join(os.path.dirname(mat_rel), 'Variants'),
                    textures=os.path.join(tex_dir, 'variants'))


def manifest_entry(v: Variant, nifs, mat_game, color_game) -> ManifestEntry:
    entry = ManifestEntry(v.name, os.path.basename(v.head), v.tone,
                          nifs.get('average', next(iter(nifs.values()))), nifs, mat_game, color_game)
    if v.beard:
        entry.beard = v.beard
        entry.beard_nifs = {BODY_NAMES[b]: game_rel(p, 'Meshes') for b, p in sorted(v.beard_nifs.items())}
    return entry


def read_uvmap(r: Recipe):
    """The recipe's uv map, and every part in it given a role in [parts]."""
    if not os.path.exists(r.uvmap):
        raise RecipeError(f"uv map {r.uvmap} not found. uv_transfer.py writes it next to the .blend "
                          f"it ran from, named after the joined mesh: copy it here or point "
                          f"`uvmap` at it")
    m = uvpaint.read_map(r.uvmap)
    missing = [str(p) for p in m['parts'] if str(p) not in r.parts]
    if missing:
        raise RecipeError(f"[parts] doesn't say what paints: {', '.join(missing)} "
                          f"(the parts in {os.path.basename(r.uvmap)})")
    return m


def preflight(r: Recipe, opts: Options, chosen: List[Variant]) -> Ready:
    """Everything the bake reads before it writes: the uv map, each head's material, the tail.
    A dry run stops after this, so it finds what a bake would stop on."""
    return Ready(read_uvmap(r), {v.head: head_info(r, v.head) for v in chosen},
                 tail_source(r, opts.tail) if opts.tail else None)


def paint_variant(r: Recipe, opts: Options, v: Variant, uvmap, cache):
    """The variant's colour texture in the crowd-head layout, H x W x 3."""
    face, hands = opts.tones[v.tone]
    layers = [(load_texture(r, p, cache), c, 1.0) for _, p, c in v.layers]    # c: mask_colors()' rgba
    face_img = composite(load_texture(r, face, cache), layers)
    textures = {}
    for part, role in r.parts.items():
        if role == 'face':
            textures[part] = face_img
        elif role == 'hands':
            textures[part] = load_texture(r, hands, cache)
        elif role == 'eyes':
            textures[part] = load_texture(r, v.eye, cache)
        elif role == 'teeth':
            textures[part] = load_texture(r, v.teeth, cache)
        elif role.startswith('#'):
            textures[part] = parse_color(role)[:3]
        else:
            textures[part] = load_texture(r, role, cache)
    return uvpaint.paint(uvmap, textures, size=r.size)[..., :3]


def bake(r: Recipe, force=False, dry_run=False, log=print, manifest: Optional[str] = None) -> List[Variant]:
    """Bake the recipe's variants under r.out and write the manifest beside the recipe:
    <recipe>.variants.json, or `manifest` (a file name) for a bake that isn't the recipe's own set."""
    opts = read_options(r)
    heads = find_heads(r.heads)
    groups = group_heads(heads)
    beards = find_beards(heads_folder(r.heads), r.beards, list(groups)) if r.beards is not None else None
    space = variant_space(r, opts, heads, beards, log=log)
    chosen = pick(space, r.limit, r.seed)
    log(f"{len(space)} combinations over {len(groups)} head(s); baking {len(chosen)}")
    for head, bodies in groups.items():
        fitted = sorted((beards or {}).get(head, {}))
        mine = [v for v in space if v.stem == head]
        breeds = sorted({v.breed for v in mine if v.breed})
        log(f"  {head}: {', '.join(BODY_NAMES[b] for b in sorted(bodies))}"
            + (f"; beards {', '.join(fitted) or 'none'}" if beards is not None else '')
            + (f"; breed {', '.join(breeds)}, tones {sorted({v.tone for v in mine})}" if breeds else ''))
    check_head_weights(r, heads, log)
    ready = preflight(r, opts, chosen)
    if dry_run:
        for v in chosen:
            log(f"  {v.name}")
        return chosen

    cache, manifest, pngs = {}, [], set()
    baked = {}                           # base name -> its nifs: one bake serves every beard
    for v in chosen:
        info = ready.infos.setdefault(v.head, head_info(r, v.head))
        name = v.base                    # the beard doesn't change the texture
        tex_rel = os.path.join(info.textures, name + '_color.png')
        mat_game = os.path.join(info.materials, name + '.mat').replace(os.sep, '\\')
        dds = under(r.out, os.path.splitext(tex_rel)[0] + '.dds')
        color_game = 'Data\\' + os.path.splitext(tex_rel)[0].replace(os.sep, '\\') + '.dds'
        if name in baked:
            manifest.append(manifest_entry(v, baked[name], mat_game, color_game))
            log(f"  {v.name} (shares {name})")
            continue
        if force or not os.path.exists(dds):
            png = under(r.out, tex_rel)
            os.makedirs(os.path.dirname(png), exist_ok=True)
            uvpaint.save_image(paint_variant(r, opts, v, ready.uvmap, cache), png)
            pngs.add(os.path.dirname(png))
        write_material(r.out, mat_game, derive_material(info.doc, mat_game, color_game))
        baked[name] = write_body_nifs(v.bodies, r.out, info.meshes, name, mat_game)
        manifest.append(manifest_entry(v, baked[name], mat_game, color_game))
        log(f"  {v.name}")

    if pngs:
        convert_dds(pngs, log)
    result = {'race': r.race, 'sex': r.sex, 'recipe': r.name + '.toml', 'variants': [e.to_json() for e in manifest]}
    if r.beards is not None and r.beards.colors:
        result['beard_colors'] = r.beards.colors
    if opts.tail:
        nifs = bake_tails(r, opts.tail, {v.tone for v in chosen}, log, src=ready.tail)
        result['tail'] = {'addon': opts.tail.addon, 'nifs': {str(k): v for k, v in nifs.items()}}
    path = os.path.join(r.dir, manifest or r.name + '.variants.json')     # not in the mod
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, indent=2)
    log(f"Wrote {path}")
    return chosen


def convert_dds(folders, log):
    from fsftools import texconv as tc
    texconv = tc.find_texconv()
    if not texconv:
        raise RecipeError("texconv.exe not found -- set TEXCONV")
    for folder in sorted(folders):
        jobs, _ = tc.plan(folder, tc.DEFAULT_COLOR_FORMAT, False)
        failed = tc.convert(texconv, jobs)
        if failed:
            raise RecipeError(f"texconv failed on {len(failed)} file(s) in {folder}")
