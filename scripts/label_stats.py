#!/usr/bin/env python3
"""Consistency review for a stage's label set (2026-08-23).

Built for the checkpoint docs/LABELING.md calls for - label ~30, stop, look
at them before doing the rest - and re-runnable at any size. It reports the
things that decide whether the *rules* are working, not just how many labels
exist:

- section mix vs. the intended 70/15/15, and holdout leakage
- class balance, and how often a frame carries both a current and a next
- the occlusion x traversability cross-tab, including the cells the whole
  two-axis scheme was built to isolate
- `self` frequency, which decides whether it stays its own class
- `unsure` frequency, which says whether axis B is answerable as framed
- box-size distribution per occlusion class - the proxy for the severity
  axis that was deliberately left out, and the check on whether the
  visible-extent rule is being applied consistently
- `edge` proximity, derived here rather than stored (docs/LABELING.md)

Usage:
    .venv/bin/python scripts/label_stats.py --stage hybrid
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from mountnav.stages import default_stage, get_stage, labels_path
from mountnav.viewer.labels_io import (
    CURRENT, NEXT, OCCLUSIONS, TRAVERSABILITY, is_skipped, load_labels, orphans,
    trainable,
)
from mountnav.viewer.sampling import DEFAULT_SECTION_MIX, episode_sections

EDGE_PX = 20.0


def frame_size(episode: str) -> tuple[int, int]:
    """(w, h) from the episode manifest - `edge` is a pixel threshold, and
    20px is not symmetric once converted to normalized uv."""
    manifest = json.loads((Path(episode) / "manifest.json").read_text())
    h, w = manifest["frame_shape"][:2]
    return w, h


def near_edge(bbox: list[float], w: int, h: int, margin_px: float = EDGE_PX) -> bool:
    """Derived, never stored. Means *near the border*, not *truncated by
    it* - see docs/LABELING.md."""
    u0, v0, u1, v1 = bbox
    mu, mv = margin_px / (w / 2), margin_px / (h / 2)
    return (min(u0, u1) <= -1 + mu or max(u0, u1) >= 1 - mu
            or min(v0, v1) <= -1 + mv or max(v0, v1) >= 1 - mv)


def box_area(bbox: list[float]) -> float:
    u0, v0, u1, v1 = bbox
    return abs((u1 - u0) * (v1 - v0))


def _bar(count: int, total: int, width: int = 24) -> str:
    filled = 0 if not total else round(width * count / total)
    return "#" * filled + "." * (width - filled)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default=default_stage())
    ap.add_argument("--course-plan", type=Path, default=Path("data/course_plan.json"))
    args = ap.parse_args()

    stage = get_stage(args.stage)
    raw = load_labels(labels_path(args.stage))
    labels = trainable(raw)
    n_skipped = sum(1 for lbl in raw if is_skipped(lbl))
    lost = orphans(raw)
    if lost:
        from collections import Counter as _C
        by_ep = _C(Path(l["episode"]).name for l in lost)
        print(f"!! {len(lost)} labels point at MISSING episodes and are excluded: "
              f"{dict(by_ep)}\n   (restore the episode to recover them)")
    if not labels:
        print(f"no labels in stage {args.stage!r}"
              + (f" ({n_skipped} skipped)" if n_skipped else ""))
        return
    sections = episode_sections(json.loads(args.course_plan.read_text()))

    boxes = [(lbl, b) for lbl in labels for b in lbl["boxes"]]
    negatives = [lbl for lbl in labels if not lbl["boxes"]]
    print(f"stage {args.stage!r}: {len(labels)} frames, {len(boxes)} boxes, "
          f"{len(negatives)} 'no ring visible' negatives"
          + (f", {n_skipped} skipped (excluded from everything below)" if n_skipped else "")
          + "\n")

    # -- section mix ---------------------------------------------------------
    per_section = Counter(sections.get(Path(l["episode"]).name, "?") for l in labels)
    print("section mix (frames)")
    for section, want in DEFAULT_SECTION_MIX.items():
        got = per_section.get(section, 0)
        print(f"  {section:8s} {got:4d}  {got / len(labels):6.1%}  "
              f"(target {want:.0%})  {_bar(got, len(labels))}")
    other = {s: c for s, c in per_section.items() if s not in DEFAULT_SECTION_MIX}
    if other:
        print(f"  other    {other}")
    # A holdout episode NEEDS labels - that is how recall on it is measured
    # at all. What must not happen is *training* on them, which is the
    # dataset-prep split's job, not the labeller's.
    on_holdout = sorted({Path(l["episode"]).name for l in labels} & set(stage.holdout))
    n_holdout = sum(1 for l in labels if Path(l["episode"]).name in stage.holdout)
    print(f"  holdout coverage (val set): {n_holdout} frames on "
          f"{', '.join(on_holdout) if on_holdout else 'none'}"
          f"   (stage holdout: {', '.join(stage.holdout)})")
    if not n_holdout:
        print("  !! no labels on any holdout episode - nothing to measure recall against")
    print()

    # -- classes -------------------------------------------------------------
    per_class = Counter(b.get("cls", CURRENT) for _l, b in boxes)
    both = sum(1 for l in labels
               if {b.get("cls") for b in l["boxes"]} >= {CURRENT, NEXT})
    multi_next = sum(1 for l in labels
                     if sum(b.get("cls") == NEXT for b in l["boxes"]) > 1)
    print(f"classes: {per_class[CURRENT]} current, {per_class[NEXT]} next")
    print(f"  frames carrying both: {both} ({both / len(labels):.0%})")
    print(f"  frames with >1 next : {multi_next}\n")

    # -- axis A --------------------------------------------------------------
    occ = Counter(b.get("occlusion") or "unset" for _l, b in boxes)
    n_unset = occ.get("unset", 0)
    print("occlusion (all boxes)"
          + (f"   [{n_unset} unanswered - deferred, findable via review 'unset']"
             if n_unset else ""))
    for name in OCCLUSIONS:
        c = occ.get(name, 0)
        print(f"  {name:8s} {c:4d}  {c / len(boxes):6.1%}  {_bar(c, len(boxes))}")
    print()

    # -- axis B --------------------------------------------------------------
    cur_boxes = [(l, b) for l, b in boxes if b.get("cls", CURRENT) == CURRENT]
    unset = sum(1 for _l, b in cur_boxes if not b.get("traversable"))
    print(f"traversability ({len(cur_boxes)} current boxes"
          + (f", {unset} unanswered - deferred, findable via review 'unset'" if unset else "")
          + ")")
    trav = Counter(b.get("traversable", "?") for _l, b in cur_boxes)
    for name in TRAVERSABILITY:
        c = trav.get(name, 0)
        print(f"  {name:8s} {c:4d}  {c / max(len(cur_boxes), 1):6.1%}  "
              f"{_bar(c, len(cur_boxes))}")
    print()

    # -- cross-tab -----------------------------------------------------------
    print("occlusion x traversability (current boxes)")
    header = "  " + " " * 9 + "".join(f"{t:>9s}" for t in TRAVERSABILITY)
    print(header)
    cross: dict[tuple[str, str], int] = defaultdict(int)
    for _l, b in cur_boxes:
        cross[(b.get("occlusion", "?"), b.get("traversable", "?"))] += 1
    for o in OCCLUSIONS:
        row = "".join(f"{cross[(o, t)]:>9d}" for t in TRAVERSABILITY)
        print(f"  {o:9s}{row}")
    vision_hard = sum(cross[(o, "open")] for o in ("soft", "ring", "self"))
    vision_easy_hard_flight = sum(cross[("clear", t)] for t in ("partial", "blocked"))
    print(f"\n  vision hard / flight easy : {vision_hard:3d}  "
          f"(soft|ring|self x open - the pure perception-failure set)")
    print(f"  vision easy / flight hard : {vision_easy_hard_flight:3d}  "
          f"(clear x partial|blocked)\n")

    # -- box size per occlusion, and edge proximity --------------------------
    sizes: dict[str, list[float]] = defaultdict(list)
    edge_boxes = 0
    dims: dict[str, tuple[int, int]] = {}
    for lbl, b in boxes:
        ep = lbl["episode"]
        if ep not in dims:
            dims[ep] = frame_size(ep)
        w, h = dims[ep]
        sizes[b.get("occlusion", "?")].append(box_area(b["bbox"]))
        edge_boxes += near_edge(b["bbox"], w, h)
    print("box area by occlusion (uv^2; the severity proxy)")
    for name in OCCLUSIONS:
        vals = sorted(sizes.get(name, []))
        if not vals:
            continue
        med = vals[len(vals) // 2]
        print(f"  {name:8s} n={len(vals):3d}  min {vals[0]:.4f}  "
              f"median {med:.4f}  max {vals[-1]:.4f}")
    print(f"\nedge proximity (derived, {EDGE_PX:.0f}px): "
          f"{edge_boxes}/{len(boxes)} boxes ({edge_boxes / len(boxes):.0%})")

    # -- decisions the guide asks to make at ~30 -----------------------------
    print("\ndecisions flagged in docs/LABELING.md:")
    # share, not an absolute count: the guide's "under ~10 boxes" rule of
    # thumb was written for a 200-frame set and misjudges a 30-frame sample.
    n_self = occ.get("self", 0)
    self_share = n_self / len(boxes)
    print(f"  `self` boxes      : {n_self:3d} ({self_share:.0%})  ->  "
          + ("keep as its own class" if self_share >= 0.05
             else "under 5% - consider folding into `soft` (group by consequence)"))
    n_unsure = trav.get("unsure", 0)
    share = n_unsure / max(len(cur_boxes), 1)
    print(f"  `unsure` answers  : {n_unsure:3d} ({share:.0%})  ->  "
          + ("axis B may not be answerable as framed" if share > 0.3
             else "never used - check it is being used honestly" if n_unsure == 0
             else "healthy"))


if __name__ == "__main__":
    main()
