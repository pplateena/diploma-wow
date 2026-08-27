# Where we are — 2026-08-26 04:15

perception_v2 is built, cached, trained on, and flown. The headline is
narrower than it looked mid-round: **v2 + the sliding gate flies smoother and
more committed, and is TIED with v1 on takeover.**

---

## 1. The state of play

### Models

| | takeover | losses | yawrev/s | commit |
|---|---|---|---|---|
| `policy_fac_gateany_a01` (v1) | 7.6, 10.0 → **8.8** | 2, 4 | 1.68, 1.66 | 13.8, 14.3 |
| `v2_pass_slide_mid` | 6.3, 11.6 → **9.0** | 1, 3 | 1.21, 1.24 | 28.0, 20.5 |

Two flights each, same session, same course, executor held fixed. Tied on
outcomes; the 26% yaw-reversal reduction is the one reproducible v2 effect.
Both pairs span ~5pp, the same 1.7× session variance seen twice before — so
**no single flight settles anything on this project**, and the 6.3% that
looked like a record was a good run.

### Adopted / rejected this round

- **Sliding gate — adopted.** `@<cls>.recency:0.30` as the gate column; won
  6/6 offline pairs (mean +0.044, above the ~0.03 floor) and is the one live
  effect that reproduced.
- **`none` detections — rejected.** Bottom two flights on takeover (15.8%,
  21.0%) despite competitive offline rmse. Predicted reason: fires on 42–47%
  of genuinely empty frames, and under a gate a false positive both feeds a
  wrong position *and* closes the image gate.
- **Single-step execution — not viable for v2.** 32.5 Hz vs 45.6 for the
  identical checkpoint. v2 runs YOLO (NMS off) plus both heads every tick.
- **Vector — unresolved.** `v2_min_slide_mid` (MINIMAL, 13 cols) posted the
  lowest yaw-reversal rate ever recorded on this course (0.88) and the highest
  commit (30.6), while taking over more (13.7%, n=1). Needs a second flight.

### The measurement lesson of the night

**The executor dominates the metric everyone was reading.** Same checkpoint,
single-step vs chunked+ensemble: yawrev **2.80 → 1.02**, larger than every
model-side effect measured all week. And `ensemble_decay` had silently
differed between generations (1.0 in ev2/ev3, 0.3 in ev4), which confounded a
cross-generation comparison until it was caught by diffing manifests. Two
consequences:

1. `yawrev/s` is largely an **executor** metric. Only compare it with the
   executor held fixed.
2. `ensemble_decay` is the highest-leverage *untested* variable in the system.
   The clean experiment is one model, one course, 0.3 vs 1.0, two flights each.
   **Keep 0.3 fixed until then** — it is what makes the nine ev4 flights
   mutually comparable.

---

## 2. The next real work: labelling

**Every label predates tonight and comes from `run1`–`run25`, clean human
demonstrations.** Measured over 181,613 frames: the current ring is detected
on 66.1% of clean-demo frames but only 46.5% of policy-flight frames, and that
~20pp gap survives *every* admission threshold — so the evidence is genuinely
weaker there, not the floor mis-set.

Two consequences, the second stronger:

1. The detectors have never been trained on the conditions they fail in.
2. **The frozen metric cannot see the failure mode at all.** Every threshold
   measured this week was computed on the easy distribution.

Ready to go: **1844 targets over 63 previously-unlabelled episodes**
(`data/labels/hybrid/targets/`, one list per episode, 30 frames each), sampled
from blackouts / marginal-evidence / flickers rather than the timeline.
Only 356 sustained blackout runs exist in the whole dataset, so this is closer
to a census of the failure mode than a sample.

    scripts/label_session.sh          # one window per episode, close to advance

Full procedure, including the Xwayland reset and the empty-vs-skip rule that
decides whether the round is worth anything: `docs/LABELING_SESSION.md`.

**Two small fixes worth doing before a long session:** 355 of 2043 proposals
(17%) are boxes larger than the whole screen — drop that geometry, not low
confidence (confidence median is 0.050, so any floor that removes junk removes
83% of everything). And 223 boxes run off the frame edge; those are probably
real rings partly off-screen, so clamp rather than drop.

---

## 3. Why labelling and not more training

**`own%` ≈ 0, re-confirmed twice tonight from two directions.** The same 4–6
places defeat every model from `dag_mix` through the v2 generation. Two
different models on two different perception generations attempted the same
hard mid section by turning *right* where the course goes left. And the
detection blackouts are concentrated in exactly the flights that fail — up to
4 seconds of continuous blindness, 43% of all blind frames on policy flights.

The headroom is not in the model matrix. It is in perception on the failure
distribution, and in DAgger at these coordinates:

    vakthros    (-1992,-2712) 44 onsets/7 models   (-1981,-3203) 38/8
                (-3108,-3516) 26/8                 (-2762,-2650) 17/7
    sundapple   ( 1861,   80) 52 onsets/5 models   ( 1922,  562) 23/5

---

## 4. Open threads

- **Sky-bolting.** Confirmed generation-wide (`a00`, `a01_2` into the ceiling;
  `minnone` into the sky twice). NOT a `mid`-detection artefact — that
  hypothesis was tested and failed. One live hint: `v2_min_slide_mid` was seen
  "actively avoiding hard terrain ceiling", and MINIMAL is exactly the spec
  *without* the passage block. Hypothesis, n=1: `@cur.last_size` may drive it.
  Pitch is fully open-loop — no altitude telemetry (PROJECT.md §7 V9).
- **Feature builder is not reset when the loop arms.** Pre-arm state bleeds
  into the first 1–2 s of every flight (`@cur.seen`, `@cur.log_age`,
  `@facing_delta`). `FeatureRuntimeV2.reset()` exists, nothing calls it.
  Fixing it changes v1 behaviour too. **Undecided.**
- `viewer/detector_config.py` still carries the pre-derivation v2 floors
  (0.84/0.44 against `p=0.98` — the pairing measured to collapse `current` hit
  to 45.2%). Affects the label_view live preview only.
- `scripts/compare_policies.py` and `viewer/comparison.py` `KeyError` on a v2
  checkpoint (offline paths).
- `scripts/live_control.py` has no policy mode; the policy path is UI-only.
- `data/detections/` is the one per-stage artifact tree `mountnav.stages` does
  not know about — three call sites hardcode the path.

---

## Standing constraints

- Rank live flights on **outcomes**; explain with `commit`/`yawrev`, and only
  with the executor held fixed.
- Never compare `commit` across courses.
- Two flights minimum per claim — 1.7× session variance.
- Verify `policy_weights` in the manifest after every flight.
- Training data is `--add-weight 4`, wild_preserve capped 20%, holdout
  `dag_vakthros dag_river_rapids eval1/2_r40_facing_vec512_vakthros` (846
  chunks). Keeping it makes `policy_fac_gateany` = 2.621 a free reference.
- Detections: `density_lb050_p098_pk050_cur020_nex040`. Re-emitting any other
  rule is ~2 minutes and no GPU — stage 2 is stored raw.
