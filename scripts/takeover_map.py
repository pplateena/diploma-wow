"""Spatial clustering of takeover locations — where models actually fail.

Every scalar we have (takeover%, losses, abilities) collapses a flight to one
number, so it cannot distinguish "hard corner that defeats everything" from
"this model uniquely fails here". Takeovers carry world coordinates
(`Telemetry.x/y`, ground-plane yards), so clustering them across flights
recovers that distinction directly.

    .venv/bin/python -u scripts/takeover_map.py ev3_*_vakthros
    .venv/bin/python -u scripts/takeover_map.py --all

The headline number is **own-failure rate**: the share of a model's takeovers
that happen at spots no other model needed help with. A cluster hit by every
model is a property of the COURSE; a cluster hit by one is a property of the
MODEL, and only the second is something a training change can fix.

Two design notes:

- **Courses are grouped by trajectory centroid, not bookkeeping.** Live-policy
  manifests record `course: null` and the plan registry does not carry these
  episode names, so the world position is the only reliable source. Measured
  2026-08-25: same-course centroids sit within 493 yd of each other and
  different-course centroids at 768 yd or more, a clean gap either side of the
  600 yd default.
- **Onsets, not frames.** A takeover is counted where it STARTS. Counting
  frames would weight one long rescue like forty separate failures, which is
  the exact conflation `takeover%` already suffers from.

Compacted episodes are fine: compaction keeps the takeover runs plus padding,
so every onset survives with its telemetry.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

#: 0 = adaptive. A FIXED radius cannot work across courses: single-link
#: clustering chains, and course density varies ~3x. Measured 2026-08-25 at
#: r=100: vakthros (152 onsets over 1590x1155 yd) resolved into 8 sensible
#: spots, while wild_preserve (189 onsets over 1099x705 yd) collapsed 186 of
#: 189 onsets into ONE cluster. The adaptive rule is the mean inter-point
#: spacing of a uniform scatter, sqrt(area / n) - which reproduces the radius
#: that worked by hand on both (110 yd vakthros, 64 yd wild_preserve).
DEFAULT_RADIUS = 0.0
DEFAULT_COURSE_RADIUS = 600.0   # yd; sits in the measured gap (493 / 768)

#: Mean-shift kernel width, yards. Sized to a ring gate rather than fitted; the
#: own% conclusion is unchanged from 40 to 120 yd (see _mean_shift).
DEFAULT_BANDWIDTH = 55.0


def _union_find(n: int, pairs: list[tuple[int, int]]) -> list[int]:
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return [find(i) for i in range(n)]


def _cluster(points: np.ndarray, radius: float) -> list[int]:
    """Single-link clustering by euclidean radius. Returns a label per point."""
    if len(points) == 0:
        return []
    d = np.linalg.norm(points[:, None, :] - points[None, :, :], axis=-1)
    iu = np.triu_indices(len(points), 1)
    pairs = [(int(a), int(b)) for a, b, dist in zip(*iu, d[iu]) if dist <= radius]
    roots = _union_find(len(points), pairs)
    remap: dict[int, int] = {}
    return [remap.setdefault(r, len(remap)) for r in roots]


def _mean_shift(points: np.ndarray, bw: float,
                iters: int = 400, tol: float = 1e-4) -> np.ndarray:
    """Gaussian mean-shift: every point climbs the density surface to a local
    maximum. Returns the converged mode per point.

    This replaced single-link as the default on 2026-08-28 because single-link
    CHAINED along the flight path. Plotted for the first time that day, its
    largest vakthros cluster was 150 onsets smeared over ~900 yd of the northern
    arc, centred at (-1949,-2908) - a point in open air inside the loop that no
    flight ever passed through. The adaptive radius was calibrated at n=152 and
    falls to 76 yd at n=330 while onset density along the route roughly doubles,
    so neighbours link transitively into a snake. Mean-shift cannot do that:
    linkage is to a mode, never through a neighbour.

    Every cluster figure produced before 2026-08-28 (125/152, 100/151, the
    4-spot table) is a chaining artifact. Use --method singlelink only to
    reproduce them, never to make a new claim.
    """
    P = points.astype(float)
    X = P.copy()
    for _ in range(iters):
        d2 = ((X[:, None, :] - P[None, :, :]) ** 2).sum(-1)
        w = np.exp(-d2 / (2.0 * bw * bw))
        Xn = (w @ P) / w.sum(1, keepdims=True)
        if np.abs(Xn - X).max() < tol:
            return Xn
        X = Xn
    return X


def load_episode(ep: Path) -> dict | None:
    """Takeover onsets with world positions, plus the trajectory centroid."""
    tick_file, pol_file = ep / "ticks.jsonl", ep / "policy.jsonl"
    man_file = ep / "manifest.json"
    # manifest is written at close, so an in-progress recording has none yet
    if not (tick_file.exists() and pol_file.exists() and man_file.exists()):
        return None
    pos = {}
    for line in tick_file.open():
        t = json.loads(line)
        if t.get("telem"):
            pos[t["seq"]] = (t["telem"]["x"], t["telem"]["y"])
    rows = [json.loads(line) for line in pol_file.open()]
    if not rows or not pos:
        return None

    flags = [bool(r.get("takeover")) for r in rows]
    onsets = []
    for i in range(1, len(flags)):
        if flags[i] and not flags[i - 1] and rows[i]["seq"] in pos:
            onsets.append(pos[rows[i]["seq"]])

    manifest = json.loads(man_file.read_text())
    model = Path(manifest.get("policy_weights", "?")).stem
    traj = np.array(list(pos.values()), dtype=float)
    return {"episode": ep.name, "model": model,
            "onsets": np.array(onsets, dtype=float).reshape(-1, 2),
            "centroid": traj.mean(axis=0), "n_frames": len(rows)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--all", action="store_true",
                    help="every episode carrying a policy sidecar")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--radius", type=float, default=DEFAULT_RADIUS,
                    help="failure-spot cluster radius in yards; 0 (default) "
                         "picks it per course as sqrt(extent_area / n_onsets), "
                         "the mean inter-point spacing - a fixed radius chains "
                         "on dense courses and under-clusters on sparse ones")
    ap.add_argument("--course-radius", type=float, default=DEFAULT_COURSE_RADIUS,
                    help="centroid distance below which two flights are the same course")
    ap.add_argument("--method", choices=("meanshift", "singlelink"),
                    default="meanshift",
                    help="meanshift (default) finds density modes and cannot "
                         "chain; singlelink is the pre-2026-08-28 behaviour, "
                         "kept only to reproduce old numbers - see _mean_shift")
    ap.add_argument("--bandwidth", type=float, default=DEFAULT_BANDWIDTH,
                    help="mean-shift kernel width in yards. A RESOLUTION knob, "
                         "not a fitted parameter: on vakthros 40 yd gives 15 "
                         "clusters, 55 gives 13, 70 gives 12, 120 gives 6, and "
                         "own%% stays ~0 at every setting")
    ap.add_argument("--min-hits", type=int, default=2,
                    help="only list clusters with at least this many onsets")
    args = ap.parse_args()

    names = args.episodes
    if args.all or not names:
        names = sorted(d.name for d in args.episodes_root.iterdir()
                       if (d / "policy.jsonl").exists())

    eps = [e for e in (load_episode(args.episodes_root / n) for n in names) if e]
    if not eps:
        raise SystemExit("no episodes with telemetry + policy sidecar")

    # group flights into courses by trajectory centroid
    cents = np.array([e["centroid"] for e in eps])
    for e, lab in zip(eps, _cluster(cents, args.course_radius)):
        e["course"] = lab

    for course in sorted({e["course"] for e in eps}):
        group = [e for e in eps if e["course"] == course]
        pts = np.concatenate([e["onsets"] for e in group]) if any(
            len(e["onsets"]) for e in group) else np.zeros((0, 2))
        owner = [e["model"] for e in group for _ in range(len(e["onsets"]))]
        if len(pts) == 0:
            continue
        span0 = np.ptp(pts, axis=0)
        if args.method == "singlelink":
            radius = args.radius or float(
                np.sqrt(max(span0[0] * span0[1], 1.0) / len(pts)))
            labels = _cluster(pts, radius)
            how = f"single-link radius {radius:.0f} yd"
        else:
            # merge modes that converged to the same maximum; they land within
            # a small fraction of the bandwidth, so this never chains
            labels = _cluster(_mean_shift(pts, args.bandwidth),
                              args.bandwidth / 4.0)
            how = f"mean-shift bandwidth {args.bandwidth:.0f} yd"

        members: dict[int, list[str]] = defaultdict(list)
        centres: dict[int, list] = defaultdict(list)
        for lab, who, p in zip(labels, owner, pts):
            members[lab].append(who)
            centres[lab].append(p)

        models = sorted({e["model"] for e in group})
        span = np.ptp(np.concatenate([e["onsets"] for e in group]), axis=0)
        print(f"\n=== course #{course}  ({len(group)} flights, {len(models)} models, "
              f"{len(pts)} takeover onsets, extent {span[0]:.0f}x{span[1]:.0f} yd, "
              f"{how})")
        for e in group:
            print(f"      {e['episode']:36s} {e['model']:26s} {len(e['onsets']):3d} onsets")

        shared = {lab for lab, who in members.items() if len(set(who)) > 1}
        print(f"\n    {'spot':>5s} {'onsets':>7s} {'models':>7s}  {'centre (x,y)':>18s}   who")
        order = sorted(members, key=lambda l: (-len(set(members[l])), -len(members[l])))
        for lab in order:
            who = members[lab]
            if len(who) < args.min_hits:
                continue
            c = np.mean(centres[lab], axis=0)
            tag = "SHARED" if lab in shared else "own   "
            print(f"    {lab:5d} {len(who):7d} {len(set(who)):7d}  "
                  f"({c[0]:8.0f},{c[1]:8.0f})  {tag} "
                  f"{', '.join(sorted(set(who)))[:60]}")

        # PER FLIGHT, because per-model totals are confounded by how many
        # times a model was flown: more flights means more onsets AND more
        # chances to touch a spot nobody else did.
        print(f"\n    {'flight':36s}{'model':26s}{'onsets':>7s}{'spots':>6s}{'own':>5s}")
        pos = 0
        for e in group:
            n = len(e["onsets"])
            idx = list(range(pos, pos + n)); pos += n
            spots = len({labels[i] for i in idx})
            own = sum(1 for i in idx if labels[i] not in shared)
            print(f"    {e['episode']:36s}{e['model']:26s}{n:7d}{spots:6d}{own:5d}")

        print(f"\n    {'model':28s}{'flights':>8s}{'onsets/fl':>10s}{'spots/fl':>9s}{'own%':>7s}")
        for m in models:
            fl = [e for e in group if e["model"] == m]
            idx = [i for i, w in enumerate(owner) if w == m]
            own = sum(1 for i in idx if labels[i] not in shared)
            tot = len(idx)
            # distinct spots per flight, averaged - the flight-count-free number
            sp = []
            pos2 = 0
            for e in group:
                n = len(e["onsets"])
                if e["model"] == m:
                    sp.append(len({labels[i] for i in range(pos2, pos2 + n)}))
                pos2 += n
            print(f"    {m:28s}{len(fl):8d}{tot / len(fl):10.1f}"
                  f"{(sum(sp) / len(sp)):9.1f}{(own / tot * 100 if tot else 0):6.0f}%")

    print("\nSHARED = a spot more than one model needed help at (course difficulty).")
    print("own    = a spot only this model failed at (the part a training change can fix).")


if __name__ == "__main__":
    main()
