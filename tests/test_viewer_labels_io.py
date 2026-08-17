"""mountnav.viewer.labels_io tests (2026-08-17) - shared read/write for
data/labels/ring_bboxes.json, and the upsert semantics the timeline
screen's "relabel any frame" mode needs (unlike scripts/label_frames.py's
original append-only flow, which could never hit an already-labeled
frame)."""
from __future__ import annotations

from mountnav.viewer.labels_io import load_labels, remove_label, save_labels, upsert_label


def test_load_labels_missing_file_returns_empty(tmp_path):
    assert load_labels(tmp_path / "nope.json") == []


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "labels.json"
    save_labels([{"episode": "e", "frame_idx": 0, "seq": 1, "bbox": None,
                   "hsv_estimate": None}], path)

    assert load_labels(path) == [{"episode": "e", "frame_idx": 0, "seq": 1, "bbox": None,
                                   "hsv_estimate": None}]


def test_upsert_label_adds_new_entry(tmp_path):
    path = tmp_path / "labels.json"

    upsert_label(path, "e", 0, seq=1, bbox=[0.0, 0.0, 0.1, 0.1], hsv_estimate=[10.0, 200.0, 200.0])

    labels = load_labels(path)
    assert len(labels) == 1
    assert labels[0]["frame_idx"] == 0
    assert labels[0]["bbox"] == [0.0, 0.0, 0.1, 0.1]


def test_upsert_label_replaces_existing_entry_for_same_frame_not_duplicates(tmp_path):
    path = tmp_path / "labels.json"
    upsert_label(path, "e", 0, seq=1, bbox=[0.0, 0.0, 0.1, 0.1], hsv_estimate=None)

    upsert_label(path, "e", 0, seq=1, bbox=[0.2, 0.2, 0.3, 0.3], hsv_estimate=None)

    labels = load_labels(path)
    assert len(labels) == 1
    assert labels[0]["bbox"] == [0.2, 0.2, 0.3, 0.3]


def test_upsert_label_leaves_other_frames_and_episodes_alone(tmp_path):
    path = tmp_path / "labels.json"
    upsert_label(path, "e1", 0, seq=1, bbox=None, hsv_estimate=None)
    upsert_label(path, "e1", 1, seq=2, bbox=None, hsv_estimate=None)
    upsert_label(path, "e2", 0, seq=3, bbox=None, hsv_estimate=None)

    upsert_label(path, "e1", 0, seq=1, bbox=[0.0, 0.0, 0.1, 0.1], hsv_estimate=None)

    labels = load_labels(path)
    assert len(labels) == 3
    assert [(lbl["episode"], lbl["frame_idx"]) for lbl in labels] == [
        ("e1", 1), ("e2", 0), ("e1", 0),
    ]


def test_remove_label_deletes_only_the_matching_entry(tmp_path):
    path = tmp_path / "labels.json"
    upsert_label(path, "e", 0, seq=1, bbox=None, hsv_estimate=None)
    upsert_label(path, "e", 1, seq=2, bbox=None, hsv_estimate=None)

    remove_label(path, "e", 0)

    labels = load_labels(path)
    assert [lbl["frame_idx"] for lbl in labels] == [1]
