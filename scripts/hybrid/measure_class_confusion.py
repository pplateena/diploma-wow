#!/usr/bin/env python3
"""Measure the failure the user actually reports, which mAP averages away.

The complaint (2026-08-23): *"YOLO often finds 2 current checkpoints when
they are current+next in reality."* That is a per-frame class-assignment
error. mAP scores boxes independently and pools over the set, so a model
can post 0.99 precision while still emitting two `current` boxes on the
frames where it matters - one right, one on the next ring.

Reported per model, on the labelled holdout:

  double-current   frames emitting >= 2 `current` boxes when the frame
                   truly contains exactly one. The literal complaint.
  next-as-current  of frames labelled current+next, how often the *next*
                   ring's location is covered by a box the model called
                   `current`. The specific mechanism behind it.
  next-missed      of those same frames, how often nothing was emitted at
                   the next ring at all - the opposite failure, and the one
                   oversampling was meant to fix.
  wrong-current    of those same frames, how often the ONE box finally
                   steered at is not on the true current ring.

`wrong-current` is the column to trust once culling is on. `next-as-current`
asks whether the next ring is covered *only* by a `current` box, which
rule 4's reclassification satisfies trivially - it puts a `next` box there
whether or not the selection was right, so it reads as an improvement even
when the wrong ring was chosen. `wrong-current` asks the question the
controller actually depends on and no relabelling can flatter it.

`--coherence` re-runs each model with `mountnav.perception.coherence`
applied to its raw output, once per selector, so the culling rules are
measured against the same three numbers they were written to move rather
than argued about. `head` needs a DINOv2 `current` head (`--head-weights`)
and is slower, since it runs the backbone per frame.

Usage:
    .venv/bin/python scripts/hybrid/measure_class_confusion.py
    .venv/bin/python scripts/hybrid/measure_class_confusion.py --conf 0.4
    .venv/bin/python scripts/hybrid/measure_class_confusion.py \
        --models yolo_2class --coherence off area conf head
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from mountnav.perception.coherence import (
    CoherenceConfig, enforce, margin_scorer, patch_scorer, selected_current)
from mountnav.perception.dino_head import default_device
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.stages import get_stage, kind_dir, labels_path
from mountnav.viewer.boxes_geom import box_iou
from mountnav.viewer.labels_io import CURRENT, NEXT, load_labels, trainable

MATCH_IOU = 0.3      # a prediction "covers" a labelled ring at this overlap


def corners(box) -> list[float]:
    u, v, _conf, w, h, *_ = box
    return [u - w / 2, v - h / 2, u + w / 2, v + h / 2]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--models", nargs="*", default=None)
    ap.add_argument("--all-labels", action="store_true",
                    help="score every labelled frame, not just the holdout. The "
                         "detectors were trained on most of these, so the "
                         "absolute rates are optimistic - but the coherence "
                         "selectors are post-hoc rules fit to nothing, so their "
                         "ranking is measured fairly and on 6x the frames")
    ap.add_argument("--coherence", nargs="*", default=None,
                    metavar="MODE",
                    help="also report with the coherence pass applied; one row per "
                         "mode. `off` is the raw detector. Modes: off, area, conf, "
                         "head, area_head, head_margin, area_head_margin - the "
                         "`_margin` pair scores current-vs-next head evidence "
                         "rather than current-head activation alone")
    ap.add_argument("--head-weights", type=Path, default=None,
                    help="DINOv2 current head for the `head` selectors; "
                         "default data/models/<stage>/heads/dino_head_current.pt")
    ap.add_argument("--next-head-weights", type=Path, default=None,
                    help="DINOv2 next head, for the `_margin` selectors; "
                         "default data/models/<stage>/heads/dino_head_next.pt")
    ap.add_argument("--next-inside-ratio", type=float, default=None,
                    help="rule 2's size guard; 0 disables rule 2 entirely")
    ap.add_argument("--delete-losers", action="store_true",
                    help="drop losing `current` boxes instead of relabelling "
                         "them `next` (the default)")
    args = ap.parse_args()

    modes = args.coherence or ["off"]

    stage = get_stage(args.stage)
    hold = set(stage.holdout)
    val = trainable(load_labels(labels_path(args.stage)))
    if not args.all_labels:
        val = [l for l in val if Path(l["episode"]).name in hold]
    both = [l for l in val
            if any(b.get("cls") == CURRENT for b in l["boxes"])
            and any(b.get("cls") == NEXT for b in l["boxes"])]
    one_cur = [l for l in val
               if sum(b.get("cls") == CURRENT for b in l["boxes"]) == 1]
    scope = "ALL labelled frames" if args.all_labels else "holdout"
    print(f"{scope}: {len(val)} frames  |  {len(both)} labelled current+next  |  "
          f"{len(one_cur)} with exactly one current")
    if args.all_labels:
        print("  (detectors saw most of these in training - compare selectors "
              "to each other, not these rates to the holdout's)")
    print()

    names = args.models or [p.stem for p in sorted(kind_dir("yolo", args.stage).glob("*.pt"))]
    device = default_device()
    episodes: dict[str, tuple] = {}

    # `head_margin` is not a CoherenceConfig selector - it is the plain
    # `head`/`area_head` selector fed a two-head scorer instead of a one-head
    # one, so the arbitration criterion is a property of the callback.
    select_by = {m: m.replace("_margin", "") for m in modes}
    wants_margin = {m: m.endswith("_margin") for m in modes}

    head = next_head = None
    if any(m.startswith(("head", "area_head")) for m in modes):
        hw = args.head_weights or kind_dir("head", args.stage) / "dino_head_current.pt"
        head = TrainedHeadDetector(load_head(hw), device=device)
        print(f"head arbitration: {hw}")
    if any(wants_margin.values()):
        nw = args.next_head_weights or kind_dir("head", args.stage) / "dino_head_next.pt"
        next_head = TrainedHeadDetector(load_head(nw), device=device)
        print(f"       vs next head: {nw}")
    print()

    print(f"{'model':24s} {'mode':>10s} {'double-current':>15s} "
          f"{'next-as-current':>16s} {'next-missed':>12s} {'wrong-current':>14s}")
    print("-" * 96)
    for name in names:
        path = kind_dir("yolo", args.stage) / f"{name}.pt"
        if not path.exists():
            continue
        det = YoloRingDetector(path, conf_threshold=args.conf, device=device,
                               target_class=None)
        # one detector pass per model; every coherence mode scores the same raw boxes
        raw: list[tuple] = []
        for lbl in val:
            ep = lbl["episode"]
            if ep not in episodes:
                episodes[ep] = read_episode(Path(ep))
            _m, frames, ticks = episodes[ep]
            i = lbl["frame_idx"]
            frame = Frame(seq=ticks[i].seq, t_capture=ticks[i].t_tick,
                          image=frames[i], telem=ticks[i].telem)
            scorer = margin = None
            if head is not None:
                grid, gh, gw = head.score_grid(frame)
                scorer = patch_scorer(grid, gh, gw)
                if next_head is not None:
                    margin = margin_scorer(grid, next_head.score_grid(frame)[0], gh, gw)
            raw.append((lbl, det.all_boxes(frame, conf_floor=args.conf), scorer, margin))

        for mode in modes:
            stats: Counter = Counter()
            for lbl, preds, scorer, margin in raw:
                if mode != "off":
                    preds = enforce(
                        preds,
                        CoherenceConfig(
                            select_by=select_by[mode],
                            reclassify_losers=not args.delete_losers,
                            **({} if args.next_inside_ratio is None
                               else {"next_inside_max_ratio": args.next_inside_ratio})),
                        head_score=margin if wants_margin[mode] else scorer)
                cur_preds = [b for b in preds if len(b) > 5 and b[5] == "ring_current"]
                next_preds = [b for b in preds if len(b) > 5 and b[5] == "ring_next"]

                if lbl in one_cur and len(cur_preds) >= 2:
                    stats["double"] += 1
                if lbl in both:
                    gt_cur = next(b["bbox"] for b in lbl["boxes"] if b.get("cls") == CURRENT)
                    sel = selected_current(preds)
                    if sel is None or box_iou(corners(sel), gt_cur) < MATCH_IOU:
                        stats["wrong_current"] += 1
                    gt_next = next(b["bbox"] for b in lbl["boxes"] if b.get("cls") == NEXT)
                    covered_by_current = any(box_iou(corners(b), gt_next) >= MATCH_IOU
                                             for b in cur_preds)
                    covered_by_next = any(box_iou(corners(b), gt_next) >= MATCH_IOU
                                          for b in next_preds)
                    if covered_by_current and not covered_by_next:
                        stats["next_as_current"] += 1
                    if not covered_by_current and not covered_by_next:
                        stats["next_missed"] += 1
            d = (f"{stats['double']}/{len(one_cur)} "
                 f"({stats['double'] / max(len(one_cur), 1):.0%})")
            n = (f"{stats['next_as_current']}/{len(both)} "
                 f"({stats['next_as_current'] / max(len(both), 1):.0%})")
            m = (f"{stats['next_missed']}/{len(both)} "
                 f"({stats['next_missed'] / max(len(both), 1):.0%})")
            w = (f"{stats['wrong_current']}/{len(both)} "
                 f"({stats['wrong_current'] / max(len(both), 1):.0%})")
            print(f"{name:24s} {mode:>10s} {d:>15s} {n:>16s} {m:>12s} {w:>14s}")


if __name__ == "__main__":
    main()
