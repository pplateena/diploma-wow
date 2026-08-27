"""Detector checkpoint discovery and identity (2026-08-26).

A stage holds more than one detector generation at a time - tonight,
`yolo_2class.pt` + `heads/` against `yolo_2class_lab2.pt` + `heads_lab2/`.
Deciding whether the second is actually better (it measured flat: 38.9% ->
38.1% over 4115 held-out frames) means putting both on the same frame, so
they have to be selectable, and which one is loaded has to be readable off
the screen.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from mountnav.viewer import weights as W
from mountnav.viewer.weights import (
    WeightsId, default_heads_ref, default_yolo_ref, discover_head_sets,
    discover_yolo, fingerprint, resolve,
)


@pytest.fixture
def stage(tmp_path, monkeypatch):
    """A models tree shaped like `data/models/hybrid/`, wired in where the
    module looks - never the real one, which is 70 MB of checkpoints."""
    root = tmp_path / "models" / "hybrid"
    monkeypatch.setattr(W, "stage_dir", lambda _kind, st: tmp_path / "models" / st)
    (root / "yolo").mkdir(parents=True)
    (root / "heads").mkdir(parents=True)
    (root / "heads_lab2").mkdir(parents=True)
    for name, body in (("yolo/yolo_2class.pt", b"old-detector"),
                       ("yolo/yolo_2class_lab2.pt", b"new-detector"),
                       ("heads/dino_head_current.pt", b"old-cur"),
                       ("heads/dino_head_next.pt", b"old-nxt"),
                       ("heads/dino_head_current_113f.pt", b"cur-113"),
                       ("heads/dino_head_next_113f.pt", b"nxt-113"),
                       ("heads_lab2/dino_head_current.pt", b"new-cur"),
                       ("heads_lab2/dino_head_next.pt", b"new-nxt")):
        (root / name).write_bytes(body)
    return root


# --- discovery ---------------------------------------------------------------

def test_both_detector_generations_are_offered(stage):
    refs = [w.ref for w in discover_yolo("hybrid")]
    assert set(refs) == {"yolo/yolo_2class.pt", "yolo/yolo_2class_lab2.pt"}
    assert all(w.exists for w in discover_yolo("hybrid"))


def test_head_sets_are_pairs_not_loose_files(stage):
    """v2 runs one head per ring class and the PAIRING makes a decision -
    offering eight loose `.pt` files would leave valid selections to the
    user matching suffixes by eye."""
    found = {w.ref: w for w in discover_head_sets("hybrid")}
    assert set(found) == {"heads/dino_head_{cls}.pt",
                          "heads/dino_head_{cls}_113f.pt",
                          "heads_lab2/dino_head_{cls}.pt"}
    lab2 = found["heads_lab2/dino_head_{cls}.pt"]
    assert lab2.classes == ("current", "next")
    assert [p.name for _c, p in lab2.paths] == ["dino_head_current.pt",
                                                "dino_head_next.pt"]


def test_a_single_class_head_set_is_still_offered_and_says_so(stage):
    """The `mvp` stage has exactly one head; refusing to list it would make
    that stage unusable in the panel."""
    (stage / "heads" / "dino_head_next_solo.pt").unlink(missing_ok=True)
    (stage / "heads" / "dino_head_current_solo.pt").write_bytes(b"solo")
    found = {w.ref: w for w in discover_head_sets("hybrid")}
    solo = found["heads/dino_head_{cls}_solo.pt"]
    assert solo.classes == ("current",) and solo.exists
    assert "[current]" in solo.label


def test_the_newest_checkpoint_is_listed_first(stage):
    """The reason to open the list is usually a detector just trained;
    alphabetical would bury it."""
    newest = stage / "yolo" / "yolo_2class.pt"
    newest.touch()
    assert discover_yolo("hybrid")[0].ref == "yolo/yolo_2class.pt"


def test_a_stage_with_no_models_discovers_nothing_rather_than_raising(tmp_path,
                                                                     monkeypatch):
    monkeypatch.setattr(W, "stage_dir", lambda _k, st: tmp_path / "nope" / st)
    assert discover_yolo("hybrid") == [] and discover_head_sets("hybrid") == []


# --- defaults ----------------------------------------------------------------

def test_defaults_are_the_operating_point_not_the_newest(stage):
    """`yolo_2class.pt` + `heads/` is what every emitted detection cache and
    every v2 policy checkpoint was built against. Opening on whatever was
    trained most recently would quietly compare a candidate against
    itself."""
    (stage / "yolo" / "yolo_2class_lab2.pt").touch()      # make lab2 newest
    assert default_yolo_ref("hybrid") == "yolo/yolo_2class.pt"
    assert default_heads_ref("hybrid") == "heads/dino_head_{cls}.pt"


def test_a_stage_without_the_operating_point_falls_back_to_what_exists(stage):
    (stage / "yolo" / "yolo_2class.pt").unlink()
    assert default_yolo_ref("hybrid") == "yolo/yolo_2class_lab2.pt"


# --- identity ----------------------------------------------------------------

def test_the_fingerprint_is_the_md5_an_emitted_cache_records(stage):
    """Same 8 hex chars `run.py` writes into an observation set's `meta.json`
    lineage (`hashlib.md5(path.read_bytes())`), which is what makes "is the
    showcase running what produced this detection set" answerable by reading
    two lines rather than re-hashing anything."""
    path = stage / "yolo" / "yolo_2class_lab2.pt"
    assert fingerprint(path) == hashlib.md5(b"new-detector").hexdigest()[:8]


def test_a_head_sets_fingerprint_covers_every_class_in_order(stage):
    found = resolve("heads_lab2/dino_head_{cls}.pt", "hybrid")
    expected = "+".join(hashlib.md5(b).hexdigest()[:8]
                        for b in (b"new-cur", b"new-nxt"))
    assert found.fingerprint() == expected
    assert expected in found.describe()


def test_retraining_in_place_invalidates_the_fingerprint(stage):
    """Memoised on (path, mtime, size), not on the path: a retrain writes
    the same filename, and a stale fingerprint would state confidently that
    two different detectors are the same one."""
    path = stage / "yolo" / "yolo_2class.pt"
    before = fingerprint(path)
    path.write_bytes(b"retrained-in-place")
    assert fingerprint(path) != before
    assert fingerprint(path) == hashlib.md5(b"retrained-in-place").hexdigest()[:8]


def test_an_unreadable_checkpoint_fingerprints_to_empty_not_an_exception(tmp_path):
    assert fingerprint(tmp_path / "no_such_file.pt") == ""
    assert fingerprint(tmp_path) == ""            # a directory


# --- resolution --------------------------------------------------------------

def test_a_template_resolves_to_one_path_per_class(stage):
    found = resolve("heads/dino_head_{cls}.pt", "hybrid")
    assert found.kind == "heads" and found.classes == ("current", "next")
    assert found.exists


def test_a_missing_checkpoint_is_reported_not_raised(stage):
    """A stage that has not trained a head yet still has to open its
    panels, and naming the missing path beats refusing to answer."""
    found = resolve("yolo/never_trained.pt", "hybrid")
    assert not found.exists
    assert "MISSING" in found.describe() and "never_trained.pt" in found.describe()
    assert "(missing)" in found.label


def test_a_template_naming_an_untrained_class_keeps_the_class_that_exists(stage):
    (stage / "heads_lab2" / "dino_head_next.pt").unlink()
    found = resolve("heads_lab2/dino_head_{cls}.pt", "hybrid")
    assert found.classes == ("current",) and found.exists


def test_resolution_never_crosses_stages(stage, tmp_path):
    """A silent cross-stage fallback is how "which labels was this trained
    on" became unanswerable in the first place (mountnav.stages)."""
    (tmp_path / "models" / "mvp" / "yolo").mkdir(parents=True)
    (tmp_path / "models" / "mvp" / "yolo" / "yolo_2class.pt").write_bytes(b"mvp")
    assert not resolve("yolo/yolo_2class_lab2.pt", "mvp").exists


def test_an_empty_ref_resolves_to_something_that_reports_missing(stage):
    assert not resolve("", "hybrid").exists
    assert not resolve(None, "hybrid").exists


def test_the_ref_is_the_string_the_cache_runner_takes(stage):
    """`run.py --yolo-weights` / `--head-template` take exactly these, so a
    comparison seen on screen re-emits with no translation step."""
    assert resolve("yolo/yolo_2class_lab2.pt", "hybrid").ref == "yolo/yolo_2class_lab2.pt"
    assert "{cls}" in discover_head_sets("hybrid")[0].ref


def test_weights_id_is_frozen():
    """Same convention as every other schema here - construct a new one,
    never mutate."""
    w = WeightsId(kind="yolo", ref="yolo/x.pt", stage="hybrid", paths=())
    with pytest.raises(Exception):
        w.ref = "other"                    # type: ignore[misc]
    assert not w.exists                    # no paths at all is not "exists"
