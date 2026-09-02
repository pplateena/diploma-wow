# MountNav — handover bridge

**What this is.** A one-way transfer from the engineering work to whoever builds
the narrative: slides, a written defense, a live demo script, and eventually the
diploma text. It is written for a reader who has full access to this repository
and its data and **can re-verify anything**, but who **cannot ask the engineering
side questions**. Whatever is not written here is lost.

**How to read it.** Every claim carries a **label** and a **re-verification
pointer**. Nothing has been pruned for being weak — n=1 results, unverified
claims, superseded findings and outright contradictions are all present and
marked as such. Selecting what earns a slide is the narrative stage's job, not
this document's. A claim omitted here is a claim the owner never gets to
consider.

Labels used:

- `verified` — I re-derived it from code or artifacts during this pass
- `n=1` — a single flight or single measurement
- `unverified` — plausible, documented, but no measurement found
- `devlog-sourced, not re-derived` — in the written record; I did not reproduce it
- `superseded by X` / `contradicted by Y` — later evidence changed or reversed it

**Precedence rule used throughout**: what the code does now > what the artifacts
on disk measure > what the documents say happened. Where those three disagree,
the disagreement is reported rather than resolved.

**What the system is, current-tense.** A vision-based agent that flies World of
Warcraft skyriding races. Screen pixels in, mouse and keyboard out. A detection
stack (YOLO + a trained head over frozen DINOv2) locates the next checkpoint
ring; a behaviour-cloned chunked action policy turns detections plus telemetry
into steering; a four-rule deterministic controller manages speed abilities.
Runs live at 40–46 Hz on an RTX 3070 under GNOME Wayland with the game in
Wine/Proton. 1,070 passing tests.

---

# The constraint envelope — read this before anything else

Every design decision in this project is defensible **given this frame**, and
several look arbitrary without it. State it early in any narrative.

| constraint | value |
|---|---|
| people | **one** — solo developer, who is also the pilot, the labeller and the only rater |
| compute | **one RTX 3070, 8 GB** — shared between YOLO, DINOv2 and policy training |
| time | roughly **four weeks** (2026-08-01 → 2026-08-27) |
| simulator | **none** — every experiment costs a real flight in a real game with a human at the stick |
| target system | a **commercial game with no external API**, no mod interface for control, no headless mode |
| platform | **GNOME Wayland**, which blocks `mss` screen capture and X11 input APIs outright |
| data rate | **~6 MB/frame** at 40–46 Hz — roughly 25 GB per 100-second flight |

**What each constraint forced:**

- **No simulator → n=1 everywhere.** Flights are the scarce resource. This is
  the root cause of the project's weakest methodological property and of its
  most interesting one (T9, T11, T12).
- **No API → telemetry through the video frame** (T10). Ground truth had to
  arrive through the same sensor as the observation because there was no other
  channel that would stay synchronised with the frame it described.
- **Wayland → portal capture and raw `evdev`/`uinput`** (T17), including the
  silent-failure war story.
- **6 MB/frame → the entire data infrastructure** (T18). Compaction, the frame
  cache, and stage-2-raw storage all exist because the data does not fit.
- **One GPU → frozen backbone plus small heads** (D1), not end-to-end training.
- **One rater → free-text notes as primary evidence** (T12), with no
  inter-rater reliability available even in principle.

---

# Glossary — project-specific meanings

These terms are used throughout this document and across the repository. Several
**collide with common meanings**; those are marked ⚠.

| term | meaning here |
|---|---|
| **tick** | one iteration of the control loop: capture → decode telemetry → detect → track → steer → actuate. Runs at 40–46 Hz measured. Not a game tick. |
| **episode** | one recorded session, stored as a directory: `frames.bin` (flat memmap), `ticks.jsonl` (one JSON `Tick` per line), `manifest.json` (written at close). Every recording path writes this same format. |
| **chunk** | the policy's output unit — a sequence of `(dyaw, dpitch)` for the next H ticks, predicted in one shot. Also the training sample unit. From the ACT/ALOHA "action chunking" line. |
| **horizon (H)** | how many ticks a chunk covers. 8 by default; 4 tested. ⚠ Changing it changes the `repeat_prev` baseline, so raw rmse is **not** comparable across horizons. |
| **`target_shift`** | offset between the observation tick and the first predicted tick. Default 1. |
| **gate** | the mechanism that multiplies the image input by a factor derived from detection state: `img * (1 - (1-alpha) * present)`. Lets the policy fall back to pixels when detection fails. |
| **alpha (α)** | the gate **floor** — how much image survives when a ring *is* detected. 0.10 = 10% always passes. Values used: 0.0, 0.05, 0.10. |
| **tau (τ)** | the gate **ramp** — decay constant in `@cur.recency:tau = exp(-age/tau)`. Controls how fast pixels come back after detection is lost. Values used: 0.10, 0.30. |
| **`recency`** | a derived column, `exp(-age/tau)`, turning binary presence into a continuous ramp with no model code. |
| **takeover** | ⚠ **the human grabbing the stick** — holding LMB during a policy flight to rescue it. Nothing to do with the ML sense of "handover". `takeover%` is the fraction of ticks under human control, and **it measures the operator** (T12). |
| **`own%`** | the share of a model's takeovers occurring at places **no other model** needed help with. ≈0 almost everywhere — the same spots defeat every model (T19). |
| **commit** | ⚠ **a derived smoothness metric**, `mean(abs(yaw)) / yaw-reversals-per-second`. Higher = more decisive steering. **Not a git commit.** |
| **`yawrev/s`** | sign changes of commanded yaw per second, ignoring a deadband. ⚠ Substantially an *executor* metric, not a policy metric (T13). |
| **glide / glide_speed** | the mount's airspeed while skyriding. `is_gliding` false means grounded or falling. |
| **DAgger** | Dataset Aggregation — training on human corrections recorded *during* policy flights, so the model sees states its own errors produce. Implemented via `require_source="human"`, which is a **source** filter, not a takeover filter (T8). |
| **`seq`** | ⚠ the **capture counter** from the telemetry strip — **not** a frame index. The join key everywhere. Wraps at 65535. `seq = -1` is a deliberate sentinel for a failed decode, never a valid key. |
| **sentinel** | the `seq = -1` value marking a telemetry decode failure. Documented and intentional; joins must exclude it rather than guess. |
| **section** | a label on an episode saying what kind of data it is: `clean`, `clean-optimal`, `clean-bad`, `dirty`, `optimal`, `eval`, `dagger`, `takeover`, `manual`, `control`. The axis `--sections` filters on. ⚠ Historically **inverted** — `optimal` was the worst flying (T8). |
| **stage** | a generation of artifacts: `data/{labels,models,policy_cache}/<stage>/`. `mvp` archived, `hybrid` active. **No cross-stage fallback** by design. |
| **variant** | a named set of detection selection parameters, e.g. `density_lb050_p098_pk050_cur020_nex040`. The name encodes the params but not reversibly, so `meta.json` must accompany it. |
| **plan** | `course_plan_gen5.json` — the registry mapping each episode to its course, mount, section and kind. The recorder writes it; the trainer reads it. An episode absent from it has no section and is refused. |
| **holdout** | data withheld from training for evaluation. Two mechanisms: whole-episode, and **contiguous segment** (a slice of each episode, gen5). |
| **purge** | when using a segment holdout, the training chunks dropped near the segment boundary so no training chunk shares a tick with a holdout chunk. Width = `horizon + target_shift` = 9 ticks. |
| **compaction** | discarding frames from a recorded episode while keeping the parts that matter (takeover stretches, or labelled frames). Renumbers frames, which is why `seq` is the join key. |
| **driver** | ⚠ **the one LLM conversation** holding project-direction decisions (T21). Not a device driver. |
| **`FIELDS_SHA`** | content hash of the telemetry strip layout, so an encoding change cannot go unrecorded. Currently `2ab4bd9c968b`. |
| **`amp_yaw`** | predicted yaw std / human yaw std on the holdout. Sign-agnostic. Intended to detect "mean collapse" — a policy that hedges toward zero. ⚠ Repeatedly failed to predict flight outcome (T9). |
| **`repeat_prev`** | a baseline predictor that repeats the previous action. ⚠ Its rmse **moves with horizon**, so cross-horizon rmse comparison is invalid. |

---

# The spine: one finding, surfacing three times

This is the project's most defensible intellectual claim, and it is currently
scattered across three threads that were investigated separately. It should be
the backbone of the defense.

**Per-frame and offline quality do not predict task completion, and the
evaluation measured the wrong thing.** The same finding appears independently
in perception, in execution, and in policy selection:

1. **Perception (T2).** YOLO won every per-frame metric and could not pass a
   route. The holdout measured localisation; completing a race requires
   temporal sustain and multi-ring disambiguation, which nothing measured.
2. **Execution (T13).** Swapping single-step for chunked+ensemble on the *same
   checkpoint* moved yaw reversals 2.80 → 1.02 — larger than every model-side
   effect measured that week — while race time was unchanged and takeover got
   *worse*. The metric everyone was ranking models on was substantially an
   executor metric.
3. **Policy selection (T9).** Offline `rmse` and `amp_yaw` failed to rank
   models against flight outcomes on repeated occasions, including a case where
   the model that was worse on *both* offline metrics flew better on every
   command-stream metric.

The three are not three lessons. They are one lesson about imitation learning
in a domain where the proxy is cheap and the real measurement is expensive:
**the proxy was optimised, the proxy improved, and the task did not.**

The honest form of the claim for a viva is narrower than "offline metrics are
useless": *in this task, with these metrics and this sample size, offline
ranking did not transfer, and we have documented instances rather than a
controlled study of why.*

---

# Chronology

Time-ordered, because the pivots only make sense in sequence and "we found X,
which forced Y" is the shape a defense takes. Dates are from git commit dates
and dated markers in `docs/devlog.md`.

**A sourcing caveat:** the devlog's early entries are titled by phase
(`## Phase 0 — 2026…`) rather than by date, and only entries from 2026-08-24
onward carry `## YYYY-MM-DD` headers. Dates before 08-24 are taken from git
commit dates and inline dated markers, which are reliable for *when code
landed* but less precise for *when a decision was taken*. Where the two could
disagree I have used git.

| date | event | kind |
|---|---|---|
| **2026-08-01** | Initial commit | — |
| **2026-08-02** | **Phase 0** — telemetry addon, decoder, capture pipeline. Telemetry-through-the-frame established (T10). | foundation |
| 2026-08-03 | Capture/decode round-trip work | |
| **2026-08-06** | **Phase 1** — recorder, human input capture, episode viewer, race telemetry. The episode format is frozen here. | foundation |
| **2026-08-07** | **Phase 2** — replay reader. **Phase 3** — loop skeleton, Stage 0 perception, offline scoring, **replay-only**. `pursuit.py` built here and **never flown live** (T2). Labelling tool switches from point clicks to bounding boxes. | foundation |
| **2026-08-08** | `DinoRingDetector` — frozen DINOv2 + nearest-centroid, GPU-accelerated. Classical CV ceiling declared reached. | **pivot: hand-tuned CV → learned features** |
| 2026-08-16 | Repo cleanup, persistent tooling, merged labeler/viewer | tooling |
| **2026-08-17** | Ground-truth fix + recorder UI. First live test of the recorder. | |
| 2026-08-18 | Trained head work; size error fixed; MlpHead tried and recorded as a **negative result** | |
| **2026-08-21** | Trained head over frozen DINOv2 beats nearest-centroid. **YOLO comparison at supervisor's direction.** Gold/blue label split found to be a bug and fixed. The udev `EV_REL` silent-failure incident (T17). | **pivot: detector architecture contested** |
| **2026-08-22** | **Live actuator lands** — first real keystrokes. **`FallbackDetector`** (T1). **THESIS DIRECTION SETTLED: chunked action policy.** YOLO's live failure recorded: wins per-frame metrics, cannot pass a route (T2). | **MAJOR PIVOT** |
| **2026-08-23** | Two-class (`current`/`next`) labelling; `mvp` stage frozen; heavy labelling round | **pivot: single-class → two-class perception** |
| 2026-08-24 | Policy infrastructure; first chunked policies; DAgger rounds begin | |
| **2026-08-25** | v1 policy generation (`policy_fac_gateany_a01`); gate profiles explored; stage partitioning | |
| **2026-08-26** | **perception_v2 rewrite** — four-stage `Frame→Observation→Decision→Detection`, stage 2 stored raw (T16). gen2 and gen3 policy generations. **The executor-dominance measurement (T13).** `ensemble_decay` confound found by diffing manifests. Split-glide columns. | **MAJOR PIVOT: perception rearchitected** |
| **2026-08-27 (early)** | **Speed rule** designed and built — deliberate non-learning (T14). Ability actuation: the actuator could not send a keystroke until this point. gen4 (`g4_a010_t10`). | **pivot: abilities become deterministic — D3 inverts** |
| **2026-08-27 (mid)** | **THE DATASET AUDIT** — 40.5% of the training set outside the rules; section labels inverted; `run5` in the holdout (T8). Compaction: 537 GiB + 257.6 GiB freed (T18). | **MAJOR PIVOT: dataset invalidated** |
| **2026-08-27 (late)** | **gen5 rebuild** — 9 fresh runs in ~90 minutes, `scripts/gen5/` pipeline, composition guard, segment holdout with purge. Three gates trained and flown. `clean-bad` finding (T8). `g5_optonly` control. | **rebuild** |
| **2026-08-27** | Catch-up commit `7889850` after a maintenance gap — 236 files. `g5_bigdata` and `g5_gen3clean` trained, **unflown**. | |

## The pivot chain, stated as a causal sequence

This is the shape a defense wants:

1. **Classical CV hit a ceiling** → frozen DINOv2 features (08-08).
2. **YOLO won per-frame metrics but could not pass a route** → the realisation
   that per-frame evaluation measured the wrong thing, and that detection alone
   was insufficient (08-21/22).
3. **Human deltas are motor-program slices, not per-tick decisions** →
   per-tick regression is the wrong target → **chunked action policy** (08-22).
4. **Detection blackouts cover ~43% of frames** → pixels must stay in the model
   → the gate, with alpha and tau (08-25/26).
5. **The executor turned out to dominate the metric** → cross-generation
   rankings were reading the executor, not the model (08-26).
6. **Demonstrations contradict themselves about abilities** → do not learn them
   → a deterministic rule (08-27).
7. **The training set was 40.5% data the rules excluded** → the whole dataset
   is suspect → **rebuild from scratch** (08-27).
8. **Deliberate-failure recordings carried 6,128 anti-demonstration frames** →
   commitment collapsed → the recovery-only filter, **still unbuilt** (08-27).

Steps 2, 5 and 8 are the three faces of the spine.

---

# T1 — ViT + YOLO combined for detection

**The claim.** Combining a YOLO detector with a trained head over a frozen
DINOv2 backbone beats either alone, by using each one's actual strength.

**The design, verified.** `FallbackDetector` tries one detector and falls back
to a second only when the first finds nothing. Its docstring states the
rationale: *"YOLO is precise when it fires but has lower recall on hard frames
(occlusion, unusual lighting); the DINO trained head is worse on position/size
but catches more of those hard cases. 'Use YOLO when it works, trained head
when it doesn't' combines each one's actual strength instead of picking one
detector to be wrong about."* It is deliberately generic over the `Detector`
protocol — it composes any two, including nesting.

**Label: `verified` as a design and as the adopted live configuration;
`unverified` as a quantitative claim.**

**This is the weakest-evidenced thread in the list.** I found no measurement
isolating `FallbackDetector` against either detector alone. The combination was
adopted on live judgement, not on a number. If the narrative wants "the
combination bought us X", **X does not currently exist** and would need to be
measured — which is cheap, since it is an offline replay over recorded
episodes.

**Re-verify:** `sed -n '1,20p' src/mountnav/perception/fallback.py`;
`src/mountnav/viewer/detector_config.py` for how it is constructed live.

**Alternatives rejected:** picking one detector. The stated reason is that
either choice is wrong in a different regime — YOLO on hard frames, DINO on
position/size.

**Limits:** no ablation; adoption rests on the operator's live impression
across the 2026-08-21 sessions.

---

# T2 — "Detection alone is insufficient, proved by pure pursuit failing"

**This thread's original framing is not supported. The evidence supports a
stronger and differently-shaped claim.**

## The original framing

*Detection alone cannot complete a course, and we proved it by building a
deterministic pure-pursuit controller on top of the detector and watching it
fail.*

## Why the evidence does not support it

**Pure pursuit never flew.** No recorded episode contains an `Action` with
`source == "cv_baseline"`, which is the only tag the pursuit live path emits.
`live_session.py:143` is the sole emitter. I scanned every episode's
`ticks.jsonl`.

**Label: `contradicted by artifacts`.**

**Re-verify:**
```bash
for d in data/episodes/*/; do
  head -50 "$d/ticks.jsonl" 2>/dev/null | grep -q '"source":"cv_baseline"' && echo "$d"
done          # → empty
grep -n 'cv_baseline' src/mountnav/actuation/live_session.py   # → line 143 only
```

Pure pursuit was built (`src/mountnav/planning/pursuit.py`, 2026-08-07), used in
offline replay scoring, and never flown against the game. PROJECT.md §6 Phase 3
is explicit that the loop was **replay-only**.

## What the evidence does support

Two separate findings, both stronger:

**(a) YOLO won per-frame metrics and failed the live task.** From the
2026-08-22 direction entry, recording the operator's live testing: *"YOLO
cannot sustain a detection across consecutive frames for the required duration,
conflicts badly when 2+ rings are on screen, and fails hardest in situations
absent from the label distribution (most visible on the never-labeled
`run_control`) — it cannot pass a route on its own."* The DINO heads, with
*much worse* per-frame numbers, were more stable live.

**Label: `devlog-sourced, not re-derived`; `n=informal` — single operator,
and the devlog itself notes the recordings of these failures "exist but are
noisy" and a cleaner re-record was planned that I did not find.**

**(b) The evaluation measured the wrong thing.** Verbatim, and flagged in the
devlog as load-bearing: *"the current holdout evaluation measures per-frame
localization only — nothing measures temporal sustain or multi-ring
disambiguation, which are what completing a race actually requires."*

**Label: `verified` as a statement about what the metrics compute.**

**Re-verify:** `sed -n '2447,2470p' docs/devlog.md`

## The actual reason the project moved to a learned policy

Not "pursuit failed". Two reasons, both recorded in D3 (PROJECT.md:121–140) and
the 2026-08-22 entry:

1. **The data is not per-tick decisions.** *"A human processes a frame, sets a
   requirement, then executes a motor program — a sequence of inputs over the
   next several hundred ms — open-loop."* So per-tick mouse deltas in
   recordings are *slices of one motor program*. Regressing "frame at tick t →
   delta at tick t" forces the model to learn a mapping the human never
   computed, with phase-dependent targets: the same visual situation yields
   wildly different instantaneous deltas depending on where in the turn you are.
2. **The live loop needs it.** Capture + inference + injection latency means a
   single-step action always lands in a world that has moved past the frame
   that justified it. A chunk keeps the actuator busy with the tail of the
   current prediction while the next inference is in flight.

**Recommendation for the narrative.** Drop the pure-pursuit framing entirely —
it will not survive a "show me that experiment" question. Use (a) + (b) + the
motor-program argument. That chain is defensible and is a better story: the
simple thing was not merely worse, it was *measured wrong*, and the fix
required changing what was being predicted, not just how well.

**Limits:** (a) rests on operator judgement with no temporal metric ever built.
The project never produced a per-frame-quality → task-completion correlation,
which is precisely the number this thread would want.

---

# T3 — The policy: frame + vector features → moves

**The claim.** The policy consumes a gated image plus an 18-column feature
vector and emits a chunk of future actions.

**Verified structure.** Every g3/g5 checkpoint carries an 18-column
`feature_spec`, horizon 8 (or 4 in the h4 variants), history 1. Output is a
chunk of `(dyaw, dpitch)` for the next H ticks. Ground-truth chunks are a pure
slicing operation over data that already exists — every episode stores every
tick's raw input counts, and the 0.1253°/count calibration constant makes them
physical degrees. **Zero labelling required**, which is why this direction was
chosen under time pressure: the one real bottleneck (the operator's hands) does
not apply to it.

**Label: `verified` (structure); the zero-labelling rationale is
`devlog-sourced`.**

**Re-verify:**
```bash
.venv/bin/python -c "
import torch;m=torch.load('data/models/hybrid/policies/g5_pass.pt',map_location='cpu',weights_only=False)['meta']
print(m['feature_spec']['columns'], m['horizon'])"
```

**Alternatives rejected:** per-tick regression (see T2); end-to-end pixels→control
(D1: dataset is ~10^5 frames from a handful of courses, far too few).

---

# T4 — Vector input design

**The claim.** Detection output + `glide_speed` + facing-derived terms are the
safest, most precise and most tweakable signal set.

**The 18 columns, verified present in every g3/g5 checkpoint:**

```
cur.uv.0  cur.uv.1  cur.present        ring position + presence, current
nxt.uv.0  nxt.uv.1  nxt.present        ring position + presence, next
telem.glide_speed  telem.is_gliding  telem.is_falling
@facing_rate  @facing_delta:0.50      turn rate, and change over 0.5 s
@cur.log_age  @cur.last_size  @cur.seen    staleness / size / ever-seen
@cur.recency:<tau>  @nxt.recency:<tau>     the gate columns
@glide_decel  @boost
```

**Label: `verified` (composition). The "safest/most precise/most tweakable"
justification is a design argument, `unverified` as a comparative claim** — no
ablation removing the telemetry columns against a detection-only vector was
found.

**Re-verify:** as T3.

**Design properties worth defending:**

- **Columns are paths** (`cur.uv.0`), and `@`-prefixed columns are *derived*
  with per-column state. A parametrised derived column uses `:` —
  `@cur.recency:0.30`. This means a feature change is a string change, not a
  code change.
- **`@<cls>.recency:<tau>` = `exp(-age/tau)`** turns a binary present/absent
  switch into a continuous ramp **with no model code at all**. That is the
  mechanism behind T5's gate.
- Derived columns carry their own state, so the vector builder is sequential —
  which is why compaction is dangerous for it and why `--pad` exists.

**Limits:** the set was designed, not searched. No measurement establishes that
dropping any single column hurts.

---

# T5 — Frame input deliberately retained, gated by alpha and tau

**The claim.** Pixels were kept in the model rather than reduced to detections,
but gated: `img * (1 - (1-alpha) * present)`.

**The two knobs, and what each is:**

- **alpha is the FLOOR** — how much image survives when a ring *is* detected.
  `alpha=0.10` means 10% of the image passes through at all times; `alpha=0.0`
  means pixels are fully suppressed whenever a detection exists.
- **tau is the RAMP** — the decay constant in `@cur.recency:tau = exp(-age/tau)`.
  It controls how fast the gate reopens after a detection is lost. Short tau
  hands pixels back sooner during a blackout.

**Label: `verified` (mechanism, and the values used in every checkpoint).**

**Re-verify:**
```bash
.venv/bin/python -c "
import torch
for n in ('g3_pass_split','g3_a005_split','g4_a010_t10','g5_pass'):
    m=torch.load(f'data/models/hybrid/policies/{n}.pt',map_location='cpu',weights_only=False)['meta']
    print(n, 'alpha',m['gate_alpha'], [c for c in m['feature_spec']['columns'] if 'recency' in c])"
```

**Values explored:** alpha ∈ {0.0, 0.05, 0.10}; tau ∈ {0.10, 0.30}.

**The measured gate behaviour** (devlog 2026-08-26): the binary `any` gate frees
pixels on **51.3%** of policy-flight frames; the sliding gate at tau=0.30 on
**14.5%**, converting a 0.9-magnitude swing occurring 5×/second into 0.79
jumps/second. `devlog-sourced, not re-derived.`

**Why pixels were kept at all** — the detection blackout data: v2 hands **43.3%
of all frames** to the image branch under a current-only gate, and the current
ring is detected on only 46.5% of policy-flight frames. If pixels were removed,
the policy would be blind for nearly half of every flight.
`devlog-sourced, not re-derived.`

**Alternatives rejected:** detections-only (blind during blackouts); ungated
pixels (the image branch dominates and the detection is wasted).

**Contested result — see T9.** The alpha/tau ranking is *not* settled:

| model | alpha | tau | holdout rmse | amp_yaw |
|---|---|---|---|---|
| `g5_pass` | 0.10 | 0.30 | 0.7303 | 0.4396 |
| `g5_a005` | 0.05 | 0.10 | 0.7322 | 0.4450 |
| `g5_a010t10` | 0.10 | 0.10 | 0.7319 | 0.4474 |

Offline ordered them `a010t10 > a005 > pass`. **Live, `g5_pass` beat
`g5_a010t10`** — 10.5% vs 12.7% takeover, commit 22.2 vs 16.7. The same
ordering had been measured on the contaminated gen4 set and acted on; clean
data reproduced the ordering without redeeming it.
**Label: `contradicted by flight`, `n=1` per arm.**

---

# T6 — Actuation as ACT/ALOHA-style chunked action

**The claim.** The policy predicts a chunk of H future actions; an executor
blends overlapping chunks with exponential weighting; several pivots followed.

**Prior art, named honestly in the record.** The devlog states plainly that this
is what recent imitation-learning literature calls *action chunking* (the
ACT / ALOHA line, ~2023, where it was the change that made behavioural cloning
work on real robot hardware, and whose "temporal ensembling" is the same
mechanism). It records **independent arrival with a different motivation** —
live-loop latency and intermittent human control in a game, rather than robot
hardware — and places it on the owner's own novelty ladder at *"combination fed
into a newly created model — good, must be thoroughly compared and defended"*,
with the explicit note that **the defense IS the ablation grid**.

**Label: `verified` that this is the recorded position. `partially executed` as
a plan** — the promised grid was horizon sweep + sequence-vs-compound +
input-modality ablations + action-input ablation. The horizon sweep exists
(h4 vs h8); I did not find a sequence-vs-compound comparison.

**Re-verify:** `sed -n '2495,2515p' docs/devlog.md`

**The pivot chain:**

- **Horizon (step count)**: h8 default, h4 tested. `g2_pass_h4` posts the
  highest `amp_yaw` of the entire old generation (0.3838). `g3_pass_split_h4`
  flew badly. **Important trap: `repeat_prev` baseline rmse moves with horizon**
  (1.502 / 1.159 / 0.837 at h8/h4/h2), so **raw rmse is not comparable across
  horizons** — a comparison made on this basis was retracted.
  `label: verified as a trap; the h4-vs-h8 verdict is n=1 and confounded.`
- **`target_shift`**: default 1 tick. Chunk targets are
  `ticks[t+target_shift : t+target_shift+horizon]`.
- **Ensemble decay**: `w = exp(-decay*i)`; lower decay blends more plans.
  **This silently differed between generations — 1.0 in ev2/ev3, 0.3 in ev4 —
  and invalidated a cross-generation comparison until caught by diffing
  manifests.** Held at 0.3 since. `label: verified as an incident.`
- **The speed rule** — see T14.

**Limits:** most executor settings were changed one at a time but rarely with a
matched control flight; the one clean control is T13.

---

# T7 — Infrastructure as the main driver

**The claim.** The infrastructure is arguably the project's most important
architectural contribution, not scaffolding around the "real" ML work.

**The intellectual content is T15 (provenance).** What makes this a contribution
rather than plumbing is that every piece of infrastructure exists because a
specific question became unanswerable. See T15 for the failure shape and the
countermeasures.

**The concrete inventory, verified on disk:**

| piece | what it does | where |
|---|---|---|
| tick contract | one loop body: capture → decode → detect → track → steer → actuate, identical live and replay | `mountnav/loop/replay_driver.py`, `mountnav/actuation/live_session.py` |
| `Detector` protocol | one method `detect(Frame) -> Perception`; 5 implementations + a composer | `mountnav/perception/base.py` |
| single construction point | `build_detector` turns a config dict into a detector — same code for offline viewer, live CLI, live UI | `mountnav/viewer/detector_config.py` |
| frozen schemas | `Frame`, `Perception`, `NavTarget`, `Action`, `Tick`, `Telemetry` — changing a field is a breaking change to the episode format | `mountnav/schemas.py` |
| episode format | one directory: `frames.bin` (memmap), `ticks.jsonl` (crash-durable), `manifest.json` (written at close) | `mountnav/recorder/writer.py` |
| stage partitioning | `data/{labels,models,policy_cache}/<stage>/`, **no cross-stage fallback** | `mountnav/stages.py` |

**The property that matters:** because live and replay share the tick contract,
**the entire system was developed and evaluated in replay before a single
keystroke was ever sent.** That is D5's stated purpose and it held.

**Label: `verified` (all paths exist and are the ones in use).**

**Re-verify:** `.venv/bin/python -m pytest -q` → 1070 passed;
`grep -n "class Detector" src/mountnav/perception/base.py`

**Limits:** "most important contribution" is a judgement, not a measurement.
What can be defended is that the infrastructure caught specific errors — those
are enumerated in T15 and T21.

---

# T8 — Dataset: DAgger, the poisoning discovery, the generations

## DAgger, arrived at semi-independently

The project recorded human takeover corrections during policy flights and
trained on them, then found the name. `DAGGER_PROTOCOL.md` exists. The
mechanism guarantee is `require_source="human"` in `collect_samples` — a
**source** filter, which coincides with a takeover filter only when a policy is
flying.

**Label: `verified` (the filter exists and is load-bearing).**

**This subtlety caused a real failure — see the `clean-bad` section below.**

## The poisoning discovery

**The claim.** 40.5% of the g3/g4 training set was data the project's own rules
excluded, and the section labels were inverted.

**Verified composition** of the 51,880-chunk training set:

```
clean     14,566  28.1%   ALLOWED      dirty     14,503  28.0%   NOT ALLOWED
eval      14,233  27.4%   ALLOWED      optimal    4,108   7.9%   NOT ALLOWED
dagger     1,597   3.1%   ALLOWED      manual     1,250   2.4%   NOT ALLOWED
takeover     493   1.0%   ALLOWED      control    1,130   2.2%   NOT ALLOWED
                                       ------------------------------------
                                       contamination 20,991 = 40.46%
```

**The mechanism.** `--sections clean` filtered `discover_episodes`, but
`--add-episodes` and `--holdout` appended **with no section check**:

```python
for name in args.add_episodes or []:
    if p not in episodes:
        episodes.append(p)          # no section filter
```

Arithmetic closes exactly: 98 plan rows, 11 reachable via `--sections clean`,
83 via `--add-episodes` + 4 via `--holdout` = 87.

**The labels were inverted.** Ability presses per race by section:

| section | runs | presses/race |
|---|---|---|
| `optimal` | run1–run5 | **30.4** |
| `dirty` | run6–run20 | 17.2 |
| `clean` | run21–run31 | **4.3** |

By the operator's own standard — 2–10 presses is a good pilot, 40–60 is someone
who does not know the route — **the pool named `optimal` was the worst flying in
the dataset, and it was labelled as the thing to imitate.**

**Label: `verified`.**

**Re-verify:**
```bash
.venv/bin/python scripts/gen5/train_policy_gen5.py --dry-run \
  --detections density_lb050_p098_pk050_cur020_nex040 --holdout-fraction 0.2 \
  --sections clean-optimal clean-bad clean eval dagger takeover
# presses/race: iterate data/episodes/run*/ticks.jsonl counting action.ability != "none"
```

**The holdout was contaminated too** — it contained `run5`, a 30.4-presses/race
run. Every offline rmse and amp_yaw figure from that era was scored partly
against data now classified unusable.

**The fix, verified working:** the gen5 trainer assembles all three doors into a
union and runs the section check **last over that union**, so no door can
bypass it and a fourth door added later is covered by construction.

```bash
.venv/bin/python scripts/gen5/train_policy_gen5.py --dry-run \
  --detections density_lb050_p098_pk050_cur020_nex040 --holdout run5   # → exit 1
```

## The gen5 dataset

9 fresh runs, 3 courses (wild / river / vakthros), 2 `clean-optimal` +
1 `clean-bad` each, 25,583 frames, speed rule active throughout.

**Verified per-episode:** frames == ticks == `manifest.n_frames` on all nine;
telemetry decoded 100%; `in_race` gate opened and closed on the right edges;
`speed_config` in every manifest.

## The `clean-bad` finding

**The claim.** Recording deliberate failures poisoned the model.

**Verified split** of the three `*_bad1` runs by the LMB recovery marker:

| run | ticks | recovery (LMB held) | entry (no LMB) |
|---|---|---|---|
| `g5_wild_bad1` | 2,918 | 1,449 | 1,469 |
| `g5_river_bad1` | 4,104 | 2,150 | 1,954 |
| `g5_vak_bad1` | 4,116 | 1,411 | **2,705** |
| **total** | 11,138 | **5,010** | **6,128** |

**6,128 frames — 55% of the bad runs, 24% of all training — are the operator
deliberately flying wrong with the ring in view, carrying `state="VISIBLE"`.**
Behaviour cloning cannot know those frames are ironic: in the same visual state
the optimal runs say "turn toward the ring" and these say "don't".

`clean-bad` was **5,396 of 11,023 chunks = 49%** of `g5_pass`'s training set.

**Why the DAgger filter did not catch it:** `require_source="human"` is a
*source* filter. The `clean-bad` runs are human-flown end to end, so all their
ticks pass as `"human"`. **There was never a filter that could see the
difference** between a corrective action and a deliberate error.

**Label: `verified` (the split); the causal claim is `n=1` and
`contested — see Unresolved disagreements`.**

**Re-verify:**
```bash
.venv/bin/python -c "
from mountnav.recorder.writer import read_episode
for e in ('g5_wild_bad1','g5_river_bad1','g5_vak_bad1'):
    _m,_f,t=read_episode(f'data/episodes/{e}')
    r=sum(1 for x in t if x.action.mouse_left); print(e,len(t),r,len(t)-r)"
```

**The unbuilt fix:** keep the 5,010 LMB-marked ticks, drop the 6,128 entry
frames. The marking already exists in `Action.mouse_left` / `state="TAKEOVER"`;
the trainer has no per-tick filter. `extract_chunks` cannot currently express it.

---

# T9 — Metrics as the academic core

**The claim.** Offline and online measurements disagreed repeatedly, and that
disagreement is the project's central methodological result.

**Label: `verified` as a set of documented instances. The count of "six" is a
running tally across rounds, not a single measurement — present it that way.**

**The sharpest single instance**, fully verified:

| model | train chunks | holdout rmse | amp_yaw | live outcome |
|---|---|---|---|---|
| `g5_pass` | 11,023 | **0.7303** | **0.4396** | 10.5% takeover, commit 22.2 |
| `g5_optonly` | 5,627 | 0.7497 | 0.4374 | 17.9% takeover, **commit 33.2** |

`g5_optonly` is **worse on both offline metrics** and flew better on every
command-stream metric.

**The gate ranking instance:** offline ordered `a010t10 (0.4474) > a005 (0.4450)
> pass (0.4396)`; live, `g5_pass` beat `g5_a010t10` on takeover and commit. This
ordering was measured **twice** — once on the contaminated gen4 set and once on
clean gen5 data — reproducing identically and failing to predict both times.
That is the strongest form of the finding: **the contamination was not what made
the offline metric wrong.**

**Re-verify:**
```bash
.venv/bin/python -c "
import torch
for n in ('g5_pass','g5_a005','g5_a010t10','g5_optonly','g5_bigdata'):
    m=torch.load(f'data/models/hybrid/policies/{n}.pt',map_location='cpu',weights_only=False)['meta']
    p=m['holdout_metrics']['policy']; print(f\"{n:12s} {m['n_train_chunks']:6d} {p['rmse']:.4f} {p['amp_yaw']:.4f}\")"
.venv/bin/python scripts/score_eval.py g5f_pass_wild g5_optonly_wild
```

**A critical caveat on comparability:** gen2/gen3/gen4 checkpoints were scored on
a 51,880/4,044 split; gen5 on 11,023/1,430 or 45,149/1,430. **rmse 1.59 vs 0.73
is not a comparison** — different holdouts, different problems. Their
`repeat_prev` baselines differ too (0.674 vs 0.793 vs others), which is the tell.

**What was never done:** no controlled study of *why* offline failed. No
correlation between any offline metric and any task-completion measure was ever
computed — partly because, per T12, no task-completion measure exists.

---

# T10 — Telemetry travels through the video frame

**The claim.** Player state reaches the agent as pixels, not through an API,
memory reading or any side channel. Ground truth arrives through the same
sensor as the observation.

**How it works.** A WoW addon renders a strip of coloured blocks at the top of
the screen encoding player state. The decoder locates a MAGIC marker, builds a
calibration LUT from a ramp, unpacks the payload, and verifies a checksum. The
strip is captured as part of the ordinary screen grab.

**Verified layout:** 11 fields, `BLOCK_PX = 8`, content hash
`FIELDS_SHA = 2ab4bd9c968b`.

```
seq  x  y  facing  glide_speed  ground_speed  charges  flags
race_time  ring_index  game_time
```

**Single source of truth:** `addon/MountNavTelemetry/fields.lua` is the field
table; `scripts/gen_fields.py` generates `src/mountnav/fields.py`, which is
**never hand-edited**. `FIELDS_SHA` is content-derived so an encoding change
cannot go unrecorded.

**Label: `verified`.**

**Re-verify:**
```bash
.venv/bin/python -c "from mountnav import fields as F; print(F.FIELDS_SHA, F.BLOCK_PX, [f.name for f in F.FIELDS])"
```

**Two constraints that bit repeatedly and belong in any write-up:**

1. **`seq` wraps at 65535.** It is an equality key, not an ordering. Six of the
   30 compacted flights contain a wrap; `g5_vak_bad1` contains a clean
   65533 → 0 descent with all 4,116 values unique. Anything assuming
   monotonicity within an episode is wrong.
2. **`seq = -1` is a deliberate sentinel** for a failed telemetry decode, never
   interpolated, counted as `decode_failures`. A recording containing it is
   **not damaged**. But several ticks share the value, so **joins must exclude
   it** — "refuse, never guess". This was misread as corruption during
   development and three agent task briefs were written on the wrong framing
   before PROJECT.md §4 was consulted.

**Alternatives rejected:** reading game memory (detection risk, fragility);
an addon-to-disk side channel (would not survive the capture path and would
desynchronise from the frame it describes).

**Limits:** `ring_index` occupies a slot in the layout and is **never
populated** — the addon writes a literal 0. See T12.

---

# T11 — There is no simulator

**The claim.** Every experiment costs a real flight, in a real game, with a
human at the stick. This single constraint explains most of the project's
methodological shape.

**What it explains:**

- **n=1 almost everywhere.** Flights are expensive; most model/course cells
  have a single flight.
- **Session variance of 1.7×.** `devlog-sourced, not re-derived` — I did not
  reproduce this figure and it should be re-derived before it appears in a
  thesis. It is used throughout as the reason two flights are the minimum.
- **Why offline proxies were needed at all** — and therefore why their failure
  (T9) is a finding about the *method*, not merely about a metric.
- **Why the operator is inside the loop** (T12) — there is no way to evaluate
  without a human flying, and the human's interventions are themselves the
  metric.
- **Why the tick contract matters** (T7) — replay is the only cheap experiment,
  so live and replay must be the same code or replay measures nothing.

**Label: `verified` as a structural fact about the project; the 1.7× number is
`devlog-sourced, not re-derived`.**

**Limits:** this is the project's central external validity threat. Results are
from one operator, one machine, one game version, one course family.

---

# T12 — The measurement problem as a finding

**The claim.** In this domain "performance" is not well defined, because the
evaluator is inside the loop and the obvious metrics measure the wrong subject.

Three independent failures, all verified:

**1. `takeover%` measures the operator, not the policy.**
`g3_h4_rearm_wild` scored **1.8% takeover — the lowest ever recorded — and
failed the course.** The operator's note: *"didnt intervene, resulted in failing
in the middle hard part, because understeered on cp after terrain part and
completely bad recovery there."* The operator chose not to rescue it, so the
metric recorded near-perfection.

**2. `race_s` measures the recording, not the race.**
`g3_pass_split_wild` scores **34.6 s** against a true pre-compaction 87.0 s. All
gen3/gen4 flight episodes are compacted; no gen5 flight is. `score_eval.py`
prints a warning naming `slow%`, `medspd` and losses — and **omits `race_s`,
the most distorted column.** Still unfixed.

**3. Flight outcome is not recorded structurally at all.**
`telem.ring_index` is a placeholder the addon writes as a literal 0 — reading it
is reading nothing, not observing a zero. The review template's structured
fields (`gates_cleared`, `gates_missed`, `yaw_aggression`, `close_range`, …) are
**vestigial: only the free-text note is written and only the free text is used.**

**Consequence: for all 79 recorded flights, "did it finish?" is unanswerable
from data.** Including whether `g5_optonly_wild`'s 64.7 s was a fast lap or a
truncation.

**Label: all three `verified`.**

**Re-verify:**
```bash
.venv/bin/python scripts/score_eval.py g3_pass_split_wild g5f_pass_wild   # see COMPACTED block
cat data/episodes/g3_h4_rearm_wild/review.txt
.venv/bin/python -c "
from mountnav.recorder.writer import read_episode
_m,_f,t=read_episode('data/episodes/g5f_pass_wild')
print(set(x.telem.ring_index for x in t if x.telem))"     # → {0}
```

**And the primary evidence is free-text notes from a single rater.** 79 review
files, one operator, no inter-rater reliability. This is simultaneously the
project's most informative data source and its weakest methodological point.

---

# T13 — The executor dominated the metric

**The claim.** The action executor, not the model, set the level of the metric
everyone was using to rank models.

**The experiment — the cleanest controlled comparison in the project.** Same
checkpoint (`v2_min_slide_none`), same course, same session, nothing else
differs:

| | race_s | tko% | yawrev/s | \|yaw\| | commit | pitrev/s | slow% | medspd | loss | hz |
|---|---|---|---|---|---|---|---|---|---|---|
| single-step, no ensemble | 106.1 | 12.3 | **2.80** | 30.05 | 10.7 | 2.92 | 28.7 | 50.1 | 5 | 32.5 |
| chunked + ensemble | 105.7 | **15.8** | **1.02** | 22.18 | 21.7 | 1.27 | 8.2 | 57.8 | 2 | 45.6 |

**Yaw reversals 2.80 → 1.02 — larger than every model-side effect measured that
week put together.**

## The twist, which must not be softened

**Race time was unchanged (106.1 → 105.7) and takeover got WORSE (12.3 → 15.8).**

The executor transformed every smoothness metric — yaw reversals, pitch
reversals, slow-glide fraction, median speed, losses, loop rate — and **did not
improve the task**. Writing this up as "the executor helped" discards the
finding. What it demonstrates is:

- `yawrev/s` is **substantially an executor metric, not a policy metric.** Every
  cross-generation comparison that ranked models on it was reading the executor.
- The smoothness metrics and the task metrics **moved in opposite directions**,
  which is the same lesson as T2 and T9 arriving from a third direction.

**Label: `verified`; `n=1` per arm — but a matched pair, which is rarer and
worth more here than two unmatched flights.**

**Re-verify:**
```bash
sed -n '8500,8520p' docs/devlog.md
.venv/bin/python scripts/score_eval.py ev4_minnone_vakthros ev4_minnone_vakthros2
```

**Limits:** one pair, one course, one session. The devlog notes the within-ev4
comparisons (all `decay=0.3`) still stand; only the absolute level is set by the
executor.

---

# T14 — Deliberate non-learning

**The claim.** The speed controller is a hand-written rule *because* the
demonstrations contradict each other, and knowing when not to learn is a
defensible ML judgement.

**The evidence, verified.** Ability presses per race:

| section | runs | presses/race |
|---|---|---|
| `optimal` | run1–run5 | 30.4 |
| `dirty` | run6–run20 | 17.2 |
| `clean` | run21–run31 | **4.3** |

Range across individual runs: **0–7 presses in `run21`–`run31`, 19–39 in
`run1`–`run9`** — same course, same operator, different periods.

**The inversion that makes it interesting:** low press count is *better* flying.
A pilot who knows the line does not need boosts. So the mean (10.4 surges/race)
is **not a target** — fitting it would fit the pilots who were lost. Behaviour
cloning has no way to know which half of its demonstrations to imitate, and the
label that separates them ("this pilot knew the route") is not in the data.

**Label: `verified` (the press counts and the spread).**

**Re-verify:** count `action.ability != "none"` over `data/episodes/run*/ticks.jsonl`
grouped by section from `data/course_plan.json`.

**The rule that replaced it.** Four behaviours, proprioceptive only — telemetry
in, no detections:

```
GROUNDED  ascent   on the ground >= 0.5 s
SLOW      surge    speed < 35, airborne, re-armed above 45 (or after 8 s)
FALLING   surge    is_falling OR airborne below 20
IMPACT    suppress >= 50 speed lost within 0.5 s
```

**Why no detections, verbatim from the operator:** *"i dont want to include
detection here yet, i think it might be hidden poison"* — coupling the
controller to perception would make every misfire ambiguous between "wrong rule"
and "bad detection".

**Measured firing rate:** 2.42 presses/race over the 31 clean runs, against a
human mean of 15.3 — deliberately at the floor of the operator's stated
"good pilot" band.

**Label: `verified`.** **Limits:** every threshold was sized on recordings made
*before* the 2026-08-26 telemetry sign fix, where negative stall speeds were
clamped to 0 — so the IMPACT rule in particular is sized on truncated data and
is the least validated of the four.

---

# T15 — Provenance as engineering discipline

**The claim.** The recurring failure in this project has exactly one shape:
*"which X was this trained on?"* becoming unanswerable. The infrastructure is
the set of countermeasures.

**The incidents, each verified:**

| incident | what became unanswerable |
|---|---|
| `ensemble_decay` silently 1.0 in ev2/ev3, 0.3 in ev4 | which executor a cross-generation comparison used — caught by diffing manifests |
| `--add-episodes` bypassing `--sections` | which sections a model trained on — 40.5% contamination, undetected for a generation |
| `run5` in the holdout | what the offline numbers were scored against |
| compaction renumbering frames | which frame a label pointed at — **118 labels destroyed**, 1,387 of 1,505 recovered only because `seq` was also stored |
| detection variant name reused across three trees | which sensor a checkpoint's `SelectParams` came from |
| `DEFAULT_STAGE = "mvp"` vs `stages.json` `active: hybrid` | which stage a default resolved to — blocked a flight |

**The countermeasures now in code:**

- **`FIELDS_SHA`** — content hash of the telemetry layout
- **Stage partitioning with no cross-stage fallback** — a missing artifact is an
  error, never silently served from a neighbour
- **The composition guard** — union of all doors, section check last
- **`speed_config` in manifests** — `dataclasses.asdict` of the whole config, so
  a new knob cannot be forgotten
- **`emitted.json` / `meta.json` written last**, carrying row counts, so a
  truncated file is detectable
- **`stage` recorded in checkpoints**, resolved from the detection set's own meta

**Label: `verified` (all countermeasures exist and are tested).**

**Re-verify:** `.venv/bin/python -m pytest -q tests/test_no_read_before_assign.py tests/test_stages.py`

**The generalisable claim for a thesis:** in an experimental ML project, the
dominant failure mode was not bad models or bad data — it was **losing track of
which data produced which model**, repeatedly, in six distinct ways. Every fix
has the same structure: make the provenance a recorded artifact rather than an
inference.

---

# T16 — Stage-2-raw perception

**The claim.** Storing every box the detector emits plus the full patch score
grid makes any threshold, floor or fusion rule re-derivable offline forever,
without a GPU and without re-observing.

**The four-stage contract:** `Frame -> Observation -> Decision -> Detection`.
Stage 1→2 is the GPU pass (`observe`), which stores raw evidence. Stage 2→4
(`select` then `emit`) are pure functions over recorded evidence.

**Verified economics:**

| stage | cost | note |
|---|---|---|
| observe (GPU) | **14.5 ms/frame** (20.1 serial, prefetch thread → 13.7) | the expensive half, run once |
| emit (CPU) | **0.42–0.55 ms/frame**, 0.20 at `--jobs 5` | re-derivable indefinitely |
| raw store size | 45 MB for 9 episodes; 1.3 GB for the entire old corpus | trivially cheap to keep |

**What this replaced, and why.** The v1 cache stored a **mix of stages** — YOLO
boxes raw alongside the head's already-localised `[u,v,conf,scale]`. Two
measured consequences: the low end of the DINO threshold sweep (0.5/0.7) was
**unreachable** and had to be recomputed from frames; and a YOLO confidence
floor of 0.10 kept a mean of **1.3 boxes/frame out of the 38.2 the model
emits — discarding ~97% of the evidence before any decision saw it.**

**Label: `verified` (timings measured this session; the 97% figure is
`devlog-sourced, not re-derived`).**

**Re-verify:**
```bash
.venv/bin/python scripts/gen5/emit_gen5.py --status
sed -n '1,25p' scripts/perception/run.py
du -sh data/observations_gen5 data/detections_gen5
```

**The payoff, demonstrated in this project:** re-emitting all 78 old episodes
into a new detection root under a different rule took **16.7 s on 7 CPU jobs,
no GPU**, and reproduced the existing files byte-for-byte.

**Alternatives rejected:** storing only the decision (v1's mistake — thresholds
can only ever be raised afterwards, never lowered); storing nothing and
re-running the GPU (21–24 minutes per sweep instead of 17 seconds).

---

# T17 — Platform constraints drove architecture

**The claim.** GNOME Wayland blocks the standard approaches, and the
workarounds are load-bearing architecture rather than incidental.

**What was blocked and what replaced it:**

| standard approach | why it fails here | what is used |
|---|---|---|
| `mss` / X11 screen grab | returns pure black frames under Wayland | XDG desktop portal (`mountnav/capture/portal_grab.py`) |
| X keylogger APIs for input capture | unavailable under Wayland | raw `evdev` device reads (`recorder/input_capture.py`) |
| cross-platform input injection | no Wayland equivalent | `evdev.UInput` virtual devices (`actuation/uinput_actuator.py`) |
| a Windows actuator | never written — the game runs under Wine/Proton on Linux | `UInputActuator` |

**Label: `verified` (the code paths exist and are the ones in use). V5 —
"`mss` returns black frames" — is recorded as *resolved* in PROJECT.md §7.**

**Re-verify:** `mountnav/capture/factory.py`, `mountnav/capture/portal_grab.py`,
`mountnav/actuation/uinput_actuator.py`

## The war story worth telling

A virtual input device that declared **only `EV_REL`** (relative motion) with
**zero buttons** failed udev's `ID_INPUT_MOUSE` classification. libinput
therefore never created a pointer for it, and **every `REL_X`/`REL_Y` event
silently went nowhere.** The symptom, recorded verbatim on 2026-08-21: *"clean
log, armed fine, zero actual mouse movement, no errors anywhere."*

The fix is to **declare** `BTN_LEFT`/`BTN_RIGHT` capabilities that are never
written to — matching the capability set a working calibration tool already
used. The distinction is the point: *declaring* a capability is not the same as
*sending* that event, so the actuator still never touches a mouse button.

**Why it belongs in a defense:** it is a concrete example of a system where the
failure produced no error anywhere in the stack — the logs were clean, the code
was correct, and nothing happened. That is a different debugging problem from a
crash, and the eventual fix came from comparing against a known-working device.

**A second instance, same shape:** creating a virtual **keyboard** while the game
runs makes the game re-enumerate input, costing a visible hitch. The mitigation
is `abilities=False` on every steering-only path so the device is never created
where it is not needed. **Label: `unverified` — the hitch was reported by the
operator and the mitigation was applied, but the causal link was never
reproduced.**

---

# T18 — Data economics

**The claim.** The infrastructure exists because the data does not fit.

**Verified current state:**

```
data/episodes            992 GB
disk                     2.2 T used, 416 G free
frame size               ~6 MB/frame (1920x1080x3 uint8, uncompressed)
```

At ~6 MB/frame and 40–46 Hz, **a 100-second flight is roughly 25 GB.**

**Compaction, two modes, both verified:**

| mode | keeps | measured result |
|---|---|---|
| takeover-mode | human-correction stretches + pad | **537 GiB freed across 30 flights, 3.8×**; human ticks and chunk sets identical |
| labels-only | only labelled frames, pad 0 | **4.94%** of frames retained (2,327 of 47,114); **257.6 GiB freed**; all 3,019 labels remapped via `seq`, 0 mismatches |

**The lossless property, verified on a single episode:** `g2_pass_glide2_wild`
went 1944 → 585 frames (30.1%) while preserving **231/231 human ticks** and
extracting **92/92 identical training chunks**.

**Label: `verified`.**

**Re-verify:**
```bash
du -sh data/episodes
.venv/bin/python scripts/compact_takeover.py --dry-run g2_pass_glide2_wild
```

**Frame cache:** the policy's input is 144×256, so a cached downscale is
**54 GB → 1.0 GB (56×)**, taking a training epoch from 224 s to 42 s (5.3×).

**A distinction worth capturing:** the frame cache **cannot** be reused for
perception. It is 144×256 because that is the *policy's* input; YOLO runs at
imgsz 640 and DINOv2 extracts patches at 252×448. Feeding upscaled 144×256
frames would change every box and every patch score — it would not be the same
measurement. What transferred was the *technique* (a bounded background prefetch
thread moving the 6 MB read off the critical path), not the file.

---

# T19 — `own%` ≈ 0

**The claim.** The same 4–6 places defeat every model, across every generation
and every architecture. Most of what training changes were chasing is not
reachable by training changes.

**The measurement.** `own%` is the share of a model's takeovers occurring at
spots no other model needed help with.

**Verified from the record:** vakthros **0% for 7 of 8 models**; wild **0% for
8 of 11**; river 0–6%; sundapple 0% for 4 of 5. On vakthros the top four
clusters are hit by 7–8 of 8 models and absorb **125 of 152 onsets**; on
sundapple two clusters absorb **75 of 91**.

*"The same places defeat every generation from `policy_hybrid_dag_mix` through
`policy_fac_gateany`."* Re-confirmed twice more in later rounds, across four
architectures.

**Label: `devlog-sourced, not re-derived` for the percentages; the persistence
across generations is corroborated by the flight reviews.**

**Re-verify:** `sed -n '7566,7612p' docs/devlog.md`; `scripts/takeover_map.py`

**Its limits are already written into the record** — which is unusual and worth
pointing out as good practice:

- onsets not frames (a 20-second rescue counts once, same as a tap)
- `own%` is confounded by flight count — frostland showed 29–30% own with 2
  flights against vakthros's 0% with 12; **`spots/flight` is the discriminator
  that survives**
- single flights for most model/course cells
- clustering has **no altitude or heading**, so two failures at the same x/y on
  different lines merge — no altitude field exists

**What it produced:** *"the first concrete data-collection instruction the
project has produced"* — coordinates where the shared failure mass sits:
vakthros `(-1992,-2712)` 44 onsets/7 models, `(-1981,-3203)` 38/8,
`(-3108,-3516)` 26/8; sundapple `(1861,80)` 52/5, `(1922,562)` 23/5.

**An ambiguity the record explicitly refuses to resolve**, and which should be
preserved: `gateany` needs *more* takeovers in *fewer* places. Either the
failures are systematic and localised, hence addressable — or it simply needs
more rescuing and gets stuck repeatedly at the same place. The human verdicts
favour the first and are independent of the numbers, but the intervention count
did go up.

---

# T20 — Labelling the failure distribution, not the timeline

**The claim.** Labels were sampled from where the detector fails — blackouts,
marginal evidence, flickers — rather than uniformly across time.

**The reasoning, from the record:** every label predated the policy flights and
came from clean human demonstrations. Measured over 181,613 frames, the current
ring is detected on **66.1% of clean-demo frames but only 46.5% of
policy-flight frames**, and that ~20pp gap **survives every admission
threshold** — so the evidence is genuinely weaker there, not the floor
mis-set.

Two consequences were drawn, the second stronger:
1. the detectors had never been trained on the conditions they fail in;
2. **the frozen metric could not see the failure mode at all** — every threshold
   was computed on the easy distribution.

**The sampling:** 1,844 targets over 63 previously-unlabelled episodes, 30
frames each, drawn from blackouts / marginal evidence / flickers. *"Only 356
sustained blackout runs exist in the whole dataset, so this is closer to a
census of the failure mode than a sample."*

**Label: `devlog-sourced, not re-derived`.**

**Re-verify:** `docs/LABELING_SESSION.md`, `data/labels/hybrid/targets/`,
`scripts/perception/label_targets.py`

**A caveat on the 66.1% figure — see Cross-cutting disagreements.** It was
measured over *all* human runs, and re-derives to 66.7%. The retained `clean`
section alone measures **68.4%**.

---

# T21 — The LLM-driven development workflow

**The claim.** The project was developed through a structured multi-agent LLM
workflow, and that structure is itself worth reporting.

**The structure, as recorded in `CLAUDE.md`:**

- **One driver conversation** holds all project-direction decisions: what the
  next experiment is, which model is the baseline, what results mean, what gets
  retired. No other conversation or agent carries a direction decision.
- **Subagents for bounded work** — implement a specified change, run a
  measurement, audit a tree, prepare a commit. Their reports are **claims, not
  results**; verification happens in the driver.
- **`CLAUDE.md` as governance** — background-task rules, flight-card format,
  scope rules, agent naming, one-objective-at-a-time, devlog and git triggers.
- **The handover agent** (this document's author) — user-triggered only,
  expected 2–3 times in the project's life.

**What the structure demonstrably caught** — these are the defensible items,
because each is a specific averted error:

| caught | consequence avoided |
|---|---|
| labels-only compaction defaulting to one label store | would have destroyed **1,382 of 2,327 labels (59%)** |
| a holdout leak in an agent's own first test | a segment holdout that leaked would have measured memorisation |
| five episodes whose dry run reported an unexplained 100% | a destructive transform applied without understanding it |
| the stride-2 chunk-count check being parity-sensitive | a false alarm treated as data loss; replaced with a stride-1 seq-keyed identity check |
| `seq` wrapping at 65535 | a "strictly increasing" assertion would have blocked 6 valid episodes |
| compaction-distorted gen3 numbers presented as comparable | a wrong cross-generation claim in the record |

**What it cost** — reported honestly:

- Agents wrote entries from briefs containing errors; several corrections landed
  only because another agent re-measured. At least one wrong framing
  (`seq = -1` as a bug) propagated into three task briefs before being caught.
- Session/agent naming collisions made `claude agents` unreadable at one point —
  three sessions named variations of the same string.
- Background jobs died silently between agent turns more than once, requiring
  restarts.

**Label: `verified` as a description of the process; **uncontrolled** as a
claim about effectiveness — there is no comparison against developing the same
project without it.**

**Re-verify:** `CLAUDE.md`; `docs/devlog.md` entries recording each catch.

**Honest framing for a defense:** this is a *process observation*, not a
result. It cannot be defended as "the workflow made the project better" —
there is no counterfactual. It can be defended as "here is a structure that was
used, here are six specific errors it caught, and here are its costs."

---

# Cross-cutting disagreements — code vs artifacts vs documents

**1. The detection-quality comparison is wrong in two live documents.**

Re-derived from disk, same variant, same floors (`cur020_nex040`):

| population | frames | current-ring detection |
|---|---|---|
| `clean` section (`run21`–`run31`) — the data actually retained | 33,960 | **68.4%** |
| all human runs (`run1`–`run31`) | 83,732 | 66.7% |
| gen5, all nine new runs | 25,583 | **67.2%** |

The devlog's **66.1%** was measured over *all* human runs (re-derives to 66.7%,
close enough for the difference to be episode-set drift). It was then used as
though it were the retained-data baseline.

**Against the data actually kept, gen5 detection is 1.2pp WORSE — not better,
not at parity.**

Status: corrected in `docs/G5_FLIGHT_CARD.md`. **Still carries the favourable
framing in `README.md` and `PROJECT.md`.** Anyone using those as a source will
repeat the error.

```bash
.venv/bin/python -c "
import json; from pathlib import Path
V=Path('data/detections/hybrid/density_lb050_p098_pk050_cur020_nex040')
tc=tf=0
for e in [f'run{i}' for i in range(21,32)]:
    for line in (V/e/'detections.jsonl').open():
        r=json.loads(line); tf+=1
        tc+=any(c.get('present') and c['cls']=='current' for c in r.get('classes',[]))
print(tf, tc/tf)"      # → 33960 0.684
```

**2. Pure pursuit — documents imply it was tested and failed; artifacts show it
never flew.** See T2.

**3. `race_s` distortion is unfixed in tooling.** `score_eval.py`'s compaction
warning names `slow%`, `medspd` and losses, and omits `race_s`, which is the
most distorted column (34.6 s vs a true 87.0 s). The wrong number is one command
away from any future comparison.

**4. gen2/3/4 vs gen5 offline metrics are not comparable** and are presented
adjacently in several places. Different holdouts (51,880/4,044 vs 11,023/1,430),
different `repeat_prev` baselines (0.674 vs 0.793). rmse 1.59 vs 0.73 is not a
comparison.

---

# Unresolved disagreements — presented, not resolved

## The `clean-bad` diagnosis

Two readings of the same round, from two sources, pointing at opposite fixes.
**Both are in the record and neither has been settled by an experiment.**

**Reading A — too much failure data (the driver's analysis).** 6,128 entry
frames (24% of all training) teach the model to fly *into* mistakes while the
ring is visible. In the same visual state the optimal runs say "turn toward the
ring" and these say "don't"; averaged, that is a hedge. Evidence: commit fell
46% versus gen3; the `g5_optonly` control (bad runs removed entirely) restored
commit to 33.2 against gen3's 34.8.

**Reading B — too little failure knowledge (the operator's flight note).**
On `g5f_pass_wild`, written before any of the above was computed: *"lacks the
knowledge of possible bad scenarios, has good recovery tendency, yet doesn't
commit enough. Evidence for dagger+takeover dataset model train."* And on
`g5_optonly_wild`, which had **no** bad data at all: *"better than other gen5,
worse than gen3, pretty sure recovery can't happen here"* — takeover rose to
17.9%.

**Why both can hold:** the entry frames may hurt while the recovery frames help,
so removing everything loses the good half. That is the driver's synthesis and
it implies the unbuilt per-tick filter. But it is a *reconciliation*, not a
measurement — no arm has been trained that keeps the 5,010 recovery ticks and
drops the 6,128 entry ticks.

**Both readings should reach the narrative stage.** The operator's note is
primary evidence by the project's own standing rule, and it disagrees with the
analysis built on top of it.

## The `own%` ambiguity

Whether concentrated failures are "systematic and addressable" or "it gets stuck
repeatedly in the same place" — the record explicitly declines to resolve this.
Preserve the refusal.

---

# Could not re-derive

Stated plainly so the downstream chat does not assume these are backed:

- **T1 — the FallbackDetector benefit has no number behind it.** No measurement
  isolates the combination against YOLO alone or the DINO head alone. The
  combination is documented, reasoned and adopted, but the "what it bought"
  claim does not exist. This is cheap to fix offline if the narrative needs it.
- **The 1.7× session variance.** Used throughout as the justification for
  "two flights minimum". `devlog-sourced`; I did not reproduce it.
- **Sequence-vs-compound output ablation.** Promised as part of the chunked
  action defense; I did not find it.
- **Any per-frame-quality → task-completion correlation.** This is the number
  T2 most wants, and the project never built it — partly because, per T12, no
  task-completion measure exists to correlate against.
- **The keyboard-hotplug hitch** (T17) — reported and mitigated, never
  reproduced.
- **The 97% YOLO evidence-discard figure** (T16) and the gate-open percentages
  (T5) — devlog-sourced.

---

# Demonstrable live vs numbers only

## Demonstrable, with what each needs

| demo | needs | notes |
|---|---|---|
| **Offline replay** — `scripts/replay.py` | **nothing but the repo** | deterministic, no game, no GPU strictly required; scores against the human's own recorded actions. **The safest live demo.** |
| Labeller / episode viewer — `scripts/label_view.py` | repo + Tk | shows detections, telemetry, takeover bands over any recorded episode |
| Composition guard refusing contaminated data | repo | `train_policy_gen5.py --dry-run --holdout run5` → exit 1. A compelling 10-second demo of the audit finding |
| Speed-rule dry run — `scripts/dry_run_speed_control.py` | repo | replays the rule over 31 recorded runs, prints press counts |
| Training a policy | repo + GPU | 45 s (11k chunks) to ~4 min (45k chunks) on a 3070 |
| Detection caching — `observe_gen5` / `emit_gen5` | repo + GPU for observe | emit alone is CPU-only at 0.42 ms/frame |
| **Live flight** — `scripts/live_control_ui.py` | **the game running, GNOME Wayland, `/dev/uinput` access, the addon installed, a human holding RMB** | the real demo, and the most fragile |

**Recommendation:** the offline replay is the demo that cannot fail. The live
flight is the demo that impresses. If both are shown, show replay first so the
system is understood before it is watched to succeed or fail live.

## Numbers only — cannot be demonstrated

- Every cross-generation comparison (compaction makes gen3 telemetry
  non-comparable)
- All holdout metrics
- The 40.5% audit (a historical fact about a dataset that has since changed)
- Detection rates
- `own%` clustering

---

# Gaps a committee will probe

1. **"How do you know it completed the course?"** — You do not, from data.
   `ring_index` is a placeholder; the review template's structured fields are
   vestigial; only free text exists. This is the hardest question in the list
   and it has no good answer. **Prepare for it explicitly.**
2. **"Your primary evidence is one person's notes."** — Correct. 79 review
   files, one operator, no inter-rater reliability, and the operator is also
   the one whose interventions constitute the takeover metric.
3. **"n=1."** — True almost everywhere, against a claimed 1.7× session variance
   that is itself not re-derived. The one matched pair is T13.
4. **"Why did the offline metric fail?"** — Documented as repeated instances,
   never studied. There is no controlled investigation of the cause.
5. **"Did the speed rule help?"** — No matched rule-off flight on the same model
   in the same session exists. Every rule-on/rule-off comparison crosses
   sessions or models.
6. **"Is this reproducible?"** — One operator, one machine, one GPU, one game
   version, one course family, no simulator. External validity is the project's
   central threat and should be conceded early rather than defended.
7. **"What does the ViT add over YOLO?"** — See T1: no number.
8. **"Why 20% holdout / middle slice / 9-tick purge?"** — The purge width is
   derived (`horizon + target_shift`, read off `extract_chunks`); the 20% and
   the middle position are choices, not results.

---

# Non-goals, and why

`PROJECT.md` §1 states four non-goals verbatim:

> **No end-to-end RL. No adversarial attack research (robustness testing only:
> noise, blur, lighting). No multi-agent, no PvP, no combat.**

## "Why not end-to-end RL?" — a near-certain committee question

**The record does not contain an explicit rationale.** I searched: the phrase
appears exactly once, in the non-goal list at `PROJECT.md:45`, with no argument
attached. **Label: `not sourced — reconstructed below from the project's actual
constraints, and marked as reconstruction rather than record.`**

```bash
grep -n "end-to-end RL\|reinforcement" PROJECT.md docs/devlog.md   # → 1 hit, the non-goal line
```

The closest recorded reasoning is **D1**, which rejects end-to-end *supervised*
control — a different argument:

> *Dataset is ~10^5 frames from a handful of courses. Far too few for
> end-to-end control; plenty for a linear/MLP head over frozen DINOv2 features.
> Also yields per-head metrics instead of only a black-box success rate.*
> *Rejected: end-to-end CNN/ViT policy — data-hungry, uninterpretable, no
> ablation story.*

**The defensible argument, reconstructed from constraints that are documented:**

1. **RL needs a simulator or cheap episodes; this project has neither.** Every
   episode is a real flight in a commercial game with a human present to rescue
   it. A single flight costs ~100 seconds of wall time plus operator attention,
   and produces ~25 GB. RL algorithms need thousands to millions of episodes.
   This is the strongest form of the argument and it rests on T11, which is
   fully documented.
2. **There is no reward signal.** Per T12, flight outcome is not recorded
   structurally at all — `ring_index` is a placeholder, the review fields are
   vestigial. RL would need to *first* solve the measurement problem the project
   demonstrably has not solved.
3. **No reset mechanism.** RL assumes episodes can be restarted cheaply. Here a
   reset means a human re-queuing a race in a game client.
4. **The demonstrations already existed.** The recorder was built in Phase 1 for
   other reasons, so human flight data was free by the time the policy direction
   was chosen. Imitation learning consumes exactly what was already there, with
   **zero labelling** (T3).
5. **Interpretability and ablation.** D1's stated concern — a black-box success
   rate gives no per-component metric and no ablation story, and the ablation
   grid *is* the defense (T6).

**How to present it honestly:** say that the project chose imitation over RL for
reasons 1–4, which follow directly from documented constraints, and note that
the decision was recorded as a scope boundary rather than argued in writing at
the time. Inventing a retrospective deliberation that did not happen is worse
than conceding the gap.

## The other three non-goals

- **No adversarial attack research** — robustness testing only (noise, blur,
  lighting). `label: stated as scope; no robustness sweep was found in the
  record either, so this remains a non-goal rather than a partially-met one.`
- **No multi-agent, no PvP, no combat** — the task is solo navigation. These are
  uncontroversial scope boundaries; the environment supports them but the thesis
  does not address them.

---

# What comes next — the "three more months" answer

Ordered by **how much each would change what the project can claim**, not by
effort.

**1. Structural flight-outcome recording.** Nothing currently answers "did it
finish?" (T12). Until this exists, no success-rate claim is possible and every
performance statement routes through a single rater's free text. This unblocks
everything below it, and it is the gap a committee will find first.
*Effort: addon work (populate `ring_index` or add a gate-crossing field) plus a
decoder field. The strip layout already has a slot.*

**2. The per-frame → task-completion correlation.** The number T2 most wants and
the project never built: does detector quality predict route completion? It
would convert the project's central claim from documented instances into a
measured relationship. **Depends on (1)** — there is nothing to correlate
against until outcome is recorded.

**3. The recovery-only filter.** Keep the 5,010 LMB-marked recovery ticks, drop
the 6,128 entry ticks (T8). Named, motivated, and **unbuilt**: `extract_chunks`
cannot currently express a per-tick filter. This is the direct test of the
project's most interesting negative result and would resolve the unresolved
`clean-bad` disagreement.
*Effort: small — the marking already exists in `Action.mouse_left` /
`state="TAKEOVER"`.*

**4. Fly `g5_bigdata` and `g5_gen3clean`.** Both trained, **neither flown**.
`g5_bigdata` (45,149 chunks, 4× arm 1) is the first model to improve on *both*
offline axes on an identical holdout — and by the project's own repeated finding
that means nothing until flown. `g5_gen3clean` (30,583) re-tests the prior
generation's recipe on uncontaminated data.
*Effort: two flights each for the two-flight minimum. Hours, not weeks.*

**5. A matched rule-off ablation of the speed rule.** No comparison currently
exists with the same model in the same session with the rule off. Every
existing rule-on/rule-off pair crosses sessions or models, so the speed rule's
contribution is unmeasured (T14).

**6. Fix `race_s` in `score_eval.py`'s compaction warning.** The wrong number is
one command away from any future comparison (T12, cross-cutting #3). Trivial
effort, and it prevents a repeat of an error already made once.

**7. Quantify the FallbackDetector.** T1 has no number. An offline replay over
recorded episodes comparing the combination against each detector alone would
close the project's weakest-evidenced thread. *Effort: hours, no new data.*

**8. Re-derive the 1.7× session variance.** Used throughout as the justification
for "two flights minimum" and never reproduced.

---

# Reproducibility

**The honest position: reproducible in principle, expensive in practice, and
the recorded episodes plus the raw stage-2 observations are the durable
artifact.** State it that way rather than claiming more.

## What a full reproduction needs

| requirement | note |
|---|---|
| **WoW account, active subscription** | the game is commercial; no free tier, no headless mode |
| **The `MountNavTelemetry` addon installed** | in `addon/`; renders the telemetry strip |
| **Linux with a working XDG desktop portal** | screen capture path; developed on GNOME Wayland |
| **`/dev/uinput` access** | for synthetic mouse/keyboard injection |
| **A CUDA GPU** | developed on an RTX 3070, 8 GB |
| **The exact in-game mouse sensitivity** | ⚠ the `0.1253 deg/count` constant is **specific to the sensitivity setting it was measured at** |
| Matching game version | the addon targets a specific interface version |

**On the sensitivity constant — the sharpest reproducibility hazard.** All
steering magnitudes route through `DEG_PER_COUNT = 0.1253`. It is
*rate-independent* (confirmed at two very different injection speeds, so it is
not an artifact of injection rate) but **not** setting-independent. A different
in-game sensitivity silently rescales every command the policy issues.

It is **re-measurable**: `scripts/diagnostics/calibrate_input.py` derives it
against telemetry ground truth. Anyone reproducing this must re-measure rather
than adopt the constant.

```bash
.venv/bin/python scripts/diagnostics/calibrate_input.py    # re-derive deg/count
grep -n "DEG_PER_COUNT" src/mountnav/actuation/uinput_actuator.py
```

**Pitch is worse:** its *sign* was never verified. Yaw's was confirmed against
telemetry (V7); pitch has no ground truth because `GetUnitPitch` was removed
client-side, so `--pitch-sign` remains a documented, unverified assumption.

## What reproduces WITHOUT the game at all

This is the larger and more useful half, and it should be stated prominently —
**everything downstream of stage 2 is fully reproducible from the repository
and its recorded data:**

| reproducible offline | how |
|---|---|
| **Offline replay** of any recorded episode | `scripts/replay.py` — detector → tracker → pursuit → logging actuator, scored against the human's own actions |
| **Policy training** end to end | `scripts/gen5/train_policy_gen5.py` — 45 s to ~4 min |
| **Detection emit** (stage 2 → 4) | `scripts/gen5/emit_gen5.py` — CPU only, 0.42 ms/frame. **Any threshold, floor or fusion rule is re-derivable forever without a GPU** (T16) |
| The composition guard, the holdout logic, the mix machinery | `--dry-run` prints full composition and exits |
| The speed rule over recorded telemetry | `scripts/dry_run_speed_control.py` |
| Compaction, label remapping, the audit | `scripts/compact_takeover.py --dry-run` |
| The entire test suite | `.venv/bin/python -m pytest -q` → 1,070 passing |
| Labelling and episode inspection | `scripts/label_view.py` |

**Only stage 1 → 2 (`observe`, the GPU pass over raw pixels) needs frames**, and
only flying needs the game.

## The durable artifact

If nothing else survives, what carries the science is:

- **~130 recorded episodes** (992 GB) — every tick, every action, every
  telemetry decode
- **The raw stage-2 observation store** — every box the detector emitted and the
  full patch grid, 1.3 GB for the old corpus + 45 MB for gen5. Any perception
  decision rule can be re-evaluated against it without a GPU or the game.
- **79 flight review notes** — the primary evidence, and the only record of
  outcome
- **17 policy checkpoints** with full training provenance in `meta`
- **`docs/devlog.md`** — ~11,000 lines of contemporaneous record

**The main threat to this artifact is size.** 992 GB is not archivable casually.
Compaction to labelled/takeover frames retains 4.94–30% while preserving every
label and every training chunk (T18) — that is the form in which this data
survives.

---

# Repository state at time of writing

```
HEAD            7889850  "Catch-up snapshot: perception_v2, gen5 policy pipeline, speed rule"
                         236 files, +62,090 / -554, after a maintenance gap
tests           1,070 passing
episodes        992 GB on disk, ~130 episode directories
policies        17 checkpoints in data/models/hybrid/policies/
flight reviews  79 review.txt files — the primary evidence
uncommitted     PROJECT.md, README.md, CLAUDE.md + docs/inventory/ (untracked)
```

**Current generation:** gen5. **Prior baseline:** `g3_pass_split`. The gen5
round is **not closed** — `g5_bigdata` (45,149 chunks) and `g5_gen3clean`
(30,583 chunks) are trained and **unflown**.

---

# Document provenance

Written by the handover agent on 2026-08-27, from two gathering passes over the
repository, its artifacts and `docs/devlog.md`. Every claim above carries a
label and a pointer. Where a number is marked `verified`, I re-derived it during
those passes; where it is marked `devlog-sourced`, I did not.

**Nothing has been omitted for being weak.** Claims that are n=1, unverified,
superseded or contradicted are present and marked. Selecting what earns a slide
is the narrative stage's decision.

**Two things this document deliberately does not do:** it does not build the
narrative, and it does not resolve the disagreements it records.
