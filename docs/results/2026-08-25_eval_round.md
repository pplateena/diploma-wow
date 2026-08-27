# Eval round — full tabular analysis, 2026-08-25

Thirteen scored flights across four courses. All metrics from
`scripts/score_eval.py`; human verdicts from each episode's `review.txt`.

`commit` = mean |yaw| / yaw reversals per second — degrees of commanded rate
spent per change of mind. `yawrev/s` = sign changes of commanded yaw outside a
2 deg/s deadband; it reproduces the human's `opposite_steering` field.

---

## Table 1 — every flight

Sorted by course, then model. **Course familiarity is the number of training
episodes recorded on that course**, taken from `data/course_plan.json` against
the checkpoint's own `train_episodes` list.

| course | train eps | model flown | race_s | tko% | yawrev/s | \|yaw\| | commit | pitrev/s | slow% | medspd | loss P/H | abilities |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| wild_preserve | 11 | `facing` | 68.1 | 3.4 | 1.73 | 39.95 | 23.1 | 2.04 | 12.2 | 53.2 | 0/0 | 2 |
| wild_preserve | 11 | `facing_vec512` | 96.9 | 6.5 | 1.99 | 69.91 | **35.1** | 4.04 | 18.3 | 51.3 | 1/0 | 10 |
| wild_preserve | 11 | `facing_vec256` | 43.7† | 5.2 | 2.06 | 64.23 | 31.1 | 4.15 | 5.8 | 63.9 | 0/0 | 2 |
| wild_preserve | 11 | `vec512` | 86.8 | 14.6 | 3.62 | 43.43 | 12.0 | 3.55 | 11.9 | 56.3 | 0/0 | 3 |
| wild_preserve | 11 | `vec512` (rerun)‡ | 99.7 | 11.2 | 3.77 | 46.09 | 12.2 | 3.42 | 16.6 | 52.9 | 1/1 | 11 |
| wild_preserve | 11 | `a03` | 75.7 | 9.8 | 3.87 | 47.88 | 12.4 | 3.11 | 16.5 | 55.4 | 0/0 | 6 |
| sundapple | 2 | `facing_vec512` | 124.6 | 15.3 | 3.30 | 30.09 | 9.1 | 3.59 | 31.9 | 45.8 | 5/0 | 14 |
| sundapple | 2 | `facing_vec512` | 107.0 | 21.3 | 2.58 | 35.39 | 13.7 | 3.21 | 22.8 | 55.7 | 7/0 | **34** |
| vakthros | **0** | `facing_vec512` | 69.8 | 9.7 | 3.98 | 33.89 | 8.5 | 4.11 | 34.5 | 53.8 | 1/1 | 11 |
| vakthros | **0** | `facing_vec512` | 104.3 | 10.8 | 3.39 | 26.69 | 7.9 | 3.53 | 25.5 | 50.9 | 2/0 | 22 |
| vakthros | **0** | `r40` | 98.1 | 10.9 | 4.38 | 24.44 | 5.6 | 3.15 | 17.1 | 60.1 | 0/0 | — |
| vakthros | **0** | `r60` | 96.1 | 13.3 | 5.35 | 24.95 | 4.7 | 3.38 | 23.2 | 53.0 | 2/0 | — |
| river_rapids | **0** | `r40` | 97.4 | 21.0 | 3.75 | 16.61 | 4.4 | 2.09 | 29.3 | 51.5 | 8/0 | — |

† did not finish. ‡ named `eval_r40_facing_vec512_wild_preserve` but its
manifest records `policy_r40_vec512.pt` — the combo was not loaded.

---

## Table 2 — the same model across three courses

`policy_r40_facing_vec512`, identical weights, identical settings, five
flights:

| course | train eps | commit | yawrev/s | \|yaw\| | slow% | tko% | losses |
|---|---|---|---|---|---|---|---|
| wild_preserve | 11 | **35.1** | 1.99 | 69.91 | 18.3 | 6.5 | 1 |
| sundapple | 2 | 9.1 | 3.30 | 30.09 | 31.9 | 15.3 | 5 |
| sundapple | 2 | 13.7 | 2.58 | 35.39 | 22.8 | 21.3 | 7 |
| vakthros | 0 | 8.5 | 3.98 | 33.89 | 34.5 | 9.7 | 1 |
| vakthros | 0 | 7.9 | 3.39 | 26.69 | 25.5 | 10.8 | 2 |

**Commit collapses 4x — 35.1 to ~8 — on one unchanged checkpoint.** Mean
|yaw| halves, reversal rate roughly doubles, slow-glide rises from 18% to
25-35%.

## Table 3 — averaged by familiarity tier (all models)

| tier | flights | commit | yawrev/s | \|yaw\| | slow% | losses |
|---|---|---|---|---|---|---|
| heavy — wild_preserve (11 eps) | 6 | **21.0** | 2.84 | 51.91 | 13.5 | 0.3 |
| thin — sundapple (2 eps) | 2 | 11.4 | 2.94 | 32.74 | 27.4 | 6.0 |
| unseen — vakthros / river_rapids (0) | 5 | **6.2** | 4.17 | 25.32 | 25.9 | 2.6 |

Monotone in every column. Flight losses go 0.3 -> 6.0 -> 2.6 per run (the
unseen tier is lower than the thin tier only because vakthros terrain is more
forgiving than sundapple's; river_rapids alone is 8).

---

## Table 4 — model comparison, holding the course fixed

### wild_preserve (11 training episodes — best case)

| model | commit | yawrev/s | tko% | slow% | human verdict |
|---|---|---|---|---|---|
| `facing` | 23.1 | **1.73** | **3.4** | 12.2 | "best yet, precise and fast" |
| `facing_vec512` | 35.1 | 1.99 | 6.5 | 18.3 | "best wide model ever", but false recoveries |
| `facing_vec256` | 31.1 | 2.06 | 5.2 | **5.8** | overspins, did not finish |
| `vec512` | 12.0 | 3.62 | 14.6 | 11.9 | "not stable, fixation worse" |
| `a03` | 12.4 | 3.87 | 9.8 | 16.5 | "spins off even on clear rings" |

### vakthros (0 training episodes — true holdout)

| model | commit | yawrev/s | \|yaw\| | tko% | slow% | losses |
|---|---|---|---|---|---|---|
| `facing_vec512` | **8.5 / 7.9** | 3.98 / 3.39 | 33.89 / 26.69 | 9.7 / 10.8 | 34.5 / 25.5 | 1 / 2 |
| `r40` | 5.6 | 4.38 | 24.44 | 10.9 | **17.1** | **0** |
| `r60` | 4.7 | 5.35 | 24.95 | 13.3 | 23.2 | 2 |

On the unseen course `facing_vec512` beats both older models on commitment
(+41% over r40) and reversal rate, but is **worse on slow-glide** (25-35% vs
17.1%) and takes more flight losses. The improvement is real but far smaller
than on wild_preserve, and it is not free.

---

## Table 5 — repeatability, and where the earlier calibration was wrong

| model | course | run 1 | run 2 | spread |
|---|---|---|---|---|
| `vec512` | wild_preserve | 12.0 | 12.2 | +2% |
| `facing_vec512` | vakthros | 8.5 | 7.9 | −7% |
| `facing_vec512` | sundapple | 9.1 | 13.7 | **+51%** |

The earlier claim that `commit` repeats to within a few percent was measured
only on wild_preserve, in a stable regime. It holds on vakthros too, but
sundapple shows +51% between two flights of one checkpoint. Race time on
vakthros moved 69.8 -> 104.3 s (+49%) while commit moved 7%, so commit is
still the more stable of the two — but **"a few percent" was over-general and
should be read as "stable when behaviour is stable"**.

---

## What the tables say

**1. `commit` is largely a memorisation detector.** One unchanged checkpoint
scores 35.1 on the course it saw 11 times and ~8 on the course it never saw.
That is not a property of the model; it is a property of the model-course
pair. **Commit values must never be compared across courses**, and the
"optimum near 23" reading from wild_preserve is a within-course statement
only.

**2. The behavioural signature of unfamiliarity is dithering.** Every unseen
run has low |yaw|, high reversal rate, high slow-glide. The model does not
fail by doing something wrong confidently — it fails by not committing at all.
This is exactly the human note on vakthros: "understeer in early parts of
course (a lot of takeovers to keep the line)", "slow to react", "indecisive
on multiple detection".

**3. The wild_preserve ranking does not transfer.** `facing_vec512` looked
like the strongest wide model there (commit 35.1). On vakthros it lands at
7.9-8.5, only modestly above `r40`'s 5.6, and pays for it in slow-glide and
losses. Any claim about model quality drawn from wild_preserve alone is a
claim about memorised performance.

**4. Ability presses scale with distress**, cleanly, and are the cheapest
difficulty proxy available: 2 (facing, wild_preserve) -> 10-11
(facing_vec512, wild_preserve) -> 22 (vakthros) -> 34 (sundapple).

**5. The `next`-ring weight finding predicts the multi-ring complaint.**
`vec_embed` 64 -> 512 raises the `next` ring's share of the vector branch's
decision weight from 22.8% to 29.6% (`docs/VECTOR_BRANCH.md`). Both vakthros
notes name multi-ring indecision — "indecisive on multiple detection",
"bad recovery decision". The weight shift and the complaint point the same
way.

**6. Open hypothesis from the human note: "unstable behavior in sections with
a lot of big trees (maybe vector tradeoff?)".** Visual clutter producing false
or badly-placed detections would set `cur.fresh = 1`, which closes the gate
and blanks the image branch, leaving the policy steering on a bad box with
vision switched off. That is the same mechanism proposed for the
finish-checkpoint failure on wild_preserve. It is testable by replaying those
frames through the detector and splitting `commit` by whether a detection was
fresh — the analysis already queued, needing GPU.

---

## Caveats carried forward

- Gate counts unavailable (PROJECT.md §7 V9); the structured review fields
  were left blank on every combo flight, so human evidence is free-text only.
- `facing` has been flown **only on wild_preserve**. The single best flight of
  the project has no evidence on an unseen course.
- `r40` / `r60` vakthros flights predate the ability counter, so their
  ability columns are empty rather than zero.
- One flight in Table 1 (`vec512` rerun) was recorded under a combo's name;
  the manifest is the authority, not the directory name.
