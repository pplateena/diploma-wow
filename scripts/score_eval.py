"""Score live-policy eval episodes on objective flight metrics.

The qualitative `review.txt` a human writes after a run is the primary evidence
(offline RMSE has ranked models backwards against live flying more than once).
This script supplies the numbers that a human cannot count by eye - race time,
how often the commanded yaw reverses - so the two can be cross-checked against
each other.

Everything here comes from `ticks.jsonl` + `policy.jsonl`; no frames are read,
so it is fast even on a 20 GB episode.

Gate progress and detection state are NOT machine-measurable from a live
episode and never will be - see `PROJECT.md` §7 V9. Gates come from the
human's `review.txt`; detection behaviour comes from replaying the recorded
frames through a detector, not from the live recording.

    .venv/bin/python -u scripts/score_eval.py eval_a eval_b eval_c

Metric notes:

- **yaw reversals/s**: sign changes of the COMMANDED yaw rate, ignoring
  anything inside a deadband. This is the quantity that separates "snappy"
  from "oscillating" - both have high amplitude, but only one keeps its sign.
  The amplitude ratio reported by training cannot tell them apart.
- **commit**: mean |yaw| divided by the reversal rate - degrees of commanded
  rate spent per change of mind. Measured 2026-08-25 on wild_preserve, this
  ordered three models exactly as the human review did where both amplitude
  and (live) mean |yaw| ordered them exactly BACKWARDS.
- **flight losses**: `is_gliding` going true -> false mid-race, attributed to
  whoever held the stick `ATTRIB_S` before the loss, since the controller that
  created the bad state is the one responsible for it, not the one holding the
  wreck.
- **slow glide**: fraction of gliding ticks under `SLOW_SPEED`. Absolute, not
  a per-run quantile, so it is comparable across runs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

SLOW_SPEED = 40.0      # glide_speed units; ~the 12th percentile across runs
ATTRIB_S = 1.0         # attribute a flight loss to whoever flew this long before
YAW_DEADBAND = 2.0     # deg/s; below this a sign change is noise, not a reversal


def _load(ep: Path):
    ticks = [json.loads(l) for l in (ep / "ticks.jsonl").open()]
    manifest = json.loads((ep / "manifest.json").read_text())
    compacted = "compacted_from" in manifest
    # On a COMPACTED episode `ticks.jsonl` holds only the kept frames while
    # their timestamps still span the whole race, so any per-second rate
    # computed from it is wrong by the compaction ratio (measured 2026-08-25:
    # 43 Hz read as 14 Hz, commit 8.5 read as 38.9). `policy_full.jsonl` keeps
    # every original row - that is what it exists for - so the command stream
    # is taken from there whenever it is present.
    full = ep / "policy_full.jsonl"
    src = full if full.exists() else ep / "policy.jsonl"
    rows = [json.loads(l) for l in src.open()] if src.exists() else []
    policy = {d["seq"]: d for d in rows}
    return ticks, policy, rows, manifest, compacted, src.name


def _reversals(yaw: np.ndarray, t: np.ndarray) -> float:
    """Sign changes per second of a command stream, ignoring the deadband."""
    live = yaw[np.abs(yaw) >= YAW_DEADBAND]
    if len(live) < 2 or t[-1] <= t[0]:
        return 0.0
    sign = np.sign(live)
    return float(np.count_nonzero(sign[1:] != sign[:-1]) / (t[-1] - t[0]))


def score(ep: Path) -> dict:
    ticks, policy, sidecar, manifest, compacted, src = _load(ep)

    rows = [d for d in ticks if d.get("telem") and d["telem"].get("in_race")]
    if not rows:
        return {"episode": ep.name, "error": "no in-race ticks"}

    t = np.array([d["t_tick"] for d in rows])
    gliding = np.array([bool(d["telem"]["is_gliding"]) for d in rows])
    speed = np.array([float(d["telem"]["glide_speed"]) for d in rows])
    race_t = np.array([float(d["telem"]["race_time"]) for d in rows])

    # command stream: the full sidecar when there is one, else the ticks
    cmd = [d for d in sidecar if d.get("armed", True)]
    if cmd:
        ct = np.array([float(d["t_capture"]) for d in cmd])
        yaw = np.array([float((d.get("commanded_deg_s") or [0.0, 0.0])[0]) for d in cmd])
        pitch = np.array([float((d.get("commanded_deg_s") or [0.0, 0.0])[1]) for d in cmd])
        takeover_cmd = np.array([bool(d.get("takeover", False)) for d in cmd])
        n_cmd = len(cmd)
    else:
        ct, n_cmd = t, len(rows)
        yaw = np.array([(d.get("action") or {}).get("dyaw", 0.0) or 0.0 for d in rows])
        pitch = np.array([(d.get("action") or {}).get("dpitch", 0.0) or 0.0 for d in rows])
        takeover_cmd = np.array([bool(policy.get(d["seq"], {}).get("takeover", False))
                                 for d in rows])
    dur = float(ct[-1] - ct[0]) if len(ct) > 1 else 0.0

    takeover = np.array([bool(policy.get(d["seq"], {}).get("takeover", False)) for d in rows])

    # flight losses, attributed ATTRIB_S before the transition
    losses_policy = losses_human = 0
    for i in np.flatnonzero(gliding[:-1] & ~gliding[1:]):
        j = int(np.searchsorted(t, t[i] - ATTRIB_S))
        if takeover[max(j, 0)]:
            losses_human += 1
        else:
            losses_policy += 1

    abilities: dict[str, int] = {}
    for d in rows:
        for k, v in (policy.get(d["seq"], {}).get("ability_presses") or {}).items():
            abilities[k] = abilities.get(k, 0) + int(v)

    glide = gliding & (speed > 0)
    return {
        "episode": ep.name,
        "policy": Path(manifest.get("policy_weights", "?")).stem,
        "dur_s": dur,
        "race_time_s": float(race_t[-1] - race_t[0]),
        "n_ticks": n_cmd,
        "hz": n_cmd / dur if dur else 0.0,
        "takeover_pct": float(takeover_cmd.mean() * 100),
        "compacted": compacted,
        "src": src,
        "yaw_rev_s": _reversals(yaw, ct),
        "pitch_rev_s": _reversals(pitch, ct),
        "yaw_abs": float(np.abs(yaw).mean()),
        "commit": float(np.abs(yaw).mean() / yr) if (yr := _reversals(yaw, ct)) else float("inf"),
        "pitch_abs": float(np.abs(pitch).mean()),
        "slow_glide_pct": float((speed[glide] < SLOW_SPEED).mean() * 100) if glide.any() else 0.0,
        "median_speed": float(np.median(speed[glide])) if glide.any() else 0.0,
        "loss_policy": losses_policy,
        "loss_human": losses_human,
        "abilities": abilities,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    args = ap.parse_args()

    results = []
    for name in args.episodes:
        ep = Path(name)
        if not ep.exists():
            ep = args.episodes_root / name
        results.append(score(ep))

    hdr = (f"{'episode':38s} {'race_s':>7s} {'tko%':>6s} "
           f"{'yawrev/s':>9s} {'|yaw|':>7s} {'commit':>7s} {'pitrev/s':>9s} {'slow%':>6s} {'medspd':>7s} "
           f"{'loss P/H':>9s} {'hz':>5s}")
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        if "error" in r:
            print(f"{r['episode']:38s} {r['error']}")
            continue
        print(f"{r['episode']:38s} {r['race_time_s']:7.1f} "
              f"{r['takeover_pct']:6.1f} {r['yaw_rev_s']:9.2f} "
              f"{r['yaw_abs']:7.2f} {r['commit']:7.1f} {r['pitch_rev_s']:9.2f} {r['slow_glide_pct']:6.1f} "
              f"{r['median_speed']:7.1f} {r['loss_policy']:4d}/{r['loss_human']:<4d} "
              f"{r['hz']:5.1f}")

    part = [r for r in results if r.get("compacted")]
    if part:
        print("\n  COMPACTED (command stream from policy_full.jsonl; telemetry "
              "columns - slow%, medspd, losses - cover kept frames ONLY):")
        for r in part:
            print(f"    {r['episode']}")

    print()
    for r in results:
        if "error" not in r and r["abilities"]:
            print(f"{r['episode']:38s} abilities: {r['abilities']}")


if __name__ == "__main__":
    main()
