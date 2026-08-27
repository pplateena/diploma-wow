#!/usr/bin/env python3
"""Train one DINOv2 patch head **per ring class** for the hybrid stage.

Two heads, not one two-output head (docs/devlog.md 2026-08-23): the
backbone forward is shared and an extra MLP over the same patch grid costs
~0.05ms, so a second head is nearly free - and separate heads can carry
independent thresholds, which `current` and `next` will need since their
precision/recall tradeoffs are nothing alike.

Each head's negatives include the *other* class's boxes, so the `current`
head is explicitly taught to reject `next` rings rather than never having
seen one. That is the multi-ring failure the two-class split exists to fix,
and this is where it gets fixed.

Holdout comes from `data/stages.json`, not a constant in this file - the two
mvp scripts each carried their own copy and drifted apart.

Usage:
    .venv/bin/python scripts/hybrid/train_dino_heads.py
    .venv/bin/python scripts/hybrid/train_dino_heads.py --kind linear --epochs 600
"""
from __future__ import annotations

import argparse
from pathlib import Path

from transformers import AutoImageProcessor, AutoModel

from mountnav.perception.dino_head import MODEL_NAME, default_device
from mountnav.perception.head_training import (
    PatchCache, build_patches, sweep_thresholds, train_head,
)
from mountnav.perception.trained_head import save_head
from mountnav.stages import get_stage, kind_dir, labels_path
from mountnav.viewer.labels_io import CLASSES, CURRENT, load_labels, trainable

SCORE_THRESHOLDS = (0.90, 0.96, 0.98)
REGION_THRESHOLDS = (0.90, 0.95)
SIZE_THRESHOLDS = (None, 0.995)


def boxes_for(cls: str):
    """`label -> [bbox, ...]` of this head's class only."""
    return lambda lbl: [b["bbox"] for b in lbl["boxes"] if b.get("cls", CURRENT) == cls]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--classes", nargs="+", default=list(CLASSES))
    ap.add_argument("--kind", choices=("linear", "mlp"), default="mlp")
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--epochs", type=int, default=400)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--negative-ratio", type=float, default=20.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--holdout", nargs="+", default=None,
                    help="val episodes, overriding the stage's declared holdout "
                         "— which is all CLEAN runs, so by default every "
                         "policy-flight label lands in train and the val split "
                         "cannot measure transfer to the distribution the head "
                         "actually fails on")
    ap.add_argument("--out-dir", type=Path, default=None,
                    help="default: data/models/<stage>/")
    args = ap.parse_args()

    stage = get_stage(args.stage)
    out_dir = args.out_dir or kind_dir("head", args.stage)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw = load_labels(labels_path(args.stage))
    labels = trainable(raw)          # skipped frames are not data
    if len(raw) != len(labels):
        print(f"excluded {len(raw) - len(labels)} skipped frames (not negatives)")
    if not labels:
        raise SystemExit(f"no labels in stage {args.stage!r}")
    holdout_names = set(args.holdout) if args.holdout else set(stage.holdout)
    train = [l for l in labels if Path(l["episode"]).name not in holdout_names]
    val = [l for l in labels if Path(l["episode"]).name in holdout_names]
    print(f"stage {args.stage!r}: {len(train)} train frames, {len(val)} val frames "
          f"(holdout: {', '.join(sorted(holdout_names))})")
    if not val:
        print("  !! no val frames - the table below will be empty; label some "
              "holdout frames (docs/LABELING.md)")

    device = default_device()
    processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
    model = AutoModel.from_pretrained(MODEL_NAME).to(device).eval()
    # one forward per frame, shared across both heads
    cache = PatchCache(model, processor)

    for cls in args.classes:
        select = boxes_for(cls)
        n_boxes = sum(len(select(l)) for l in train)
        print(f"\n=== head: {cls}  ({n_boxes} boxes in train) ===")
        if n_boxes == 0:
            print("  no boxes of this class - skipped")
            continue
        x, y = build_patches(train, cache, select)
        head = train_head(x, y, kind=args.kind, hidden=args.hidden, epochs=args.epochs,
                          lr=args.lr, negative_ratio=args.negative_ratio, seed=args.seed,
                          device=device)
        out = out_dir / f"dino_head_{cls}.pt"
        save_head(head, out, args.kind)
        print(f"  saved -> {out}")
        if val:
            print(f"  holdout sweep ({cls}):")
            sweep_thresholds(head, val, cache, select, device=device,
                             score_thresholds=SCORE_THRESHOLDS,
                             region_thresholds=REGION_THRESHOLDS,
                             size_thresholds=SIZE_THRESHOLDS)


if __name__ == "__main__":
    main()
