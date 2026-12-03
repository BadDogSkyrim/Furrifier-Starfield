"""The plugin a tool writes: its records, its master list and how it writes FormIDs, in one object.

Starfield numbers masters by kind (fsftools.formids), and a plugin's own records as the next master
of its own kind. So the master list and every FormID written through it have to agree:

- A master is added through `add_master`, which records its kind from the load order at once.
- `own` writes a reference to one of the plugin's own records, and from then on a master of the
  plugin's own kind (a small master, for a small plugin) would move them. An OutputPlugin that knows
  which subrecords hold its own references (`own_refs`) rewrites them when that happens; one that
  doesn't refuses the master.
- `tentative()` takes back the masters a refused record added: the output mustn't master a plugin
  nothing in it uses.
- `save` writes the plugin whole or not at all, with Starfield's light flag.

FSFNPC.esm (plugin_writer, race_pieces, crowd_builder) and FSFHair.esm (hair_stage) are written
through it.
"""
import struct
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, List, Optional

from fsftools import formids

LIGHT_FIRST = 0x800
LIGHT_LAST = 0xFFF              # a light plugin's own object IDs


class OutputPlugin:
    def __init__(self, plugin, plugins, own_refs: Optional[Iterable[str]] = None):
        """Wrap an esplib Plugin. `plugins`: the PluginSet the masters' kinds come from (None: the
        kinds must already be set on the plugin). `own_refs`: the 4-byte subrecords that can hold a
        reference to the plugin's own records, if they may move."""
        self.plugin = plugin
        self.plugins = plugins
        self.own_refs = tuple(own_refs) if own_refs is not None else None
        plugin.header.masters = list(plugin.header.masters)
        for name in self.masters:
            plugin.set_master_kind(name, self._kind(name))
        self._own_written = any(True for _ in formids.own_records(plugin))

    @classmethod
    def new(cls, path, plugins, masters: List[str], author: str, light: bool = True, own_refs=None):
        from esplib import Plugin
        p = Plugin()
        p.file_path = Path(path) if path is not None else None
        p.header.version = 0.96                     # Starfield
        p.header.masters = list(masters)
        p.header.master_sizes = [0] * len(masters)
        p.header.is_esl = light
        p.header.is_esm = True
        p.header.author = author
        p.header.next_object_id = LIGHT_FIRST
        return cls(p, plugins, own_refs)

    @classmethod
    def open(cls, path, plugins, author: str, own_refs, light: bool = True):
        """The plugin at `path` if there is one, its own records written afresh (a plugin written
        before 2026-11-30 numbered them after its full masters, which xEdit calls a HITME); else a
        new one mastering Starfield.esm."""
        from esplib import Plugin
        path = Path(path)
        if not path.exists():
            return cls.new(path, plugins, ['Starfield.esm'], author, light, own_refs)
        out = cls(Plugin.load(str(path)), plugins, own_refs)
        out._rewrite_own(lambda: None)
        return out

    # -- masters

    @property
    def masters(self) -> List[str]:
        return self.plugin.header.masters

    def _kind(self, name: str) -> str:
        if self.plugins is None:
            return self.plugin.master_kind(name)
        return formids.master_kind(name, self.plugins)

    def index(self, name: str) -> Optional[int]:
        lowered = [m.lower() for m in self.masters]
        return lowered.index(name.lower()) if name.lower() in lowered else None

    def add_master(self, name: str) -> int:
        """The master's position, appending it if it isn't one yet."""
        at = self.index(name)
        if at is not None:
            return at
        kind = self._kind(name)

        def append():
            self.masters.append(name)
            self.plugin.set_master_kind(name, kind)

        if self._own_written and kind == self.plugin.own_kind():
            if self.own_refs is None:
                raise RuntimeError(f"{name}: a {kind} master added after this plugin's own references "
                                   f"were written would move them")
            self._rewrite_own(append)
        else:
            append()
        return len(self.masters) - 1

    @contextmanager
    def tentative(self):
        """Masters added inside are taken back if it raises ValueError: a refused record."""
        before = len(self.masters)
        try:
            yield
        except ValueError:
            dropped = self.masters[before:]
            if self._own_written and any(self._kind(m) == self.plugin.own_kind() for m in dropped):
                raise RuntimeError(f"can't take back {dropped}: own references were written with them")
            del self.masters[before:]
            raise

    # -- FormIDs

    def at(self, index: int, obj: int) -> int:
        """A reference to object `obj` of the master at position `index`."""
        from esplib.exceptions import PluginError
        try:
            return self.plugin.encode_form_id(index, obj)
        except PluginError as e:
            raise ValueError(str(e)) from None

    def ref(self, name: str, obj: int) -> int:
        """A reference to object `obj` of master `name`, which must be one."""
        at = self.index(name)
        if at is None:
            raise ValueError(f"{name} is not a master of the output")
        return self.at(at, obj)

    def ref_to(self, rec) -> int:
        """rec's FormID as this plugin writes it. Its home file must be a master."""
        home, obj = formids.decode(int(rec.form_id.value), rec.plugin)
        if self.index(home) is None:
            raise ValueError(f"{rec.editor_id} lives in {home}, which is not a master of the output")
        return self.at(self.index(home), obj)

    def own(self, obj: int) -> int:
        """A reference to this plugin's own object `obj`, by the masters as they are now."""
        from esplib.exceptions import PluginError
        try:
            value = self.plugin.encode_form_id(None, obj)
        except PluginError as e:
            raise ValueError(str(e)) from None
        self._own_written = True
        return value

    def own_ref(self, rec) -> int:
        """A reference to one of this plugin's records. esplib stamps a new record's own FormID only
        at save, so a reference written before then comes from here."""
        return self.own(int(rec.form_id.value) & 0xFFFFFF)

    def _own_object(self, value: int):
        """The object ID if `value` names one of this plugin's own records, read by the masters as
        they are now; else None."""
        from esplib.exceptions import PluginError
        if value == 0:
            return None
        try:
            master, obj = self.plugin.decode_form_id(value)
        except PluginError:
            return None
        return obj if master is None else None

    def _rewrite_own(self, change):
        """Run `change` (to the masters), then write the own records' FormIDs, and the references
        to them in `own_refs` subrecords, afresh. Their object IDs, which name them in the game,
        stay. Own object IDs that don't fit the plugin's kind are left for light_next_id."""
        from esplib.exceptions import PluginError
        from esplib.utils import FormID
        recs = [(rec, self._own_object(int(rec.form_id.value))) for rec in self.plugin]
        refs = [(sr, self._own_object(struct.unpack('<I', sr.data)[0])) for rec, _ in recs
                for sr in rec.subrecords if sr.signature in (self.own_refs or ()) and len(sr.data) == 4]
        change()

        def rewritten(obj):
            if obj is None:
                return None
            try:
                return self.plugin.encode_form_id(None, obj)
            except PluginError:
                return None

        for rec, obj in recs:
            new = rewritten(obj)
            if new is not None and new != int(rec.form_id.value):
                rec.form_id = FormID(new)
        for sr, obj in refs:
            new = rewritten(obj)
            if new is not None:
                sr.data = struct.pack('<I', new)

    def light_next_id(self):
        """(the next object ID for new own records, how many were renumbered), for a light plugin:
        own object IDs run LIGHT_FIRST-LAST. Overrides keep their masters' IDs (vanilla's chargen
        lists are 3D9AF/3D9B0), and counting them numbered new records 3D9B1 and up, which the game
        and the CK read as other records. Own records out of range are renumbered into it, and the
        `own_refs` references to them follow."""
        from esplib.utils import FormID
        mine = formids.own_records(self.plugin)
        ok = {formids.object_id(int(r.form_id.value), self.plugin) for r in mine}
        ok = {v for v in ok if LIGHT_FIRST <= v <= LIGHT_LAST}
        stored = self.plugin.header.next_object_id or 0
        next_id = max([LIGHT_FIRST] + [v + 1 for v in ok] + ([stored] if stored <= LIGHT_LAST + 1 else []))
        moved = {}
        for r in sorted(mine, key=lambda r: int(r.form_id.value)):
            value = int(r.form_id.value)
            if formids.object_id(value, self.plugin) in ok:
                continue
            moved[value] = self.own(next_id)
            r.form_id = FormID(moved[value])
            next_id += 1
        if moved:
            for r in self.plugin:
                for sr in r.subrecords:
                    if sr.signature in (self.own_refs or ()) and len(sr.data) == 4:
                        ref = struct.unpack('<I', sr.data)[0]
                        if ref in moved:
                            sr.data = struct.pack('<I', moved[ref])
        return next_id, len(moved)

    # -- records

    def add_record(self, rec):
        self.plugin.add_record(rec)

    def remove_record(self, rec):
        self.plugin.remove_record(rec)

    def __iter__(self):
        return iter(self.plugin)

    def own_kind(self) -> str:
        return self.plugin.own_kind()

    # -- saving

    def save(self, path=None):
        """Write the plugin, whole or not at all: a stopped run leaves the last one, never half."""
        from fsftools import safe_write
        path = Path(path) if path is not None else Path(self.plugin.file_path)
        p = self.plugin
        p.header.master_sizes = [0] * len(self.masters)
        if p.own_kind() == 'small':
            last = p.header.next_object_id or LIGHT_FIRST
            wide = [r.editor_id for r in formids.own_records(p) if r.form_id.file_index != 0xFF
                    and not LIGHT_FIRST <= formids.object_id(int(r.form_id.value), p) <= LIGHT_LAST]
            if wide or last > LIGHT_LAST + 1:
                raise ValueError(f'{path.name} is a light plugin, its own FormIDs '
                                 f'{LIGHT_FIRST:03X}-{LIGHT_LAST:03X}: out of room, or out of range '
                                 f'({wide[:5]})')
        path.parent.mkdir(parents=True, exist_ok=True)
        with safe_write.replacing(path) as scratch:
            p.save(str(scratch))
            if p.own_kind() == 'small':
                patch_sf_light_flag(scratch)


def patch_sf_light_flag(path: Path):
    """Post-save: replace esplib's FO4 light flag (0x200) with Starfield's: master (0x01) and
    small (0x100)."""
    with open(path, 'r+b') as f:
        head = f.read(12)
        flags = struct.unpack_from('<I', head, 8)[0]
        f.seek(8)
        f.write(struct.pack('<I', (flags & ~0x200) | 0x101))
