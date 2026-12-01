"""The furrifier's hair stage: fit the source race's hair to each race's head (sf_furrify --hair).

Races sharing a head share the fitted hair: one fit per head and sex, named for the head
(Human_Female_Hair_Bob -> FSFCanine_Female_Hair_Bob), listing the races that want it. A race's TOML
picks its hairs with [hair] include/exclude (EditorID globs; no include means every hair).

A fitted HDPT is a copy of the source one with a new EditorID, model, race list and morphs, and
without its scalp mask (NAM3), which is drawn for the human face's UVs. Its
morphs have a key for each of the head's keys that moves it (hair_fit.fit_keys). The files go under
the output folder and the records into the hair plugin there, created if missing; a record with the
same EditorID is rewritten in place under its FormID, so a player's saved choice survives a rerun.

Each fitted hair records a digest of what it was made from. A rerun fits only the hairs whose digest
changed; the rest keep their files. A hair's cloth moves with it (hair_fit.fit_cloth). A hair's
extra parts (a hair tie, beads) are fitted with it, as one, and its fitted copy names their fitted
copies.

Child races (a race TOML's child_race_editorid, made by sf_child_race) get ChildRace's hairs the
same way, from the vanilla child heads (the boy's for male, the girl's for female) to the race's
head: <prefix>_<Sex>_Child_Hair_Bob, on <prefix>_ChildHairRaces, which lists only the child races.
Child hairs have no morphs and child races no chargen, so they get performance keys only, and they
aren't character-creator options. The race's [hair] include/exclude applies to them too.

The hair plugin also overrides the character creator's head-part lists with the winning list, what
each race's player plugin adds to it, and each sex's fitted hairs. The player plugins are alternatives,
only one active (race_data), so none is a master: the hair plugin must load after them.
"""
import fnmatch
import hashlib
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from fsftools import hair_fit
from fsftools.facegen import _load_morphs, _text, find_asset
from fsftools.race_data import FLAG_EXTRA_PART, FLAG_PLAYABLE, sex_flag

PART_FACE = 1
PART_HAIR = 3
HIDE_EAR = 'HideEar'
SEXES = ('MALE', 'FEMALE')
FIRST_ID = 0x800
LAST_ID = 0xFFF                 # a light plugin's own object IDs
SOURCE_RACE = 'HumanRace'
CHILD_SOURCE_RACE = 'ChildRace'
HAIR_PLUGIN = 'FSFHair.esm'
# The head parts the character creator offers, by sex (Starfield.esm FLSTs). A race sees those
# whose race list names it.
CHARGEN_LISTS = {'MALE': 0x3D9AF, 'FEMALE': 0x3D9B0}   # HeadPartsChargenOptionsMale/Female
FITTER_VERSION = 1            # bump when a change to the fit should refit every hair
# Every subrecord vanilla's hairs carry, plus TNAM. A hair with another (scripts, conditions) is
# skipped: its references wouldn't be remapped.
KNOWN_SUBS = {'EDID', 'FULL', 'MODL', 'FLLD', 'DATA', 'PNAM', 'NAM2', 'NAM3', 'RNAM', 'MNAM', 'HNAM', 'TNAM'}
REFERENCE_SUBS = ('TNAM', 'HNAM')


def _pnam(hdpt) -> Optional[int]:
    sr = hdpt.get_subrecord('PNAM')
    return struct.unpack('<I', sr.data[:4])[0] if sr is not None else None


def _flags(hdpt) -> int:
    sr = hdpt.get_subrecord('DATA')
    return sr.data[0] if sr is not None and sr.data else 0


def race_heads(plugins, race) -> Dict[str, object]:
    """The race's face HDPT for each sex, from its HEAD list."""
    out = {}
    for sr in race.get_subrecords('HEAD'):
        h = plugins.resolve_form_id(sr.get_form_id(0), race.plugin)
        if h is None or _pnam(h) != PART_FACE:
            continue
        for sex in SEXES:
            if _flags(h) & sex_flag(sex):
                out.setdefault(sex, h)
    return out


def _race_ids(plugins, flst) -> set:
    return {int(r.form_id.value) for r in (plugins.resolve_form_id(s.get_form_id(0), flst.plugin)
                                           for s in flst.get_subrecords('LNAM')) if r is not None}


def source_hairs(plugins, race, sex: str) -> List:
    """Playable hair parts the race can wear, for one sex, in EditorID order. Extra parts aren't
    listed: they come with the hair that names them."""
    from fsftools.plugin_loader import winning_records
    out = []
    want = int(race.form_id.value)
    for h in winning_records(plugins, 'HDPT'):
        if _pnam(h) != PART_HAIR:
            continue
        f = _flags(h)
        if not f & FLAG_PLAYABLE or f & FLAG_EXTRA_PART or not f & sex_flag(sex):
            continue
        if h.get_subrecord('MODL') is None:
            continue
        flst = plugins.resolve_reference(h, 'RNAM')
        if flst is None or want not in _race_ids(plugins, flst):
            continue
        out.append(h)
    return sorted(out, key=lambda h: h.editor_id or '')


def child_hairs(plugins, race) -> List:
    """The hair parts a child race wears, in EditorID order. Vanilla's child hairs carry no sex
    flags and two aren't Playable (NPCs only), so neither is asked for. Extra parts come with their
    hair."""
    from fsftools.plugin_loader import winning_records
    out = []
    want = int(race.form_id.value)
    for h in winning_records(plugins, 'HDPT'):
        if _pnam(h) != PART_HAIR or _flags(h) & FLAG_EXTRA_PART or h.get_subrecord('MODL') is None:
            continue
        flst = plugins.resolve_reference(h, 'RNAM')
        if flst is not None and want in _race_ids(plugins, flst):
            out.append(h)
    return sorted(out, key=lambda h: h.editor_id or '')


def section_heads(plugins, race) -> Dict[str, object]:
    """The race's face HDPT for each sex by the race's male and female head sections, for heads
    without sex flags (ChildRace's boy and girl heads)."""
    out, sex = {}, None
    for sr in race.subrecords:
        if sr.signature in ('MNAM', 'FNAM'):
            sex = 'MALE' if sr.signature == 'MNAM' else 'FEMALE'
        elif sr.signature == 'HEAD' and sex is not None:
            h = plugins.resolve_form_id(sr.get_form_id(0), race.plugin)
            if h is not None and _pnam(h) == PART_FACE:
                out.setdefault(sex, h)
    return out


def child_edid(source_edid: str, prefix: str, sex: str) -> str:
    """Human_Child_Hair_Bob -> <prefix>_<Sex>_Child_Hair_Bob: fitted once per sex."""
    rest = source_edid[len('Human_'):] if source_edid.lower().startswith('human_') else source_edid
    return f'{prefix}_{sex.capitalize()}_{rest}'


def head_prefix(head) -> str:
    """The head's EditorID up to its sex: FSFCanine_Female_Head -> FSFCanine."""
    edid = head.editor_id
    for sex in ('_Male', '_Female'):
        i = edid.find(sex)
        if i > 0:
            return edid[:i]
    raise ValueError(f'{edid}: no _Male/_Female in the head EditorID')


def fitted_edid(source_edid: str, prefix: str) -> str:
    """Human_Female_Hair_Bob -> <prefix>_Female_Hair_Bob; a name not starting Human_ gets the prefix."""
    if source_edid.lower().startswith('human_'):
        return prefix + source_edid[len('Human'):]
    return f'{prefix}_{source_edid}'


def head_folder(head) -> str:
    """The folder under Meshes\\Actors the head lives in: Actors\\fsfcanine\\... -> fsfcanine."""
    parts = Path(_text(head.get_subrecord('MODL')).replace('\\', '/')).parts
    if len(parts) < 2 or parts[0].lower() != 'actors':
        raise ValueError(f'{head.editor_id}: model {parts} is not under Actors')
    return parts[1]


def wants(edid: str, include: List[str], exclude: List[str]) -> bool:
    """Does a race's [hair] include/exclude take this hair? Globs, any case; no include = all."""
    e = edid.lower()
    if include and not any(fnmatch.fnmatch(e, g.lower()) for g in include):
        return False
    return not any(fnmatch.fnmatch(e, g.lower()) for g in exclude)


@dataclass
class HeadShape:
    shape: hair_fit.Shape
    head: hair_fit.Head                       # bone space, HideEar applied
    keys: Dict[str, Dict[str, hair_fit.Key]]  # 'chargen'/'performance' -> keys
    morph_dirs: Dict[str, str]                # 'chargen'/'performance' -> TCMP/TMPP folder
    ears: np.ndarray                          # vertices HideEar moves
    digest: str = ''                          # of the files it was read from

    def sources(self, part_bone: np.ndarray, ears_move_hair: bool) -> Dict[bool, hair_fit.Sources]:
        """Sources for ear keys [True] and the rest [False]: no ear vertices, unless the ears move
        the hair, when every key draws on every vertex."""
        if ears_move_hair:
            every = hair_fit.sources(self.head.verts, part_bone)
            return {True: every, False: every}
        no_ears = hair_fit.sources(self.head.verts, part_bone, ~self.ears)
        return {True: no_ears, False: no_ears}


class Assets:
    """Game files, loose in Data first, else in the unpacked vanilla assets."""

    def __init__(self, data_dir: Path, assets: Optional[Path]):
        self.data_dir, self.assets = Path(data_dir), assets

    def find(self, rel) -> Path:
        return find_asset(Path(rel), self.data_dir, self.assets)

    def mesh(self, name: str) -> Path:
        return self.find(Path('Geometries') / (name + '.mesh'))

    def shape(self, model: str) -> hair_fit.Shape:
        return hair_fit.load_shape(self.find(Path('Meshes') / model), self.mesh)

    def companion(self, model: str) -> Optional[Path]:
        """The part's _facebones companion: beside the nif found, else wherever else it is. A loose
        copy of the nif in Data needn't have its companion beside it."""
        nif = self.find(Path('Meshes') / model)
        found = hair_fit.companion_path(nif)
        for root in [self.data_dir, self.assets]:
            if found is None and root is not None:
                found = hair_fit.companion_path(Path(root) / 'Meshes' / model.replace('\\', '/'))
        return found


MORPH_SUBS = {'chargen': 'TCMP', 'performance': 'TMPP'}


def _mrph(plugins, hdpt):
    return plugins.resolve_reference(hdpt, 'MNAM') if hdpt.get_subrecord('MNAM') else None


def morph_paths(plugins, assets: Assets, hdpt) -> Dict[str, Path]:
    """The part's morph.dat files by kind, from its MRPH; only those that exist."""
    mrph = _mrph(plugins, hdpt)
    out = {}
    for kind, sig in MORPH_SUBS.items():
        sr = mrph.get_subrecord(sig) if mrph is not None else None
        if sr is not None:
            path = assets.find(Path(_text(sr)) / 'morph.dat')
            if path.exists():
                out[kind] = path
    return out


def load_part_keys(plugins, assets: Assets, hdpt, num_verts: int):
    """A part's morph keys and folders by kind, from its MRPH; empty where it has none."""
    keys, dirs = {k: {} for k in MORPH_SUBS}, {}
    mrph = _mrph(plugins, hdpt)
    for kind, sig in MORPH_SUBS.items():
        sr = mrph.get_subrecord(sig) if mrph is not None else None
        if sr is None:
            continue
        dirs[kind] = _text(sr)
        path = assets.find(Path(dirs[kind]) / 'morph.dat')
        if path.exists():
            keys[kind] = hair_fit.load_keys(path, num_verts)
    return keys, dirs, mrph


def part_files(plugins, assets: Assets, hdpt) -> List[Path]:
    """Every file a part is made of: nif, companion, their meshes, morphs. For digests."""
    nif = assets.find(Path('Meshes') / _text(hdpt.get_subrecord('MODL')))
    files = [nif]
    companion = assets.companion(_text(hdpt.get_subrecord('MODL')))
    if companion is not None:
        files.append(companion)
    files += [assets.mesh(hair_fit.nif_mesh_name(f.read_bytes())) for f in list(files)]
    return files + sorted(morph_paths(plugins, assets, hdpt).values())


def _digest(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        if isinstance(p, Path):
            h.update(p.read_bytes() if p.exists() else b'<missing>')
        elif isinstance(p, bytes):
            h.update(p)
        else:
            h.update(str(p).encode('utf-8'))
        h.update(b'\0')
    return h.hexdigest()


def load_head(plugins, assets: Assets, hdpt, log=print, kinds=tuple(MORPH_SUBS)) -> HeadShape:
    """A head in C_Head space with its HideEar performance key applied, and its morphs. `kinds`:
    the morphs it must have (a child's head has performance morphs only)."""
    shape = assets.shape(_text(hdpt.get_subrecord('MODL')))
    keys, dirs, _ = load_part_keys(plugins, assets, hdpt, len(shape.positions))
    missing = [k for k in kinds if k not in dirs]
    if missing:
        raise ValueError(f'{hdpt.editor_id}: no {"/".join(missing)} morphs')
    hide = keys['performance'].get(HIDE_EAR)
    if hide is None:
        log(f'  WARNING: {hdpt.editor_id} has no {HIDE_EAR} key; fitting with the ears out')
        ears = np.zeros(len(shape.positions), bool)
        key = None
    else:
        ears = hide.moved()
        key = _load_morphs(assets.find(Path(dirs['performance']) / 'morph.dat')).get(HIDE_EAR)
    return HeadShape(shape, hair_fit.head_in_bone_space(shape, key), keys, dirs, ears,
                     _digest(*part_files(plugins, assets, hdpt)))


def is_ear_key(name: str) -> bool:
    """A chargen key of the Ears region."""
    return name.endswith('_Ears')


@dataclass
class Fitted:
    """A hair as fitted to a head: its record's new values and, once fitted, its files."""
    source: object             # the source HDPT
    edid: str
    model: str                 # relative to Meshes
    races: List                # the target races that want it
    sex: str = 'FEMALE'
    morphs: Dict[str, str] = field(default_factory=dict)   # kind -> folder, relative to Data
    mobc: bytes = b'\xff\x00\x00\x00'
    files: Dict[Path, bytes] = field(default_factory=dict)
    digest: str = ''
    stats: str = ''
    extras: List['Fitted'] = field(default_factory=list)    # its fitted extra parts, in HNAM order
    gone: List[Path] = field(default_factory=list)          # files it no longer has (morphs with no keys)
    child: bool = False        # a child race's hair (child_hairs)


def plan_hair(plugins, hdpt, target: HeadShape, prefix: str, folder: str, sex: str, races,
              child: bool = False) -> Fitted:
    """What a fitted hair is called and where its files go; no fitting yet. A child's hair goes
    under Hair\\Child and gets performance morphs only (a child race has no chargen)."""
    model = _text(hdpt.get_subrecord('MODL'))
    name = Path(model.replace('\\', '/')).name
    hair = Path('Actors') / folder / 'Hair' / ('Child' if child else '') / sex.capitalize() / name
    edid = child_edid(hdpt.editor_id, prefix, sex) if child else fitted_edid(hdpt.editor_id, prefix)
    out = Fitted(hdpt, edid, str(hair).replace('/', '\\'), list(races), sex, child=child)
    for kind in (('performance',) if child else MORPH_SUBS):
        out.morphs[kind] = str(Path(target.morph_dirs[kind].replace('\\', '/')).parent
                               / (('Child_' if child else '') + Path(name).stem)).replace('/', '\\')
    mrph = _mrph(plugins, hdpt)
    if mrph is not None and mrph.get_subrecord('MOBC') is not None:
        out.mobc = bytes(mrph.get_subrecord('MOBC').data)
    for sr in hdpt.get_subrecords('HNAM'):
        extra = plugins.resolve_form_id(sr.get_form_id(0), hdpt.plugin)
        out.extras.append(plan_hair(plugins, extra, target, prefix, folder, sex, races, child))
    return out


def fit_hair(plugins, assets: Assets, f: Fitted, source: HeadShape, target: HeadShape,
             ears_move_hair: bool = True):
    """Fill in the fitted hair's files, and its extra parts': nif, companion, their meshes and the
    morphs. The hair and its extra parts are fitted as one, so a tie on a ponytail moves with it."""
    members = [f] + f.extras
    shapes = [assets.shape(_text(m.source.get_subrecord('MODL'))) for m in members]
    parts = [s.to_bone(s.positions) for s in shapes]
    starts = np.cumsum([0] + [len(p) for p in parts])
    fit = hair_fit.fit_offsets(source.head, target.head, np.concatenate(parts),
                               np.concatenate([np.asarray(s.tris) + o for s, o in zip(shapes, starts)]))
    notes = []
    for i, (m, shape, part) in enumerate(zip(members, shapes, parts)):
        note = _fit_part(plugins, assets, m, shape, part, fit.offsets[starts[i]:starts[i + 1]], source,
                         target, ears_move_hair)
        notes.append(note if not i else f'{m.edid}: {note}')
    moved = np.linalg.norm(fit.offsets, axis=1)
    f.stats = (f'offset mean {moved.mean() * 1000:.1f} mm, max {moved.max() * 1000:.1f} mm, '
               f'{fit.missed} rays missed; ' + '; '.join(notes))


def _fit_part(plugins, assets: Assets, f: Fitted, shape, part, offsets, source: HeadShape,
              target: HeadShape, ears_move_hair: bool) -> str:
    """One part's files, moved by its offsets (bone space), and its morphs. Returns a note on them."""
    rel = Path(f.model.replace('\\', '/'))
    pieces = [(shape, rel)]
    companion = assets.companion(_text(f.source.get_subrecord('MODL')))
    if companion is not None:
        other = hair_fit.load_shape(companion, assets.mesh, like=shape)
        if len(other.positions) != len(shape.positions) or \
                np.abs(other.positions - shape.positions).max() > hair_fit.EPSILON:
            raise ValueError(f'{companion.name}: its vertices differ from {rel.name}')
        pieces.append((other, rel.with_name(companion.name)))
    cloths = {}                     # a cloth tagfile -> its fitted one (base and companion share it)
    cloth_note = ''
    for piece, path in pieces:
        nif, mesh_name, mesh = hair_fit.fit_files(piece, offsets)
        blob = hair_fit.cloth_blob(nif)
        if blob is not None:
            if blob not in cloths:
                cloths[blob] = hair_fit.fit_cloth(blob, part, offsets)
                c = cloths[blob]
                cloth_note = f'; cloth particles moved up to {c.moved * 1000:.1f} mm' + ''.join(
                    f', {name} radius {old * 1000:.0f}->{new * 1000:.0f} mm' for name, old, new in c.capsules
                    if abs(new - old) > hair_fit.EPSILON)
            nif = hair_fit.with_cloth(nif, cloths[blob].blob)
        f.files[Path('Meshes') / path] = nif
        f.files[Path('Geometries') / (mesh_name + '.mesh')] = mesh
    part_keys, _, _ = load_part_keys(plugins, assets, f.source, len(shape.positions))
    target_src = target.sources(part + offsets, ears_move_hair)
    source_src = source.sources(part, ears_move_hair)
    counts = []
    for kind in list(f.morphs):
        keys = hair_fit.fit_keys(target.keys[kind], source.keys[kind], part_keys[kind], target_src,
                                 source_src, target.shape, source.shape, shape, ear_key=is_ear_key)
        if keys:
            f.files[Path(f.morphs[kind].replace('\\', '/')) / 'morph.dat'] = \
                hair_fit.write_keys(keys, len(shape.positions))
        else:                       # an empty morph.dat crashes the CK; vanilla leaves it out
            f.gone.append(Path(f.morphs.pop(kind).replace('\\', '/')) / 'morph.dat')
        counts.append(f'{len(keys)} {kind}')
    return f'keys {", ".join(counts)}{cloth_note}'


def skip_reason(plugins, assets: Assets, hdpt, extra: bool = False) -> Optional[str]:
    """Why a hair (or one of its extra parts) can't be fitted, or None."""
    unknown = sorted({s.signature for s in hdpt.subrecords} - KNOWN_SUBS)
    if unknown:
        return f'has {", ".join(unknown)}, which isn\'t copied'
    for sr in hdpt.get_subrecords('HNAM'):
        part = plugins.resolve_form_id(sr.get_form_id(0), hdpt.plugin)
        if extra:
            return 'an extra part with extra parts of its own'
        if part is None:
            return f'extra part {sr.get_form_id(0)} not in the load order'
        why = skip_reason(plugins, assets, part, extra=True)
        if why:
            return f'extra part {part.editor_id}: {why}'
    if hdpt.get_subrecord('MODL') is None:
        return 'no model'
    nif = assets.find(Path('Meshes') / _text(hdpt.get_subrecord('MODL')))
    if not nif.exists():
        return f'{nif.name} not found' + (' in Data or the unpacked assets' if assets.assets else
                                          ' (give --assets for parts in BA2s)')
    return None


# ----- records -----------------------------------------------------------------------------------

def _z(s: str) -> bytes:
    return s.encode('cp1252') + b'\0'


def race_list_edid(prefix: str, races, all_races, child: bool = False) -> str:
    """The race list's EditorID: one per head for every race on it, else named for its races.
    Child hairs have their own: <prefix>_ChildHairRaces."""
    base = f'{prefix}_{"Child" if child else ""}HairRaces'
    names = sorted(r.editor_id for r in races)
    if names == sorted(r.editor_id for r in all_races):
        return base
    return f'{base}_' + '_'.join(names)


def _open_plugin(path: Path, masters: List[str], author: str, plugins):
    """The hair plugin, loaded if it exists, its masters grown to hold `masters`. Its masters'
    kinds come from the load order: they're in Data, not beside the plugin."""
    from esplib import Plugin
    from fsftools import formids
    if not path.exists():
        out = Plugin()
        out.file_path = path
        out.header.version = 0.96
        out.header.masters = list(masters)
        out.header.master_sizes = [0] * len(masters)
        out.header.is_esl = True
        out.header.is_esm = True
        out.header.author = author
        formids.settle(out, plugins)
        return out
    out = Plugin.load(str(path))
    formids.settle(out, plugins)
    have = list(out.header.masters)
    lowered = [m.lower() for m in have]
    return _grow_masters(out, have + [m for m in masters if m.lower() not in lowered], plugins)


def write_records(path: Path, masters: List[str], groups, plugins, strings_for, author: str,
                  prune: List[str] = (), chargen: Optional[Dict] = None):
    """Create or update the hair plugin. `groups`: (prefix, every race on that head, [Fitted]).
    `prune`: prefixes whose hairs not in `groups` are removed. `chargen`: sex -> (the plugin the
    winning chargen list is in, [(FormID, the plugin it's in)]) (chargen_lists), which our override
    lists before that sex's hairs. Returns the plugin's masters."""
    from esplib import Record, SubRecord
    from esplib.utils import FormID
    from fsftools.formid_remap import Remapper
    from fsftools.plugin_writer import _output_form_id, _patch_sf_light_flag

    out = _open_plugin(path, masters, author, plugins)
    masters = list(out.header.masters)
    remapper = Remapper(masters, plugins)
    existing = {(r.signature, r.editor_id): r for r in out}
    next_id = _light_ids(out)
    pending = []

    def put(sig: str, edid: str, subs) -> int:
        nonlocal next_id
        rec = existing.get((sig, edid))
        if rec is None:
            rec = Record(sig, FormID(next_id))     # its master index is set once the masters settle
            next_id += 1
            pending.append(rec)
            existing[(sig, edid)] = rec
        rec.subrecords[:] = [SubRecord('EDID', _z(edid))] + subs
        return rec

    used = set()
    refs = []                     # (subrecord, own record): own references, set once masters settle

    def write_hdpt(f: Fitted, race_list):
        """f's MRPH and HDPT, and its extra parts' before it. Returns the HDPT."""
        extras = [write_hdpt(e, race_list) for e in f.extras]
        k = iter(range(len(extras)))
        morph = put('MRPH', f'MORPH_{f.edid}',
                    [SubRecord(sig, _z(f.morphs[kind])) for kind, sig in (('performance', 'TMPP'),
                                                                         ('chargen', 'TCMP'))
                     if kind in f.morphs] + [SubRecord('MOBC', f.mobc)])
        used.update({('MRPH', f'MORPH_{f.edid}'), ('HDPT', f.edid)})
        source = f.source
        localized = bool(source.plugin.is_localized)
        subs = []
        for sr in source.subrecords:
            sig = sr.signature
            if sig in ('EDID', 'MNAM', 'NAM3'):    # NAM3: a mask for the human face's UVs
                continue
            if sig == 'FULL':
                if localized and len(sr.data) == 4:      # a string ID: our plugin isn't localized
                    text = strings_for(source.plugin).get(struct.unpack('<I', sr.data)[0])
                    subs.append(SubRecord('FULL', _z(text or f.edid)))
                else:
                    subs.append(SubRecord('FULL', bytes(sr.data)))
            elif sig == 'MODL':
                subs.append(SubRecord('MODL', _z(f.model)))
            elif sig == 'RNAM':
                sub = SubRecord('RNAM', b'\0' * 4)
                refs.append((sub, race_list))
                subs.append(sub)
            elif sig == 'HNAM' and f.extras:
                sub = SubRecord('HNAM', b'\0' * 4)
                refs.append((sub, extras[next(k)]))
                subs.append(sub)
            elif sig in REFERENCE_SUBS:
                value = remapper.remap(struct.unpack('<I', sr.data)[0], source.plugin)
                subs.append(SubRecord(sig, struct.pack('<I', value)))
            elif sig == 'DATA' and f.child and sr.data:
                # Fitted per sex; vanilla's child hairs name neither.
                subs.append(SubRecord('DATA', bytes([sr.data[0] | sex_flag(f.sex)]) + bytes(sr.data[1:])))
            else:
                subs.append(SubRecord(sig, bytes(sr.data)))
        sub = SubRecord('MNAM', b'\0' * 4)
        refs.append((sub, morph))
        subs.append(sub)
        return put('HDPT', f.edid, subs)

    for prefix, all_races, fitted in groups:
        lists = {}
        for f in fitted:
            name = race_list_edid(prefix, f.races, all_races, f.child)
            if name not in lists:
                lists[name] = put('FLST', name, [SubRecord('LNAM', struct.pack('<I', _output_form_id(r, masters)))
                                                 for r in sorted(f.races, key=lambda r: r.editor_id)])
                used.add(('FLST', name))
            write_hdpt(f, lists[name])
    overrides = []                 # new chargen list overrides, added once the masters settle
    for sex, (winner, entries) in sorted((chargen or {}).items()):
        fid = CHARGEN_LISTS[sex]
        rec = next((r for r in out if r.signature == 'FLST' and int(r.form_id.value) == fid), None)
        hairs = [r for _, _, fitted in groups for f in fitted if f.sex == sex and not f.child
                 for r in [existing[('HDPT', f.edid)]]]
        if not hairs:
            if rec is not None:
                out.remove_record(rec)
            continue
        remapper._index(winner)                            # so our override loads after it
        subs = [SubRecord('EDID', _z(f'HeadPartsChargenOptions{sex.capitalize()}'))]
        for raw, plugin in entries:
            subs.append(SubRecord('LNAM', struct.pack('<I', remapper.remap(raw, plugin))))
        for h in hairs:
            sub = SubRecord('LNAM', b'\0' * 4)
            refs.append((sub, h))
            subs.append(sub)
        if rec is None:
            rec = Record('FLST', FormID(fid))
            overrides.append(rec)
        rec.subrecords[:] = subs
    # The remapper adds masters for hairs from other plugins; our records follow.
    _grow_masters(out, masters, plugins)
    for rec in overrides:
        out.add_record(rec)
    for rec in pending:
        rec.form_id = FormID(out.encode_form_id(None, int(rec.form_id.value)))
        out.add_record(rec)
    for sub, target in refs:
        sub.data = struct.pack('<I', int(target.form_id.value))
    for prefix in prune:
        for rec in list(out):
            if (rec.signature, rec.editor_id) in used:
                continue
            e = rec.editor_id or ''
            if (rec.signature == 'HDPT' and e.startswith(prefix + '_')) or \
                    (rec.signature == 'MRPH' and e.startswith(f'MORPH_{prefix}_')) or \
                    (rec.signature == 'FLST' and (e.startswith(f'{prefix}_HairRaces')
                                                  or e.startswith(f'{prefix}_ChildHairRaces'))):
                out.remove_record(rec)
    out.header.next_object_id = next_id
    from fsftools import formids
    wide = [r.editor_id for r in formids.own_records(out)
            if not FIRST_ID <= formids.object_id(int(r.form_id.value), out) <= LAST_ID]
    if wide or next_id > LAST_ID + 1:
        raise ValueError(f'{path.name} is a light plugin, its own FormIDs {FIRST_ID:03X}-{LAST_ID:03X}: '
                         f'out of room, or out of range ({wide[:5]})')
    from fsftools import safe_write
    path.parent.mkdir(parents=True, exist_ok=True)
    with safe_write.replacing(path) as scratch:
        out.save(str(scratch))
        _patch_sf_light_flag(scratch)
    return list(out.header.masters)


def _home(value: int, plugin) -> str:
    """The file a FormID in `plugin` belongs to."""
    from fsftools import formids
    return formids.home(value, plugin)


def _light_ids(out) -> int:
    """The next object ID for the plugin's own new records, FIRST_ID-LAST_ID (it's a light
    plugin). Only its own records count: overrides keep their masters' IDs (vanilla's chargen
    lists are 3D9AF/3D9B0), and counting them numbered new records 3D9B1 and up, which the game
    and the CK read as other records. Own records left out of range by that are renumbered into
    it, and the plugin's references to them follow."""
    from esplib.utils import FormID
    from fsftools import formids
    mine = formids.own_records(out)
    ok = {formids.object_id(int(r.form_id.value), out) for r in mine}
    ok = {v for v in ok if FIRST_ID <= v <= LAST_ID}
    stored = out.header.next_object_id or 0
    next_id = max([FIRST_ID] + [v + 1 for v in ok] + ([stored] if stored <= LAST_ID + 1 else []))
    moved = {}
    for r in sorted(mine, key=lambda r: int(r.form_id.value)):
        value = int(r.form_id.value)
        if formids.object_id(value, out) in ok:
            continue
        moved[value] = out.encode_form_id(None, next_id)
        r.form_id = FormID(moved[value])
        next_id += 1
    if moved:
        for r in out:
            for sr in r.subrecords:
                if sr.signature in ('RNAM', 'MNAM', 'LNAM', 'HNAM') and len(sr.data) == 4:
                    ref = struct.unpack('<I', sr.data)[0]
                    if ref in moved:
                        sr.data = struct.pack('<I', moved[ref])
        print(f'  Hair plugin: {len(moved)} records renumbered into the light range. The NPCs '
              f'furrified in this run use the new numbers; after --hair-only, rerun the furrifier')
    return next_id


def _grow_masters(out, masters: List[str], plugins):
    """The plugin with its master list grown to `masters` (new names appended), its own records'
    FormIDs, and references to them, written afresh. A small plugin's own records are FE + its
    count of small masters (fsftools.formids), so a new small master moves them; and a hair plugin
    written before 2026-11-30 numbered them after its full masters, which xEdit calls a HITME.
    Their object IDs, which name them in the game (it's a light plugin), stay. Appending doesn't
    change how the earlier masters are written."""
    from esplib.exceptions import PluginError
    from esplib.utils import FormID
    from fsftools import formids
    have = list(out.header.masters)
    if [m.lower() for m in masters[:len(have)]] != [m.lower() for m in have]:
        raise ValueError(f'masters {masters} would reorder {have}')

    def own_object(value: int):
        """The object ID if `value` names one of out's own records, read by the masters as they
        are now; else None."""
        if value == 0:
            return None
        try:
            master, obj = out.decode_form_id(value)
        except PluginError:
            return None
        return obj if master is None else None

    records = [(rec, own_object(int(rec.form_id.value))) for rec in out]
    refs = [(sr, own_object(struct.unpack('<I', sr.data)[0])) for rec, _ in records for sr in rec.subrecords
            if sr.signature in ('RNAM', 'MNAM', 'LNAM', 'HNAM') and len(sr.data) == 4]
    if len(masters) != len(have):
        out.header.masters = list(masters)
        out.header.master_sizes = [0] * len(masters)
        formids.settle(out, plugins)
    def rewritten(obj):
        """The own FormID for `obj`, or None when it doesn't fit a light plugin: a plugin from before
        11-26 numbered them past FFF, and _light_ids renumbers those, references and all, by their
        values as they stand."""
        if obj is None:
            return None
        try:
            return out.encode_form_id(None, obj)
        except PluginError:
            return None

    for rec, obj in records:
        new = rewritten(obj)
        if new is not None and new != int(rec.form_id.value):
            rec.form_id = FormID(new)
    for sr, obj in refs:
        new = rewritten(obj)
        if new is not None:
            sr.data = struct.pack('<I', new)
    return out


# ----- the stage ---------------------------------------------------------------------------------

def _list_entries(rec) -> Dict:
    """An FLST's entries, keyed (the file each belongs to, object ID), in order: (FormID, plugin)."""
    out = {}
    for sr in rec.get_subrecords('LNAM'):
        raw = struct.unpack('<I', sr.data[:4])[0]
        from fsftools import formids
        out.setdefault(formids.key(raw, rec.plugin), (raw, rec.plugin))
    return out


def chargen_lists(plugins, plugin_name: str, player_plugins=()) -> Dict:
    """sex -> (the plugin with the winning chargen list, [(FormID, its plugin)]): the winner's
    entries, other than our own override's, changed as each player plugin's override changes them.
    (They take out the human male eyes.) Entries a player plugin defines itself are left out, as the
    hair plugin can't master it."""
    out = {}
    mine = plugin_name.lower()
    for sex, fid in CHARGEN_LISTS.items():
        chain = plugins.get_override_chain(fid)
        if chain is None:
            raise ValueError(f'HeadPartsChargenOptions{sex.capitalize()} ({fid:08X}) not in the load order')
        names, recs = chain.plugin_names, chain.records
        i = max(j for j, n in enumerate(names) if n.lower() != mine)
        winner = _list_entries(recs[i])
        entries = {k: v for k, v in winner.items() if k[0] != mine}
        for pp in player_plugins:
            rec = next((r for r in pp.get_records_by_signature('FLST') if int(r.form_id.value) == fid), None)
            if rec is None:
                continue
            theirs = _list_entries(rec)
            for k in [k for k in entries if k in winner and k not in theirs]:
                del entries[k]
            for k, v in theirs.items():
                if k not in winner and k[0] not in (mine, Path(pp.file_path).name.lower()):
                    entries.setdefault(k, v)
        out[sex] = (names[i], list(entries.values()))
    return out


def player_plugins(races, data_dir: Path, plugins) -> List:
    """Each race's player (tint) plugin, loaded for its FLSTs. It's read from its own mod folder,
    where its masters aren't, so their kinds come from the load order (`plugins`)."""
    from esplib import Plugin
    from fsftools import formids
    from fsftools.race_data import tint_plugin_path
    out = []
    for cfg in races:
        if cfg.tint_plugin:
            p = Plugin.load(str(tint_plugin_path(cfg.tint_plugin, data_dir)), only_signatures={'FLST'})
            formids.settle(p, plugins)
            out.append(p)
    return out


def _manifest_path(out_dir: Path, plugin_name: str) -> Path:
    return Path(out_dir) / 'FSFTools' / 'hair_fit' / (Path(plugin_name).stem + '.json')


def run(plugins, data_dir: Path, races, out_dir: Path, plugin_name: str = HAIR_PLUGIN,
        assets: Optional[Path] = None, ears_move_hair: bool = True, dry_run: bool = False,
        strings_for=None, log=print, verbose: bool = False) -> Optional[Path]:
    """Fit hair for the races (RaceConfigs) into out_dir and write the hair plugin there.
    Returns the plugin's path, or None if no race takes any hair (or on a dry run)."""
    from fsftools.progress import Progress
    out_dir = Path(out_dir)
    files = Assets(data_dir, assets)
    source_race = plugins.get_record_by_edid('RACE', SOURCE_RACE)
    if source_race is None:
        raise ValueError(f'{SOURCE_RACE} not in the load order')
    source_heads = race_heads(plugins, source_race)
    child_source = plugins.get_record_by_edid('RACE', CHILD_SOURCE_RACE)
    child_heads = section_heads(plugins, child_source) if child_source is not None else {}

    groups: Dict = {}
    child_groups: Dict = {}
    for cfg in races:
        race = plugins.get_record_by_edid('RACE', cfg.editorid)
        if race is None:
            raise ValueError(f'race {cfg.editorid} not in the load order')
        child = None
        if cfg.child_race_editorid:
            child = plugins.get_record_by_edid('RACE', cfg.child_race_editorid)
            if child is None:
                log(f'  {cfg.child_race_editorid} isn\'t in the load order (sf_child_race makes it): '
                    f'no child hair for it')
        for sex, head in race_heads(plugins, race).items():
            key = (head_prefix(head), sex)
            groups.setdefault(key, (head, []))[1].append((race, cfg))
            if child is not None:
                child_groups.setdefault(key, (head, []))[1].append((child, cfg))

    manifest_path = _manifest_path(out_dir, plugin_name)
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        manifest = {}
    plugin_path = out_dir / plugin_name
    fresh = {}
    by_prefix: Dict[str, list] = {}
    child_by_prefix: Dict[str, list] = {}
    skipped, refit, kept = [], 0, 0
    jobs = [(key, head, members, False) for key, (head, members) in sorted(groups.items())] + \
        [(key, head, members, True) for key, (head, members) in sorted(child_groups.items())]
    for (prefix, sex), head, members, child in jobs:
        all_races = [r for r, _ in members]
        into = child_by_prefix if child else by_prefix
        if child:
            if sex not in child_heads:
                raise ValueError(f'{CHILD_SOURCE_RACE} has no {sex.lower()} head')
            hairs, source_head, kinds = child_hairs(plugins, child_source), child_heads[sex], ('performance',)
        else:
            hairs, source_head, kinds = source_hairs(plugins, source_race, sex), source_heads[sex], tuple(MORPH_SUBS)
        candidates = []
        for hdpt in hairs:
            takers = [r for r, cfg in members if wants(hdpt.editor_id, cfg.hair_include, cfg.hair_exclude)]
            if not takers:
                continue
            why = skip_reason(plugins, files, hdpt)
            if why:
                skipped.append((hdpt.editor_id, why))
                continue
            candidates.append((hdpt, takers))
        what = 'child hairs' if child else 'hairs'
        log(f'  {prefix} {sex}: {len(candidates)} {what} for '
            f'{", ".join(r.editor_id for r in all_races)}')
        if not candidates:
            into.setdefault(prefix, [all_races, []])
            continue
        source = load_head(plugins, files, source_head, log, kinds)
        target = load_head(plugins, files, head, log)
        fitted = []
        with Progress(f'Fitting {prefix} {sex} {what}', len(candidates)) as bar:
            for hdpt, takers in candidates:
                f = plan_hair(plugins, hdpt, target, prefix, head_folder(head), sex, takers, child)
                members = [f] + f.extras
                f.digest = _digest(FITTER_VERSION, ears_move_hair, source.digest, target.digest,
                                   *[x for m in members for x in
                                     [m.model, *[f'{s.signature}:{bytes(s.data).hex()}' for s in m.source.subrecords],
                                      *part_files(plugins, files, m.source)]])
                fresh[f.edid] = f.digest
                done = manifest.get(f.edid) == f.digest and all(
                    (out_dir / 'Meshes' / m.model.replace('\\', '/')).exists() for m in members)
                if done or dry_run:
                    kept += done
                    for m in members:         # a kind with no keys wasn't written
                        m.morphs = {k: v for k, v in m.morphs.items()
                                    if (out_dir / v.replace('\\', '/') / 'morph.dat').exists()}
                else:
                    fit_hair(plugins, files, f, source, target, ears_move_hair)
                    for gone in [g for m in members for g in m.gone]:
                        (out_dir / gone).unlink(missing_ok=True)
                    for rel, data in [x for m in members for x in m.files.items()]:
                        dest = out_dir / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(data)
                    refit += 1
                    if verbose:
                        log(f'    {f.edid}: {f.stats}')
                fitted.append(f)
                bar.update(1, f.edid)
        into.setdefault(prefix, [all_races, []])[1].extend(fitted)
    for edid, why in sorted(set(skipped)):
        log(f'    skipped {edid}: {why}')
    total = sum(len(f) for d in (by_prefix, child_by_prefix) for _, f in d.values())
    if dry_run:
        log(f'  Hair: would fit {total - sum(1 for e, d in fresh.items() if manifest.get(e) == d)} of '
            f'{total}; {len(set(skipped))} skipped')
        return None
    if not total and not plugin_path.exists():
        return None
    masters = ['Starfield.esm']                # spelled as the race TOMLs spell them
    for cfg in races:
        if cfg.plugin.lower() not in (m.lower() for m in masters):
            masters.append(cfg.plugin)
    if strings_for is None:
        from fsftools.string_table import load_all_string_tables
        tables = {}

        def strings_for(plugin):
            stem = Path(plugin.file_path).stem
            if stem not in tables:
                tables[stem] = load_all_string_tables(Path(data_dir), stem)
            return tables[stem]
    write_records(plugin_path, masters, [(p, a, f) for d in (by_prefix, child_by_prefix)
                                         for p, (a, f) in sorted(d.items())],
                  plugins, strings_for, 'FSFTools hair fit', prune=list(by_prefix),
                  chargen=chargen_lists(plugins, plugin_name, player_plugins(races, data_dir, plugins)))
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(dict(sorted(fresh.items())), indent=1), encoding='utf-8')
    log(f'  Hair: {total} fitted hairs in {plugin_path} ({refit} refitted, {kept} up to date); '
        f'{len(set(skipped))} skipped')
    return plugin_path
