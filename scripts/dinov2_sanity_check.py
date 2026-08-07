#!/usr/bin/env python3
"""Frozen DINOv2 domain-gap sanity check (see docs/devlog.md, 2026-08-07).

Before sinking effort into a real training pipeline for D1's frozen-
backbone + small-head plan, check the cheap thing first: does frozen
DINOv2 (pretrained on natural photos) even produce informative features on
WoW's stylized rendering? If ring-crops and background-crops don't
separate at all in embedding space, the whole plan needs rethinking before
any head gets trained on top of it, not after.

Uses `data/labels/ring_bboxes.json`'s gold (current-checkpoint) labels as
positive crops, matched-size random non-overlapping crops from the same
frames as negatives, extracts frozen DINOv2 CLS embeddings for each
(`facebook/dinov2-small` via HuggingFace transformers - no fine-tuning),
and reports leave-one-out 1-NN classification accuracy plus within-class
vs. cross-class cosine similarity. No training happens here.

Depends on torch + transformers, installed ad hoc into .venv for this
check (not yet in pyproject.toml - that's the user's call once/if this
approach is adopted for real; pyproject.toml was mid-edit when this was
written, so left alone).

Usage:
.venv/bin/python scripts/dinov2_sanity_check.py --labels data/labels/ring_bboxes.json
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

from mountnav.recorder.writer import read_episode

_MODEL_NAME = "facebook/dinov2-small"
_CONTEXT_MARGIN = 0.2  # pad the crop by this fraction of bbox size for context


def _bbox_to_px(bbox: list[float], w: int, h: int) -> tuple[int, int, int, int]:
    u0, v0, u1, v1 = bbox
    x0, x1 = sorted(((u0 * (w / 2) + w / 2), (u1 * (w / 2) + w / 2)))
    y0, y1 = sorted(((v0 * (h / 2) + h / 2), (v1 * (h / 2) + h / 2)))
    bw, bh = x1 - x0, y1 - y0
    x0 -= bw * _CONTEXT_MARGIN
    x1 += bw * _CONTEXT_MARGIN
    y0 -= bh * _CONTEXT_MARGIN
    y1 += bh * _CONTEXT_MARGIN
    return (max(0, int(x0)), max(0, int(y0)), min(w, int(x1)), min(h, int(y1)))


def _overlaps(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1


def _random_negative_crop(w: int, h: int, crop_w: int, crop_h: int,
                           avoid: tuple[int, int, int, int], rng: random.Random,
                           max_tries: int = 50) -> tuple[int, int, int, int]:
    for _ in range(max_tries):
        x0 = rng.randint(0, max(0, w - crop_w))
        y0 = rng.randint(0, max(0, h - crop_h))
        box = (x0, y0, min(w, x0 + crop_w), min(h, y0 + crop_h))
        if not _overlaps(box, avoid):
            return box
    return box  # give up avoiding overlap after max_tries, still usable


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=Path("data/labels/ring_bboxes.json"))
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    all_labels = json.loads(args.labels.read_text())
    gold = [lbl for lbl in all_labels
            if lbl["bbox"] is not None and lbl["hsv_estimate"][0] < 40]
    print(f"{len(gold)} gold-labeled positive crops found")
    if len(gold) < 4:
        raise SystemExit("too few gold labels for a meaningful check")

    # cache episode frames so each is only loaded once
    episode_cache: dict[str, tuple] = {}

    positive_crops: list[Image.Image] = []
    negative_crops: list[Image.Image] = []

    for lbl in gold:
        ep = lbl["episode"]
        if ep not in episode_cache:
            episode_cache[ep] = read_episode(Path(ep))
        _, frames, _ = episode_cache[ep]
        h, w = frames.shape[1:3]
        image = frames[lbl["frame_idx"]]

        x0, y0, x1, y1 = _bbox_to_px(lbl["bbox"], w, h)
        if x1 <= x0 or y1 <= y0:
            continue
        positive_crops.append(Image.fromarray(image[y0:y1, x0:x1]))

        neg_box = _random_negative_crop(w, h, x1 - x0, y1 - y0, (x0, y0, x1, y1), rng)
        nx0, ny0, nx1, ny1 = neg_box
        negative_crops.append(Image.fromarray(image[ny0:ny1, nx0:nx1]))

    print(f"extracted {len(positive_crops)} positive / {len(negative_crops)} negative crops")
    print(f"loading {_MODEL_NAME} (frozen, CPU) ...")
    processor = AutoImageProcessor.from_pretrained(_MODEL_NAME)
    model = AutoModel.from_pretrained(_MODEL_NAME)
    model.eval()

    def embed(images: list[Image.Image]) -> np.ndarray:
        inputs = processor(images=images, return_tensors="pt")
        with torch.no_grad():
            out = model(**inputs)
        return out.last_hidden_state[:, 0, :].numpy()  # CLS token

    pos_emb = embed(positive_crops)
    neg_emb = embed(negative_crops)
    all_emb = np.concatenate([pos_emb, neg_emb], axis=0)
    all_labels_arr = np.array([1] * len(pos_emb) + [0] * len(neg_emb))

    norm = all_emb / np.linalg.norm(all_emb, axis=1, keepdims=True)
    sim = norm @ norm.T
    np.fill_diagonal(sim, -np.inf)  # exclude self for leave-one-out NN

    nn_idx = sim.argmax(axis=1)
    nn_correct = (all_labels_arr[nn_idx] == all_labels_arr)
    accuracy = nn_correct.mean()

    pos_mask = all_labels_arr == 1
    within_pos = sim[np.ix_(pos_mask, pos_mask)]
    within_neg = sim[np.ix_(~pos_mask, ~pos_mask)]
    cross = sim[np.ix_(pos_mask, ~pos_mask)]
    mean_within = np.concatenate([within_pos[within_pos > -np.inf],
                                   within_neg[within_neg > -np.inf]]).mean()
    mean_cross = cross.mean()

    n = len(all_labels_arr)
    print(f"\nleave-one-out 1-NN accuracy: {accuracy:.2%}  (n={n}, chance ~= 50%)")
    print(f"mean within-class cosine similarity: {mean_within:.4f}")
    print(f"mean cross-class (ring vs. background) cosine similarity: {mean_cross:.4f}")
    print(f"separation (within - cross): {mean_within - mean_cross:.4f}")


if __name__ == "__main__":
    main()
