# MountNav — improvement roadmap and progress tracker

Created 2026-08-23. **This file tracks in-flight work across parallel paths;
`docs/devlog.md` remains the chronological record of what actually happened
and why.** Every item here should end up as a devlog entry when it's done.
Not to be confused with `docs/ideas.md` (2026-08-06 pre-sequencing parking
lot, mostly VLM/mapping directions, untouched) or `PROJECT.md` (§6 phase
plan, now partly overtaken by the policy work).

Status: `[ ]` todo · `[~]` in progress · `[x]` done · `[?]` needs a decision
· `[!]` blocked

## Where things stand (2026-08-23)

Chunked action policy (behavioral cloning) is the thesis centerpiece. Three
variants exist and fly: **A frame** (pixels only), **B vector** (detections +
telemetry, no pixels), **C hybrid** (both). Clean demonstration batch
run21-25 (holdout run22). **Milestone: the hybrid flew a full course
end-to-end with 4 human corrections** (run21's course - a training course;
holdout-course completion is still the number that counts).

Live character per variant, from real flights: frame = stable, weak yaw;
vector = precise and snappy, yaw addressed; hybrid = snappy but outliers
ruin it, worse than frame when no ring is visible.

---

## P1 — Policy model and loss  *(highest value: this is why yaw is timid)*

- [ ] **P1.1 Replace MSE with a non-hedging loss.** Measured: models emit
  41-68% of human turn amplitude, and that is MSE-optimal given their
  correlation (devlog 2026-08-23 "why yaw is timid"). Rescaling does not
  improve RMSE - the metric rewards timidity. Options in order of cost:
  L1/Huber (one-line, ACT's own choice), quantile regression, discretized
  action bins + cross-entropy (removes mean-hedging entirely). Try on the
  vector variant first - it trains in seconds.
- [ ] **P1.2 Rebalance the hybrid's branches.** The hybrid's yaw stats are
  identical to the frame model's (ratio 0.41, corr 0.437), not the vector's
  (0.68, 0.525) - the 512-wide ResNet branch drowns the 64-wide vector
  branch. Fixes to try: smaller/frozen image branch, lower LR on it,
  dropout on image features, or train the vector head first and add pixels
  after. Directly addresses the user's "take the best parts from both".
- [ ] **P1.3 Output-level combination instead of feature concat.** Blend the
  vector and frame policies' *outputs* (per-axis, or confidence-weighted),
  or split axes (vector owns yaw, frame owns pitch). Cheap, and the live
  evidence says their strengths are separable even though feature-concat
  did not capture that.
- [ ] **P1.4 GRU over the feature/frame history.** `hist8` stacked into an
  MLP *hurt* (0.942-0.959 vs 0.812 single-tick) - the argument for real
  temporal structure rather than more inputs.
- [ ] **P1.5 Execution gain knob** (multiply commanded yaw by ~1/amplitude
  ratio). Stopgap to *test* the hedging hypothesis live; amplifies noise
  too, so not the answer. Note pursuit already has k_p/k_lead for this.

## P2 — Policy inputs

- [~] **P2.1 Feed all detection candidates, not the fused top-1.** Today
  `fuse_detection` picks the single best YOLO box (else the head), so the
  policy never learns disambiguation. `FeatureConfig.topk` exists and the
  cache stores every box; `top3` lost by a thin margin offline (0.872 vs
  0.851) but multi-ring lock-on is a real live failure - decide this
  **live**, not offline. *Prerequisite done 2026-08-23*: nested-box
  de-duplication (`perception/boxes.py`, IoS + 8x size guard) - without it
  one ring ate all three top-k slots and pushed the second ring out.
- [ ] **P2.2 Separate YOLO and head slots** rather than fusing at all
  ("run both detections simultaneously and pass both results" - user).
  *Latency objection removed 2026-08-23*: both detectors on every frame now
  cost ~16.6ms (was ~59ms) after the head's GPU-preprocessing + fp16 fix.
  Training cost is zero - the cache already holds both on every frame.
- [ ] **P2.3 Robust normalization for everything.** `age_s` is z-scored
  against std 0.020 (93.9% of ticks are fresh, longest training gap 0.33s),
  so a 0.5/1/2s live dropout feeds z = +25/+50/+100 into a linear layer -
  the likely cause of "confusement when no ring available, worse than the
  frame model". Fix: bounded/physical scaling (e.g. age/age_cap) plus a
  hard clamp on normalized inputs. **Needs a retrain to take effect.**
- [ ] **P2.4 Telemetry facing-rate as motion state.** Every model loses to
  `repeat_prev` at short horizons because none of them know the agent's own
  current turn rate. Facing-rate comes back from the *game*, so it is the
  legitimate version of that signal (commanded-action history is the
  inertia trap and stays excluded).
- [ ] **P2.5 Re-test ring size** (excluded on the user's live judgement:
  a half-visible ring looks smaller without being farther). Cheap combo axis;
  labels were drawn as full inferred extent, so it may be less corrupted
  than it looks.
- [!] **P2.6 Wall/ground proximity inputs** - blocked: no altitude (z lost),
  no pitch telemetry, no depth. Needs a traversability head (PROJECT.md
  Phase 6) before it can exist.

## P3 — Timing and execution  *(user: "possible breakthrough requirement")*

- [x] **P3.1 Target-shift sweep.** Done 2026-08-23. Policy error is flat
  across shifts while `repeat_prev` collapses - **crossover at shift ~4
  (~84ms)**: below it momentum wins, above it only perception does. Every
  "loses to persistence" verdict was an artifact of measuring at shift 1.
- [ ] **P3.2 Retrain the deployed models at shift 4-6** to match real loop
  latency, and fly them. Direct follow-up of P3.1 and part of the next
  training round below.
- [x] **P3.3 Chunked execution + async re-planning.** Built as
  `mountnav/policy/live_chunked.py` (PROJECT.md D2's two-thread design,
  finally real). Time-integrated playback, new plan restarts at its head,
  exhausted plan commands zero. **Not yet flown.**
- [x] **P3.4 Latency-compensated chunk start** - implemented as the
  `latency_compensate` flag (starts a new plan at the step matching its own
  inference latency). **Not yet flown.**
- [ ] **P3.5 Sidecar gap analysis.** The `policy.jsonl` sidecars from live
  sessions already hold per-tick plans, capture timestamps, inference
  latency and commanded rates; `ticks.jsonl` holds telemetry facing deltas
  as ground truth. Quantifies predicted-vs-actual movement. Data is on disk.
- [ ] **P3.6 Temporal ensembling** (ACT-style): blend overlapping plans from
  consecutive inferences instead of hard-replacing.
- [ ] **P3.7 `plan_tick_s` from data** - store each training set's true mean
  tick dt in checkpoint meta instead of the 0.021 constant.
- [ ] **P3.8 Capture-latency diagnostic** - bound compositor-pipeline
  staleness by comparing addon `seq` gaps against wall-clock grab gaps.

## P4 — Data

- [ ] **P4.1 More clean demonstration runs.** Only 4 training episodes
  (13,104 chunks) - the whole policy rests on them. Recording costs nothing
  but flying time and needs no labeling.
- [ ] **P4.2 A second holdout course.** One holdout course proved fragile
  (the run5 contamination invalidated a full day of conclusions).
- [ ] **P4.3 Two takes of one course** - human-vs-human variance is the
  natural reference the policy's error should be compared against.
- [ ] **P4.4 DAgger recovery data.** The F3 arm/disarm live loop with
  recording on is already a DAgger apparatus: let the policy fly, take over
  on error, and the takeover segments are exactly the recovery data BC
  lacks. The single best answer to compounding error.
- [ ] **P4.5 Reuse the dirty runs as recovery STATES** (not as action
  supervision) - they are the varied-situation coverage a recovery phase
  wants.
- [x] **P4.6 Demonstration-cleanliness acceptance scan** (RMB/LMB hold
  rates per in-race tick) - now standard before any episode enters training.
- [ ] **P4.7 Model-assisted labeling** (approve/decline + fix) - deferred by
  the user; only matters for detector work now, not the policy.
- [ ] **P4.8 `run_control` stays untouched** as the final second-stage test.

## P5 — Evaluation  *(the offline/live gap is itself a thesis finding)*

- [ ] **P5.1 Closed-loop metrics as primary**: course completion, number of
  human corrections, medal time, dismount count. Offline chunk RMSE has now
  failed three times to predict live behavior (YOLO's per-frame table, the
  dirty-vs-optimal wash, the persistence artifact).
- [ ] **P5.2 Temporal-sustain metric for detectors** - nothing measures how
  long a detection survives across consecutive frames, which is exactly
  where YOLO failed live despite winning every per-frame table.
- [ ] **P5.3 Multi-ring disambiguation metric** - how often the detector or
  policy locks onto the wrong ring.
- [ ] **P5.4 Report metrics at the deployment shift**, not shift 1 (P3.1).

## P6 — Perception / detectors

- [x] **P6.21 Skip as a distinct state** - `s` records "deliberately not
  labelled", excluded from training, findable via the review filter. Built
  because the multi-active-ring mode had no honest label available.
- [?] **P6.22 Multi-active-ring mode - PARKED.** All checkpoints live at
  once, all gold. Labelling one `current` encodes a route choice the pixels
  do not contain; labelling the rest `next` contradicts the colour cue. The
  clean answer is probably *all of them are `current`* (which needs the
  one-current invariant relaxed), but it was parked to avoid contradictions
  mid-batch. Skipped frames mark where to resume.
- [x] **P6.23 Coverage-prioritised sampling** - within a section, episodes
  are served least-labelled first, so a long run cannot monopolise the batch
  and coverage stops compounding.

- [x] **P6.17 Two-class detect() filter** - `detect()` steered at the top box
  of ANY class; 3/25 real frames would have flown at the `ring_next` box.
- [x] **P6.18 decision/showcase split** - showcase carries its own weights and
  thresholds, renders full args + latency + IoU-vs-GT, class-coloured boxes.
- [x] **P6.19 Model-assisted labeling** - proposals drawn from the stage's
  YOLO, `a`/`d` accept one into the normal class prompt. Nothing is written
  unprompted; assist auto-disables when the stage has no trained detector.
- [ ] **P6.20 Occlusion/traversability as a policy input** - a predicted
  "how reliable is this detection" signal. Cheaper and more defensible than
  an auxiliary head, and it targets the live failure directly: the policy
  currently has no way to know a detection is untrustworthy.

- [~] **P6.1 Multi-ring disambiguation** - YOLO prefers the next/blue ring
  when both are visible. **User has a theory and wants to drive this.**
  Decided 2026-08-23: **two YOLO classes + two DINO heads** (current /
  next). Two heads are near-free (shared frozen backbone forward, ~0.05ms
  per extra MLP) and let the classes carry independent thresholds. The next
  ring becomes an *input* (where the line goes after this gate), not just a
  distractor to suppress.
- [x] **P6.4 Label schema v2** - `boxes: [{bbox, cls}, ...]`, v1 upgraded on
  read with a derived `bbox` mirror so every v1-era consumer keeps working.
  Class selection (`1`/`2`) + colour-coded overlay in label_view. Unblocked.
- [x] **P6.7 Project stages** (`mountnav/stages.py`, `data/stages.json`) -
  `data/{labels,models,policy_cache}/<stage>/`, no cross-stage fallback,
  stage switcher in the picker, READMEs per directory. `mvp` archived,
  `hybrid` active.
- [x] **P6.8 Section-stratified label sampling** - 70/15/15
  dirty/optimal/clean via `sample_by_section`, holdouts declared per stage
  and excluded from sampling. Verified: a 200-frame batch comes out
  140/30/30 with run20/run4/run22 excluded.
- [x] **P6.9 Labeling scheme decided** - `docs/LABELING.md`: visible-material
  extent, occlusion axis (`clear`/`soft`/`solid`/`ring`/`self`) on every box,
  traversability axis (`open`/`partial`/`blocked`/`unsure`) on `current` only,
  `edge` proximity derived not labeled, small rings deliberately skipped.
- [x] **P6.10 Labeling UX** - LMB = current / RMB = next (class from the
  gesture, no mode to remember), modal two-axis prompt after each box with
  `Enter` for the common case, explicit non-advance, step-wise undo. Built in
  both the batch and timeline screens; 8 prompt tests + 7 schema tests.
- [x] **P6.11 First 30-label review** - done at 41 frames, see devlog
  2026-08-23. Axes perfectly correlated so far; `self` kept (21% of boxes);
  two problems found (`edge` = 0/56, holdouts had no labels by design error).
- [x] **P6.12 Filtered label re-review** (`viewer/label_filter.py` + picker
  panel) - pull up every frame matching a condition and walk it through the
  same editor, so a rule change can be applied backwards.
- [x] **P6.13 Two-class training pipeline** - `scripts/hybrid/` (new,
  stage-aware) alongside a frozen `scripts/mvp/`; shared core in
  `perception/head_training.py`. Each head's negatives include the other
  class's boxes, so `current` is taught to reject `next`.
- [~] **P6.14 Small-data probe** - heads trained on 41 frames
  (`current` 359 positive patches, `next` only 23 = memorization). YOLO
  training. **No usable metrics at this size** - 2 val frames; live eyeball
  only.
- [!] **P6.16 Val batch from the holdout episodes - BLOCKS all measurement.**
  2 val frames exist only by accident (2 of the 11 stray labels landed on
  run4/run22). Until there is a real val set, no dataset size produces a
  number worth quoting. Higher value than more training frames.
- [ ] **P6.15 Label the remaining frames**, plus a separate val batch drawn
  from the holdout episodes.
- [x] **P6.5 Perception latency** - head 50.9ms -> 8.4ms (GPU preprocessing
  + fp16), verified 0/200 detection flips. `scripts/bench_perception.py`.
- [x] **P6.6 Nested-box de-duplication** - `perception/boxes.py`, IoS with
  an 8x size guard so a ring seen *through* a gate is never merged away.
- [x] **P6.2 Raw multi-detection display in label_view** (all YOLO boxes,
  head score field, color-coded, multi-config) - done, see
  `docs/DONE_label_view_detections_tasks.md`.
- [ ] **P6.3 Detector retraining on the clean batch** - the detectors were
  trained before run21-25 existed; those frames are unlabeled and cover new
  courses. 1582 labels exist on run1-20, **zero on run21-25**. Folds into
  the two-class relabel (P6.4) rather than being a separate pass.

## P7 — Thesis and writing

- [ ] **P7.1 The ablation grid IS the novelty defense** (user's ladder:
  "combination fed into a newly created model - must be thoroughly
  described, compared, defended"): A/B/C variants, input-modality
  ablations, horizon sweep, target-shift sweep, data-quality ablation,
  loss comparison.
- [ ] **P7.2 Write up the offline/closed-loop metric gap** as a
  methodological contribution - three independent instances now.
- [ ] **P7.3 Prior-art framing**: action chunking (ACT/ALOHA ~2023) cited
  honestly; novelty claimed in the input fusion, the latency motivation,
  and the domain.
- [ ] **P7.4 Data-quality ablation** (optimal vs dirty demonstrations) -
  live-confirmed that BC copies demonstration quality faithfully.
- [ ] **P7.5 Deadlines**: supervisor show 2026-08-26, real demo 2026-08-28.

---

## Next training round — the recipe

Combine the four changes that today's measurements each independently
justify, then fly and compare against the current checkpoints:

1. **L1 (or discretized) loss** instead of MSE — P1.1, the yaw fix.
2. **`--target-shift 4`** — P3.2, matches real loop latency.
3. **Robust/clamped normalization** — P2.3, kills the age blowup.
4. **`--topk 3`** — P2.1, gives the policy the multi-ring problem to learn.

Train all three variants (frame/vector/hybrid) under the same settings so
the comparison stays honest, keep every checkpoint's `meta` provenance, and
judge the result **live plus at deployment shift**, not by shift-1 RMSE.
