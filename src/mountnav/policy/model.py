"""ChunkPolicy: ResNet18 encoder -> MLP head -> H x (dyaw, dpitch) degrees.

Pixels-only on purpose for the MVP (docs/devlog.md 2026-08-22): detector
outputs / telemetry-derived inputs are planned *ablation axes*, not
baked-in assumptions, and past actions are deliberately excluded as inputs
(the inertia trap — "repeat previous action" is a baseline to beat, not a
feature to lean on). ResNet18 over the DINOv2 stack the detectors use:
the policy is trained end-to-end on a dense regression target, where a
small ImageNet-initialized CNN is the appropriate capacity — and keeping
the policy's backbone independent from the detector family keeps the
later "detections as an extra input" ablation meaningful.
"""
from __future__ import annotations

from pathlib import Path

import torch
import torch.nn as nn
from torchvision.models import ResNet18_Weights, resnet18

from mountnav.policy.dataset import DEFAULT_INPUT_HW

BACKBONE_DIM = 512  # resnet18's final feature width


class ChunkPolicy(nn.Module):
    """Variant A: frame-only (pixels are the whole input)."""

    kind = "frame"

    def __init__(self, horizon: int, hidden: int = 256, pretrained: bool = True,
                 input_hw: tuple[int, int] = DEFAULT_INPUT_HW) -> None:
        super().__init__()
        self.horizon = horizon
        self.hidden = hidden
        self.input_hw = tuple(input_hw)
        weights = ResNet18_Weights.IMAGENET1K_V1 if pretrained else None
        self.backbone = resnet18(weights=weights)
        self.backbone.fc = nn.Identity()
        self.head = nn.Sequential(
            nn.Linear(BACKBONE_DIM, hidden),
            nn.ReLU(),
            nn.Linear(hidden, horizon * 2),
        )

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        """(B, 3, H, W) -> (B, horizon, 2) degrees per tick (dyaw, dpitch)."""
        features = self.backbone(images)
        return self.head(features).view(-1, self.horizon, 2)


class VectorPolicy(nn.Module):
    """Variant B: detections + telemetry only, NO pixels — the direct test
    of 'decisions driven by reliable data, not frame structure'
    (2026-08-23). A few thousand parameters; trains in seconds, which is
    what makes the input-combination sweep feasible at all."""

    kind = "vector"

    def __init__(self, input_dim: int, horizon: int, hidden: int = 128) -> None:
        super().__init__()
        self.input_dim = input_dim
        self.horizon = horizon
        self.hidden = hidden
        self.net = nn.Sequential(
            nn.Linear(input_dim, hidden), nn.ReLU(),
            nn.Linear(hidden, hidden), nn.ReLU(),
            nn.Linear(hidden, horizon * 2),
        )

    def forward(self, vectors: torch.Tensor) -> torch.Tensor:
        """(B, input_dim) -> (B, horizon, 2)."""
        return self.net(vectors).view(-1, self.horizon, 2)


class HybridPolicy(nn.Module):
    """Variant C: frame + vector. The vector branch gets its own small
    encoder before the concat so ~20-30 numbers aren't drowned by the
    backbone's 512."""

    kind = "hybrid"
    #: Default width of the vector branch. A constructor parameter rather
    #: than a fixed constant since 2026-08-24: it is the fusion balance knob
    #: - `vec_embed` numbers of detection state concatenated against
    #: BACKBONE_DIM (512) of pixels - and the live verdict on the first
    #: hybrid was that it under-uses its detections. It round-trips through
    #: save/load, so a swept value is reproduced at inference instead of
    #: silently reverting to this default.
    VEC_EMBED = 64

    def __init__(self, input_dim: int, horizon: int, hidden: int = 256,
                 pretrained: bool = True,
                 input_hw: tuple[int, int] = DEFAULT_INPUT_HW,
                 vec_embed: int | None = None,
                 img_embed: int | None = None,
                 gate_col: int = -1,
                 gate_alpha: float = 0.0,
                 freeze_backbone: bool = False,
                 vec_drop: tuple[int, ...] = (),
                 vec_scale: tuple[tuple[int, float], ...] = (),
                 gate_cols: tuple[int, ...] = ()) -> None:
        super().__init__()
        self.input_dim = input_dim
        self.horizon = horizon
        self.hidden = hidden
        self.input_hw = tuple(input_hw)
        self.vec_embed = int(vec_embed) if vec_embed else self.VEC_EMBED
        self.img_embed = int(img_embed) if img_embed else 0
        # Detection gating (2026-08-24). -1 disables. Otherwise the column of
        # the feature vector holding the current stream's `fresh` flag, which
        # arrives unnormalized as 0/1 (its norm_mean/std are 0/1 by
        # construction), so it can be used directly as a multiplier.
        self.gate_col = int(gate_col)
        # Passthrough coefficient: how much image survives when a ring IS
        # detected. 0.0 = the original hard gate (image fully off), 0.3 = 30%
        # survives, 1.0 = no gating. A hard zero means one false-positive
        # detection blanks the image branch for that tick, which is a
        # discontinuity the model cannot smooth over - and it happens exactly
        # during the multi-ring confusion the live reviews keep naming
        # (user, 2026-08-25).
        self.gate_alpha = float(gate_alpha)
        self.freeze_backbone = bool(freeze_backbone)
        # Input ablation (2026-08-25). Columns zeroed on the way into
        # `vec_encoder` only — the GATE still reads the raw vector, so
        # `cur.fresh` can be removed as an MLP input while remaining the gate
        # multiplier. Removing it from the row instead would silently disable
        # gating, which is a different experiment wearing this one's name.
        #
        # Zeroing rather than slicing: inputs are z-scored, so zero is the
        # column's own mean, and a constant input makes that column's weights
        # dead - equivalent to deletion while keeping input_dim, checkpoint
        # shapes and the live feature builder unchanged.
        self.vec_drop = tuple(int(c) for c in vec_drop)
        # Partial attenuation, the continuous form of `vec_drop` (2026-08-25).
        # Live flights showed that REMOVING the `next` block reroutes next-ring
        # information through the image branch rather than deleting it - the
        # gate opens when `cur.fresh` is 0, so pixels take over on next-only
        # frames. Turning the block DOWN instead keeps a detection-based
        # signal there while reducing its pull. (col, factor) pairs.
        self.vec_scale = tuple((int(c), float(f)) for c, f in vec_scale)
        # Columns whose max() drives the image gate. Empty = use `gate_col`
        # alone (the historical single-column behaviour). Measured 2026-08-25:
        # 43.2% of gate-open frames HAVE a next-ring detection, so gating on
        # `cur.fresh` alone hands 7.4% of all frames to the image branch while
        # a perfectly good detection sits unused.
        self.gate_cols = tuple(int(c) for c in gate_cols)
        weights = ResNet18_Weights.IMAGENET1K_V1 if pretrained else None
        self.backbone = resnet18(weights=weights)
        self.backbone.fc = nn.Identity()
        self.vec_encoder = nn.Sequential(nn.Linear(input_dim, self.vec_embed), nn.ReLU())
        # Optional image bottleneck. Measured 2026-08-24: a hybrid overfits
        # even with the trunk frozen, so the memorising capacity is the 512-d
        # embedding the head sees, not the trunk. Narrowing the image branch
        # attacks that directly - and it is the *opposite* move to widening
        # `vec_embed`, which would add capacity to a model already
        # memorising while chasing the same current:pixel balance.
        self.img_encoder = (
            nn.Sequential(nn.Linear(BACKBONE_DIM, self.img_embed), nn.ReLU())
            if self.img_embed else nn.Identity())
        img_dim = self.img_embed or BACKBONE_DIM
        self.head = nn.Sequential(
            nn.Linear(img_dim + self.vec_embed, hidden),
            nn.ReLU(),
            nn.Linear(hidden, horizon * 2),
        )
        if self.freeze_backbone:
            for param in self.backbone.parameters():
                param.requires_grad = False
        # buffer so it follows .to(device), but NON-PERSISTENT: it is derived
        # entirely from `vec_drop`, which round-trips through the checkpoint
        # dict already. A persistent buffer would join `state_dict` and make
        # every checkpoint saved before this feature existed fail to load with
        # `Missing key(s): vec_keep` - which is exactly what happened on
        # 2026-08-25, taking out policy_r40_facing and policy_hybrid_r40, the
        # two live baselines. Same shape of bug as the norm_mean/norm_std
        # regression; see the round-trip tests below.
        keep = torch.ones(input_dim)
        for col, factor in self.vec_scale:
            keep[col] = factor
        if self.vec_drop:
            keep[list(self.vec_drop)] = 0.0      # a drop always wins over a scale
        self.register_buffer("vec_keep", keep, persistent=False)

    def train(self, mode: bool = True):
        """A frozen backbone stays in eval mode even while the head trains.

        `requires_grad = False` stops the gradients but NOT BatchNorm's
        running statistics, which keep drifting toward this dataset on every
        forward pass. Without this override a "frozen" backbone would still
        be changing, and the frozen-vs-fine-tuned comparison would be
        measuring neither of the two things it names."""
        super().train(mode)
        if self.freeze_backbone:
            self.backbone.eval()
        return self

    def forward(self, images: torch.Tensor, vectors: torch.Tensor) -> torch.Tensor:
        """(B, 3, H, W), (B, input_dim) -> (B, horizon, 2).

        With `gate_col >= 0` the image branch is zeroed on frames that HAVE a
        current detection, so pixels contribute only when detection is lost.

        Measured 2026-08-24: pixel influence and ring-tracking fidelity are
        inversely related (92.6% -> 75.5% steering toward the ring as pixel
        influence rises), because an image of the course is an absolute
        position fix and the policy prefers recalling the course to reading
        the ring in front of it. The same branch is simultaneously the *best*
        input when no ring is visible (rmse 0.891 vs the detection-only
        policy's 1.068). Gating routes each branch to the regime it wins in
        rather than averaging the two.

        Note the training consequence: the image branch now receives gradient
        only from no-detection frames (~13% of the set), so it trains on far
        fewer samples than an ungated hybrid."""
        img = self.img_encoder(self.backbone(images))
        cols = self.gate_cols or ((self.gate_col,) if self.gate_col >= 0 else ())
        if cols:
            # read BEFORE any ablation masking: a fresh flag can be dropped as
            # an MLP input while still gating the image branch. max() over the
            # columns = "any ring detected".
            present = vectors[:, list(cols)].max(dim=1, keepdim=True).values
            # detected -> gate_alpha, not detected -> 1.0
            img = img * (1.0 - (1.0 - self.gate_alpha) * present)
        vec = vectors * self.vec_keep if (self.vec_drop or self.vec_scale) else vectors
        fused = torch.cat([img, self.vec_encoder(vec)], dim=1)
        return self.head(fused).view(-1, self.horizon, 2)


def save_policy(policy: nn.Module, path: Path, meta: dict | None = None) -> None:
    """`meta` is free-form training provenance (sections, episodes, chunk
    counts, hyperparameters, feature config + normalization stats for
    vector/hybrid kinds, git sha, date) embedded in the checkpoint so
    every saved policy carries its own label of what it was trained on —
    the research comparisons depend on this being reconstructable
    (2026-08-22: the first checkpoint was unknowingly trained on
    deliberately-non-optimal 'dirty' demonstration data)."""
    checkpoint: dict = {
        "kind": policy.kind,
        "horizon": policy.horizon,
        "hidden": policy.hidden,
        "state_dict": policy.state_dict(),
        "meta": meta or {},
    }
    if policy.kind in ("frame", "hybrid"):
        checkpoint["input_hw"] = list(policy.input_hw)
    if policy.kind in ("vector", "hybrid"):
        checkpoint["input_dim"] = policy.input_dim
    if policy.kind == "hybrid":
        # architecture, not provenance: load_policy has to rebuild the same
        # widths before load_state_dict, so these cannot live in `meta`
        checkpoint["vec_embed"] = policy.vec_embed
        checkpoint["img_embed"] = policy.img_embed
        checkpoint["gate_col"] = policy.gate_col
        checkpoint["gate_alpha"] = policy.gate_alpha
        checkpoint["freeze_backbone"] = policy.freeze_backbone
        checkpoint["vec_drop"] = list(policy.vec_drop)
        checkpoint["vec_scale"] = [list(p) for p in policy.vec_scale]
        checkpoint["gate_cols"] = list(policy.gate_cols)
    torch.save(checkpoint, path)


def load_policy(path: Path) -> nn.Module:
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    kind = checkpoint.get("kind", "frame")  # pre-2026-08-23 checkpoints: frame-only
    if kind == "frame":
        policy: nn.Module = ChunkPolicy(
            horizon=checkpoint["horizon"], hidden=checkpoint["hidden"],
            pretrained=False, input_hw=tuple(checkpoint["input_hw"]))
    elif kind == "vector":
        policy = VectorPolicy(input_dim=checkpoint["input_dim"],
                              horizon=checkpoint["horizon"], hidden=checkpoint["hidden"])
    elif kind == "hybrid":
        policy = HybridPolicy(
            input_dim=checkpoint["input_dim"],
            horizon=checkpoint["horizon"], hidden=checkpoint["hidden"],
            pretrained=False, input_hw=tuple(checkpoint["input_hw"]),
            # pre-2026-08-24 checkpoints predate both knobs and were all
            # trained at the old constant with a fine-tuned backbone
            vec_embed=checkpoint.get("vec_embed", HybridPolicy.VEC_EMBED),
            # absent in pre-bottleneck checkpoints, which used the raw 512
            img_embed=checkpoint.get("img_embed", 0),
            gate_col=checkpoint.get("gate_col", -1),
            # pre-2026-08-25 gated checkpoints were the hard gate
            gate_alpha=checkpoint.get("gate_alpha", 0.0),
            freeze_backbone=checkpoint.get("freeze_backbone", False),
            # absent in every checkpoint before the input-ablation work
            vec_drop=tuple(checkpoint.get("vec_drop", ())),
            vec_scale=tuple((int(c), float(f))
                            for c, f in checkpoint.get("vec_scale", ())),
            gate_cols=tuple(checkpoint.get("gate_cols", ())))
    else:
        raise ValueError(f"unknown policy kind: {kind!r}")
    state = checkpoint["state_dict"]
    # `vec_keep` was briefly saved as a persistent buffer (2026-08-25) before
    # being made non-persistent. Checkpoints from that window carry the key
    # and checkpoints from before the feature lack it, so the loader tolerates
    # both rather than stranding either set: it is derived from `vec_drop`.
    if "vec_keep" in state:
        state = {k: v for k, v in state.items() if k != "vec_keep"}
    policy.load_state_dict(state)
    policy.eval()
    policy.meta = checkpoint.get("meta", {})  # provenance, not a module param
    return policy
