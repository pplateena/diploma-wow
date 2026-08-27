#!/usr/bin/env python3
"""Compare policy checkpoints on one holdout, overall and **by slice**.

Built for the one-module-at-a-time programme (2026-08-23): every change
gets measured against the previous best on identical samples, and the
comparison has to be able to say *where* a change acted, not just whether
the aggregate moved.

Slices exist because an aggregate hides a localised effect. Multi-box
inputs (`topk`) can only matter on frames that actually carry more than one
candidate box - 12-20% of frames, measured. Averaging over everything
dilutes a real effect by a factor of five, which is the same mistake the
target-shift sweep exposed: measuring where the mechanism cannot act.

Also reports the **amplitude ratio** (predicted std / human std per axis).
MSE regression to the mean makes hedging optimal, so a model can improve
its RMSE by becoming *more* timid - the ratio is what catches that, and it
is the offline number that has tracked the live yaw complaint most closely.

Usage:
    .venv/bin/python scripts/compare_policies.py \
        data/models/mvp/policy_vector_h8_clean.pt \
        data/models/mvp/policy_vector_h8_clean_topk3.pt
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch

from mountnav.policy.chunks import extract_chunks
from mountnav.policy.features import (
    FeatureConfig, apply_normalization, build_base_matrix, candidate_boxes, stack_history,
)
from mountnav.policy.model import load_policy
from mountnav.policy.training import load_cache
from mountnav.recorder.writer import read_episode


def episode_dirs_for(section: str, plan_path: Path, root: Path) -> list[str]:
    plan = json.loads(plan_path.read_text())
    return [str(root / e["run_hint"]) for e in plan if e["section"] == section]


def frame_box_counts(cache_rows: list[dict], cfg: FeatureConfig) -> np.ndarray:
    """Candidate boxes per frame, after de-duplication - the quantity that
    decides whether a multi-box input could have made any difference."""
    return np.array([len(candidate_boxes(row, cfg.yolo_conf, cfg.dedupe_ios,
                                         cfg.dedupe_mode, cfg.dedupe_max_area_ratio))
                     for row in cache_rows])


def evaluate(path: Path, episode: str, cache_dir: Path, device: str):
    """(pred, target, n_boxes_per_sample) for one checkpoint on one episode."""
    policy = load_policy(path).to(device)
    meta = policy.meta
    cfg = FeatureConfig.from_dict(meta["feature_config"])
    horizon = meta["horizon"]
    shift = meta.get("target_shift", 1)

    _manifest, frames, ticks = read_episode(Path(episode))
    rows = load_cache(episode, cache_dir)
    mat, _mask = build_base_matrix(ticks, rows, cfg)
    mat = apply_normalization(mat, np.asarray(meta["norm_mean"], dtype=np.float32),
                              np.asarray(meta["norm_std"], dtype=np.float32))
    counts = frame_box_counts(rows, cfg)

    samples = extract_chunks(episode, ticks, horizon, stride=1, target_shift=shift)
    target = np.stack([s.target for s in samples])
    feats = np.stack([stack_history(mat, s.frame_idx, cfg.history) for s in samples])
    n_boxes = counts[[s.frame_idx for s in samples]]

    policy.eval()
    with torch.no_grad():
        if policy.kind == "vector":
            pred = policy(torch.from_numpy(feats).to(device)).cpu().numpy()
        else:
            from mountnav.policy.dataset import preprocess_frame
            out = []
            for i in range(0, len(samples), 128):
                batch = samples[i:i + 128]
                imgs = torch.stack([preprocess_frame(frames[s.frame_idx], policy.input_hw)
                                    for s in batch]).to(device)
                if policy.kind == "hybrid":
                    vec = torch.from_numpy(feats[i:i + 128]).to(device)
                    out.append(policy(imgs, vec).cpu().numpy())
                else:
                    out.append(policy(imgs).cpu().numpy())
            pred = np.concatenate(out)
    return pred, target, n_boxes


def report(name: str, pred: np.ndarray, target: np.ndarray, mask: np.ndarray | None = None):
    if mask is not None:
        pred, target = pred[mask], target[mask]
    if not len(pred):
        print(f"  {name:34s}  (no samples)")
        return
    err = pred - target
    rmse = np.sqrt(np.mean(err ** 2))
    ryaw = np.sqrt(np.mean(err[..., 0] ** 2))
    rpitch = np.sqrt(np.mean(err[..., 1] ** 2))
    amp_y = pred[..., 0].std() / max(target[..., 0].std(), 1e-9)
    amp_p = pred[..., 1].std() / max(target[..., 1].std(), 1e-9)
    print(f"  {name:34s} n={len(pred):5d}  rmse {rmse:.4f}  yaw {ryaw:.4f}  "
          f"pitch {rpitch:.4f}  amp_yaw {amp_y:.2f}  amp_pitch {amp_p:.2f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checkpoints", nargs="+", type=Path)
    ap.add_argument("--episode", default="data/episodes/run22")
    ap.add_argument("--cache-dir", type=Path, default=Path("data/policy_cache/mvp"))
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    args = ap.parse_args()

    results = {}
    boxes = None
    for path in args.checkpoints:
        pred, target, n_boxes = evaluate(path, args.episode, args.cache_dir, args.device)
        results[path.stem] = (pred, target)
        boxes = n_boxes
    tgt = next(iter(results.values()))[1]

    print(f"\nholdout {args.episode}  ({len(tgt)} chunks)")
    print(f"candidate boxes per frame: "
          f"0 -> {(boxes == 0).mean():.1%}   1 -> {(boxes == 1).mean():.1%}   "
          f">=2 -> {(boxes >= 2).mean():.1%}\n")

    slices = [("ALL FRAMES", None),
              ("multi-box frames (>=2 candidates)", boxes >= 2),
              ("single-box frames", boxes == 1),
              ("no-detection frames", boxes == 0)]
    for title, mask in slices:
        print(title)
        for name, (pred, target) in results.items():
            report(name, pred, target, mask)
        print()


if __name__ == "__main__":
    main()
