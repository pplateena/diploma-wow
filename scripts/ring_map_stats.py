#!/usr/bin/env python3
"""Cross-check a course's hand-marked ring routes against each other.

Sibling of `scripts/label_stats.py`: the same "look at what you just made
before building on it" checkpoint, applied to `data/courses_routes/` instead
of the label set. A course is normally marked twice per MODE - once per run
of it - by scrubbing each recording and pressing 'r' on the frame where the
player flies through each ring (`mountnav.viewer.course_routes`). Two
independent passes over the same world should agree; this says whether they
do.

**Mode-aware (2026-09-08).** A course does not have one route, it has one per
race mode: `advanced`/`challenge` add checkpoints, and `reverse` traverses the
course the other way round. So:

- **Sources are only ever compared within one mode.** Two modes are two
  different ring lists; comparing a `default` run against a `reverse` one as
  if they were repeats of the same flight is a category error, not a
  disagreement.
- **`default` vs `reverse` gets its own cross-check**, pairing ring `i` of
  one against ring `N-1-i` of the other, because they are believed to share
  checkpoint locations in reverse order. **Believed, not assumed** - the
  owner's caveat is "it might not be 1 to 1 on all courses". A count mismatch
  is therefore reported plainly and the pairing is skipped, rather than
  quietly comparing the first N of each.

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


def report_mode(course: str, mode: str, root: Path | None) -> dict[str, list[dict]]:
    """One mode's own sources, cross-checked against each other. Returns the
    marks per source so the caller can compare modes without re-reading."""
    names = course_routes.sources(course, mode, root)
    print(f"\n  --- mode {mode} ---")
    if not names:
        print("    no route files")
        return {}

    rings = {name: course_routes.marks(course, mode, name, root) for name in names}

    print("\n    rings per source")
    for name in names:
        print(f"      {name:24s} {len(rings[name]):3d}")
    counts = {len(r) for r in rings.values()}
    if len(counts) > 1:
        print("      ^ COUNT MISMATCH - a ring was missed or marked twice in one of "
              "these.\n        Per-index distances below compare rings that may not "
              "be the same ring.")

    print("\n    inter-ring spacing per source (yd)    min   median      max")
    for name in names:
        gaps = [g for g in course_routes.spacings(rings[name]) if g is not None]
        print(f"      {name:24s} n={len(gaps):3d}  {_summary(gaps)}")
        if gaps:
            closest = min(range(len(gaps)), key=lambda i: gaps[i])
            print(f"        closest pair: rings {closest + 1}-{closest + 2} at "
                  f"{gaps[closest]:.1f} yd"
                  + ("   <- suspiciously short next to the median above"
                     if gaps[closest] < 0.25 * statistics.median(gaps) else ""))

    if len(names) < 2:
        print("\n    only one source in this mode - nothing to cross-check")
        return rings

    print("\n    per-index distance between sources (yd)  min   median      max")
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            n = min(len(rings[a]), len(rings[b]))
            dists = [course_routes.distance(rings[a][k], rings[b][k]) for k in range(n)]
            print(f"      {a} vs {b}  (first {n} rings)")
            print(f"        {'':22s}    {_summary(dists)}")
            if dists:
                worst = max(range(len(dists)), key=lambda k: dists[k])
                print(f"        worst: ring {worst + 1} at {dists[worst]:.1f} yd")
    return rings


def _first_source(rings: dict[str, list[dict]]) -> tuple[str, list[dict]] | None:
    """One representative marking per mode, for the cross-mode check.

    The first source by name rather than a merge of all of them: merging is
    exactly what this script does not do, and the within-mode section above
    has already said whether that mode's sources agree."""
    for name in sorted(rings):
        if rings[name]:
            return name, rings[name]
    return None


def report_reverse_pairing(per_mode: dict[str, dict[str, list[dict]]]) -> None:
    """`default` vs `reverse`, ring `i` against ring `N-1-i`.

    An opportunistic cross-check, never an assumption: the two modes are
    believed to share checkpoint locations in reverse order, but "it might not
    be 1 to 1 on all courses". A count mismatch is the finding, and the
    pairing is not attempted - a shortened comparison of two lists that are
    not the same length would compare the wrong rings and call it a distance.
    """
    a = _first_source(per_mode.get("default", {}) or {})
    b = _first_source(per_mode.get("reverse", {}) or {})
    if a is None or b is None:
        return

    a_name, a_rings = a
    b_name, b_rings = b
    print("\n  --- default vs reverse (opportunistic, i <-> N-1-i) ---")
    print(f"    {a_name} ({len(a_rings)} rings)  vs  {b_name} ({len(b_rings)} rings)")
    if len(a_rings) != len(b_rings):
        print("    COUNT MISMATCH - these two modes do not have the same number of "
              "rings.\n    Not paired: reverse is not necessarily the default route "
              "read backwards,\n    and a truncated pairing would compare rings that "
              "are not the same ring.")
        return

    n = len(a_rings)
    dists = [course_routes.distance(a_rings[i], b_rings[n - 1 - i]) for i in range(n)]
    print("    per-pair distance (yd)                 min   median      max")
    print(f"      {'':22s}    {_summary(dists)}")
    if dists:
        worst = max(range(len(dists)), key=lambda k: dists[k])
        print(f"      worst: default ring {worst + 1} vs reverse ring "
              f"{n - worst} at {dists[worst]:.1f} yd")
    print("    (a large spread here means the two modes do NOT share checkpoint "
          "locations - report it, do not realign.)")


def report_course(course: str, root: Path | None) -> None:
    print(f"\n=== {course} ===")
    modes = course_routes.modes(course, root)
    if not modes:
        print("  no route files")
        return
    per_mode = {mode: report_mode(course, mode, root) for mode in modes}
    report_reverse_pairing(per_mode)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--course", action="append", default=None,
                    help="course name; repeatable. Default: every course with a route.")
    ap.add_argument("--mode", action="append", default=None, metavar="MODE",
                    help="restrict to these race modes; repeatable. Default: every "
                         "mode that has a route file. The cross-mode check needs "
                         "both `default` and `reverse` to be included.")
    ap.add_argument("--routes-root", type=Path, default=None,
                    help=f"route tree (default {course_routes.ROUTES_ROOT})")
    args = ap.parse_args()

    names = args.course or course_routes.courses(args.routes_root)
    if not names:
        print(f"no course routes under {args.routes_root or course_routes.ROUTES_ROOT}")
        return
    for course in names:
        if args.mode:
            print(f"\n=== {course} ===")
            per_mode = {m: report_mode(course, m, args.routes_root) for m in args.mode}
            report_reverse_pairing(per_mode)
        else:
            report_course(course, args.routes_root)
    print()


if __name__ == "__main__":
    main()
