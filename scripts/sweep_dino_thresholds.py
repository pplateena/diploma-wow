#!/usr/bin/env python3
"""Sweep DinoRingDetector's score_threshold / region_threshold against real
labels, cheaply - the same methodology used for the 2026-08-08
region_threshold-only sweep (docs/devlog.md), extended to also cover
score_threshold (never swept before, see dino_head.py's DEFAULT_REGION_
THRESHOLD comment) and to measure false positives on genuine "no ring
visible" labels, not just position/size error on gold-ring ones.

Ground truth is gold-only (`gold_only_labels`) - a saved label boxes
whichever ring was on screen, but the detector only tracks gold, so an
unfiltered blue-ring label would score as a wrong answer for a correct
prediction (caught 2026-08-16: 70/98 real labels are blue).

Expensive part (DINOv2 forward passes) runs once per unique labeled frame,
cached in memory; the pure `score_patches` re-scoring across every
(score_threshold, region_threshold) pair is cheap, so this stays a
few-minute experiment even across every episode's labels at once.

Usage:
.venv/bin/python scripts/sweep_dino_thresholds.py \\
    --labels data/labels/ring_bboxes.json --centroids data/labels/dino_centroids.npz
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from transformers import AutoImageProcessor, AutoModel

from mountnav.perception.dino_head import (
    DEFAULT_GRID_TARGET, MODEL_NAME, default_device, extract_patch_grid, gold_only_labels,
    load_centroids, score_patches,
)
from mountnav.recorder.writer import read_episode


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=Path("data/labels/ring_bboxes.json"))
    ap.add_argument("--centroids", type=Path, default=Path("data/labels/dino_centroids.npz"))
    ap.add_argument("--score-thresholds", type=float, nargs="+",
                     default=[0.0, 0.1, 0.15, 0.2, 0.25, 0.3])
    ap.add_argument("--region-thresholds", type=float, nargs="+",
                     default=[0.1, 0.15, 0.2, 0.25, 0.3, 0.35])
    args = ap.parse_args()

    all_labels = gold_only_labels(json.loads(args.labels.read_text()))
    gold_labels = [lbl for lbl in all_labels if lbl["bbox"] is not None]
    no_ring_labels = [lbl for lbl in all_labels if lbl["bbox"] is None]
    n_episodes = len({lbl["episode"] for lbl in gold_labels + no_ring_labels})
    print(f"{len(gold_labels)} gold-ring labels, {len(no_ring_labels)} no-ring labels, "
          f"{n_episodes} episode(s)")
    if not gold_labels:
        raise SystemExit("no gold-ring labels to sweep against")

    positive_centroid, negative_centroid = load_centroids(args.centroids)
    positive_centroid, negative_centroid = _unit(positive_centroid), _unit(negative_centroid)

    device = default_device()
    print(f"loading {MODEL_NAME} (frozen, {device}) ...")
    processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
    model = AutoModel.from_pretrained(MODEL_NAME).to(device)
    model.eval()

    episode_cache: dict[str, tuple] = {}
    frame_cache: dict[tuple[str, int], tuple] = {}  # -> (patches, gh, gw, w, h)
    for lbl in gold_labels + no_ring_labels:
        key = (lbl["episode"], lbl["frame_idx"])
        if key in frame_cache:
            continue
        ep = lbl["episode"]
        if ep not in episode_cache:
            episode_cache[ep] = read_episode(Path(ep))
        _, frames, _ = episode_cache[ep]
        h, w = frames.shape[1:3]
        patches, gh, gw = extract_patch_grid(model, processor, frames[lbl["frame_idx"]],
                                              DEFAULT_GRID_TARGET)
        frame_cache[key] = (patches, gh, gw, w, h)
    print(f"cached {len(frame_cache)} unique frames - sweeping "
          f"{len(args.score_thresholds) * len(args.region_thresholds)} threshold pairs")

    header = (f"{'score_th':>9} {'region_th':>10} {'mean_pos':>9} {'median_pos':>11} "
              f"{'mean|size|':>11} {'n_missed':>9} {'fp_rate':>8}")
    print(header)
    print("-" * len(header))
    for st in args.score_thresholds:
        for rt in args.region_thresholds:
            pos_errs, size_errs = [], []
            n_missed = 0
            for lbl in gold_labels:
                patches, gh, gw, w, h = frame_cache[(lbl["episode"], lbl["frame_idx"])]
                target_uv, target_scale, _ = score_patches(
                    patches, gh, gw, w, h, positive_centroid, negative_centroid, st, rt)
                if target_uv is None:
                    n_missed += 1
                    continue
                u0, v0, u1, v1 = lbl["bbox"]
                gt_center = ((u0 + u1) / 2, (v0 + v1) / 2)
                gt_area_px = abs(u1 - u0) * (w / 2) * abs(v1 - v0) * (h / 2)
                dx = (target_uv[0] - gt_center[0]) * (w / 2)
                dy = (target_uv[1] - gt_center[1]) * (h / 2)
                pos_errs.append(math.hypot(dx, dy))
                if gt_area_px > 0:
                    gt_radius_px = math.sqrt(gt_area_px / math.pi)
                    size_errs.append(abs(math.exp(target_scale) - gt_radius_px))

            n_fp = 0
            for lbl in no_ring_labels:
                patches, gh, gw, w, h = frame_cache[(lbl["episode"], lbl["frame_idx"])]
                target_uv, _, _ = score_patches(
                    patches, gh, gw, w, h, positive_centroid, negative_centroid, st, rt)
                if target_uv is not None:
                    n_fp += 1
            fp_rate = n_fp / len(no_ring_labels) if no_ring_labels else float("nan")

            mean_pos = sum(pos_errs) / len(pos_errs) if pos_errs else float("nan")
            median_pos = float(np.median(pos_errs)) if pos_errs else float("nan")
            mean_size = sum(size_errs) / len(size_errs) if size_errs else float("nan")
            print(f"{st:9.2f} {rt:10.2f} {mean_pos:9.1f} {median_pos:11.1f} "
                  f"{mean_size:11.1f} {n_missed:9d} {fp_rate:8.2f}")


if __name__ == "__main__":
    main()
