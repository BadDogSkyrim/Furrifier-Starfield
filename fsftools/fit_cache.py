"""What a fitting stage wrote last time, so a rerun refits only what changed and cleans up after
itself. Shared by the hair stage (FSFHair.json) and the crowd hair (crowd.json).

The manifest maps each fit (a hair's EditorID, a crowd nif's path) to the digest of everything it
was fitted from and the files it wrote, relative to the output folder:

    {"FSFFox_Hair_Bob": {"digest": "...", "files": ["Meshes\\...\\Bob.nif", "Geometries\\....mesh"]}}

A fit is current when its digest matches and its files are all there: the nif, every mesh the nif
names, and the files the stage says it must have. A rerun that refits, or no longer fits, something
deletes the files the manifest says it wrote and nothing now uses. Files it didn't write are never
touched.

Manifests written before 2026-12-03 hold only the digest: a fit from one counts as current by the
files the stage expects and the meshes its nif names, and is recorded with them from then on.
"""
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from fsftools import hair_fit


def _rel(path) -> str:
    return str(Path(path)).replace('/', '\\')


class FitCache:
    def __init__(self, out_dir, manifest: Path):
        """`manifest`: its path relative to `out_dir`."""
        self.out_dir = Path(out_dir)
        self.path = self.out_dir / manifest
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raw = {}
        self.old: Dict[str, dict] = {k: v if isinstance(v, dict) else {'digest': v, 'files': None}
                                     for k, v in raw.items()}
        self.fresh: Dict[str, dict] = {}

    def digest(self, key: str) -> Optional[str]:
        """The digest the last run fitted `key` from."""
        return (self.old.get(key) or {}).get('digest')

    def _there(self, rel) -> bool:
        return (self.out_dir / Path(str(rel).replace('\\', '/'))).is_file()

    def _meshes(self, nif_rel) -> List[str]:
        """The meshes a fitted nif names, as output-relative paths."""
        data = (self.out_dir / Path(str(nif_rel).replace('\\', '/'))).read_bytes()
        return [_rel(Path('Geometries') / (name.replace('\\', '/') + '.mesh'))
                for name in hair_fit.nif_mesh_names(data)]

    def is_current(self, key: str, digest: str, required: Iterable, optional: Iterable = ()) -> bool:
        """Was `key` fitted from `digest`, and are its files all there: `required`, and the meshes
        each required nif names? `optional` (morphs a fit may leave out) are recorded if present.
        A current fit is kept in the manifest."""
        if self.digest(key) != digest:
            return False
        required = [_rel(r) for r in required]
        if not all(self._there(r) for r in required):
            return False
        files = list(required)
        for nif in [r for r in required if r.lower().endswith('.nif')]:
            try:
                meshes = self._meshes(nif)
            except (OSError, ValueError):
                return False
            if not all(self._there(m) for m in meshes):
                return False
            files += meshes
        files += [_rel(o) for o in optional if self._there(o)]
        self.fresh[key] = {'digest': digest, 'files': sorted(dict.fromkeys(files))}
        return True

    def wrote(self, key: str, digest: str, files: Iterable):
        """`key` was fitted from `digest` into `files` (output-relative)."""
        self.fresh[key] = {'digest': digest, 'files': sorted(dict.fromkeys(_rel(f) for f in files))}

    def keep(self, key: str):
        """Carry `key` over as it was, files and all (a fit this run didn't look at)."""
        if key in self.old:
            self.fresh[key] = self.old[key]

    def hold(self, key: str):
        """Keep `key`'s files but not its fit: someone else owns them now (a hand-made hair edited
        in place), so they're never deleted, and if `key` is fitted again it's refitted."""
        if key in self.old:
            self.fresh[key] = {'digest': None, 'files': self.old[key]['files']}

    def _siblings(self) -> set:
        """Files the other manifests beside this one name. Meshes are named for their content
        (hair_fit.mesh_name), so two stages could write the same one."""
        out = set()
        for other in self.path.parent.glob('*.json'):
            if other.resolve() == self.path.resolve():
                continue
            try:
                raw = json.loads(other.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            out |= {f.lower() for v in raw.values() if isinstance(v, dict) for f in v.get('files') or ()}
        return out

    def orphans(self) -> List[str]:
        """Files the last run wrote that no fit, here or in a manifest beside this one, now has."""
        now = {f.lower() for e in self.fresh.values() for f in e['files'] or ()} | self._siblings()
        return sorted({f for e in self.old.values() for f in e['files'] or () if f.lower() not in now})

    def save(self) -> int:
        """Delete the orphans and write the manifest. Returns how many files were deleted."""
        removed = 0
        for rel in self.orphans():
            path = self.out_dir / Path(rel.replace('\\', '/'))
            if path.is_file():
                path.unlink()
                removed += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(dict(sorted(self.fresh.items())), f, indent=1)
        return removed
