#!/usr/bin/env python3
"""Fine-tune YOLO on `scripts/prepare_yolo_dataset.py`'s dataset and
holdout-evaluate it with the exact same metric definitions and held-out
episodes as `scripts/train_dino_head.py`'s table (supervisor-requested
comparison, docs/devlog.md 2026-08-21) - mean/median position error (px),
mean size error (apparent-radius px), n_missed, fp_rate, so the two
detectors' numbers are directly comparable, not just eyeballed.

Base checkpoint defaults to `yolov8n.pt` (nano, ~3M params) - the training
set has ~130 positive images, the same "don't hand a tiny dataset more
capacity than it can support" reasoning that picked `LinearHead` over
`MlpHead` for the DINO trained head (docs/devlog.md, 2026-08-21 MLP
result). Ultralytics auto-downloads the base checkpoint to the cwd on
first use (gitignored - see `/*.pt` in .gitignore) and fine-tunes all
layers except the final DFL conv (its own default behavior, not something
this script configures).

Unlike DINO's score_threshold/region_threshold/size_threshold sweep
(three axes, because a score-field needs flood-fill localization), YOLO
regresses a box directly - just one axis to sweep here, the confidence
threshold on the single highest-confidence box per frame (this project
only ever expects one gold ring in view at a time, same "best box wins"
assumption `localize_from_scores` makes about the best-scoring patch).

Usage:
    .venv/bin/python scripts/prepare_yolo_dataset.py
    .venv/bin/python scripts/train_yolo.py --epochs 100
    .venv/bin/python scripts/train_yolo.py --eval-only runs/yolo_ring/train/weights/best.pt
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

from PIL import Image
from ultralytics import YOLO

# Must match scripts/train_dino_head.py / scripts/prepare_yolo_dataset.py exactly.
HOLDOUT_EPISODES = {
    "data/episodes/run5", "data/episodes/run10", "data/episodes/run15", "data/episodes/run20",
}


def evaluate_on_holdout(model: YOLO, val_images_dir: Path, holdout_gold: list[dict],
                         holdout_no_ring: list[dict], conf_thresholds: list[float]) -> None:
    """Runs inference once per holdout image at the lowest requested
    confidence (catches every box any higher threshold in the sweep could
    want), caches the single highest-confidence box per image, then
    re-thresholds cheaply - same cache-once-sweep-cheaply shape as
    train_dino_head.py's evaluate_on_holdout."""
    min_conf = min(conf_thresholds)
    cache: dict[str, tuple[float, float, float, float, float] | None] = {}

    def predict(stem: str) -> tuple[float, float, float, float, float] | None:
        """(conf, x1, y1, x2, y2) in pixels for the top box, or None."""
        if stem not in cache:
            result = model.predict(str(val_images_dir / f"{stem}.jpg"), conf=min_conf,
                                    verbose=False)[0]
            if len(result.boxes) == 0:
                cache[stem] = None
            else:
                best = int(result.boxes.conf.argmax())
                x1, y1, x2, y2 = (float(v) for v in result.boxes.xyxy[best])
                cache[stem] = (float(result.boxes.conf[best]), x1, y1, x2, y2)
        return cache[stem]

    header = (f"{'conf_th':>8} {'mean_pos':>9} {'median_pos':>11} {'mean_size':>10} "
              f"{'n_missed':>9} {'fp_rate':>8}")
    print(header)
    print("-" * len(header))
    for ct in conf_thresholds:
        pos_errs, size_errs = [], []
        n_missed = 0
        for lbl in holdout_gold:
            stem = f"{Path(lbl['episode']).name}_{lbl['frame_idx']}"
            with Image.open(val_images_dir / f"{stem}.jpg") as im:
                w, h = im.size
            pred = predict(stem)
            if pred is None or pred[0] < ct:
                n_missed += 1
                continue
            _, x1, y1, x2, y2 = pred
            u = ((x1 + x2) / 2 / w) * 2 - 1
            v = ((y1 + y2) / 2 / h) * 2 - 1
            u0, v0, u1, v1 = lbl["bbox"]
            gt_center = ((u0 + u1) / 2, (v0 + v1) / 2)
            gt_area_px = abs(u1 - u0) * (w / 2) * abs(v1 - v0) * (h / 2)
            dx, dy = (u - gt_center[0]) * (w / 2), (v - gt_center[1]) * (h / 2)
            pos_errs.append(math.hypot(dx, dy))
            if gt_area_px > 0:
                gt_radius_px = math.sqrt(gt_area_px / math.pi)
                pred_radius_px = math.sqrt(max((x2 - x1) * (y2 - y1), 1.0) / math.pi)
                size_errs.append(abs(pred_radius_px - gt_radius_px))

        n_fp = 0
        for lbl in holdout_no_ring:
            stem = f"{Path(lbl['episode']).name}_{lbl['frame_idx']}"
            pred = predict(stem)
            if pred is not None and pred[0] >= ct:
                n_fp += 1
        fp_rate = n_fp / len(holdout_no_ring) if holdout_no_ring else float("nan")

        mean_pos = sum(pos_errs) / len(pos_errs) if pos_errs else float("nan")
        median_pos = statistics.median(pos_errs) if pos_errs else float("nan")
        mean_size = sum(size_errs) / len(size_errs) if size_errs else float("nan")
        print(f"{ct:8.2f} {mean_pos:9.1f} {median_pos:11.1f} {mean_size:10.1f} "
              f"{n_missed:9d} {fp_rate:8.2f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("data/yolo/data.yaml"))
    ap.add_argument("--labels", type=Path, default=Path("data/labels/mvp/ring_bboxes.json"),
                     help="ground truth for the holdout eval table - same source file "
                          "scripts/prepare_yolo_dataset.py read from")
    ap.add_argument("--model", default="yolov8n.pt", help="base checkpoint to fine-tune")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--project", default="yolo_ring",
                     help="relative to ultralytics' own configured runs_dir (this repo's "
                          "runs/, gitignored), which already prepends the task name "
                          "('detect') - don't include 'runs/' here or it doubles up")
    ap.add_argument("--name", default="train")
    ap.add_argument("--device", default=None,
                     help="e.g. '0' for first GPU, 'cpu' - default lets ultralytics auto-pick")
    ap.add_argument("--conf-thresholds", type=float, nargs="+",
                     default=[0.1, 0.25, 0.4, 0.5, 0.6, 0.7, 0.8])
    ap.add_argument("--eval-only", type=Path, default=None,
                     help="skip training - evaluate an already-trained checkpoint instead "
                          "(much cheaper than retraining to explore --conf-thresholds)")
    args = ap.parse_args()

    if args.eval_only is not None:
        model = YOLO(str(args.eval_only))
        print(f"loaded -> {args.eval_only} (skipped training)")
    else:
        model = YOLO(args.model)
        results = model.train(data=str(args.data), epochs=args.epochs, imgsz=args.imgsz,
                               batch=args.batch, project=args.project, name=args.name,
                               device=args.device)
        best = Path(results.save_dir) / "weights" / "best.pt"
        print(f"saved -> {best}")
        model = YOLO(str(best))

    all_labels = json.loads(args.labels.read_text())
    holdout_labels = [lbl for lbl in all_labels if lbl["episode"] in HOLDOUT_EPISODES]
    holdout_gold = [lbl for lbl in holdout_labels if lbl["bbox"] is not None]
    holdout_no_ring = [lbl for lbl in holdout_labels if lbl["bbox"] is None]
    print(f"\nholdout episodes: {sorted(HOLDOUT_EPISODES)}")
    print(f"holdout gold: {len(holdout_gold)}  holdout no-ring: {len(holdout_no_ring)}")

    val_images_dir = args.data.parent / "images" / "val"
    print("\nholdout evaluation (episodes never seen during training):")
    evaluate_on_holdout(model, val_images_dir, holdout_gold, holdout_no_ring,
                         args.conf_thresholds)


if __name__ == "__main__":
    main()
