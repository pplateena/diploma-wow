"""Variant identity: which DETECTOR produced a set of detections
(2026-08-26).

`scripts/perception/emit.py:variant_name` derives a variant's directory name
from its `SelectParams` and nothing else, so two different detectors run at
the same thresholds produce the same name. That is not hypothetical - on
2026-08-26 `yolo_2class_lab2.pt` emitted

    data/detections/hybrid/density_lb050_p098_pk050_cur020_nex040
    data/detections/hybrid_lab2/density_lb050_p098_pk050_cur020_nex040

whose leaf names are byte-identical. These pin the three things that keep
that from silently mixing two generations: the fingerprint is always part of
a variant's identity, a name repeated across roots with different weights is
REPORTED, and a bare ambiguous name resolves to nothing rather than to a
guess.
"""
from __future__ import annotations

import json
from pathlib import Path

from mountnav.viewer.variants import (
    collisions, discover_variants, find_variant, suggested_root, variant_from_dir,
)


def _variant(root: Path, root_name: str, name: str, *, yolo="yolo_2class.pt",
             md5="a" * 32, heads=("b" * 32,), episodes=("run1",)) -> Path:
    d = root / root_name / name
    for ep in episodes:
        (d / ep).mkdir(parents=True, exist_ok=True)
        (d / ep / "detections.jsonl").write_text("")
    (d / "meta.json").write_text(json.dumps({
        "written_at": "2026-08-26 04:00:00",
        "episodes": list(episodes),
        "lineage": {"yolo": {"name": yolo, "md5": md5},
                    "heads": {"current": {"md5": h}} if (h := heads[0]) else {}},
    }))
    return d


def test_identity_carries_the_weights_not_just_the_name(tmp_path):
    d = _variant(tmp_path, "hybrid", "density_p098", md5="1" * 32, heads=("2" * 32,))
    v = variant_from_dir(d, "hybrid")
    assert v.ref == "hybrid/density_p098"
    assert v.yolo == "yolo_2class.pt"
    assert v.fingerprint == "11111111+22222222"
    assert v.fingerprint in v.label and "hybrid/density_p098" in v.label


def test_a_cache_with_no_meta_is_still_selectable_but_cannot_prove_itself(tmp_path):
    """An older emit is not unusable - it just cannot answer which detector
    made it, and saying so is the point."""
    d = tmp_path / "hybrid" / "old_variant" / "run1"
    d.mkdir(parents=True)
    (d / "detections.jsonl").write_text("")
    v = variant_from_dir(d.parent, "hybrid")
    assert v.fingerprint == ""
    assert "no-lineage" in v.label
    assert v.episodes() == ["run1"]


def test_discovery_spans_roots_not_just_the_stages_own(tmp_path):
    _variant(tmp_path, "hybrid", "density_p098")
    _variant(tmp_path, "hybrid_lab2", "density_p098", md5="c" * 32)
    refs = {v.ref for v in discover_variants(tmp_path)}
    assert refs == {"hybrid/density_p098", "hybrid_lab2/density_p098"}


def test_the_same_name_under_two_roots_with_two_detectors_is_reported(tmp_path):
    _variant(tmp_path, "hybrid", "density_p098", md5="1" * 32)
    _variant(tmp_path, "hybrid_lab2", "density_p098", yolo="yolo_2class_lab2.pt",
             md5="9" * 32)
    found = collisions(discover_variants(tmp_path))
    assert list(found) == ["density_p098"]
    assert {v.root for v in found["density_p098"]} == {"hybrid", "hybrid_lab2"}


def test_the_same_name_and_the_same_detector_is_not_a_collision(tmp_path):
    """Two roots holding one generation is a copy, not a mix - warning about
    it would train the warning away for the case that matters."""
    _variant(tmp_path, "hybrid", "density_p098", md5="1" * 32)
    _variant(tmp_path, "hybrid_copy", "density_p098", md5="1" * 32)
    assert collisions(discover_variants(tmp_path)) == {}


def test_a_full_ref_resolves_and_an_ambiguous_bare_name_does_not(tmp_path):
    _variant(tmp_path, "hybrid", "density_p098", md5="1" * 32)
    _variant(tmp_path, "hybrid_lab2", "density_p098", md5="9" * 32)
    assert find_variant("hybrid_lab2/density_p098", tmp_path).root == "hybrid_lab2"
    # never a guess: the two are different detectors wearing one name
    assert find_variant("density_p098", tmp_path) is None


def test_an_unambiguous_bare_name_still_resolves(tmp_path):
    _variant(tmp_path, "hybrid", "only_one")
    assert find_variant("only_one", tmp_path).ref == "hybrid/only_one"
    assert find_variant("", tmp_path) is None
    assert find_variant("nope/nope", tmp_path) is None


def test_a_new_detectors_root_is_derived_from_its_weights(tmp_path):
    """The suggested `--out-root` for a candidate detector, so its emissions
    land somewhere that already says which detector they came from."""
    assert suggested_root("hybrid", "yolo/yolo_2class_lab2.pt") == "hybrid_lab2"
    # the stage's own weights keep the stage's own root - nothing to
    # disambiguate against
    assert suggested_root("hybrid", "yolo/yolo_2class.pt") == "hybrid"
    assert suggested_root("hybrid", "") == "hybrid"
