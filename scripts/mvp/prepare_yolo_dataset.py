#!/usr/bin/env python3
"""Build an Ultralytics-format dataset from the same manual labels the
DINO trained head (`scripts/train_dino_head.py`) uses - the supervisor-
requested YOLO comparison (docs/devlog.md, 2026-08-21) needs to run on
*the same labels*, not a re-labeled set, for the comparison to mean
anything.

Layout written under `--out` (default `data/yolo/`):

    images/train/<episode>_<frame_idx>.jpg
    images/val/<episode>_<frame_idx>.jpg
    labels/train/<episode>_<frame_idx>.txt   # YOLO format: "0 cx cy w h", normalized [0,1]
    labels/val/<episode>_<frame_idx>.txt
    data.yaml

Single class, "ring". Split by the exact same `HOLDOUT_EPISODES` as
`scripts/train_dino_head.py` (val = holdout) so this detector's held-out
numbers are directly comparable to that script's holdout table, not just
"some other split."

Per-label handling (2026-08-21: there is no "blue/next-checkpoint ring"
class here - every bbox label is the current checkpoint, confirmed with
the user; an earlier gold/blue hue split existed and was removed, see
`mountnav.perception.dino_head`'s removed `GOLD_HUE_MAX` note - it was a
sampling bug, not a real second ring type):
  - bbox present -> one YOLO box, class 0.
  - `bbox is None` ("no ring visible") -> image included, empty label file
    (background - teaches the negative class).

Usage:
    .venv/bin/python scripts/prepare_yolo_dataset.py
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from PIL import Image

from mountnav.recorder.writer import read_episode

# Must match scripts/train_dino_head.py's HOLDOUT_EPISODES exactly - the
# whole point is a holdout table comparable to the DINO trained head's.
HOLDOUT_EPISODES = {
    "data/episodes/run5", "data/episodes/run10", "data/episodes/run15", "data/episodes/run20",
}
CLASS_NAME = "ring"


def _bbox_to_yolo_xywh(bbox: list[float]) -> tuple[float, float, float, float]:
    """[-1, 1]-normalized (u0, v0, u1, v1), origin center -> YOLO's
    [0, 1]-normalized (cx, cy, w, h), origin top-left."""
    u0, v0, u1, v1 = bbox
    x0, x1 = sorted(((u0 + 1) / 2, (u1 + 1) / 2))
    y0, y1 = sorted(((v0 + 1) / 2, (v1 + 1) / 2))
    return (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=Path("data/labels/mvp/ring_bboxes.json"))
    ap.add_argument("--out", type=Path, default=Path("data/yolo"))
    ap.add_argument("--jpeg-quality", type=int, default=95)
    args = ap.parse_args()

    all_labels = json.loads(args.labels.read_text())

    if args.out.exists():
        shutil.rmtree(args.out)
    for split in ("train", "val"):
        (args.out / "images" / split).mkdir(parents=True, exist_ok=True)
        (args.out / "labels" / split).mkdir(parents=True, exist_ok=True)

    episode_cache: dict = {}
    counts = {"train": {"ring": 0, "no_ring": 0}, "val": {"ring": 0, "no_ring": 0}}

    for lbl in all_labels:
        episode, frame_idx = lbl["episode"], lbl["frame_idx"]
        split = "val" if episode in HOLDOUT_EPISODES else "train"

        if episode not in episode_cache:
            episode_cache[episode] = read_episode(Path(episode))
        _, frames, _ = episode_cache[episode]

        stem = f"{Path(episode).name}_{frame_idx}"
        img = Image.fromarray(frames[frame_idx])
        img.save(args.out / "images" / split / f"{stem}.jpg", quality=args.jpeg_quality)

        label_path = args.out / "labels" / split / f"{stem}.txt"
        if lbl["bbox"] is not None:
            cx, cy, w, h = _bbox_to_yolo_xywh(lbl["bbox"])
            label_path.write_text(f"0 {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}\n")
            counts[split]["ring"] += 1
        else:
            label_path.write_text("")  # background: no ring visible -> no boxes
            counts[split]["no_ring"] += 1

    (args.out / "data.yaml").write_text(
        f"path: {args.out.resolve()}\n"
        f"train: images/train\n"
        f"val: images/val\n"
        f"names:\n  0: {CLASS_NAME}\n"
    )

    for split in ("train", "val"):
        c = counts[split]
        print(f"{split}: {c['ring'] + c['no_ring']} images "
              f"({c['ring']} ring boxes, {c['no_ring']} no-ring background)")
    print(f"wrote dataset -> {args.out} (data.yaml -> {args.out / 'data.yaml'})")


if __name__ == "__main__":
    main()
