"""Who goes with whom: surname families, quest copies, and children's parents.

- A surname family is everyone whose name ends in one of builtin.toml's [kinship] surnames (Jr/Sr
  and nicknames in quotes ignored), unless the name is listed in not_family. The family shares a
  race and breed; each member keeps their own looks.
- Quest copies are records with the same full name, at least one of them Unique, whose name
  doesn't end in a role word and isn't used by both sexes (Resident, Customer, Patron are roles):
  the same person in another quest state. Copies share what the
  furrifier rolls (race, breed, tone, phenotype, morphs, tints); the lead is the first Unique record
  by EditorID. Hair and beards follow each record's own (furrify_npc).
- A child's parent is the scheme's [parents] entry, else the adult whose EditorID is the child's
  minus its last part plus Mother/Father/Mom/Dad/Parent/Mama/Papa (a number may follow).

The scheme's hand-written [aliases] and [families] win for the NPCs they name. Which race a group
gets (pins, hashing) is RaceAssigner's business; this module only finds the groups.
"""
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from fsftools import records
from fsftools.records import PART_FACIAL_HAIR

SUFFIXES = {'Jr.', 'Jr', 'Sr.', 'Sr', 'II', 'III', 'IV'}
PARENT_WORDS = ('Mother', 'Father', 'Mom', 'Dad', 'Parent', 'Mama', 'Papa')
FLAG_UNIQUE = 0x20          # ACBS flags


@dataclass
class KinConfig:
    """builtin.toml's [kinship]."""
    role_words: Set[str] = field(default_factory=set)
    not_family: Set[str] = field(default_factory=set)
    surnames: Set[str] = field(default_factory=set)


@dataclass
class Person:
    edid: str
    name: str
    sex: str                    # 'MALE' / 'FEMALE'
    unique: bool
    child: bool                 # a ChildRace NPC
    cls: str = ''               # its classification
    beard: Optional[str] = None     # its vanilla facial-hair part's EditorID


def name_words(name: str) -> List[str]:
    """A name's words without nicknames in quotes, bracketed notes, or a Jr/Sr/II ending."""
    words = re.sub(r'"[^"]*"|\([^)]*\)', ' ', name or '').split()
    while words and words[-1] in SUFFIXES:
        words.pop()
    return words


def surname(name: str, cfg: KinConfig) -> Optional[str]:
    words = name_words(name)
    if len(words) < 2 or words[-1] in cfg.role_words or ' '.join(words) in cfg.not_family:
        return None
    return words[-1] if words[-1] in cfg.surnames else None


def copy_groups(people: Dict[str, Person], cfg: KinConfig) -> Dict[str, List[str]]:
    """{lead: members, lead included, by EditorID}: same full name, at least one Unique, one sex."""
    by_name: Dict[str, List[Person]] = {}
    for p in people.values():
        words = name_words(p.name)
        if p.name.strip() and words and words[-1] not in cfg.role_words:
            by_name.setdefault(p.name.strip(), []).append(p)
    out = {}
    for group in by_name.values():
        if len(group) > 1 and any(p.unique for p in group) and len({p.sex for p in group}) == 1:
            members = sorted(p.edid for p in group)
            lead = min(p.edid for p in group if p.unique)
            out[lead] = members
    return out


def stem_parent(edid: str, adults: Set[str]) -> Optional[str]:
    """City_AC_FABQ09_Daughter -> City_AC_FABQ09_Mother, if that adult exists."""
    if '_' not in edid:
        return None
    stem = edid.rsplit('_', 1)[0]
    pattern = re.compile(re.escape(stem) + r'_(' + '|'.join(PARENT_WORDS) + r')\d*$')
    found = sorted(a for a in adults if pattern.match(a))
    return found[0] if found else None


class Kinship:
    """The groups among `people` (the furrifiable NPCs, by EditorID)."""

    def __init__(self, people: Dict[str, Person], cfg: KinConfig, scheme):
        self.people = people
        self.copies = copy_groups(people, cfg)
        self.copy_lead = {m: lead for lead, members in self.copies.items() for m in members}
        # Who shares whose looks: the scheme's aliases (the same NPC in different contexts: their
        # first member) and quest copies. Families share only their race.
        self.look_lead = dict(self.copy_lead)
        for members in scheme.aliases.values():
            for m in members:
                self.look_lead[m] = members[0]
        # A race group: hand-written alias, hand-written family, surname, copies; else none.
        self.group_of: Dict[str, str] = {}
        for p in people.values():
            name = surname(p.name, cfg)
            if name:
                self.group_of[p.edid] = f'surname:{name}'
            elif p.edid in self.copy_lead:
                self.group_of[p.edid] = f'copies:{self.copy_lead[p.edid]}'
        for kind, table in (('family', scheme.families), ('alias', scheme.aliases)):
            for name, members in table.items():
                for m in members:
                    self.group_of[m] = f'{kind}:{name}'
        self.groups: Dict[str, List[str]] = {}
        for edid, key in sorted(self.group_of.items()):
            if edid in people:
                self.groups.setdefault(key, []).append(edid)
        # Hand-written groups keep their order: their first member seeds the race, as always.
        for kind, table in (('family', scheme.families), ('alias', scheme.aliases)):
            for name, members in table.items():
                key = f'{kind}:{name}'
                if key in self.groups:
                    self.groups[key] = [m for m in members if m in people and self.group_of[m] == key]
        adults = {e for e, p in people.items() if not p.child}
        self.parent: Dict[str, Tuple[str, str]] = {}      # child -> (parent, how found)
        for e, p in people.items():
            if not p.child or e in self.group_of:
                continue
            if e in scheme.parents:
                self.parent[e] = (scheme.parents[e], '[parents]')
            else:
                found = stem_parent(e, adults)
                if found:
                    self.parent[e] = (found, 'EditorID')

    def seed(self, key: str) -> str:
        """What a group's race is hashed on: the surname, else its first member (as the scheme's
        families always have been)."""
        kind, name = key.split(':', 1)
        return f'surname:{name}' if kind == 'surname' else self.groups[key][0]

    def beard_rule(self, edid: str):
        """How a copy's beard is picked: None (rolled as usual: every copy of its group has the
        same vanilla beard, or none), 'none' (it has none while another copy has one), or
        ('pick', i): the i-th of the group's different vanilla beards, given the i-th furry beard
        in turn."""
        lead = self.copy_lead.get(edid)
        if lead is None:
            return None
        beards = {self.people[m].beard for m in self.copies[lead]}
        if len(beards) <= 1:
            return None
        own = self.people[edid].beard
        if own is None:
            return 'none'
        return ('pick', sorted(b for b in beards if b is not None).index(own))


def load_kin_config(raw: dict) -> KinConfig:
    k = raw.get('kinship', {})
    return KinConfig(set(k.get('role_words', [])), set(k.get('not_family', [])), set(k.get('surnames', [])))


class Names:
    """NPC full names, through the string tables of the plugin holding the record."""

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.tables = {}

    def _table(self, stem):
        if stem not in self.tables:
            from fsftools.string_table import load_all_string_tables
            self.tables[stem] = load_all_string_tables(self.data_dir, stem)
        return self.tables[stem]

    def __call__(self, npc) -> str:
        full = npc.get_subrecord('FULL')
        if full is None:
            return ''
        plugin = npc.plugin
        if plugin.header.is_localized and len(full.data) == 4:
            sid = struct.unpack('<I', bytes(full.data))[0]
            for stem in (Path(plugin.file_path).stem, 'Starfield'):
                text = self._table(stem).get(sid)
                if text is not None:
                    return text
            return ''
        return records.text(full)


def person(npc, plugins, names: Names, child: bool, cls: str) -> Person:
    from fsftools.load_order import npc_sex
    acbs = npc.get_subrecord('ACBS')
    flags = struct.unpack_from('<I', bytes(acbs.data), 0)[0] if acbs is not None else 0
    beard = None
    for s in npc.get_subrecords('PNAM'):
        part = plugins.resolve_form_id(s.get_form_id(0), npc.plugin)
        if records.part_type(part) == PART_FACIAL_HAIR:
            beard = part.editor_id
            break
    return Person(npc.editor_id or '', names(npc), npc_sex(npc), bool(flags & FLAG_UNIQUE), child, cls, beard)


def collect_people(plugins, order, classifier, data_dir):
    """Every human and child NPC (crowds left out): (people, entries). people: {EditorID: Person}
    for those with an appearance (not CLASS_SKIP); entries: (npc, EditorID, class, is a child) for
    all, in load-order order."""
    from fsftools.classify import npc_attributes
    from fsftools.plugin_loader import enumerate_human_npcs
    from fsftools.progress import Progress
    names = Names(data_dir)
    people, entries = {}, []
    with Progress('Classifying NPCs') as bar:
        for npc, vanilla_race in enumerate_human_npcs(plugins, order):
            bar.update()
            if vanilla_race == 'HumanCrowdRace':        # crowds change through their outfits
                continue
            attrs = npc_attributes(npc, plugins)
            cls = classifier.classify(attrs)
            edid = attrs['EDITORID']
            child = vanilla_race == 'ChildRace'
            if cls != 'CLASS_SKIP':
                people[edid] = person(npc, plugins, names, child, cls)
            entries.append((npc, edid, cls, child))
    return people, entries
