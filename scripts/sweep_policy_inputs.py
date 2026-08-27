#!/usr/bin/env python3
"""Input-combination sweep for the pixel-free VectorPolicy (variant B).

The screening instrument (docs/devlog.md 2026-08-23): a VectorPolicy
trains in seconds, so the whole input-combo grid — telemetry in/out,
uv_rate three ways, top-k, source flag, history lengths — runs in
minutes. The winning input set gets promoted into the expensive hybrid
(frame + vector) training.

Same episode selection/holdout/gating as scripts/train_policy.py
(sections from data/course_plan.json, optimal-only by default), same
metrics/baselines (mountnav.policy.eval), identical holdout samples for
every combo — one table, directly comparable rows.

Usage:
.venv/bin/python scripts/sweep_policy_inputs.py
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import torch

from mountnav.policy.chunks import extract_chunks
from mountnav.policy.eval import (
    baseline_repeat_prev, baseline_train_mean, baseline_zero, chunk_metrics,
    format_metrics_table,
)
from mountnav.policy.features import FeatureConfig
from mountnav.policy.training import (
    assemble_features, build_episode_matrices, default_cache_dir, fit_normalization,
    normalize_all, predict_vector, train_vector_policy,
)
from mountnav.recorder.writer import read_episode

import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("train_policy", Path(__file__).parent / "train_policy.py")
_tp = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_tp)  # reuse discover_episodes/load_sections, single source of truth

# The agreed grid (2026-08-23 input discussion). Names show up in the table.
COMBOS: dict[str, FeatureConfig] = {
    "det_only":            FeatureConfig(use_telemetry=False),
    "det+telem":           FeatureConfig(),
    "det+telem+uvrate":    FeatureConfig(use_uv_rate=True),
    "det+telem+top3":      FeatureConfig(topk=3),
    "det+telem+source":    FeatureConfig(use_source=True),
    "full_state":          FeatureConfig(topk=3, use_source=True),
    "full+hist8":          FeatureConfig(topk=3, use_source=True, history=8),
    "full+hist8+uvrate":   FeatureConfig(topk=3, use_source=True, history=8, use_uv_rate=True),
    "telem_only_control":  FeatureConfig(use_telemetry=True, use_conf=False),  # det uv still in
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--course-plan", type=Path, default=Path("data/course_plan.json"))
    ap.add_argument("--sections", nargs="+", default=["optimal"])
    ap.add_argument("--holdout", nargs="+", default=["run5"])
    ap.add_argument("--cache-dir", type=Path, default=default_cache_dir())
    ap.add_argument("--horizon", type=int, default=8)
    ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--epochs", type=int, default=300)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    section_map = _tp.load_sections(args.course_plan)
    episodes = _tp.discover_episodes(args.episodes_root, set(args.sections), section_map)
    holdout_names = set(args.holdout)
    train_eps = [str(p) for p in episodes if p.name not in holdout_names]
    holdout_eps = [str(p) for p in episodes if p.name in holdout_names]
    print(f"train: {[Path(p).name for p in train_eps]}  holdout: "
          f"{[Path(p).name for p in holdout_eps]}")

    train_samples, holdout_samples = [], []
    for ep in train_eps:
        _, _, ticks = read_episode(Path(ep))
        train_samples += extract_chunks(ep, ticks, args.horizon, stride=args.stride)
    for ep in holdout_eps:
        _, _, ticks = read_episode(Path(ep))
        holdout_samples += extract_chunks(ep, ticks, args.horizon, stride=args.stride)
    print(f"{len(train_samples)} train / {len(holdout_samples)} holdout chunks\n")

    train_targets = np.stack([s.target for s in train_samples])
    holdout_targets = np.stack([s.target for s in holdout_samples])
    prev_actions = np.stack([s.prev_action for s in holdout_samples])

    baselines = {
        "zero": chunk_metrics(baseline_zero(holdout_targets), holdout_targets),
        "repeat_prev": chunk_metrics(baseline_repeat_prev(prev_actions, args.horizon),
                                     holdout_targets),
        "train_mean": chunk_metrics(baseline_train_mean(train_targets, len(holdout_targets)),
                                    holdout_targets),
    }

    rows: dict[str, dict] = {}
    for name, cfg in COMBOS.items():
        mats, cont_mask = build_episode_matrices(train_eps + holdout_eps, cfg, args.cache_dir)
        mean, std = fit_normalization({ep: mats[ep] for ep in train_eps}, cont_mask)
        mats = normalize_all(mats, mean, std)
        x_train = assemble_features(train_samples, mats, cfg)
        x_hold = assemble_features(holdout_samples, mats, cfg)
        policy = train_vector_policy(x_train, train_targets, horizon=args.horizon,
                                     hidden=args.hidden, epochs=args.epochs,
                                     seed=args.seed, device=device)
        pred = predict_vector(policy, x_hold, device)
        rows[name] = chunk_metrics(pred, holdout_targets)
        print(f"done: {name} (dim={x_train.shape[1]})")

    print("\n=== input-combination sweep (VectorPolicy, no pixels), degrees ===")
    print(format_metrics_table({**rows, **baselines}))


if __name__ == "__main__":
    main()
