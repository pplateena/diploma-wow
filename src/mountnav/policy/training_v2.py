"""Episode-level feature assembly for the perception_v2 policy generation.

The v1 counterpart (`training.py`) reads `data/policy_cache/<stage>/<ep>.jsonl`
— rows of raw detector output — and hands them to `features.py`, which then
makes the perception decision while building the vector. Here the decision has
already been made and recorded: `scripts/perception/emit.py` wrote one
`Detection` per frame, so this module only has to line those up with ticks and
read columns out of them.

Two things it does NOT do, deliberately:

- **No fallback to another variant.** If the named detection set has no rows
  for an episode, that is an error, not something to paper over with a
  neighbouring directory. Silent cross-generation fallback is exactly how
  "which detections was this trained on" became unanswerable in v1, and it is
  why `mountnav.stages` has no cross-stage fallback either.
- **No positional joins.** `Detection.seq` is the capture counter, not the
  frame index; every lookup goes through `align_to_ticks`.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from mountnav.policy.chunks import ChunkSample
from mountnav.policy.features_v2 import (
    FeatureSpec, align_to_ticks, apply_normalization, build_matrix,
    normalize_stats, read_detection_rows, stack_history,
)
from mountnav.recorder.writer import read_episode

DETECTIONS_ROOT = Path("data/detections")


def detections_dir(variant: str, stage: str = "hybrid",
                   root: Path = DETECTIONS_ROOT) -> Path:
    return root / stage / variant


def episode_matrix(episode_dir: str | Path, spec: FeatureSpec,
                   det_dir: Path) -> np.ndarray:
    """(n_ticks, base_dim) un-normalized rows for one episode."""
    ep = Path(episode_dir)
    path = det_dir / ep.name / "detections.jsonl"
    if not path.exists():
        raise FileNotFoundError(
            f"no v2 detections for {ep.name} in {det_dir} — run "
            f"scripts/perception/emit.py (and run.py before it)")
    _manifest, _frames, ticks = read_episode(ep)
    dets = align_to_ticks(ticks, read_detection_rows(path))
    return build_matrix([t.t_tick for t in ticks], dets,
                        [t.telem for t in ticks], spec)


def build_episode_matrices(episode_dirs: list[str], spec: FeatureSpec,
                           det_dir: Path) -> dict[str, np.ndarray]:
    return {str(ep): episode_matrix(ep, spec, det_dir) for ep in episode_dirs}


def fit_normalization(train_mats: dict[str, np.ndarray], spec: FeatureSpec):
    return normalize_stats(list(train_mats.values()), spec.continuous_mask())


def normalize_all(mats: dict[str, np.ndarray], mean, std) -> dict[str, np.ndarray]:
    return {ep: apply_normalization(m, mean, std) for ep, m in mats.items()}


def assemble_features(samples: list[ChunkSample], mats: dict[str, np.ndarray],
                      spec: FeatureSpec) -> np.ndarray:
    """(n_samples, base_dim * history), history stacked per sample."""
    return np.stack([stack_history(mats[s.episode_dir], s.frame_idx, spec.history)
                     for s in samples])


# ---------------------------------------------------------------------------
# gate resolution
# ---------------------------------------------------------------------------
#: Gate name -> the columns whose max() drives the image branch.
#:
#: `sliding` takes a tau, so its entries are templates. `any` is the binary
#: gate measured on 2026-08-25 to be the one input change clearing the noise
#: floor; `sliding` replaces the 0/1 flags with a decaying recency so a
#: two-frame flicker no longer hands the image branch full control (measured
#: 2026-08-26: the binary gate frees pixels on 51.3% of policy-flight frames,
#: sliding at tau=0.30 on 14.5%, with a 0.9-magnitude swing 5x/second becoming
#: 0.79 jumps/second).
GATES = {
    "none": (),
    "current": ("cur.present",),
    "any": ("cur.present", "nxt.present"),
    "sliding": ("@cur.recency:{tau}", "@nxt.recency:{tau}"),
    "sliding_current": ("@cur.recency:{tau}",),
}


def gate_columns(spec: FeatureSpec, gate: str, tau: float = 0.30) -> tuple[int, ...]:
    """Indices of the gate columns, resolved BY NAME.

    v1 resolved them arithmetically — `gate_col = stream_offset + 2`, i.e.
    "the third column of a stream block is `fresh`". That only held because
    every v1 vector had the same block layout. A `FeatureSpec` is an arbitrary
    list, so the arithmetic is meaningless here and a stale offset would gate
    on whatever column happened to land at that index: no error, no wrong
    shape, just a policy quietly multiplying its image branch by a ring's
    v-coordinate.

    Two guards, both hard errors rather than warnings:

    1. the column must be IN the spec — a gate needs something to read;
    2. the column must be exempt from z-scoring. The gate multiplies the
       feature tensor by this value directly, so it has to arrive in [0, 1].
       A z-scored column arrives centred on the training mix and the gate
       multiplies by whatever falls out — a mistake that produces a
       plausible-looking model and no symptom until a flight.
    """
    if gate not in GATES:
        raise ValueError(f"unknown gate {gate!r}; have {sorted(GATES)}")
    names = [n.format(tau=f"{tau:.2f}") for n in GATES[gate]]
    if not names:
        return ()
    idx, mask = [], spec.continuous_mask()
    for n in names:
        if n not in spec.columns:
            raise ValueError(
                f"gate {gate!r} needs column {n!r}, which is not in the spec.\n"
                f"  spec has: {list(spec.columns)}")
        i = spec.columns.index(n)
        if mask[i]:
            raise ValueError(
                f"gate column {n!r} is z-scored, so it cannot be used as a "
                f"multiplier — the gate reads it raw and needs [0, 1]")
        idx.append(i)
    return tuple(sorted(idx))
