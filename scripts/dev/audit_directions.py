#!/usr/bin/env python3
"""Decide from the PATH ORDER, not the label, whether two recordings of a
course run the same way round.

WHY THIS EXISTS
---------------
Five atlas courses have a `reverse` recording and no `default` one, and older
`g5_*` / `dag_*` episodes may hold the missing halves under different names.
`mode` cannot settle it: the operator types it before the flight and nothing
verifies it.

WHY NOT ENDPOINTS
-----------------
The first version of this compared each episode's start against the other's
end, on the reasoning that a reverse run starts where the default one finishes.
That is wrong here, and the data said so immediately: **every one of these
courses is a loop.** Start and end sit 5-70 yd apart, which is smaller than the
spread of where a hand-started recording begins, so the comparison was reading
noise. Every pair tripped the loop guard.

WHAT THIS DOES INSTEAD
----------------------
Order along the shared path. Both paths are resampled to `N` points by arc
length; each point of B is matched to its nearest point on A; then the matched
indices are walked. If B traverses A forwards the index steps up, if backwards
it steps down, and on a loop the step wraps -- so each step is unwrapped into
[-N/2, N/2) and the signs are summed. The result is a fraction in [-1, 1]:

    +1  B follows A exactly            -1  B runs A backwards
     0  no consistent relationship (different courses, or too little overlap)

Overlap is checked first: if the median nearest-neighbour distance between the
two paths exceeds `MAX_OVERLAP_YD` they are not the same route and no verdict
is offered.

Reports. Renames nothing and decides nothing about what to keep.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

N = 400                 # resampled points per path
MAX_OVERLAP_YD = 120.0  # median nearest-neighbour distance above this = not the same route
DECIDED = 0.55          # |score| below this is reported as inconclusive


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def positions(d: Path) -> np.ndarray | None:
    f = d / "ticks.jsonl"
    if not f.exists():
        return None
    pts = []
    for line in f.read_text().splitlines():
        if not line.strip():
            continue
        try:
            tel = (json.loads(line).get("telem") or {})
        except ValueError:
            continue
        x, y = tel.get("x"), tel.get("y")
        if x is not None and y is not None:
            pts.append((float(x), float(y)))
    return np.asarray(pts, dtype=float) if len(pts) > N else None


def resample(p: np.ndarray, n: int = N) -> np.ndarray:
    """`n` points evenly spaced along the path by arc length, so a slow
    stretch does not get more say in the match than a fast one."""
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    if s[-1] <= 0:
        return p[:n]
    want = np.linspace(0.0, s[-1], n)
    return np.column_stack([np.interp(want, s, p[:, 0]),
                            np.interp(want, s, p[:, 1])])


def relation(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """(direction score in [-1, 1], median nearest-neighbour distance)."""
    A, B = resample(a), resample(b)
    d = np.linalg.norm(B[:, None, :] - A[None, :, :], axis=2)
    idx = d.argmin(axis=1)
    overlap = float(np.median(d.min(axis=1)))
    step = np.diff(idx)
    # Unwrap onto a circle: the path is a loop, so index N-1 -> 0 is +1 forward,
    # not a jump of -(N-1).
    step = (step + N // 2) % N - N // 2
    moving = step[step != 0]
    if moving.size == 0:
        return 0.0, overlap
    return float(np.sign(moving).mean()), overlap


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--plan", type=Path, default=Path("data/course_plan_atlas.json"))
    args = ap.parse_args()

    log("START audit-directions")
    rows = json.loads(args.plan.read_text()) if args.plan.exists() else []
    plan_course = {r["run_hint"]: r.get("course") for r in rows}

    info: dict[str, dict] = {}
    for d in sorted(p for p in args.episodes_root.iterdir() if p.is_dir()):
        man_f = d / "manifest.json"
        man = json.loads(man_f.read_text()) if man_f.exists() else {}
        p = positions(d)
        if p is None:
            log(f"  SKIP {d.name}: too few positions")
            continue
        # `dag_*` manifests predate the course field; the plan row has it.
        course = man.get("course") or plan_course.get(d.name) or "?"
        info[d.name] = {"course": course, "mode": man.get("mode"),
                        "section": man.get("section") or "?", "p": p}
    log(f"  {len(info)} episodes with positions")

    by_course: dict[str, list[str]] = defaultdict(list)
    for name, v in info.items():
        by_course[v["course"]].append(name)

    print()
    for course in sorted(by_course):
        names = sorted(by_course[course])
        if len(names) < 2:
            continue
        print(f"  {course}")
        for n in names:
            v = info[n]
            print(f"     {n:<34} mode={str(v['mode']):<8} section={v['section']}")
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                na, nb = names[i], names[j]
                score, overlap = relation(info[na]["p"], info[nb]["p"])
                if overlap > MAX_OVERLAP_YD:
                    print(f"       {na} vs {nb}: paths do not overlap "
                          f"(median {overlap:.0f} yd) - not the same route")
                    continue
                if abs(score) < DECIDED:
                    verdict = f"INCONCLUSIVE (score {score:+.2f})"
                else:
                    verdict = ("SAME direction" if score > 0
                               else "OPPOSITE directions")
                ma, mb = info[na]["mode"], info[nb]["mode"]
                note = ""
                if ma and mb and abs(score) >= DECIDED:
                    labels_say_same = (ma == mb)
                    if labels_say_same != (score > 0):
                        note = "   *** LABELS DISAGREE WITH THE PATH ***"
                print(f"       {na}\n         vs {nb}")
                print(f"         score {score:+.2f}  overlap {overlap:5.0f} yd"
                      f"  -> {verdict}{note}")
                if not (ma and mb):
                    print(f"         (modes {ma!r} / {mb!r} - one is unlabelled, "
                          f"so the path is the only evidence)")
        print()

    log("DONE audit-directions exit=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
