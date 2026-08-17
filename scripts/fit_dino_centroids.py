#!/usr/bin/env python3
"""Fit DINOv2 positive/negative centroids from manually-labeled gold ring
crops (PROJECT.md Phase 5, compressed - see src/mountnav/perception/
dino_head.py's module docstring for the full context). Produces the .npz
file `DinoRingDetector` loads; no training loop, just averaging frozen
patch embeddings - the simplest possible classifier over frozen features.

For each gold-labeled frame: one DINOv2 forward pass over the whole frame
(same grid config the detector itself uses at inference - consistency
matters for a nearest-centroid approach to make sense at all), classify
grid patches as positive (center falls inside the labeled bbox) or
negative (clearly outside it, with a margin buffer around the bbox
excluded as ambiguous - see `classify_patches_by_bbox`). Average across
every labeled frame.

Slow: ~1s/frame on CPU (see dino_head.py's docstring) - expect this to
take roughly as many seconds as there are gold labels.

Usage:
.venv/bin/python scripts/fit_dino_centroids.py \\
    --labels data/labels/ring_bboxes.json --out data/labels/dino_centroids.npz
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from transformers import AutoImageProcessor, AutoModel

from mountnav.perception.dino_head import (
    DEFAULT_GRID_TARGET, GOLD_HUE_MAX, MODEL_NAME, classify_patches_by_bbox, default_device,
    extract_patch_grid,
)
from mountnav.recorder.writer import read_episode


def _bbox_to_px(bbox: list[float], w: int, h: int) -> tuple[float, float, float, float]:
    u0, v0, u1, v1 = bbox
    x0, x1 = sorted((u0 * (w / 2) + w / 2, u1 * (w / 2) + w / 2))
    y0, y1 = sorted((v0 * (h / 2) + h / 2, v1 * (h / 2) + h / 2))
    return x0, y0, x1, y1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=Path("data/labels/ring_bboxes.json"))
    ap.add_argument("--out", type=Path, default=Path("data/labels/dino_centroids.npz"))
    ap.add_argument("--gold-hue-max", type=float, default=GOLD_HUE_MAX,
                     help="hsv_estimate hue below this = gold/current-checkpoint (vs. blue/next)")
    ap.add_argument("--include-blue-as-negative", action="store_true",
                     help="also feed blue/next-checkpoint ring patches into the negative "
                          "centroid as hard negatives - same ring shape, wrong color, so "
                          "they're the most informative negative example available and cost "
                          "nothing new to collect (2026-08-16: 70 already-labeled blue frames "
                          "sat unused). Not the default yet - compare against a plain fit "
                          "before trusting it (scripts/sweep_dino_thresholds.py).")
    args = ap.parse_args()

    all_labels = json.loads(args.labels.read_text())
    gold = [lbl for lbl in all_labels
            if lbl["bbox"] is not None and lbl["hsv_estimate"][0] < args.gold_hue_max]
    print(f"{len(gold)} gold-labeled frames")
    if len(gold) < 4:
        raise SystemExit("too few gold labels to fit centroids meaningfully")

    blue = []
    if args.include_blue_as_negative:
        blue = [lbl for lbl in all_labels
                if lbl["bbox"] is not None and lbl["hsv_estimate"][0] >= args.gold_hue_max]
        print(f"{len(blue)} blue-labeled frames -> hard negatives")

    device = default_device()
    print(f"loading {MODEL_NAME} (frozen, {device}) ...")
    processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
    model = AutoModel.from_pretrained(MODEL_NAME).to(device)
    model.eval()

    episode_cache: dict[str, tuple] = {}
    positive_embeddings: list[np.ndarray] = []
    negative_embeddings: list[np.ndarray] = []

    for i, lbl in enumerate(gold):
        ep = lbl["episode"]
        if ep not in episode_cache:
            episode_cache[ep] = read_episode(Path(ep))
        _, frames, _ = episode_cache[ep]
        h, w = frames.shape[1:3]
        image = frames[lbl["frame_idx"]]

        patches, gh, gw = extract_patch_grid(model, processor, image, DEFAULT_GRID_TARGET)
        bbox_px = _bbox_to_px(lbl["bbox"], w, h)
        pos_idx, neg_idx = classify_patches_by_bbox(bbox_px, gh, gw, w, h)
        positive_embeddings.extend(patches[pos_idx])
        negative_embeddings.extend(patches[neg_idx])
        print(f"  [{i + 1}/{len(gold)}] {ep} frame_idx={lbl['frame_idx']}: "
              f"{len(pos_idx)} positive, {len(neg_idx)} negative patches")

    for i, lbl in enumerate(blue):
        ep = lbl["episode"]
        if ep not in episode_cache:
            episode_cache[ep] = read_episode(Path(ep))
        _, frames, _ = episode_cache[ep]
        h, w = frames.shape[1:3]
        image = frames[lbl["frame_idx"]]

        patches, gh, gw = extract_patch_grid(model, processor, image, DEFAULT_GRID_TARGET)
        bbox_px = _bbox_to_px(lbl["bbox"], w, h)
        ring_idx, _ = classify_patches_by_bbox(bbox_px, gh, gw, w, h)  # inside the blue ring itself
        negative_embeddings.extend(patches[ring_idx])
        print(f"  [blue {i + 1}/{len(blue)}] {ep} frame_idx={lbl['frame_idx']}: "
              f"{len(ring_idx)} hard-negative patches")

    positive_centroid = np.mean(positive_embeddings, axis=0)
    negative_centroid = np.mean(negative_embeddings, axis=0)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(args.out, positive_centroid=positive_centroid, negative_centroid=negative_centroid)
    print(f"\nfit from {len(positive_embeddings)} positive / {len(negative_embeddings)} "
          f"negative patch embeddings -> {args.out}")


if __name__ == "__main__":
    main()
