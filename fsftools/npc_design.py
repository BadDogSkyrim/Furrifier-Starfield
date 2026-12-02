"""--show: an NPC's planned look as an [npcs.<EditorID>] design, ready to paste into the scheme.

Every part is spelled out, so pasting the block back in reproduces the plan exactly. The idea is
to delete the lines you're happy with and edit the rest.
"""
import json
import re
import struct

from fsftools.config import INTV_PER_UNIT
from fsftools.race_data import PART_FACIAL_HAIR

_BARE = re.compile(r'^[A-Za-z0-9_-]+$')


def _key(name: str) -> str:
    return name if _BARE.match(name) else json.dumps(name)


def _q(value: str) -> str:
    return json.dumps(value)        # a TOML basic string, for the plain names these are


def _own(npc, sig):
    sub = npc.get_subrecord(sig)
    return bytes(sub.data).rstrip(b'\0').decode('utf-8', 'replace') if sub is not None else None


def _part_type(hdpt):
    pnam = hdpt.get_subrecord('PNAM')
    return struct.unpack('<I', bytes(pnam.data[:4]))[0] if pnam is not None and len(pnam.data) >= 4 else None


def show(change, races, child: bool, pinned=False) -> str:
    """The block for one planned NPC (furrify_npc.NpcChange). races: {EditorID: RaceConfig}.
    child: the NPC is a child (its race is a child race; a design names the adult race).
    pinned: [npc_assignments] already names its race, so the race line is left commented out.
    An adult may have no phenotype (a race without breeds): then no phenotype line and no morphs."""
    race = next((e for e, r in races.items() if r.child_race_editorid == change.new_race_edid), None) \
        if child else change.new_race_edid
    name = _key(change.npc_editorid)
    lines = [f'[npcs.{name}]', f'# race = {_q(race)}   (pinned in [npc_assignments])' if pinned
             else f'race = {_q(race)}']
    if change.breed_name:
        lines.append(f'breed = {_q(change.breed_name)}')
    if not child and change.phenotype:
        lines.append(f'phenotype = {_q(change.phenotype)}')
    lines.append(f'skin_tone = {change.new_ston}')
    if not change.kept_hair:
        hair = 'none'
    elif len(change.kept_hair) == 1 and not change.unfitted_hair:
        hair = change.kept_hair[0].editor_id
    else:
        hair = 'keep'               # several parts, or a human hair with no fitted copy
    lines.append(f'hair = {_q(hair)}')
    if not child:
        beard = next((p.editor_id for p in change.head_parts if _part_type(p) == PART_FACIAL_HAIR), 'none')
        lines.append(f'facial_hair = {_q(beard)}')
        if change.facial_hair_color:
            lines.append(f'facial_hair_color = {_q(change.facial_hair_color)}')
    for key, sig, planned in (('hair_color', 'HCOL', change.hair_color), ('eye_color', 'ECOL', change.eye_color)):
        value = planned or _own(change.source, sig)
        if value:
            lines.append(f'{key} = {_q(value)}')

    lines += ['', f'[npcs.{name}.tints]']
    have = {t.slot: t for t in change.tints}
    cfg = races[race]
    for layer in cfg.tint_layers:
        t = have.get(layer.slot)
        if t is None:
            lines.append(f'{layer.slot} = "none"')
            continue
        parts = [f'option = {_q(t.option)}', f'intensity = {t.intensity / INTV_PER_UNIT!r}']   # n/64: exact
        if t.color_name:
            parts.append(f'color = {_q(t.color_name)}')
        lines.append(f'{layer.slot} = {{ {", ".join(parts)} }}')

    if not child and change.phenotype:
        lines += ['', f'[npcs.{name}.morphs]']
        prefix = change.phenotype + '_'
        for region in change.face_regions:
            lines.append(f'{region} = {change.morph_groups.get(prefix + region, 0.0)!r}')
        for key in sorted(k for k in change.morph_groups if not k.startswith(prefix)):
            lines.append(f'{key} = {change.morph_groups[key]!r}')
    return '\n'.join(lines) + '\n'
