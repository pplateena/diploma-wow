#!/usr/bin/env python3
"""Build a **two-class** Ultralytics dataset from a stage's labels.

    0: ring_current    the checkpoint to fly through now
    1: ring_next       the following one, when visible

Split by EPISODE, never by frame - PROJECT.md's own methodology ("frames
within a run are near-duplicates and will inflate metrics badly"). The val
split is the stage's declared holdout (`data/stages.json`), so it cannot
drift the way the two mvp scripts' hardcoded copies did.

**Holdout episodes are labelled on purpose.** They are the only way recall
on them can be measured; what must not happen is *training* on them, which
is this script's job to enforce (docs/LABELING.md, corrected 2026-08-23).

A frame labelled "no ring visible" is written with an empty label file -
background, teaching the negative class. A frame with only a `next` ring
still teaches "there is no current ring here", which is exactly the
distinction the mvp single-class set could not express.

Layout under `--out` (default `data/yolo/<stage>/`):

    images/{train,val}/<episode>_<frame_idx>.jpg
    labels/{train,val}/<episode>_<frame_idx>.txt   # "cls cx cy w h", normalized
    data.yaml

Usage:
    .venv/bin/python scripts/hybrid/prepare_yolo_dataset.py
"""
from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

from PIL import Image

from mountnav.recorder.writer import read_episode
from mountnav.stages import get_stage, labels_path
from mountnav.viewer.labels_io import CURRENT, NEXT, load_labels, trainable

#: Index is the YOLO class id - order is the contract with the trained
#: weights, so appending is safe and reordering is not.
CLASS_NAMES = {CURRENT: "ring_current", NEXT: "ring_next"}
CLASS_IDS = {CURRENT: 0, NEXT: 1}


def bbox_to_yolo_xywh(bbox: list[float]) -> tuple[float, float, float, float]:
    """[-1, 1]-normalized (u0, v0, u1, v1), origin center -> YOLO's
    [0, 1]-normalized (cx, cy, w, h), origin top-left."""
    u0, v0, u1, v1 = bbox
    x0, x1 = sorted(((u0 + 1) / 2, (u1 + 1) / 2))
    y0, y1 = sorted(((v0 + 1) / 2, (v1 + 1) / 2))
    return (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--out", type=Path, default=None, help="default: data/yolo/<stage>/")
    ap.add_argument("--jpeg-quality", type=int, default=95)
    ap.add_argument("--holdout", nargs="+", default=None,
                    help="val episodes, overriding the stage's declared holdout. "
                         "The stage holdout is `run20 run22 run4` — all CLEAN "
                         "runs — so with it every policy-flight label lands in "
                         "train and the val split cannot say anything about the "
                         "distribution the detector actually fails on. Use this "
                         "to hold out failure-distribution episodes instead; the "
                         "stage declaration stays the durable one")
    ap.add_argument("--oversample-both", type=int, default=1,
                    help="copies of each TRAIN frame containing both a current and a "
                         "next ring - the only frames that teach the two classes apart")
    ap.add_argument("--oversample-next-only", type=int, default=1,
                    help="copies of each TRAIN frame with a next ring and no current - "
                         "the scarcest composition and the shape of the live failure")
    args = ap.parse_args()

    stage = get_stage(args.stage)
    out = args.out or Path("data/yolo") / args.stage
    raw = load_labels(labels_path(args.stage))
    labels = trainable(raw)          # skipped frames are not data
    n_skipped = len(raw) - len(labels)
    if not labels:
        raise SystemExit(f"no labels in stage {args.stage!r}")

    if out.exists():
        shutil.rmtree(out)
    for split in ("train", "val"):
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)

    holdout = set(args.holdout) if args.holdout else set(stage.holdout)
    if args.holdout:
        print(f"holdout OVERRIDE: {sorted(holdout)} (stage declares "
              f"{sorted(stage.holdout)})")
    episode_cache: dict[str, tuple] = {}
    counts: dict[str, Counter] = {"train": Counter(), "val": Counter()}

    for lbl in labels:
        episode, frame_idx = lbl["episode"], lbl["frame_idx"]
        split = "val" if Path(episode).name in holdout else "train"
        if episode not in episode_cache:
            episode_cache[episode] = read_episode(Path(episode))
        _manifest, frames, _ticks = episode_cache[episode]

        stem = f"{Path(episode).name}_{frame_idx}"
        lines = []
        present: Counter = Counter()          # boxes per class, not frames
        for box in lbl["boxes"]:
            cls = box.get("cls", CURRENT)
            if cls not in CLASS_IDS:
                continue
            cx, cy, bw, bh = bbox_to_yolo_xywh(box["bbox"])
            lines.append(f"{CLASS_IDS[cls]} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
            present[cls] += 1

        # Oversampling: duplicate the frame under distinct stems. Ultralytics
        # has no per-image loss weight, so repeating a file in the directory
        # is the available lever. TRAIN ONLY - duplicating a val frame would
        # weight the metric instead of the loss, which measures nothing.
        copies = 1
        if split == "train":
            if CURRENT in present and NEXT in present:
                copies = max(1, args.oversample_both)
            elif NEXT in present and CURRENT not in present:
                copies = max(1, args.oversample_next_only)

        for k in range(copies):
            name = stem if k == 0 else f"{stem}_dup{k}"
            Image.fromarray(frames[frame_idx]).save(
                out / "images" / split / f"{name}.jpg", quality=args.jpeg_quality)
            (out / "labels" / split / f"{name}.txt").write_text("\n".join(lines))
        for cls, n_boxes in present.items():
            counts[split][cls] += n_boxes * copies
        if not lines:
            counts[split]["no_ring"] += copies

    names = "\n".join(f"  {CLASS_IDS[c]}: {CLASS_NAMES[c]}" for c in (CURRENT, NEXT))
    (out / "data.yaml").write_text(
        f"path: {out.resolve()}\ntrain: images/train\nval: images/val\n"
        f"nc: {len(CLASS_IDS)}\nnames:\n{names}\n"
    )

    for split in ("train", "val"):
        c = counts[split]
        n_img = len(list((out / "images" / split).glob("*.jpg")))
        print(f"{split:5s}: {n_img:4d} images  "
              f"{c[CURRENT]:4d} current  {c[NEXT]:4d} next  {c['no_ring']:3d} no-ring")
    if n_skipped:
        print(f"excluded {n_skipped} skipped frames (not negatives)")
    print(f"wrote dataset -> {out}  (data.yaml -> {out / 'data.yaml'})")
    if not counts["val"]:
        print("!! val split is empty - no labelled frames on the holdout episodes "
              f"({', '.join(stage.holdout)}); nothing to measure recall against")


if __name__ == "__main__":
    main()
