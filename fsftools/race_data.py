"""What a furry race really offers, read from its plugins and checked against its TOML.

The TOML chooses among these; it never invents them. Anything it names that the plugins don't
define fails at startup, because the game silently drops an unresolvable tint or morph.
"""
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fsftools import records
from fsftools.config import RaceConfig
from fsftools.records import (FLAG_EXTRA_PART, FLAG_FEMALE, FLAG_MALE, FLAG_PLAYABLE, KIND_COMPLEX,
                              KIND_MODULATION, KIND_SIMPLE, PART_FACIAL_HAIR)

SCAR_SLOT = 'Scars'          # the tint slot (TNAM) of a scar: a Complex group, four channels
SCAR_COLOR = '_color.dds'    # a scar's colour texture ends so; its other channels, _normal/_ao/_rough


class AvmIndex(dict):
    """AVMD groups by (kind, TNAM), plus `by_edid`, the same groups by EditorID (what a Complex
    entry's VNAM names). A name is unique only within a kind (ComplexionMask1 is both a Simple and
    a Modulation group), so the kind is part of the key."""

    def __init__(self, *args):
        super().__init__(*args)
        self.by_edid = dict(getattr(args[0], 'by_edid', {})) if args else {}

    def copy(self) -> 'AvmIndex':
        return AvmIndex(self)

    def lay_over(self, plugin) -> None:
        """Add a plugin's groups; its names win."""
        for rec in plugin.get_records_by_signature('AVMD'):
            tnam, mnam = rec.get_subrecord('TNAM'), rec.get_subrecord('MNAM')
            name = records.text(tnam)
            if name and mnam is not None and len(mnam.data) == 4:
                self[(records.read_u32(mnam), name)] = rec
            if rec.editor_id:
                self.by_edid[rec.editor_id] = rec


def avm_index(plugins, order: Optional[List[str]] = None) -> AvmIndex:
    """Every AVMD group in the load order (or in `order`'s plugins); a later plugin wins. AVMD
    groups are found by name, never by FormID."""
    sources = plugins if order is None else [plugins.get_plugin(n) for n in order]
    index = AvmIndex()
    for plugin in sources:
        if plugin is not None:
            index.lay_over(plugin)
    return index


# The player plugins (FSFPlayer_FOX.esm, FSFPlayer_HYENA.esm...) are alternatives: each holds one
# race's tint groups under the GLOBAL names (Dermaesthetic, ComplexionMask1...), so only one is
# ever active, and a mod manager deploys only that one. Furrifying mustn't depend on which: every
# race's tint plugin leaves the load order, and each race reads its own on top of what's left.

def tint_plugin_path(name: str, data_dir) -> Path:
    """A race's tint plugin: a path, or a file name in the data folder. Missing is an error."""
    p = Path(name)
    if not p.is_absolute():
        p = Path(data_dir) / p
    if not p.is_file():
        raise ValueError(f"tint plugin {name} not found ({p}); give its path if it isn't deployed")
    return p


def without_tint_plugins(order: List[str], tint_plugins) -> List[str]:
    """The load order without any race's tint plugin, whichever of them is active."""
    names = {Path(t).name.lower() for t in tint_plugins if t}
    return [n for n in order if n.lower() not in names]


def race_avm(base: AvmIndex, tint_plugin) -> AvmIndex:
    """`base` (the load order's groups) with a race's tint plugin's groups over it."""
    if tint_plugin is None:
        return base
    index = AvmIndex(base)
    index.lay_over(tint_plugin)
    return index


def group_entries(rec) -> Dict[str, Tuple[Optional[str], bytes]]:
    """A group's entries as {LNAM: (VNAM texture or None, NNAM colour bytes)}."""
    entries, key = {}, None
    for sr in rec.subrecords:
        if sr.signature == 'LNAM':
            key = records.text(sr)
            entries[key] = (None, b'\0\0\0\0')
        elif key is None:
            continue
        elif sr.signature == 'VNAM':
            entries[key] = (records.text(sr), entries[key][1])
        elif sr.signature == 'NNAM':
            entries[key] = (entries[key][0], sr.data)
    return entries


def sex_flag(sex: str) -> int:
    return FLAG_FEMALE if sex == 'FEMALE' else FLAG_MALE


def _part_races(hdpt, plugins) -> set:
    """EditorIDs of the races a head part's RNAM allows: a FormList of races, or one race."""
    rnam = hdpt.get_subrecord('RNAM')
    if rnam is None or len(rnam.data) != 4:
        return set()
    target = plugins.resolve_form_id(rnam.get_form_id(0), hdpt.plugin)
    if target is None:
        return set()
    if target.signature == 'RACE':
        return {target.editor_id}
    races = set()
    for sr in target.get_subrecords('LNAM'):
        rec = plugins.resolve_form_id(sr.get_form_id(0), target.plugin)
        if rec is not None and rec.signature == 'RACE':
            races.add(rec.editor_id)
    return races


@dataclass
class TintOption:
    slot: str
    option: str
    texture: str


class RaceAppearance:
    """Head parts, tints and face tables for one race, validated against its config."""

    def __init__(self, cfg: RaceConfig, plugins, avm, data_dir: Path):
        self.cfg = cfg
        self.avm = avm               # this race's view of the AVMD groups: its tint plugin on top
        self.problems: List[str] = list(cfg.problems)
        self.warnings: List[str] = []
        self.race = plugins.get_record_by_edid('RACE', cfg.editorid)
        if self.race is None:
            raise ValueError(f"race {cfg.editorid} not found; is {cfg.plugin} in the load order?")
        self.base_parts = self._load_base_parts(plugins)
        self.child_parts = self._load_child_parts(plugins)
        self.child_tones = self._load_child_tones(plugins, avm)
        self.facial_hair = self._load_facial_hair(plugins)
        self.beard_colors = self._load_part_colors(avm)
        self.phenotype_ids, self.regions = self._load_face_table()
        self.morph_keys = {records.text(sr) for sr in self.race.get_subrecords('MPGM')}
        self.tints = self._load_tints(avm, Path(data_dir))
        self.colors = self._load_tint_colors(avm)
        self.scars = self._load_scars(Path(data_dir))
        self._check_phenotypes()
        self._check_tones(avm)
        self._check_morphs()
        if self.problems:
            raise ValueError(f"{cfg.editorid} config doesn't match its plugins:\n  " + '\n  '.join(self.problems))

    def _load_base_parts(self, plugins):
        """RACE HEAD entries plus the TOML's extra parts (a tongue isn't a RACE HEAD entry)."""
        parts = {'MALE': [], 'FEMALE': []}
        for sr in self.race.get_subrecords('HEAD'):
            hdpt = plugins.resolve_form_id(sr.get_form_id(0), self.race.plugin)
            if hdpt is None:
                self.problems.append(f"RACE HEAD {sr.data.hex()} does not resolve")
                continue
            for sex in parts:
                if records.part_flags(hdpt) & sex_flag(sex):
                    parts[sex].append(hdpt)
        for sex in ('MALE', 'FEMALE'):
            for edid in self.cfg.extra_parts_for(sex):
                hdpt = plugins.get_record_by_edid('HDPT', edid)
                if hdpt is None:
                    self.problems.append(f"extra part {edid} is not an HDPT")
                else:
                    parts[sex].append(hdpt)
        return parts

    def _load_child_parts(self, plugins):
        """The child race's parts for each sex, by its male and female head sections (a child's
        head serves boys and girls, so its sex flags don't say). Not the TOML's extra parts: those
        are the adult's (its tongue); a child's tongue is an extra part of its own mouth.
        None if the race has no child race in the load order."""
        edid = self.cfg.child_race_editorid
        child = plugins.get_record_by_edid('RACE', edid) if edid else None
        if child is None:
            return None
        parts, sex = {'MALE': [], 'FEMALE': []}, None
        for sr in child.subrecords:
            if sr.signature in ('MNAM', 'FNAM'):
                sex = 'MALE' if sr.signature == 'MNAM' else 'FEMALE'
            elif sr.signature == 'HEAD' and sex is not None:
                hdpt = plugins.resolve_form_id(sr.get_form_id(0), child.plugin)
                if hdpt is None:
                    self.problems.append(f"{edid} HEAD {sr.data.hex()} does not resolve")
                else:
                    parts[sex].append(hdpt)
        return parts

    def _load_child_tones(self, plugins, avm) -> Dict[str, Tuple[int, str]]:
        """{sex: (how many tones, list EditorID)} of the child race's face list: its FSTT group's
        male_default / female_default (a child has no phenotype). A child's face is built at runtime,
        its head material's colour swapped for its STON entry of this list, so a child's tone
        indexes it, not the adult's. Empty without a child race or its FSTT."""
        from fsftools.avm import complex_entries, complex_target
        edid = self.cfg.child_race_editorid
        child = plugins.get_record_by_edid('RACE', edid) if edid else None
        fstt = child.get_subrecord('FSTT') if child is not None else None
        group = avm.get((KIND_COMPLEX, records.text(fstt))) if fstt is not None else None
        if group is None:
            return {}
        entries = dict(complex_entries(group))
        out = {}
        for sex in ('MALE', 'FEMALE'):
            key = sex.lower() + '_default'
            target = complex_target(key, entries[key], avm) if key in entries else None
            if target is not None:
                out[sex] = n, name = len(target.get_subrecords('LNAM')), target.editor_id
                tones = set(self.cfg.tones_for(sex)).union(*(self.cfg.tones_for(sex, b)
                                                             for b in self.cfg.breeds if b.weight > 0))
                if max(tones, default=-1) >= n:
                    self.warnings.append(f"{edid}: {name} has {n} tones; a {sex.lower()} child rolled "
                                         f"one past it is rolled again within it")
        return out

    def _load_facial_hair(self, plugins):
        """Playable facial-hair parts per sex, from the race's plugin, that list this race (or its
        crowd race) in their RNAM. Extra parts can't stand alone; a part with no RNAM is for no race."""
        out = {'MALE': [], 'FEMALE': []}
        ours = {self.cfg.editorid, self.cfg.crowd_race_editorid} - {None}
        plugin = plugins.get_plugin(self.cfg.plugin)
        for hdpt in plugin.get_records_by_signature('HDPT'):
            if records.part_type(hdpt) != PART_FACIAL_HAIR:
                continue
            flags = records.part_flags(hdpt)
            if flags & FLAG_EXTRA_PART or not flags & FLAG_PLAYABLE:
                continue
            if not ours & _part_races(hdpt, plugins):
                continue
            for sex in out:
                if flags & sex_flag(sex):
                    out[sex].append(hdpt)
        for parts in out.values():
            parts.sort(key=lambda h: h.editor_id)
        for sex, parts in out.items():
            chance = self.cfg.facial_hair_set(sex)
            if chance and not parts:
                self.problems.append(f"facial_hair_{sex.lower()} (or facial_hair) = {chance}, but no {sex.lower()} "
                                     f"facial-hair part in {self.cfg.plugin} lists this race in its RNAM")
        return out

    def _load_part_colors(self, avm):
        """A facial-hair part takes its colour from the group its NAM2 names, by key."""
        out = {}
        for parts in self.facial_hair.values():
            for hdpt in parts:
                nam2 = hdpt.get_subrecord('NAM2')
                if nam2 is None:
                    continue
                group = avm.get((KIND_SIMPLE, records.text(nam2)))
                out[hdpt.editor_id] = sorted(group_entries(group)) if group is not None else []
        return out

    def _load_face_table(self):
        """FMRI ids per phenotype name, and the region names. Ids are per sex; names carry the sex."""
        ids, regions = {}, []
        seq = list(self.race.subrecords)
        for i, sr in enumerate(seq):
            if sr.signature == 'FMRI' and i + 1 < len(seq) and seq[i + 1].signature == 'FMRU':
                ids[records.text(seq[i + 1])] = struct.unpack('<I', sr.data)[0]
            elif sr.signature == 'MPGN' and records.text(sr) not in regions:
                regions.append(records.text(sr))
        return ids, regions

    def _load_tints(self, avm, data_dir):
        """Each layer's options with the texture stored on the NPC. The bake reads that path literally."""
        out = {}
        for layer in self.cfg.tint_layers:
            group = avm.get((KIND_SIMPLE, layer.slot))
            if group is None:
                self.problems.append(f"no Simple group for tint slot {layer.slot}")
                continue
            entries = group_entries(group)
            options = []
            for name in layer.options:
                if name not in entries or not entries[name][0]:
                    self.problems.append(f"{layer.slot}: no option {name}; "
                                         f"the group has {sorted(entries)[:8]}")
                    continue
                texture = entries[name][0]
                options.append(TintOption(layer.slot, name, texture))
                if not (data_dir / texture.replace('\\', '/')).exists():
                    self.warnings.append(f"{layer.slot} {name}: {texture} is not loose in Data")
            out[layer.slot] = options
        return out

    def _load_scars(self, data_dir: Path) -> Optional[Dict[str, str]]:
        """{scar key, lowercased: its colour texture, relative to Data} from the race's [scars]
        folder, or None when the race has none. A key is a `<key>_color.dds` in the folder, as
        vanilla names its scars; the bake finds the other channels beside it."""
        folder = self.cfg.scars_folder
        if folder is None:
            return None
        where = data_dir / folder.replace('\\', '/')
        if not where.is_dir():
            self.problems.append(f"[scars] folder {folder} isn't in Data")
            return {}
        names = {f.name.lower(): f.name for f in where.iterdir()}
        out = {name[:-len(SCAR_COLOR)]: f'{folder.rstrip(chr(92) + "/")}\\{names[name]}'
               for name in names if name.endswith(SCAR_COLOR)}
        for key in sorted(out):
            lacking = [c for c in ('normal', 'ao', 'rough') if f'{key}_{c}.dds' not in names]
            if lacking:
                self.warnings.append(f"[scars] {key}{SCAR_COLOR} has no {', '.join(lacking)} beside it: "
                                     f"the bake leaves those maps unscarred")
        missing = self.cfg.scars_missing
        if missing is not None and missing.lower() not in out:
            self.problems.append(f"[scars] missing = {missing}: the folder {folder} has no "
                                 f"{missing.lower()}{SCAR_COLOR}")
        return out

    def _load_tint_colors(self, avm):
        """{slot: [NNAM bytes]} for slots with a Modulation group: mask layers, which paint its colours.

        The whole group is the pool unless the layer's colors narrow it. Full-colour slots have no
        such group and keep a zero NNAM.
        """
        out, self.color_names = {}, {}        # color_names: each list's keys, in the same order
        for layer in self.cfg.tint_layers:
            group = avm.get((KIND_MODULATION, layer.slot))
            entries = group_entries(group) if group is not None else {}
            if entries and not layer.colors:
                out[layer.slot] = [color for _, color in entries.values()]
                self.color_names[layer.slot] = list(entries)
                continue
            if not layer.colors:
                continue
            for name in layer.colors:
                if name not in entries:
                    self.problems.append(f"{layer.slot}: no colour {name} in its Modulation group")
            out[layer.slot] = [entries[n][1] for n in layer.colors if n in entries]
            self.color_names[layer.slot] = [n for n in layer.colors if n in entries]
        return out

    def tone_count(self, sex: str, phenotype: Optional[str], child: bool = False) -> Tuple[int, str]:
        """How many skin tones this sex and phenotype have, and the list that holds it to that. A
        child's face (no phenotype) is its child race's list (child_tones) where it has one, else
        the adult's default."""
        face = phenotype or ('female' if sex == 'FEMALE' else 'male') + '_default'
        bounds = [b for b in [self._tone_limits(self.avm).get(sex)] if b]
        if child and sex in self.child_tones:
            bounds.append(self.child_tones[sex])
        else:
            n = self._face_tone_count(self.avm, face)
            if n is not None:
                bounds.append((n, face))
        return min(bounds) if bounds else (0, 'the race')

    def _check_phenotypes(self):
        for breed in self.cfg.breeds:
            for rows in (breed.phenotypes_male, breed.phenotypes_female):
                for name, _ in rows or []:
                    if name not in self.phenotype_ids:
                        self.problems.append(f"breed {breed.name}: phenotype {name} is not on the race; "
                                             f"it has {sorted(self.phenotype_ids)}")

    def _tone_limits(self, avm) -> Dict[str, Tuple[int, str]]:
        """How many skin tones each sex really has, and which list holds it to that. A tone is an
        index into the body and hands lists, which the race repeats per sex, male first."""
        limits = {}
        for at, sex in enumerate(('MALE', 'FEMALE')):
            counts = []
            for sig in ('BSTT', 'HSTT'):
                names = [records.text(sr) for sr in self.race.get_subrecords(sig)]
                if names:
                    name = names[min(at, len(names) - 1)]
                    group = avm.get((KIND_SIMPLE, name))
                    if group is None:
                        self.problems.append(f"{sig} group {name} isn't in the load order")
                    else:
                        counts.append((len(group.get_subrecords('LNAM')), name))
            if counts:
                limits[sex] = min(counts)
        return limits

    def _face_tone_count(self, avm, phenotype) -> Optional[int]:
        """The tones in a phenotype's face list, or None if the race's list doesn't have it."""
        fstt = self.race.get_subrecord('FSTT')
        top = avm.get((KIND_COMPLEX, records.text(fstt))) if fstt is not None else None
        child = group_entries(top).get(phenotype) if top is not None else None
        group = avm.get((KIND_SIMPLE, child[0])) if child and child[0] else None
        return len(group.get_subrecords('LNAM')) if group is not None else None

    def _check_tones(self, avm):
        """A tone past the end of a list has no texture, which shows only on that NPC in game."""
        limits = self._tone_limits(avm)

        def check(sex, tones, who, phenotypes=()):
            limit = limits.get(sex)
            faces = [(n, p) for p in phenotypes
                     for n in [self._face_tone_count(avm, p)] if n is not None]
            bounds = ([limit] if limit else []) + faces
            for tone in tones:
                for count, name in bounds:
                    if tone >= count:
                        self.problems.append(f"{who}: {sex} tone {tone}, but {name} has only {count} "
                                             f"(tones count from 0)")
                        break

        for sex in ('MALE', 'FEMALE'):
            check(sex, self.cfg.tones_for(sex), 'race')
            for breed in self.cfg.breeds:
                rows = breed.phenotypes_female if sex == 'FEMALE' else breed.phenotypes_male
                if breed.weight > 0 and rows:
                    check(sex, self.cfg.tones_for(sex, breed), f"breed {breed.name}", [p for p, _ in rows])

    def _check_morphs(self):
        """Every morph key the config can write must be one the race declares."""
        tables = [('morph_defaults', self.cfg.morph_defaults)]
        for breed in self.cfg.breeds:
            tables += [(f"breed {breed.name}", breed.morphs), (f"breed {breed.name} blend", breed.blend)]
        for where, table in tables:
            for phenotype, regions in table.items():
                for region in regions:
                    key = f'{phenotype}_{region}'
                    if key not in self.morph_keys:
                        self.problems.append(f"{where}: {key} is not a morph group on the race")
        for breed in self.cfg.breeds:
            used = {name for rows in (breed.phenotypes_male, breed.phenotypes_female)
                    for name, _ in rows or []}
            for phenotype in used:
                if not self.cfg.morph_defaults.get(phenotype) and not breed.morphs.get(phenotype):
                    self.problems.append(f"breed {breed.name}: phenotype {phenotype} has no morph ranges")
            for phenotype in set(breed.morphs) - used:
                self.problems.append(f"breed {breed.name}: overrides morphs for {phenotype}, "
                                     f"which it doesn't use")
