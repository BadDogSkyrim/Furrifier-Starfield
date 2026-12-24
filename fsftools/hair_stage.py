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

A hair already named for one of the heads (FSFCanine_...) is never a source, even if its race list
names HumanRace (made_for).

A hair is hand-made when another plugin (the race's, FSF.esm) defines a head part under the EditorID
its fit would get (hand_made_hairs): edited by hand and taken in there. The stage doesn't fit it or
write its records, and keeps the files the last fit wrote (FitCache.hold), in case they were edited
in place; an adult one is still added to chargen. Drop that record and it's fitted again.

Child races (a race TOML's child_race_editorid, made by sf_races build) get ChildRace's hairs the
same way, from the vanilla child heads (the boy's for male, the girl's for female) to the child
race's own head, by its male and female head sections (one head may serve boys and girls; a child
race that still has the adult's head gets hairs fitted to that):
<prefix>_<Sex>_Child_Hair_Bob, on <prefix>_ChildHairRaces, which lists only the child races.
Child hairs have no morphs and child races no chargen, so they get performance keys only, and they
aren't character-creator options. The race's [hair] include/exclude applies to them too.

The hair plugin also overrides the character creator's head-part lists with the winning list, what
each race's player plugin adds to it, and each sex's fitted hairs. The player plugins are alternatives,
only one active (race_data), so none is a master: the hair plugin must load after them.
"""
import fnmatch
import os
import hashlib
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

import numpy as np

from fsftools import hair_fit, records
from fsftools.facegen import _load_morphs, find_asset
from fsftools.race_data import sex_flag
from fsftools.records import FLAG_EXTRA_PART, FLAG_PLAYABLE, PART_FACE, PART_HAIR

HIDE_EAR = 'HideEar'
SEXES = ('MALE', 'FEMALE')
SOURCE_RACE = 'HumanRace'
CHILD_SOURCE_RACE = 'ChildRace'
HAIR_PLUGIN = 'FSFHair.esm'
# The head parts the character creator offers, by sex (Starfield.esm FLSTs). A race sees those
# whose race list names it.
CHARGEN_LISTS = {'MALE': 0x3D9AF, 'FEMALE': 0x3D9B0}   # HeadPartsChargenOptionsMale/Female
FITTER_VERSION = 2            # bump when a change to the fit should refit every hair
# Every subrecord vanilla's hairs carry, plus TNAM. A hair with another (scripts, conditions) is
# skipped: its references wouldn't be remapped.
KNOWN_SUBS = {'EDID', 'FULL', 'MODL', 'FLLD', 'DATA', 'PNAM', 'NAM2', 'NAM3', 'RNAM', 'MNAM', 'HNAM', 'TNAM'}
REFERENCE_SUBS = ('TNAM', 'HNAM')


def race_heads(plugins, race) -> Dict[str, object]:
    """The race's face HDPT for each sex, from its HEAD list."""
    out = {}
    for sr in race.get_subrecords('HEAD'):
        h = plugins.resolve_form_id(sr.get_form_id(0), race.plugin)
        if h is None or records.part_type(h) != PART_FACE:
            continue
        for sex in SEXES:
            if records.part_flags(h) & sex_flag(sex):
                out.setdefault(sex, h)
    return out


def _race_ids(plugins, flst) -> set:
    return {int(r.form_id.value) for r in (plugins.resolve_form_id(s.get_form_id(0), flst.plugin)
                                           for s in flst.get_subrecords('LNAM')) if r is not None}


def source_hairs(plugins, race, sex: str) -> List:
    """Playable hair parts the race can wear, for one sex, in EditorID order. Extra parts aren't
    listed: they come with the hair that names them."""
    from fsftools.load_order import winning_records
    out = []
    want = int(race.form_id.value)
    for h in winning_records(plugins, 'HDPT'):
        if records.part_type(h) != PART_HAIR:
            continue
        f = records.part_flags(h)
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
    from fsftools.load_order import winning_records
    out = []
    want = int(race.form_id.value)
    for h in winning_records(plugins, 'HDPT'):
        if records.part_type(h) != PART_HAIR or records.part_flags(h) & FLAG_EXTRA_PART or h.get_subrecord('MODL') is None:
            continue
        flst = plugins.resolve_reference(h, 'RNAM')
        if flst is not None and want in _race_ids(plugins, flst):
            out.append(h)
    return sorted(out, key=lambda h: h.editor_id or '')


def section_heads(plugins, race) -> Dict[str, object]:
    """The race's face HDPT for each sex by the race's male and female head sections, for heads
    without sex flags (ChildRace's boy and girl heads)."""
    return section_parts(plugins, race, PART_FACE)


def section_parts(plugins, race, kind: int) -> Dict[str, object]:
    """The race's first HDPT of type `kind` for each sex, by its male and female head sections."""
    out, sex = {}, None
    for sr in race.subrecords:
        if sr.signature in ('MNAM', 'FNAM'):
            sex = 'MALE' if sr.signature == 'MNAM' else 'FEMALE'
        elif sr.signature == 'HEAD' and sex is not None:
            h = plugins.resolve_form_id(sr.get_form_id(0), race.plugin)
            if h is not None and records.part_type(h) == kind:
                out.setdefault(sex, h)
    return out


def child_edid(source_edid: str, prefix: str, sex: str) -> str:
    """Human_Child_Hair_Bob -> <prefix>_<Sex>_Child_Hair_Bob: fitted once per sex."""
    rest = source_edid[len('Human_'):] if source_edid.lower().startswith('human_') else source_edid
    return f'{prefix}_{sex.capitalize()}_{rest}'


def head_prefix(head) -> str:
    """The head's EditorID up to its sex: FSFCanine_Female_Head -> FSFCanine. A head for both
    sexes (a child's) names neither: its EditorID without a trailing _Head or Head
    (FSFFoxChild_Head -> FSFFoxChild), else the whole of it."""
    edid = head.editor_id
    for sex in ('_Male', '_Female'):
        i = edid.find(sex)
        if i > 0:
            return edid[:i]
    for tail in ('_Head', 'Head'):
        if edid.endswith(tail) and len(edid) > len(tail):
            return edid[:-len(tail)]
    return edid


def fitted_edid(source_edid: str, prefix: str) -> str:
    """Human_Female_Hair_Bob -> <prefix>_Female_Hair_Bob; a name not starting Human_ gets the prefix."""
    if source_edid.lower().startswith('human_'):
        return prefix + source_edid[len('Human'):]
    return f'{prefix}_{source_edid}'


def head_folder(head) -> str:
    """The folder under Meshes\\Actors the head lives in: Actors\\fsfcanine\\... -> fsfcanine."""
    parts = Path(records.text(head.get_subrecord('MODL')).replace('\\', '/')).parts
    if len(parts) < 2 or parts[0].lower() != 'actors':
        raise ValueError(f'{head.editor_id}: model {parts} is not under Actors')
    return parts[1]


def made_for(edid: str, prefixes) -> bool:
    """Is this hair already made for one of the heads (FSFCanine_Male_Hair_Bob for FSFCanine)? Such
    a hair isn't a source, though HumanRace may wear it too: it would be moved from the human head
    to a furry one a second time."""
    return any(edid.lower().startswith(p.lower() + '_') for p in prefixes)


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

    def sources(self, part_bone: np.ndarray, ears_move_hair: bool) -> hair_fit.Sources:
        """The head vertices each part vertex draws on, for every key: all of them when the ears
        move the hair, else all but the ears."""
        if ears_move_hair:
            return hair_fit.sources(self.head.verts, part_bone)
        return hair_fit.sources(self.head.verts, part_bone, ~self.ears)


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
        if found is None:
            from fsftools import game_files
            rel = Path('Meshes') / (os.path.splitext(model.replace('\\', '/'))[0] + '_facebones.nif')
            files = game_files.get(self.data_dir)
            found = files.path(rel) if files.exists(rel) else None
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
            path = assets.find(Path(records.text(sr)) / 'morph.dat')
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
        dirs[kind] = records.text(sr)
        path = assets.find(Path(dirs[kind]) / 'morph.dat')
        if path.exists():
            keys[kind] = hair_fit.load_keys(path, num_verts)
    return keys, dirs, mrph


def part_files(plugins, assets: Assets, hdpt) -> List[Path]:
    """Every file a part is made of: nif, companion, their meshes, morphs. For digests."""
    nif = assets.find(Path('Meshes') / records.text(hdpt.get_subrecord('MODL')))
    files = [nif]
    companion = assets.companion(records.text(hdpt.get_subrecord('MODL')))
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


FIT_HEADS = 'fit_heads.toml'


@dataclass
class FitHead:
    """A stand-in for a head part in the hair fit (fit_heads.toml): the same head, with what the
    game's lacks. Vanilla's child heads have no HideEar key, so hair over a child's ears was fitted
    as if they stuck out (2026-12-02)."""
    edid: str                        # the head part it stands in for
    nif: Path
    morphs: Dict[str, Path]          # kind -> the folder holding its morph.dat
    folder: Path                     # the fit_heads folder: its own meshes are in Geometries there

    def mesh(self, name: str, assets: Assets) -> Path:
        own = self.folder / 'Geometries' / (name.replace('\\', '/') + '.mesh')
        return own if own.exists() else assets.mesh(name)

    def files(self, assets: Assets) -> List[Path]:
        """Every file it's made of, for digests: a new export refits what was fitted to it."""
        meshes = [self.mesh(n, assets) for n in hair_fit.nif_mesh_names(self.nif.read_bytes())]
        return [self.nif] + meshes + [self.morphs[k] / 'morph.dat' for k in sorted(self.morphs)]


def load_fit_heads(folder) -> Dict[str, FitHead]:
    """{head part EditorID: its stand-in} from <folder>/fit_heads.toml; none without one.

        [Human_Child_Head_Girl]
        nif = "ChildHeadGirl_NoEar.nif"              # paths relative to the folder
        performance = "morphs/head_girl/performance"   # the folder holding its morph.dat
        chargen = "..."                               # likewise, if it has chargen morphs

    The nif's meshes are looked for in the folder's Geometries, then the game's."""
    import tomllib
    from fsftools.errors import FurrifyError
    folder = Path(folder) if folder else None
    if folder is None or not (folder / FIT_HEADS).is_file():
        return {}
    path = folder / FIT_HEADS
    try:
        raw = tomllib.loads(path.read_text(encoding='utf-8'))
    except tomllib.TOMLDecodeError as e:
        raise FurrifyError(f'{path}: {e}') from None
    out, problems = {}, []
    for edid, table in raw.items():
        if not isinstance(table, dict):
            problems.append(f'{edid} = {table!r}: each head is a [table]')
            continue
        unknown = sorted(set(table) - {'nif', *MORPH_SUBS})
        if unknown:
            problems.append(f'[{edid}]: unknown {", ".join(unknown)}; it has nif, {", ".join(MORPH_SUBS)}')
        if 'nif' not in table:
            problems.append(f'[{edid}]: no nif')
            continue
        head = FitHead(edid, folder / table['nif'],
                       {k: folder / table[k] for k in MORPH_SUBS if k in table}, folder)
        for p in [head.nif] + [d / 'morph.dat' for d in head.morphs.values()]:
            if not p.is_file():
                problems.append(f'[{edid}]: {p} isn\'t there')
        out[edid] = head
    if problems:
        raise FurrifyError(f'{path}:\n  ' + '\n  '.join(problems))
    return out


def load_head(plugins, assets: Assets, hdpt, log=print, kinds=tuple(MORPH_SUBS),
              stand_in: Optional[FitHead] = None) -> HeadShape:
    """A head in C_Head space with its HideEar performance key applied, and its morphs. `kinds`:
    the morphs it must have (a child's head has performance morphs only). `stand_in` (FitHead):
    its shape and morphs come from there instead of the game's files; the morph folders the fitted
    hairs are named by are still the head part's."""
    if stand_in is None:
        shape = assets.shape(records.text(hdpt.get_subrecord('MODL')))
        keys, dirs, _ = load_part_keys(plugins, assets, hdpt, len(shape.positions))
        files = part_files(plugins, assets, hdpt)
        have = dirs
    else:
        shape = hair_fit.load_shape(stand_in.nif, lambda name: stand_in.mesh(name, assets))
        mrph = _mrph(plugins, hdpt)
        dirs = {k: records.text(mrph.get_subrecord(sig)) for k, sig in MORPH_SUBS.items()
                if mrph is not None and mrph.get_subrecord(sig) is not None}
        keys = {k: {} for k in MORPH_SUBS}
        for kind, folder in stand_in.morphs.items():
            keys[kind] = hair_fit.load_keys(folder / 'morph.dat', len(shape.positions))
        files = ['fit_heads', *stand_in.files(assets)]
        have = stand_in.morphs
    missing = [k for k in kinds if k not in have]
    if missing:
        where = f' (its stand-in in {FIT_HEADS})' if stand_in is not None else ''
        raise ValueError(f'{hdpt.editor_id}{where}: no {"/".join(missing)} morphs')
    hide = keys['performance'].get(HIDE_EAR)
    if hide is None:
        log(f'  WARNING: {hdpt.editor_id} has no {HIDE_EAR} key; fitting with the ears out. A stand-in '
            f'head with one can go in furrify/fit_heads ({FIT_HEADS})')
        ears = np.zeros(len(shape.positions), bool)
        key = None
    else:
        ears = hide.moved()
        # The file, not its folder: an archive has no folders.
        dat = Path(stand_in.morphs['performance']) / 'morph.dat' if stand_in is not None else \
            assets.find(Path(dirs['performance']) / 'morph.dat')
        key = _load_morphs(dat).get(HIDE_EAR)
    return HeadShape(shape, hair_fit.head_in_bone_space(shape, key), keys, dirs, ears, _digest(*files))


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
    under Hair\\Child\\<prefix> and gets performance morphs only (a child race has no chargen).
    Child heads can share a mesh folder and a morph folder, and one child head serves both sexes:
    the paths say which head and sex."""
    model = records.text(hdpt.get_subrecord('MODL'))
    name = Path(model.replace('\\', '/')).name
    hair = Path('Actors') / folder / 'Hair' / (Path('Child') / prefix if child else '') / sex.capitalize() / name
    edid = child_edid(hdpt.editor_id, prefix, sex) if child else fitted_edid(hdpt.editor_id, prefix)
    out = Fitted(hdpt, edid, str(hair).replace('/', '\\'), list(races), sex, child=child)
    for kind in (('performance',) if child else MORPH_SUBS):
        out.morphs[kind] = str(Path(target.morph_dirs[kind].replace('\\', '/')).parent
                               / ((f'Child_{prefix}_{sex.capitalize()}_' if child else '') + Path(name).stem)).replace('/', '\\')
    mrph = _mrph(plugins, hdpt)
    if mrph is not None and mrph.get_subrecord('MOBC') is not None:
        out.mobc = bytes(mrph.get_subrecord('MOBC').data)
    for sr in hdpt.get_subrecords('HNAM'):
        extra = plugins.resolve_form_id(sr.get_form_id(0), hdpt.plugin)
        out.extras.append(plan_hair(plugins, extra, target, prefix, folder, sex, races, child))
    return out


def _claim(seen: Dict[str, str], pieces: List[Fitted]):
    """Claim the pieces' files, before they're written. Two fits writing one file (two heads named
    alike in one folder) would overwrite each other."""
    for m in pieces:
        for path in [m.model, *m.morphs.values()]:
            other = seen.setdefault(path.lower(), m.edid)
            if other != m.edid:
                raise ValueError(f'{other} and {m.edid} would both write {path}')


def fit_hair(plugins, assets: Assets, f: Fitted, source: HeadShape, target: HeadShape,
             ears_move_hair: bool = True):
    """Fill in the fitted hair's files, and its extra parts': nif, companion, their meshes and the
    morphs. The hair and its extra parts are fitted as one, so a tie on a ponytail moves with it."""
    members = [f] + f.extras
    shapes = [assets.shape(records.text(m.source.get_subrecord('MODL'))) for m in members]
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
    companion = assets.companion(records.text(f.source.get_subrecord('MODL')))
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
    counts = []
    for kind in list(f.morphs):
        keys = hair_fit.fit_keys(target.keys[kind], source.keys[kind], part_keys[kind], target_src,
                                 target.shape, shape)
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
    nif = assets.find(Path('Meshes') / records.text(hdpt.get_subrecord('MODL')))
    if not nif.exists():
        return f'{nif.name} not found' + (' in Data or the unpacked assets' if assets.assets else
                                          ' (give --assets for parts in BA2s)')
    return None


# ----- records -----------------------------------------------------------------------------------

def race_list_edid(prefix: str, races, all_races, child: bool = False) -> str:
    """The race list's EditorID: one per head for every race on it, else named for its races.
    Child hairs have their own: <prefix>_ChildHairRaces."""
    base = f'{prefix}_{"Child" if child else ""}HairRaces'
    names = sorted(r.editor_id for r in races)
    if names == sorted(r.editor_id for r in all_races):
        return base
    return f'{base}_' + '_'.join(names)


class HairJob(NamedTuple):
    """One head and sex to fit hair to: every race (or every child race) wearing that head."""
    prefix: str                      # the head's EditorID up to its sex (head_prefix)
    sex: str                         # 'MALE' or 'FEMALE'
    head: object                     # the head part
    members: list                    # [(RACE record, RaceConfig)]
    child: bool                      # fitting the child hairs, for the child races


class HairGroup(NamedTuple):
    """What the hair plugin gets for one head (adult or child): its races and fitted hairs."""
    prefix: str
    races: list                      # every race wearing the head
    fitted: list                     # [Fitted]


# The subrecords that can name one of the hair plugin's own records: an HDPT's race list (RNAM),
# morph (MNAM) and extra part (HNAM), a list's entries (LNAM).
OWN_REFS = ('RNAM', 'MNAM', 'LNAM', 'HNAM')


def write_records(path: Path, masters: List[str], groups, plugins, strings_for, author: str,
                  chargen: Optional[Dict] = None, hand_made: Optional[Dict] = None):
    """Create or update the hair plugin. `groups`: [HairGroup].
    Its own hairs, morphs and race lists not in `groups` are removed, whichever race they were for:
    the hair plugin is the hair stage's alone. `chargen`: sex -> vanilla's chargen list (the FLST
    record, chargen_lists), which that sex's adult hairs are added to. `hand_made`: sex -> adult
    hand-made hairs (HDPT records in other plugins, hand_made_hairs), added to chargen with them.
    Returns the plugin's masters."""
    from esplib import Record, SubRecord
    from esplib.utils import FormID
    from fsftools.formid_remap import Remapper
    from fsftools.output_plugin import OutputPlugin

    out = OutputPlugin.open(path, plugins, author, own_refs=OWN_REFS)
    for name in masters:
        out.add_master(name)
    remapper = Remapper(out)
    existing = {(r.signature, r.editor_id): r for r in out}
    next_id, moved = out.light_next_id()
    if moved:
        print(f'  Hair plugin: {moved} records renumbered into the light range. The NPCs '
              f'furrified in this run use the new numbers; after --hair-only, rerun the furrifier')
    pending = []

    def put(sig: str, edid: str, subs) -> int:
        nonlocal next_id
        rec = existing.get((sig, edid))
        if rec is None:
            rec = Record(sig, FormID(next_id))     # its own FormID is written once the masters settle
            next_id += 1
            pending.append(rec)
            existing[(sig, edid)] = rec
        rec.subrecords[:] = [SubRecord('EDID', records.zstr(edid))] + subs
        return rec

    used = set()
    refs = []                     # (subrecord, own record): own references, set once masters settle

    def write_hdpt(f: Fitted, race_list):
        """f's MRPH and HDPT, and its extra parts' before it. Returns the HDPT."""
        extras = [write_hdpt(e, race_list) for e in f.extras]
        k = iter(range(len(extras)))
        morph = put('MRPH', f'MORPH_{f.edid}',
                    [SubRecord(sig, records.zstr(f.morphs[kind])) for kind, sig in (('performance', 'TMPP'),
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
                    subs.append(SubRecord('FULL', records.zstr(text or f.edid)))
                else:
                    subs.append(SubRecord('FULL', bytes(sr.data)))
            elif sig == 'MODL':
                subs.append(SubRecord('MODL', records.zstr(f.model)))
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

    for group in groups:
        lists = {}
        for f in group.fitted:
            name = race_list_edid(group.prefix, f.races, group.races, f.child)
            if name not in lists:
                lists[name] = put('FLST', name, [SubRecord('LNAM', struct.pack('<I', out.ref_to(r)))
                                                 for r in sorted(f.races, key=lambda r: r.editor_id)])
                used.add(('FLST', name))
            write_hdpt(f, lists[name])
    # The adult hairs go into chargen by lists of our own that ADD to vanilla's (FLST ANAM, "Add To
    # List"), never by overriding vanilla's: the player plugins override those (to take out the
    # human male eyes), and whichever loaded last won -- the hairs left chargen when a player
    # plugin loaded after us. An override from an earlier run is dropped.
    for rec in [r for r in out if r.signature == 'FLST' and int(r.form_id.value) in CHARGEN_LISTS.values()]:
        out.remove_record(rec)
    for sex, target in sorted((chargen or {}).items()):
        hairs = [r for group in groups for f in group.fitted if f.sex == sex and not f.child
                 for r in [existing[('HDPT', f.edid)]]]
        theirs = sorted((hand_made or {}).get(sex, []), key=lambda r: r.editor_id)
        if not hairs and not theirs:
            continue                                       # unused: removed below
        edid = f'FSFHair_ChargenOptions{sex.capitalize()}'
        subs = []
        for h in hairs:
            sub = SubRecord('LNAM', b'\0' * 4)
            refs.append((sub, h))
            subs.append(sub)
        subs += [SubRecord('LNAM', struct.pack('<I', out.ref_to(h))) for h in theirs]
        put('FLST', edid, subs + [SubRecord('ANAM', struct.pack('<I', out.ref_to(target)))])
        used.add(('FLST', edid))
    # The remapper added masters for hairs from other plugins (OutputPlugin moved our records if
    # one was small); the new records are numbered by the masters as they now stand.
    for rec in pending:
        rec.form_id = FormID(out.own(int(rec.form_id.value)))
        out.add_record(rec)
    for sub, target in refs:
        sub.data = struct.pack('<I', int(target.form_id.value))
    from fsftools import formids
    for rec in formids.own_records(out.plugin):
        if rec.signature in ('HDPT', 'MRPH', 'FLST') and (rec.signature, rec.editor_id) not in used:
            out.remove_record(rec)
    out.plugin.header.next_object_id = next_id
    out.save()                     # refuses own FormIDs outside a light plugin's range
    return list(out.masters)


def _home(value: int, plugin) -> str:
    """The file a FormID in `plugin` belongs to."""
    from fsftools import formids
    return formids.home(value, plugin)


# ----- the stage ---------------------------------------------------------------------------------

def chargen_lists(plugins) -> Dict:
    """sex -> vanilla's chargen list (Starfield.esm's HeadPartsChargenOptionsMale/Female record),
    which the hair plugin adds its adult hairs to."""
    out = {}
    for sex, fid in CHARGEN_LISTS.items():
        chain = plugins.get_override_chain(fid)
        if chain is None:
            raise ValueError(f'HeadPartsChargenOptions{sex.capitalize()} ({fid:08X}) not in the load order')
        out[sex] = chain.records[0]
    return out


def hand_made_hairs(plugins, plugin_name: str) -> Dict[str, object]:
    """EditorID -> HDPT, for the head parts defined by a plugin other than the hair plugin: a fitted
    hair's EditorID among them names a hand-made one (edited by hand, its record taken into the
    race's plugin), which the stage leaves alone."""
    from fsftools.load_order import winning_records
    return {h.editor_id: h for h in winning_records(plugins, 'HDPT')
            if h.editor_id and _home(int(h.form_id.value), h.plugin).lower() != plugin_name.lower()}


def _manifest(plugin_name: str) -> Path:
    """The hair stage's FitCache manifest, relative to the output folder."""
    return Path('FSFTools') / 'hair_fit' / (Path(plugin_name).stem + '.json')


def run(plugins, data_dir: Path, races, out_dir: Path, plugin_name: str = HAIR_PLUGIN,
        assets: Optional[Path] = None, ears_move_hair: bool = True, dry_run: bool = False,
        strings_for=None, log=print, verbose: bool = False, fit_heads: Optional[Path] = None) -> Optional[Path]:
    """Fit hair for the races (RaceConfigs) into out_dir and write the hair plugin there.
    Returns the plugin's path, or None if no race takes any hair (or on a dry run). `fit_heads`:
    the folder of stand-in heads (load_fit_heads), if any."""
    stand_ins = load_fit_heads(fit_heads)
    for edid, head in sorted(stand_ins.items()):
        log(f'  {edid}: fitted as {head.nif.name} ({FIT_HEADS})')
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
                log(f'  {cfg.child_race_editorid} isn\'t in the load order (sf_races build makes it): '
                    f'no child hair for it')
        for sex, head in race_heads(plugins, race).items():
            groups.setdefault((head_prefix(head), sex), (head, []))[1].append((race, cfg))
        if child is not None:
            heads = section_heads(plugins, child)
            for sex in SEXES:
                if sex not in heads:
                    raise ValueError(f'{child.editor_id} has no {sex.lower()} face part')
                key = (head_prefix(heads[sex]), sex)
                if key in child_groups and child_groups[key][0].editor_id != heads[sex].editor_id:
                    raise ValueError(f'{child_groups[key][0].editor_id} and {heads[sex].editor_id} both '
                                     f'name their fitted hairs {key[0]}: rename one')
                child_groups.setdefault(key, (heads[sex], []))[1].append((child, cfg))

    from fsftools.fit_cache import FitCache
    cache = FitCache(out_dir, _manifest(plugin_name))
    plugin_path = out_dir / plugin_name
    fresh = {}
    by_prefix: Dict[str, list] = {}
    child_by_prefix: Dict[str, list] = {}
    skipped, refit, kept = [], 0, 0
    claimed: Dict[str, str] = {}               # file -> the fitted hair writing it
    theirs = hand_made_hairs(plugins, plugin_name)
    hand: Dict[str, list] = {}                 # sex -> the adult hand-made hairs, for chargen
    held = set()                               # the hand-made hairs' EditorIDs
    prefixes = {prefix for prefix, _ in [*groups, *child_groups]}
    jobs =[HairJob(prefix, sex, head, members, False) for (prefix, sex), (head, members) in sorted(groups.items())] + \
        [HairJob(prefix, sex, head, members, True) for (prefix, sex), (head, members) in sorted(child_groups.items())]
    for job in jobs:
        prefix, sex, head, child = job.prefix, job.sex, job.head, job.child
        all_races = [r for r, _ in job.members]
        into = child_by_prefix if child else by_prefix
        if child:
            if sex not in child_heads:
                raise ValueError(f'{CHILD_SOURCE_RACE} has no {sex.lower()} head')
            hairs, source_head, kinds = child_hairs(plugins, child_source), child_heads[sex], ('performance',)
        else:
            hairs, source_head, kinds = source_hairs(plugins, source_race, sex), source_heads[sex], tuple(MORPH_SUBS)
        candidates = []
        for hdpt in hairs:
            if made_for(hdpt.editor_id or '', prefixes):
                continue
            takers = [r for r, cfg in job.members if wants(hdpt.editor_id, cfg.hair_include, cfg.hair_exclude)]
            if not takers:
                continue
            edid = child_edid(hdpt.editor_id, prefix, sex) if child else fitted_edid(hdpt.editor_id, prefix)
            if edid in theirs:
                mine = theirs[edid]
                log(f'    {edid}: hand-made ({_home(int(mine.form_id.value), mine.plugin)}), not fitted')
                cache.hold(edid)
                held.add(edid)
                if not child:
                    hand.setdefault(sex, []).append(mine)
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
        source = load_head(plugins, files, source_head, log, kinds, stand_ins.get(source_head.editor_id))
        target = load_head(plugins, files, head, log, ('performance',) if child else tuple(MORPH_SUBS),
                           stand_ins.get(head.editor_id))
        fitted = []
        with Progress(f'Fitting {prefix} {sex} {what}', len(candidates)) as bar:
            for hdpt, takers in candidates:
                f = plan_hair(plugins, hdpt, target, prefix, head_folder(head), sex, takers, child)
                pieces = [f] + f.extras
                _claim(claimed, pieces)
                f.digest = _digest(FITTER_VERSION, ears_move_hair, source.digest, target.digest,
                                   *[x for m in pieces for x in
                                     [m.model, *[f'{s.signature}:{bytes(s.data).hex()}' for s in m.source.subrecords],
                                      *part_files(plugins, files, m.source)]])
                fresh[f.edid] = f.digest
                done = cache.is_current(
                    f.edid, f.digest, [Path('Meshes') / m.model.replace('\\', '/') for m in pieces],
                    [Path(v.replace('\\', '/')) / 'morph.dat' for m in pieces for v in m.morphs.values()])
                if done or dry_run:
                    kept += done
                    for m in pieces:         # a kind with no keys wasn't written
                        m.morphs = {k: v for k, v in m.morphs.items()
                                    if (out_dir / v.replace('\\', '/') / 'morph.dat').exists()}
                else:
                    fit_hair(plugins, files, f, source, target, ears_move_hair)
                    for gone in [g for m in pieces for g in m.gone]:
                        (out_dir / gone).unlink(missing_ok=True)
                    for rel, data in [x for m in pieces for x in m.files.items()]:
                        dest = out_dir / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(data)
                    cache.wrote(f.edid, f.digest, [rel for m in pieces for rel in m.files])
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
        log(f'  Hair: would fit {total - sum(1 for e, d in fresh.items() if cache.digest(e) == d)} of '
            f'{total}; {len(set(skipped))} skipped')
        return None
    if not total and not hand and not plugin_path.exists():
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
    write_records(plugin_path, masters, [HairGroup(p, a, f) for d in (by_prefix, child_by_prefix)
                                         for p, (a, f) in sorted(d.items())],
                  plugins, strings_for, 'FSFTools hair fit',
                  chargen=chargen_lists(plugins), hand_made=hand)
    removed = cache.save()
    log(f'  Hair: {total} fitted hairs in {plugin_path} ({refit} refitted, {kept} up to date); '
        f'{len(set(skipped))} skipped' + (f'; {len(held)} hand-made left alone' if held else '') + (f'; {removed} files no fit uses any more deleted' if removed else ''))
    return plugin_path
