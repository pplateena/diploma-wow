"""Per-box condition predictor: how occluded a detected ring is, and whether
a line exists through it (2026-08-23).

**Why a separate signal at all.** Measured on 173 labelled boxes, YOLO's
confidence is *highest* on `solid` occlusion (0.87) - the class that is 100%
flight-constrained - and lower on `soft`/`self` (0.74/0.73), which are
flight-easy. So detector confidence is not a weak reliability signal for
flight, it points the wrong way on the cell that matters. A policy inferring
"don't commit here" from confidence would infer the opposite.

Two free alternatives were measured and rejected: detector *disagreement*
(YOLO vs head) is flat at 0.045-0.059 uv across every occlusion class, and
"YOLO missed but head fired" only moves 18% -> 35% between `clear` and
`soft`. Neither discriminates well enough to use.

**Shape.** One shared trunk over pooled DINOv2 patches, two heads:
occlusion (5-way, auxiliary) and traversability (binary open/constrained,
the one a policy would consume). Multi-task on purpose: with ~40 constrained
positives the binary head overfits almost immediately, and the occlusion
label gives the trunk something else to learn from over the same boxes.

**Input** is deliberately a *dilated* region, not the box. The occluder
usually extends beyond the ring - foliage draped over it, terrain in front -
and traversability is a property of what surrounds the opening. Interior and
margin are pooled separately so the head can tell "stuff in the hole" from
"stuff around it".

The backbone forward is already paid for the detection heads, so this costs
one more MLP (~0.05ms), the same near-free trick as the second ring head.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import torch
import torch.nn as nn

from mountnav.perception.dino_head import PATCH_SIZE_PX
from mountnav.viewer.labels_io import OCCLUSIONS

PATCH_DIM = 384          # facebook/dinov2-small hidden size

#: Traversability collapsed to the binary a policy can act on. `unsure` is
#: excluded from training rather than folded either way - it means the
#: labeller could not read the frame, so forcing it into a class would
#: manufacture exactly the guessed-label problem `unsure` exists to avoid.
OPEN, CONSTRAINED = "open", "constrained"
CONSTRAINED_FROM = ("partial", "blocked")

#: How far past the box to pool context, as a fraction of box size.
DEFAULT_DILATION = 0.4


@dataclass(frozen=True)
class BoxCondition:
    """What the predictor says about one detected box."""
    occlusion: str
    occlusion_p: dict[str, float]
    constrained_p: float


def binary_traversability(value: str | None) -> str | None:
    """Label-space traversability -> the binary target, or None to exclude."""
    if value in CONSTRAINED_FROM:
        return CONSTRAINED
    return OPEN if value == OPEN else None


def pool_region(patches: np.ndarray, gh: int, gw: int, bbox: list[float],
                dilation: float = DEFAULT_DILATION) -> np.ndarray:
    """(2 * PATCH_DIM,) — patches inside the box, then those in the dilated
    margin around it.

    Both are mean-pooled. An empty region contributes zeros, which happens
    for a box that fills the frame (no margin) or one smaller than a patch
    cell (no interior) - both real, both better represented as "nothing
    here" than by silently borrowing the other region's vector.
    """
    grid = patches.reshape(gh, gw, -1)
    u0, v0, u1, v1 = bbox
    u0, u1 = sorted((u0, u1))
    v0, v1 = sorted((v0, v1))

    def cells(pad_u: float, pad_v: float) -> np.ndarray:
        gx0 = int(np.clip((u0 - pad_u + 1) / 2 * gw, 0, gw - 1))
        gx1 = int(np.clip(np.ceil((u1 + pad_u + 1) / 2 * gw), 1, gw))
        gy0 = int(np.clip((v0 - pad_v + 1) / 2 * gh, 0, gh - 1))
        gy1 = int(np.clip(np.ceil((v1 + pad_v + 1) / 2 * gh), 1, gh))
        mask = np.zeros((gh, gw), dtype=bool)
        mask[gy0:gy1, gx0:gx1] = True
        return mask

    inner = cells(0.0, 0.0)
    outer = cells((u1 - u0) * dilation, (v1 - v0) * dilation)
    margin = outer & ~inner

    def mean(mask: np.ndarray) -> np.ndarray:
        return grid[mask].mean(axis=0) if mask.any() else np.zeros(grid.shape[-1],
                                                                   dtype=np.float32)
    return np.concatenate([mean(inner), mean(margin)]).astype(np.float32)


def box_geometry(bbox: list[float]) -> np.ndarray:
    """Scale and position cues the pooled patches cannot carry: a ring
    occupying a third of the screen is a different situation from the same
    texture at a tenth of it."""
    u0, v0, u1, v1 = bbox
    w, h = abs(u1 - u0), abs(v1 - v0)
    return np.array([w, h, w * h, w / max(h, 1e-6),
                     (u0 + u1) / 2, (v0 + v1) / 2], dtype=np.float32)


def feature_dim(n_scalars: int = 3) -> int:
    """Pooled interior + margin, box geometry, then the caller's scalars
    (head score mean/max, detector confidence)."""
    return 2 * PATCH_DIM + 6 + n_scalars


class ConditionNet(nn.Module):
    """Shared trunk, two heads. Deliberately small and heavily regularised -
    with ~40 constrained positives the capacity is not the constraint."""

    def __init__(self, dim: int, hidden: int = 64,
                 n_occlusion: int = len(OCCLUSIONS)) -> None:
        super().__init__()
        self.dim = dim
        self.hidden = hidden
        self.n_occlusion = n_occlusion
        self.trunk = nn.Sequential(nn.Linear(dim, hidden), nn.ReLU(), nn.Dropout(0.3))
        self.occlusion = nn.Linear(hidden, n_occlusion)
        self.traversable = nn.Linear(hidden, 1)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        z = self.trunk(x)
        return self.occlusion(z), self.traversable(z).squeeze(-1)


def save_condition_net(net: ConditionNet, path, meta: dict | None = None) -> None:
    torch.save({"kind": "condition", "dim": net.dim, "hidden": net.hidden,
                "n_occlusion": net.n_occlusion, "state_dict": net.state_dict(),
                "meta": meta or {}}, path)


def load_condition_net(path) -> ConditionNet:
    ck = torch.load(path, map_location="cpu", weights_only=False)
    net = ConditionNet(dim=ck["dim"], hidden=ck["hidden"], n_occlusion=ck["n_occlusion"])
    net.load_state_dict(ck["state_dict"])
    net.meta = ck.get("meta", {})
    net.eval()
    return net
