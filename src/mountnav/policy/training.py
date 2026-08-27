"""Shared feature-assembly + vector-policy training helpers (2026-08-23).

Used by both `scripts/train_policy.py` (vector/hybrid variants) and
`scripts/sweep_policy_inputs.py` (the input-combination sweep that only
makes sense because a VectorPolicy trains in seconds).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch

from mountnav.policy.chunks import ChunkSample
from mountnav.policy.features import (
    FeatureConfig, apply_normalization, build_base_matrix, normalize_stats, stack_history,
)
from mountnav.policy.model import VectorPolicy
from mountnav.recorder.writer import read_episode
from mountnav.stages import stage_dir


def default_cache_dir() -> Path:
    """`data/policy_cache/<active stage>/`, resolved NOW.

    A function, not the import-time constant it used to be: that constant
    was `stage_dir("policy_cache", DEFAULT_STAGE)` with `DEFAULT_STAGE`
    frozen at the archived `mvp`, so every caller that took the default
    read an archived generation's cache. `mountnav.stages.default_stage`
    explains why this has to be resolved per call."""
    return stage_dir("policy_cache")


def load_cache(episode_dir: str | Path, cache_dir: Path | None = None) -> list[dict]:
    cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    path = cache_dir / f"{Path(episode_dir).name}.jsonl"
    if not path.exists():
        raise FileNotFoundError(
            f"no detection cache for {Path(episode_dir).name} - run "
            f"scripts/cache_detections.py first ({path})")
    return [json.loads(line) for line in path.read_text().splitlines()]


def build_episode_matrices(episode_dirs: list[str], cfg: FeatureConfig,
                           cache_dir: Path | None = None,
                           ) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Per-episode base feature matrices (un-normalized) + the shared
    continuous-column mask."""
    mats: dict[str, np.ndarray] = {}
    cont_mask = None
    for ep in episode_dirs:
        _, _, ticks = read_episode(Path(ep))
        cache_rows = load_cache(ep, cache_dir)
        mats[ep], cont_mask = build_base_matrix(ticks, cache_rows, cfg)
    return mats, cont_mask


def assemble_features(samples: list[ChunkSample], mats: dict[str, np.ndarray],
                      cfg: FeatureConfig) -> np.ndarray:
    """(n_samples, base_dim * history) — history stacked per sample."""
    return np.stack([stack_history(mats[s.episode_dir], s.frame_idx, cfg.history)
                     for s in samples])


def fit_normalization(train_mats: dict[str, np.ndarray], cont_mask: np.ndarray,
                      ) -> tuple[np.ndarray, np.ndarray]:
    return normalize_stats(list(train_mats.values()), cont_mask)


def normalize_all(mats: dict[str, np.ndarray], mean: np.ndarray,
                  std: np.ndarray) -> dict[str, np.ndarray]:
    return {ep: apply_normalization(m, mean, std) for ep, m in mats.items()}


def train_vector_policy(features: np.ndarray, targets: np.ndarray, *, horizon: int,
                        hidden: int = 128, epochs: int = 300, lr: float = 1e-3,
                        weight_decay: float = 1e-4, batch_size: int = 512,
                        seed: int = 0, device: str = "cpu",
                        loss: str = "mse",
                        verbose: bool = False) -> VectorPolicy:
    """Full training loop for the pixel-free variant — small enough that
    minibatch SGD over a few hundred epochs takes seconds on GPU."""
    torch.manual_seed(seed)
    x = torch.from_numpy(features).to(device)
    y = torch.from_numpy(targets).to(device)
    policy = VectorPolicy(input_dim=features.shape[1], horizon=horizon,
                          hidden=hidden).to(device)
    optimizer = torch.optim.Adam(policy.parameters(), lr=lr, weight_decay=weight_decay)
    # MSE on a chunk of future actions is mean-seeking: where the human's
    # next 8 ticks are multimodal, the L2 optimum is their average, and the
    # policy converges on a hedge it would never actually fly. Measured on
    # run22 (2026-08-24): predictions carry ~40% of the target's standard
    # deviation, and `repeat_prev` beats the policy outright. ACT/ALOHA - the
    # lineage this chunked design comes from - use L1 for exactly this reason,
    # so it is a sweepable axis rather than a constant.
    loss_fn = {"mse": torch.nn.MSELoss, "l1": torch.nn.L1Loss,
               "smooth_l1": torch.nn.SmoothL1Loss}[loss]()
    n = len(x)
    generator = torch.Generator(device="cpu").manual_seed(seed)

    policy.train()
    for epoch in range(epochs):
        perm = torch.randperm(n, generator=generator)
        total, n_batches = 0.0, 0
        for start in range(0, n, batch_size):
            idx = perm[start:start + batch_size]
            optimizer.zero_grad()
            loss = loss_fn(policy(x[idx]), y[idx])
            loss.backward()
            optimizer.step()
            total += loss.item()
            n_batches += 1
        if verbose and (epoch % max(1, epochs // 5) == 0 or epoch == epochs - 1):
            print(f"  epoch {epoch + 1}/{epochs}  train_mse={total / n_batches:.4f}")
    policy.eval()
    return policy


def predict_vector(policy: VectorPolicy, features: np.ndarray, device: str,
                   batch_size: int = 4096) -> np.ndarray:
    policy.eval()
    preds = []
    with torch.no_grad():
        for start in range(0, len(features), batch_size):
            batch = torch.from_numpy(features[start:start + batch_size]).to(device)
            preds.append(policy(batch).cpu().numpy())
    return np.concatenate(preds, axis=0)
