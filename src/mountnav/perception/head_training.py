"""Class-agnostic training/eval core for DINOv2 patch heads (2026-08-23).

Extracted from `scripts/mvp/train_dino_head.py` when the hybrid stage needed
**one head per ring class** instead of one head total. It was deliberately a
new module rather than a refactor, so the frozen mvp script kept its own
inline copies and stayed reproducible while this library served hybrid.

That script was retired 2026-09-05 with the rest of `scripts/mvp/`; this
library is now the only surviving implementation. The split is history, not a
constraint.

Nothing here knows about ring classes. A caller supplies "which labelled
boxes are positive for this head" and gets a trained head back, so training
a `current` head and a `next` head is the same code twice with a different
box predicate - which is also what makes the two heads directly comparable.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import torch

from mountnav.perception.dino_head import (
    DEFAULT_GRID_TARGET, classify_patches_by_bbox, extract_patch_grid, localize_from_scores,
)
from mountnav.perception.trained_head import LinearHead, MlpHead
from mountnav.recorder.writer import read_episode


def bbox_to_px(bbox: list[float], w: int, h: int) -> tuple[float, float, float, float]:
    u0, v0, u1, v1 = bbox
    x0, x1 = sorted((u0 * (w / 2) + w / 2, u1 * (w / 2) + w / 2))
    y0, y1 = sorted((v0 * (h / 2) + h / 2, v1 * (h / 2) + h / 2))
    return x0, y0, x1, y1


class PatchCache:
    """One DINOv2 forward per (episode, frame) across every head trained in
    a session. Training two heads over the same frames otherwise pays the
    backbone cost twice for identical embeddings."""

    def __init__(self, model, processor) -> None:
        self.model = model
        self.processor = processor
        self._episodes: dict[str, tuple] = {}
        self._frames: dict[tuple[str, int], tuple] = {}

    def get(self, episode: str, frame_idx: int) -> tuple[np.ndarray, int, int, int, int]:
        """(patches[N, dim], gh, gw, frame_w, frame_h)."""
        key = (episode, frame_idx)
        if key not in self._frames:
            if episode not in self._episodes:
                self._episodes[episode] = read_episode(Path(episode))
            _, frames, _ = self._episodes[episode]
            h, w = frames.shape[1:3]
            patches, gh, gw = extract_patch_grid(self.model, self.processor,
                                                  frames[frame_idx], DEFAULT_GRID_TARGET)
            self._frames[key] = (patches, gh, gw, w, h)
        return self._frames[key]


def build_patches(labels: list[dict], cache: PatchCache,
                  positive_boxes) -> tuple[np.ndarray, np.ndarray]:
    """(embeddings[N, dim], targets[N]) for one head.

    `positive_boxes(label) -> list[bbox]` selects which of a frame's boxes
    count as positive for *this* head. Everything else in the frame -
    including boxes of the other class - becomes negative, which is the
    point: the `current` head learns to reject `next` rings explicitly
    rather than never having seen one.

    A frame labelled "no ring visible" contributes every patch as negative.
    """
    positive: list[np.ndarray] = []
    negative: list[np.ndarray] = []
    for lbl in labels:
        patches, gh, gw, w, h = cache.get(lbl["episode"], lbl["frame_idx"])
        boxes = positive_boxes(lbl)
        if not boxes:
            negative.extend(patches)
            continue
        pos_idx: set[int] = set()
        for bbox in boxes:
            idx, _neg = classify_patches_by_bbox(bbox_to_px(bbox, w, h), gh, gw, w, h)
            pos_idx.update(int(i) for i in idx)
        all_idx = set(range(len(patches)))
        positive.extend(patches[sorted(pos_idx)])
        negative.extend(patches[sorted(all_idx - pos_idx)])

    if not positive:
        raise ValueError("no positive patches - this head has nothing to learn from")
    x = np.stack(positive + negative).astype(np.float32)
    y = np.concatenate([np.ones(len(positive), dtype=np.float32),
                        np.zeros(len(negative), dtype=np.float32)])
    return x, y


def train_head(x: np.ndarray, y: np.ndarray, *, kind: str = "mlp", hidden: int = 64,
               epochs: int = 400, lr: float = 1e-3, weight_decay: float = 1e-4,
               negative_ratio: float = 20.0, seed: int = 0, device: str = "cpu",
               log=print) -> torch.nn.Module:
    """Undersamples negatives to `negative_ratio`:1 against the (much
    smaller) positive count rather than using a raw ~160:1 `pos_weight` -
    better-conditioned for this little data than a huge class weight, and
    the same choice the mvp head was trained with."""
    rng = np.random.default_rng(seed)
    pos_idx = np.where(y == 1.0)[0]
    neg_idx = np.where(y == 0.0)[0]
    n_neg_keep = min(len(neg_idx), int(len(pos_idx) * negative_ratio))
    neg_keep = rng.choice(neg_idx, size=n_neg_keep, replace=False)
    keep = np.concatenate([pos_idx, neg_keep])
    rng.shuffle(keep)
    x_train = torch.from_numpy(x[keep]).to(device)
    y_train = torch.from_numpy(y[keep]).to(device)
    log(f"  {len(pos_idx)} positive / {n_neg_keep} negative patches "
        f"(of {len(neg_idx)} available)")

    head = (LinearHead(dim=x.shape[1]) if kind == "linear"
            else MlpHead(dim=x.shape[1], hidden=hidden)).to(device)
    optimizer = torch.optim.Adam(head.parameters(), lr=lr, weight_decay=weight_decay)
    loss_fn = torch.nn.BCEWithLogitsLoss(
        pos_weight=torch.tensor(n_neg_keep / max(len(pos_idx), 1), device=device))

    head.train()
    for epoch in range(epochs):
        optimizer.zero_grad()
        logits = head(x_train)
        loss = loss_fn(logits, y_train)
        loss.backward()
        optimizer.step()
        if epoch % max(1, epochs // 5) == 0 or epoch == epochs - 1:
            with torch.no_grad():
                acc = ((torch.sigmoid(logits) > 0.5).float() == y_train).float().mean().item()
            log(f"    epoch {epoch + 1}/{epochs}  loss={loss.item():.4f}  acc={acc:.3f}")
    head.eval()
    return head


def sweep_thresholds(head, labels: list[dict], cache: PatchCache, positive_boxes, *,
                     device: str, score_thresholds, region_thresholds,
                     size_thresholds=(None,), log=print) -> None:
    """Holdout table: position/size error against the labelled box, plus the
    false-positive rate on frames where this head's class is absent.

    Frames with no box of this head's class act as the negatives, so a
    `current` head is scored partly on how often it fires at a `next` ring -
    the failure the two-class split exists to remove."""
    scores: dict[tuple[str, int], tuple] = {}
    for lbl in labels:
        patches, gh, gw, w, h = cache.get(lbl["episode"], lbl["frame_idx"])
        with torch.no_grad():
            s = torch.sigmoid(head(torch.from_numpy(patches).to(device))).cpu().numpy()
        scores[(lbl["episode"], lbl["frame_idx"])] = (s, gh, gw, w, h)

    positives = [l for l in labels if positive_boxes(l)]
    negatives = [l for l in labels if not positive_boxes(l)]
    header = (f"  {'score':>7} {'region':>7} {'size':>7} {'mean_px':>8} {'med_px':>7} "
              f"{'missed':>7} {'fp_rate':>8}")
    log(f"  positives={len(positives)}  negatives={len(negatives)}")
    log(header)
    log("  " + "-" * (len(header) - 2))
    for st in score_thresholds:
        for rt in region_thresholds:
            for szt in size_thresholds:
                errs, missed = [], 0
                for lbl in positives:
                    s, gh, gw, w, h = scores[(lbl["episode"], lbl["frame_idx"])]
                    uv, _scale, _p = localize_from_scores(s, gh, gw, w, h, st, rt, szt)
                    if uv is None:
                        missed += 1
                        continue
                    u0, v0, u1, v1 = positive_boxes(lbl)[0]
                    dx = (uv[0] - (u0 + u1) / 2) * (w / 2)
                    dy = (uv[1] - (v0 + v1) / 2) * (h / 2)
                    errs.append(math.hypot(dx, dy))
                fp = 0
                for lbl in negatives:
                    s, gh, gw, w, h = scores[(lbl["episode"], lbl["frame_idx"])]
                    if localize_from_scores(s, gh, gw, w, h, st, rt, szt)[0] is not None:
                        fp += 1
                mean_px = sum(errs) / len(errs) if errs else float("nan")
                med_px = float(np.median(errs)) if errs else float("nan")
                fp_rate = fp / len(negatives) if negatives else float("nan")
                szt_s = f"{szt:.3f}" if szt is not None else "none"
                log(f"  {st:7.2f} {rt:7.2f} {szt_s:>7} {mean_px:8.1f} {med_px:7.1f} "
                    f"{missed:7d} {fp_rate:8.2f}")
