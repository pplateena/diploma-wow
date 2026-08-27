#!/usr/bin/env python3
"""Cache detector outputs over recorded episodes for policy training.

One JSONL per episode in `data/policy_cache/<stage>/<episode>.jsonl`, one
line per frame. The cache belongs to the stage whose detectors produced it.

**Format v2 (2026-08-23)** — box extents added:

    {"frame_idx", "yolo": [[u, v, conf, w, h], ...],
                  "head": [u, v, conf, scale] | null}

v1 wrote 3-element YOLO entries and a 3-element head entry. The extra
columns are *appended*, so v1 caches still load (everything downstream
reads `b[0:3]`) — but nested-box de-duplication
(`mountnav.perception.boxes`) needs `w`/`h` and silently no-ops without
them, so re-run this to get it.

Superset on purpose: ALL YOLO boxes above a low floor (so top-k slots, the
fusion threshold, and the de-dup threshold stay sweepable without
re-running the GPU), un-de-duplicated (that decision belongs to the
feature builder, not the cache), and the trained head on EVERY frame (not
just YOLO misses) — the feature builder
(`mountnav.policy.features.fuse_detection`) applies the live
FallbackDetector's fusion logic at train time, so train/live input
distributions match, including the detectors' mistakes.

Same weights the user flies with: yolo_nano_full.pt + dino_mlp_full.pt.

Usage:
.venv/bin/python scripts/cache_detections.py run1 run2 run3 run4 run5
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

from mountnav.perception.dino_head import default_device
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame
from mountnav.stages import default_stage, model_path, stage_dir

CACHE_FLOOR_CONF = 0.10  # keep candidates below the live 0.25 so fusion stays sweepable


def yolo_boxes(model, image, device: str) -> list[list[float]]:
    """[u, v, conf, w, h] per box — same normalization as
    `YoloRingDetector.all_boxes`: center and extents in the project's
    [-1, 1]-span screen scale."""
    h, w = image.shape[:2]
    result = model.predict(image, conf=CACHE_FLOOR_CONF, verbose=False, device=device)[0]
    boxes = []
    for i in range(len(result.boxes)):
        x1, y1, x2, y2 = (float(v) for v in result.boxes.xyxy[i])
        boxes.append([((x1 + x2) / 2 / w) * 2 - 1, ((y1 + y2) / 2 / h) * 2 - 1,
                      float(result.boxes.conf[i]), (x2 - x1) / w * 2, (y2 - y1) / h * 2])
    return sorted(boxes, key=lambda b: -b[2])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+", help="episode names under data/episodes/")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--stage", default=default_stage(),
                    help="project stage the detectors come from and the cache belongs to "
                         f"(default {default_stage()!r}); a cache is only meaningful next to "
                         "the detectors that produced it")
    ap.add_argument("--out-dir", type=Path, default=None,
                    help="default: data/policy_cache/<stage>/")
    ap.add_argument("--yolo-weights", type=Path, default=None)
    ap.add_argument("--head-weights", type=Path, default=None)
    args = ap.parse_args()
    if args.out_dir is None:
        args.out_dir = stage_dir("policy_cache", args.stage)
    if args.yolo_weights is None:
        args.yolo_weights = model_path("yolo_nano_full.pt", args.stage)
    if args.head_weights is None:
        args.head_weights = model_path("dino_mlp_full.pt", args.stage)

    from ultralytics import YOLO  # deferred, like yolo_head.py

    device = default_device()
    yolo = YOLO(str(args.yolo_weights))
    yolo.to(device)
    head_detector = TrainedHeadDetector(load_head(args.head_weights), device=device)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    for name in args.episodes:
        ep = args.episodes_root / name
        out = args.out_dir / f"{name}.jsonl"
        _, frames, ticks = read_episode(ep)
        t0 = time.perf_counter()
        with open(out, "w") as f:
            for i in range(len(ticks)):
                image = frames[i]
                boxes = yolo_boxes(yolo, image, device)
                frame = Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick,
                              image=image, telem=ticks[i].telem)
                head_p = head_detector.detect(frame)
                head = (None if head_p.target_uv is None
                        else [head_p.target_uv[0], head_p.target_uv[1],
                              head_p.target_visible_p, head_p.target_scale])
                f.write(json.dumps({"frame_idx": i, "yolo": boxes, "head": head}) + "\n")
        dt = time.perf_counter() - t0
        print(f"{name}: {len(ticks)} frames -> {out}  ({dt:.1f}s, {dt / len(ticks) * 1000:.1f}ms/frame)")


if __name__ == "__main__":
    main()
