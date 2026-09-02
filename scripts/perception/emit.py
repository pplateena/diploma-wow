#!/usr/bin/env python3
"""Stage 2 -> 4 in batch: cached observations become `detections.jsonl`.

The GPU pass (`run.py`) is the expensive half and has already happened. This
is the cheap half — `select()` then `emit()`, both pure functions over
already-recorded evidence, no GPU, no detector, no episode frames. That is
the whole reason stage 2 is stored raw: re-deriving detections under a
different `SelectParams` costs minutes, so `patch_min_score`, the admission
floors and every future rule stay sweepable against the frozen metric
forever without observing anything again.

    .venv/bin/python -u scripts/perception/emit.py
    .venv/bin/python -u scripts/perception/emit.py --patch-min-score 0.90
    .venv/bin/python -u scripts/perception/emit.py --episodes run21 run22

Output, one directory per parameter set:

    data/detections/<stage>/<name>/<episode>/detections.jsonl
    data/detections/<stage>/<name>/meta.json     params + observation lineage

**The variant name is derived from the parameters, not chosen.** Two runs
with the same settings land in the same directory; two runs with different
settings cannot. "Which detections was this policy trained on" is then
answerable from the path alone, which is the same reasoning that gave
`data/{labels,models}/<stage>/` its layout after the answer became
unrecoverable once already.

`meta.json` also carries the YOLO/head weight hashes copied from the
observation set, so the chain from weights to detections to policy is
readable end to end.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

from mountnav.perception_v2.emit import emit
from mountnav.perception_v2.record import read_observations, write_detections
from mountnav.perception_v2.select import SelectParams, select

CLASSES = ("current", "next")


def variant_name(p: SelectParams) -> str:
    """A short, deterministic directory name for one parameter set.

    Every field that changes the output appears, so two different rules can
    never share a directory. Values are rendered without a decimal point
    because this becomes a path component.
    """
    floors = dict(p.min_mass)
    parts = [p.mass,
             f"lb{int(round(p.label_bonus * 1000)):03d}",
             f"p{int(round(p.patch_min_score * 100)):03d}",
             f"pk{int(round(p.peak_frac * 100)):03d}"]
    for cls in CLASSES:
        parts.append(f"{cls[:3]}{int(round(floors.get(cls, 0.0) * 100)):03d}")
    if p.yolo_min_conf > 0:
        parts.append(f"yc{int(round(p.yolo_min_conf * 100)):03d}")
    return "_".join(parts)


def _lineage(obs_root: Path, episodes: list[str]) -> dict:
    """Weight identity of the observation set, and a check that it is ONE set.

    A cache silently mixing two detector generations is the failure mode that
    made "which labels was this trained on" unanswerable in v1. Cheap to
    check here, impossible to reconstruct later.
    """
    seen: dict[str, list[str]] = {}
    first = None
    for name in episodes:
        meta = obs_root / name / "meta.json"
        if not meta.exists():
            continue
        m = json.loads(meta.read_text())
        key = json.dumps({"yolo": m.get("yolo"), "heads": m.get("heads"),
                          "config": m.get("config")}, sort_keys=True)
        seen.setdefault(key, []).append(name)
        if first is None:
            first = m
    groups = {} if len(seen) <= 1 else {
        f"set{i}": eps for i, eps in enumerate(seen.values())}
    return {"observation_sets": len(seen),
            "yolo": (first or {}).get("yolo"),
            "heads": (first or {}).get("heads"),
            "observe_config": (first or {}).get("config"),
            "groups": groups}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--obs-root", type=Path, default=None)
    ap.add_argument("--out-root", type=Path, default=None)
    ap.add_argument("--episodes", nargs="*", default=None,
                    help="default: every episode in --obs-root")
    ap.add_argument("--name", default=None,
                    help="override the derived variant directory name")
    ap.add_argument("--force", action="store_true")
    # ---- SelectParams. Defaults are the current operating point
    # (docs/deprecated/results/NEXT.md — retired; note its holdout was stale —
    # devlog 2026-08-25 22:00), NOT neutral values.
    ap.add_argument("--mass", default="density", choices=("density", "share"))
    ap.add_argument("--label-bonus", type=float, default=0.05)
    ap.add_argument("--patch-min-score", type=float, default=0.98)
    ap.add_argument("--peak-frac", type=float, default=0.5)
    ap.add_argument("--yolo-min-conf", type=float, default=0.0)
    ap.add_argument("--floor-current", type=float, default=0.20)
    ap.add_argument("--floor-next", type=float, default=0.40)
    args = ap.parse_args()

    obs_root = args.obs_root or Path("data/observations") / args.stage
    if not obs_root.exists():
        raise SystemExit(f"no observations at {obs_root} — run "
                         f"scripts/perception/run.py first")

    params = SelectParams(
        mass=args.mass, label_bonus=args.label_bonus,
        patch_min_score=args.patch_min_score, peak_frac=args.peak_frac,
        yolo_min_conf=args.yolo_min_conf,
        min_mass=(("current", args.floor_current), ("next", args.floor_next)))
    name = args.name or variant_name(params)
    out_root = (args.out_root or Path("data/detections") / args.stage) / name

    episodes = args.episodes or sorted(
        d.name for d in obs_root.iterdir()
        if (d / "observations.jsonl").exists())
    if not episodes:
        raise SystemExit(f"no observation directories in {obs_root}")

    print(f"variant {name}")
    print(f"  {params}")
    print(f"  {len(episodes)} episodes: {obs_root} -> {out_root}")

    lineage = _lineage(obs_root, episodes)
    if lineage["observation_sets"] > 1:
        print(f"  WARNING: {lineage['observation_sets']} different observation "
              f"configurations in this set — the detections will mix detector "
              f"generations. Groups: "
              f"{ {k: len(v) for k, v in lineage['groups'].items()} }")

    out_root.mkdir(parents=True, exist_ok=True)
    totals = {c: [0, 0] for c in CLASSES}     # [present, n]
    t0 = time.perf_counter()
    n_frames = 0
    done = 0

    for ep in episodes:
        out = out_root / ep
        if (out / "detections.jsonl").exists() and not args.force:
            print(f"  {ep}: exists, skipping (--force to redo)")
            continue
        obs = read_observations(obs_root / ep)
        dets = [emit(o, select(o, params)) for o in obs]
        out.mkdir(parents=True, exist_ok=True)
        write_detections(out, dets)
        n_frames += len(dets)
        done += 1

        rate = {}
        for c in CLASSES:
            hit = sum(1 for d in dets if (d.of(c) and d.of(c).present))
            totals[c][0] += hit
            totals[c][1] += len(dets)
            rate[c] = hit / len(dets) if dets else 0.0
        print(f"  {ep}: {len(dets)} frames, "
              + "  ".join(f"{c} {rate[c]:5.1%}" for c in CLASSES), flush=True)

    dt = time.perf_counter() - t0
    (out_root / "meta.json").write_text(json.dumps({
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stage": args.stage,
        "variant": name,
        "select_params": {k: (list(map(list, v)) if k == "min_mass" else v)
                          for k, v in vars(params).items()},
        "obs_root": str(obs_root),
        "episodes": episodes,
        "lineage": lineage,
    }, indent=2))

    print(f"\n{done} episodes written, {n_frames} frames in {dt:.1f}s"
          + (f" ({dt / n_frames * 1000:.2f} ms/frame)" if n_frames else ""))
    print("detection rate over everything written:")
    for c in CLASSES:
        hit, n = totals[c]
        print(f"    {c:8s} {hit:7d}/{n:<7d} {hit / n if n else 0:6.1%}")
    print(f"-> {out_root}")


if __name__ == "__main__":
    main()
