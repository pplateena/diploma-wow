"""Ring-indexed evaluation of live policy flights against a hand-marked route.

A hand-marked route (`data/courses_routes/<course>/<mode>/<episode>.json`,
`mountnav.viewer.course_routes`) gives a course an ORDER: 2D world positions
of its rings, and the game_time at which the reference (human optimal) run
passed each one. With it, every tick of a flight can be assigned the ring it
was approaching, and every takeover the progress at which it happened. This
script measures that and the things it unlocks (`docs/METRICS.md` §12):

    1  ring being approached at every tick; ring at every takeover onset
    2  per-ring takeover rate, per flight and per model
    3  per ring: how many models needed help there (course vs model), and
       §7's `own%` computed with ring indices and with takeover_map's clusters
    4  split time per ring segment against the reference run, policy-held
       segments only
    5  2D distance from the reference trajectory per ring segment
    6  the 1-3 s before each takeover onset, and a coarse failure category
    7  commanded yaw sign after the current-ring detection drops out
    8  time from hand-back to the next takeover
    11 (--offline) per-ring holdout prediction error on the reference run
       against per-ring live takeovers - inference only, see offline_per_ring

    .venv/bin/python -u scripts/ring_eval.py \\
        --route data/courses_routes/wild_preserve_stalom/default/g6_wildStalom_default_opt1.json \\
        g6_wildStalom_default_eval1 ... g6_wildStalom_default_eval6 \\
        [--offline data/models/atlas/policies/g6_baseline.pt ...]

It MEASURES. It decides nothing about what the numbers mean.

## Method

**Joins.** Ticks are ordered and timed by `telem.game_time` (the frozen
anchor, `docs/RECORDER_FREEZE.md` §1). A policy sidecar row carries no
game_time, so it is bound to its tick by `t_capture == t_tick` - the one
capture timestamp both records were written with, in the same loop iteration
(`policy/live_chunked.py`). Never `seq`, never row position. The binding is
checked to be one-to-one and the script refuses a flight where it is not.
A sidecar `detection` (only on rows that adopted a new plan) is bound to the
FRAME it was computed on by its own `t_capture`, and forward-filled from there.

**Takeover.** Exactly `scripts/score_eval.py`'s definition and loading: its
`_load` picks `policy_full.jsonl` over `policy.jsonl` when present, and a
takeover tick is an ARMED row with `takeover == true` (LMB held - the first
definition in `docs/TAKEOVER_DATA.md`, not `action.state == TAKEOVER`). An
onset is a false->true transition, as in `scripts/takeover_map.py`. A
COMPACTED episode is refused: ring passage needs the whole trajectory and
compaction deletes the ticks between takeovers.

**Passage.** Ring positions are 2D, so a "pass" is a closest approach and is
never confirmed in 3D. Primary method, threshold-free: a monotone alignment
(dynamic programming) choosing one tick per ring, strictly increasing in ring
order, that minimises the summed 2D distance. Cross-check: a greedy
sequential detector with a capture radius R (the pass is the closest tick of
the first visit inside R). The agreement between the two, at every R in
`CAPTURE_RADII`, is printed per flight together with how many takeover onsets
would change ring under each. The reference run must pass all rings in order
at the route's own recorded game_times (the sanity gate) or nothing else runs.

**Orientation.** `facing` is compass degrees, clockwise (addon `strip.lua`).
The world-axis offset between `facing` and the direction of travel is FITTED
per flight from velocity and printed, not assumed. Relative bearing to a ring
is + when the ring is to the RIGHT. Commanded yaw + is a right turn: the
actuator writes +REL_X for +dyaw, and the script prints the correlation of
commanded yaw with facing rate as a check.

**Units.** Commanded / predicted yaw are deg/s. Nothing here uses
`human_counts`, so the DEG_PER_COUNT trap (`docs/TAKEOVER_DATA.md`) does not
arise.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent


def _sibling(name: str):
    """Import a sibling script as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location(f"_ring_eval_{name}", _HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


score_eval = _sibling("score_eval")
takeover_map = _sibling("takeover_map")

#: Greedy cross-check radii, yards.
CAPTURE_RADII = (10.0, 15.0, 20.0, 30.0, 40.0, 60.0)
#: A DP pass whose closest approach is farther than this is flagged.
FAR_PASS_YD = 25.0
#: Pre-onset windows, seconds.
PRE_NEAR_S, PRE_FAR_S = 1.0, 3.0
#: Facing-rate window, seconds.
FACING_RATE_S = 0.25
#: A "ring behind at onset" takeover is a close miss (behind-near) when the
#: flight had come within this many 2D yards of the ring; every dCA is printed
#: so any other threshold can be read off.
CLOSE_YD = 40.0
#: Glide-speed drop over the 3 s before onset that marks a speed-loss onset.
SPEED_LOSS = 25.0
#: The wrong-side test ignores rings within this many degrees of dead ahead.
BEARING_MIN_DEG = 15.0
#: Detection-loss window after the current ring drops out, and the minimum
#: durations (present before / absent after) for a "stable" loss event.
LOSS_WINDOW_S = 1.0
STABLE_S = 0.25
#: Commanded-yaw deadband, deg/s - score_eval's reversal deadband.
YAW_DB = score_eval.YAW_DEADBAND


# -- loading -------------------------------------------------------------------

def load_route(path: Path) -> dict:
    doc = json.loads(Path(path).read_text())
    rings = sorted(doc["rings"], key=lambda r: float(r["game_time"]))
    return {"doc": doc,
            "x": np.array([float(r["x"]) for r in rings]),
            "y": np.array([float(r["y"]) for r in rings]),
            "gt": np.array([float(r["game_time"]) for r in rings]),
            "episode": Path(doc["episode"]).name}


def load_flight(ep: Path) -> dict:
    """In-race ticks as arrays, sidecar joined by capture time."""
    ticks, _by_seq, rows, manifest, compacted, src = score_eval._load(ep)
    if compacted:
        raise SystemExit(f"{ep.name}: compacted - ring passage needs the full "
                         f"trajectory, which compaction deletes")
    tel = [t for t in ticks
           if t.get("telem") and t.get("seq", -1) != -1 and t["telem"].get("in_race")]
    tel.sort(key=lambda t: float(t["telem"]["game_time"]))
    gt = np.array([float(t["telem"]["game_time"]) for t in tel])
    if len(gt) < 2 or not np.all(np.diff(gt) > 0):
        raise SystemExit(f"{ep.name}: game_time not strictly increasing")
    by_t = {t["t_tick"]: i for i, t in enumerate(tel)}
    if len(by_t) != len(tel):
        raise SystemExit(f"{ep.name}: duplicate t_tick - capture-time join impossible")
    n = len(tel)
    f = {"name": ep.name, "manifest": manifest, "src": src,
         "model": manifest.get("policy") or (Path(manifest["policy_weights"]).stem
                                             if manifest.get("policy_weights") else "human"),
         "gt": gt,
         "rt": np.array([float(t["telem"]["race_time"]) for t in tel]),
         "x": np.array([float(t["telem"]["x"]) for t in tel]),
         "y": np.array([float(t["telem"]["y"]) for t in tel]),
         "facing": np.array([float(t["telem"]["facing"]) for t in tel]),
         "speed": np.array([float(t["telem"]["glide_speed"]) for t in tel]),
         "gliding": np.array([bool(t["telem"]["is_gliding"]) for t in tel]),
         "falling": np.array([bool(t["telem"]["is_falling"]) for t in tel]),
         "tko": np.zeros(n, bool), "armed": np.zeros(n, bool),
         "yaw": np.zeros(n), "has_row": np.zeros(n, bool)}
    cur_obs = np.full(n, -1, int)          # -1 = no detection on this frame
    nxt_obs = np.full(n, -1, int)
    u_obs = np.full(n, np.nan)
    unmatched = 0
    for r in rows:
        i = by_t.get(r.get("t_capture"))
        if i is None:
            unmatched += 1
            continue
        if f["has_row"][i]:
            raise SystemExit(f"{ep.name}: two sidecar rows bind to one tick")
        f["has_row"][i] = True
        armed = bool(r.get("armed", True))
        f["armed"][i] = armed
        f["tko"][i] = armed and bool(r.get("takeover", False))
        f["yaw"][i] = float((r.get("commanded_deg_s") or [0.0, 0.0])[0])
        det = r.get("detection")
        if det:
            j = by_t.get(det.get("t_capture"))
            if j is None:
                continue
            for c in det.get("classes", []):
                if c.get("cls") == "current":
                    cur_obs[j] = int(bool(c.get("present")))
                    if c.get("present") and c.get("uv"):
                        u_obs[j] = float(c["uv"][0])
                elif c.get("cls") == "next":
                    nxt_obs[j] = int(bool(c.get("present")))
    # rows whose tick is not an in-race tick (e.g. the post-finish tail): not bound
    f["rows_outside_race"] = unmatched
    f["is_policy"] = bool(rows)
    # forward-fill detection state from the frame it was computed on
    has_det = np.zeros(n, bool)
    cur = np.zeros(n, bool)
    nxt = np.zeros(n, bool)
    u = np.full(n, np.nan)
    lc = ln = -1
    lu = np.nan
    for i in range(n):
        if cur_obs[i] >= 0:
            lc = cur_obs[i]
            lu = u_obs[i]
        if nxt_obs[i] >= 0:
            ln = nxt_obs[i]
        has_det[i] = lc >= 0
        cur[i] = lc == 1
        nxt[i] = ln == 1
        u[i] = lu if lc == 1 else np.nan
    f.update(has_det=has_det, cur=cur, nxt=nxt, cur_u=u)
    # onsets / hand-backs over the armed command stream, in capture order
    f["onsets"] = [i for i in range(1, n) if f["tko"][i] and not f["tko"][i - 1]]
    f["handbacks"] = [i for i in range(1, n) if f["tko"][i - 1] and not f["tko"][i]]
    f["starts_in_takeover"] = bool(n and f["tko"][0])
    f["dt"] = np.concatenate(([np.median(np.diff(gt))], np.diff(gt)))
    _orient(f)
    return f


def _orient(f: dict) -> None:
    """Fit the facing offset from velocity, and facing rate (deg/s, + right)."""
    gt, x, y = f["gt"], f["x"], f["y"]
    n = len(gt)
    j = np.clip(np.searchsorted(gt, gt + 0.4), 0, n - 1)
    span = gt[j] - gt
    ok = span > 0.2
    vx = np.where(ok, (x[j] - x) / np.where(ok, span, 1), 0)
    vy = np.where(ok, (y[j] - y) / np.where(ok, span, 1), 0)
    ok &= np.hypot(vx, vy) > 15.0
    h = np.degrees(np.arctan2(vy, vx))
    d = np.radians(h - f["facing"])[ok]
    off = math.degrees(math.atan2(np.sin(d).mean(), np.cos(d).mean()))
    res = np.degrees(np.abs(np.angle(np.exp(1j * (d - math.radians(off))))))
    f["heading_offset"] = off              # compass = atan2 heading - offset
    f["heading_resid_med"] = float(np.median(res)) if len(res) else float("nan")
    fu = np.degrees(np.unwrap(np.radians(f["facing"])))
    k = np.clip(np.searchsorted(gt, gt - FACING_RATE_S), 0, n - 1)
    w = gt - gt[k]
    f["frate"] = np.where(w > 0, (fu - fu[k]) / np.where(w > 0, w, 1), 0.0)


def rel_bearing(f: dict, i, rx, ry):
    """Bearing of (rx, ry) relative to facing at tick(s) i, deg, + = right."""
    h = np.degrees(np.arctan2(ry - f["y"][i], rx - f["x"][i]))
    comp = h - f["heading_offset"]
    return (comp - f["facing"][i] + 180.0) % 360.0 - 180.0


# -- passage -------------------------------------------------------------------

def pass_dp(x, y, rx, ry) -> np.ndarray:
    """One tick per ring, strictly increasing, minimising summed 2D distance."""
    K, N = len(rx), len(x)
    D = np.hypot(x[None, :] - rx[:, None], y[None, :] - ry[:, None])
    back = np.zeros((K, N), int)
    cost = D[0].copy()
    for k in range(1, K):
        best = np.minimum.accumulate(cost)
        # running argmin of cost[0..i]
        arg = np.zeros(N, int)
        a = 0
        for i in range(N):
            if cost[i] < cost[a]:
                a = i
            arg[i] = a
        new = np.full(N, np.inf)
        new[1:] = D[k, 1:] + best[:-1]
        back[k, 1:] = arg[:-1]
        cost = new
    idx = np.zeros(K, int)
    idx[-1] = int(np.argmin(cost))
    for k in range(K - 1, 0, -1):
        idx[k - 1] = back[k, idx[k]]
    return idx


def pass_greedy(x, y, rx, ry, R: float) -> list[int]:
    """Sequential: closest tick of the first visit inside R of the target ring."""
    K = len(rx)
    out: list[int] = []
    k, best, inside = 0, None, False
    for i in range(len(x)):
        if k >= K:
            break
        d = math.hypot(x[i] - rx[k], y[i] - ry[k])
        if d <= R:
            inside = True
            if best is None or d < best[0]:
                best = (d, i)
        elif inside:
            out.append(best[1])
            k, best, inside = k + 1, None, False
    if inside and best is not None and k < K:
        out.append(best[1])
    return out


def approach_index(passes: np.ndarray, n: int) -> np.ndarray:
    """Ring being approached at each tick: #passes strictly before it
    (at the pass tick itself the ring is still the one being approached)."""
    return np.searchsorted(np.asarray(passes), np.arange(n), side="left")


# -- helpers -------------------------------------------------------------------

def _win(f, i0, a, b):
    """Tick indices with game_time in [gt[i0]-b, gt[i0]-a)."""
    g = f["gt"][i0]
    lo = np.searchsorted(f["gt"], g - b, side="left")
    hi = np.searchsorted(f["gt"], g - a, side="left")
    return np.arange(lo, hi)


def _fmt(v, spec="6.1f", w=6):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return f"{'-':>{w}s}"
    return format(v, spec)


def _hdr(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


# -- the measures ----------------------------------------------------------------

def gate(ref: dict, route: dict) -> bool:
    _hdr("SANITY GATE - reference run must pass every ring in order at the "
         "route's game_times")
    K = len(route["x"])
    p = pass_dp(ref["x"], ref["y"], route["x"], route["y"])
    got = ref["gt"][p]
    dist = np.hypot(ref["x"][p] - route["x"], ref["y"][p] - route["y"])
    ok_dp = bool(np.all(np.diff(p) > 0) and np.allclose(got, route["gt"], atol=1e-6))
    print(f"route: {K} rings, marked on {route['episode']}; reference: {ref['name']}")
    print(f"DP:     {K}/{K} assigned, in order={bool(np.all(np.diff(p) > 0))}, "
          f"game_time exact={np.allclose(got, route['gt'], atol=1e-6)}, "
          f"max |dt|={np.abs(got - route['gt']).max():.3f} s, "
          f"max dist={dist.max():.2f} yd")
    ok_all = ok_dp
    for R in CAPTURE_RADII:
        g = pass_greedy(ref["x"], ref["y"], route["x"], route["y"], R)
        exact = len(g) == K and np.allclose(ref["gt"][g], route["gt"], atol=1e-6)
        print(f"greedy R={R:4.0f}: {len(g):2d}/{K} passed, game_time exact={exact}")
    print(f"GATE {'PASS' if ok_all else 'FAIL'} (on the DP method)")
    return ok_all


def passage(flights, route):
    _hdr("PASSAGE - DP (primary) vs greedy capture radius (cross-check)")
    K = len(route["x"])
    print(f"{'flight':32s}{'model':17s}{'rings':>6s}{'medD':>6s}{'maxD':>6s}"
          f"{'>' + str(int(FAR_PASS_YD)) + 'yd':>7s}  greedy R: rings passed / rings with |dt|>0.25s vs DP / onsets moved")
    for f in flights:
        p = f["pass"]
        d = f["pass_dist"]
        cells = []
        for R in CAPTURE_RADII:
            g = pass_greedy(f["x"], f["y"], route["x"], route["y"], R)
            m = min(len(g), K)
            diff = int(np.sum(np.abs(f["gt"][np.array(g[:m], int)] - f["gt"][p[:m]]) > 0.25)) if m else 0
            if len(g) == K:
                ai = approach_index(np.array(g), len(f["gt"]))
                moved = sum(1 for o in f["onsets"] if ai[o] != f["ai"][o])
                mv = f"{moved}"
            else:
                mv = "n/a"
            cells.append(f"{R:.0f}:{len(g)}/{diff}/{mv}")
        far = [k for k in range(K) if d[k] > FAR_PASS_YD]
        print(f"{f['name']:32s}{f['model']:17s}{K:6d}{np.median(d):6.1f}{d.max():6.1f}"
              f"{len(far):7d}  " + "  ".join(cells))
        if far:
            print(f"{'':32s}far rings: " + ", ".join(f"r{k}={d[k]:.0f}yd" for k in far))
    print("\nPer-ring closest-approach distance (DP), yards:")
    print(f"{'ring':>5s} " + " ".join(f"{f['name'][-5:]:>6s}" for f in flights))
    for k in range(K):
        print(f"{k:5d} " + " ".join(f"{f['pass_dist'][k]:6.1f}" for f in flights))


def orientation_checks(flights):
    _hdr("ORIENTATION CHECKS")
    print(f"{'flight':32s}{'offset':>8s}{'resid':>7s}{'r(yaw,frate)':>14s}"
          f"{'sign(u)=sign(brg)':>19s}{'n':>6s}")
    for f in flights:
        pol = f["has_row"] & ~f["tko"]
        k = np.ones(11) / 11
        ys = np.convolve(f["yaw"], k, "same")
        fr = np.convolve(f["frate"], k, "same")
        r = np.corrcoef(ys[pol], fr[pol])[0, 1] if pol.sum() > 10 else float("nan")
        # does the detector's current-ring screen side agree with the true bearing
        # of the ring the flight is approaching? (policy-held, ring ahead-ish)
        K = len(f["rx"])
        ai = np.minimum(f["ai"], K - 1)
        brg = rel_bearing(f, np.arange(len(f["gt"])), f["rx"][ai], f["ry"][ai])
        m = pol & f["cur"] & np.isfinite(f["cur_u"]) & (np.abs(brg) > BEARING_MIN_DEG) \
            & (np.abs(brg) < 60) & (f["ai"] < K)
        agree = float(np.mean(np.sign(f["cur_u"][m]) == np.sign(brg[m]))) if m.any() else float("nan")
        print(f"{f['name']:32s}{f['heading_offset']:8.1f}{f['heading_resid_med']:7.1f}"
              f"{_fmt(r, '14.2f', 14)}{_fmt(agree * 100, '18.1f', 18)}%{int(m.sum()):6d}")
    print("offset: compass = atan2(dy,dx) - offset (deg), fitted; resid = median |residual| deg.")
    print("r(yaw,frate) > 0 means + commanded yaw turns facing clockwise = RIGHT.")
    print(f"sign(u)=sign(brg): policy-held ticks, current ring detected, true target ring "
          f"{BEARING_MIN_DEG:.0f}-60 deg off-axis: % where the detected ring's screen side "
          f"matches the target ring's true side.")


def progress(flights, K):
    _hdr("1  RING AT EVERY TAKEOVER ONSET (ring = the one being approached)")
    print(f"{'flight':32s}{'model':17s}{'onsets':>7s}{'tko%':>6s}  ring index at each onset")
    for f in flights:
        rings = [int(f["ai"][o]) for o in f["onsets"]]
        tkp = 100 * f["tko"][f["has_row"] & f["armed"]].mean()
        print(f"{f['name']:32s}{f['model']:17s}{len(rings):7d}{tkp:6.1f}  "
              + " ".join(str(r) for r in rings))
        if f["starts_in_takeover"]:
            print(f"{'':32s}(starts in takeover - first run has no onset)")
    print(f"tko% = score_eval takeover_pct restricted to in-race ticks. ring {K} = after the last ring.")


def per_ring(flights, K):
    _hdr("2  PER-RING TAKEOVERS (onsets per flight; takeover seconds / segment seconds per model)")
    models = sorted({f["model"] for f in flights})
    cols = [f["name"][-5:] for f in flights]
    print(f"{'ring':>5s} " + " ".join(f"{c:>5s}" for c in cols) + f"{'all':>5s}{'fl>0':>5s}  "
          + " ".join(f"{m[:15]:>15s}" for m in models) + f"{'ref_s':>7s}{'gap':>5s}{'turn':>6s}")
    rows = []
    for k in range(K + 1):
        cnt = [sum(1 for o in f["onsets"] if f["ai"][o] == k) for f in flights]
        share = []
        for m in models:
            ts = ss = 0.0
            for f in flights:
                if f["model"] != m:
                    continue
                seg = f["ai"] == k
                ts += float(f["dt"][seg & f["tko"]].sum())
                ss += float(f["dt"][seg].sum())
            share.append(f"{(100 * ts / ss if ss else 0):5.0f}% {ss:6.1f}s" if ss else f"{'-':>15s}")
        rows.append(cnt)
        print(f"{k:5d} " + " ".join(f"{c:5d}" for c in cnt) + f"{sum(cnt):5d}{sum(c > 0 for c in cnt):5d}  "
              + " ".join(f"{s:>15s}" for s in share) + f"{_fmt(REF_SEG.get(k), '7.2f', 7)}"
              + f"{_fmt(ROUTE_GAP.get(k), '5.0f', 5)}{_fmt(ROUTE_TURN.get(k), '+6.0f', 6)}")
    tot = np.array(rows).sum(0)
    print(f"{'sum':>5s} " + " ".join(f"{c:5d}" for c in tot) + f"{int(tot.sum()):5d}")
    print(f"per-model cell: takeover share of the segment's time (both flights pooled), "
          f"and the pooled segment time. ring {K} = after the last ring. ref_s = reference split.")
    print("gap = 2D yd from ring k-1 to ring k; turn = heading change the marked route makes at "
          "ring k-1 (between k-2->k-1 and k-1->k), deg, + right. Route geometry, 2D only.")


def course_vs_model(flights, K, bandwidth):
    _hdr("3  COURSE vs MODEL - per ring and per takeover_map cluster")
    models = sorted({f["model"] for f in flights})
    hit = {k: {m for f in flights for o in f["onsets"] if f["ai"][o] == k for m in [f["model"]]}
           for k in range(K + 1)}
    dist = Counter(len(hit[k]) for k in range(K + 1))
    print("rings by number of models with >=1 onset there (ring segments 0..%d):" % K)
    for c in sorted(dist, reverse=True):
        ks = [k for k in range(K + 1) if len(hit[k]) == c]
        if c in (1, 2):
            txt = ", ".join(f"{k}({'+'.join(sorted(m.replace('g6_', '') for m in hit[k]))})" for k in ks)
        else:
            txt = ", ".join(str(k) for k in ks)
        print(f"  {c} model(s): {dist[c]:2d} rings  {txt}")
    print(f"\n{'model':18s}{'onsets':>7s}{'own(ring)':>10s}{'own%ring':>9s}"
          f"{'own(clu)':>9s}{'own%clu':>8s}")
    # takeover_map clustering, reused, on the capture-time-joined onsets
    pts, owner, ring_of = [], [], []
    for f in flights:
        for o in f["onsets"]:
            pts.append((f["x"][o], f["y"][o]))
            owner.append(f["model"])
            ring_of.append(int(f["ai"][o]))
    pts = np.array(pts, float).reshape(-1, 2)
    labels = takeover_map._cluster(takeover_map._mean_shift(pts, bandwidth), bandwidth / 4.0) \
        if len(pts) else []
    cl_models = defaultdict(set)
    for lab, m in zip(labels, owner):
        cl_models[lab].add(m)
    for m in models:
        idx = [i for i, w in enumerate(owner) if w == m]
        own_r = sum(1 for i in idx if hit[ring_of[i]] == {m})
        own_c = sum(1 for i in idx if cl_models[labels[i]] == {m})
        n = len(idx)
        print(f"{m:18s}{n:7d}{own_r:10d}{(100 * own_r / n if n else 0):8.0f}%"
              f"{own_c:9d}{(100 * own_c / n if n else 0):7.0f}%")
    print(f"own%ring: share of the model's onsets in ring segments no other model had an onset in.")
    print(f"own%clu: same with takeover_map's mean-shift clusters (bandwidth {bandwidth:.0f} yd) on the same onsets.")
    print(f"\ncluster -> ring segments of its onsets (mean-shift {bandwidth:.0f} yd, "
          f"{len(set(labels))} clusters, {len(pts)} onsets):")
    print(f"  {'clu':>4s}{'n':>4s}{'models':>7s}  {'centre':>16s}  rings (count)")
    order = sorted(set(labels), key=lambda l: -sum(1 for v in labels if v == l))
    for lab in order:
        idx = [i for i, v in enumerate(labels) if v == lab]
        c = pts[idx].mean(0)
        rc = Counter(ring_of[i] for i in idx)
        print(f"  {lab:4d}{len(idx):4d}{len(cl_models[lab]):7d}  ({c[0]:6.0f},{c[1]:6.0f})  "
              + ", ".join(f"r{r}x{n}" for r, n in sorted(rc.items())))


REF_SEG: dict[int, float] = {}
ROUTE_GAP: dict[int, float] = {}
ROUTE_TURN: dict[int, float] = {}


def _route_geometry(route: dict) -> None:
    """Spacing to each ring and the route's turn at the ring before it.
    atan2 heading and compass facing rotate the same way here (fitted in
    `_orient`, sign +1), so a positive atan2 change is a clockwise = right turn."""
    x, y = route["x"], route["y"]
    h = np.degrees(np.arctan2(np.diff(y), np.diff(x)))    # heading of k-1 -> k, index k-1
    for k in range(1, len(x)):
        ROUTE_GAP[k] = float(math.hypot(x[k] - x[k - 1], y[k] - y[k - 1]))
        if k >= 2:
            ROUTE_TURN[k] = float((h[k - 1] - h[k - 2] + 180.0) % 360.0 - 180.0)


def splits(flights, ref, K):
    _hdr("4  SPLIT TIMES vs REFERENCE - segments with NO takeover tick in them")
    print("segment k = pass of ring k-1 -> pass of ring k (k=0: race clock at ring 0).")
    models = sorted({f["model"] for f in flights})
    print(f"{'ring':>5s}{'ref_s':>7s}  " + " ".join(f"{m[:16]:>22s}" for m in models))
    per_model = defaultdict(list)       # (k, flight_s, ref_s)
    clean = defaultdict(list)           # same, previous segment also takeover-free
    for k in range(K):
        cells = []
        for m in models:
            ds = []
            for f in flights:
                if f["model"] != m:
                    continue
                seg = f["ai"] == k
                if f["tko"][seg].any():
                    continue
                s = f["seg_s"][k]
                ds.append(s - REF_SEG[k])
                per_model[m].append((k, s, REF_SEG[k]))
                if k and not f["tko"][f["ai"] == k - 1].any():
                    clean[m].append((k, s, REF_SEG[k]))
            cells.append(f"{len(ds)}fl " + (" ".join(f"{d:+5.2f}" for d in ds) if ds else "-"))
        print(f"{k:5d}{REF_SEG[k]:7.2f}  " + " ".join(f"{c:>22s}" for c in cells))
    for title, src in (("held segments (k>=0)", per_model),
                       ("clean entry: held AND previous segment held (k>=1)", clean)):
        print(f"\n[{title}]")
        print(f"{'model':18s}{'n seg':>6s}{'sum fl s':>9s}{'sum ref s':>10s}{'ratio':>7s}"
              f"{'med dt':>8s}{'med %':>7s}{'n slower':>9s}")
        for m in models:
            v = src[m]
            if not v:
                print(f"{m:18s}{0:6d}")
                continue
            fl = np.array([a for _, a, _ in v])
            rf = np.array([b for _, _, b in v])
            print(f"{m:18s}{len(v):6d}{fl.sum():9.2f}{rf.sum():10.2f}{fl.sum() / rf.sum():7.3f}"
                  f"{np.median(fl - rf):+8.2f}{np.median(100 * (fl - rf) / rf):+7.1f}"
                  f"{int((fl > rf).sum()):9d}")
    print("ratio = summed flight split / summed reference split over the same segments.")
    print("Segment 0 uses race_time at ring 0 (recording starts on arm, so game_time "
          "has no common origin there).")


def _poly_dist(px, py, qx, qy):
    """Distance from each point (px,py) to the polyline (qx,qy)."""
    ax, ay = qx[:-1], qy[:-1]
    bx, by = qx[1:], qy[1:]
    vx, vy = bx - ax, by - ay
    L2 = np.maximum(vx * vx + vy * vy, 1e-9)
    t = ((px[:, None] - ax[None]) * vx[None] + (py[:, None] - ay[None]) * vy[None]) / L2[None]
    t = np.clip(t, 0, 1)
    cx = ax[None] + t * vx[None]
    cy = ay[None] + t * vy[None]
    return np.sqrt(((px[:, None] - cx) ** 2 + (py[:, None] - cy) ** 2).min(1))


def line_distance(flights, ref, K):
    _hdr("5  2D DISTANCE FROM THE REFERENCE LINE per segment (yd)")
    print("each tick of flight segment k vs the reference polyline of segment k "
          "(ref pass k-1 .. ref pass k, inclusive).")
    models = sorted({f["model"] for f in flights})
    rp = ref["pass"]
    agg = defaultdict(lambda: {"held": [], "tko": [], "held_max": [], "tko_max": []})
    print(f"{'ring':>5s} " + " ".join(f"{f['name'][-5:]:>11s}" for f in flights))
    for k in range(K):
        lo = rp[k - 1] if k else 0
        qx, qy = ref["x"][lo:rp[k] + 1], ref["y"][lo:rp[k] + 1]
        if len(qx) < 2:
            continue
        cells = []
        for f in flights:
            seg = np.flatnonzero(f["ai"] == k)
            if not len(seg):
                cells.append(f"{'-':>11s}")
                continue
            d = _poly_dist(f["x"][seg], f["y"][seg], qx, qy)
            held = not f["tko"][seg].any()
            key = "held" if held else "tko"
            agg[f["model"]][key].append(float(d.mean()))
            agg[f["model"]][key + "_max"].append(float(d.max()))
            cells.append(f"{d.mean():5.1f}/{d.max():4.0f}{'' if held else 'T'}")
        print(f"{k:5d} " + " ".join(f"{c:>11s}" for c in cells))
    print("cell = mean/max yd; T = the segment contains takeover ticks.")
    print(f"\n{'model':18s}{'held n':>7s}{'med mean':>9s}{'med max':>8s}"
          f"{'tko n':>7s}{'med mean':>9s}{'med max':>8s}")
    for m in models:
        a = agg[m]
        print(f"{m:18s}{len(a['held']):7d}{_fmt(np.median(a['held']) if a['held'] else None, '9.1f', 9)}"
              f"{_fmt(np.median(a['held_max']) if a['held_max'] else None, '8.1f', 8)}"
              f"{len(a['tko']):7d}{_fmt(np.median(a['tko']) if a['tko'] else None, '9.1f', 9)}"
              f"{_fmt(np.median(a['tko_max']) if a['tko_max'] else None, '8.1f', 8)}")
    print("med mean / med max = median over segments of the per-segment mean / max distance.")


def pre_onset(flights, K):
    _hdr(f"6  THE {PRE_NEAR_S:.0f}-{PRE_FAR_S:.0f} s BEFORE EACH TAKEOVER ONSET")
    print(f"{'flight':>6s}{'ring':>5s}{'rt':>6s}{'dOn':>5s}{'dCA':>5s}{'tCA':>5s}{'curCA':>6s}"
          f"{'brg':>5s}{'cur1':>5s}{'cur13':>6s}{'nxt1':>5s}{'both1':>6s}{'spd':>5s}{'dspd':>5s}"
          f"{'frt1':>5s}{'yaw1':>5s}{'wrong':>6s}{'hb':>5s}  category")
    cats = defaultdict(Counter)
    n_all = Counter()
    dca_by = defaultdict(list)
    for f in flights:
        hbs = np.array(f["handbacks"], int)
        for o in f["onsets"]:
            k = int(f["ai"][o])
            if k >= K:
                continue
            rx, ry = f["rx"][k], f["ry"][k]
            w1 = _win(f, o, 0, PRE_NEAR_S)
            w13 = _win(f, o, PRE_NEAR_S, PRE_FAR_S)
            d = np.hypot(f["x"] - rx, f["y"] - ry)
            dOn = float(d[o])
            # closest approach to the target ring within its own segment, up to onset
            s0 = int(f["pass"][k - 1]) + 1 if k else 0
            ca = s0 + int(np.argmin(d[s0:o + 1]))
            dCA, tCA = float(d[ca]), float(f["gt"][o] - f["gt"][ca])
            brg = float(rel_bearing(f, o, rx, ry))
            dm = lambda a, w: float(a[w][f["has_det"][w]].mean()) if f["has_det"][w].any() else float("nan")
            curCA = dm(f["cur"], _win(f, ca, -1e-9, PRE_NEAR_S))
            cur1, cur13, nxt1 = dm(f["cur"], w1), dm(f["cur"], w13), dm(f["nxt"], w1)
            both1 = dm(f["cur"] & f["nxt"], w1)
            spd = float(f["speed"][o])
            w3 = _win(f, o, 0, PRE_FAR_S)
            dspd = float(f["speed"][w3].max() - spd) if len(w3) else 0.0
            frt1 = float(f["frate"][w1].mean()) if len(w1) else float("nan")
            pw = w1[~f["tko"][w1]]
            yaw1 = float(f["yaw"][pw].mean()) if len(pw) else float("nan")
            glide_loss = bool((~f["gliding"][w1]).any() or f["falling"][w1].any())
            # wrong side: detected ring's screen side vs true bearing of target
            b1 = rel_bearing(f, w1, rx, ry)
            m = f["cur"][w1] & np.isfinite(f["cur_u"][w1]) & (np.abs(b1) > BEARING_MIN_DEG)
            wrong = float(np.mean(np.sign(f["cur_u"][w1][m]) != np.sign(b1[m]))) if m.sum() >= 5 else float("nan")
            prev = hbs[hbs < o]
            hb = float(f["gt"][o] - f["gt"][prev[-1]]) if len(prev) else float("nan")
            if glide_loss:
                cat = "glide-loss"
            elif dspd >= SPEED_LOSS:
                cat = "speed-loss"
            elif abs(brg) > 90:
                cat = "behind-near" if dCA < CLOSE_YD else "behind-far"
                dca_by[(f["model"], "seen" if np.isfinite(curCA) and curCA >= 0.5
                        else "unseen")].append(dCA)
            elif np.isfinite(cur1) and cur1 < 0.5:
                cat = "ahead-undetected"
            elif np.isfinite(wrong) and wrong >= 0.5:
                cat = "wrong-side"
            else:
                cat = "unclassified"
            cats[f["model"]][cat] += 1
            n_all[f["model"]] += 1
            print(f"{f['name'][-5:]:>6s}{k:5d}{f['rt'][o]:6.1f}{dOn:5.0f}{dCA:5.0f}{tCA:5.1f}"
                  f"{_fmt(curCA, '6.2f', 6)}{brg:5.0f}"
                  f"{_fmt(cur1, '5.2f', 5)}{_fmt(cur13, '6.2f', 6)}{_fmt(nxt1, '5.2f', 5)}"
                  f"{_fmt(both1, '6.2f', 6)}{spd:5.0f}{dspd:5.0f}{_fmt(frt1, '5.0f', 5)}"
                  f"{_fmt(yaw1, '5.0f', 5)}{_fmt(wrong, '6.2f', 6)}{_fmt(hb, '5.1f', 5)}  {cat}")
    print(f"\nring = target ring at onset; rt = race clock s; dOn = 2D yd to the target ring at "
          f"onset; dCA/tCA = closest 2D approach to it within its segment before onset, yd, and "
          f"how many s before onset; curCA = share of the {PRE_NEAR_S:.0f} s up to that closest "
          f"approach with the current ring detected; brg = target bearing at onset, deg, + right;")
    print(f"cur1/nxt1/both1 = share of the last {PRE_NEAR_S:.0f} s with the current / next / both "
          f"rings detected; cur13 = current, {PRE_NEAR_S:.0f}-{PRE_FAR_S:.0f} s before;")
    print(f"spd = glide speed at onset, dspd = max over {PRE_FAR_S:.0f} s minus onset; frt1 = mean "
          f"facing rate deg/s (+ right) and yaw1 = mean commanded yaw deg/s (policy ticks), last "
          f"{PRE_NEAR_S:.0f} s;")
    print(f"wrong = share of last-{PRE_NEAR_S:.0f}-s ticks (current detected, target >"
          f"{BEARING_MIN_DEG:.0f} deg off-axis, >=5 ticks) where the detected ring's screen side is "
          f"opposite the target's true side; hb = s since the previous hand-back.")
    print("\nCATEGORY - assigned by the FIRST rule that holds, in this order:")
    print(f"  glide-loss       : is_gliding false or is_falling true on any tick of the last {PRE_NEAR_S:.0f} s")
    print(f"  speed-loss       : glide speed fell >= {SPEED_LOSS:.0f} (dspd) within the last "
          f"{PRE_FAR_S:.0f} s - a possible impact; not confirmable without altitude")
    print(f"  behind-near      : target ring behind at onset (|brg|>90), i.e. flown past without a "
          f"pass, after coming within {CLOSE_YD:.0f} yd (2D) of it - a close miss")
    print(f"  behind-far       : target ring behind at onset, never within {CLOSE_YD:.0f} yd of it")
    print(f"  ahead-undetected : target ring ahead, current ring detected on <50% of the last {PRE_NEAR_S:.0f} s")
    print(f"  wrong-side       : current ring detected but on the opposite screen side from the target "
          f"ring on >=50% of qualifying ticks")
    print(f"  unclassified     : none of the above (ring ahead, detected, on the correct side)")
    allc = [c for c in ("glide-loss", "speed-loss", "behind-near", "behind-far",
                        "ahead-undetected", "wrong-side", "unclassified")
            if any(cats[m][c] for m in cats)]
    print(f"\n{'model':18s}{'onsets':>7s}  " + " ".join(f"{c:>16s}" for c in allc))
    for m in sorted(cats):
        print(f"{m:18s}{n_all[m]:7d}  " + " ".join(f"{cats[m][c]:16d}" for c in allc))
    tot = Counter()
    for m in cats:
        tot.update(cats[m])
    print(f"{'all':18s}{sum(n_all.values()):7d}  " + " ".join(f"{tot[c]:16d}" for c in allc))
    print(f"\n'behind' onsets split by curCA (current ring detected >=50% in the "
          f"{PRE_NEAR_S:.0f} s up to closest approach), with their dCA in yd.")
    print("  CAVEAT: when the closest approach is at the previous ring's pass, 'current' may "
          "still be that ring.")
    for (m, c), v in sorted(dca_by.items()):
        v = np.array(v)
        print(f"  {m:18s}{c:7s} n={len(v):2d}  median dCA {np.median(v):5.0f}  values: "
              + " ".join(f"{x:.0f}" for x in sorted(v)))


def loss_yaw(flights, K, window: float = LOSS_WINDOW_S):
    _hdr("7  COMMANDED YAW AFTER THE CURRENT-RING DETECTION DROPS OUT (policy-held)")
    print(f"event = current ring present -> absent on a policy-held tick; window = up to "
          f"{window:.1f} s, cut at re-detection or takeover.")
    print(f"'stable' = present >= {STABLE_S:.2f} s before AND absent >= {STABLE_S:.2f} s after "
          f"(drops one-frame flicker). yaw deadband {YAW_DB:.1f} deg/s; + = right.")
    models = sorted({f["model"] for f in flights})
    res = {m: {"all": [], "stable": []} for m in models}
    base = {}
    for m in models:
        yw = np.concatenate([f["yaw"][f["has_row"] & ~f["tko"] & f["has_det"]]
                             for f in flights if f["model"] == m])
        live = yw[np.abs(yw) >= YAW_DB]
        base[m] = (float((live > 0).mean()) if len(live) else float("nan"), len(yw))
    for f in flights:
        n = len(f["gt"])
        pol = f["has_row"] & ~f["tko"]
        on = f["cur"]
        for i in range(1, n):
            if not (pol[i] and f["has_det"][i - 1] and on[i - 1] and not on[i]):
                continue
            g0 = f["gt"][i]
            # how long present before / absent after
            j = i - 1
            while j > 0 and on[j - 1]:
                j -= 1
            before = g0 - f["gt"][j]
            e = i
            while e + 1 < n and not on[e + 1]:
                e += 1
            after = (f["gt"][e + 1] if e + 1 < n else f["gt"][e]) - g0
            w = [i]
            q = i + 1
            while q < n and f["gt"][q] - g0 < window and not on[q] and pol[q]:
                w.append(q)
                q += 1
            w = np.array(w)
            yaw = f["yaw"][w]
            integ = float((yaw * f["dt"][w]).sum())
            mean = float(yaw.mean())
            side = 1 if mean >= YAW_DB else (-1 if mean <= -YAW_DB else 0)
            k = min(int(f["ai"][i]), K - 1)
            brg = float(rel_bearing(f, i, f["rx"][k], f["ry"][k]))
            lu = f["cur_u"][i - 1]
            ev = {"side": side, "mean": mean, "integ": integ, "dur": float(f["gt"][w[-1]] - g0 + f["dt"][w[-1]]),
                  "right_ticks": int((yaw >= YAW_DB).sum()), "left_ticks": int((yaw <= -YAW_DB).sum()),
                  "brg": brg, "exit": float(np.sign(lu)) if np.isfinite(lu) else 0.0,
                  "flight": f["name"]}
            res[f["model"]]["all"].append(ev)
            if before >= STABLE_S and after >= STABLE_S:
                res[f["model"]]["stable"].append(ev)
    for kind in ("all", "stable"):
        print(f"\n[{kind} events]")
        print(f"{'model':18s}{'n ev':>5s}{'right':>6s}{'left':>5s}{'strt':>5s}{'R%ev':>6s}"
              f"{'R%tick':>7s}{'mean yaw':>9s}{'=ring side':>11s}{'=exit side':>11s}{'base R%':>8s}"
              f"   per flight n (R/L)")
        for m in models:
            ev = res[m][kind]
            if not ev:
                print(f"{m:18s}{0:5d}")
                continue
            r = sum(e["side"] > 0 for e in ev)
            l = sum(e["side"] < 0 for e in ev)
            s = len(ev) - r - l
            rt = sum(e["right_ticks"] for e in ev)
            lt = sum(e["left_ticks"] for e in ev)
            turned = [e for e in ev if e["side"] != 0]
            match_ring = np.mean([np.sign(e["brg"]) == e["side"] for e in turned]) if turned else float("nan")
            ex = [e for e in turned if e["exit"] != 0]
            match_exit = np.mean([e["exit"] == e["side"] for e in ex]) if ex else float("nan")
            pf = Counter()
            for e in ev:
                pf[(e["flight"][-5:], e["side"])] += 1
            fls = sorted({e["flight"][-5:] for e in ev})
            pfs = " ".join(f"{fl}:{sum(pf[(fl, x)] for x in (-1, 0, 1))}({pf[(fl, 1)]}/{pf[(fl, -1)]})" for fl in fls)
            print(f"{m:18s}{len(ev):5d}{r:6d}{l:5d}{s:5d}{100 * r / max(r + l, 1):6.0f}"
                  f"{100 * rt / max(rt + lt, 1):7.0f}{np.mean([e['mean'] for e in ev]):+9.1f}"
                  f"{_fmt(100 * match_ring, '10.0f', 10)}%{_fmt(100 * match_exit, '10.0f', 10)}%"
                  f"{100 * base[m][0]:8.0f}   {pfs}")
    print("\nright/left/strt = events whose window-mean commanded yaw is >+db / <-db / inside.")
    print("R%ev = right share of turning events; R%tick = right share of window ticks beyond the deadband.")
    print("=ring side: % of turning events turning toward the target ring's true 2D side at loss.")
    print("=exit side: % turning toward the screen side where the ring was last detected.")
    print("base R% = right share of ALL policy-held, beyond-deadband ticks of that model (the prior).")


def after_handback(flights, K):
    _hdr("8  HAND-BACK -> NEXT TAKEOVER")
    models = sorted({f["model"] for f in flights})
    print(f"{'model':18s}{'hb':>4s}{'nxt':>5s}{'med s':>7s}{'<1s':>5s}{'<2s':>5s}{'<5s':>5s}"
          f"{'same ring':>10s}{'<2s+same':>9s}   gaps (s) [rings passed between]")
    for m in models:
        gaps, same, quick, n_hb = [], 0, 0, 0
        txt = []
        for f in flights:
            if f["model"] != m:
                continue
            ons = np.array(f["onsets"], int)
            for h in f["handbacks"]:
                n_hb += 1
                nx = ons[ons > h]
                if not len(nx):
                    continue
                o = nx[0]
                g = float(f["gt"][o] - f["gt"][h])
                gaps.append(g)
                dr = int(f["ai"][o] - f["ai"][h])
                same += dr == 0
                quick += dr == 0 and g < 2
                txt.append(f"{g:.1f}[{dr}]")
        g = np.array(gaps)
        nn = len(g)
        print(f"{m:18s}{n_hb:4d}{nn:5d}{_fmt(np.median(g) if nn else None, '7.1f', 7)}"
              f"{int((g < 1).sum()) if nn else 0:5d}{int((g < 2).sum()) if nn else 0:5d}"
              f"{int((g < 5).sum()) if nn else 0:5d}{same:10d}{quick:9d}   "
              + " ".join(sorted(txt, key=lambda s: float(s.split('[')[0]))))
    print("hb = hand-backs; nxt = hand-backs followed by another onset before the race ended;")
    print("same ring = the next onset happened while approaching the same ring (no ring passed in between).")


def _rank(a: np.ndarray) -> np.ndarray:
    """Average ranks (ties share their mean rank)."""
    order = np.argsort(a, kind="mergesort")
    r = np.empty(len(a))
    r[order] = np.arange(len(a), dtype=float)
    for v in np.unique(a):
        m = a == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def _spearman(a, b, n_perm: int = 20000, seed: int = 0):
    """Spearman rho and a two-sided permutation p (numpy only; no scipy here)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    ra, rb = _rank(a), _rank(b)
    if ra.std() == 0 or rb.std() == 0:
        return float("nan"), float("nan")
    rho = float(np.corrcoef(ra, rb)[0, 1])
    rng = np.random.default_rng(seed)
    null = np.array([np.corrcoef(ra, rng.permutation(rb))[0, 1] for _ in range(n_perm)])
    return rho, float((np.abs(null) >= abs(rho) - 1e-12).mean())


def offline_per_ring(ckpts: list[Path], ref_dir: Path, route: dict, flights, K: int) -> None:
    """Idea 11: per-ring holdout prediction error on the reference run vs per-ring
    live takeovers. INFERENCE ONLY - nothing is trained.

    The reference run must be in each checkpoint's `holdout_episodes`, else the
    error is on training data and the script refuses. Samples are rebuilt with
    the checkpoint's own horizon/stride/target_shift/max_gap_s through the
    trainer's `extract_chunks`; features through `training_gen5`'s matrix
    builder with the checkpoint's stored normalisation; pixels from the
    144x256 frame cache (refused if absent - `frames.bin` is never opened, so
    ticks are parsed from `ticks.jsonl` directly rather than via
    `read_episode`, which memory-maps it). A sample's ring is the ring being
    approached at its observation tick's game_time on the route (the route
    was marked on this very run, so its ring times are exact).
    """
    import torch
    from torch.utils.data import DataLoader

    from mountnav.policy import features_v2
    from mountnav.policy.chunks import extract_chunks
    from mountnav.policy.dataset import HybridChunkDataset
    from mountnav.policy.frame_cache import load_frame_cache
    from mountnav.policy.model import load_policy
    from mountnav.policy.training_gen5 import (
        EpisodeChunks, EpisodeRef, build_episode_matrices, assemble_features,
        normalize_all,
    )
    from mountnav.recorder.writer import _tick_from_dict

    _hdr("11  PER-RING OFFLINE ERROR (holdout = reference run) vs PER-RING LIVE TAKEOVERS")
    ticks = [_tick_from_dict(json.loads(l))
             for l in (ref_dir / "ticks.jsonl").read_text().splitlines()]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    per_model = {}
    for ck in ckpts:
        policy = load_policy(ck).to(device).eval()
        meta = policy.meta
        name = Path(ck).stem
        held = [h["episode"] if isinstance(h, dict) else h for h in meta.get("holdout_episodes", [])]
        if ref_dir.name not in held:
            print(f"{name}: {ref_dir.name} is NOT in its holdout_episodes - refusing "
                  f"(error on training data is not a holdout number)")
            continue
        want = next((h.get("chunks") for h in meta["holdout_episodes"]
                     if isinstance(h, dict) and h.get("episode") == ref_dir.name), None)
        samples = extract_chunks(ref_dir, ticks, int(meta["horizon"]),
                                 stride=int(meta["stride"]),
                                 require_in_race=bool(meta.get("require_in_race", True)),
                                 target_shift=int(meta["target_shift"]),
                                 require_source=meta.get("require_source", "human"),
                                 max_gap_s=float(meta.get("max_gap_s", 0.5)))
        spec = features_v2.FeatureSpec(columns=tuple(meta["feature_spec"]["columns"]),
                                       history=int(meta["feature_spec"].get("history", 1)))
        ref = EpisodeRef(name=ref_dir.name, path=ref_dir, section="clean-optimal",
                         role="holdout", doors=("holdout",))
        ec = EpisodeChunks(ref=ref, samples=tuple(samples), n_ticks=len(ticks),
                           ticks=tuple(ticks))
        mats, stats = build_episode_matrices([ec], spec, Path(meta["det_dir"]))
        mats = normalize_all(mats, np.array(meta["norm_mean"], np.float32),
                             np.array(meta["norm_std"], np.float32))
        feats = assemble_features(samples, mats, spec)
        hw = tuple(policy.input_hw)
        if load_frame_cache(ref_dir, hw) is None:
            print(f"{name}: no valid {hw[0]}x{hw[1]} frame cache for {ref_dir.name} - refusing "
                  f"(would fall back to frames.bin)")
            continue
        ds = HybridChunkDataset(samples, feats, hw)
        preds = []
        with torch.no_grad():
            for batch in DataLoader(ds, batch_size=128, shuffle=False, num_workers=0):
                preds.append(policy(batch[0].to(device), batch[1].to(device)).cpu().numpy())
        pred = np.concatenate(preds)
        tgt = np.stack([s.target for s in samples])
        sgt = np.array([ticks[s.frame_idx].telem.game_time for s in samples], float)
        ring = np.searchsorted(route["gt"], sgt, side="left")
        print(f"{name}: {len(samples)} holdout chunks rebuilt (checkpoint meta says {want}), "
              f"detections matched {stats[0].n_matched}/{stats[0].n_ticks} ticks, device {device}")
        e = pred[..., 0] - tgt[..., 0]
        print(f"  all chunks: rmse_yaw {np.sqrt((e ** 2).mean()):.3f}  "
              f"(zero predictor {np.sqrt((tgt[..., 0] ** 2).mean()):.3f})  deg per tick")
        rows = {}
        for k in range(K + 1):
            m = ring == k
            if not m.any():
                continue
            ek = e[m]
            rp = float(np.sqrt((ek ** 2).mean()))
            rz = float(np.sqrt((tgt[m][..., 0] ** 2).mean()))
            rows[k] = (int(m.sum()), rp, rz, rp / rz if rz > 0 else float("nan"))
        per_model[name] = rows

    if not per_model:
        return
    models = list(per_model)
    print(f"\n{'ring':>5s}{'n':>5s}" + "".join(f"{m[:14]:>22s}" for m in models)
          + f"{'zero':>7s}   live onsets per model (2 flights each)")
    live = {m: np.array([sum(1 for f in flights if f["model"] == m
                             for o in f["onsets"] if f["ai"][o] == k) for k in range(K)])
            for m in models}
    live_all = np.array([sum(1 for f in flights for o in f["onsets"] if f["ai"][o] == k)
                         for k in range(K)])
    for k in range(K):
        n = next((per_model[m][k][0] for m in models if k in per_model[m]), 0)
        z = next((per_model[m][k][2] for m in models if k in per_model[m]), float("nan"))
        cells = "".join(f"{per_model[m][k][1]:10.3f} ({per_model[m][k][3]:5.2f})    "
                        if k in per_model[m] else f"{'-':>22s}" for m in models)
        print(f"{k:5d}{n:5d}{cells}{z:7.3f}   " + " ".join(f"{live[m][k]:2d}" for m in models))
    print("cell = policy rmse_yaw deg/tick (ratio to the zero predictor on the same chunks).")
    print(f"\nSpearman across rings 0..{K - 1} (n={K}); p = two-sided permutation, 20000 draws:")
    print(f"{'model':18s}{'offline term':>14s}{'live term':>22s}{'rho':>7s}{'p':>7s}")
    for m in models:
        rk = [k for k in range(K) if k in per_model[m]]
        rp = np.array([per_model[m][k][1] for k in rk])
        ratio = np.array([per_model[m][k][3] for k in rk])
        zero = np.array([per_model[m][k][2] for k in rk])
        for oname, ov in (("rmse_yaw", rp), ("rmse/zero", ratio), ("zero rmse", zero)):
            for lname, lv in (("own onsets", live[m][rk]), ("all-6 onsets", live_all[rk])):
                rho, p = _spearman(ov, lv)
                print(f"{m:18s}{oname:>14s}{lname:>22s}{rho:+7.2f}{p:7.3f}")
    print("'zero rmse' is the human's own yaw magnitude per ring: how hard the ring is to "
          "turn for, with no model in it.")


# -- main --------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+", help="policy flights on the route's course and mode")
    ap.add_argument("--route", type=Path, required=True, help="route JSON (course_routes format)")
    ap.add_argument("--reference", default=None,
                    help="reference episode (default: the one the route was marked on)")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--bandwidth", type=float, default=takeover_map.DEFAULT_BANDWIDTH,
                    help="takeover_map mean-shift bandwidth, yd")
    ap.add_argument("--only", default="1,2,3,4,5,6,7,8",
                    help="comma list of measures to print (gate and passage always run)")
    ap.add_argument("--loss-window", type=float, default=LOSS_WINDOW_S,
                    help="measure 7: seconds of commanded yaw read after a detection loss")
    ap.add_argument("--offline", type=Path, nargs="*", default=None, metavar="CKPT",
                    help="measure 11: policy checkpoints to score per ring on the reference "
                         "run (must be in their holdout). Inference only; needs torch, the "
                         "detection set in the checkpoint meta and the 144x256 frame cache")
    ap.add_argument("--dump-ticks", type=Path, default=None,
                    help="write <dir>/<flight>.csv: game_time, race_time, ring being "
                         "approached, takeover, per in-race tick (measure 1 in full)")
    args = ap.parse_args()

    def resolve(name):
        p = Path(name)
        return p if p.exists() else args.episodes_root / name

    route = load_route(args.route)
    K = len(route["x"])
    ref = load_flight(resolve(args.reference or route["episode"]))
    if not gate(ref, route):
        raise SystemExit("sanity gate failed - ring indexing is not trustworthy; stopping")
    ref["pass"] = pass_dp(ref["x"], ref["y"], route["x"], route["y"])
    _route_geometry(route)
    REF_SEG[0] = float(ref["rt"][ref["pass"][0]])
    for k in range(1, K):
        REF_SEG[k] = float(route["gt"][k] - route["gt"][k - 1])

    flights = []
    for name in args.episodes:
        f = load_flight(resolve(name))
        if not f["is_policy"]:
            raise SystemExit(f"{f['name']}: no policy sidecar")
        f["rx"], f["ry"] = route["x"], route["y"]
        f["pass"] = pass_dp(f["x"], f["y"], route["x"], route["y"])
        f["pass_dist"] = np.hypot(f["x"][f["pass"]] - route["x"], f["y"][f["pass"]] - route["y"])
        f["ai"] = approach_index(f["pass"], len(f["gt"]))
        seg = np.zeros(K)
        seg[0] = f["rt"][f["pass"][0]]
        seg[1:] = np.diff(f["gt"][f["pass"]])
        f["seg_s"] = seg
        flights.append(f)
    ref["rx"], ref["ry"] = route["x"], route["y"]

    print(f"\nflights: " + ", ".join(f"{f['name']} ({f['model']}, {len(f['gt'])} in-race ticks, "
                                     f"sidecar {f['src']}, {f['rows_outside_race']} rows on non-race ticks, unbound)"
                                     for f in flights))
    passage(flights, route)
    orientation_checks(flights)
    if args.dump_ticks is not None:
        args.dump_ticks.mkdir(parents=True, exist_ok=True)
        for f in flights:
            out = args.dump_ticks / f"{f['name']}.csv"
            with out.open("w") as fh:
                fh.write("game_time,race_time,ring,takeover\n")
                for i in range(len(f["gt"])):
                    fh.write(f"{f['gt'][i]:.3f},{f['rt'][i]:.2f},{int(f['ai'][i])},"
                             f"{int(f['tko'][i])}\n")
        print(f"per-tick ring index written to {args.dump_ticks}/")
    only = {s.strip() for s in args.only.split(",")}
    if "1" in only:
        progress(flights, K)
    if "2" in only:
        per_ring(flights, K)
    if "3" in only:
        course_vs_model(flights, K, args.bandwidth)
    if "4" in only:
        splits(flights, ref, K)
    if "5" in only:
        line_distance(flights, ref, K)
    if "6" in only:
        pre_onset(flights, K)
    if "7" in only:
        loss_yaw(flights, K, args.loss_window)
    if "8" in only:
        after_handback(flights, K)
    if args.offline:
        offline_per_ring(args.offline, resolve(args.reference or route["episode"]),
                         route, flights, K)


if __name__ == "__main__":
    main()
