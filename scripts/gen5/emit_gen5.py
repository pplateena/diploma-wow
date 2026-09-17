#!/usr/bin/env python3
"""gen5 stage 2 -> 4: cached observations become `detections.jsonl`.

The cheap half. `select()` then `emit()`, both pure functions over evidence
that is already on disk — no GPU, no detector, no episode frames. That is the
entire reason stage 2 is stored raw: re-deriving detections under a different
`SelectParams` costs minutes, so every admission floor and every future rule
stays sweepable against the frozen metric forever without observing anything
again.

    .venv/bin/python -u scripts/gen5/emit_gen5.py --status
    .venv/bin/python -u scripts/gen5/emit_gen5.py --course wild
    .venv/bin/python -u scripts/gen5/emit_gen5.py --patch-min-score 0.90

Output, one directory per parameter set:

    data/detections_gen5/<variant>/<episode>/detections.jsonl
    data/detections_gen5/<variant>/<episode>/index.json    row -> frame_idx/seq
    data/detections_gen5/<variant>/<episode>/emitted.json  done-marker [LAST]
    data/detections_gen5/<variant>/meta.json               params + lineage

**The variant name is derived from the parameters, not chosen** — reusing
`scripts/perception/emit.py:variant_name`, so a gen5 variant directory is
named identically to the gen4 one built from the same rule and the two are
directly comparable. Two runs with the same settings land in the same
directory; two runs with different settings cannot share one.

## Incremental, resumable, safe to re-run while recording continues

- An episode whose observations are missing, truncated or stale is not
  emitted. It is reported, and it is never served from a neighbouring
  variant or stage: **no cross-stage and no cross-variant fallback.** A silent
  fallback is how "which detections was this trained on" became unanswerable
  in v1.
- `emitted.json` is written LAST and holds the row count plus the observation
  fingerprint the rows came from. `detections.jsonl` alone is not proof of
  completion — it is written in one streaming pass and a kill leaves a
  truncated file that reads back without error. A row-count mismatch, or an
  observation set that has since been re-observed, marks the episode `partial`
  or `stale` and it is redone.

## The join key

`Detection.seq` is the capture counter, NOT `frame_idx`; run21's frame 25 is
seq 33103, and a positional join silently misaligns. `index.json` is copied
forward from the observation store so a seq-keyed map can be built here
without reopening the episode.

`seq == -1` is the telemetry-decode sentinel and several frames in an episode
share it (`evalrr40_facing_vec256_wild_preserve` has 11, `g3_h4_rearm_wild`
has 9). Those frames ARE emitted — the detector evidence is real — but
`gen5_common.seq_index()` builds the seq map from non-sentinel rows only, and
raises rather than letting a repeat overwrite a row. Sentinel rows stay
reachable by `frame_idx`, which is total and unique.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "perception"))

from gen5_common import (  # noqa: E402
    DET_ROOT, DONE, MISSING, OBS_ROOT, PARTIAL, STALE, add_selection_args,
    cpu_default, det_state, fingerprint, load_plan, obs_state, read_index,
    select_rows, status_report,
)

from emit import variant_name  # noqa: E402  (scripts/perception/emit.py)

from mountnav.recorder.plan import generation_of  # noqa: E402
from mountnav.perception_v2.emit import emit  # noqa: E402
from mountnav.perception_v2.record import (  # noqa: E402
    read_observations, write_detections,
)
from mountnav.perception_v2.select import SelectParams, select  # noqa: E402

CLASSES = ("current", "next")


def row_game_times(index: dict, episode_dir: Path | None) -> list[float | None] | None:
    """`game_time` for every observation row - the join key the frozen format
    specifies (docs/RECORDER_FREEZE.md section 1), instead of `seq`.

    From `index.json` when observe recorded it (from 2026-09-10). Otherwise
    derived from the episode's ticks through each row's `frame_idx`, which is
    sound for a DENSE episode - `EpisodeWriter.write` stores exactly one frame
    per tick, so frame row N IS tick N by construction. A sparse (pruned) episode
    needs its frames_index, so this refuses rather than guess if the episode is
    not dense; observe_gen5 records game_time in index.json, so the fallback is
    only reached for observations older than 2026-09-10.
    """
    if index.get("game_time") is not None:
        return list(index["game_time"])
    if episode_dir is None or not (Path(episode_dir) / "ticks.jsonl").exists():
        return None
    gts = []
    for line in (Path(episode_dir) / "ticks.jsonl").read_text().splitlines():
        if line.strip():
            gts.append((json.loads(line).get("telem") or {}).get("game_time"))
    man = json.loads((Path(episode_dir) / "manifest.json").read_text())
    if len(gts) != man["n_frames"]:
        raise ValueError(
            f"{Path(episode_dir).name}: {len(gts)} ticks for {man['n_frames']} "
            f"frames - not a dense episode, so frame_idx does not identify a "
            f"tick and game_time cannot be derived without a frames_index")
    return [gts[int(f)] for f in index["frame_idx"]]


def emit_episode(obs_dir: Path, out: Path, params: SelectParams,
                 episode_dir: Path | None = None) -> dict:
    """One episode's detections. Pure over recorded evidence; no frames read.

    Runs in a worker process, so it takes and returns only plain data.
    """
    obs_dir, out = Path(obs_dir), Path(out)
    observations = read_observations(obs_dir)
    dets = [emit(o, select(o, params)) for o in observations]
    index = read_index(obs_dir)
    game_times = row_game_times(index, episode_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_detections(out, dets, game_times)

    (out / "index.json").write_text(json.dumps(index))
    rate = {c: sum(1 for d in dets if (d.of(c) and d.of(c).present))
            for c in CLASSES}
    source = json.loads((obs_dir / "meta.json").read_text()).get("source")
    # LAST: everything above must be on disk before this file exists
    (out / "emitted.json").write_text(json.dumps({
        "episode": obs_dir.name, "n_rows": len(dets),
        "n_sentinel_seq": index.get("n_sentinel", 0),
        "present": rate, "source": source,
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }, indent=2))
    return {"episode": obs_dir.name, "n": len(dets), "present": rate}


def _worker(job: tuple) -> dict:
    obs_dir, out, params, episode_dir = job
    return emit_episode(Path(obs_dir), Path(out), params,
                        Path(episode_dir) if episode_dir else None)


def lineage(obs_root: Path, episodes: list[str]) -> dict:
    """Weight identity of the observation set, and a check that it is ONE set.

    Cheap here, impossible to reconstruct later. `observe_gen5.py` already
    refuses to mix generations inside one store; this re-checks at the point
    the detections are named, because that name is what a policy will cite.
    """
    seen: dict[str, list[str]] = {}
    first = None
    for name in episodes:
        meta = Path(obs_root) / name / "meta.json"
        if not meta.exists():
            continue
        m = json.loads(meta.read_text())
        key = json.dumps({"yolo": m.get("yolo"), "heads": m.get("heads"),
                          "config": m.get("config")}, sort_keys=True)
        seen.setdefault(key, []).append(name)
        if first is None:
            first = m
    return {"observation_sets": len(seen),
            "yolo": (first or {}).get("yolo"),
            "heads": (first or {}).get("heads"),
            "observe_config": (first or {}).get("config"),
            "weights_stage": (first or {}).get("weights_stage"),
            "groups": {} if len(seen) <= 1 else {
                f"set{i}": eps for i, eps in enumerate(seen.values())}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_selection_args(ap)
    ap.add_argument("--obs-root", type=Path, default=OBS_ROOT)
    ap.add_argument("--out-root", type=Path, default=DET_ROOT)
    ap.add_argument("--name", default=None,
                    help="override the derived variant directory name")
    ap.add_argument("--jobs", type=int, default=cpu_default(),
                    help="episodes emitted in parallel (1 = in-process)")
    ap.add_argument("--force", action="store_true",
                    help="redo episodes that are already done")
    # ---- SelectParams. The current operating point, NOT neutral values.
    ap.add_argument("--mass", default="density", choices=("density", "share"))
    ap.add_argument("--label-bonus", type=float, default=0.05)
    ap.add_argument("--patch-min-score", type=float, default=0.98)
    ap.add_argument("--peak-frac", type=float, default=0.5)
    ap.add_argument("--yolo-min-conf", type=float, default=0.0)
    ap.add_argument("--floor-current", type=float, default=0.20)
    ap.add_argument("--floor-next", type=float, default=0.40)
    args = ap.parse_args(argv)

    params = SelectParams(
        mass=args.mass, label_bonus=args.label_bonus,
        patch_min_score=args.patch_min_score, peak_frac=args.peak_frac,
        yolo_min_conf=args.yolo_min_conf,
        min_mass=(("current", args.floor_current), ("next", args.floor_next)))
    variant = args.name or variant_name(params)
    out_root = Path(args.out_root) / variant

    plan = load_plan(args.plan)
    rows = select_rows(plan, args.course, args.episodes, args.section)
    if not rows:
        raise SystemExit("selection matched no plan rows")

    if args.status:
        print(f"variant {variant}")
        for line in status_report(rows, args.episodes_root, args.obs_root,
                                  out_root, detail=args.detail):
            print(line)
        return 0

    todo, skipped, blocked = [], [], []
    for r in rows:
        obs_dir = Path(args.obs_root) / r.run_hint
        ep = Path(args.episodes_root) / r.run_hint
        o = obs_state(obs_dir, fingerprint(ep) if ep.is_dir() else None)
        if o != DONE:
            # NOT served from another variant or stage: an episode with no
            # usable observations is an error to report, not something to
            # paper over with a neighbouring directory
            blocked.append((r.run_hint, o))
            continue
        state = det_state(out_root / r.run_hint, obs_dir)
        if state == DONE and not args.force:
            skipped.append(r.run_hint)
            continue
        todo.append((r, obs_dir, out_root / r.run_hint, state))

    print(f"variant {variant}")
    print(f"  {params}")
    print(f"  {args.obs_root} -> {out_root}")
    print(f"gen5 emit: {len(rows)} planned, {len(skipped)} already done, "
          f"{len(blocked)} without usable observations, {len(todo)} to do")
    for name, o in blocked:
        why = {MISSING: "not observed yet — run observe_gen5.py",
               PARTIAL: "observations truncated — re-observe",
               STALE: "episode changed since it was observed — re-observe",
               }.get(o, o)
        print(f"  {name}: {why}")
    for r, _o, _out, state in todo:
        if state != MISSING:
            print(f"  {r.run_hint}: {state} — redoing")
    if not todo:
        return 1 if blocked else 0

    out_root.mkdir(parents=True, exist_ok=True)
    jobs = [(str(o), str(out), params, str(Path(args.episodes_root) / r.run_hint))
            for r, o, out, _s in todo]
    t0 = time.perf_counter()
    n_frames = 0
    totals = {c: [0, 0] for c in CLASSES}
    n_jobs = max(1, min(args.jobs, len(jobs)))

    def account(res: dict) -> None:
        nonlocal n_frames
        n_frames += res["n"]
        for c in CLASSES:
            totals[c][0] += res["present"][c]
            totals[c][1] += res["n"]
        print(f"  {res['episode']}: {res['n']} frames, " + "  ".join(
            f"{c} {res['present'][c] / max(res['n'], 1):5.1%}" for c in CLASSES),
            flush=True)

    if n_jobs == 1:
        for job in jobs:
            account(_worker(job))
    else:
        with ProcessPoolExecutor(max_workers=n_jobs) as pool:
            for res in pool.map(_worker, jobs):
                account(res)
    dt = time.perf_counter() - t0

    written = sorted(set(
        [r.run_hint for r, _o, _out, _s in todo] + skipped))
    (out_root / "meta.json").write_text(json.dumps({
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        # The generation(s) of the episodes actually emitted, read off their
        # names. Was a literal "gen5", so every atlas variant claimed gen5.
        "episode_generations": sorted({generation_of(n) for n in written}),
        "variant": variant,
        "select_params": {k: (list(map(list, v)) if k == "min_mass" else v)
                          for k, v in vars(params).items()},
        "obs_root": str(args.obs_root),
        "plan": str(args.plan),
        "episodes": written,
        "lineage": lineage(args.obs_root, written),
    }, indent=2))

    print(f"\n{len(todo)} episodes, {n_frames} frames in {dt:.1f}s"
          + (f" ({dt / n_frames * 1000:.2f} ms/frame"
             + (f", {n_jobs} jobs" if n_jobs > 1 else "") + ")"
             if n_frames else ""))
    print("detection rate over what was written this run:")
    for c in CLASSES:
        hit, n = totals[c]
        print(f"    {c:8s} {hit:7d}/{n:<7d} {hit / n if n else 0:6.1%}")
    print(f"-> {out_root}")
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
