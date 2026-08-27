#!/usr/bin/env python3
"""Fine-tune a **two-class** YOLO on `scripts/hybrid/prepare_yolo_dataset.py`'s
dataset, and report per-class holdout numbers.

Per class, not pooled: `ring_current` and `ring_next` are nothing alike as
detection targets (the next ring is smaller, always occluded, and never
`clear` - measured 0/16 on the first labels), so a single mAP would average
away the only comparison that matters.

Base checkpoint defaults to `yolo11n.pt` - the same "don't hand a tiny
dataset more capacity than it can support" reasoning that picked nano for
the mvp stage, and doubly so here.

**Epochs: 100 with patience 20, not 200.** Measured on the 789-image /
921-label generation (`runs/detect/yolo_hybrid-6/results.csv`):

    90% of peak mAP50 by epoch   5
    95%                by epoch  11
    98%                by epoch  29
    99%                by epoch  43
    peak 0.9572        at epoch 136

Everything after epoch ~43 bought **1% of mAP50 for ~28 minutes of GPU** -
well inside the val-set noise at 132 frames. The 200-epoch default was set
when the training set was 39 images and has been wasting most of every run
since. `patience` matters more than the cap: ultralytics defaults it to 100,
which on a 100-epoch run means "never stop early", so it must be set
explicitly.

Usage:
    .venv/bin/python scripts/hybrid/prepare_yolo_dataset.py
    .venv/bin/python scripts/hybrid/train_yolo.py
    .venv/bin/python scripts/hybrid/train_yolo.py --eval-only <weights.pt>
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from mountnav.stages import kind_dir


def evaluate(weights: Path, data: Path, imgsz: int) -> None:
    """Ultralytics' own validation, printed per class."""
    from ultralytics import YOLO

    model = YOLO(str(weights))
    metrics = model.val(data=str(data), imgsz=imgsz, verbose=False)
    names = model.names
    print(f"\nper-class holdout metrics ({weights.name})")
    print(f"  {'class':>14} {'P':>7} {'R':>7} {'mAP50':>7} {'mAP50-95':>9}")
    try:
        for i, cls_idx in enumerate(metrics.box.ap_class_index):
            p, r, map50, map95 = metrics.box.class_result(i)
            print(f"  {names[int(cls_idx)]:>14} {p:7.3f} {r:7.3f} {map50:7.3f} {map95:9.3f}")
    except (AttributeError, IndexError) as exc:
        print(f"  per-class breakdown unavailable ({exc}); "
              f"overall mAP50={getattr(metrics.box, 'map50', float('nan')):.3f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--data", type=Path, default=None, help="default: data/yolo/<stage>/data.yaml")
    ap.add_argument("--base", default="yolo11n.pt")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--patience", type=int, default=20,
                    help="stop after this many epochs with no improvement; "
                         "ultralytics defaults it to 100, i.e. never on a 100-epoch run")
    ap.add_argument("--imgsz", type=int, default=960)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--name", default=None, help="run name under runs/; default yolo_<stage>")
    ap.add_argument("--eval-only", type=Path, default=None,
                    help="skip training, just validate these weights")
    ap.add_argument("--out", type=Path, default=None,
                    help="where to copy best.pt; default data/models/<stage>/yolo_2class.pt")
    args = ap.parse_args()

    data = args.data or Path("data/yolo") / args.stage / "data.yaml"
    if not data.exists():
        raise SystemExit(f"{data} not found - run scripts/hybrid/prepare_yolo_dataset.py first")

    if args.eval_only is not None:
        evaluate(args.eval_only, data, args.imgsz)
        return

    from ultralytics import YOLO

    model = YOLO(args.base)
    name = args.name or f"yolo_{args.stage}"
    results = model.train(data=str(data), epochs=args.epochs, imgsz=args.imgsz,
                          batch=args.batch, name=name, verbose=False,
                          patience=args.patience)

    best = Path(results.save_dir) / "weights" / "best.pt"
    out = args.out or kind_dir("yolo", args.stage) / "yolo_2class.pt"
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(best, out)
    print(f"\nbest weights -> {out}")
    evaluate(out, data, args.imgsz)


if __name__ == "__main__":
    main()
