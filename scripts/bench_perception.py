#!/usr/bin/env python3
"""Measure perception latency and verify the fast paths don't move the
detections (2026-08-23).

Two optimizations are on trial here, both of which change the *numbers*
the trained heads were fit against and so must be checked, not assumed:

  --fast   GPU preprocessing instead of AutoImageProcessor's PIL path
           (measured 21.7ms of the head's 33.9ms was a 2MP CPU resize)
  --half   DINOv2 backbone in fp16 (10.2ms -> 5.2ms forward on the 3070)

Agreement is reported the way it matters downstream: how far the detected
`target_uv` moves (in normalized screen units - the policy's own input
scale) and whether detect/no-detect flips at all. A position shift well
under a patch cell (1/32 of the frame width ~ 0.06 uv) is noise; a
detect/no-detect flip is not.

Usage:
    .venv/bin/python scripts/bench_perception.py run21 --frames 200
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import torch

from mountnav.perception.dino_head import default_device
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame


def _sync(device: str) -> None:
    if device == "cuda":
        torch.cuda.synchronize()


def timed(fn, frames, device: str, warmup: int = 5):
    """(results, mean_ms, p95_ms) over `frames`, first `warmup` discarded."""
    out, ts = [], []
    for i, f in enumerate(frames):
        t = time.perf_counter()
        r = fn(f)
        _sync(device)
        dt = (time.perf_counter() - t) * 1000.0
        if i >= warmup:
            ts.append(dt)
        out.append(r)
    a = np.array(ts)
    return out, float(a.mean()), float(np.percentile(a, 95))


def compare(name: str, ref: list, alt: list) -> None:
    """Detection agreement between two runs over the same frames."""
    both = [(r, a) for r, a in zip(ref, alt) if r.target_uv and a.target_uv]
    flips = sum((r.target_uv is None) != (a.target_uv is None) for r, a in zip(ref, alt))
    if both:
        d = np.array([np.hypot(r.target_uv[0] - a.target_uv[0],
                               r.target_uv[1] - a.target_uv[1]) for r, a in both])
        dp = np.array([abs(r.target_visible_p - a.target_visible_p) for r, a in both])
        print(f"  {name}: uv shift mean {d.mean():.4f} p95 {np.percentile(d, 95):.4f} "
              f"max {d.max():.4f} | conf delta mean {dp.mean():.4f} max {dp.max():.4f} "
              f"| detect flips {flips}/{len(ref)}")
    else:
        print(f"  {name}: no overlapping detections | detect flips {flips}/{len(ref)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episode", help="episode name under data/episodes/")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--frames", type=int, default=200)
    ap.add_argument("--stride", type=int, default=7, help="sample every Nth frame")
    ap.add_argument("--head-weights", type=Path, default=Path("data/models/mvp/dino_mlp_full.pt"))
    ap.add_argument("--yolo-weights", type=Path, default=Path("data/models/mvp/yolo_nano_full.pt"))
    args = ap.parse_args()

    device = default_device()
    _, images, ticks = read_episode(args.episodes_root / args.episode)
    idx = list(range(0, len(ticks), args.stride))[:args.frames]
    frames = [Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick, image=images[i],
                    telem=ticks[i].telem) for i in idx]
    print(f"{args.episode}: {len(frames)} frames, {frames[0].image.shape}, device={device}\n")

    variants = {
        "baseline (PIL, fp32)": dict(fast=False, half=False),
        "fast (GPU prep, fp32)": dict(fast=True, half=False),
        "fast + half (fp16)": dict(fast=True, half=True),
    }
    results = {}
    for name, kw in variants.items():
        if kw["half"] and device != "cuda":
            continue
        det = TrainedHeadDetector(load_head(args.head_weights), device=device, **kw)
        res, mean, p95 = timed(det.detect, frames, device)
        results[name] = res
        print(f"head {name:24s}: {mean:6.2f}ms mean  {p95:6.2f}ms p95  "
              f"({sum(r.target_uv is not None for r in res)}/{len(res)} detections)")
        del det
        if device == "cuda":
            torch.cuda.empty_cache()

    print("\nagreement vs baseline:")
    ref = results["baseline (PIL, fp32)"]
    for name, res in results.items():
        if name != "baseline (PIL, fp32)":
            compare(name, ref, res)

    yolo = YoloRingDetector(args.yolo_weights, device=device)
    _, y_mean, y_p95 = timed(yolo.detect, frames, device)
    print(f"\nyolo (unchanged)              : {y_mean:6.2f}ms mean  {y_p95:6.2f}ms p95")


if __name__ == "__main__":
    main()
