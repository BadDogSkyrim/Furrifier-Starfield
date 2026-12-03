"""The tests' crowd manifests and the files they name, cut down from the FSF mod's current bake.

    python tests/make_crowd_fixture.py [--dry-run]

For each race and sex, reads the mod's manifest (sf_tintbake's CrowdHead_<race>_<sex>.variants.json)
and keeps a few variants: for every head, up to TONES_PER_HEAD of its tones, and each beard the bake
used at least once. The tail list keeps the kept tones. The result goes to
tests/fixtures/crowd/<race>/, and the files it names (each variant's nifs for every body type, its
beard nifs, the tails, and the .mesh files those nifs name) are copied from the mod's staging folder
into the snapshot (tests/fixtures/fsf), listed in tests/fixtures/crowd/FILES.txt.

Rerun it when the tests should follow a new crowd bake; a bake alone changes nothing the tests read.
"""
import argparse
import datetime
import filecmp
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

STAGING = r'C:\Modding\Starfield\Mods\FSF'
LIVE_CROWD = os.path.join(STAGING, 'FSFTools', 'crowd')
FIXTURE_CROWD = os.path.join(HERE, 'fixtures', 'crowd')
SNAPSHOT = os.path.join(HERE, 'fixtures', 'fsf')
FILES = os.path.join(FIXTURE_CROWD, 'FILES.txt')         # what this script put in the snapshot
RACES = ('fox', 'hyena')
SEXES = ('male', 'female')
TONES_PER_HEAD = 3


def cut(doc):
    """The manifest with a few variants: per head, its first variant of up to TONES_PER_HEAD tones;
    then any beard not yet kept, once. Variants keep their manifest order."""
    kept, tones, beards = [], {}, set()
    for v in doc['variants']:
        head = tones.setdefault(v['head'], set())
        if v['tone'] not in head and len(head) < TONES_PER_HEAD:
            head.add(v['tone'])
            kept.append(v)
            beards.add(v.get('beard'))
    for v in doc['variants']:
        if v.get('beard') not in beards:
            beards.add(v.get('beard'))
            kept.append(v)
    kept.sort(key=doc['variants'].index)
    out = dict(doc, variants=kept)
    tail = doc.get('tail')
    if tail:
        used = {str(v['tone']) for v in kept}
        out['tail'] = dict(tail, nifs={t: n for t, n in tail['nifs'].items() if t in used})
    return out


def nifs(doc):
    """Every nif (relative to Meshes) a manifest names."""
    out = set()
    for v in doc['variants']:
        out.update(v.get('nifs', {}).values())
        out.update(v.get('beard_nifs', {}).values())
        if v.get('nif'):
            out.add(v['nif'])
    if doc.get('tail'):
        out.update(doc['tail']['nifs'].values())
    return sorted(out)


def read_nifs(doc):
    """The nifs whose geometry the tools read: each variant's and beard's average body, and the
    tails. Thin and overweight nifs are only checked for, never opened."""
    out = set()
    for v in doc['variants']:
        out.update(n for body, n in v.get('nifs', {}).items() if body == 'average')
        out.update(n for body, n in v.get('beard_nifs', {}).items() if body == 'average')
    if doc.get('tail'):
        out.update(doc['tail']['nifs'].values())
    return out


def files_for(doc):
    """(Data-relative paths to copy, paths missing from staging): every nif the manifest names, and
    the LOD0 mesh of each one the tools read (read_nifs). The meshes are most of the size: about
    1.5 MB a head, against a few KB a nif."""
    from fsftools.game_paths import mesh_rel
    from fsftools.hair_fit import nif_mesh_names
    found, missing = set(), []
    read = read_nifs(doc)
    for nif in nifs(doc):
        rel = os.path.normpath(os.path.join('Meshes', nif))
        src = os.path.join(STAGING, rel)
        if not os.path.exists(src):
            missing.append(rel)
            continue
        found.add(rel)
        if nif not in read:
            continue
        with open(src, 'rb') as f:
            mesh = os.path.normpath(mesh_rel(nif_mesh_names(f.read())[0]))
        (found.add(mesh) if os.path.exists(os.path.join(STAGING, mesh)) else missing.append(mesh))
    return sorted(found), missing


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(argv)
    copy, missing, written = set(), [], []
    for race in RACES:
        for sex in SEXES:
            name = f'CrowdHead_{race}_{sex}.variants.json'
            with open(os.path.join(LIVE_CROWD, race, name), encoding='utf-8') as f:
                doc = cut(json.load(f))
            found, lost = files_for(doc)
            copy.update(found)
            missing += lost
            heads = sorted({v['head'] for v in doc['variants']})
            print(f'{race} {sex}: {len(doc["variants"])} variants, heads {heads}, '
                  f'tones {sorted({v["tone"] for v in doc["variants"]})}, '
                  f'beards {sorted({str(v.get("beard")) for v in doc["variants"]})}')
            written.append((os.path.join(FIXTURE_CROWD, race, name), doc))
    if missing:
        print('Not in the mod\'s staging folder (rebake, or drop those variants):')
        for rel in missing:
            print(f'  {rel}')
        return 1
    changed = [rel for rel in sorted(copy) if not os.path.exists(os.path.join(SNAPSHOT, rel))
               or not filecmp.cmp(os.path.join(STAGING, rel), os.path.join(SNAPSHOT, rel), shallow=False)]
    size = sum(os.path.getsize(os.path.join(STAGING, rel)) for rel in changed)
    print(f'{len(copy)} files named; {len(changed)} new or changed in the snapshot ({size / 1e6:.1f} MB)')
    if args.dry_run:
        return 0
    for path, doc in written:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(doc, f, indent=1)
            f.write('\n')
    for rel in changed:
        dest = os.path.join(SNAPSHOT, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(os.path.join(STAGING, rel), dest)
    with open(FILES, 'w', encoding='utf-8', newline='\n') as f:
        f.write(f'# The snapshot files make_crowd_fixture.py placed, {datetime.datetime.now():%Y-%m-%d %H:%M}, '
                f'from {STAGING}\n' + ''.join(f'{rel}\n' for rel in sorted(copy)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
