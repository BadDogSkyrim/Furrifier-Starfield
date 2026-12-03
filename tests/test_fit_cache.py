"""FitCache: a fit is current only with all its files; a rerun deletes what no fit uses any more,
and only files it wrote."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.fit_cache import FitCache  # noqa: E402

MANIFEST = Path('FSFTools') / 'hair_fit' / 'Test.json'
NIF = 'Meshes\\Actors\\Hair\\Bob.nif'
MESH = 'Geometries\\abc\\def.mesh'
MORPH = 'Meshes\\Morphs\\Bob\\morph.dat'


@pytest.fixture
def out(tmp_path, monkeypatch):
    """An output folder; a 'nif' names the meshes listed in its text."""
    monkeypatch.setattr(FitCache, '_meshes', lambda self, rel: (self.out_dir / rel.replace('\\', '/'))
                        .read_text().split())
    return tmp_path


def put(out, *rels, text=''):
    for rel in rels:
        p = out / rel.replace('\\', '/')
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def fitted(out):
    """Bob, fitted from digest d1, as a run writes it."""
    put(out, NIF, text=MESH)
    put(out, MESH, MORPH)
    cache = FitCache(out, MANIFEST)
    cache.wrote('Bob', 'd1', [NIF, MESH, MORPH])
    cache.save()


def test_a_fit_is_current_with_its_digest_and_files(out):
    fitted(out)
    assert FitCache(out, MANIFEST).is_current('Bob', 'd1', [NIF], [MORPH])
    assert not FitCache(out, MANIFEST).is_current('Bob', 'd2', [NIF]), 'another digest'
    assert not FitCache(out, MANIFEST).is_current('Ann', 'd1', [NIF]), 'never fitted'


def test_a_missing_mesh_makes_it_stale(out):
    """The nif alone used to count: a deleted mesh loaded invisible."""
    fitted(out)
    (out / MESH.replace('\\', '/')).unlink()
    assert not FitCache(out, MANIFEST).is_current('Bob', 'd1', [NIF])


def test_a_refit_deletes_the_mesh_it_replaced(out):
    fitted(out)
    new_mesh = 'Geometries\\abc\\new.mesh'
    put(out, new_mesh)
    put(out, NIF, text=new_mesh)
    cache = FitCache(out, MANIFEST)
    cache.wrote('Bob', 'd2', [NIF, new_mesh, MORPH])
    assert cache.save() == 1
    assert not (out / MESH.replace('\\', '/')).exists() and (out / new_mesh.replace('\\', '/')).exists()


def test_a_fit_no_longer_made_loses_its_files(out):
    fitted(out)
    put(out, 'Meshes\\Mine.nif')                 # not the cache's: never touched
    cache = FitCache(out, MANIFEST)
    assert cache.save() == 3
    assert not (out / 'Meshes/Actors/Hair/Bob.nif').exists()
    assert (out / 'Meshes/Mine.nif').exists()
    assert json.loads((out / MANIFEST).read_text()) == {}


def test_a_file_another_manifest_names_is_kept(out):
    fitted(out)
    other = FitCache(out, MANIFEST.with_name('Other.json'))
    other.wrote('Shared', 'x', [MESH])
    other.save()
    assert FitCache(out, MANIFEST).save() == 2
    assert (out / MESH.replace('\\', '/')).exists()


def test_an_old_manifest_still_counts_and_learns_its_files(out):
    """Manifests from before 2026-12-03 hold only the digest: no refit for them, and the files are
    recorded from then on."""
    put(out, NIF, text=MESH)
    put(out, MESH, MORPH)
    (out / MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    (out / MANIFEST).write_text(json.dumps({'Bob': 'd1', 'Gone': 'd9'}))
    cache = FitCache(out, MANIFEST)
    assert cache.is_current('Bob', 'd1', [NIF], [MORPH, 'Meshes\\NoKey\\morph.dat'])
    assert cache.save() == 0, 'an old entry names no files to delete'
    saved = json.loads((out / MANIFEST).read_text())
    assert saved == {'Bob': {'digest': 'd1', 'files': sorted([NIF, MESH, MORPH])}}
