#!/usr/bin/env python3
"""Train the per-box condition predictor (occlusion + traversability).

Trained on **matched detector predictions**, not on ground-truth boxes.
Running the detector over the labelled frames and letting each prediction
inherit the label of the GT box it overlaps means train and inference see
the same box distribution - including the detector's own offsets and
under-sized boxes. Training on GT boxes and running on predicted ones is the
classic mismatch, and it would show up as a predictor that works offline and
not live.

Two consequences, both deliberate:

- Frames where the detector finds nothing contribute nothing. That is
  self-consistent: with no detection there is no box to classify, and the
  policy feature is simply absent (the `present` flag already covers it).
- **Every training sample is a box that matched a labelled ring**, so
  ring-presence is constant across the set and carries zero signal. Without
  that, the head could score well by learning "is there a ring here"
  instead of "is it traversable" - the degenerate solution.

Box jitter augments each sample, both because ~40 constrained positives is
very little and because it makes the head robust to the localisation error
it will actually meet.

Usage:
    .venv/bin/python scripts/hybrid/train_condition.py
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import numpy as np
import torch
from transformers import AutoImageProcessor, AutoModel

from mountnav.perception.condition import (
    CONSTRAINED, OPEN, ConditionNet, binary_traversability, box_geometry, feature_dim,
    pool_region, save_condition_net,
)
from mountnav.perception.dino_head import MODEL_NAME, default_device
from mountnav.perception.head_training import PatchCache
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame
from mountnav.stages import default_model, get_stage, kind_dir, labels_path, model_path
from mountnav.viewer.boxes_geom import box_iou
from mountnav.viewer.labels_io import CURRENT, OCCLUSIONS, load_labels, trainable

MATCH_IOU = 0.3          # a prediction "is" a GT ring if it overlaps this much

#: Below this many constrained boxes in val, AUC says nothing - it is one or
#: two rank comparisons. Gating on the count stops the script reporting a
#: coin-flip as a result.
MIN_VAL_POSITIVES = 5


def jitter(bbox: list[float], rng: random.Random, scale: float = 0.08) -> list[float]:
    """Perturb position and size - the localisation error the predictor will
    meet live, and cheap augmentation for a very small positive set."""
    u0, v0, u1, v1 = bbox
    w, h = abs(u1 - u0), abs(v1 - v0)
    du, dv = rng.uniform(-scale, scale) * w, rng.uniform(-scale, scale) * h
    sw, sh = 1 + rng.uniform(-scale, scale), 1 + rng.uniform(-scale, scale)
    cu, cv = (u0 + u1) / 2 + du, (v0 + v1) / 2 + dv
    return [cu - w * sw / 2, cv - h * sh / 2, cu + w * sw / 2, cv + h * sh / 2]


def build_samples(labels, stage: str, device: str, cache: PatchCache,
                  n_jitter: int, rng: random.Random):
    """(X, y_occlusion, y_traverse, mask) over matched predictions."""
    yolo = YoloRingDetector(default_model("yolo", stage), conf_threshold=0.25,
                            device=device, target_class=None)
    head_path = model_path(f"dino_head_{CURRENT}.pt", stage)
    head = TrainedHeadDetector(load_head(head_path), device=device) \
        if head_path.exists() else None

    xs, occ_y, trav_y, trav_mask = [], [], [], []
    matched = missed = 0
    for lbl in labels:
        gt = [b for b in lbl["boxes"] if b.get("cls", CURRENT) == CURRENT]
        if not gt:
            continue
        _m, frames, ticks = read_episode(Path(lbl["episode"]))
        i = lbl["frame_idx"]
        frame = Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick, image=frames[i],
                      telem=ticks[i].telem)
        preds = [b for b in yolo.all_boxes(frame, conf_floor=0.25)
                 if len(b) < 6 or b[5] == "ring_current"]
        patches, gh, gw, _w, _h = cache.get(lbl["episode"], i)
        scores = None
        if head is not None:
            s, _gh, _gw = head.score_grid(frame)
            scores = s.reshape(gh, gw)

        for u, v, conf, bw, bh, *_rest in preds:
            corners = [u - bw / 2, v - bh / 2, u + bw / 2, v + bh / 2]
            best = max(gt, key=lambda b: box_iou(corners, b["bbox"]))
            if box_iou(corners, best["bbox"]) < MATCH_IOU:
                continue          # a prediction matching no labelled ring
            matched += 1
            binary = binary_traversability(best.get("traversable"))
            for k in range(n_jitter + 1):
                box = corners if k == 0 else jitter(corners, rng)
                feat = [pool_region(patches, gh, gw, box), box_geometry(box)]
                if scores is not None:
                    inner = pool_region(np.stack([scores.reshape(-1)] * 1, axis=-1),
                                        gh, gw, box)
                    feat.append(np.array([inner[0], float(scores.max())], dtype=np.float32))
                else:
                    feat.append(np.zeros(2, dtype=np.float32))
                feat.append(np.array([conf], dtype=np.float32))
                xs.append(np.concatenate(feat))
                occ_y.append(OCCLUSIONS.index(best.get("occlusion", "clear")))
                trav_y.append(1.0 if binary == CONSTRAINED else 0.0)
                trav_mask.append(binary is not None)
        if not preds:
            missed += 1
    print(f"  {matched} predictions matched a labelled ring; "
          f"{missed} frames had no detection at all")
    if not xs:
        raise SystemExit("no matched predictions - is the detector trained?")
    return (np.stack(xs), np.array(occ_y), np.array(trav_y, dtype=np.float32),
            np.array(trav_mask))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--epochs", type=int, default=300)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--weight-decay", type=float, default=1e-3)
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--jitter", type=int, default=4, help="extra jittered copies per box")
    ap.add_argument("--aux-weight", type=float, default=0.5,
                    help="weight of the auxiliary occlusion loss")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    stage = get_stage(args.stage)
    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    device = default_device()
    labels = trainable(load_labels(labels_path(args.stage)))
    hold = set(stage.holdout)
    train_lbl = [l for l in labels if Path(l["episode"]).name not in hold]
    val_lbl = [l for l in labels if Path(l["episode"]).name in hold]
    print(f"stage {args.stage!r}: {len(train_lbl)} train / {len(val_lbl)} val frames")

    proc = AutoImageProcessor.from_pretrained(MODEL_NAME)
    backbone = AutoModel.from_pretrained(MODEL_NAME).to(device).eval()
    cache = PatchCache(backbone, proc)

    print("train:")
    xtr, otr, ttr, mtr = build_samples(train_lbl, args.stage, device, cache, args.jitter, rng)
    print("val:")
    xva, ova, tva, mva = build_samples(val_lbl, args.stage, device, cache, 0, rng)
    print(f"\nfeatures {xtr.shape[1]} (expected {feature_dim()})   "
          f"train {len(xtr)} samples, {int(ttr[mtr].sum())} constrained of {int(mtr.sum())}")

    mean, std = xtr.mean(0), xtr.std(0) + 1e-6
    xt = torch.from_numpy((xtr - mean) / std).float().to(device)
    xv = torch.from_numpy((xva - mean) / std).float().to(device)
    ot = torch.from_numpy(otr).long().to(device)
    tt = torch.from_numpy(ttr).to(device)
    mt = torch.from_numpy(mtr).to(device)

    net = ConditionNet(dim=xtr.shape[1], hidden=args.hidden).to(device)
    opt = torch.optim.Adam(net.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    pos = max(float(ttr[mtr].sum()), 1.0)
    pos_weight = torch.tensor((mtr.sum() - pos) / pos, device=device)
    bce = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    ce = torch.nn.CrossEntropyLoss()

    net.train()
    for epoch in range(args.epochs):
        opt.zero_grad()
        occ_logits, trav_logits = net(xt)
        loss = args.aux_weight * ce(occ_logits, ot)
        if mt.any():
            loss = loss + bce(trav_logits[mt], tt[mt])
        loss.backward()
        opt.step()
        if epoch % max(1, args.epochs // 5) == 0 or epoch == args.epochs - 1:
            print(f"  epoch {epoch + 1}/{args.epochs}  loss={loss.item():.4f}")

    net.eval()
    with torch.no_grad():
        occ_logits, trav_logits = net(xv)
        occ_pred = occ_logits.argmax(1).cpu().numpy()
        p = torch.sigmoid(trav_logits).cpu().numpy()
    print(f"\nheld-out ({len(xva)} matched predictions on {len(val_lbl)} val frames)")
    majority = np.bincount(ova).max() / max(len(ova), 1)
    acc = (occ_pred == ova).mean()
    print(f"  occlusion accuracy : {acc:.2f}   (majority class {majority:.2f})"
          + ("   -> BEATS the trivial baseline" if acc > majority
             else "   -> does NOT beat always-predict-majority"))
    if mva.any() and len(set(tva[mva])) > 1:
        order = np.argsort(p[mva])
        y = tva[mva][order]
        ranks = np.arange(len(y))
        n_pos, n_neg = y.sum(), len(y) - y.sum()
        auc = (ranks[y == 1].sum() - n_pos * (n_pos - 1) / 2) / (n_pos * n_neg)
        print(f"  traversability AUC : {auc:.2f}   "
              f"({int(n_pos)} constrained / {int(n_neg)} open)")
        # AUC is meaningless below a handful of positives - with n_pos=1 it
        # only asks where one box ranked. Gate on the count first, or the
        # script cheerfully declares a coin-flip production-ready.
        if n_pos < MIN_VAL_POSITIVES:
            print(f"  -> NOT MEASURABLE: only {int(n_pos)} constrained box(es) in val, "
                  f"need >= {MIN_VAL_POSITIVES}. Label more holdout frames that "
                  f"contain blocked/partial rings.")
        elif auc >= 0.7:
            print("  -> usable as a policy input")
        else:
            print("  -> BELOW 0.7 - do not feed this to the policy; a noisy "
                  "reliability signal is worse than none")
    else:
        print("  traversability AUC : n/a - val set has only one class")

    out = args.out or kind_dir("head", args.stage) / "condition.pt"
    out.parent.mkdir(parents=True, exist_ok=True)
    save_condition_net(net, out, {"stage": args.stage, "norm_mean": mean.tolist(),
                                  "norm_std": std.tolist(), "occlusions": list(OCCLUSIONS),
                                  "n_train": len(xtr), "jitter": args.jitter})
    print(f"saved -> {out}")


if __name__ == "__main__":
    main()
