#!/usr/bin/env python3
"""Pick the frames worth labelling, from where perception actually fails.

Every existing label comes from `run1`-`run25` — clean human demonstrations.
The failure distribution is somewhere else entirely: measured 2026-08-26 over
181,613 frames, the current ring is detected on 66.1% of clean-demo frames
but only 46.5% of policy-flight frames, and that ~20pp gap survives every
admission threshold, so it is the evidence that is weaker, not the floor that
is mis-set.

Two consequences, and the second is the reason this script exists:

1. The detectors have never been trained on the conditions they fail in —
   the label distribution IS the detector training distribution.
2. **The frozen failure metric cannot see the failure mode at all.** Every
   number used to tune admission thresholds is computed on frames drawn from
   the easy distribution. Labelling policy-flight frames is what makes the
   metric able to measure the thing we are trying to fix.

So this samples the failures, not the timeline:

    blackout   inside sustained blind runs (> `--long` frames with NEITHER
               ring detected). 7% of gaps but 43% of all blind frames on
               policy flights, up to 4 seconds. This is the failure.
    marginal   frames where the no-floor variant fires and the operating
               variant does not — the evidence the admission threshold is
               actually deciding between. Labelling these is what turns the
               floor from a swept number into a measured one.
    flicker    inside short gaps (4..`--long` frames), for contrast: if
               these turn out to be labellable rings the detectors simply
               missed, that is a different problem from the blackouts.

    .venv/bin/python -u scripts/perception/label_targets.py
    .venv/bin/python -u scripts/perception/label_targets.py -n 800 --groups policy dagger

Writes the format `label_view` consumes:

    {"name": ..., "generated": ..., "criteria": {...},
     "frames": [{"episode": ..., "frame_idx": ..., "why": ...}, ...]}

`why` is carried per frame so that a later "did labelling these help" is
answerable per category rather than in aggregate.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import numpy as np

from mountnav.recorder.writer import read_episode

CLASSES = ("current", "next")


def group_of(name: str) -> str:
    if re.fullmatch(r"run\d+|run_control", name):
        return "clean"
    if name.startswith("dag_"):
        return "dagger"
    return "policy"


def presence(det_dir: Path) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """(current, next) presence arrays plus the seq of each row, in file order."""
    cur, nxt, seqs = [], [], []
    for line in (det_dir / "detections.jsonl").open():
        r = json.loads(line)
        m = {c["cls"]: c["present"] for c in r["classes"]}
        cur.append(bool(m.get("current")))
        nxt.append(bool(m.get("next")))
        seqs.append(int(r["seq"]))
    return np.array(cur), np.array(nxt), seqs


def frame_idx_by_seq(ep_dir: Path) -> dict[int, int]:
    """`seq` -> frame index. `Observation.seq` is the capture counter and does
    not start at 0 (run21's frame 25 is seq 33103), so anything that joins
    detections to frames positionally is silently wrong."""
    out: dict[int, int] = {}
    ticks = ep_dir / "ticks.jsonl"
    if not ticks.exists():
        return out
    with ticks.open() as fh:
        for i, line in enumerate(fh):
            try:
                out[int(json.loads(line)["seq"])] = i
            except (ValueError, KeyError, TypeError):
                continue
    return out


def runs_of_true(mask: np.ndarray) -> list[tuple[int, int]]:
    """[(start, length)] for each maximal run of True."""
    out, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i - start))
            start = None
    if start is not None:
        out.append((start, len(mask) - start))
    return out


def spread(candidates: list[int], take: int, min_gap: int) -> list[int]:
    """Up to `take` indices, at least `min_gap` apart.

    Consecutive frames are near-duplicates at 45Hz — labelling ten in a row
    buys about as much as labelling one, and quietly makes the label set look
    ten times larger than the information it holds.
    """
    if take <= 0 or not candidates:
        return []
    picked: list[int] = []
    for i in np.linspace(0, len(candidates) - 1, num=min(take * 4, len(candidates))):
        c = candidates[int(round(i))]
        if all(abs(c - p) >= min_gap for p in picked):
            picked.append(c)
        if len(picked) >= take:
            break
    return sorted(picked)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-n", "--count", type=int, default=600)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--det-root", type=Path, default=Path("data/detections/hybrid"))
    ap.add_argument("--variant", default="density_lb050_p098_pk050_cur020_nex040",
                    help="the operating point being labelled FOR")
    ap.add_argument("--open-variant", default="density_lb050_p098_pk050_cur000_nex000",
                    help="a no-floor variant, for the 'marginal' category")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/hybrid/ring_bboxes.json"))
    ap.add_argument("--groups", nargs="+", default=["policy", "dagger"],
                    choices=["policy", "dagger", "clean"])
    ap.add_argument("--long", type=int, default=30,
                    help="a blind run of at least this many frames is a blackout")
    ap.add_argument("--min-gap", type=int, default=25,
                    help="minimum frames between two picks in one episode")
    ap.add_argument("--mix", default="blackout=0.60,marginal=0.25,flicker=0.15")
    ap.add_argument("-o", "--out", type=Path,
                    default=Path("data/labels/hybrid/targets_failures.json"))
    ap.add_argument("--only-unlabelled-episodes", action="store_true",
                    help="episodes with NO labels at all. The detectors have "
                         "never seen these, and neither has the frozen metric")
    ap.add_argument("--split-dir", type=Path, default=None,
                    help="write ONE list per episode into this directory "
                         "instead of a single combined file, so a labelling "
                         "session can be run an episode at a time")
    ap.add_argument("--max-per-episode", type=int, default=30,
                    help="cap per episode, used with --split-dir")
    args = ap.parse_args()

    mix = {k: float(v) for k, v in (p.split("=") for p in args.mix.split(","))}
    base = args.det_root / args.variant
    openv = args.det_root / args.open_variant
    if not base.exists():
        raise SystemExit(f"no detections at {base} — run scripts/perception/emit.py")

    already: set[tuple[str, int]] = set()
    if args.labels.exists():
        for r in json.loads(args.labels.read_text()):
            already.add((Path(r["episode"]).name, int(r["frame_idx"])))

    eps = [p.name for p in sorted(base.iterdir())
           if p.is_dir() and group_of(p.name) in args.groups]
    if args.only_unlabelled_episodes:
        labelled_eps = {e for e, _ in already}
        before = len(eps)
        eps = [e for e in eps if e not in labelled_eps]
        print(f"  only-unlabelled: {before} -> {len(eps)} episodes "
              f"({before - len(eps)} already carry labels)")
    print(f"{len(eps)} episodes in groups {args.groups}; "
          f"{len(already)} frames already labelled")

    pools: dict[str, list[tuple[str, int]]] = {k: [] for k in mix}
    for ep in eps:
        cur, nxt, seqs = presence(base / ep)
        by_seq = frame_idx_by_seq(args.episodes_root / ep)
        if not by_seq:
            print(f"  {ep}: no ticks.jsonl, skipping")
            continue
        blind = ~cur & ~nxt

        open_fire = None
        if (openv / ep / "detections.jsonl").exists():
            ocur, onxt, oseqs = presence(openv / ep)
            if len(oseqs) == len(seqs):
                open_fire = (ocur | onxt) & blind      # it fires, we do not

        cats: dict[str, list[int]] = {k: [] for k in mix}
        for start, length in runs_of_true(blind):
            bucket = "blackout" if length >= args.long else (
                "flicker" if length >= 4 else None)
            if bucket in cats:
                # middle of the run: the start frame is the moment of loss and
                # is often genuinely ambiguous, the middle is the steady state
                cats[bucket].append(start + length // 2)
        if open_fire is not None and "marginal" in cats:
            cats["marginal"] = list(np.flatnonzero(open_fire))

        for k, rows in cats.items():
            for r in rows:
                fi = by_seq.get(seqs[r])
                if fi is not None and (ep, fi) not in already:
                    pools[k].append((ep, fi))

    print("\navailable, before spreading:")
    for k, v in pools.items():
        print(f"  {k:9s} {len(v):7d} frames over "
              f"{len({e for e, _ in v})} episodes")

    if args.split_dir:
        args.split_dir.mkdir(parents=True, exist_ok=True)
        by_ep_cat: dict[str, dict[str, list[int]]] = {}
        for k, v in pools.items():
            for ep, fi in v:
                by_ep_cat.setdefault(ep, {}).setdefault(k, []).append(fi)
        written = 0
        for ep in sorted(by_ep_cat):
            rows: list[dict] = []
            for k, frac in mix.items():
                quota = int(round(args.max_per_episode * frac))
                idxs = sorted(by_ep_cat[ep].get(k, []))
                rows += [{"episode": ep, "frame_idx": int(i), "why": k}
                         for i in spread(idxs, quota, args.min_gap)]
            # a category can come up short (most episodes hold few blackouts);
            # backfill from whatever else that episode has rather than
            # under-filling the batch, since the cap is the user's time budget
            if len(rows) < args.max_per_episode:
                taken = {r["frame_idx"] for r in rows}
                spare = sorted({i for v in by_ep_cat[ep].values() for i in v} - taken)
                for i in spread(spare, args.max_per_episode - len(rows), args.min_gap):
                    rows.append({"episode": ep, "frame_idx": int(i), "why": "extra"})
            rows.sort(key=lambda r: r["frame_idx"])
            rows = rows[:args.max_per_episode]
            (args.split_dir / f"{ep}.json").write_text(json.dumps({
                "name": ep, "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "criteria": {"variant": args.variant, "mix": mix,
                             "max_per_episode": args.max_per_episode,
                             "min_gap": args.min_gap},
                "frames": rows}, indent=2))
            written += len(rows)
            print(f"  {ep:44s} {len(rows):3d} frames")
        print(f"\n{written} frames over {len(by_ep_cat)} files -> {args.split_dir}")
        return

    out: list[dict] = []
    for k, frac in mix.items():
        quota = int(round(args.count * frac))
        by_ep: dict[str, list[int]] = {}
        for ep, fi in pools[k]:
            by_ep.setdefault(ep, []).append(fi)
        if not by_ep:
            continue
        # even across episodes, so one long flight cannot own the batch
        per = max(1, quota // len(by_ep))
        got: list[tuple[str, int]] = []
        for ep, idxs in sorted(by_ep.items()):
            got += [(ep, i) for i in spread(sorted(idxs), per, args.min_gap)]
        for ep, fi in got[:quota]:
            out.append({"episode": ep, "frame_idx": int(fi), "why": k})

    out.sort(key=lambda r: (r["episode"], r["frame_idx"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "name": args.out.stem,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "criteria": {"variant": args.variant, "open_variant": args.open_variant,
                     "groups": args.groups, "long": args.long,
                     "min_gap": args.min_gap, "mix": mix},
        "frames": out,
    }, indent=2))

    print(f"\n{len(out)} frames -> {args.out}")
    for k in mix:
        n = sum(1 for r in out if r["why"] == k)
        print(f"  {k:9s} {n:5d}")
    eps_hit = sorted({r["episode"] for r in out})
    print(f"  spread over {len(eps_hit)} episodes")


if __name__ == "__main__":
    main()
