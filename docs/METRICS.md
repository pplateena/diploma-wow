# Metrics — definitions, validation, and what each one decided

The project's own metric work, in one place. Written 2026-08-28.

**Why this file exists.** Metric selection turned out to be the project's main
scientific result, and the evidence for it is scattered across ~12,000 lines of
devlog. This is the consolidated version: every metric, what it measures, how
well it holds up under test, and which decisions it actually drove.

---

## 1. Offline metrics — the holdout family

Computed at train time, stored in every checkpoint's `meta["holdout_metrics"]`,
against **four predictors**: `policy`, `zero`, `repeat_prev`, `train_mean`.

| metric | definition |
|---|---|
| `rmse` | RMSE over the action chunk |
| `rmse_yaw` / `rmse_pitch` | per-axis |
| `compound_rmse_yaw` / `_pitch` | error accumulated across the chunk |
| `amp_yaw` / `amp_pitch` | predicted std / human std — **sign-agnostic by design** |

**`amp_yaw` is sign-agnostic deliberately**: when the ring is behind you, either
turn is valid, so correlation and RMSE punish a correct-but-mirrored choice.
Amplitude does not. It was built to detect **mean collapse** — a policy hedging
toward zero. A baseline managing 0.31 "goes more timid exactly when it needs to
act", i.e. drifts straight.

**`repeat_prev` moves with horizon.** RMSE is NOT comparable across horizons —
h8/h4/h2 give 1.502/1.159/0.837 for the same trivial predictor. A cross-horizon
rmse comparison is invalid. This was caught after being acted on once.

### Verdict: cannot rank models for this task

**Six documented occasions** (a running tally across rounds, not one
measurement) where offline ranking did not transfer to flight. The sharpest:

- `g5_optonly` is **worse** than `g5_pass` on both rmse (0.7497 vs 0.7303) and
  `amp_yaw` (0.4374 vs 0.4396) and flew **better** on every command-stream
  metric.
- The α/τ square was run twice — once on the contaminated set, once on clean
  data rebuilt from scratch. It **reproduced the same offline ordering both
  times** (`a010t10 > a005 > pass`) and the live ordering disagreed both times.
  Clean data reproduced the ranking without redeeming it.

**Use offline as a sanity check that training converged. Do not rank on it.**

---

## 2. Live metrics — `scripts/score_eval.py`

Computed from `ticks.jsonl` + `policy.jsonl` / `policy_full.jsonl`. No frames
read, so it is fast on a 20 GB episode.

| metric | definition | status |
|---|---|---|
| `takeover_pct` | share of armed ticks the operator flew | **confounded — see §4** |
| `yaw_rev_s` / `pitch_rev_s` | sign changes/s of commanded rate, outside a deadband | sound |
| `yaw_abs` / `pitch_abs` | mean \|command\| | sound |
| **`commit`** | `\|yaw\| ÷ yaw_rev/s` — turn delivered per direction change | sound, project's own |
| `slow_glide_pct` | share of flight gliding below 35 speed | telemetry-derived |
| `median_speed` | median glide speed | telemetry-derived |
| `loss_policy` / `loss_human` | flight losses, attributed 1 s before the transition | telemetry-derived |
| `race_time_s` | race clock span | **telemetry-derived — see §3** |
| `abilities` | ability presses by source | sound |

`commit` is the decisiveness metric and the project's own construction:
amplitude and stability are each individually gameable, their ratio is not.

**What reads on camera**: high `commit` = decisive, low `yaw_rev_s` = smooth,
`takeover%` = the operator's hands appearing.

---

## 3. The compaction trap

**96 of 102 pre-2026-08-27 flights are compacted.** Compaction keeps takeover
runs plus padding and rewrites `ticks.jsonl`; `policy_full.jsonl` survives
intact.

So on a compacted episode:

- **Sound**: `commit`, `|yaw|`, `yawrev/s`, and the whole disagreement family —
  they come from the preserved command stream.
- **Distorted**: `race_s`, `slow%`, `medspd`, `loss P/H` — they cover kept
  frames only. `TELEMETRY_KEYS` in `score_eval.py` names them, and a structural
  test asserts the set of keys that move under compaction is exactly that set.
- **DESTROYED, and this was missed until 2026-08-28: `takeover_pct` computed
  from `policy.jsonl`.** Compaction REWRITES `policy.jsonl`, keeping takeover
  runs ± pad. The numerator survives and the denominator does not, so the ratio
  is inflated by roughly the compaction factor. Measured on
  `g3_h4_rearm_wild`: **26.44% from `policy.jsonl` against a true 1.84% from
  `policy_full.jsonl`** — the same 69 takeover ticks over 261 kept armed ticks
  instead of 3,759 real ones. A 14x error.

  **`policy_full.jsonl` survives compaction intact and is the only correct
  source for any rate whose denominator is "all armed ticks".** 94 of the 110
  flights with >=500 armed ticks are compacted, so every archive-wide takeover
  ranking built from `policy.jsonl` is wrong. The disagreement family is
  unaffected: it is conditioned on takeover ticks, which compaction preserves.

**`race_s` is the worst**: `g3_pass_split_wild` reads **34.6 s** against a true
**87.0 s**. It was quoted in analysis at least twice before the marker was
added. It now prints as `34.6*` in-table, not only in a footnote, because a
footnote under a 12-column row is easy to read past.

**Also**: `loss_policy` counts on compacted episodes are **floors**, not values
— compaction keeps takeover runs, the complement of where a policy-attributed
loss occurs. Max policy losses on an *uncompacted* prior flight is 2.

---

## 4. `takeover%` measures the operator — with a number

The project's central methodological finding, and it has three independent
demonstrations.

**(a) The protocol confound — the strongest evidence.**
`docs/EVAL_PROTOCOL.md:23` (frozen 2026-08-24) instructs: *"Arm, then do not
touch the mouse."* That instruction changed, and the metric moved with it:

| run type | n | takeover% median | sgnY% median |
|---|---|---|---|
| dag (free intervention) | 7 | **48.0** | 19.3 |
| pre-protocol eval | 23 | **43.5** | 18.8 |
| eval protocol | 82 | **12.8** | 19.7 |

**A 3.8× shift from a change in operator instructions.** Variance explained by
run-type: `takeover%` **0.51**, `sgnY%` **0.01**. Duration coupling:
`takeover%` r = −0.28, `sgnY%` r = +0.04.

**Consequence: no `takeover%` comparison spanning 2026-08-24 is valid unless
protocol-matched.**

**(b) The 1.8% flight.** `g3_h4_rearm_wild` scored the best takeover ever
recorded and failed. Review: *"didnt intervene, resulted in failing in the
middle hard part."* The number said "barely needed help"; the truth was "the
operator chose not to give any."

**(c) The DNF that scored best.** `eval_show_g5big_vak5`: 3.4% takeover —
lowest ever on vakthros — and a DNF.

---

## 5. The takeover-disagreement family (2026-08-27, owner's design)

Measured **only during takeover ticks**, where `policy.jsonl` carries both
signals simultaneously — the takeover contract suspends injection but
**prediction continues**:

```
predicted_deg_s  [yaw, pitch]   what the policy wanted
human_counts     [hx, hy]       raw evdev counts the operator injected
commanded_deg_s  [0, 0]         injection suspended
```

Conversion: `human_deg_s = counts * DEG_PER_COUNT / dt`, `DEG_PER_COUNT =
0.1253` imported from `mountnav.actuation.uinput_actuator`.

**Coverage: 100% of rows in all 116 sidecar episodes, v1 included.** Both the
single-step (`policy/live.py:318`) and chunked (`live_chunked.py:485`) paths
capture the prediction *before* takeover zeroing. Compaction-safe, proven.

| term | definition | verdict |
|---|---|---|
| **`p/hY`** | `sum(\|pred\|·dt) / sum(\|counts\|·DEG_PER_COUNT)` | **strongest member** |
| `sgnY%` | fraction of gated ticks with opposite signs | real but noisy |
| `sgnP%` | same, pitch | rests on unverified `pitch_sign` |
| `humY` | `sum \|counts\| · DEG_PER_COUNT`, degrees | sturdiest — **dt-free** |
| ~~`maeY`~~ | `mean \|pred − human\|` | **dead** — no policy signal, p = 0.12 |
| ~~`divY`~~ | within-run normalised error slope, %/s | **dead** — p = 0.55 |

**Deadband 6.0 deg/s, derived not chosen.** One evdev count at 43–46 Hz is
**5.4–5.8 deg/s** — the operator's smallest possible input. A 1 deg/s deadband
gates nothing on the human side and counts hand-jitter as disagreement.

**The floor is runs, not seconds.** The independent unit is the **takeover
run** (28.5 gated ticks each) — ticks inside one intervention share a single
operator intent. Proposed: **≥100 gated ticks AND ≥5 runs**. 96 of 112 flights
clear it. An earlier 5 s floor was the wrong axis and was withdrawn.

### Validation (permutation-tested, null share ≈ 0.29)

| metric | share by policy | p | share by course | p | split-half r |
|---|---|---|---|---|---|
| takeover% | 0.84 | <0.001 | 0.44 | <0.001 | **0.81** |
| `sgnY%` | 0.48 | 0.011 | 0.34 | <0.001 | **−0.00** |
| `p/hY` | 0.52 | 0.003 | 0.25 | 0.003 | 0.61 |
| `maeY` | 0.37 | 0.123 | 0.52 | <0.001 | 0.61 |
| `divY` | 0.28 | 0.546 | 0.18 | 0.032 | — |

**`sgnY%` split-half within a flight is r = −0.00.** The first half predicts
nothing about the second. **A single flight is not quotable as a model's
value.** `g5_bigdata` reads 0.0% on one flight and 7–28% on others.

**Orthogonality to `takeover%`** (Spearman, 102 flights): `sgnY%` +0.09,
`maeY` −0.17, `p/hY` +0.17, `divY` +0.22. A genuinely new axis.

### Assessment

**Achieves**: immunity to the protocol confound (0.01 vs 0.51 variance share),
to duration (+0.04 vs −0.28), and to completion. Measures at the failure points.

**Does not achieve**: a clean model signal. `sgnY%` clusters by course (+0.25)
slightly more than by policy (+0.19) and does not reach significance within a
single course. Per-flight uncertainty is large.

**Use as**: a methodological result (strong), and `p/hY` as a ranking term
across multiple flights. Not for single-flight claims.

**Standing finding**: `p/h` is **under 1.0 everywhere** — every generation
under-commits relative to the operator at the moments the operator intervened,
and gen3/4/5 under-commit *more* than v1 did.

---

## 6. Completion carries no information — measured

Permutation test, 25 discordant same-policy pairs, 2,000 draws:

| metric | \|diff\| DNF-vs-finish | \|diff\| finish-vs-finish | p |
|---|---|---|---|
| sgnY% | 8.13 | 9.58 | 0.581 |
| takeover% | 6.89 | 10.65 | 0.566 |
| p/hY | 0.12 | 0.14 | 0.624 |
| maeY | 28.71 | 50.08 | 0.742 |

**A DNF and a finish of the same policy differ no more than two finishes do.**
Completion is not why `takeover%` is untrustworthy — the protocol is.

**Owner's ruling, measurement-supported: duration is the evidence criterion,
not completion.** A long DNF is good evidence; a short recording is worthless
regardless of outcome. Four short episodes were deleted on 2026-08-28
(`eval_dag_mix_d10_1` 7.4 s, `eval_show_g5c_wild2` 9.6 s, `g5f_t10_wild`
21.2 s, `eval_show_g5big_vak5` 26.6 s); six full-length DNFs were kept.

One directional caveat: `sgnY%` runs **+4.0 pp higher in the second half** of a
flight, so a truncated flight misses the harder late stretch. That argues for
the duration floor, not for a DNF filter.

---

## 7. Spatial failure clustering — `scripts/takeover_map.py`

Every scalar collapses a flight to one number, so none can distinguish "hard
corner that defeats everything" from "this model uniquely fails here".
Takeovers carry world coordinates, so clustering them across flights recovers
that distinction.

**The headline term is `own%`** — the share of a model's takeovers at spots no
other model needed help with.

> A cluster hit by every model is a property of the COURSE; a cluster hit by
> one is a property of the MODEL, and only the second is something a training
> change can fix.

**`own%` ≈ 0 across every generation** — and the finer the resolution, the
more strongly it holds.

**Method correction (2026-08-28).** The single-link clustering in
`takeover_map.py` **chained**. Plotted for the first time, its largest vakthros
"cluster" was 150 onsets smeared along ~900 yd of the northern arc, with a
centroid at `(-1949,-2908)` sitting in open air *inside* the loop, at a place
no flight ever passed. Its own docstring warns about this; the adaptive radius
`sqrt(extent_area / n)` was calibrated at n=152 and drops to 76 yd at n=330,
while onset density along the route roughly doubles — so neighbours link into a
continuous chain. **Every 2-D cluster figure produced before 2026-08-28 —
125/152, 100/151, and the 4-spot table — is a chaining artifact and must not be
quoted.**

Replaced with **Gaussian mean-shift** (hand-rolled in numpy; neither sklearn nor
scipy is installed), bandwidth 55 yd, modes merged within bw/4. Each point
climbs the density surface to a local maximum, so nothing links transitively.

**13 clusters, 33 flights, 21 models, 330 onsets** — 68% radii 40–105 yd:

| # | onsets | models | r68 | centre (x=N, y=W) |
|---|---|---|---|---|
| 0 | 48 | 19 | 96 | (-2097, -2693) |
| 1 | 47 | 20 | 93 | (-2726, -2661) |
| 2 | 36 | 18 | 105 | (-3125, -3580) |
| 3 | 35 | 16 | 96 | (-1792, -2742) |
| 4 | 28 | 13 | 64 | (-1772, -2986) |
| 5 | 25 | 14 | 69 | (-3039, -3384) |
| 6 | 25 | 16 | 87 | (-3122, -3049) |
| 7 | 22 | 12 | 87 | (-1948, -3158) |
| 8 | 18 | 12 | 50 | (-2350, -2673) |
| 9 | 15 | 8 | 43 | (-2166, -3399) |
| 10 | 11 | 7 | 40 | (-2980, -2822) |
| 11 | 8 | 5 | 54 | (-2294, -3571) |
| 12 | 7 | 5 | 44 | (-2498, -3709) |

**Not one of the 13 is a single-model cluster. The minimum is 5 of 21 models;
the median is 13.** That is the `own%` ≈ 0 result restated at a resolution
where it could have failed and did not — the chained version made shared-ness
trivially true by making the clusters enormous, whereas these are 40–105 yd
spots and *still* nobody owns one.

The chained 150-onset blob resolves into **four** genuine spots (#0, #3, #4,
#7 — 133 onsets between them) strung along the northern arc, which is what the
route plot showed by eye.

Bandwidth is a resolution knob, not a fitted parameter: 40 yd gives 15 clusters,
55 gives 13, 70 gives 12, 120 gives 6. The conclusion is stable across all of
them.

**Limits**: `own%` is confounded by flight count (frostland 29–30% with 2
flights vs vakthros 0% with 12 — more flights mean more chances a cluster is
shared). Clustering has no altitude, so two failures at one x/y but different
heights merge. Onsets, not frames.

**Impact**: produced *"the first concrete data-collection instruction the
project has produced"* — not "collect more data" but these coordinates.

---

## 8. What is NOT measurable

- **Flight outcome is not recorded structurally.** `telem.ring_index` is a
  placeholder the addon writes as literal 0 — reading it is reading nothing,
  everywhere, always. The review template's structured fields (`gates_cleared`,
  `yaw_aggression`, `close_range`, …) are **vestigial: only the free-text note
  is written and only the free text is used.** So "did it finish?" is
  unanswerable from data for every flight. (PROJECT.md §7 V9.)
- **Temporal sustain and multi-ring disambiguation** — the things completing a
  race requires. The detector holdout measures per-frame localisation only.
  This is why YOLO won every per-frame metric and could not pass a route.
- **Per-frame → task-completion correlation.** Never built. It is the exact
  measurement the perception argument needs.
- **FallbackDetector's benefit** over either detector alone. No ablation exists.

---

## 9. The spine: one finding, three subsystems

**The evaluation measured the wrong thing, in perception, in execution, and in
policy selection.**

1. **Perception** — YOLO won per-frame metrics (mAP50 0.961 on an
   episode-disjoint holdout, `run20/run4/run22`) and *"cannot pass a route on
   its own"*. Nothing measured temporal sustain.
2. **Execution** — same checkpoint, same course, same session, single-step vs
   chunked+ensemble: yaw reversals **2.80 → 1.02**, larger than every
   model-side effect that week. **Race time unchanged (106.1 vs 105.7) and
   takeover got worse (12.3 → 15.8%).** The executor transformed every
   smoothness metric and changed no outcome. *Do not write this up as "the
   executor helped".*
3. **Policy ranking** — six backwards rankings, reproduced on clean data.

**Viva-safe form**: *in this task, with these metrics and this sample size,
offline ranking did not transfer, and we have documented instances rather than
a controlled study of why.*

---

## 10. Metric → decision ledger

| metric | decision it drove |
|---|---|
| `amp_yaw` | detected mean collapse; drove the DAgger recovery-weighting rounds |
| `takeover%` | the primary ranking for every generation until 2026-08-27 |
| `commit` + `yawrev/s` | identified the executor effect; chose chunked+ensemble |
| `own%` (clustering) | produced target coordinates for data collection; established `own%` ≈ 0, i.e. the headroom is not in the model matrix |
| `slow%` / `medspd` | motivated and then validated the rule-based speed controller |
| `loss_policy` | flagged the speed rule surging into terrain (IMPACT rule) |
| ability presses/race | the section labels — and their inversion (`optimal` = 30.4/race = worst flying) |
| detection rate (clean vs policy-flight) | the ~20 pp gap drove targeted labelling: 1,844 targets sampled from blackouts, not the timeline |
| offline rmse / amp | **drove decisions that flights then reversed, six times** |
| `p/hY` | universal under-commitment, all generations |

---

## 11. Open metric work

1. **Make sense of the disagreement family** — `p/hY` is the strongest term;
   decide whether it becomes a ranking metric and on what sample size.
2. ~~Rebuild vakthros failure clusters~~ — **done 2026-08-28, see §7.**
3. **Implement the proposed floor** (≥100 gated ticks, ≥5 runs), demote `maeY`
   and `divY` with their p-values in the docstring. Numbers-changing: moves 3
   flights in, 9 out.
4. `score_eval.py` should expose `tko_runs` — the actual sample size, currently
   invisible.

---

## 12. Researching — ring-map metrics (opened 2026-09-15)

Hand-marked ring routes (`data/courses_routes/`) give takeovers and
trajectories an **order**: which ring a flight was approaching at every tick.
The first route is `wild_preserve_stalom`, `default` mode, 25 rings, marked on
`g6_wildStalom_default_opt1`, which also records when the human optimal run
passed each ring. Material to work on: six eval flights on that course and mode
(`g6_wildStalom_default_eval1..6`; `g6_baseline`, `g6_default_only`,
`g6_reverse_only`, two each). *As of 2026-09-17:* eval1–10, 17 and 18 on Stalom
default (eval7 onward not in the plan), plus training-course evals on Emberflow,
Vakthros and Uktulut; eval1–17 are pruned at pad 30. Pruning is not compaction:
only `frames.bin` is cut, so every telemetry and sidecar metric is unchanged.

Ideas, owner brainstorm of 2026-09-15. **Status: open, none decided.**

**Where it fails**
1. **Progress at every takeover**: the ring being approached, not a takeover %.
2. **Per-ring difficulty**: takeover rate per ring segment across flights,
   drawn on the route.
3. **Course-intrinsic or model-specific**, per ring: §7's `own%` with ring
   indices instead of coordinate clusters. It extends `takeover_map.py`
   rather than replacing it.

**How good the line is**, against the human optimal run
4. **Split times per segment** on unattended stretches.
5. **Distance from the human racing line per segment.**

**Why it fails**
6. **The 1–3 s before each takeover**: ring visible? two rings? speed, turn
   rate. Sorted into lost detection / wrong ring / terrain / overshoot.
7. **Right-turn bias after detection loss** (owner's review, 2026-09-10): the
   sign of commanded yaw once the current ring drops out.
8. **Behaviour after hand-back**: how soon a second takeover follows; the
   owner saw two-takeover recoveries on `g6_reverse_only`.

**What to train or record next**
9. **Takeover spans as recovery (DAgger) data**, located per ring.
10. **Targeted recording** at the hard segments.

**Offline versus live**
11. **Per-ring offline error against per-ring live takeovers**: does holdout
    prediction error, split by ring, predict where live flights fail?

**Limits.** Ring positions are 2D, so passage is a closest approach and never
confirmed in 3D. There are two flights per model on one course and one mode.
Every flight was rescued by bounded intervention, so progress is rescued
progress; §6 already found whole-race completion uninformative. The detectors
may have seen this course (up to 99 labelled frames), which could account for
part of the owner's "course memory".

### 12.1 First measurements (2026-09-15) — `scripts/ring_eval.py`

Six Stalom-default eval flights (two each of `g6_baseline`, `g6_default_only`,
`g6_reverse_only`) against the 25-ring route. Ring passage is a monotone
DP alignment in 2D, cross-checked with greedy radii of 10–60 yd. It passes the
reference run's 25 rings at their exact recorded times. Reproduced by the
driver.

**Derived metrics, now available per flight:**
- **Ring at each takeover onset**: failure location in route order,
  instead of one takeover %.
- **Per-ring takeover rate** and **`own%` by ring**: course versus model, the
  ring-indexed counterpart of §7.
- **Onset category**: the first rule that holds, in the order speed-loss,
  target ring behind (near/far at 40 yd), ring ahead but undetected,
  wrong-side detection.
- **Held-segment split time** and **distance from the reference line**.
- **Commanded yaw after a stable detection loss** (present ≥ 0.25 s before
  and absent ≥ 0.25 s after).
- **Hand-back to next onset.**

**Findings, measurement only (n = 2 flights per model, one course and mode):**
1. **Failures are course-intrinsic.** Rings 3, 4, 6, 10, 23, 24 take
   takeovers in 5–6 of 6 flights; 8 rings are hit by all three models; `own%`
   by ring is 5–15%, and 0% by cluster. Rings 0, 1, 2, 7, 18, 20, 22 never
   caused one. **Turn sharpness does not track where takeovers happen**
   (ρ ≤ +0.26): the sharpest turn on the route, 97°, is followed by a segment
   with no takeover.
2. **Most onsets happen with the target ring already behind.** In 42 of 65
   the target ring is behind the aircraft (36 far, 6 near). Its closest
   approach was 57–142 yd (median 94.5), and in 33 of 36 the aircraft never
   got within 80% of the ring-to-ring gap. **This is not evidence against
   lost detection.** The classifier tests "behind" before "undetected", so
   42 vs 11 partly reflects rule order: 21 of the 42 had the current ring
   detected less than half the time in the second before closest approach.
3. **Held segments follow the human line**: 3.3–3.6 yd mean deviation, against
   32–38 yd on segments with a takeover. They are 13–27% slower than the
   reference.
4. **No right-turn bias in stable detection losses**: 11/12, 14/10, 15/13
   right/left per model. The owner's eval6 note is not reproduced (stable 6/7).
5. **Offline error does not locate live failures**: per-ring Spearman
   |ρ| ≤ 0.28, permutation p ≥ 0.17, over 25 rings.
6. **Re-takeover in the same ring within 2 s**: reverse-only 3, baseline 2,
   default-only 0.

**Not measurable from this data**: the owner's "course memory" impression.
