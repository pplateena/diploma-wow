"""Shared read/write for data/labels/ring_bboxes.json - the exact schema
scripts/label_frames.py already established (episode, frame_idx, seq, bbox,
hsv_estimate), kept identical so the merged viewer/labeler doesn't fork the
label format or orphan the 98 real labels already collected under it.
"""
from __future__ import annotations

import json
from pathlib import Path

from mountnav.viewer.episodes import DEFAULT_LABELS_PATH


def load_labels(path: Path = DEFAULT_LABELS_PATH) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text())


def save_labels(labels: list[dict], path: Path = DEFAULT_LABELS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(labels, indent=2))


def upsert_label(path: Path, episode: str, frame_idx: int, seq: int,
                  bbox: list[float] | None, hsv_estimate: list[float] | None) -> list[dict]:
    """Adds a new label, or replaces the existing one for this exact
    (episode, frame_idx) if there already is one. Needed because unlike the
    original label_frames.py (whose sampling pool always excluded already-
    labeled frames, so duplicates could never happen), the timeline
    screen's manual mode lets the user revisit and relabel any frame -
    without this, that would leave two entries for the same frame, which
    would corrupt every consumer that assumes one label per frame
    (sampling.py's pool-exclusion set, ring_center_error's per-label
    scoring, the GT-overlay lookup)."""
    labels = load_labels(path)
    labels = [lbl for lbl in labels
              if not (lbl["episode"] == episode and lbl["frame_idx"] == frame_idx)]
    labels.append({"episode": episode, "frame_idx": frame_idx, "seq": seq,
                    "bbox": bbox, "hsv_estimate": hsv_estimate})
    save_labels(labels, path)
    return labels


def remove_label(path: Path, episode: str, frame_idx: int) -> list[dict]:
    labels = load_labels(path)
    labels = [lbl for lbl in labels
              if not (lbl["episode"] == episode and lbl["frame_idx"] == frame_idx)]
    save_labels(labels, path)
    return labels
