#!/usr/bin/env python3
"""Condition-predictor experiments under episode-grouped cross-validation.

**Why CV and not the holdout.** The val set carries exactly 1 constrained
box against 21 open, so any traversability number computed on it is one rank
comparison, not a measurement (`train_condition.py` refuses to report one).
Grouped k-fold over the *training* episodes gives a real estimate from the
data that exists. Grouped by episode, never by box - frames within a run are
near-duplicates and a box-level split would leak the same ring into both
sides and inflate everything.

Features are extracted once (the DINOv2 forwards are the expensive part) and
every configuration is a cheap slice or re-sample of that matrix, so a dozen
theories cost one pass.

Jitter is applied to training folds only. A jittered copy of a validation
box is the same box, so scoring on one measures memorisation.

Usage:
    .venv/bin/python scripts/hybrid/sweep_condition.py
"""
from __future__ import annotations

import argparse
import random
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from transformers import AutoImageProcessor, AutoModel

from mountnav.perception.condition import (
    CONSTRAINED, ConditionNet, binary_traversability, box_geometry, pool_region,
)
from mountnav.perception.dino_head import MODEL_NAME, default_device
from mountnav.perception.head_training import PatchCache
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame
from mountnav.stages import default_model, get_stage, labels_path, model_path
from mountnav.viewer.boxes_geom import box_iou
from mountnav.viewer.labels_io import CURRENT, OCCLUSIONS, load_labels, trainable

MATCH_IOU = 0.3
PATCH_DIM = 384
INNER = slice(0, PATCH_DIM)
MARGIN = slice(PATCH_DIM, 2 * PATCH_DIM)
GEOM = slice(2 * PATCH_DIM, 2 * PATCH_DIM + 6)
SCALARS = slice(2 * PATCH_DIM + 6, 2 * PATCH_DIM + 9)


def jitter(bbox, rng, scale=0.08):
    u0, v0, u1, v1 = bbox
    w, h = abs(u1 - u0), abs(v1 - v0)
    cu = (u0 + u1) / 2 + rng.uniform(-scale, scale) * w
    cv = (v0 + v1) / 2 + rng.uniform(-scale, scale) * h
    sw, sh = w * (1 + rng.uniform(-scale, scale)), h * (1 + rng.uniform(-scale, scale))
    return [cu - sw / 2, cv - sh / 2, cu + sw / 2, cv + sh / 2]


def extract(labels, stage, device, cache, rng, use_gt: bool):
    """One row per box. `use_gt=True` uses the labelled box directly instead
    of a matched detector prediction - more data, at the cost of the
    train/inference mismatch that matched predictions exist to avoid."""
    yolo = YoloRingDetector(default_model("yolo", stage), conf_threshold=0.25,
                            device=device, target_class=None)
    hp = model_path(f"dino_head_{CURRENT}.pt", stage)
    head = TrainedHeadDetector(load_head(hp), device=device) if hp.exists() else None

    X, occ, trav, mask, group = [], [], [], [], []
    for lbl in labels:
        gt = [b for b in lbl["boxes"] if b.get("cls", CURRENT) == CURRENT]
        if not gt:
            continue
        _m, frames, ticks = read_episode(Path(lbl["episode"]))
        i = lbl["frame_idx"]
        frame = Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick, image=frames[i],
                      telem=ticks[i].telem)
        patches, gh, gw, _w, _h = cache.get(lbl["episode"], i)
        scores = head.score_grid(frame)[0].reshape(gh, gw) if head else None

        if use_gt:
            boxes = [(b["bbox"], 1.0, b) for b in gt]
        else:
            boxes = []
            for u, v, conf, bw, bh, *rest in yolo.all_boxes(frame, conf_floor=0.25):
                if rest and rest[0] != "ring_current":
                    continue
                corners = [u - bw / 2, v - bh / 2, u + bw / 2, v + bh / 2]
                best = max(gt, key=lambda b: box_iou(corners, b["bbox"]))
                if box_iou(corners, best["bbox"]) >= MATCH_IOU:
                    boxes.append((corners, conf, best))

        for corners, conf, label in boxes:
            feat = [pool_region(patches, gh, gw, corners), box_geometry(corners)]
            if scores is not None:
                pooled = pool_region(scores.reshape(-1, 1), gh, gw, corners)
                feat.append(np.array([pooled[0], float(scores.max()), conf], np.float32))
            else:
                feat.append(np.array([0.0, 0.0, conf], np.float32))
            X.append(np.concatenate(feat))
            occ.append(OCCLUSIONS.index(label.get("occlusion") or "clear"))
            b = binary_traversability(label.get("traversable"))
            trav.append(1.0 if b == CONSTRAINED else 0.0)
            mask.append(b is not None)
            group.append(Path(lbl["episode"]).name)
    return (np.stack(X), np.array(occ), np.array(trav, np.float32),
            np.array(mask), np.array(group))


def auc(scores, y):
    if len(set(y)) < 2:
        return float("nan")
    order = np.argsort(scores)
    ranks = np.arange(len(y))
    yy = y[order]
    n_pos, n_neg = yy.sum(), len(yy) - yy.sum()
    return (ranks[yy == 1].sum() - n_pos * (n_pos - 1) / 2) / (n_pos * n_neg)


def run_fold(xtr, ytr, xva, yva, otr, ova, *, linear, balance, epochs, rng, device,
             aux_weight=0.5):
    """Train one fold, return (traversability AUC, occlusion accuracy)."""
    if balance and ytr.sum() > 0:
        pos = np.flatnonzero(ytr == 1)
        neg = np.flatnonzero(ytr == 0)
        keep = rng.sample(list(neg), min(len(neg), len(pos)))
        idx = np.array(sorted([*pos, *keep]))
        xtr, ytr, otr = xtr[idx], ytr[idx], otr[idx]

    mean, std = xtr.mean(0), xtr.std(0) + 1e-6
    xt = torch.from_numpy((xtr - mean) / std).float().to(device)
    xv = torch.from_numpy((xva - mean) / std).float().to(device)
    yt = torch.from_numpy(ytr).to(device)
    ot = torch.from_numpy(otr).long().to(device)

    net = ConditionNet(dim=xtr.shape[1], hidden=(0 if linear else 64)).to(device) \
        if not linear else _LinearCondition(xtr.shape[1]).to(device)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3, weight_decay=1e-3)
    pos_n = max(float(ytr.sum()), 1.0)
    bce = torch.nn.BCEWithLogitsLoss(
        pos_weight=torch.tensor((len(ytr) - pos_n) / pos_n, device=device))
    ce = torch.nn.CrossEntropyLoss()
    net.train()
    for _ in range(epochs):
        opt.zero_grad()
        o, t = net(xt)
        loss = bce(t, yt) + (aux_weight * ce(o, ot) if aux_weight else 0.0)
        loss.backward()
        opt.step()
    net.eval()
    with torch.no_grad():
        o, t = net(xv)
        p = torch.sigmoid(t).cpu().numpy()
        opred = o.argmax(1).cpu().numpy()
    return auc(p, yva), float((opred == ova).mean())


class _LinearCondition(torch.nn.Module):
    """No hidden layer - with ~40 positives, capacity is rarely the limit."""

    def __init__(self, dim: int, n_occlusion: int = len(OCCLUSIONS)) -> None:
        super().__init__()
        self.occ = torch.nn.Linear(dim, n_occlusion)
        self.trav = torch.nn.Linear(dim, 1)

    def forward(self, x):
        return self.occ(x), self.trav(x).squeeze(-1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--epochs", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--repeats", type=int, default=1,
                    help="re-run CV with different fold splits; reports spread")
    ap.add_argument("--only", nargs="*", default=None,
                    help="substring filter on configuration names")
    args = ap.parse_args()

    device = default_device()
    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    stage = get_stage(args.stage)
    labels = trainable(load_labels(labels_path(args.stage)))
    hold = set(stage.holdout)
    train_lbl = [l for l in labels if Path(l["episode"]).name not in hold]

    proc = AutoImageProcessor.from_pretrained(MODEL_NAME)
    backbone = AutoModel.from_pretrained(MODEL_NAME).to(device).eval()
    cache = PatchCache(backbone, proc)

    sets = {}
    for tag, use_gt in (("matched", False), ("gt_boxes", True)):
        X, occ, trav, mask, group = extract(train_lbl, args.stage, device, cache, rng, use_gt)
        sets[tag] = (X[mask], occ[mask], trav[mask], group[mask])
        n = int(trav[mask].sum())
        print(f"{tag:9s}: {mask.sum()} boxes with a traversability answer, "
              f"{n} constrained ({n / max(mask.sum(), 1):.0%}), "
              f"{len(set(group[mask]))} episodes")

    configs = [
        ("baseline (mlp, pos_weight)",      "matched",  dict(linear=False, balance=False)),
        ("balanced (undersample open)",     "matched",  dict(linear=False, balance=True)),
        ("linear probe",                    "matched",  dict(linear=True, balance=False)),
        ("linear + balanced",               "matched",  dict(linear=True, balance=True)),
        ("no aux occlusion loss",           "matched",  dict(linear=False, balance=True,
                                                             aux_weight=0.0)),
        ("GT boxes (more data, mismatch)",  "gt_boxes", dict(linear=False, balance=True)),
    ]
    slices = {"all": None, "interior only": INNER, "no patches": None}

    if args.only:
        configs = [c for c in configs if any(o in c[0] for o in args.only)]
    print(f"\n{args.folds}-fold CV grouped by EPISODE x {args.repeats} repeats   "
          f"(AUC 0.5 = chance)\n")
    print(f"{'configuration':34s} {'features':14s} {'trav AUC (mean +- sd)':>24s}")
    print("-" * 74)
    for name, tag, kw in configs:
        for feat_name in ("all", "interior only", "no patches"):
            X, occ, trav, group = sets[tag]
            if feat_name == "interior only":
                Xu = np.concatenate([X[:, INNER], X[:, GEOM], X[:, SCALARS]], axis=1)
            elif feat_name == "no patches":
                Xu = np.concatenate([X[:, GEOM], X[:, SCALARS]], axis=1)
            else:
                Xu = X
            per_repeat = []
            for rep in range(args.repeats):
                eps = sorted(set(group))
                random.Random(args.seed + rep).shuffle(eps)
                folds = [eps[i::args.folds] for i in range(args.folds)]
                aucs = []
                for held in folds:
                    va = np.isin(group, held)
                    if not va.any() or len(set(trav[va])) < 2:
                        continue
                    a, _acc = run_fold(Xu[~va], trav[~va], Xu[va], trav[va],
                                       occ[~va], occ[va], epochs=args.epochs,
                                       rng=rng, device=device, **kw)
                    aucs.append(a)
                if aucs:
                    per_repeat.append(np.mean(aucs))
            if not per_repeat:
                print(f"{name:34s} {feat_name:14s}  (no fold had both classes)")
                continue
            m, sd = np.mean(per_repeat), np.std(per_repeat)
            print(f"{name:34s} {feat_name:14s} {m:14.2f} +- {sd:.2f}"
                  f"   (n={len(per_repeat)} repeats)")


if __name__ == "__main__":
    main()
