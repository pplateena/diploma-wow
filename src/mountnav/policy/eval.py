"""Offline chunk-prediction metrics + the mandatory persistence-class baselines.

The policy only means something where it beats these (docs/devlog.md
2026-08-22): in smooth flight at short horizons, "do nothing" and "keep
doing what you were doing" are brutally strong predictors of the next few
ticks. Every evaluation table therefore carries all three baselines next
to the model, on identical samples.

Metrics, all in degrees:
- per-tick RMSE — over every (tick, axis) cell of every chunk; also split
  per axis (yaw/pitch).
- compound RMSE — RMSE of the chunk's *summed* displacement per axis: how
  wrong the total commanded motion over the horizon would be, which is
  what a chunk-executing actuator would actually inject.
"""
from __future__ import annotations

import numpy as np


def chunk_metrics(pred: np.ndarray, target: np.ndarray) -> dict[str, float]:
    """pred/target: (N, H, 2) degrees -> metric dict."""
    if pred.shape != target.shape:
        raise ValueError(f"shape mismatch: {pred.shape} vs {target.shape}")
    err = pred - target
    compound_err = pred.sum(axis=1) - target.sum(axis=1)  # (N, 2)
    return {
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "rmse_yaw": float(np.sqrt(np.mean(err[..., 0] ** 2))),
        "rmse_pitch": float(np.sqrt(np.mean(err[..., 1] ** 2))),
        "compound_rmse_yaw": float(np.sqrt(np.mean(compound_err[..., 0] ** 2))),
        "compound_rmse_pitch": float(np.sqrt(np.mean(compound_err[..., 1] ** 2))),
        # Amplitude ratio (predicted std / human std), promoted to a
        # first-class metric 2026-08-24. RMSE ranked three checkpoints
        # backwards against live flyability that day while this ranked all
        # three correctly: a chunk policy can lower its RMSE by hedging
        # toward the mean, which reads live as "timid"/"stagnant". Reported
        # at training time so an epoch curve shows it without a second pass.
        "amp_yaw": float(pred[..., 0].std() / max(target[..., 0].std(), 1e-9)),
        "amp_pitch": float(pred[..., 1].std() / max(target[..., 1].std(), 1e-9)),
    }


def baseline_zero(targets: np.ndarray) -> np.ndarray:
    """No input at all for the whole horizon."""
    return np.zeros_like(targets)


def baseline_repeat_prev(prev_actions: np.ndarray, horizon: int) -> np.ndarray:
    """Repeat the observation tick's own action for the whole horizon —
    persistence of the current motor program. prev_actions: (N, 2)."""
    return np.repeat(prev_actions[:, None, :], horizon, axis=1)


def baseline_train_mean(train_targets: np.ndarray, n: int) -> np.ndarray:
    """The training set's mean chunk, predicted for every sample —
    'ignore the screen entirely' at its strongest."""
    mean_chunk = train_targets.mean(axis=0)  # (H, 2)
    return np.repeat(mean_chunk[None, :, :], n, axis=0)


def format_metrics_table(rows: dict[str, dict[str, float]]) -> str:
    header = (f"{'predictor':<14} {'rmse':>8} {'yaw':>8} {'pitch':>8} "
              f"{'cmp_yaw':>9} {'cmp_pitch':>10} {'amp_yaw':>8} {'amp_pit':>8}")
    lines = [header, "-" * len(header)]
    for name, m in rows.items():
        lines.append(f"{name:<14} {m['rmse']:8.3f} {m['rmse_yaw']:8.3f} "
                     f"{m['rmse_pitch']:8.3f} {m['compound_rmse_yaw']:9.3f} "
                     f"{m['compound_rmse_pitch']:10.3f} {m['amp_yaw']:8.2f} "
                     f"{m['amp_pitch']:8.2f}")
    return "\n".join(lines)
