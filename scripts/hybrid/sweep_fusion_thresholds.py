"""Precision/recall of each detector against labels, as a function of threshold.

Until 2026-08-25 nothing measured detector PRECISION - every comparison used
frames that contained a ring, so a detector that fires constantly scored well.
Sliced by what the label actually contains, the picture changed: DINO fires on
~50% of frames with no ring at all against YOLO's ~18%, while missing fewer
real rings. The two detectors trade precision against recall, and the fusion
rule combines them as an OR, which inherits the worst of both.

This sweeps the knobs that control that trade and scores every setting against
the labels, on three disjoint frame sets:

    both classes labelled   can the rule pick the RIGHT ring
    current only            does it invent a `next` ring
    no rings labelled       does it fire at all

DINO's patch scores are recomputed here rather than read from the detection
cache: the cache stores the already-localised `[u, v, conf, scale]`, so a
cached row can only ever be re-thresholded UPWARD (by inverting
`visible_p = sigmoid(10*(best_score - score_threshold))`). Recomputing the grid
costs ~5.5 ms/frame and makes the whole range sweepable, including the low
thresholds that exist only as a sanity check.

YOLO boxes DO come from the cache, which stores everything above conf 0.10 -
below the live 0.25 precisely so the threshold stays sweepable.

    .venv/bin/python -u scripts/hybrid/sweep_fusion_thresholds.py
    .venv/bin/python -u scripts/hybrid/sweep_fusion_thresholds.py --dino-only
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch

from mountnav.perception.dino_head import (
    default_device, extract_patch_grid, localize_from_scores,
)
from mountnav.perception.trained_head import TrainedHeadDetector, load_head
from mountnav.recorder.writer import read_episode
from mountnav.stages import model_path

HIT_UV = 0.15          # within this of the labelled centre = on the right ring
CLASSES = ("current", "next")


def _centre(box: dict) -> tuple[float, float]:
    x0, y0, x1, y1 = box["bbox"]
    return ((x0 + x1) / 2, (y0 + y1) / 2)


def load_frames(labels: list, episodes_root: Path) -> list[dict]:
    """Labelled frames grouped by episode so each memmap is opened once."""
    by_ep: dict[str, list] = defaultdict(list)
    for rec in labels:
        by_ep[os.path.basename(rec["episode"])].append(rec)

    out = []
    for ep, recs in sorted(by_ep.items()):
        d = episodes_root / ep
        if not (d / "frames.bin").exists():
            print(f"  skip {ep}: no frames.bin")
            continue
        cache_path = Path("data/policy_cache/hybrid") / f"{ep}.jsonl"
        cache = [json.loads(l) for l in cache_path.open()] if cache_path.exists() else None
        _, frames, ticks = read_episode(d)
        for rec in recs:
            i = rec["frame_idx"]
            if i >= len(ticks) or (cache is not None and i >= len(cache)):
                continue
            gt = {b["cls"]: _centre(b) for b in rec["boxes"] if b["cls"] in CLASSES}
            out.append({"image": np.asarray(frames[i]), "gt": gt,
                        "yolo": (cache[i]["yolo"] if cache else [])})
        print(f"  {ep}: {len(recs)} labelled")
    return out


def dino_scores(items: list[dict], device: str) -> None:
    """Attach the raw patch-score grid for each head, in place."""
    heads = {c: TrainedHeadDetector(
        load_head(model_path(f"heads/dino_head_{c}.pt", "hybrid")), device=device)
        for c in CLASSES}
    first = heads["current"]
    for k, it in enumerate(items):
        patches, gh, gw = extract_patch_grid(first.model, first.processor,
                                             it["image"], first.grid_target)
        t = torch.from_numpy(patches).to(device)
        with torch.no_grad():
            for c, d in heads.items():
                it[f"score_{c}"] = torch.sigmoid(d.head(t)).cpu().numpy()
        it["gh"], it["gw"] = gh, gw
        it["hw"] = it["image"].shape[:2]
        it["image"] = None                      # free the frame, keep the scores
        if k % 200 == 0:
            print(f"  scored {k}/{len(items)}", flush=True)


def dino_pick(it: dict, cls: str, score_t: float, region_t: float, size_t):
    uv, _scale, _p = localize_from_scores(
        it[f"score_{cls}"], it["gh"], it["gw"], it["hw"][1], it["hw"][0],
        score_t, region_t, size_t)
    return uv


def yolo_pick(it: dict, cls: str, conf: float):
    want = f"ring_{cls}"
    best = None
    for b in it["yolo"]:
        if b[2] < conf:
            continue
        if len(b) > 5 and b[5] not in (want, cls):
            continue
        if best is None or b[2] > best[2]:
            best = b
    return (best[0], best[1]) if best else None


def evaluate(items: list[dict], pick) -> dict:
    """pick(item, cls) -> uv|None. Scored on the three disjoint frame sets."""
    r = {"both_hit": 0, "both_wrong": 0, "both_miss": 0, "both_n": 0,
         "curonly_next_fp": 0, "curonly_n": 0,
         "empty_fp": 0, "empty_n": 0}
    for it in items:
        gt = it["gt"]
        if {"current", "next"} <= gt.keys():
            r["both_n"] += 1
            for cls in CLASSES:
                other = "next" if cls == "current" else "current"
                t = pick(it, cls)
                if t is None:
                    r["both_miss"] += 1
                    continue
                dc = np.hypot(t[0] - gt[cls][0], t[1] - gt[cls][1])
                dn = np.hypot(t[0] - gt[other][0], t[1] - gt[other][1])
                if dn < dc:
                    r["both_wrong"] += 1
                elif dc <= HIT_UV:
                    r["both_hit"] += 1
        elif gt.keys() == {"current"}:
            r["curonly_n"] += 1
            r["curonly_next_fp"] += pick(it, "next") is not None
        elif not gt:
            r["empty_n"] += 1
            r["empty_fp"] += sum(pick(it, c) is not None for c in CLASSES)
    return r


def show(tag: str, r: dict) -> None:
    b = max(r["both_n"] * 2, 1)
    print(f"  {tag:22s}"
          f" hit {r['both_hit']/b:6.1%}  wrong {r['both_wrong']/b:6.1%}"
          f"  miss {r['both_miss']/b:6.1%}"
          f" | invents next {r['curonly_next_fp']/max(r['curonly_n'],1):6.1%}"
          f" | fires on empty {r['empty_fp']/max(r['empty_n']*2,1):6.1%}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/hybrid/ring_bboxes.json"))
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--dino-only", action="store_true")
    ap.add_argument("--yolo-only", action="store_true")
    args = ap.parse_args()

    labels = json.loads(args.labels.read_text())
    print(f"loading {len(labels)} labelled frames")
    items = load_frames(labels, args.episodes_root)
    n_both = sum(1 for i in items if {"current", "next"} <= i["gt"].keys())
    n_cur = sum(1 for i in items if i["gt"].keys() == {"current"})
    n_emp = sum(1 for i in items if not i["gt"])
    print(f"\n{len(items)} usable: {n_both} both-ring, {n_cur} current-only, {n_emp} empty\n")

    if not args.yolo_only:
        dev = default_device()
        print(f"computing DINO patch grids on {dev} (shared extraction)")
        dino_scores(items, dev)
        print("\n=== DINO score_threshold sweep (region 0.95, size 0.995)")
        for st in (0.50, 0.70, 0.90, 0.95, 0.96, 0.97, 0.98, 0.99, 0.995):
            show(f"score>={st}", evaluate(
                items, lambda it, c, s=st: dino_pick(it, c, s, 0.95, 0.995)))
        print("\n=== DINO region_threshold sweep (score 0.96)")
        for rt in (0.80, 0.90, 0.95, 0.98):
            show(f"region>={rt}", evaluate(
                items, lambda it, c, r=rt: dino_pick(it, c, 0.96, r, 0.995)))

    if not args.dino_only:
        print("\n=== YOLO confidence sweep")
        for cf in (0.10, 0.25, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90):
            show(f"conf>={cf}", evaluate(
                items, lambda it, c, f=cf: yolo_pick(it, c, f)))


if __name__ == "__main__":
    main()
