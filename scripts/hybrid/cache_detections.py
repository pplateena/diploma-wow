#!/usr/bin/env python3
"""Cache **two-class** detector outputs for policy training (cache v3).

One JSONL per episode in `data/policy_cache/<stage>/<episode>.jsonl`:

    {"frame_idx": i,
     "yolo": [[u, v, conf, w, h, cls], ...],
     "head_current": [u, v, conf, scale] | null,
     "head_next":    [u, v, conf, scale] | null}

Differences from v2 (`scripts/cache_detections.py`, the mvp pipeline):

- every YOLO box carries its **class name**, appended sixth so v2 readers
  that unpack five fields keep working;
- there are **two head slots**, one per class, because the hybrid stage
  trains one DINOv2 head per ring class - a single fused `head` would throw
  away exactly the distinction the stage exists to make.

`head` is still written as an alias of `head_current` so a v2 consumer
loads this file without knowing v3 exists.

Superset on purpose, same as v2: every box above a low floor, no
de-duplication (that belongs to the feature builder, where the threshold
stays sweepable), and both heads on every frame regardless of what YOLO
found - so training features match the live input distribution including
the detectors' mistakes.

Usage:
    .venv/bin/python scripts/hybrid/cache_detections.py run21 run22 run23 run24 run25
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from mountnav.perception.dino_head import default_device
from mountnav.perception.trained_head import (
    TrainedHeadDetector, detect_shared, load_head)
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.schemas import Frame
from mountnav.recorder.writer import read_episode
from mountnav.stages import model_path, stage_dir
from mountnav.viewer.labels_io import CLASSES, CURRENT

CACHE_FLOOR_CONF = 0.10  # below the live 0.25 so fusion stays sweepable


def _weights_id(path: Path) -> dict:
    """Name plus content hash - a name alone cannot tell a promoted
    `yolo_2class.pt` from the next thing promoted over it."""
    if not path.exists():
        return {"name": str(path), "md5": None}
    return {"name": path.name,
            "md5": hashlib.md5(path.read_bytes()).hexdigest()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--yolo-weights", type=Path, default=None)
    args = ap.parse_args()

    out_dir = args.out_dir or stage_dir("policy_cache", args.stage)
    yolo_weights = args.yolo_weights or model_path("yolo_2class.pt", args.stage)
    device = default_device()

    # target_class=None: the cache is a superset, so it keeps every class;
    # class filtering is the *decision* path's job, not the cache's
    yolo = YoloRingDetector(yolo_weights, device=device, target_class=None)
    heads = {}
    for cls in CLASSES:
        path = model_path(f"dino_head_{cls}.pt", args.stage)
        if path.exists():
            heads[cls] = TrainedHeadDetector(load_head(path), device=device)
        else:
            print(f"note: no head for {cls!r} at {path} - that slot will be null")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"stage {args.stage!r}: yolo={yolo_weights.name} "
          f"classes={list(yolo.names.values())} heads={list(heads)}")

    # Which detectors produced this cache, recorded next to it. Until now the
    # only evidence tying a cache to its weights was file mtime ordering,
    # which is exactly the "what was this trained on" question the stage
    # layout exists to keep answerable. A sidecar rather than a header line
    # in the .jsonl, so every existing reader is untouched.
    provenance = {
        "stage": args.stage,
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "yolo": _weights_id(yolo_weights),
        "heads": {cls: _weights_id(model_path(f"dino_head_{cls}.pt", args.stage))
                  for cls in heads},
        "conf_floor": CACHE_FLOOR_CONF,
        "format": "v3 (boxes carry a class; head_current/head_next slots)",
    }

    for name in args.episodes:
        _manifest, frames, ticks = read_episode(args.episodes_root / name)
        out = out_dir / f"{name}.jsonl"
        t0 = time.perf_counter()
        with open(out, "w") as f:
            for i in range(len(ticks)):
                frame = Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick,
                              image=frames[i], telem=ticks[i].telem)
                boxes = [list(b) for b in yolo.all_boxes(frame, conf_floor=CACHE_FLOOR_CONF)]
                row: dict = {"frame_idx": i, "yolo": boxes}
                # ONE backbone pass for both heads - they score the same
                # patch grid, and running detect() per head ran DINOv2 twice
                # for an identical extraction (measured 2026-08-25: 10.8ms ->
                # 5.8ms for the pair, bit-identical output)
                for cls, p in detect_shared(heads, frame).items():
                    row[f"head_{cls}"] = (None if p.target_uv is None else
                                          [p.target_uv[0], p.target_uv[1],
                                           p.target_visible_p, p.target_scale])
                # v2 alias so an older consumer still loads this file
                row["head"] = row.get(f"head_{CURRENT}")
                f.write(json.dumps(row) + "\n")
        dt = time.perf_counter() - t0
        (out_dir / f"{name}.meta.json").write_text(
            json.dumps({**provenance, "episode": name, "frames": len(ticks)}, indent=2))
        print(f"{name}: {len(ticks)} frames -> {out}  "
              f"({dt:.1f}s, {dt / len(ticks) * 1000:.1f}ms/frame)")


if __name__ == "__main__":
    main()
