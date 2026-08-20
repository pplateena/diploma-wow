#!/usr/bin/env python3
"""Train a linear/MLP head over frozen DINOv2 patch embeddings
(`mountnav.perception.trained_head`) - the real fix flagged repeatedly in
docs/devlog.md's 2026-08-16/18 entries: nearest-centroid's decision
boundary has a hard ceiling (even the most aggressive threshold only
reaches fp_rate 0.11 by giving up ~47% of real detections), and there's
finally enough label data (493 labels, 45 gold/56 no-ring/392 blue across
17 episodes) to train something sharper.

Held out by EPISODE, not by frame - PROJECT.md's own stated methodology
("validate on a held-out course, not a held-out frame split - frames
within a run are near-duplicates and will inflate metrics badly", §6
Phase 5). `HOLDOUT_EPISODES` below picks 4 episodes with decent gold *and*
no-ring coverage each, deliberately avoiding run1/run18 (12/17 of all 45
gold labels between them - holding out either would gut training data
that's already thin). This is a provisional split given how concentrated
gold labels currently are, not a permanent choice - revisit once more
gold labels exist across more episodes.

Training data: gold labels -> positive/negative patches via
`classify_patches_by_bbox` (same as scripts/fit_dino_centroids.py);
no-ring labels -> every patch in the frame is negative (the one class of
signal nearest-centroid's fit never used at the per-patch level - its
negative centroid only ever saw "outside a gold bbox," never a frame
with no ring anywhere). `--include-blue-as-negative` adds patches inside
labeled blue-ring boxes as hard negatives too, same flag philosophy as
fit_dino_centroids.py.

Usage:
.venv/bin/python scripts/train_dino_head.py --out data/labels/dino_head_linear.pt
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import torch
from transformers import AutoImageProcessor, AutoModel

from mountnav.perception.dino_head import (
    DEFAULT_GRID_TARGET, GOLD_HUE_MAX, MODEL_NAME, classify_patches_by_bbox, default_device,
    extract_patch_grid, localize_from_scores,
)
from mountnav.perception.trained_head import LinearHead, MlpHead, load_head, save_head
from mountnav.recorder.writer import read_episode

HOLDOUT_EPISODES = {
    "data/episodes/run5", "data/episodes/run10", "data/episodes/run15", "data/episodes/run20",
}


def _bbox_to_px(bbox: list[float], w: int, h: int) -> tuple[float, float, float, float]:
    u0, v0, u1, v1 = bbox
    x0, x1 = sorted((u0 * (w / 2) + w / 2, u1 * (w / 2) + w / 2))
    y0, y1 = sorted((v0 * (h / 2) + h / 2, v1 * (h / 2) + h / 2))
    return x0, y0, x1, y1


def _extract_cached(model, processor, episode_cache: dict, frame_cache: dict, episode: str,
                     frame_idx: int) -> tuple[np.ndarray, int, int, int, int]:
    key = (episode, frame_idx)
    if key in frame_cache:
        return frame_cache[key]
    if episode not in episode_cache:
        episode_cache[episode] = read_episode(Path(episode))
    _, frames, _ = episode_cache[episode]
    h, w = frames.shape[1:3]
    patches, gh, gw = extract_patch_grid(model, processor, frames[frame_idx], DEFAULT_GRID_TARGET)
    frame_cache[key] = (patches, gh, gw, w, h)
    return frame_cache[key]


def build_training_patches(labels: list[dict], model, processor, episode_cache: dict,
                            frame_cache: dict, include_blue_as_negative: bool
                            ) -> tuple[np.ndarray, np.ndarray]:
    """Returns (embeddings[N, dim], targets[N]) - targets are 0.0/1.0."""
    positive_embeddings: list[np.ndarray] = []
    negative_embeddings: list[np.ndarray] = []

    for lbl in labels:
        episode, frame_idx = lbl["episode"], lbl["frame_idx"]
        patches, gh, gw, w, h = _extract_cached(model, processor, episode_cache, frame_cache,
                                                 episode, frame_idx)
        if lbl["bbox"] is None:
            negative_embeddings.extend(patches)
            continue
        hue = lbl["hsv_estimate"][0] if lbl["hsv_estimate"] else None
        is_gold = hue is not None and hue < GOLD_HUE_MAX
        bbox_px = _bbox_to_px(lbl["bbox"], w, h)
        if is_gold:
            pos_idx, neg_idx = classify_patches_by_bbox(bbox_px, gh, gw, w, h)
            positive_embeddings.extend(patches[pos_idx])
            negative_embeddings.extend(patches[neg_idx])
        elif include_blue_as_negative:
            ring_idx, _ = classify_patches_by_bbox(bbox_px, gh, gw, w, h)
            negative_embeddings.extend(patches[ring_idx])

    x = np.stack(positive_embeddings + negative_embeddings).astype(np.float32)
    y = np.concatenate([np.ones(len(positive_embeddings), dtype=np.float32),
                         np.zeros(len(negative_embeddings), dtype=np.float32)])
    return x, y


def train_head(x: np.ndarray, y: np.ndarray, *, kind: str, hidden: int, epochs: int,
                lr: float, weight_decay: float, negative_ratio: float, seed: int,
                device: str) -> torch.nn.Module:
    """Undersamples negatives to `negative_ratio`:1 against the (much
    smaller) positive count instead of using a raw ~160:1 pos_weight -
    better-conditioned optimization for this little data than a huge
    class weight, standard practice for this level of imbalance."""
    rng = np.random.default_rng(seed)
    pos_idx = np.where(y == 1.0)[0]
    neg_idx = np.where(y == 0.0)[0]
    n_neg_keep = min(len(neg_idx), int(len(pos_idx) * negative_ratio))
    neg_keep = rng.choice(neg_idx, size=n_neg_keep, replace=False)
    keep = np.concatenate([pos_idx, neg_keep])
    rng.shuffle(keep)
    x_train, y_train = torch.from_numpy(x[keep]).to(device), torch.from_numpy(y[keep]).to(device)
    print(f"training on {len(pos_idx)} positive / {n_neg_keep} negative patches "
          f"(subsampled from {len(neg_idx)} available)")

    head = {"linear": LinearHead, "mlp": lambda dim: MlpHead(dim=dim, hidden=hidden)}[kind](
        dim=x.shape[1]
    ).to(device)
    optimizer = torch.optim.Adam(head.parameters(), lr=lr, weight_decay=weight_decay)
    pos_weight = torch.tensor(n_neg_keep / max(len(pos_idx), 1), device=device)
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    head.train()
    for epoch in range(epochs):
        optimizer.zero_grad()
        logits = head(x_train)
        loss = loss_fn(logits, y_train)
        loss.backward()
        optimizer.step()
        if epoch % max(1, epochs // 10) == 0 or epoch == epochs - 1:
            with torch.no_grad():
                acc = ((torch.sigmoid(logits) > 0.5).float() == y_train).float().mean().item()
            print(f"  epoch {epoch + 1}/{epochs}  loss={loss.item():.4f}  train_acc={acc:.3f}")
    head.eval()
    return head


def evaluate_on_holdout(holdout_gold: list[dict], holdout_no_ring: list[dict], head,
                         model, processor, episode_cache: dict, frame_cache: dict,
                         device: str, score_thresholds: list[float],
                         region_thresholds: list[float],
                         size_thresholds: list[float | None] = (None,)) -> None:
    """Same sweep methodology as scripts/sweep_dino_thresholds.py - cache
    forward passes once, re-score cheaply across threshold candidates -
    against episodes never seen during training."""
    cached_scores: dict[tuple[str, int], tuple[np.ndarray, int, int, int, int]] = {}
    for lbl in holdout_gold + holdout_no_ring:
        episode, frame_idx = lbl["episode"], lbl["frame_idx"]
        patches, gh, gw, w, h = _extract_cached(model, processor, episode_cache, frame_cache,
                                                 episode, frame_idx)
        with torch.no_grad():
            logits = head(torch.from_numpy(patches).to(device))
            score = torch.sigmoid(logits).cpu().numpy()
        cached_scores[(episode, frame_idx)] = (score, gh, gw, w, h)

    header = (f"{'score_th':>9} {'region_th':>10} {'size_th':>8} {'mean_pos':>9} "
              f"{'median_pos':>11} {'mean|size|':>11} {'n_missed':>9} {'fp_rate':>8}")
    print(header)
    print("-" * len(header))
    for st in score_thresholds:
        for rt in region_thresholds:
            for szt in size_thresholds:
                pos_errs, size_errs = [], []
                n_missed = 0
                for lbl in holdout_gold:
                    score, gh, gw, w, h = cached_scores[(lbl["episode"], lbl["frame_idx"])]
                    target_uv, target_scale, _ = localize_from_scores(
                        score, gh, gw, w, h, st, rt, szt)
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
                for lbl in holdout_no_ring:
                    score, gh, gw, w, h = cached_scores[(lbl["episode"], lbl["frame_idx"])]
                    target_uv, _, _ = localize_from_scores(score, gh, gw, w, h, st, rt, szt)
                    if target_uv is not None:
                        n_fp += 1
                fp_rate = n_fp / len(holdout_no_ring) if holdout_no_ring else float("nan")

                mean_pos = sum(pos_errs) / len(pos_errs) if pos_errs else float("nan")
                median_pos = float(np.median(pos_errs)) if pos_errs else float("nan")
                mean_size = sum(size_errs) / len(size_errs) if size_errs else float("nan")
                szt_str = f"{szt:.3f}" if szt is not None else "none"
                print(f"{st:9.2f} {rt:10.2f} {szt_str:>8} {mean_pos:9.1f} {median_pos:11.1f} "
                      f"{mean_size:11.1f} {n_missed:9d} {fp_rate:8.2f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=Path("data/labels/ring_bboxes.json"))
    ap.add_argument("--out", type=Path, default=Path("data/labels/dino_head_linear.pt"))
    ap.add_argument("--kind", choices=["linear", "mlp"], default="linear")
    ap.add_argument("--hidden", type=int, default=64, help="MlpHead only")
    ap.add_argument("--epochs", type=int, default=200)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--negative-ratio", type=float, default=30.0,
                     help="negatives kept per positive patch, subsampled")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--include-blue-as-negative", action="store_true")
    ap.add_argument("--score-thresholds", type=float, nargs="+",
                     default=[0.3, 0.4, 0.5, 0.6, 0.7, 0.8])
    ap.add_argument("--region-thresholds", type=float, nargs="+", default=[0.3, 0.4, 0.5])
    ap.add_argument("--size-thresholds", type=float, nargs="+", default=None,
                     help="trained-head only: stricter secondary threshold for the size "
                          "extent (see localize_from_scores) - omit to use region_threshold's "
                          "region for size too (old single-threshold behavior)")
    ap.add_argument("--eval-only", type=Path, default=None,
                     help="skip training - load an already-trained head from this path and "
                          "just re-run the holdout sweep (e.g. with a wider --score-thresholds "
                          "range) - much cheaper than retraining to explore thresholds")
    args = ap.parse_args()

    all_labels = json.loads(args.labels.read_text())
    train_labels = [lbl for lbl in all_labels if lbl["episode"] not in HOLDOUT_EPISODES]
    holdout_labels = [lbl for lbl in all_labels if lbl["episode"] in HOLDOUT_EPISODES]
    holdout_gold = [lbl for lbl in holdout_labels if lbl["bbox"] is not None
                     and lbl["hsv_estimate"] and lbl["hsv_estimate"][0] < GOLD_HUE_MAX]
    holdout_no_ring = [lbl for lbl in holdout_labels if lbl["bbox"] is None]
    print(f"holdout episodes: {sorted(HOLDOUT_EPISODES)}")
    print(f"train labels: {len(train_labels)}  holdout gold: {len(holdout_gold)}  "
          f"holdout no-ring: {len(holdout_no_ring)}")

    device = default_device()
    print(f"loading {MODEL_NAME} (frozen, {device}) ...")
    processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
    model = AutoModel.from_pretrained(MODEL_NAME).to(device)
    model.eval()

    episode_cache: dict = {}
    frame_cache: dict = {}

    if args.eval_only is not None:
        head = load_head(args.eval_only).to(device)
        print(f"loaded -> {args.eval_only} (skipped training)")
    else:
        print("building training patches ...")
        x, y = build_training_patches(train_labels, model, processor, episode_cache, frame_cache,
                                       args.include_blue_as_negative)
        print(f"{int(y.sum())} positive / {len(y) - int(y.sum())} negative patches available")

        head = train_head(x, y, kind=args.kind, hidden=args.hidden, epochs=args.epochs,
                           lr=args.lr, weight_decay=args.weight_decay,
                           negative_ratio=args.negative_ratio, seed=args.seed, device=device)

        args.out.parent.mkdir(parents=True, exist_ok=True)
        save_head(head, args.out, kind=args.kind)
        print(f"saved -> {args.out}")

    print("\nholdout evaluation (episodes never seen during training):")
    size_thresholds = args.size_thresholds if args.size_thresholds is not None else [None]
    evaluate_on_holdout(holdout_gold, holdout_no_ring, head, model, processor, episode_cache,
                        frame_cache, device, args.score_thresholds, args.region_thresholds,
                        size_thresholds)


if __name__ == "__main__":
    main()
