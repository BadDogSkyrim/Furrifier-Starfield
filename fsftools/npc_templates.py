"""NPCs that take their look from a template.

With Traits among its ACBS template flags, an NPC's race, sex and face come from its template, and
the ones in its own record are a placeholder the game ignores. The template is usually a leveled
list of faces: the 14 hireable specialists share one woman's placeholder, and the game gives each
one of a list's 32 men and women. Writing such an NPC a look of its own would cost it that variety,
so it's left alone as long as everyone its template leads to is furrified.
"""
import struct
from typing import Dict, Iterable, List, Optional, Set

from esplib.utils import FormID

TRAITS = 0x0001             # ACBS template flags, the u16 at offset 14; TPTA's slots have the same order
HUMANS = ('HumanRace', 'ChildRace')
CROWD = 'HumanCrowdRace'


def uses_template(npc) -> bool:
    """Whether the NPC's Traits come from a template."""
    acbs = npc.get_subrecord('ACBS')
    return (acbs is not None and len(acbs.data) >= 16
            and bool(struct.unpack_from('<H', bytes(acbs.data), 14)[0] & TRAITS))


def _template_id(npc) -> int:
    """The Traits slot of TPTA, else the default template (TPLT); 0 if neither names one."""
    for sig in ('TPTA', 'TPLT'):
        sub = npc.get_subrecord(sig)
        if sub is not None and len(sub.data) >= 4:
            value = struct.unpack_from('<I', bytes(sub.data), 0)[0]
            if value:
                return value
    return 0


def look_sources(npc, plugins, own_look: Set[str] = frozenset()) -> Optional[List]:
    """The NPCs whose look `npc` can have: itself if it has its own, else everyone its template
    leads to, through leveled lists and templates of templates. `own_look`: EditorIDs that have
    their own whatever their record says. None if any branch can't be followed: a missing record,
    an empty list, a loop, or something other than an NPC or a list."""
    found, done = {}, set()

    def follow(rec, path) -> bool:
        if rec is None or id(rec) in path:
            return False
        if id(rec) in done:
            return True
        path = path | {id(rec)}
        if rec.signature == 'LVLN':
            ids = [struct.unpack_from('<I', bytes(s.data), 4)[0] for s in rec.get_subrecords('LVLO')]
        elif rec.signature != 'NPC_':
            return False
        elif rec.editor_id in own_look or not uses_template(rec):
            found[id(rec)] = rec
            return True
        else:
            ids = [_template_id(rec)]
        ok = bool(ids) and all(i and follow(plugins.resolve_form_id(FormID(i), rec.plugin), path) for i in ids)
        if ok:
            done.add(id(rec))
        return ok

    return list(found.values()) if follow(npc, frozenset()) else None


def template_users(planned: Iterable, plugins, own_look: Set[str], stay_human: Set[str], crowds: bool,
                   groups: Optional[Dict[str, str]] = None) -> Set[str]:
    """The EditorIDs among `planned` (the NPC records this run would furrify) to leave to their
    templates: everyone each leads to is furrified by this run, isn't human to begin with, or is
    meant to be human. own_look: the NPCs with a look of their own whatever their template, from a
    design, say. stay_human: those the odds left human. crowds: whether the run furrifies crowds. groups: the family or person
    an NPC belongs to; its race goes with theirs, so a template outside the group isn't used (a Coe
    whose template is any young woman's face)."""
    planned = list(planned)
    names = {npc.editor_id for npc in planned}
    groups = groups or {}

    def settled(npc):
        if npc.editor_id in names or npc.editor_id in stay_human:
            return True
        race = plugins.resolve_reference(npc, 'RNAM')
        if race is None:
            return False
        return crowds if race.editor_id == CROWD else race.editor_id not in HUMANS

    out = set()
    for npc in planned:
        if npc.editor_id in own_look or not uses_template(npc):
            continue
        sources = look_sources(npc, plugins, own_look)
        group = groups.get(npc.editor_id)
        if group is not None and any(groups.get(s.editor_id) != group for s in sources or ()):
            continue
        if sources and all(settled(s) for s in sources):
            out.add(npc.editor_id)
    return out
