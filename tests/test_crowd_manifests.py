"""sf_tintbake's crowd manifests as the plugin builder reads them: whose they are, and several to a
sex. No game needed: the manifests are written here."""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fsftools.crowd_builder import CrowdError, _read_manifests  # noqa: E402

RACE = 'FSFFoxRace'


def manifest(folder, name, sex, variants, race=RACE, tail=None, beard_colors=None):
    doc = {'race': race, 'variants': [{'name': v, 'tone': 0} for v in variants]}
    if sex is not None:
        doc['sex'] = sex
    if tail is not None:
        doc['tail'] = tail
    if beard_colors is not None:
        doc['beard_colors'] = beard_colors
    path = folder / f'{name}.variants.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    return path


def cfg(*paths):
    return SimpleNamespace(editorid=RACE, crowd_manifests=[str(p) for p in paths])


TAIL = {'addon': 'Tail_AA', 'nifs': {'0': 'tail_sk0.nif'}}


def test_a_manifest_for_another_race_is_refused(tmp_path):
    """The fox TOML named a manifest by path alone; nothing checked it was the fox's."""
    m = manifest(tmp_path, 'm', 'male', ['a'], tail=TAIL)
    f = manifest(tmp_path, 'f', 'female', ['b'], race='FSFWolfRace', tail=TAIL)
    with pytest.raises(CrowdError, match='FSFWolfRace'):
        _read_manifests(cfg(m, f))


def test_a_manifest_without_a_sex_is_refused(tmp_path):
    """It was taken for male."""
    m = manifest(tmp_path, 'm', None, ['a'], tail=TAIL)
    f = manifest(tmp_path, 'f', 'female', ['b'], tail=TAIL)
    with pytest.raises(CrowdError, match='sex'):
        _read_manifests(cfg(m, f))


def test_several_manifests_of_a_sex_are_merged(tmp_path):
    """One recipe per UV layout, so a sex with two head layouts has two manifests."""
    m1 = manifest(tmp_path, 'm1', 'male', ['a1', 'a2'], tail=TAIL, beard_colors='C')
    m2 = manifest(tmp_path, 'm2', 'male', ['b1'], tail={'addon': 'Tail_AA', 'nifs': {'1': 'tail_sk1.nif'}},
                  beard_colors='C')
    f = manifest(tmp_path, 'f', 'female', ['c'], tail=TAIL)
    found = _read_manifests(cfg(m1, m2, f))
    assert [v['name'] for v in found['male']['variants']] == ['a1', 'a2', 'b1']
    assert found['male']['tail'] == {'addon': 'Tail_AA', 'nifs': {'0': 'tail_sk0.nif', '1': 'tail_sk1.nif'}}
    assert found['male']['beard_colors'] == 'C'


def test_merged_manifests_must_agree(tmp_path):
    m1 = manifest(tmp_path, 'm1', 'male', ['a'], tail=TAIL)
    m2 = manifest(tmp_path, 'm2', 'male', ['b'], tail={'addon': 'Other_AA', 'nifs': {}})
    f = manifest(tmp_path, 'f', 'female', ['c'], tail=TAIL)
    with pytest.raises(CrowdError, match='tail'):
        _read_manifests(cfg(m1, m2, f))
    m2 = manifest(tmp_path, 'm2', 'male', ['a'], tail=TAIL)
    with pytest.raises(CrowdError, match="'a'|a twice|twice"):
        _read_manifests(cfg(m1, m2, f))


def test_a_newer_manifest_the_toml_doesnt_name_is_a_warning(tmp_path):
    """FSFFoxRace.toml named Crowdf_fox_01.variants.json (11-09) after the recipe was renamed and
    wrote CrowdHead_fox_female.variants.json (11-30). The old one's tails were another race's."""
    m = manifest(tmp_path, 'm', 'male', ['a'], tail=TAIL)
    old = manifest(tmp_path, 'Crowdf_fox_01', 'female', ['b'], tail=TAIL)
    new = manifest(tmp_path, 'CrowdHead_fox_female', 'female', ['b'], tail=TAIL)
    past = time.time() - 3600
    os.utime(old, (past, past))
    warnings = []
    _read_manifests(cfg(m, old), warnings)
    assert any('CrowdHead_fox_female' in w and 'Crowdf_fox_01' in w for w in warnings), warnings
    warnings = []
    _read_manifests(cfg(m, new), warnings)
    assert warnings == [], 'the newest one named: nothing to say'
