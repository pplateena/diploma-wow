#!/usr/bin/env python3
"""Derive constants from labels instead of guessing them.

The first question it answers is the admission rule: **when is there not
enough evidence to emit anything?** `select.py` currently admits any candidate
scoring above zero, which is a very weak test — on a frame with no ring at all
the `current` head still has some mass somewhere and the `next` head has less
there, so the difference is positive and something gets emitted. Measured:
91.5% of empty frames get a `current` detection.

That threshold cannot be reasoned out; it is a statistical property of the
score distributions. So this script does not sweep one number — it first asks
**which statistic discriminates presence at all**, ranked by AUC, and only
then sweeps the winner.

    .venv/bin/python -u scripts/perception/derive.py
    .venv/bin/python -u scripts/perception/derive.py --stat score

AUC here is the probability that a randomly chosen present-ring frame scores
above a randomly chosen absent-ring frame. 0.5 is useless, 1.0 is perfect
separation. A statistic below ~0.6 cannot support a threshold no matter where
it is placed, which is itself a finding worth having before tuning.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from mountnav.perception_v2.metric import LabelledFrame, score as run_metric
from mountnav.perception_v2.select import SelectParams, select
from mountnav.perception_v2.types import Observation

CLASSES = ("current", "next")


def statistics(obs: Observation, cls: str, params: SelectParams) -> dict[str, float]:
    """Every candidate statistic for the winning candidate of one class.

    Taken from `Decision.considered`, so the winner is available even when the
    current admission rule would have rejected it — which is exactly the
    population the threshold has to be derived over.
    """
    d = select(obs, params).of(cls)
    other = next(c for c in CLASSES if c != cls)
    if d is None or not d.considered:
        return {}
    best = max(d.considered, key=lambda c: c.score)
    s = dict(best.scores)
    mine = float(s.get(f"mass_{cls}", 0.0))
    theirs = float(s.get(f"mass_{other}", 0.0))
    g = obs.grid(cls)
    go = obs.grid(other)
    return {
        "score": float(best.score),
        "mass": mine,
        "margin_ratio": mine / (mine + theirs) if (mine + theirs) > 0 else 0.0,
        "grid_peak": float(g.scores.max()) if g is not None else 0.0,
        "grid_mean": float(g.scores.mean()) if g is not None else 0.0,
        "peak_margin": (float(g.scores.max()) - float(go.scores.max()))
                       if g is not None and go is not None else 0.0,
        "yolo_conf": float(s.get("yolo_conf", 0.0)) if best.rule == "box" else 0.0,
    }


def auc(pos: np.ndarray, neg: np.ndarray) -> float:
    """P(a random positive scores above a random negative). Ties count half."""
    if pos.size == 0 or neg.size == 0:
        return float("nan")
    order = np.argsort(np.concatenate([pos, neg]), kind="mergesort")
    ranks = np.empty(order.size, dtype=float)
    ranks[order] = np.arange(1, order.size + 1)
    # average ranks over ties so a constant statistic scores exactly 0.5
    vals = np.concatenate([pos, neg])
    for v in np.unique(vals):
        m = vals == v
        if m.sum() > 1:
            ranks[m] = ranks[m].mean()
    return float((ranks[:pos.size].sum() - pos.size * (pos.size + 1) / 2)
                 / (pos.size * neg.size))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--obs-root", type=Path, default=Path("data/observations/hybrid"))
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/hybrid/ring_bboxes.json"))
    ap.add_argument("--mass", default="density")
    ap.add_argument("--label-bonus", type=float, default=0.05)
    ap.add_argument("--stat", default=None, help="sweep this one instead of the best")
    args = ap.parse_args()

    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from score import load_labelled                      # noqa: E402

    frames = load_labelled(args.obs_root, args.labels)
    params = SelectParams(mass=args.mass, label_bonus=args.label_bonus)
    print(f"{len(frames)} labelled frames | mass={args.mass} "
          f"label_bonus={args.label_bonus}\n")

    # ---- collect statistics, split by whether the ring is really there
    data: dict[str, dict[str, list[float]]] = {}
    for cls in CLASSES:
        pos, neg = {}, {}
        for f in frames:
            st = statistics(f.obs, cls, params)
            if not st:
                continue
            bucket = pos if cls in f.boxes else neg
            for k, v in st.items():
                bucket.setdefault(k, []).append(v)
        data[cls] = {"pos": pos, "neg": neg}

    print("=== which statistic separates ring-present from ring-absent (AUC)")
    print(f"    {'statistic':14s}" + "".join(f"{c:>12s}" for c in CLASSES))
    keys = sorted(data[CLASSES[0]]["pos"])
    aucs = {}
    for k in keys:
        row = f"    {k:14s}"
        for cls in CLASSES:
            a = auc(np.array(data[cls]["pos"].get(k, [])),
                    np.array(data[cls]["neg"].get(k, [])))
            aucs.setdefault(k, {})[cls] = a
            row += f"{a:12.3f}"
        print(row)

    best_stat = args.stat or max(
        keys, key=lambda k: np.nanmean([aucs[k][c] for c in CLASSES]))
    print(f"\n    best by mean AUC: {best_stat!r}")

    # ---- sweep a threshold on that statistic, per class
    for cls in CLASSES:
        p = np.array(data[cls]["pos"].get(best_stat, []))
        n = np.array(data[cls]["neg"].get(best_stat, []))
        if p.size == 0 or n.size == 0:
            continue
        print(f"\n=== {cls}: threshold sweep on {best_stat!r} "
              f"({p.size} present, {n.size} absent)")
        print(f"    present  p05={np.percentile(p,5):7.4f} med={np.median(p):7.4f}")
        print(f"    absent   med={np.median(n):7.4f} p95={np.percentile(n,95):7.4f}")
        print(f"    {'thresh':>9s}{'keeps present':>15s}{'rejects absent':>16s}"
              f"{'F1':>8s}")
        cuts = np.unique(np.percentile(np.concatenate([p, n]),
                                       np.arange(0, 100, 5)))
        best = None
        for t in cuts:
            tp = float((p >= t).mean())
            tn = float((n >= t).mean())
            prec = (p >= t).sum() / max((p >= t).sum() + (n >= t).sum(), 1)
            f1 = 2 * prec * tp / (prec + tp) if (prec + tp) > 0 else 0.0
            print(f"    {t:9.4f}{tp:14.1%}{1-tn:16.1%}{f1:8.3f}")
            if best is None or f1 > best[1]:
                best = (float(t), f1)
        print(f"    -> best F1 at threshold {best[0]:.4f} (F1 {best[1]:.3f})")


if __name__ == "__main__":
    main()
