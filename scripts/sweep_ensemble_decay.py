#!/usr/bin/env python3
"""Re-run a recorded flight's plan stream through other `ensemble_decay` values.

`EnsembleExecutor` is deterministic given a sequence of plans and the dt
between ticks, and `policy.jsonl` records both — `chunk_deg` on every
`new_plan` tick plus `t_capture`. So the command stream a different decay
would have produced is computable from a flight that already happened, with
no GPU and no flying.

That matters because the executor turned out to dominate the metric everyone
was ranking models on: the same checkpoint measured **2.80 vs 1.02 yaw
reversals per second** single-step versus chunked+ensemble (devlog
2026-08-26 03:20), larger than every model-side effect measured all week. And
`ensemble_decay` silently differed between generations — 1.0 in every ev2/ev3
flight, 0.3 in every ev4 — which confounded a cross-generation comparison
until it was caught by diffing manifests.

    .venv/bin/python -u scripts/sweep_ensemble_decay.py g2_a005t10_vakthros
    .venv/bin/python -u scripts/sweep_ensemble_decay.py --all-gen2 --decays 0.1 0.3 1.0

## What this can and cannot answer

It reproduces the COMMAND STREAM, so everything derived from commands is
exact: yaw-reversal rate, mean |yaw|, commitment, the direction split.

It cannot answer takeover, flight losses, or anything about where the aircraft
ended up — those depend on the world responding to the commands, and a
different command stream would have produced a different world. **A decay that
looks smoother here is a candidate for a flight, not a winner.** The same
caveat that applies to rmse applies to this: it is an offline proxy, and
offline proxies have ranked backwards four times on this project.

The replay is verified against the recorded `commanded_deg_s` at the flight's
own decay before any other value is reported. A replay that cannot reproduce
what actually happened is not evidence about what would have.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from mountnav.policy.live_chunked import EnsembleExecutor


def load_stream(ep: Path) -> tuple[list[dict], dict]:
    rows = [json.loads(line) for line in (ep / "policy.jsonl").open()]
    manifest = json.loads((ep / "manifest.json").read_text())
    return rows, manifest


def replay(rows: list[dict], decay: float, plan_tick_s: float,
           max_plans: int, latency_compensate: bool = False
           ) -> tuple[np.ndarray, np.ndarray]:
    """(commanded yaw deg/s, armed-and-not-taken-over mask) for one decay.

    Steps the executor exactly as the live loop does: a new plan is inserted
    on the ticks that recorded one, then `advance(dt)` is called with the
    real inter-tick gap.
    """
    ex = EnsembleExecutor(plan_tick_s=plan_tick_s, decay=decay,
                          max_plans=max_plans)
    out, ok, prev_t = [], [], None
    for r in rows:
        t = r.get("t_capture")
        chunk = r.get("chunk_deg")
        if chunk is not None:
            # live uses the measured inference latency, NOT the logged
            # `plan_cursor_s` — that field is `executor.cursor` read AFTER
            # advance() and describes the previous plan's progress
            ex.set_chunk(np.asarray(chunk, dtype=np.float32),
                         initial_cursor=(float(r.get("latency_ms") or 0.0) / 1000.0
                                         if latency_compensate else 0.0))
        dt = 0.0 if prev_t is None or t is None else max(0.0, t - prev_t)
        prev_t = t if t is not None else prev_t
        # a pathological gap (a pause, a stall) is not a tick the executor
        # would have seen; skip rather than integrate a second of plan
        # live seeds the first dt with plan_tick_s rather than 0
        if prev_t is None:
            dt = plan_tick_s
        yaw = ex.advance(dt)[0] if 0.0 < dt < 0.2 else 0.0
        out.append(yaw)
        ok.append(bool(r.get("armed")) and not r.get("takeover"))
    return np.asarray(out), np.asarray(ok)


def stats(yaw: np.ndarray, ok: np.ndarray, ts: np.ndarray) -> dict:
    v = yaw[ok]
    t = ts[ok]
    span = float(t[-1] - t[0]) if len(t) > 1 else 1.0
    nz = v[v != 0]
    sign = np.sign(nz)
    rev = int(np.sum(sign[1:] != sign[:-1])) if len(sign) > 1 else 0
    return {
        "yawrev_s": rev / max(span, 1e-9),
        "abs_yaw": float(np.mean(np.abs(nz))) if len(nz) else 0.0,
        "commit": (float(np.mean(np.abs(nz))) / (rev / max(span, 1e-9))
                   if rev else float("inf")),
        "pct_right": float((nz > 0).mean()) if len(nz) else float("nan"),
        "n": int(len(nz)),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--all-gen2", action="store_true",
                    help="every episode whose name starts with g2_")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--decays", type=float, nargs="+",
                    default=[0.1, 0.2, 0.3, 0.5, 1.0, 2.0])
    ap.add_argument("--tolerance", type=float, default=0.05,
                    help="max |replay yawrev/s - recorded yawrev/s| at the "
                         "flight's own decay before the sweep is rejected. "
                         "Gating on the METRIC, not on command error: the "
                         "replay cannot match commands exactly because live "
                         "dt comes from perf_counter() at actuation while the "
                         "replay has only t_capture, but that residual is "
                         "~0.2-0.3%% of command magnitude and moves yawrev by "
                         "<0.01 (measured 2026-08-26 on both gen2 flights)")
    args = ap.parse_args()

    names = list(args.episodes)
    if args.all_gen2:
        names += sorted(p.name for p in args.episodes_root.glob("g2_*")
                        if (p / "policy.jsonl").exists())
    if not names:
        raise SystemExit("no episodes given")

    for name in sorted(set(names)):
        ep = args.episodes_root / name
        if not (ep / "policy.jsonl").exists():
            print(f"{name}: no policy.jsonl, skipping")
            continue
        if not (ep / "manifest.json").exists():
            # the manifest is written at close, so this is a recording still
            # in progress — not an error, just not finished
            print(f"{name}: no manifest yet (recording in progress?), skipping")
            continue
        rows, manifest = load_stream(ep)
        native = manifest.get("ensemble_decay")
        tick = float(manifest.get("plan_tick_s") or rows[0].get("plan_tick_s") or 0.021)
        max_plans = int(manifest.get("ensemble_max_plans") or 8)
        if native is None:
            print(f"{name}: not an ensemble flight, skipping")
            continue

        ts = np.asarray([r.get("t_capture") or np.nan for r in rows], dtype=float)
        rec = np.asarray([r["commanded_deg_s"][0]
                          if isinstance(r.get("commanded_deg_s"), list)
                          and r["commanded_deg_s"] else np.nan for r in rows])

        # --- gate: reproduce the flight before predicting anything else
        latcomp = bool(manifest.get("latency_compensate"))
        yaw, ok = replay(rows, float(native), tick, max_plans, latcomp)
        m = ok & ~np.isnan(rec)
        s_rec = stats(np.nan_to_num(rec), m, ts)
        s_rep = stats(yaw, m, ts)
        err = abs(s_rep["yawrev_s"] - s_rec["yawrev_s"])
        mae = float(np.mean(np.abs(yaw[m] - rec[m]))) if m.any() else float("inf")
        print(f"\n=== {name}   native decay {native}, tick {tick*1000:.0f} ms, "
              f"max_plans {max_plans}")
        print(f"    replay fidelity: yawrev/s {s_rec['yawrev_s']:.3f} recorded vs "
              f"{s_rep['yawrev_s']:.3f} replayed (err {err:.3f}); "
              f"command MAE {mae:.3f} deg/s over {int(m.sum())} ticks", end="")
        if err > args.tolerance:
            print(f"  -> REJECTED (> {args.tolerance}); not reporting a sweep "
                  f"built on a replay that cannot reproduce the flight")
            continue
        print("  -> ok")

        base = stats(yaw, ok, ts)
        print(f"    {'decay':>7s}{'yawrev/s':>10s}{'|yaw|':>9s}{'commit':>9s}"
              f"{'%right':>9s}{'vs native':>11s}")
        for d in sorted(set(args.decays) | {float(native)}):
            y, o = replay(rows, d, tick, max_plans, latcomp)
            s = stats(y, o, ts)
            tag = "  <- native" if abs(d - float(native)) < 1e-9 else ""
            print(f"    {d:7.2f}{s['yawrev_s']:10.2f}{s['abs_yaw']:9.2f}"
                  f"{s['commit']:9.1f}{s['pct_right']:9.1%}"
                  f"{s['yawrev_s'] - base['yawrev_s']:+11.2f}{tag}")
        # effective plan count, the thing decay actually controls
        print("    effective plans blended: " + "  ".join(
            f"{d:.2f}->{sum(math.exp(-d*i) for i in range(max_plans)):.1f}"
            for d in sorted(set(args.decays) | {float(native)})))


if __name__ == "__main__":
    main()
