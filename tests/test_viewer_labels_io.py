"""`mountnav.viewer.labels_io` tests.

Schema v2 (2026-08-23): several boxes per frame, each with a ring class.
The load path must read v1 and v2 files identically and keep the derived
`bbox` mirror that every v1-era consumer (`train_dino_head`,
`prepare_yolo_dataset`, `viewer.trim`, ...) still reads.
"""
from __future__ import annotations

import json

import pytest

from mountnav.viewer.labels_io import (
    CURRENT, NEXT, add_box, boxes_of, has_label, is_skipped, load_labels, orphans,
    pop_last_box, remove_label, save_labels, set_label, skip_frame, trainable,
    upgrade_record,
)

BOX_A = [0.0, 0.0, 0.1, 0.1]
BOX_B = [0.2, 0.2, 0.3, 0.3]


def test_load_labels_missing_file_returns_empty(tmp_path):
    assert load_labels(tmp_path / "nope.json") == []


# --- v1 compatibility ------------------------------------------------------

def test_v1_record_upgrades_to_a_single_current_box():
    rec = upgrade_record({"episode": "e", "frame_idx": 0, "seq": 1, "bbox": BOX_A,
                          "hsv_estimate": [10.0, 200.0, 200.0]})
    assert rec["boxes"] == [{"bbox": BOX_A, "cls": CURRENT}]
    assert rec["bbox"] == BOX_A            # mirror preserved for v1 consumers
    assert rec["hsv_estimate"] == [10.0, 200.0, 200.0]   # untouched, not dropped


def test_v1_no_ring_record_upgrades_to_an_empty_box_list():
    rec = upgrade_record({"episode": "e", "frame_idx": 0, "seq": 1, "bbox": None})
    assert rec["boxes"] == [] and rec["bbox"] is None


def test_a_real_v1_file_loads_without_migration(tmp_path):
    path = tmp_path / "v1.json"
    path.write_text(json.dumps([
        {"episode": "e", "frame_idx": 0, "seq": 1, "bbox": BOX_A, "hsv_estimate": None},
        {"episode": "e", "frame_idx": 1, "seq": 2, "bbox": None, "hsv_estimate": None},
    ]))
    labels = load_labels(path)
    assert [lbl["bbox"] for lbl in labels] == [BOX_A, None]
    assert [len(lbl["boxes"]) for lbl in labels] == [1, 0]


# --- v2 write path ---------------------------------------------------------

def test_bbox_mirror_is_never_written_so_it_cannot_drift(tmp_path):
    path = tmp_path / "labels.json"
    set_label(path, "e", 0, seq=1, boxes=[{"bbox": BOX_A, "cls": CURRENT}])
    raw = json.loads(path.read_text())
    assert "bbox" not in raw[0]
    assert raw[0]["boxes"] == [{"bbox": BOX_A, "cls": CURRENT}]
    assert load_labels(path)[0]["bbox"] == BOX_A   # still derived on read


def test_set_label_replaces_the_frames_whole_box_list(tmp_path):
    path = tmp_path / "labels.json"
    set_label(path, "e", 0, seq=1, boxes=[{"bbox": BOX_A, "cls": CURRENT}])
    set_label(path, "e", 0, seq=1, boxes=[{"bbox": BOX_B, "cls": NEXT}])
    labels = load_labels(path)
    assert len(labels) == 1
    assert labels[0]["boxes"] == [{"bbox": BOX_B, "cls": NEXT}]
    assert labels[0]["bbox"] is None      # no current box on this frame any more


def test_both_classes_coexist_on_one_frame(tmp_path):
    """The case v1 could not express, and the reason for the schema change."""
    path = tmp_path / "labels.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT)
    add_box(path, "e", 0, seq=1, bbox=BOX_B, cls=NEXT)
    labels = load_labels(path)
    assert len(labels) == 1
    assert {b["cls"] for b in labels[0]["boxes"]} == {CURRENT, NEXT}
    assert labels[0]["bbox"] == BOX_A     # mirror tracks the current box


def test_redrawing_a_class_replaces_only_that_class(tmp_path):
    path = tmp_path / "labels.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT)
    add_box(path, "e", 0, seq=1, bbox=BOX_B, cls=NEXT)
    add_box(path, "e", 0, seq=1, bbox=[0.5, 0.5, 0.6, 0.6], cls=CURRENT)
    boxes = load_labels(path)[0]["boxes"]
    assert len(boxes) == 2
    assert [b["bbox"] for b in boxes if b["cls"] == CURRENT] == [[0.5, 0.5, 0.6, 0.6]]
    assert [b["bbox"] for b in boxes if b["cls"] == NEXT] == [BOX_B]


def test_unknown_class_rejected(tmp_path):
    with pytest.raises(ValueError, match="unknown ring class"):
        add_box(tmp_path / "l.json", "e", 0, seq=1, bbox=BOX_A, cls="blue")


# --- negatives vs unlabelled ----------------------------------------------

def test_empty_box_list_is_a_negative_not_an_absent_label(tmp_path):
    path = tmp_path / "labels.json"
    set_label(path, "e", 0, seq=1, boxes=[])
    labels = load_labels(path)
    assert boxes_of(labels, "e", 0) == []
    assert has_label(labels, "e", 0)          # labelled "no ring visible"
    assert not has_label(labels, "e", 1)      # never labelled


def test_remove_label_deletes_only_the_matching_entry(tmp_path):
    path = tmp_path / "labels.json"
    set_label(path, "e", 0, seq=1, boxes=[])
    set_label(path, "e", 1, seq=2, boxes=[])
    remove_label(path, "e", 0)
    assert [lbl["frame_idx"] for lbl in load_labels(path)] == [1]


def test_labels_for_other_frames_and_episodes_are_left_alone(tmp_path):
    path = tmp_path / "labels.json"
    set_label(path, "e1", 0, seq=1, boxes=[])
    set_label(path, "e1", 1, seq=2, boxes=[])
    set_label(path, "e2", 0, seq=3, boxes=[])
    add_box(path, "e1", 0, seq=1, bbox=BOX_A, cls=CURRENT)
    labels = load_labels(path)
    assert len(labels) == 3
    assert [(lbl["episode"], lbl["frame_idx"]) for lbl in labels] == [
        ("e1", 1), ("e2", 0), ("e1", 0),
    ]


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "labels.json"
    save_labels([{"episode": "e", "frame_idx": 0, "seq": 1,
                  "boxes": [{"bbox": BOX_A, "cls": NEXT}]}], path)
    loaded = load_labels(path)
    assert loaded[0]["boxes"] == [{"bbox": BOX_A, "cls": NEXT}]


# --- two-axis classes on boxes (2026-08-23) --------------------------------

def test_box_stores_occlusion_and_traversability(tmp_path):
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT,
            occlusion="soft", traversable="partial")
    box = load_labels(path)[0]["boxes"][0]
    assert box["occlusion"] == "soft" and box["traversable"] == "partial"


def test_next_box_carries_occlusion_but_no_traversability(tmp_path):
    """Traversability is not observable for a ring you aren't flying at."""
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_B, cls=NEXT, occlusion="clear")
    box = load_labels(path)[0]["boxes"][0]
    assert box["occlusion"] == "clear"
    assert "traversable" not in box


def test_traversability_on_a_next_box_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="not recorded for `next`"):
        add_box(tmp_path / "l.json", "e", 0, seq=1, bbox=BOX_B, cls=NEXT,
                occlusion="clear", traversable="open")


def test_unknown_axis_values_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="unknown occlusion"):
        add_box(tmp_path / "l.json", "e", 0, seq=1, bbox=BOX_A, occlusion="leaves")
    with pytest.raises(ValueError, match="unknown traversability"):
        add_box(tmp_path / "l.json", "e", 0, seq=1, bbox=BOX_A, traversable="maybe")


def test_one_box_per_class_both_classes(tmp_path):
    """At most one `current` and one `next`, so two boxes is the ceiling.

    `next` used to accumulate (2026-08-26: reported live as "should be
    single box per class") - a mis-drawn one could then only be removed by
    undoing, and a frame with three `next` boxes looked like a frame that
    had been labelled once."""
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT, traversable="open")
    add_box(path, "e", 0, seq=1, bbox=BOX_B, cls=NEXT)
    add_box(path, "e", 0, seq=1, bbox=[0.7, 0.7, 0.8, 0.8], cls=NEXT)
    add_box(path, "e", 0, seq=1, bbox=[0.5, 0.5, 0.6, 0.6], cls=CURRENT, traversable="open")
    boxes = load_labels(path)[0]["boxes"]
    assert len(boxes) == 2
    assert sum(b["cls"] == CURRENT for b in boxes) == 1
    assert sum(b["cls"] == NEXT for b in boxes) == 1
    # each class kept its LAST draw - a re-draw is a correction
    assert [b["bbox"] for b in boxes if b["cls"] == CURRENT] == [[0.5, 0.5, 0.6, 0.6]]
    assert [b["bbox"] for b in boxes if b["cls"] == NEXT] == [[0.7, 0.7, 0.8, 0.8]]


def test_redrawing_next_replaces_it_and_spares_the_current(tmp_path):
    """The direction that was broken. `test_redrawing_a_class_replaces_only
    _that_class` above covers re-drawing `current`; re-drawing `next` used
    to append a second box instead of correcting the first."""
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT, traversable="open")
    add_box(path, "e", 0, seq=1, bbox=BOX_B, cls=NEXT)
    add_box(path, "e", 0, seq=1, bbox=[0.7, 0.7, 0.8, 0.8], cls=NEXT)
    boxes = load_labels(path)[0]["boxes"]
    assert len(boxes) == 2
    assert [b["bbox"] for b in boxes if b["cls"] == NEXT] == [[0.7, 0.7, 0.8, 0.8]]
    assert [b["bbox"] for b in boxes if b["cls"] == CURRENT] == [BOX_A]


def test_pop_last_box_keeps_the_record(tmp_path):
    """Undoing one box is not the same as un-labelling the frame."""
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT, traversable="open")
    add_box(path, "e", 0, seq=1, bbox=BOX_B, cls=NEXT)
    pop_last_box(path, "e", 0, seq=1)
    labels = load_labels(path)
    assert has_label(labels, "e", 0)
    assert [b["cls"] for b in labels[0]["boxes"]] == [CURRENT]


def test_pop_last_box_on_an_empty_frame_leaves_the_negative_intact(tmp_path):
    path = tmp_path / "l.json"
    set_label(path, "e", 0, seq=1, boxes=[])
    pop_last_box(path, "e", 0, seq=1)
    assert has_label(load_labels(path), "e", 0)


# --- skip: not a label, and emphatically not a negative (2026-08-23) -------

def test_skip_is_distinguishable_from_a_no_ring_negative(tmp_path):
    path = tmp_path / "l.json"
    set_label(path, "e", 0, seq=1, boxes=[])          # "no ring here"
    skip_frame(path, "e", 1, seq=2)                    # "not labelling this yet"
    negative, skipped = sorted(load_labels(path), key=lambda r: r["frame_idx"])
    assert not is_skipped(negative)
    assert is_skipped(skipped)
    # both have no boxes, so boxes alone cannot tell them apart
    assert negative["boxes"] == [] and skipped["boxes"] == []


def test_trainable_drops_skips_but_keeps_negatives(tmp_path):
    """The one chokepoint every training consumer goes through - a skip
    reaching a trainer would teach 'a frame full of rings contains none'."""
    path = tmp_path / "l.json"
    set_label(path, "e", 0, seq=1, boxes=[])
    add_box(path, "e", 1, seq=2, bbox=BOX_A, cls=CURRENT, traversable="open")
    skip_frame(path, "e", 2, seq=3)
    # require_episode=False: this fixture's "e" is not a real episode dir
    kept = trainable(load_labels(path), require_episode=False)
    assert sorted(r["frame_idx"] for r in kept) == [0, 1]


def test_a_skipped_frame_still_counts_as_labelled_for_navigation(tmp_path):
    """`has_label` gates advancing past a frame - a skip must satisfy it, or
    the batch would refuse to move on from exactly the frames it exists for."""
    path = tmp_path / "l.json"
    skip_frame(path, "e", 0, seq=1)
    assert has_label(load_labels(path), "e", 0)


def test_skip_replaces_an_existing_label_rather_than_duplicating(tmp_path):
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT, traversable="open")
    skip_frame(path, "e", 0, seq=1)
    labels = load_labels(path)
    assert len(labels) == 1 and is_skipped(labels[0])


def test_skip_can_be_undone_back_to_unlabelled(tmp_path):
    path = tmp_path / "l.json"
    skip_frame(path, "e", 0, seq=1)
    remove_label(path, "e", 0)
    assert not has_label(load_labels(path), "e", 0)


def test_a_box_can_be_saved_with_no_class_answers(tmp_path):
    """'skip class prompt' mode: unset, not defaulted. Writing `clear` for a
    box nobody looked at would be a wrong label, which is worse than a
    missing one."""
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT, occlusion=None)
    box = load_labels(path)[0]["boxes"][0]
    assert box["cls"] == CURRENT
    assert "occlusion" not in box and "traversable" not in box


def test_an_unset_occlusion_is_still_rejected_if_misspelled(tmp_path):
    with pytest.raises(ValueError, match="unknown occlusion"):
        add_box(tmp_path / "l.json", "e", 0, seq=1, bbox=BOX_A, occlusion="leaves")


def test_omitting_a_class_leaves_it_unset_rather_than_defaulting(tmp_path):
    """Structural version of "don't invent labels": a caller that forgets to
    pass occlusion gets an unanswered box, not a `clear` one. The previous
    default silently wrote a real-looking answer nobody gave."""
    path = tmp_path / "l.json"
    add_box(path, "e", 0, seq=1, bbox=BOX_A, cls=CURRENT)
    box = load_labels(path)[0]["boxes"][0]
    assert "occlusion" not in box and "traversable" not in box


def test_orphaned_labels_are_dropped_from_training_and_reported(tmp_path):
    """A label whose episode was deleted raises FileNotFoundError deep inside
    read_episode, so one orphan takes down a whole training run. Live-control
    recordings get labelled and later removed, which is how 23 of them
    appeared (2026-08-23)."""
    path = tmp_path / "l.json"
    episode = tmp_path / "run_alive"
    episode.mkdir()
    (episode / "manifest.json").write_text("{}")
    add_box(path, str(episode), 0, seq=1, bbox=BOX_A, cls=CURRENT)
    add_box(path, str(tmp_path / "run_deleted"), 0, seq=2, bbox=BOX_A, cls=CURRENT)

    labels = load_labels(path)
    assert len(labels) == 2
    assert [l["episode"] for l in trainable(labels)] == [str(episode)]
    assert [l["episode"] for l in orphans(labels)] == [str(tmp_path / "run_deleted")]


def test_require_episode_can_be_waived_for_record_only_callers(tmp_path):
    path = tmp_path / "l.json"
    add_box(path, str(tmp_path / "nowhere"), 0, seq=1, bbox=BOX_A, cls=CURRENT)
    assert trainable(load_labels(path), require_episode=False)
    assert not trainable(load_labels(path))
