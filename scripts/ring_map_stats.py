#!/usr/bin/env python3
"""Cross-check a course's hand-marked ring routes against each other.

Sibling of `scripts/label_stats.py`: the same "look at what you just made
before building on it" checkpoint, applied to `data/courses_routes/` instead
of the label set. A course is normally marked twice - once per run of it -
by scrubbing each recording and pressing 'r' on the frame where the player
flies through each ring (`mountnav.viewer.course_routes`). Two independent
passes over the same world should agree; this says whether they do.

**Report only.** It builds no merged map, realigns nothing, averages
nothing, drops nothing. Two runs disagreeing is information about the
marking, and what to do about it - re-mark, prefer one run, accept the
spread - is a decision, not something a stats script may take. In
particular:

- **A ring-count mismatch needs no geometry at all.** Two sources with
  different counts means a ring was missed or marked twice, and the
  per-index distances below are then comparing ring 4 of one run against
  ring 5 of the other. The count line is the finding; the rest is context.
- **Distances are printed against each source's own inter-ring spacing.**
  "42 yd apart" means nothing on its own; it means something next to
  "consecutive rings on this course are ~300 yd apart".

Usage:
    .venv/bin/python scripts/ring_map_stats.py
    .venv/bin/python scripts/ring_map_stats.py --course river_rapids
"""
from __future__ import annotations

import argparse
import statistics
from pathlib import Path

from mountnav.viewer import course_routes


def _summary(values: list[float]) -> str:
    if not values:
        return "     -        -        -"
    return (f"{min(values):8.1f} {statistics.median(values):8.1f} "
            f"{max(values):8.1f}")


def report_course(course: str, root: Path | None) -> None:
    names = course_routes.sources(course, root)
    print(f"\n=== {course} ===")
    if not names:
        print("  no route files")
        return

    rings = {name: course_routes.marks(course, name, root) for name in names}

    print("\n  rings per source")
    for name in names:
        print(f"    {name:24s} {len(rings[name]):3d}")
    counts = {len(r) for r in rings.values()}
    if len(counts) > 1:
        print("    ^ COUNT MISMATCH - a ring was missed or marked twice in one of "
              "these.\n      Per-index distances below compare rings that may not "
              "be the same ring.")

    print("\n  inter-ring spacing per source (yd)      min   median      max")
    for name in names:
        gaps = [g for g in course_routes.spacings(rings[name]) if g is not None]
        print(f"    {name:24s} n={len(gaps):3d}  {_summary(gaps)}")
        if gaps:
            closest = min(range(len(gaps)), key=lambda i: gaps[i])
            print(f"      closest pair: rings {closest + 1}-{closest + 2} at "
                  f"{gaps[closest]:.1f} yd"
                  + ("   <- suspiciously short next to the median above"
                     if gaps[closest] < 0.25 * statistics.median(gaps) else ""))

    if len(names) < 2:
        print("\n  only one source - nothing to cross-check")
        return

    print("\n  per-index distance between sources (yd)  min   median      max")
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            n = min(len(rings[a]), len(rings[b]))
            dists = [course_routes.distance(rings[a][k], rings[b][k]) for k in range(n)]
            print(f"    {a} vs {b}  (first {n} rings)")
            print(f"      {'':22s}      {_summary(dists)}")
            if dists:
                worst = max(range(len(dists)), key=lambda k: dists[k])
                print(f"      worst: ring {worst + 1} at {dists[worst]:.1f} yd")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--course", action="append", default=None,
                    help="course name; repeatable. Default: every course with a route.")
    ap.add_argument("--routes-root", type=Path, default=None,
                    help=f"route tree (default {course_routes.ROUTES_ROOT})")
    args = ap.parse_args()

    names = args.course or course_routes.courses(args.routes_root)
    if not names:
        print(f"no course routes under {args.routes_root or course_routes.ROUTES_ROOT}")
        return
    for course in names:
        report_course(course, args.routes_root)
    print()


if __name__ == "__main__":
    main()
