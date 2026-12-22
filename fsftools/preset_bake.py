"""Bake the FaceGen of a race's chargen NPCs -- its presets and the player records -- as they stand.

The Creation Kit's own bake of these can be wrong (a female hyena preset came out with a human
shade over the head, gone the moment anything in chargen changed), so they are baked here with the
furrifier's pipeline instead: facegen.bake_* on change_from_npc.

Which NPCs, for a race whose player plugin is P (the race config's tint_plugin):
  - the race's presets (RACE RPRM / RPRF) and P's CharGenPresets list (FLST 0003F551);
  - Player, and P's other vanilla chargen records (EditorID Chargen*: ChargenFemalePlayer, the
    _Swap twins).
Each is read from the load order P + its masters, so an NPC P overrides is baked as P has it.

Where each bake goes: the FaceGen files are named for the plugin that DEFINES the NPC (the game
looks there), but they belong with the plugin that holds the winning record -- P for what P
overrides, the race's own plugin otherwise -- so a player plugin ships its own faces.
"""
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from esplib import Plugin

from fsftools import facegen, game_files
from fsftools.furrify_npc import change_from_npc
from fsftools.load_order import load_plugins, order_for_plugin
from fsftools.race_data import RaceAppearance, avm_index, race_avm, tint_plugin_path

CHARGEN_PRESETS = 0x0003F551          # FLST CharGenPresets, the gallery
PLAYER_EDID = 'Player'
CHARGEN_PREFIX = 'chargen'
FACEGEN_DIRS = (Path('Textures/Actors/Character/FaceCustomization'),
                Path('Meshes/Actors/Character/FaceGenData/FaceGeom'))


@dataclass
class Chargen:
    """One NPC to bake: its winning record and the plugin that holds it."""
    npc: object
    holder: str                       # file name of the plugin with the winning record


@dataclass
class RaceBake:
    race: str
    player_plugin: str
    baked: Dict[str, List[str]] = field(default_factory=dict)     # holder plugin -> EditorIDs
    skipped: List[str] = field(default_factory=list)              # 'EditorID: why'


def chargen_npcs(race, player: Plugin, plugins) -> List[Chargen]:
    """The race's chargen NPCs, once each, in the order found (see the module docstring)."""
    found, seen = [], set()

    def add(npc):
        if npc is None or npc.signature != 'NPC_' or npc.editor_id in seen:
            return
        seen.add(npc.editor_id)
        found.append(Chargen(npc, npc.plugin.file_path.name))

    for sig in ('RPRM', 'RPRF'):
        for s in race.get_subrecords(sig):
            add(plugins.resolve_form_id(s.get_form_id(0), race.plugin))
    presets = next((r for r in player.records if r.signature == 'FLST'
                    and int(r.form_id.value) & 0xFFFFFF == CHARGEN_PRESETS), None)
    if presets is not None:
        for s in presets.get_subrecords('LNAM'):
            add(plugins.resolve_form_id(s.get_form_id(0), player))
    add(plugins.get_record_by_edid('NPC_', PLAYER_EDID))
    for r in player.records:
        if r.signature == 'NPC_' and (r.editor_id or '').lower().startswith(CHARGEN_PREFIX):
            add(plugins.get_record_by_edid('NPC_', r.editor_id))
    return found


def why_not(npc) -> Optional[str]:
    """Why an NPC can't be baked from its record alone, or None."""
    if not npc.get_subrecords('PNAM'):
        return 'no head parts'
    return None


def missing_tints(change, data_dir: Path) -> List[str]:
    """The NPC's tint textures that aren't there. Checked before baking: the textures are read last,
    after the head's nif and meshes are written, so a failure then would leave half a bake."""
    return [t.texture for t in change.tints
            if not facegen.find_asset(Path(t.texture.replace('\\', '/')), data_dir, None).exists()]


def bake_race(cfg, data_dir: Path, out_dir: Path, log=print) -> RaceBake:
    """Bake one race's chargen NPCs under out_dir/<holder plugin stem>/, laid out like Data."""
    player_path = tint_plugin_path(cfg.tint_plugin, data_dir)
    order = order_for_plugin(data_dir, str(player_path))
    plugins = load_plugins(data_dir, order, fallback_dir=player_path.parent)
    game_files.use(data_dir, order)
    tint = Plugin.load(str(player_path), only_signatures={'AVMD'})
    appearance = RaceAppearance(cfg, plugins, race_avm(avm_index(plugins, order), tint), data_dir)
    player = next(p for p in plugins if p.file_path.name.lower() == player_path.name.lower())
    result = RaceBake(cfg.editorid, player_path.name)
    by_holder: Dict[str, List] = {}
    for c in chargen_npcs(appearance.race, player, plugins):
        reason = why_not(c.npc)
        if reason is None and c.npc.get_subrecord('RNAM') is not None:
            change = change_from_npc(c.npc, plugins)
            lost = missing_tints(change, data_dir)
            if change.new_race_edid != cfg.editorid:
                reason = f'race is {change.new_race_edid}'
            elif lost:
                reason = f'tint texture not found: {", ".join(lost)}'
            else:
                by_holder.setdefault(c.holder, []).append(change)
                continue
        result.skipped.append(f'{c.npc.editor_id}: {reason or "no race"}')
    for holder, changes in by_holder.items():
        with tempfile.TemporaryDirectory() as td:
            ctx = facegen.FaceGenContext(Path(data_dir), out_dir / Path(holder).stem, plugins, Path(td))
            for change in changes:
                try:
                    plan = facegen.plan_npc_face(change, appearance, ctx)
                    if plan is None:
                        result.skipped.append(f'{change.npc_editorid}: {"; ".join(ctx.problems) or "not planned"}')
                        continue
                    facegen.bake_textures(plan, facegen.bake_geometry(plan, ctx), ctx)
                except (OSError, ValueError) as e:
                    result.skipped.append(f'{change.npc_editorid}: {e}')
                    continue
                result.baked.setdefault(holder, []).append(change.npc_editorid)
            ctx.flush_normals()
    return result


# --- installing into mod folders -----------------------------------------------------------------

def find_ci(root: Path, rel: Path) -> Optional[Path]:
    """root/rel as it exists on disk, matched case-insensitively; None if it doesn't."""
    cur = root
    for part in rel.parts:
        if not cur.is_dir():
            return None
        cur = next((c for c in cur.iterdir() if c.name.lower() == part.lower()), None)
        if cur is None:
            return None
    return cur


def mod_holding(mods: Path, plugin: str) -> Optional[Path]:
    """The mod folder under `mods` with `plugin` at its top. When several have it (an installed
    release kit beside the working mod), the one named after the plugin."""
    hits = [d for d in mods.iterdir() if d.is_dir() and find_ci(d, Path(plugin)) is not None]
    named = [d for d in hits if d.name.lower() == Path(plugin).stem.lower()]
    if len(hits) > 1 and len(named) == 1:
        return named[0]
    if len(hits) > 1:
        raise ValueError(f"{plugin} is in more than one mod: {', '.join(h.name for h in hits)}")
    return hits[0] if hits else None


def facegen_files(root: Path):
    """(plugin folder, object ID) -> [files] of the FaceGen under a Data-like root."""
    out = {}
    for sub in FACEGEN_DIRS:
        top = find_ci(root, sub)
        if top is None:
            continue
        for folder in top.iterdir():
            if folder.is_dir():
                for f in folder.iterdir():
                    if f.is_file():
                        out.setdefault((folder.name.lower(), f.name.split('_')[0].split('.')[0].upper()),
                                       []).append(f)
    return out


def install(out_dir: Path, mods: Path, backup: Path, log=print) -> Dict[str, int]:
    """Copy each holder's bake (out_dir/<plugin stem>) into the mod folder holding that plugin.

    A file already there is backed up and rewritten in place, so a mod manager's hardlink into
    Data carries the new bytes; a .mesh already there is kept (its name is its content's hash).
    Another mod's FaceGen for the same NPC -- an old bake that would conflict -- is moved to the
    backup folder. Returns counts."""
    counts = {'new': 0, 'replaced': 0, 'meshes kept': 0, 'set aside': 0}
    homes = {}
    for baked in sorted(p for p in out_dir.iterdir() if p.is_dir()):
        mod = mod_holding(mods, baked.name + '.esm') or mod_holding(mods, baked.name + '.esp')
        if mod is None:
            raise ValueError(f'no mod folder under {mods} holds {baked.name}')
        homes[mod] = baked
    for mod, baked in homes.items():
        for f in sorted(baked.rglob('*')):
            if not f.is_file():
                continue
            rel = f.relative_to(baked)
            there = find_ci(mod, rel)
            if there is not None and rel.parts[0].lower() == 'geometries':
                counts['meshes kept'] += 1
            elif there is not None:
                dest = backup / mod.name / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(there, dest)
                with open(there, 'wb') as w:
                    w.write(f.read_bytes())
                counts['replaced'] += 1
            else:
                (mod / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, mod / rel)
                counts['new'] += 1
    ours = {key for baked in homes.values() for key in facegen_files(baked)}
    for other in sorted(d for d in mods.iterdir() if d.is_dir() and d not in homes):
        for key, files in facegen_files(other).items():
            if key not in ours:
                continue
            for f in files:
                dest = backup / other.name / f.relative_to(other)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), dest)
                counts['set aside'] += 1
                log(f'  set aside {other.name}\\{f.relative_to(other)}')
    return counts


def default_backup(out_dir: Path) -> Path:
    return out_dir.parent / f'{out_dir.name}_replaced_{time.strftime("%Y%m%d_%H%M%S")}'
