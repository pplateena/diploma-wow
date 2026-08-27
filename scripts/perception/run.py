#!/usr/bin/env python3
"""Run perception_v2 stage 1->2 over episodes and record raw Observations.

This replaces the v1 detection cache (`scripts/hybrid/cache_detections.py`),
which stored a MIX of stages - YOLO boxes raw alongside the head's already
localised `[u, v, conf, scale]` - so a cached row could only ever be
re-thresholded upward. Two measured consequences of that mix:

- the low end of the DINO threshold sweep (0.5/0.7) was unreachable and had to
  be recomputed from frames;
- the YOLO conf floor of 0.10 kept a mean of 1.3 boxes/frame out of 38.2 the
  model emits, discarding ~97% of the evidence before any decision saw it.

What lands here is stage 2 only: every box the detector emits at the loosest
settings it accepts, and the FULL patch score grid per head. Any threshold,
any selection rule, any fusion can then be evaluated offline forever without
touching a GPU again.

    .venv/bin/python -u scripts/perception/run.py run21 run22
    .venv/bin/python -u scripts/perception/run.py --all-cached

Output, one directory per episode under `data/observations/<stage>/`:

    observations.jsonl   boxes, preprocess, latency, losses, grid row indices
    grids.f32            (n_rows, gh*gw) float32 memmap of raw scores
    grids.json           grid shape and row order
    meta.json            weights identity + config provenance
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from mountnav.perception.dino_head import default_device
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.perception_v2.config import PROVENANCE, PerceptionConfig
from mountnav.perception_v2.observe import Observer
from mountnav.perception_v2.record import ObservationWriter
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame
from mountnav.stages import model_path

CLASSES = ("current", "next")


def _weights_id(path: Path) -> dict:
    if not path.exists():
        return {"name": path.name, "md5": None}
    return {"name": path.name,
            "md5": hashlib.md5(path.read_bytes()).hexdigest()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--all-cached", action="store_true",
                    help="every episode that has a v1 detection cache")
    ap.add_argument("--labelled", action="store_true",
                    help="only episodes carrying ground-truth labels — the set "
                         "the frozen failure metric is scored on, so it is what "
                         "the decision stage actually needs")
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/hybrid/ring_bboxes.json"))
    ap.add_argument("--labelled-frames-only", action="store_true",
                    help="observe ONLY the frames that carry a label, not whole "
                         "episodes. 1158 frames instead of 62329, which is all "
                         "the frozen failure metric scores on. Rows stay "
                         "addressable by Frame.seq, so a partial episode is "
                         "read back exactly like a full one")
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--out-root", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=0, help="first N frames only")
    ap.add_argument("--force", action="store_true", help="redo existing")
    ap.add_argument("--yolo-weights", default="yolo/yolo_2class.pt",
                    help="relative to the stage's model dir — lets a candidate "
                         "detector be observed without overwriting the one the "
                         "existing checkpoints were trained against (their "
                         "provenance is md5-checked)")
    ap.add_argument("--head-template", default="heads/dino_head_{cls}.pt",
                    help="`{cls}` is substituted per class")
    ap.add_argument("--yolo-iou", type=float, default=None,
                    help="override the capture NMS setting - only for building "
                         "a like-for-like baseline against the v1 pipeline, "
                         "which cached at iou=0.7")
    args = ap.parse_args()

    names = list(args.episodes)
    if args.all_cached:
        v1 = Path("data/policy_cache") / args.stage
        names += sorted(p.stem for p in v1.glob("*.jsonl"))
    if args.labelled:
        labels = json.loads(args.labels.read_text())
        names += sorted({Path(r["episode"]).name for r in labels})
    wanted: dict[str, set[int]] = {}
    if args.labelled_frames_only:
        for r in json.loads(args.labels.read_text()):
            wanted.setdefault(Path(r["episode"]).name, set()).add(r["frame_idx"])
        names += sorted(wanted)
    names = sorted(set(names))
    if not names:
        raise SystemExit("no episodes given")

    out_root = args.out_root or Path("data/observations") / args.stage
    device = default_device()
    yolo_w = model_path(args.yolo_weights, args.stage)
    yolo = YoloRingDetector(yolo_w)
    heads, head_w = {}, {}
    for cls in CLASSES:
        p = model_path(args.head_template.format(cls=cls), args.stage)
        if p.exists():
            heads[cls] = TrainedHeadDetector(load_head(p), device=device)
            head_w[cls] = _weights_id(p)
        else:
            print(f"note: no head for {cls!r} at {p}")

    cfg = PerceptionConfig()
    if args.yolo_iou is not None:
        cfg = PerceptionConfig(yolo_conf=cfg.yolo_conf, yolo_iou=args.yolo_iou,
                               yolo_max_det=cfg.yolo_max_det)
    obs = Observer(yolo, heads, cfg)
    gh, gw = obs.grid_shape
    print(f"device={device}  grid={gh}x{gw}  classes={list(heads)}")
    print(f"config: conf={cfg.yolo_conf} iou={cfg.yolo_iou} max_det={cfg.yolo_max_det}")

    provenance = {
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stage": args.stage,
        "format": "perception_v2 stage-2 observations (raw boxes + full grids)",
        "yolo": _weights_id(yolo_w),
        "heads": head_w,
        "config": {k: getattr(cfg, k) for k in PROVENANCE},
        "config_provenance": {k: vars(v) for k, v in PROVENANCE.items()},
    }

    for name in names:
        ep = args.episodes_root / name
        out = out_root / name
        if out.exists() and not args.force:
            print(f"{name}: exists, skipping (--force to redo)")
            continue
        if not (ep / "frames.bin").exists():
            print(f"{name}: no frames.bin, skipping")
            continue

        _manifest, frames, ticks = read_episode(ep)
        idx = range(len(ticks))
        if args.labelled_frames_only:
            idx = sorted(i for i in wanted.get(name, ()) if i < len(ticks))
            if not idx:
                print(f"{name}: no labelled frames in range, skipping")
                continue
        idx = list(idx)
        if args.limit:
            idx = idx[:args.limit]
        n = len(idx)
        writer = ObservationWriter(out, gh=gh, gw=gw)
        t0 = time.perf_counter()
        n_boxes = 0
        try:
            for k, i in enumerate(idx):
                # np.array, NOT np.asarray: a memmap slice is a VIEW, so the
                # 6 MB disk read would otherwise happen inside the first
                # detector call and be recorded as its latency (measured
                # 2026-08-25: yolo appeared to cost 45ms instead of ~6ms)
                frame = Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick,
                              image=np.array(frames[i]), telem=ticks[i].telem)
                o = obs.observe(frame)
                n_boxes += len(o.boxes)
                writer.write(o)
                if k and k % 500 == 0:
                    print(f"  {name}: {k}/{n}", flush=True)
        finally:
            meta = writer.close()
        dt = time.perf_counter() - t0
        (out / "meta.json").write_text(json.dumps(
            {**provenance, "episode": name, "frames": n,
             "mean_boxes_per_frame": n_boxes / max(n, 1)}, indent=2))
        size = sum(f.stat().st_size for f in out.iterdir()) / 1e6
        print(f"{name}: {n} frames, {n_boxes/max(n,1):.1f} boxes/frame, "
              f"{meta['n_rows']} grids -> {out}  "
              f"({dt:.1f}s, {dt/max(n,1)*1000:.1f}ms/frame, {size:.1f} MB)")


if __name__ == "__main__":
    main()
