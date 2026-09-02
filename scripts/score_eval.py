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
- **compaction**: on a compacted episode every telemetry-derived column
  (`TELEMETRY_KEYS`) covers only the kept frames. `race_s` is the worst
  affected and is marked `*` in the row - see `TELEMETRY_KEYS` for why.

## Takeover disagreement (the second table)

`takeover%` measures the **operator's decision to intervene**, not the model.
`eval_show_g5big_wild` scored 1.8% - the lowest ever recorded - on a flight
where the operator chose to let it fail, and it failed. A model cannot be
ranked by how often a human felt like grabbing the stick.

The disagreement family is **conditional on the intervention having already
happened**, so it measures the model at exactly the frames where it was
failing. The takeover contract makes that possible: injection is suspended but
prediction continues (`policy/live.py`, `live_chunked.py`), so every takeover
row of the sidecar carries what the policy *wanted* (`predicted_deg_s`)
alongside what the operator actually *injected* (`human_counts`) for the same
frame. See `docs/TAKEOVER_DATA.md`.

**Yaw and pitch are computed independently and never pooled.** Yaw's
counts-per-degree constant was confirmed against `facing` telemetry
(PROJECT.md §7 V7); pitch's was never measured and its *sign* is an explicitly
unverified assumption. A pooled magnitude would silently rest a yaw conclusion
on a pitch guess.

**These columns are compaction-safe.** Both signals come from the same sidecar
row, and `policy_full.jsonl` survives compaction intact, so nothing here joins
`TELEMETRY_KEYS` - `tests/test_score_eval.py` proves that rather than
asserting it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from mountnav.actuation.uinput_actuator import DEG_PER_COUNT

SLOW_SPEED = 40.0      # glide_speed units; ~the 12th percentile across runs
ATTRIB_S = 1.0         # attribute a flight loss to whoever flew this long before
YAW_DEADBAND = 2.0     # deg/s; below this a sign change is noise, not a reversal

#: deg/s below which a signed disagreement is not evidence of anything.
#:
#: **Set by the human's quantisation, not by taste.** `human_counts` are raw
#: evdev REL counts, so the smallest correction an operator can make in one
#: tick is ONE count: `DEG_PER_COUNT / dt` = 0.1253 / ~0.021 s = **5.97 deg/s**
#: at the ~43-46 Hz loop rate this project records at. A deadband under that
#: does not gate the human signal at all - every nonzero count clears it,
#: including the one-count hand jitter that a mouse produces constantly while
#: held - and those ticks then get counted as "the operator wanted the other
#: way". 6.0 is that quantum, rounded, applied to both sides in deg/s.
DISAGREE_DEADBAND = 6.0

#: Ticks whose dt is outside this are dropped from every disagreement term.
#: `human_counts / dt` divides by it, so a zero or negative dt is fatal and a
#: multi-second frame hitch turns a whole stretch of hand movement into a
#: meaningless average rate.
DT_RANGE = (1e-3, 0.5)

#: A takeover run shorter than this gets no divergence slope. Fitting a line
#: to three points of a quantised signal measures the quantisation.
MIN_RUN_TICKS = 5

#: Takeover seconds below which a flight's disagreement numbers are reported
#: but excluded from any ranking - `eval_show_g5c_wild2` is 85 ticks of pure
#: takeover (~2 s), which is a sample, not a measurement.
MIN_TAKEOVER_S = 5.0

#: Result keys computed from `ticks.jsonl` telemetry rather than from the
#: command stream. On a COMPACTED episode `ticks.jsonl` holds only the KEPT
#: frames, so every one of these covers the kept frames only and is wrong by
#: the compaction ratio.
#:
#: **`race_time_s` is the worst of them and was missing from this list until
#: 2026-08-27.** It is `race_time` last-minus-first over the surviving ticks,
#: so it reads as the duration of the kept slice, not of the race:
#: `g3_pass_split_wild` scores **34.6 s** against a true **87.0 s** (589 kept
#: ticks of 3,705). That number reached two separate analyses before anyone
#: noticed the footnote did not name it - which is why the compacted marker is
#: now printed IN the row (`*` on `race_s`) and not only underneath the table,
#: and why `tests/test_score_eval.py` pins this tuple against a real
#: compaction rather than trusting the comment.
TELEMETRY_KEYS: tuple[str, ...] = (
    "race_time_s", "slow_glide_pct", "median_speed", "loss_policy", "loss_human",
)

#: The table headers those keys print under, for the footnote.
TELEMETRY_COLUMNS: tuple[str, ...] = ("race_s", "slow%", "medspd", "loss P/H")

#: Suffix stamped on `race_s` for a compacted episode.
COMPACTED_MARK = "*"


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


#: Result keys the disagreement family contributes, in table order. Every one
#: of them is `None` when the episode cannot carry them (no sidecar, no
#: `predicted_deg_s`/`human_counts`, or no takeover ticks at all) - never NaN,
#: because `NaN != NaN` would make the compaction guard in
#: `tests/test_score_eval.py` report a column as "moved" when it did not.
DISAGREE_KEYS: tuple[str, ...] = (
    "takeover_s", "tko_n",
    "tko_sign_yaw_pct", "tko_sign_pitch_pct",
    "tko_sign_n_yaw", "tko_sign_n_pitch",
    "tko_mae_yaw", "tko_mae_pitch",
    "tko_human_deg_yaw", "tko_human_deg_pitch",
    "tko_ratio_yaw", "tko_ratio_pitch",
    "tko_div_yaw", "tko_div_pitch",
)


def _runs(idx: np.ndarray) -> list[np.ndarray]:
    """Split sorted indices into maximal consecutive runs."""
    if len(idx) == 0:
        return []
    cut = np.flatnonzero(np.diff(idx) != 1) + 1
    return [r for r in np.split(idx, cut) if len(r)]


def _divergence(err: np.ndarray, t: np.ndarray, runs: list[np.ndarray]) -> float | None:
    """Duration-weighted mean slope of |predicted - human| within a takeover run.

    **Why per-run and not over the concatenated takeover ticks.** Separate
    interventions are seconds or minutes apart; a line fitted across the joins
    measures the order the takeovers happened in, not anything about a
    takeover.

    **What it distinguishes that the static terms cannot.** Two flights can
    have the same MAE for opposite reasons. Negative slope: each intervention
    starts with a large mismatch that *collapses* as the operator resolves the
    situation - the policy re-agrees once the aircraft is back in a state it
    understands, i.e. a recoverable state error. Positive slope: the gap
    *widens* while the operator is correcting - the policy is committed to a
    plan that runs further from the operator's intent the longer it is held
    against, which is the failure a chunked executor can produce and a mean
    absolute error cannot see.

    **Normalised by the run's own mean error**, so the unit is %/s: "the gap
    closes at N% of its own size per second". The raw deg/s-per-second slope
    is partly the same quantity as the MAE - a policy with twice the amplitude
    has twice the slope for free (measured over 102 flights: raw slope vs MAE
    r = -0.35, normalised r = -0.02). The normalised term is nearly
    uncorrelated with every static term here, which is the point of adding it.
    """
    num = den = 0.0
    for r in runs:
        if len(r) < MIN_RUN_TICKS:
            continue
        tr = t[r]
        span = float(tr[-1] - tr[0])
        scale = float(err[r].mean())
        if span <= 0 or scale <= 0:
            continue
        slope = float(np.polyfit(tr - tr[0], err[r], 1)[0])
        num += (slope / scale) * span
        den += span
    return 100.0 * num / den if den > 0 else None


def takeover_disagreement(cmd: list[dict]) -> dict:
    """What the policy wanted vs what the operator injected, takeover ticks only.

    `cmd` is the armed command stream - `policy_full.jsonl` rows where present,
    which is why this survives compaction.
    """
    blank = {k: None for k in DISAGREE_KEYS}
    if not cmd:
        return blank

    ct = np.array([float(d.get("t_capture", 0.0)) for d in cmd])
    if len(ct) < 2:
        return blank
    step = np.diff(ct)
    med = float(np.median(step))
    dt = np.concatenate(([med], step))

    tko = np.array([bool(d.get("takeover", False)) for d in cmd])
    have = np.array([d.get("predicted_deg_s") is not None
                     and d.get("human_counts") is not None for d in cmd])
    ok = tko & have & (dt >= DT_RANGE[0]) & (dt <= DT_RANGE[1])
    idx = np.flatnonzero(ok)
    if len(idx) == 0:
        # Distinguish "this episode records no such fields" (nothing is
        # measurable, ever) from "the operator never intervened" (measurable,
        # zero sample) - the second is a real, reportable zero.
        return {**blank, "takeover_s": 0.0, "tko_n": 0} if have.any() else blank

    pred = np.array([[float(v) for v in cmd[i]["predicted_deg_s"][:2]] for i in idx])
    counts = np.array([[float(v) for v in cmd[i]["human_counts"][:2]] for i in idx])
    d_t = dt[idx]
    # THE unit conversion (docs/TAKEOVER_DATA.md): counts are raw evdev REL,
    # predictions are deg/s. Skipping it makes the operator look ~8x more
    # aggressive than the policy, which is an artifact, not a finding.
    human = counts * DEG_PER_COUNT / d_t[:, None]

    out: dict = {"takeover_s": float(d_t.sum()), "tko_n": int(len(idx))}
    runs = _runs(idx)
    for axis, name in ((0, "yaw"), (1, "pitch")):
        p, h = pred[:, axis], human[:, axis]

        gate = (np.abs(p) >= DISAGREE_DEADBAND) & (np.abs(h) >= DISAGREE_DEADBAND)
        n_gate = int(gate.sum())
        out[f"tko_sign_n_{name}"] = n_gate
        out[f"tko_sign_{name}_pct"] = (
            float((np.sign(p[gate]) != np.sign(h[gate])).mean() * 100)
            if n_gate else None)

        out[f"tko_mae_{name}"] = float(np.abs(p - h).mean())

        # Degrees, both sides. The human total is dt-free by construction
        # (counts * DEG_PER_COUNT), which is why it is the sturdiest column
        # here: no timing assumption enters it at all.
        h_deg = float((np.abs(counts[:, axis]) * DEG_PER_COUNT).sum())
        p_deg = float((np.abs(p) * d_t).sum())
        out[f"tko_human_deg_{name}"] = h_deg
        out[f"tko_ratio_{name}"] = p_deg / h_deg if h_deg > 0 else None

        err = np.abs(p - h)
        full = np.full(len(cmd), 0.0)
        full[idx] = err
        out[f"tko_div_{name}"] = _divergence(full, ct, runs)
    return out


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
    disagree = takeover_disagreement(cmd)
    return {
        **disagree,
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


#: Headers of the disagreement table, in `DISAGREE_KEYS` spirit but laid out
#: yaw-then-pitch per metric so the two axes sit side by side and are never
#: read as one number.
DISAGREE_COLUMNS: tuple[str, ...] = (
    "tko_s", "tko%", "sgnY%", "sgnP%", "maeY", "maeP",
    "humY", "humP", "p/hY", "p/hP", "divY", "divP",
)


def _f(v, spec: str, width: int) -> str:
    """Format a metric that may legitimately be `None` (never NaN)."""
    return f"{'-':>{width}s}" if v is None else format(v, spec)


def print_disagreement(results: list[dict], sort: str = "input") -> None:
    """The companion table. Separate from the main one on purpose: that one is
    already 12 columns, and these are conditional on a different population
    (takeover ticks) than every column beside them."""
    rows = [r for r in results if "error" not in r and r.get("tko_n")]
    if not rows:
        return
    if sort == "sign_yaw":
        # Thin samples sort last regardless of their value - a 2 s takeover can
        # print 0.0% and mean nothing.
        rows.sort(key=lambda r: (
            (r.get("takeover_s") or 0.0) < MIN_TAKEOVER_S,
            r["tko_sign_yaw_pct"] if r.get("tko_sign_yaw_pct") is not None else 1e9,
        ))

    print("\nTAKEOVER DISAGREEMENT - policy intent vs operator input, "
          "takeover ticks only")
    print("  (conditional on the operator having intervened, so it measures the "
          "MODEL, not the\n   operator's willingness to grab the stick - which "
          "is all takeover% measures.)")
    hdr = (f"{'episode':38s} " + " ".join(f"{c:>7s}" for c in DISAGREE_COLUMNS)
           + "  thin")
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        thin = (r.get("takeover_s") or 0.0) < MIN_TAKEOVER_S
        print(f"{r['episode']:38s} "
              f"{_f(r['takeover_s'], '7.1f', 7)} "
              f"{_f(r['takeover_pct'], '7.1f', 7)} "
              f"{_f(r['tko_sign_yaw_pct'], '7.1f', 7)} "
              f"{_f(r['tko_sign_pitch_pct'], '7.1f', 7)} "
              f"{_f(r['tko_mae_yaw'], '7.1f', 7)} "
              f"{_f(r['tko_mae_pitch'], '7.1f', 7)} "
              f"{_f(r['tko_human_deg_yaw'], '7.0f', 7)} "
              f"{_f(r['tko_human_deg_pitch'], '7.0f', 7)} "
              f"{_f(r['tko_ratio_yaw'], '7.2f', 7)} "
              f"{_f(r['tko_ratio_pitch'], '7.2f', 7)} "
              f"{_f(r['tko_div_yaw'], '7.1f', 7)} "
              f"{_f(r['tko_div_pitch'], '7.1f', 7)}  "
              f"{'THIN' if thin else ''}")
    print(f"  sgn = % of gated ticks where policy and operator wanted OPPOSITE "
          f"directions (deadband {DISAGREE_DEADBAND:.0f} deg/s = one evdev count "
          f"per tick).")
    print("  mae deg/s | hum = degrees the operator inserted | p/h = policy "
          "degrees over operator degrees (<1 = under-committing)")
    print("  div = %/s: within-takeover slope of |policy - operator| over its "
          "own mean. >0 the gap WIDENS while being corrected; <0 it closes.")
    print(f"  THIN = under {MIN_TAKEOVER_S:.0f} s of takeover; reported, not "
          f"rankable.")
    print("  Yaw and pitch are never pooled: yaw's deg/count is confirmed "
          "against telemetry (PROJECT.md §7 V7), pitch's is not.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--sort", choices=("input", "sign_yaw"), default="input",
                    help="order of the disagreement table (default: as given). "
                         "sign_yaw ranks by yaw sign disagreement, thin samples last.")
    args = ap.parse_args()

    results = []
    for name in args.episodes:
        ep = Path(name)
        if not ep.exists():
            ep = args.episodes_root / name
        results.append(score(ep))

    hdr = (f"{'episode':38s} {'race_s':>8s} {'tko%':>6s} "
           f"{'yawrev/s':>9s} {'|yaw|':>7s} {'commit':>7s} {'pitrev/s':>9s} {'slow%':>6s} {'medspd':>7s} "
           f"{'loss P/H':>9s} {'hz':>5s}")
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        if "error" in r:
            print(f"{r['episode']:38s} {r['error']}")
            continue
        # The marker rides on the value, not just under the table: a footnote
        # below a 12-column row is easy to read past, and race_s is the column
        # most likely to be quoted on its own afterwards.
        race_s = f"{r['race_time_s']:7.1f}{COMPACTED_MARK if r.get('compacted') else ' '}"
        print(f"{r['episode']:38s} {race_s:>8s} "
              f"{r['takeover_pct']:6.1f} {r['yaw_rev_s']:9.2f} "
              f"{r['yaw_abs']:7.2f} {r['commit']:7.1f} {r['pitch_rev_s']:9.2f} {r['slow_glide_pct']:6.1f} "
              f"{r['median_speed']:7.1f} {r['loss_policy']:4d}/{r['loss_human']:<4d} "
              f"{r['hz']:5.1f}")

    part = [r for r in results if r.get("compacted")]
    if part:
        cols = ", ".join(TELEMETRY_COLUMNS)
        print(f"\n  {COMPACTED_MARK} COMPACTED (command stream from "
              f"policy_full.jsonl; telemetry columns - {cols} - cover kept "
              f"frames ONLY).")
        print("    race_s is the WORST of them: it is the span of the kept "
              "ticks, not of the race")
        print("    (g3_pass_split_wild reads 34.6 s against a true 87.0 s). "
              "Do not quote it.")
        for r in part:
            print(f"    {r['episode']}")

    print_disagreement(results, sort=args.sort)

    print()
    for r in results:
        if "error" not in r and r["abilities"]:
            print(f"{r['episode']:38s} abilities: {r['abilities']}")


if __name__ == "__main__":
    main()
