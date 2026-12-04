"""A child race for each furry race: the adult's looks, ChildRace's behaviour.

    python sf_races.py build --out C:/tmp/sf_children/out

Vanilla has one child race, ChildRace, for every child. It's HumanRace made small (height 0.86)
with a child's behaviour: flags, keywords, abilities, voices, properties, attacks, body part data.
It has no chargen data (no morph groups, phenotypes, presets or face dials), and its skin has no
body: the child hands and the Akila jumpsuit.

A child race here is a copy of its adult race with:
  - ChildRace's behaviour fields. Lists (keywords, abilities, properties) take ChildRace's changes
    from HumanRace on top of the adult's own; single fields (DAT2, voices, body part data, attacks)
    are ChildRace's.
  - no chargen block, like ChildRace: a child's face is its head part, unmorphed.
  - Armor Race ChildRace, so vanilla child clothes fit.
  - a child skin, shared by the races that name it: the vanilla child skin's pieces (the jumpsuit
    body and the child hands: adult hands don't fit a child), and the adult skins' pieces in the
    slots those leave empty (tails).

The child race is added wherever FSF.esm names its adult race: armor addons and form lists. A list
only facial-hair head parts use is left alone (children have no beards). A piece of the child skin
gets the child race of each adult whose skin holds it: adults reach some pieces through HumanRace,
their Armor Race, without being named.

Run again, it updates the child races and skin in place, under the same FormIDs. A child race
keeps the head parts it has (its HEAD entries, each sex's): a child's head is made in the CK and
put on the child race there. A new child race starts with the adult's. Likewise its face skin
tones (FSTT): a child's group points male_default and female_default at one list, so the one
child head's material colour is an entry for both sexes -- the game swaps that colour for the
STON entry when it builds a child's face (children have no FaceGen).
"""
import struct
from dataclasses import dataclass
from typing import Dict, List

from esplib import Plugin, SubRecord
from esplib.utils import FormID

from fsftools import formids, records
from fsftools.race_copy import _ARMA_AFTER_MODL, _FLST_AFTER_LNAM, _add_race, _set_string

VANILLA = 'Starfield.esm'
HUMAN_RACE = 'HumanRace'
CHILD_RACE = 'ChildRace'
CHILD_SKIN = 'Skin_Child_NOTPLAYABLE'
FACIAL_HAIR = 4                     # HDPT PNAM type

# The chargen block of each sex, from its NAM0 marker up to the skin-tone tables (BSTT).
CHARGEN = {'NAM0', 'NNAM', 'RPRM', 'RPRF', 'MPGN', 'MPGM', 'FMRI', 'FMRU', 'FMRN', 'FMRS', 'FMSR',
           'FDDS', 'FDSI', 'FDSL'}
# Single behaviour fields taken whole from ChildRace.
SINGLE = ('DAT2', 'VTCK', 'GNAM')
ATTACKS = {'ATKD', 'ATKE', 'ATKS'}


class ChildRaceError(ValueError):
    pass


@dataclass
class ChildSpec:
    adult: str          # adult race EditorID
    child: str          # child race EditorID
    skin: str           # child skin ARMO EditorID, shared by the races that name it


def specs_from_races(races) -> List[ChildSpec]:
    """The child races the race TOMLs ask for (RaceConfig.child_race_editorid)."""
    out = []
    for cfg in races:
        if cfg.child_race_editorid:
            if not cfg.child_skin_editorid:
                raise ChildRaceError(f"{cfg.editorid}: child_race_editorid needs child_skin_editorid")
            want = cfg.editorid[:-len('Race')] + 'ChildRace' if cfg.editorid.endswith('Race') else None
            if cfg.child_race_editorid != want:
                raise ChildRaceError(f"{cfg.editorid}: the child race must be named {want or '<X>ChildRace for <X>Race'}, "
                                     f"not {cfg.child_race_editorid} (sf_racecheck pairs them by name)")
            out.append(ChildSpec(cfg.editorid, cfg.child_race_editorid, cfg.child_skin_editorid))
    return out


def load_vanilla(data_dir) -> Plugin:
    from pathlib import Path

    from fsftools.load_order import no_string_tables
    no_string_tables()                # Starfield.esm is localized; its strings aren't needed here
    return Plugin.load(Path(data_dir) / VANILLA, only_signatures={'RACE', 'ARMO', 'ARMA'})


def _subs(rec, sig) -> list:
    return [bytes(s.data) for s in rec.get_subrecords(sig)]


def _u32s(data: bytes) -> List[int]:
    return list(struct.unpack(f'<{len(data) // 4}I', data))


def _props(rec) -> Dict[int, bytes]:
    """PRPS as {actor value: entry}: 12-byte entries keyed by their first u32."""
    sub = rec.get_subrecord('PRPS')
    d = bytes(sub.data) if sub else b''
    return {records.unpack_u32(d[i:i + 4]): d[i:i + 12] for i in range(0, len(d), 12)}


def _list_diff(ours: List[int], human: List[int], child: List[int]) -> List[int]:
    """ours with ChildRace's additions to and removals from HumanRace's list."""
    out = [v for v in ours if not (v in human and v not in child)]
    return out + [v for v in child if v not in human and v not in out]


class _Vanilla:
    """Starfield.esm's records, with references as `main` writes them."""

    def __init__(self, vanilla: Plugin, main: Plugin):
        self.plugin = vanilla
        names = [m.lower() for m in main.header.masters]
        if VANILLA.lower() not in names:
            raise ChildRaceError(f"{formids.file_name(main)} doesn't have {VANILLA} as a master")
        at = names.index(VANILLA.lower())
        # Starfield.esm's own FormIDs are 00xxxxxx; as main's master at `at` they're encoded so.
        self.ref = lambda obj: main.encode_form_id(at, obj & 0xFFFFFF)
        if self.ref(0) != 0:
            raise ChildRaceError(f"{VANILLA} isn't {formids.file_name(main)}'s first master")
        self.human = self.need(HUMAN_RACE)
        self.child = self.need(CHILD_RACE)
        self.skin = self.need(CHILD_SKIN)

    def need(self, edid):
        rec = self.plugin.get_record_by_editor_id(edid)
        if rec is None:
            raise ChildRaceError(f"{VANILLA} has no {edid}")
        return rec

    def record(self, fid: int):
        return next((r for r in self.plugin if int(r.form_id.value) == fid), None)


def _behaviour(rec, human, child, notes: List[str]):
    """Give rec (a copy of an adult race) ChildRace's behaviour."""
    edid = rec.editor_id
    # Keywords and abilities: ChildRace's changes on top of the adult's own.
    kw = _list_diff(_u32s(bytes(rec.get_subrecord('KWDA').data)),
                    _u32s(_subs(human, 'KWDA')[0]), _u32s(_subs(child, 'KWDA')[0]))
    rec.get_subrecord('KWDA').data = struct.pack(f'<{len(kw)}I', *kw)
    rec.get_subrecord('KSIZ').data = struct.pack('<I', len(kw))
    spells = _list_diff([records.unpack_u32(s) for s in _subs(rec, 'SPLO')],
                        [records.unpack_u32(s) for s in _subs(human, 'SPLO')], [records.unpack_u32(s) for s in _subs(child, 'SPLO')])
    _replace_run(rec, {'SPLO'}, [SubRecord('SPLO', struct.pack('<I', v)) for v in spells], before='WNAM')
    # Properties: by actor value. ChildRace changes some values and drops some entries.
    ours, h, c = _props(rec), _props(human), _props(child)
    for av in h:
        if av not in c:
            ours.pop(av, None)
        elif c[av] != h[av]:
            ours[av] = c[av]
    for av in c:
        if av not in h:
            ours[av] = c[av]
    rec.get_subrecord('PRPS').data = b''.join(ours.values())
    # Single fields: ChildRace's. The adults don't change them; say so if one ever does.
    for sig in SINGLE:
        if _subs(rec, sig) != _subs(human, sig):
            notes.append(f"{edid}: its adult race changes {sig} from {HUMAN_RACE}; it takes {CHILD_RACE}'s")
        rec.get_subrecord(sig).data = _subs(child, sig)[0]
    if sorted(zip(_subs(rec, 'ATKD'), _subs(rec, 'ATKE'))) != sorted(zip(_subs(human, 'ATKD'), _subs(human, 'ATKE'))):
        notes.append(f"{edid}: its adult race changes the attacks from {HUMAN_RACE}; it takes {CHILD_RACE}'s")
    _replace_run(rec, ATTACKS, [SubRecord(s.signature, bytes(s.data))
                                for s in child.subrecords if s.signature in ATTACKS])


def _replace_run(rec, sigs, new, before=None):
    """Replace the contiguous run of `sigs` subrecords with `new`; with none, put `new` before
    `before`."""
    subs = rec.subrecords
    at = [i for i, s in enumerate(subs) if s.signature in sigs]
    if at:
        if at != list(range(at[0], at[-1] + 1)):
            raise ChildRaceError(f"{rec.editor_id}: {sorted(sigs)} aren't together")
        subs[at[0]:at[-1] + 1] = new
    else:
        i = next(i for i, s in enumerate(subs) if s.signature == before)
        subs[i:i] = new


def _drop_chargen(rec):
    """Remove both sexes' chargen blocks: morph groups, phenotypes, presets, face dials."""
    rec.subrecords[:] = [s for s in rec.subrecords if s.signature not in CHARGEN]


def _head_runs(rec) -> Dict[str, tuple]:
    """The head-part run of each sex: the INDX/HEAD subrecords after its MNAM or FNAM marker,
    as {sex: (start, end)} slice bounds. Only runs that hold a HEAD count."""
    subs, out, sex, i = rec.subrecords, {}, None, 0
    while i < len(subs):
        sig = subs[i].signature
        if sig in ('MNAM', 'FNAM'):
            sex = 'MALE' if sig == 'MNAM' else 'FEMALE'
        elif sig in ('INDX', 'HEAD'):
            j = i
            while j < len(subs) and subs[j].signature in ('INDX', 'HEAD'):
                j += 1
            if sex and any(s.signature == 'HEAD' for s in subs[i:j]):
                out[sex] = (i, j)
            i = j
            continue
        i += 1
    return out


def _own_heads(rec) -> Dict[str, list]:
    """A child race's head parts by sex, as copies of its INDX/HEAD subrecords."""
    return {sex: [SubRecord(s.signature, bytes(s.data)) for s in rec.subrecords[a:b]]
            for sex, (a, b) in _head_runs(rec).items()}


def _keep_heads(rec, heads: Dict[str, list]) -> bool:
    """Put a child race's own head parts back after it was recopied from its adult (its head is
    made in the CK). True if that changed anything."""
    runs = _head_runs(rec)
    changed = False
    for sex in sorted(heads, key=lambda s: runs.get(s, (0,))[0], reverse=True):   # back to front
        if sex not in runs:
            raise ChildRaceError(f"{rec.editor_id}: its adult race has no {sex.lower()} head parts")
        a, b = runs[sex]
        if [(s.signature, bytes(s.data)) for s in rec.subrecords[a:b]] != \
                [(s.signature, bytes(s.data)) for s in heads[sex]]:
            rec.subrecords[a:b] = heads[sex]
            changed = True
    return changed


def _own_fields(rec, sig) -> List[bytes]:
    """A child race's own `sig` subrecords, in order."""
    return [bytes(s.data) for s in rec.get_subrecords(sig)]


def _keep_fields(rec, sig, own: List[bytes]) -> bool:
    """Put a child race's own `sig` values back after it was recopied from its adult (set in the
    CK). True if that changed anything."""
    subs = rec.get_subrecords(sig)
    if not own or [bytes(s.data) for s in subs] == own:
        return False
    if len(subs) != len(own):
        raise ChildRaceError(f"{rec.editor_id} has {len(own)} {sig}, its adult race {len(subs)}")
    for s, data in zip(subs, own):
        s.data = data
    return True


def _make_child(rec, spec: ChildSpec, van: _Vanilla, skin_fid: int, notes):
    _set_string(rec.get_subrecord('EDID'), spec.child)
    _behaviour(rec, van.human, van.child, notes)
    _drop_chargen(rec)
    rec.get_subrecord('WNAM').data = struct.pack('<I', skin_fid)
    rec.get_subrecord('RNAM').data = struct.pack('<I', van.ref(int(van.child.form_id.value)))


def _slots(rec) -> int:
    sub = rec.get_subrecord('BO64') if rec is not None else None
    return int.from_bytes(bytes(sub.data)[:8], 'little') if sub is not None else 0


def _addons(armo) -> List[tuple]:
    """An armor's (INDX, MODL) pairs, as bytes."""
    out, indx = [], None
    for s in armo.subrecords:
        if s.signature == 'INDX':
            indx = bytes(s.data)
        elif s.signature == 'MODL':
            out.append((indx, bytes(s.data)))
            indx = None
    return out


class _Builder:
    def __init__(self, main: Plugin, vanilla: Plugin):
        self.main = main
        self.van = _Vanilla(vanilla, main)
        self.own = formids.own_records(main)
        self.by_edid = {r.editor_id: r for r in self.own if r.editor_id}
        self.by_fid = {int(r.form_id.value): r for r in main}
        self.next_id = max([main.header.next_object_id]
                           + [(int(r.form_id.value) & 0xFFFFFF) + 1 for r in self.own])
        self.notes: List[str] = []
        self.made: List[str] = []           # EditorIDs of records new this run

    def fid(self, rec) -> int:
        return int(rec.form_id.value)

    def need(self, edid, sig):
        rec = self.by_edid.get(edid)
        if rec is None or rec.signature != sig:
            raise ChildRaceError(f"{formids.file_name(self.main)} has no {sig} {edid}")
        return rec

    def record_for(self, edid, sig, template):
        """The own record `edid`, from an earlier run, or a new copy of `template` under it."""
        rec = self.by_edid.get(edid)
        if rec is not None:
            if rec.signature != sig:
                raise ChildRaceError(f"{edid} is a {rec.signature}, not a {sig}")
            fresh = template.copy()
            rec.subrecords[:] = fresh.subrecords
            rec.flags = fresh.flags
            _set_string(rec.get_subrecord('EDID'), edid)
            return rec
        rec = template.copy()
        rec.form_id = FormID(self.main.encode_form_id(None, self.next_id))
        self.next_id += 1
        _set_string(rec.get_subrecord('EDID'), edid)
        self.main.add_record(rec)
        self.by_edid[edid] = rec
        self.by_fid[self.fid(rec)] = rec
        self.own.append(rec)
        self.made.append(edid)
        return rec

    def build(self, specs: List[ChildSpec]) -> dict:
        adults = {s.adult: self.need(s.adult, 'RACE') for s in specs}
        skins = {}
        for s in specs:
            skins.setdefault(s.skin, []).append(s)
        # Skins first: the races point at them. An ARMO keeps its FormID across runs.
        skin_recs = {name: self.child_skin(name, [adults[s.adult] for s in members])
                     for name, members in skins.items()}
        children = {}
        for s in specs:
            earlier = self.by_edid.get(s.child)
            was_race = earlier is not None and earlier.signature == 'RACE'
            heads = _own_heads(earlier) if was_race else {}
            fstt = _own_fields(earlier, 'FSTT') if was_race else []
            rec = self.record_for(s.child, 'RACE', adults[s.adult])
            _make_child(rec, s, self.van, self.fid(skin_recs[s.skin]), self.notes)
            if _keep_heads(rec, heads):
                self.notes.append(f"{s.child}: kept its own head parts")
            if _keep_fields(rec, 'FSTT', fstt):
                self.notes.append(f"{s.child}: kept its own face skin tones (FSTT)")
            children[s.adult] = rec
        added = self.add_to_lists(specs, adults, children, skins, skin_recs)
        self.main.header.next_object_id = self.next_id
        return {'children': {s.child: self.fid(children[s.adult]) for s in specs},
                'skins': {n: self.fid(r) for n, r in skin_recs.items()},
                'made': self.made, 'added': added, 'notes': self.notes}

    def child_skin(self, name, adults) -> object:
        """The shared child skin: vanilla's child pieces (the jumpsuit body, the child hands --
        adult hands don't fit a child), and the adult skins' pieces in the slots vanilla's
        leaves empty (tails)."""
        adult_skins = []
        for a in adults:
            skin = self.by_fid.get(records.unpack_u32(bytes(a.get_subrecord('WNAM').data)))
            if skin is None or skin.signature != 'ARMO':
                raise ChildRaceError(f"{a.editor_id}'s skin (WNAM) isn't an armor in {formids.file_name(self.main)}")
            adult_skins.append(skin)
        rec = self.record_for(name, 'ARMO', adult_skins[0])
        vanilla = 0
        pieces = []
        for indx, modl in _addons(self.van.skin):
            vanilla |= _slots(self.van.record(records.unpack_u32(modl)))
            pieces.append((indx, struct.pack('<I', self.van.ref(records.unpack_u32(modl)))))
        for skin in adult_skins:
            for indx, modl in _addons(skin):
                arma = self.by_fid.get(records.unpack_u32(modl))
                if arma is not None and not _slots(arma) & vanilla and modl not in [m for _, m in pieces]:
                    pieces.append((indx, modl))
        subs = rec.subrecords
        first = next(i for i, s in enumerate(subs) if s.signature in ('INDX', 'MODL'))
        rest = [s for s in subs[first:] if s.signature not in ('INDX', 'MODL')]
        new = []
        for indx, modl in pieces:
            if indx is not None:
                new.append(SubRecord('INDX', indx))
            new.append(SubRecord('MODL', modl))
        subs[first:] = new + rest
        rec.get_subrecord('RNAM').data = struct.pack('<I', self.van.ref(int(self.van.child.form_id.value)))
        return rec

    def add_to_lists(self, specs, adults, children, skins, skin_recs) -> Dict[str, List[str]]:
        """The child races, wherever main names their adults; the skin's pieces, by skin."""
        child_of = {self.fid(adults[s.adult]): self.fid(children[s.adult]) for s in specs}
        beard_only = self.facial_hair_lists()
        added: Dict[str, List[str]] = {}

        def add(rec, sig, race, after, keep_sorted=True):
            if _add_race(rec, sig, race, after, keep_sorted):
                added.setdefault(rec.editor_id, []).append(self.by_fid[race].editor_id)

        # A skin piece fits every child whose adult skin holds it.
        for name, members in skins.items():
            for s in members:
                adult_skin = self.by_fid[records.unpack_u32(bytes(adults[s.adult].get_subrecord('WNAM').data))]
                held = {m for _, m in _addons(adult_skin)}
                for _, modl in _addons(skin_recs[name]):
                    arma = self.by_fid.get(records.unpack_u32(modl))
                    if arma is not None and modl in held:
                        add(arma, 'MODL', self.fid(children[s.adult]), _ARMA_AFTER_MODL)
        for rec in list(self.main):
            if rec.signature == 'ARMA':
                named = {records.unpack_u32(bytes(s.data)) for s in rec.subrecords if s.signature in ('RNAM', 'MODL')}
                for adult, child in child_of.items():
                    if adult in named:
                        add(rec, 'MODL', child, _ARMA_AFTER_MODL)
            elif rec.signature == 'FLST' and self.fid(rec) not in beard_only:
                named = {records.unpack_u32(bytes(s.data)) for s in rec.get_subrecords('LNAM')}
                for adult, child in child_of.items():
                    if adult in named:
                        add(rec, 'LNAM', child, _FLST_AFTER_LNAM, keep_sorted=False)
        return added

    def facial_hair_lists(self) -> set:
        """Form lists that only facial-hair head parts use as their valid races."""
        types: Dict[int, set] = {}
        for rec in self.main:
            if rec.signature == 'HDPT' and rec.get_subrecord('RNAM') is not None:
                pnam = rec.get_subrecord('PNAM')
                kind = records.unpack_u32(bytes(pnam.data)) if pnam is not None else None
                types.setdefault(records.unpack_u32(bytes(rec.get_subrecord('RNAM').data)), set()).add(kind)
        return {fid for fid, kinds in types.items() if kinds == {FACIAL_HAIR}}


def add_child_races(main: Plugin, vanilla: Plugin, specs: List[ChildSpec]) -> dict:
    """Add (or update) the child races and their skins in `main`, in place. Returns a report:
    'children' and 'skins' {EditorID: FormID}, 'made' (new this run), 'added' {record: [races]},
    'notes'."""
    if not specs:
        return {'children': {}, 'skins': {}, 'made': [], 'added': {}, 'notes': []}
    return _Builder(main, vanilla).build(specs)
