"""`mountnav.viewer.suggestions` - perception_v2's cached detections offered
as label suggestions (2026-08-26).

The load-bearing test here is the `seq` join: a cache row is keyed by the
capture counter, not the frame index, and rows exist only for observed
frames. A positional join misaligns a whole episode while still producing
plausible-looking boxes, which is the failure this module exists to make
impossible.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from mountnav.viewer.labels_io import CURRENT, NEXT
from mountnav.viewer.suggestions import (
    DEFAULT_VARIANT, SuggestionSource, box_from_uv_extent, find_variant_dir,
    pending_suggestions, row_for_frame, suggestions_from_row,
)


@dataclass(frozen=True)
class FakeTick:
    seq: int


def _row(seq: int, cur=(0.0, 0.0), nxt=None, cur_extent=(0.2, 0.4)) -> dict:
    classes = [{"cls": CURRENT, "uv": list(cur), "extent": list(cur_extent),
                "confidence": 0.5, "present": True}]
    classes.append({"cls": NEXT, "uv": None if nxt is None else list(nxt),
                    "extent": None if nxt is None else [0.1, 0.1],
                    "confidence": 0.9 if nxt else 0.0, "present": nxt is not None})
    return {"seq": seq, "t_capture": 1.0, "classes": classes}


def _write_cache(root: Path, stage: str, variant: str, episode: str,
                 rows: list[dict]) -> Path:
    d = root / stage / variant / episode
    d.mkdir(parents=True)
    (d / "detections.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return d


# --- geometry ---------------------------------------------------------------

def test_box_from_uv_extent_is_centre_plus_half_size():
    assert box_from_uv_extent((0.0, 0.0), (0.2, 0.4)) == [-0.1, -0.2, 0.1, 0.2]
    assert box_from_uv_extent((0.5, -0.5), (0.2, 0.2)) == \
        pytest.approx([0.4, -0.6, 0.6, -0.4])


def test_negative_extent_still_yields_an_ordered_box():
    """A mirrored extent is a corner-order question, not a negative box - an
    unordered bbox would draw inverted and score as zero-area everywhere."""
    x0, y0, x1, y1 = box_from_uv_extent((0.0, 0.0), (-0.2, -0.4))
    assert x0 < x1 and y0 < y1


def test_absent_and_extentless_classes_produce_no_suggestion():
    row = _row(7, nxt=None)
    assert [s.cls for s in suggestions_from_row(row)] == [CURRENT]
    # `present` with no extent: perception knows where, not how big. A made-up
    # size is a wrong suggestion, which costs more than a missing one.
    row["classes"][0]["extent"] = None
    assert suggestions_from_row(row) == []


def test_both_classes_become_suggestions_with_their_confidences():
    sug = suggestions_from_row(_row(7, cur=(0.1, 0.1), nxt=(-0.3, -0.3)))
    assert [(s.cls, round(s.confidence, 2)) for s in sug] == \
        [(CURRENT, 0.5), (NEXT, 0.9)]


def test_no_row_is_no_suggestions_not_an_error():
    assert suggestions_from_row(None) == []
    assert suggestions_from_row({"seq": 1}) == []


# --- the seq join -----------------------------------------------------------

def test_row_is_found_by_seq_never_by_position():
    """Frame 1 carries seq 33103; the row at list position 1 is a different
    frame entirely."""
    rows = {33100: _row(33100), 33103: _row(33103), 33106: _row(33106)}
    ticks = [FakeTick(33100), FakeTick(33103), FakeTick(33106)]
    assert row_for_frame(rows, ticks, 1)["seq"] == 33103


def test_unobserved_frame_has_no_row():
    """Perception skips frames, so a tick's seq may simply not be in the
    cache - that is None, not the nearest row."""
    rows = {33100: _row(33100), 33106: _row(33106)}
    ticks = [FakeTick(33100), FakeTick(33103), FakeTick(33106)]
    assert row_for_frame(rows, ticks, 1) is None


def test_out_of_range_frame_index_is_none():
    assert row_for_frame({1: _row(1)}, [FakeTick(1)], 5) is None
    assert row_for_frame({1: _row(1)}, [FakeTick(1)], -1) is None


# --- already-answered classes ----------------------------------------------

def test_a_committed_box_retires_only_its_own_class():
    sug = suggestions_from_row(_row(1, nxt=(-0.3, -0.3)))
    kept = pending_suggestions(sug, [{"bbox": [0, 0, 1, 1], "cls": CURRENT}])
    assert [s.cls for s in kept] == [NEXT]


def test_no_committed_boxes_keeps_everything():
    sug = suggestions_from_row(_row(1, nxt=(-0.3, -0.3)))
    assert len(pending_suggestions(sug, [])) == 2


# --- variant resolution -----------------------------------------------------

def test_default_variant_wins_when_present(tmp_path):
    _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1", [_row(1)])
    _write_cache(tmp_path, "hybrid", "other_variant", "run1", [_row(1)])
    directory, note = find_variant_dir("hybrid", root=tmp_path)
    assert directory.name == DEFAULT_VARIANT and DEFAULT_VARIANT in note


def test_a_single_other_variant_is_used_without_being_named(tmp_path):
    _write_cache(tmp_path, "hybrid", "only_one", "run1", [_row(1)])
    directory, note = find_variant_dir("hybrid", root=tmp_path)
    assert directory.name == "only_one" and "only_one" in note


def test_missing_stage_or_variant_degrades_with_a_note(tmp_path):
    directory, note = find_variant_dir("hybrid", root=tmp_path)
    assert directory is None and "no v2 cache" in note
    _write_cache(tmp_path, "hybrid", "only_one", "run1", [_row(1)])
    directory, note = find_variant_dir("hybrid", "typo_variant", root=tmp_path)
    assert directory is None and "no v2 cache" in note


def test_a_second_detector_generation_is_reachable_by_its_full_ref(tmp_path):
    """A candidate detector emits under its OWN root
    (`data/detections/hybrid_lab2/`), so a stage-relative name cannot name
    it at all - which meant the labeler could not be pointed at the second
    generation to compare against."""
    _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1", [_row(1)])
    _write_cache(tmp_path, "hybrid_lab2", DEFAULT_VARIANT, "run1", [_row(1)])
    directory, note = find_variant_dir(
        "hybrid", f"hybrid_lab2/{DEFAULT_VARIANT}", root=tmp_path)
    assert directory == tmp_path / "hybrid_lab2" / DEFAULT_VARIANT
    assert "hybrid_lab2" in note
    # a bare name still means "under this stage's own root", never the other
    directory, _note = find_variant_dir("hybrid", DEFAULT_VARIANT, root=tmp_path)
    assert directory == tmp_path / "hybrid" / DEFAULT_VARIANT


def test_a_name_that_only_exists_under_another_root_says_where(tmp_path):
    """The interesting failure: the cache IS there, it just belongs to a
    different detector generation, and `root/name` is how to reach it."""
    _write_cache(tmp_path, "hybrid_lab2", "density_p098", "run1", [_row(1)])
    directory, note = find_variant_dir("hybrid", "density_p098", root=tmp_path)
    assert directory is None and "hybrid_lab2/density_p098" in note


def test_the_note_carries_the_detector_fingerprint(tmp_path):
    """The directory name states the SELECTION rule and nothing about the
    detector, so a note naming only the variant is silent about the one
    thing two generations differ by."""
    d = _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1", [_row(1)])
    (d.parent / "meta.json").write_text(json.dumps(
        {"lineage": {"yolo": {"name": "yolo_2class_lab2.pt", "md5": "abcdef1234"}}}))
    _directory, note = find_variant_dir("hybrid", root=tmp_path)
    assert "abcdef12" in note

    # and a cache with no lineage says so rather than showing a blank
    _write_cache(tmp_path, "other", "only_one", "run1", [_row(1)])
    _directory, note = find_variant_dir("other", root=tmp_path)
    assert "no lineage" in note


# --- SuggestionSource end to end -------------------------------------------

def test_source_reads_a_frame_through_the_seq_join(tmp_path):
    _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1",
                 [_row(33100), _row(33103, cur=(0.4, -0.2)), _row(33106)])
    src = SuggestionSource.for_stage("hybrid", root=tmp_path)
    ticks = [FakeTick(33100), FakeTick(33103), FakeTick(33106)]
    found, note = src.for_frame(Path("data/episodes/run1"), 1, ticks)
    assert [s.cls for s in found] == [CURRENT]
    assert found[0].bbox == pytest.approx([0.3, -0.4, 0.5, 0.0])
    assert DEFAULT_VARIANT in note


def test_missing_cache_never_raises_and_says_why(tmp_path):
    """A labelling session must always be able to continue by hand."""
    src = SuggestionSource.for_stage("hybrid", root=tmp_path)
    assert not src.available
    found, note = src.for_frame(Path("data/episodes/run1"), 0, [FakeTick(1)])
    assert found == [] and note

    _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1", [_row(1)])
    src = SuggestionSource.for_stage("hybrid", root=tmp_path)
    found, note = src.for_frame(Path("data/episodes/run_never_cached"), 0, [FakeTick(1)])
    assert found == [] and "run_never_cached" in note


def test_unobserved_frame_reports_that_rather_than_an_empty_detection(tmp_path):
    """"v2 saw nothing here" and "v2 never looked here" are different facts
    about the detector, so they get different notes."""
    _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1", [_row(33100)])
    src = SuggestionSource.for_stage("hybrid", root=tmp_path)
    found, note = src.for_frame(Path("data/episodes/run1"), 0, [FakeTick(99999)])
    assert found == [] and "not observed" in note


def test_a_truncated_cache_is_reported_not_raised(tmp_path):
    d = tmp_path / "hybrid" / DEFAULT_VARIANT / "run1"
    d.mkdir(parents=True)
    (d / "detections.jsonl").write_text('{"seq": 1, "clas')
    src = SuggestionSource.for_stage("hybrid", root=tmp_path)
    found, note = src.for_frame(Path("data/episodes/run1"), 0, [FakeTick(1)])
    assert found == [] and "unreadable" in note


def test_episode_rows_are_parsed_once_per_session(tmp_path):
    """A batch bounces between episodes constantly; re-reading per frame is
    the same 500 KB file parsed hundreds of times."""
    _write_cache(tmp_path, "hybrid", DEFAULT_VARIANT, "run1", [_row(1), _row(2)])
    src = SuggestionSource.for_stage("hybrid", root=tmp_path)
    ticks = [FakeTick(1), FakeTick(2)]
    ep = Path("data/episodes/run1")
    src.for_frame(ep, 0, ticks)
    (tmp_path / "hybrid" / DEFAULT_VARIANT / "run1" / "detections.jsonl").unlink()
    found, _note = src.for_frame(ep, 1, ticks)      # served from the cache
    assert len(found) == 1


# --- clamping proposals to the frame (2026-08-26) --------------------------

def test_a_proposal_running_off_the_edge_is_trimmed_not_dropped():
    """10.9% of the proposals on the current target lists leave an edge. A
    ring leaving the frame is a real ring, so it is offered, trimmed - and
    trimmed with the SAME helper a hand-drawn box uses, so an accepted
    proposal and a drawn box obey one rule rather than two."""
    row = {"seq": 1, "classes": [
        {"cls": CURRENT, "uv": [0.9, 0.0], "extent": [0.6, 0.4],
         "confidence": 0.5, "present": True}]}
    sug = suggestions_from_row(row)
    assert len(sug) == 1
    assert sug[0].bbox == pytest.approx([0.6, -0.2, 1.0, 0.2])   # x1 was 1.2


def test_clamping_a_proposal_only_moves_the_axis_that_left():
    row = {"seq": 1, "classes": [
        {"cls": CURRENT, "uv": [0.0, -0.95], "extent": [0.4, 0.4],
         "confidence": 0.5, "present": True}]}
    bbox = suggestions_from_row(row)[0].bbox
    assert bbox[1] == pytest.approx(-1.0)          # y0 was -1.15
    assert bbox[0] == pytest.approx(-0.2)          # x untouched
    assert bbox[2] == pytest.approx(0.2)


def test_a_proposal_entirely_off_screen_is_dropped():
    """It clamps onto the edge with zero width - the absence of a ring."""
    row = {"seq": 1, "classes": [
        {"cls": CURRENT, "uv": [1.8, 0.0], "extent": [0.4, 0.4],
         "confidence": 0.5, "present": True}]}
    assert suggestions_from_row(row) == []


def test_a_proposal_covering_the_whole_frame_is_still_offered():
    """The legitimate extreme: a ring being flown through fills the screen.
    There is deliberately NO size filter - on the current target lists the
    largest proposal is 1.94 x 2.00 against a frame of 2.0 x 2.0, so a
    "bigger than the screen" rule would match nothing, and any smaller
    threshold would hide the imminent rings that genuinely do fill it."""
    row = {"seq": 1, "classes": [
        {"cls": CURRENT, "uv": [0.0, 0.0], "extent": [3.0, 3.0],
         "confidence": 0.5, "present": True}]}
    sug = suggestions_from_row(row)
    assert len(sug) == 1
    assert sug[0].bbox == pytest.approx([-1.0, -1.0, 1.0, 1.0])


def test_every_offered_proposal_is_inside_the_frame():
    row = {"seq": 1, "classes": [
        {"cls": CURRENT, "uv": [0.95, -0.9], "extent": [0.5, 0.5],
         "confidence": 0.5, "present": True},
        {"cls": NEXT, "uv": [-0.98, 0.99], "extent": [0.3, 0.3],
         "confidence": 0.9, "present": True}]}
    for s in suggestions_from_row(row):
        assert all(-1.0 <= c <= 1.0 for c in s.bbox), s
