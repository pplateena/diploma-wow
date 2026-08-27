"""Shared read/write for a stage's ring label file.

## Schema v2 (2026-08-23) - two classes, several boxes per frame

    {"episode", "frame_idx", "seq",
     "boxes": [{"bbox": [u0, v0, u1, v1], "cls": "current"},
               {"bbox": [...],            "cls": "next"}]}

`boxes: []` is an explicit "no ring visible" negative - distinct from "this
frame was never labelled", which has no record at all.

v1 held **one** `bbox` per (episode, frame_idx), which cannot express a
frame containing both the current checkpoint and the next one - exactly the
case the two classes exist for, and the reason the schema had to change
rather than gaining a `cls` field.

## Reading v1 and v2 together

`load_labels` upgrades v1 records in memory: `bbox` becomes a single
`current` box, `bbox: None` becomes `boxes: []`. It also leaves a derived
`bbox` key on every record (the `current` box, or None), so the consumers
written against v1 - `train_dino_head`, `prepare_yolo_dataset`,
`fit_dino_centroids`, `sweep_dino_thresholds`, `viewer.trim` - keep working
untouched against either file. Writes are always v2; `bbox` is derived on
read and never stored, so the two can't drift.
"""
from __future__ import annotations

import json
from pathlib import Path

from mountnav.viewer.episodes import default_labels_path

#: Ring classes. "current" is the checkpoint to fly through now; "next" is
#: the following one when it is visible (commonly *through* the current
#: ring's opening, which is why it is a class rather than a distractor to
#: suppress - see mountnav/perception/boxes.py).
CURRENT = "current"
NEXT = "next"
CLASSES = (CURRENT, NEXT)

#: Axis A - what sits between the camera and the ring. On every box.
#: `soft` occludes vision but never flight (foliage, mist, FX); `solid`
#: occludes both; `self` (your own mount) is the one occluder that is opaque
#: yet blocks nothing, which is why it is not folded into `solid`.
OCCLUSIONS = ("clear", "soft", "solid", "ring", "self")

#: Axis B - whether a line exists through the opening FROM THIS VIEWPOINT.
#: `current` boxes only: it is not observable for a ring you are not flying
#: at yet, and a guessed value is downstream indistinguishable from a
#: measured one. `unsure` is what keeps the other three trustworthy.
TRAVERSABILITY = ("open", "partial", "blocked", "unsure")

#: What `Enter` accepts at the class prompt - the common case.
DEFAULT_OCCLUSION = "clear"
DEFAULT_TRAVERSABLE = "open"

#: Marks a frame deliberately passed over rather than labelled.
#:
#: **A skipped frame is not a negative.** `boxes: []` means "I looked and
#: there is no ring here", which is real training signal; a skip means "there
#: IS something here but I am not labelling it yet" - e.g. the multi-active-
#: ring race mode, where every ring is gold and calling one of them `current`
#: would encode a route choice the pixels do not contain (docs/LABELING.md).
#: Conflating the two would teach the detector that a frame full of rings
#: contains none, which is the worst label in the set.
#:
#: Skipped frames are excluded from every training consumer, and stay out of
#: the sampling pool so they are not re-served, while remaining findable for
#: the day the question is settled.
SKIP_KEY = "skip"


def upgrade_record(rec: dict) -> dict:
    """One label record, normalized to v2 + a derived `bbox` mirror."""
    if "boxes" in rec:
        boxes = rec["boxes"]
    else:
        bbox = rec.get("bbox")
        boxes = [] if bbox is None else [{"bbox": bbox, "cls": CURRENT}]
    primary = next((b["bbox"] for b in boxes if b.get("cls", CURRENT) == CURRENT), None)
    return {**rec, "boxes": boxes, "bbox": primary}


def is_skipped(rec: dict) -> bool:
    """A frame deliberately passed over - see `SKIP_KEY`. Never training
    data, in either direction."""
    return bool(rec.get(SKIP_KEY))


def episode_exists(rec: dict) -> bool:
    """Whether the frames this label points at are still on disk.

    Live-control recordings get labelled and later deleted, which leaves
    labels whose episode is gone. Reading one raises `FileNotFoundError`
    deep inside `read_episode`, so a single orphan takes down a whole
    training run."""
    return (Path(rec["episode"]) / "manifest.json").exists()


def trainable(labels: list[dict], require_episode: bool = True) -> list[dict]:
    """`labels` usable for training: skipped frames removed, and by default
    orphans whose episode no longer exists removed too.

    Every training consumer goes through this rather than filtering by hand,
    so a new consumer cannot quietly treat a skip as a negative or die on an
    orphan. Pass `require_episode=False` for callers that only read the label
    records themselves and never open the frames."""
    keep = [lbl for lbl in labels if not is_skipped(lbl)]
    if require_episode:
        keep = [lbl for lbl in keep if episode_exists(lbl)]
    return keep


def orphans(labels: list[dict]) -> list[dict]:
    """Labels whose episode is missing - reported rather than silently
    dropped, since each one is real labelling work that can be recovered by
    restoring the episode."""
    return [lbl for lbl in labels if not is_skipped(lbl) and not episode_exists(lbl)]


def load_labels(path: Path | None = None) -> list[dict]:
    path = Path(path) if path is not None else default_labels_path()
    if not path.exists():
        return []
    return [upgrade_record(r) for r in json.loads(path.read_text())]


def save_labels(labels: list[dict], path: Path | None = None) -> None:
    """Writes v2: every record is upgraded first, then the derived `bbox`
    mirror is stripped so it can never disagree with `boxes`.

    Upgrading before stripping is load-bearing, not defensive: a caller may
    hand back a raw v1 record it never routed through `load_labels` (e.g.
    `viewer.trim` re-writing a label file), and stripping `bbox` off one of
    those without first turning it into a box list would silently discard
    the label."""
    path = Path(path) if path is not None else default_labels_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    out = [{k: v for k, v in upgrade_record(rec).items() if k != "bbox"} for rec in labels]
    path.write_text(json.dumps(out, indent=2))


def boxes_of(labels: list[dict], episode: str, frame_idx: int) -> list[dict]:
    """The boxes recorded for one frame; `[]` for both "labelled as empty"
    and "never labelled" - use `has_label` to tell those apart."""
    for lbl in labels:
        if lbl["episode"] == episode and lbl["frame_idx"] == frame_idx:
            return lbl["boxes"]
    return []


def has_label(labels: list[dict], episode: str, frame_idx: int) -> bool:
    return any(lbl["episode"] == episode and lbl["frame_idx"] == frame_idx
               for lbl in labels)


def set_label(path: Path, episode: str, frame_idx: int, seq: int,
              boxes: list[dict]) -> list[dict]:
    """Replaces this frame's whole box list (adds the record if new).

    Replace-by-(episode, frame_idx) rather than append: unlike the original
    `scripts/label_frames.py` - whose sampling pool always excluded already-
    labeled frames, so duplicates could never happen - the timeline screen
    lets any frame be revisited and relabelled. Two records for one frame
    would corrupt every consumer that assumes one per frame (`sampling.py`'s
    pool-exclusion set, `ring_center_error`'s per-label scoring, the GT
    overlay lookup)."""
    labels = load_labels(path)
    labels = [lbl for lbl in labels
              if not (lbl["episode"] == episode and lbl["frame_idx"] == frame_idx)]
    labels.append({"episode": episode, "frame_idx": frame_idx, "seq": seq,
                   "boxes": list(boxes)})
    save_labels(labels, path)
    return [upgrade_record(r) for r in labels]


def add_box(path: Path, episode: str, frame_idx: int, seq: int,
            bbox: list[float], cls: str = CURRENT,
            occlusion: str | None = None,
            traversable: str | None = None) -> list[dict]:
    """Adds one classified box to this frame, replacing whatever that
    **class** already had and leaving the other class alone.

    **One box per class, both classes (2026-08-26).** A frame has exactly
    one checkpoint to fly through now and at most one following it, so two
    boxes is the ceiling and a re-draw is a correction, not an addition.
    `next` used to stack instead - the schema allowed several and nothing
    stopped them - which meant a mis-drawn `next` could only be fixed by
    undoing, and a frame quietly accumulated two or three of them while
    looking like it had been labelled once (`scripts/label_stats.py` has
    counted these as an anomaly since the two-class split). Reported from a
    live labelling session: "single box per class".

    `traversable` is stored only for `current`; passing it for a `next` box
    is a caller bug, not something to silently accept.

    **Both class axes default to unset, never to a value.** A caller that
    omits `occlusion` gets a box with no occlusion, not a `clear` one -
    writing an answer nobody gave is a wrong label, and a wrong label is
    worse than a missing one: it teaches something false and is
    indistinguishable from a real answer later. `DEFAULT_OCCLUSION` exists
    only for the class prompt's `Enter` shortcut, which is a deliberate
    keypress. Unset boxes stay findable via the review filter's `unset`
    values."""
    if cls not in CLASSES:
        raise ValueError(f"unknown ring class {cls!r}; expected one of {CLASSES}")
    if occlusion is not None and occlusion not in OCCLUSIONS:
        raise ValueError(f"unknown occlusion {occlusion!r}; expected one of {OCCLUSIONS}")
    if cls == NEXT and traversable is not None:
        raise ValueError("traversability is not recorded for `next` boxes - "
                         "it is not observable from the current frame")
    if traversable is not None and traversable not in TRAVERSABILITY:
        raise ValueError(f"unknown traversability {traversable!r}; "
                         f"expected one of {TRAVERSABILITY}")

    box: dict = {"bbox": bbox, "cls": cls}
    if occlusion is not None:
        box["occlusion"] = occlusion
    if traversable is not None:
        box["traversable"] = traversable

    labels = load_labels(path)
    existing = boxes_of(labels, episode, frame_idx)
    # replace this class, keep every other one - so drawing `next` never
    # disturbs the `current` already on the frame, and re-drawing `next`
    # corrects it rather than stacking a second one
    kept = [b for b in existing if b.get("cls", CURRENT) != cls]
    return set_label(path, episode, frame_idx, seq, kept + [box])


def pop_last_box(path: Path, episode: str, frame_idx: int, seq: int) -> list[dict]:
    """Removes the most recently added box on this frame, leaving the record
    in place (so an "undo one box" is distinguishable from "un-label this
    frame")."""
    labels = load_labels(path)
    existing = boxes_of(labels, episode, frame_idx)
    if not existing:
        return labels
    return set_label(path, episode, frame_idx, seq, existing[:-1])


def skip_frame(path: Path, episode: str, frame_idx: int, seq: int,
               reason: str = "deferred") -> list[dict]:
    """Records this frame as deliberately not labelled. Replaces any existing
    record for the frame, same key as `set_label`."""
    labels = load_labels(path)
    labels = [lbl for lbl in labels
              if not (lbl["episode"] == episode and lbl["frame_idx"] == frame_idx)]
    labels.append({"episode": episode, "frame_idx": frame_idx, "seq": seq,
                   SKIP_KEY: reason})
    save_labels(labels, path)
    return [upgrade_record(r) for r in labels]


def remove_label(path: Path, episode: str, frame_idx: int) -> list[dict]:
    """Deletes the record entirely - the frame goes back to "never
    labelled", which is not the same as an empty-box negative."""
    labels = load_labels(path)
    labels = [lbl for lbl in labels
              if not (lbl["episode"] == episode and lbl["frame_idx"] == frame_idx)]
    save_labels(labels, path)
    return [upgrade_record(r) for r in labels]
