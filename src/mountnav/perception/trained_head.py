"""Trained linear/MLP head over frozen DINOv2 patch embeddings.

PROJECT.md's originally-planned "frozen backbone + trained head" (D1),
built now (2026-08-18) because there's finally enough label data to
support it for real: 493 labels (45 gold, 56 no-ring, 392 blue) across 17
episodes, up from the n=20 gold labels `DinoRingDetector`'s nearest-
centroid was fit on. `scripts/sweep_dino_thresholds.py` re-swept against
that larger set showed nearest-centroid's real ceiling: even the most
aggressive threshold only reaches fp_rate 0.11 by giving up ~47% of real
detections (docs/devlog.md, 2026-08-18) - a sharper decision boundary
needs an actual classifier, not a centroid-distance heuristic.

Deliberately a *drop-in* replacement for one piece only: how a patch gets
a scalar score. Everything downstream - flood-fill region growth, extent-
based size, centroid-based position - is the exact same
`mountnav.perception.dino_head.localize_from_scores` `DinoRingDetector`
already uses, not a parallel copy. `PATCH_DIM = 384` is DINOv2-small's
real hidden size (checked, not assumed - `AutoModel.from_pretrained(
"facebook/dinov2-small").config.hidden_size`).

Trained with plain PyTorch, not scikit-learn - torch is already a
dependency for DINOv2 itself, and staying in one framework means the
model can grow from a linear probe into an MLP (already supported here)
without a second training-loop implementation.
"""
from __future__ import annotations

from pathlib import Path
from time import perf_counter

import torch
import torch.nn as nn

from mountnav.perception.dino_head import (
    DEFAULT_GRID_TARGET, MODEL_NAME, default_device, extract_patch_grid, localize_from_scores,
)
from mountnav.schemas import Frame, Perception

PATCH_DIM = 384  # facebook/dinov2-small hidden size - checked, not assumed
# 2026-08-21: all trained checkpoints (DINO heads and YOLO) now live under
# data/models/, consolidated from their separate training-script output dirs
# so scripts/live_control.py and label_view.py's detector panel can switch
# between them by path alone - see that directory for what's been trained.
DEFAULT_HEAD_PATH = "data/models/dino_mlp_full.pt"
# Swept 2026-08-18 (scripts/train_dino_head.py --eval-only) against 4
# held-out episodes never seen during training (10 gold / 20 no-ring
# labels) - a real tradeoff, same U-shape as DinoRingDetector's
# region_threshold sweep: size error keeps improving past 0.95 but
# position error gets worse (over-shrinking starts excluding real rim
# patches). 0.95 balances both. score_threshold=0.98 favors precision
# over recall (fp_rate 0.30 at ~80% recall, vs. 0.50 at 0.95/~90% recall)
# - missed detections degrade gracefully via the tracker's extrapolation
# (D4), a confident false positive doesn't. n=10/20 holdout labels is
# still thin - a real result, not yet a fully validated benchmark.
# Retrained 2026-08-21 with 873 labels (up from 493): 82 gold / 102
# no-ring, up from 45/56 - the same 4 holdout episodes now carry 19 gold /
# 28 no-ring, a much more trustworthy sample than n=10/20. Re-swept
# score_threshold on the retrained head - the recall/fp_rate curve at the
# old 0.98 default shifted (fp_rate improved to 0.21, but recall dropped
# to ~58%, 8/19 missed) - a real change surfaced by the larger, more
# representative holdout, not a regression from retraining. 0.96 balances
# better: fp_rate 0.32 (close to the old 0.30 target), ~74% recall
# (14/19), mean/median position 27.5/22.1px, size 21.0px - size accuracy
# improved further too (was 28.7-31.5px) with the bigger training set.
# region_threshold re-checked (0.85/0.90/0.95): 0.90 gives slightly better
# position (24.1/17.0px) but worse size (~27px) than 0.95's 21-25.8px -
# kept 0.95 to preserve the size-accuracy win size_threshold was built for.
DEFAULT_SCORE_THRESHOLD = 0.96
DEFAULT_REGION_THRESHOLD = 0.95
# Swept 2026-08-21 (docs/devlog.md) after diagnosing *why* size error
# (45.7px) was worse than DinoRingDetector's: the sigmoid score field is
# heavily saturated on real rim patches (median 0.995), so no single
# region_threshold serves both position (wants the full rim, i.e. loose)
# and size (wants to exclude background bleed-through, i.e. strict)
# well - see `localize_from_scores`'s docstring. Decoupling them via this
# separate, stricter threshold cut size error to 28.7-31.5px (stable
# across [0.985, 0.998]) with position/fp_rate unchanged.
DEFAULT_SIZE_THRESHOLD = 0.995


class LinearHead(nn.Module):
    """Logistic regression over patch embeddings - the natural first thing
    to try: DINOv2 features are commonly linearly probe-able (that's the
    standard way self-supervised features get evaluated at all), and with
    ~350 positive patches this is far less overfitting risk than an MLP."""

    def __init__(self, dim: int = PATCH_DIM) -> None:
        super().__init__()
        self.dim = dim
        self.linear = nn.Linear(dim, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.linear(x).squeeze(-1)  # logits, shape (N,)


class MlpHead(nn.Module):
    """One hidden layer - only worth reaching for if `LinearHead` measurably
    underfits (checked via held-out eval in scripts/train_dino_head.py, not
    assumed to be needed)."""

    def __init__(self, dim: int = PATCH_DIM, hidden: int = 64) -> None:
        super().__init__()
        self.dim = dim
        self.hidden = hidden
        self.net = nn.Sequential(nn.Linear(dim, hidden), nn.ReLU(), nn.Linear(hidden, 1))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


def save_head(head: nn.Module, path: Path, kind: str) -> None:
    checkpoint = {"kind": kind, "dim": head.dim, "state_dict": head.state_dict()}
    if kind == "mlp":
        checkpoint["hidden"] = head.hidden
    torch.save(checkpoint, path)


def load_head(path: Path) -> nn.Module:
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    kind, dim = checkpoint["kind"], checkpoint["dim"]
    if kind == "mlp":
        head = MlpHead(dim=dim, hidden=checkpoint["hidden"])
    elif kind == "linear":
        head = LinearHead(dim=dim)
    else:
        raise ValueError(f"unknown head kind: {kind!r}")
    head.load_state_dict(checkpoint["state_dict"])
    head.eval()
    return head


class TrainedHeadDetector:
    """Same shape as `DinoRingDetector` (see its docstring) - only the
    per-patch scoring function differs: `sigmoid(head(patch_embedding))`
    instead of nearest-centroid cosine-similarity difference. `score_
    threshold`/`region_threshold` therefore live in probability space
    ([0, 1]), not `DinoRingDetector`'s roughly [-2, 2] cosine-difference
    range - its swept values don't transfer here, see this module's
    `DEFAULT_SCORE_THRESHOLD`/`DEFAULT_REGION_THRESHOLD` for this
    detector's own swept values (`scripts/train_dino_head.py --eval-only`
    re-sweeps against the same held-out episodes without retraining)."""

    def __init__(self, head: nn.Module, score_threshold: float = DEFAULT_SCORE_THRESHOLD,
                 region_threshold: float = DEFAULT_REGION_THRESHOLD,
                 size_threshold: float | None = DEFAULT_SIZE_THRESHOLD,
                 model_name: str = MODEL_NAME,
                 grid_target: tuple[int, int] = DEFAULT_GRID_TARGET,
                 device: str | None = None) -> None:
        from transformers import AutoImageProcessor, AutoModel

        self.score_threshold = score_threshold
        self.region_threshold = region_threshold
        self.size_threshold = size_threshold
        self.grid_target = grid_target
        self.device = device or default_device()
        self.head = head.to(self.device).eval()
        self.processor = AutoImageProcessor.from_pretrained(model_name)
        self.model = AutoModel.from_pretrained(model_name).to(self.device)
        self.model.eval()

    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        h, w = frame.image.shape[:2]
        patches, gh, gw = extract_patch_grid(self.model, self.processor, frame.image,
                                              self.grid_target)
        with torch.no_grad():
            logits = self.head(torch.from_numpy(patches).to(self.device))
            score = torch.sigmoid(logits).cpu().numpy()
        target_uv, target_scale, target_visible_p = localize_from_scores(
            score, gh, gw, w, h, self.score_threshold, self.region_threshold,
            self.size_threshold)
        latency_ms = (perf_counter() - t_start) * 1000.0
        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=target_uv, target_scale=target_scale,
                           target_visible_p=target_visible_p, traversability=None)
