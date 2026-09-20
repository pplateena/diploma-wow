# Practice report — source material

**Not a deliverable.** This is the shared fact base for the practice defence:
the presentation (`03_презентація.pptx`), the 10–15 page report, and later the
МКР explanatory note all get cut down from here. Deliberately longer than any
one of them needs.

**Compiled** 2026-09-20 against commit `bde0ee5` (branch `main` as checked out
on `docs-infra`).

**Language.** English working text. The submitted documents are Ukrainian; only
the thesis abstract is English. Ukrainian terminology follows
`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md` — established there:
«контрольна точка маршруту» (checkpoint ring), «регулятор чистого
переслідування» (pure pursuit), «кутові прирости камери» (camera-angle deltas),
«апаратні події вводу» (synthesised input events).

**Confidence markers.** No marker = checked against the code or against
artifacts on disk while writing this file. **`[?]`** = taken from a project
document (`PROJECT.md`, `docs/devlog.md`, `docs/METRICS.md`,
`docs/ACTIVE_STAGE.md`) and not re-verified. **Every `[?]` must be resolved
before a reviewer sees it.**

---

## 0. Administrative facts

| field | value |
|---|---|
| Student | Жарківський Віктор Сергійович, group КНСШ-21, курс 2 |
| Speciality | «Системи штучного інтелекту», освітній рівень магістр |
| Topic (UA) | «Візуально керована навігація автономного агента в динамічному середовищі з перешкодами» |
| Topic (EN) | Vision-Guided Navigation of an Autonomous Agent in a Dynamic Environment with Obstacles |
| МКР supervisor | Гентош Леся Ігорівна (position — **TO FILL**) |
| Practice supervisor | доцент кафедри СШІ Вовк Олена Богданівна |
| Practice base | кафедра систем штучного інтелекту, НУ «Львівська політехніка» |
| Practice period | 10.08.2026 — 26.09.2026 |
| Defence window | 29.09.2026 — 04.10.2026, from 18:00 |
| Working name of the system | MountNav |

---

## 1. The topic, and why it was chosen

**The task.** Fly an agent through an ordered sequence of checkpoint rings
using the rendered screen image as the primary input, and emit keyboard and
mouse commands that complete the course. No access to the environment's
internal state through a programming interface: the target is found in the
pixels, tracked over time, and turned into camera-angle deltas delivered as
hardware input events.

**Why this framing.** Three properties of the problem, and each one is a reason
the topic is worth a thesis rather than an implementation exercise:

1. **Vision is the only channel.** The agent is denied the ground truth that a
   simulator would normally hand it. This is the condition a real robot works
   under, and it is what makes the task a perception problem rather than a
   control problem with a solved front end.
2. **The environment is dynamic and adversarial to perception** — changing
   light, weather, terrain occlusion, and several candidate rings visible at
   once.
3. **The success criterion is external and objective** — course completion time,
   measured by the environment itself, not by a loss function the work chose.

**The verification stand** is skyriding races in World of Warcraft. The
environment was chosen because it supplies all three properties at once and
because it has no official API to the player's state, which forces the problem
to stay purely visual. The methods do not depend on it: this is visual waypoint
navigation, the same problem shape as gate navigation for UAVs and for mobile
robotics [?].

**Stand-specific constraints that shaped the engineering.** The client renders
on Linux/Wayland; GNOME 49 removed the Xorg session entirely, so the legacy X11
screen-grab path returns black frames and capture had to move to PipeWire via
`xdg-desktop-portal` [?]. Input is delivered through `evdev`/`uinput` as real
hardware events.

**Non-goals**, stated in `PROJECT.md` §1 and worth repeating in the report
because they bound what the defence should be asked about: no end-to-end
reinforcement learning, no adversarial-attack research, no multi-agent, no
combat.

---

## 2. Problem statement, in thesis terms

Drafts for the presentation's «Загальна інформація» slide. **These need the
supervisor's approval — they are proposals, not settled wording.**

- **Мета роботи (goal).** To build and experimentally verify a method of
  vision-guided navigation for an autonomous agent through an ordered sequence
  of checkpoints in a dynamic environment with obstacles, using only the
  rendered image and without access to the environment's internal state.
- **Об'єкт дослідження (object).** The process of autonomous navigation of an
  agent in a dynamic environment on the basis of visual information.
- **Предмет дослідження (subject).** Methods and means of target detection,
  temporal tracking and control-signal generation for an agent moving through a
  sequence of checkpoints, and the metrics by which such an agent is evaluated.
- **Практична цінність (practical value).** A complete, working pipeline —
  capture, perception, policy, actuation — that runs on one consumer GPU
  (RTX 3070, 8 GB) in real time at 40–46 Hz, plus a measurement apparatus that
  is reusable for any agent evaluated by human-rescued flight.
- **Наукова новизна (novelty).** See §8. The defensible novelty is **not** the
  architecture; it is the finding that the evaluation metrics normally used for
  this class of agent measure the operator and the course rather than the
  policy, and the construction of metrics that do not.

---

## 3. The system

### 3.1 Scale — verified 2026-09-20 by counting the tree

| | count | lines |
|---|---|---|
| Python modules under `src/` | 110 | 28,352 |
| Scripts under `scripts/` | 52 | 12,528 |
| Test modules | 76 | 20,314 |
| Lua (the in-game addon) | 4 files | 453 |
| **total** | **242 files** | **~61,600 lines** |

By package: `viewer` 11,918 (the labelling and review tool), `policy` 5,686,
`actuation` 4,043, `recorder` 2,232, `perception` 1,861, `perception_v2` 1,116,
`capture` 317, `replay` 220, `telemetry` 164, `tracking` 106, `loop` 71,
`planning` 37.

**The ratio worth quoting: 20,314 lines of tests against 28,352 lines of
source — 0.72 test lines per source line.** Two of the project's worst
incidents (§4) were metric errors that survived because nothing asserted the
invariant; the test suite is where those assertions now live.

### 3.2 The pipeline

```
screen frame ──▶ perception ──▶ Detection ──▶ policy ──▶ action chunk ──▶ actuation
   PipeWire       YOLO + DINOv2   ring uv,     chunked      yaw/pitch      evdev/uinput
   40–46 Hz       two heads       presence     BC policy    deltas         hardware events
        │
        └──────▶ telemetry decoder ──▶ state dict (position, facing, speed, race flags)
```

Seven components, five online and two offline; the offline pair is the
**recorder** (writes episodes) and the **replay harness + viewer**, which re-runs
the whole online path against recorded episodes with no game running [?]. That
is what makes every experiment in §§6–9 repeatable without the keyboard.

### 3.3 Ground truth without an API — the pixel strip

The single most transferable engineering idea in the project, and the one a
reviewer is most likely to ask about.

The environment exposes no programmatic interface to the player's state. The
project's answer: an in-game addon **renders the state into the frame** as
coloured blocks at a fixed screen position inside the capture region, and the
recorder decodes them from *the same captured frame*.

> Telemetry and pixels are synchronised by construction. No clock skew, no
> interpolation, no inter-process communication. If a frame is dropped, its
> telemetry is dropped with it — which is the correct behaviour.

**Layout, verified against the generated `src/mountnav/fields.py`:**

```
[MAGIC] [CAL×16] [PAYLOAD×15] [CHECKSUM]     33 blocks of 8×8 px = 264×8 px
```

- `MAGIC = (15, 0, 15)` — a fixed colour the decoder uses to locate the strip;
- `CAL×16` — a 16-level calibration ramp. The decoder builds a nearest-neighbour
  map from observed to nominal levels, which **absorbs gamma, colour grading and
  any post-processing** the client applies;
- `PAYLOAD` — **4 bits per channel, 12 bits per block, 176 bits, 44 nibbles**.
  Deliberately coarse: 8 bits per channel is not robust to the above;
- `CHECKSUM` — payload nibbles summed mod 4096; on mismatch the frame's telemetry
  is discarded rather than emitted corrupt.

**The eleven fields**, verified from `FIELDS`:

| field | bits | note |
|---|---|---|
| `seq` | 16 | frame counter, **wraps at 65535** — an equality key, never an ordering |
| `x`, `y` | 24 each | fixed point, 0.01 yd |
| `facing` | 16 | 0–360° over the full range |
| `glide_speed` | 12 | 0.05 resolution, **offset −20** |
| `ground_speed` | 12 | 0.05 resolution, offset 0 |
| `charges` | 8 | 4 bits integer + 4 bits recharge fraction |
| `flags` | 8 | `is_gliding`, `can_glide`, `is_flying`, `is_falling`, `in_race`, `race_starting`, 2 spare |
| `race_time` | 16 | 0.01 s |
| `ring_index` | 8 | **always 0** — see §6, the unmeasurable |
| `game_time` | 32 | 0.001 s — the join anchor |

**`FIELDS_SHA = '2ab4bd9c968b'`** is a content hash of that table, written into
every recording's manifest, so a decoded episode always states which layout
produced it. **It exists because of a real data loss:** `glide_speed` was
originally unsigned at offset 0, so the entire negative stall regime clamped to
a single 0.0 on **3.14% of in-race ticks**, with a near-empty gap at 1–6 that is
the signature of a clamp. Re-biasing to −20 fixed new recordings and left 0.0
meaning two different things across the corpus — which is exactly what the hash
now records. **This is a good thesis anecdote**: the versioning mechanism was
built by the bug it would have caught.

### 3.4 The components

- **Capture.** PipeWire via `xdg-desktop-portal` — the same stack GNOME Shell's
  own recorder uses. The legacy X11 grab returns pure black frames here, because
  GNOME Wayland blocks that path by design **and GNOME 49 removed the Xorg
  session entirely**, so there is no fallback session to switch to. Sustained
  **40–46 Hz** in real sessions [?].
- **Perception (`perception_v2`).** Four stages with a frozen contract,
  `Frame → Observation → Decision → Detection`: a two-class YOLO plus two heads
  over a frozen DINOv2 backbone, with **selection as a pure function over stored
  raw evidence** [?]. That purity is what lets a selection policy be re-run
  offline against recorded evidence instead of re-recorded.
- **Policy.** Chunked behavioural cloning. Verified from the checkpoints:
  `horizon = 8`, `stride = 2`, `vec_embed = 64`, **`img_embed = 0`** — the
  policy consumes the detector's output and telemetry, not image features.
- **Abilities.** A deterministic four-rule proprioceptive controller
  (`actuation/speed_control.py`), **not** a learned policy.
- **Actuation.** `UInputActuator` over `evdev`/`uinput`, at
  **0.1253°/count (7.98 counts/degree)** [?]. The game runs under Wine/Proton;
  no Windows actuator was ever written.

### 3.5 The eight design decisions — each with its rejected alternative

`PROJECT.md` §2.1 states these as load-bearing, and they are the natural spine
of the implementation chapter. Each is a decision *plus* what was rejected,
which is the form a thesis wants.

| # | decision | rejected alternative | why |
|---|---|---|---|
| D1 | Frozen backbone + small heads | end-to-end CNN/ViT policy | ~10⁵ frames from a handful of courses is far too few for end-to-end control and plenty for a head over frozen features; also yields **per-head metrics** instead of only a black-box success rate |
| D2 | Two clocks, async inference, latest-frame-wins | single-threaded perceive→act | one 90 ms spike puts the agent into terrain, and perception rate becomes inseparable from control rate in experiments |
| D3 | Steering deterministic, energy learned | — | **inverted in practice, and the inversion is itself a result** — see below |
| D4 | Explicit safety/recovery state machine (`VISIBLE`/`LOST`/`STALLED`/`DISMOUNTED`/`ABORT`) | none | without it, failure runs produce garbage logs |
| D5 | The actuator is an interface from day one | a concrete actuator | the entire system was developed and evaluated in replay mode **before a single keystroke was ever sent** |
| D6 | Telemetry via the sanctioned addon API, embedded in the frame | memory reading, or a side channel | §3.3 |
| D7 | Everything logged, every tick | sampling | an ablation then costs a replay, not a re-record |
| D8 | One narrow, logged exception to D5 — a synthetic-input calibration probe | measuring by observation alone | pitch has no telemetry ground truth at all, so the constant could not be closed by observation; the probe's mechanism later **became** the real actuator |

**D3 is the most interesting one for a defence, because it inverted.** The plan
was deterministic steering (pure pursuit has a closed-form objective) and a
learned energy policy. What shipped is the opposite, for reasons the data
forced:

- **Steering became learned** because the human's per-tick mouse deltas are
  slices of a motor program, not per-tick decisions — a *chunk* is what there is
  data for. This is the same argument ACT makes (§10.1, work 1), arrived at from
  the data rather than from the paper.
- **Abilities became deterministic** because the demonstrations disagree with
  themselves: **19–39 ability presses per race in the early runs against 0–7 in
  the late ones on the same course, with the low count being the better
  flying** [?]. Behaviour cloning has no way to know which half to imitate.

The "hybrid planner" claim survives the swap: one half is closed-form and one
half is learned, and **each ended up on the side the data supports**. That
sentence is a defence answer.

### 3.6 An architectural claim that is not yet a measured result

Both the race mode and the point-to-point mode emit a common `NavTarget`, so
the planner is target-agnostic. The unification is built and flyable on the
pure-pursuit path — but what actually flies is the chunked policy, which
consumes `Detection` plus telemetry directly and **never constructs a
`NavTarget`**. `PROJECT.md` §1 says so explicitly. It stands as an architectural
claim only, and the report must not upgrade it.

## 4. The path — what was built, in order

History is legitimate material here and the report is expected to show it. Six
generations of policy and three of perception [?]:

| phase | what | outcome |
|---|---|---|
| 0–2 | addon, decoder round-trip, recorder, replay harness | 0 checksum failures across every recording [?] |
| 3 | loop skeleton, classical-CV perception | ceiling reached; classical CV could not hold a ring [?] |
| 4 | auto-labelling from the CV detector | **superseded** — the CV detector was not good enough to label from [?] |
| 5 | learned perception: frozen DINOv2, trained head, then YOLO | met 2026-08-21 [?] |
| 6 | traversability head | **deliberately not built** [?] |
| 7 | live actuator | done 2026-08-21, brought forward at the owner's request [?] |
| 8 | chunked action policy | built 2026-08-22, flies [?] |
| 9 | two-class perception, stages, labelling scheme | done 2026-08-23 [?] |
| 10 | DAgger, eval protocol, policy generations | 2026-08-24 → 2026-08-26 [?] |
| 11 | `perception_v2` | done 2026-08-26 [?] |
| 12 | rule-based speed controller and ability actuation | done 2026-08-27 [?] |
| 13 | dataset rebuild, gen5 | superseded 2026-09-08 [?] |
| 14 | **atlas / g6** — frozen recorder, clean recording set, matched baseline | current |

**Failures worth reporting, because they are what the work learned from:**

- **Phase 4 was superseded.** Auto-labelling from a weak detector produced
  labels no better than the detector, so the dataset had to be hand-labelled [?].
- **Phase 6 was never built**, deliberately: the traversability head had no
  measurement that would have told anyone whether it helped [?].
- **The clustering method was wrong for weeks.** Single-link clustering of
  takeover coordinates chained: its largest "cluster" was 150 onsets smeared
  along ~900 yards, with a centroid sitting in open air inside the loop where no
  flight ever passed. **Every 2-D cluster figure produced before 2026-08-28 is a
  chaining artifact and must not be quoted.** Replaced with Gaussian mean-shift
  (bandwidth 55 yd), which resolves the blob into four genuine spots [?].
- **A metric was wrong by 14×, undetected.** `takeover_pct` read from
  `policy.jsonl` on a compacted episode: compaction rewrites that file keeping
  takeover runs plus padding, so the numerator survives and the denominator does
  not. Measured on `g3_h4_rearm_wild`: **26.44% against a true 1.84%** [?].
- **A trainer would have trained on the held-out course** and called it the
  previous generation; caught on 2026-09-10 before any result was drawn from it [?].

---

## 5. The data

**Everything in 5.1 and 5.2 was verified on 2026-09-20** against
`data/course_plan_atlas.json`, the episode directory listing, and the training
checkpoints' own `meta`. No episode contents were opened.

### 5.1 The atlas (g6) recording set — verified

| set | episodes | courses | modes | note |
|---|---|---|---|---|
| clean-optimal | **38** | **19** | 19 default + 19 reverse | one human optimal run per course per direction |
| DAgger | **36** | **18** | default | the 19th course is the holdout — it has none |
| eval (policy flights) | **29** | 4 | — | 22 on the holdout course, 4 Emberflow, 2 Vakthros, 1 Uktulut |
| **total g6 episodes on disk** | **103** | | | plus 11 legacy (g5, `dag_*`, `apex960`) |

The plan file agrees exactly: 84 rows — 38 clean-optimal, 42 DAgger, 1 takeover,
3 archived — across 20 named courses, of which 19 carry a clean-optimal pair.

**Every course is recorded in both directions.** `default` and `reverse` are the
game's own route modes, so the reverse run is the same terrain traversed the
other way: different visual approach to every ring, same geometry. That is a
free doubling of visual variety and it is the reason the `g6_default_only` /
`g6_reverse_only` ablation exists (§9, T6).

**The dataset also varies the agent's own appearance.** 26 distinct mounts
across the plan (12 `quilan`, 8 `cobalt_netherwing_drake`, 8
`icebound_frostbrood_vanquisher`, then a long tail of ones and twos). The mount
occupies the lower-centre of every frame and occludes the view differently per
model, so this is incidental augmentation of the one object guaranteed to be in
shot.

### 5.2 What the policies were actually trained on — verified from the checkpoints

`g6_baseline` (`trained_at 2026-09-10 17:32:47`, `git_sha 4671d15`):

- **36 training episodes, all clean-optimal, 18 courses, 58,534 chunks**;
- holdout **2 episodes / 2,529 chunks** — `g6_wildStalom_default_opt1` and
  `g6_wildStalom_reverse_opt1`;
- `course_overlap_train_holdout: []` — **no course is in both splits**, and the
  holdout course has no DAgger episode either.

`g6_clean_dag_w30` (`trained_at 2026-09-16 19:29:08`): 72 episodes, 83,620
chunks, against the same 2,529-chunk holdout.

**The DAgger mix, exactly:**

| | chunks | share |
|---|---|---|
| clean-optimal | 58,534 | 70.0% |
| DAgger, available | 6,315 | **9.74% natural share** |
| DAgger, delivered at w30 | 25,086 | 30.0% |

So the w30 model oversamples each DAgger chunk **3.97×** per epoch. The series
in §7.1 is therefore a clean single-variable experiment: identical clean data,
identical architecture, identical holdout, only the replication factor of the
recovery data changes (0 → 1 → 3.97× → …).

**Hyperparameters, from the same `meta`:** `horizon = 8`, `stride = 2`,
`epochs = 8`, `lr = 3e-4`, `batch_size = 64`, `vec_embed = 64`, `img_embed = 0`,
perception `v2`, model `hybrid`.

### 5.3 Caveats that must travel with these numbers

- **The holdout is a leak guard, not an unseen-terrain test.**
  `wild_preserve_stalom` shares terrain with the training course
  `wild_preserve_circuit` [?]. Generalisation to genuinely unseen terrain is
  **not** demonstrated by this split, and §10.2 lists that as the axis where
  the analogues do better.
- **22 of the 29 eval flights are on that same holdout course**, so the live
  evidence is concentrated on one course in two modes. Emberflow, Vakthros and
  Uktulut have 4, 2 and 1 flights.
- **Tick and frame totals are not verified here.** `docs/devlog.md` records
  124,313 ticks over the 38 clean-optimal episodes, 0 decode failures and 0
  `game_time` faults [?]; confirming that means reading episode manifests,
  which needs the owner's go-ahead.

### 5.4 Storage, as a cost figure [?]

One uncompressed frame is 1072 × 1920 × 3 = **6.17 MB**. The DAgger pruning
pass kept **8,919 of 31,019 frames (28.75%)** and took **191.5 GB down to
55.1 GB**; the 2026-09-05 retirement deleted 138 episodes and 107 checkpoints,
lifting 1,364 labelled frames out first; labels-only compaction freed
**257.6 GiB** across 18 retired demonstrations.

## 6. Results — perception

- **YOLO reaches mAP50 = 0.961** on an episode-disjoint holdout and *cannot
  pass a route on its own* [?]. This pair is the single most useful result in
  the whole project for the defence, and §8 explains why.
- **Nothing measures temporal sustain or multi-ring disambiguation** — the two
  things completing a race actually requires. The detector holdout measures
  per-frame localisation only [?].
- **Per-frame → task-completion correlation was never built.** It is the exact
  measurement the perception argument needs, and its absence is an honest gap to
  declare at the defence [?].
- Detection rate on clean flights versus policy flights differs by ~20 pp; that
  gap drove targeted labelling of 1,844 frames sampled from detection blackouts
  rather than along the timeline [?].

---

## 7. Results — policy

### 7.1 Offline (verified — read from the checkpoints on disk)

Holdout metrics, `meta["holdout_metrics"]["policy"]`, all at `horizon = 8`:

| policy | rmse | rmse_yaw | amp_yaw | train chunks |
|---|---|---|---|---|
| `g6_baseline` | 0.7258 | 0.8086 | 0.6193 | 58,534 |
| `g6_clean_retrain` | 0.7258 | 0.8086 | 0.6193 | — |
| `g6_default_only` | 0.7380 | 0.8228 | 0.6033 | — |
| `g6_clean_dag` | 0.7390 | 0.8300 | 0.6243 | — |
| `g6_reverse_only` | 0.7466 | 0.8420 | 0.5252 | — |
| `g6_w30_hist4` | 0.7282 | 0.8162 | 0.6934 | — |
| `g6_w30_lastuv` | 0.7575 | 0.8525 | 0.7150 | — |
| `g6_w30_smooth` | 0.7639 | 0.8503 | 0.7014 | — |
| **`g6_clean_dag_w30`** | 0.7659 | 0.8514 | 0.6965 | 83,620 |
| `g6_w30_balanced` | 0.7703 | 0.8619 | 0.7563 | — |
| `g6_w30_evaltko` | 0.7714 | 0.8505 | 0.7071 | — |
| `g6_w30_stalomtko` | 0.7945 | 0.9038 | 0.8359 | — |
| `g6_clean_dag_w40` | 0.7980 | 0.8930 | 0.7831 | — |
| `g6_clean_dag_w50` | 0.8161 | 0.9124 | 0.8300 | — |

**Two facts from this table that the defence should lead with, not hide:**

1. **The trivial predictor wins.** On the same holdout, `repeat_prev` (emit the
   previous action again) scores **rmse 0.6876** against the best policy's
   0.7258. `zero` scores 0.9028 and `train_mean` 0.9028. The policy beats the
   degenerate baselines and loses to the trivial temporal one.
2. **Every offline error column rises monotonically with DAgger share**
   (0 → 9.7% → 30% → 40% → 50%: 0.7258 → 0.7390 → 0.7659 → 0.7980 → 0.8161),
   and the live ordering is the opposite — see 7.2. `g6_clean_dag_w30` is the
   owner's current reference model *despite* being offline-worse than the
   baseline.
3. `g6_clean_retrain` reproduces `g6_baseline` **bit-for-bit** — 126 of 126
   state-dict tensors, maximum difference 0 [?]. Reproducibility is
   demonstrated, not asserted.

### 7.2 Live (from the flight record) [?]

On the `wild_preserve_stalom` holdout course, two flights per model:

| model | takeover % | notes |
|---|---|---|
| `g6_baseline` | 14.8 / 12.6 | 0 policy-attributed losses; no recovery once off the line |
| `g6_clean_dag` | 11.7 / 9.0 | 1–3 policy losses per flight |
| `g6_clean_dag_w30` | 7.0 / 7.1 | held segments 1.98× reference time |
| `g6_clean_dag_w50` | 4.8 / 8.5 | all 25 rings passed; held-segment ratio 1.612 |

**This table cannot be read as a ranking, and the report must say why in the
same breath**: the later flights were flown under a later-rescue regime that
roughly doubled race time, and §8 shows `takeover%` moves 3.8× with the
operator's instructions alone. On the training course Emberflow the same two
models read 9.7 / 6.3% and 5.1 / 4.9% [?].

### 7.3 The executor result [?]

Same checkpoint, same course, same session, single-step versus
chunked-plus-ensemble execution:

- yaw reversals per second **2.80 → 1.02**;
- race time **106.1 → 105.7 s** (unchanged);
- takeover **12.3% → 15.8%** (worse).

**The executor transformed every smoothness metric and changed no outcome.**
`docs/METRICS.md` explicitly instructs that this must not be written up as "the
executor helped". That instruction is followed here.

---

## 8. The methodological result — the strongest material

`docs/METRICS.md` opens by stating that **metric selection turned out to be the
project's main scientific result** [?]. The evidence, in the order it should be
presented:

**(a) The protocol confound.** The eval protocol was changed to instruct "arm,
then do not touch the mouse", and the metric moved with the instruction [?]:

| run type | n | takeover% median | sgnY% median |
|---|---|---|---|
| free intervention (DAgger) | 7 | 48.0 | 19.3 |
| pre-protocol eval | 23 | 43.5 | 18.8 |
| eval protocol | 82 | **12.8** | 19.7 |

A **3.8× shift produced by a change in operator instructions.** Variance
explained by run type: `takeover%` 0.51, `sgnY%` 0.01. Consequence: no
`takeover%` comparison spanning 2026-08-24 is valid unless protocol-matched.

**(b) The best score was a failure.** `g3_h4_rearm_wild` scored the best
takeover ever recorded (1.8%) and failed the course; the operator's own note
reads that they did not intervene and it failed at the hard section. A second
case, `eval_show_g5big_vak5`, scored 3.4% — the lowest ever on that course — and
did not finish [?].

**(c) Completion carries no information — measured.** Permutation test, 25
discordant same-policy pairs, 2,000 draws: a DNF and a finish **of the same
policy** differ no more than two finishes do (p = 0.57–0.74 across four
metrics). The evidence criterion is therefore **duration, not completion** [?].

**(d) Offline ranking does not transfer — six documented occasions**, and the
α/τ square was run twice, once on contaminated data and once on data rebuilt
clean; it reproduced the same offline ordering both times and the live ordering
disagreed both times. **Clean data reproduced the ranking without redeeming
it** [?]. The g6 DAgger-share result in 7.1 is the seventh occasion and the
cleanest one.

**(e) What was built instead.** The takeover-disagreement family, measured only
during operator-intervention ticks, where the policy's prediction continues
while injection is suspended — so the policy's intent and the operator's
correction are recorded simultaneously. Coverage is 100% of rows in all 116
sidecar episodes [?]. The strongest term is `p/hY` (the ratio of what the
policy wanted to what the operator delivered), validated by permutation test
(share by policy 0.52, p = 0.003; split-half r = 0.61) [?].

- **Standing finding: `p/h` is under 1.0 everywhere.** Every generation
  under-commits relative to the operator at exactly the moments the operator
  intervened [?].
- **`commit` = |yaw| ÷ yaw-reversals-per-second** is the project's own
  construction: amplitude and stability are each individually gameable, their
  ratio is not [?].
- **Honest limits, and they belong on the slide.** `sgnY%` has split-half
  r = −0.00 within a flight — **a single flight is not quotable as a model's
  value** [?].

**(f) Failures are the course's, not the model's.** Mean-shift clustering of 330
takeover onsets over 33 flights and 21 models gives 13 clusters at 40–105 yd
resolution. **Not one is a single-model cluster; the minimum is 5 of 21
models.** `own%` ≈ 0 [?]. Restated on the ring map: rings 3, 4, 6, 10, 23, 24
take takeovers in 5–6 of 6 flights, 8 rings are hit by all three models, `own%`
by ring is 5–15% and 0% by cluster [?].

**Consequence, and this is the project's most useful engineering conclusion:**
the headroom is not in the model matrix. The clustering produced *the first
concrete data-collection instruction the project has produced* — not "collect
more data" but these coordinates [?].

**(g) Turn sharpness does not predict failure** (ρ ≤ +0.26); the sharpest turn
on the route, 97°, is followed by a segment with no takeover at all [?].

**(h) Held segments are good.** On stretches the policy held unaided, it tracks
the human line to **3.3–3.6 yd mean deviation**, against 32–38 yd on segments
where the operator took over — while running 13–27% slower than the reference
line [?].

---

## 9. Hypothesis pool

**Not a selection.** The presentation template requires exactly three, each
confirmed or refuted with a number, and the defence asks about the three
declared at the earlier проектно-технологічна практика. Which three go on the
slide is deferred (owner, 2026-09-20). This section is the pool they get picked
from: every claim the project has actually tested, with the number attached and
the verdict as the evidence currently stands.

Status vocabulary: **refuted** / **supported** / **split** (evidence points both
ways) / **open** (the measurement does not exist yet).

### 9.1 Perception

| # | hypothesis | status | the number |
|---|---|---|---|
| P1 | A per-frame detector that scores well on a held-out set is sufficient to navigate a route. | **refuted** | YOLO mAP50 **0.961** on an episode-disjoint holdout, and cannot pass a route on its own [?] |
| P2 | Replacing the perception stack end-to-end (v1 → `perception_v2`) improves flight outcome. | **split** | v2 is *smoother, not better*; the devlog records a split verdict where the forward half was settled by analysis and the rest was not [?] |
| P3 | More labelling closes the detection blackouts. | **refuted** | the blackouts are mostly *empty frames* — labelling does not fix them; 1,844 targets were then sampled from blackouts rather than along the timeline [?] |
| P4 | `FallbackDetector` beats either detector alone. | **open** | no ablation exists [?] |
| P5 | Per-frame detection quality predicts task completion. | **open** | never built; named in `METRICS.md` §8 as the exact measurement the perception argument needs [?] |

**P1 is the strongest single item in the pool** — one number, an obvious
intuition, and a clean refutation.

### 9.2 Policy and training

| # | hypothesis | status | the number |
|---|---|---|---|
| T1 | Offline holdout error ranks policies for live flight. | **refuted, repeatedly** | six documented occasions [?]; the α/τ square reproduced the same offline ordering on contaminated *and* on clean data while the live ordering disagreed both times [?]; and the g6 series **verified here** — offline error rises monotonically with DAgger share (0.7258 → 0.7390 → 0.7659 → 0.7980 → 0.8161 at 0/9.7/30/40/50%) while the live reference is the middle model |
| T2 | A trained policy beats trivial predictors on the offline holdout. | **refuted** | `repeat_prev` **0.6876** against the best policy's **0.7258**; the policy only beats the degenerate `zero`/`train_mean` (0.9028) |
| T3 | Adding recovery (DAgger) data reduces live intervention. | **split — confounded** | takeover 14.8/12.6% (`g6_baseline`) → 7.0/7.1% (`g6_clean_dag_w30`), but under a later-rescue regime that roughly doubled race time, with 1–3 policy-attributed losses per flight against 0 [?] |
| T4 | Chunked-plus-ensemble execution improves outcome over single-step. | **refuted** | same checkpoint, course and session: yaw reversals **2.80 → 1.02**, race time **106.1 → 105.7 s** (unchanged), takeover **12.3 → 15.8%** (worse) [?] |
| T5 | The policy commits as hard as the operator at the moments that matter. | **refuted (standing finding)** | `p/h` is **under 1.0 everywhere**, every generation; gen3/4/5 under-commit *more* than v1 did [?] |
| T6 | Training on one flight mode only costs generality. | **measured, unsettled** | `g6_default_only` 0.7380 and `g6_reverse_only` 0.7466 against the both-modes 0.7258 offline; live, the mode models rank *opposite to the owner's judgement* on `commit`, and `takeover%` cannot separate baseline from reverse-only [?] |
| T7 | Training is reproducible. | **supported** | `g6_clean_retrain` reproduces `g6_baseline` bit-for-bit — 126 of 126 state-dict tensors, max difference 0 [?]; verified here to the extent that both checkpoints report identical holdout metrics to four decimals |

### 9.3 Evaluation and methodology

| # | hypothesis | status | the number |
|---|---|---|---|
| M1 | `takeover%` measures the policy. | **refuted** | a change in *operator instructions* moved the median **48.0 → 43.5 → 12.8%**, a **3.8× shift**; variance explained by run type 0.51 for `takeover%` against 0.01 for `sgnY%` [?] |
| M2 | Completing the course carries information about the policy. | **refuted** | permutation test, 25 discordant same-policy pairs, 2,000 draws: a DNF and a finish of the same policy differ no more than two finishes do, p = **0.57–0.74** across four metrics [?] |
| M3 | Remaining failures are a property of the model. | **refuted** | 13 clusters, 330 onsets, 33 flights, 21 models at 40–105 yd resolution: **not one single-model cluster**, minimum 5 of 21 models, median 13; `own%` ≈ 0 and the conclusion is stable from 40 to 120 yd bandwidth [?] |
| M4 | Failures happen at the geometrically hard turns. | **refuted** | turn sharpness does not track takeovers, ρ ≤ **+0.26**; the sharpest turn on the route, **97°**, is followed by a segment with no takeover at all [?] |
| M5 | Losing detection biases the policy's recovery to the right. | **refuted** | 11/12, 14/10, 15/13 right/left per model; the owner's eval6 impression is not reproduced (stable 6/7) [?] |
| M6 | Per-ring offline error locates where live flights fail. | **refuted** | per-ring Spearman \|ρ\| ≤ **0.28**, permutation p ≥ **0.17**, over 25 rings [?] |
| M7 | A metric measured during operator intervention separates policies where `takeover%` cannot. | **supported, with a stated limit** | `p/hY`: share by policy 0.52, p = **0.003**, split-half r = **0.61**; orthogonal to `takeover%` (Spearman +0.17). The limit belongs on the same slide: `sgnY%` split-half within a flight is r = **−0.00**, so **a single flight is never quotable as a model's value** [?] |
| M8 | Takeovers are caused by the detector losing the ring. | **split — rule-order confounded** | in 42 of 65 onsets the target ring is already behind the aircraft, but the classifier tests "behind" before "undetected", and 21 of those 42 had the ring detected less than half the time in the second before closest approach [?] |

### 9.4 System feasibility

| # | hypothesis | status | the number |
|---|---|---|---|
| S1 | Vision-only navigation runs in real time on one consumer GPU. | **supported** | sustained **40–46 Hz** capture-to-actuation on an RTX 3070 (8 GB) in real recording sessions [?] |
| S2 | Ground truth can be obtained without an environment API. | **supported** | the addon's pixel strip decodes with **0 checksum failures** across every recording and 0 decode failures on the 38-episode atlas set [?] |
| S3 | The policy holds a human-quality line when it holds at all. | **supported** | on unaided segments the policy tracks the human line to **3.3–3.6 yd** mean deviation, against 32–38 yd on segments with a takeover — at 13–27% slower than the reference [?] |

### 9.5 How to pick three

Three considerations, for when the decision is made:

1. **The template asks for the hypotheses declared at the earlier practice.** If
   a registered set exists, it wins over anything in this pool, and the pool's
   job becomes supplying each one's number.
2. **A defensible set spans the three subsystems**, because that is the actual
   shape of the project's finding — the evaluation measured the wrong thing in
   perception (P1), in execution (T4), and in policy selection (T1). That is
   `METRICS.md`'s own "spine" and it is the most coherent story available.
3. **At least one supported hypothesis** is worth including if the supervisor
   reacts badly to three refutations — M7 or S1 both carry numbers. The
   refutations are stronger material, but they need framing: each one is a
   measurement that redirected the work, not a thing that went wrong.

## 10. Literature and analogues

Compiled 2026-09-20 from publication listings. **Citation details — authors,
venue, year, arXiv id — come from those listings, not from reading each paper
end to end. Verify every entry against the paper itself before the reference
list is final**, and read at least the five marked ★ properly: they are the ones
the report makes claims about.

The repository itself contains no bibliography; this section is the first one
the project has.

### 10.1 «Огляд наукових робіт» — works used, and what was taken

| № | work | what is used in the МКР | comment |
|---|---|---|---|
| 1 ★ | Zhao T. Z., Kumar V., Levine S., Finn C. **Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware** (ACT). RSS 2023, arXiv:2304.13705 | The chunked action policy: predict a sequence of future actions rather than one action per step, to shorten the effective horizon and stop errors compounding. MountNav's policy is this idea at `horizon = 8`, `stride = 2` | Direct methodological ancestor. ACT uses a CVAE plus transformer over images and joint angles; MountNav's policy consumes detector output and telemetry, `img_embed = 0` — no image embedding. Adaptation, not reimplementation |
| 2 ★ | Ross S., Gordon G., Bagnell J. A. **A Reduction of Imitation Learning and Structured Prediction to No-Regret Online Learning** (DAgger). AISTATS 2011 | The recovery-data protocol: run the learner, let the expert correct it, aggregate those corrections into the training set. `docs/DAGGER_PROTOCOL.md` is this, with the intervention recorded as takeover spans | Addresses exactly the covariate shift MountNav suffers — a behaviour-cloned policy leaving the demonstrated distribution and not knowing how to return. The g6 DAgger-share series (§7.1) is the experiment |
| 3 ★ | Pearce T., Zhu J. **Counter-Strike Deathmatch with Large-Scale Behavioural Cloning**. IEEE CoG 2022, arXiv:2104.04258 | The closest precedent for the whole setup: an agent playing a commercial game **from pixels with no API**, trained by behavioural cloning, running in real time | Their own framing — no API is available, so algorithms must train and run in real time, which precludes many RL algorithms — is MountNav's constraint verbatim, and it is the strongest external justification for the non-goal "no end-to-end RL". Their two-stage structure (95 h of scraped public play, then 190 k frames of clean expert demonstration) is the same shape as MountNav's clean-optimal set plus DAgger mix |
| 4 ★ | Oquab M., Darcet T., Moutakanni T. et al. **DINOv2: Learning Robust Visual Features without Supervision**. arXiv:2304.07193, 2023 | The frozen backbone the perception heads sit on. Used without fine-tuning; the project's own sanity check confirmed the features separate ring from non-ring on this renderer before anything was built on them [?] | The de-risking step, not an architectural commitment |
| 5 | Redmon J., Divvala S., Girshick R., Farhadi A. **You Only Look Once: Unified, Real-Time Object Detection**. CVPR 2016, arXiv:1506.02640 | The single-pass detection formulation behind the two-class ring detector | Used through a modern implementation, not the 2016 network. Cite the lineage, and cite the actual version used for the numbers |
| 6 ★ | Schäfer L. et al. **Visual Encoders for Data-Efficient Imitation Learning in Modern Video Games**. arXiv:2312.02312, ALA @ AAMAS 2025 | External evidence for the exact design choice MountNav made: pre-trained encoders such as DINOv2 against task-specific end-to-end training, in Minecraft, CS:GO and Minecraft Dungeons | The most directly comparable methodology paper found. Their finding — end-to-end training works with low-resolution images and minutes of demonstration, but pre-trained encoders help depending on the game — is the question MountNav answered by choosing frozen DINOv2 |
| 7 | Baker B., Akkaya I., Zhokhov P. et al. **Video PreTraining (VPT): Learning to Act by Watching Unlabeled Online Videos**. NeurIPS 2022, arXiv:2206.11795 | Precedent for obtaining action labels at scale without instrumented recording, via an inverse dynamics model over ~70 k h of filtered video | **Contrast, not use.** MountNav gets labels from the in-game telemetry strip and from `evdev` capture of the operator's real input, so labels are exact rather than inferred — at the cost of a dataset measured in tens of episodes rather than tens of thousands of hours |
| 8 | Kaufmann E., Bauersfeld L., Loquercio A. et al. **Champion-level drone racing using deep reinforcement learning** (Swift). *Nature* 620, 982–987 (2023) | The real-world counterpart of the same task: fly a vehicle through an ordered sequence of gates, faster than a human | **Contrast.** Swift is RL trained in simulation plus a residual model for the reality gap, with onboard state estimation. MountNav is imitation from human demonstration with no simulator and no state estimate. Both reach the same problem from opposite directions |
| 9 | Hanover D., Loquercio A., Bauersfeld L. et al. **Autonomous Drone Racing: A Survey**. IEEE T-RO 2024, arXiv:2301.01755 | The framing of gate-based visual navigation as a research area, and the standard decomposition into perception, planning, control and state estimation | The survey's own statement that deep-learning gate detection is the de facto standard in drone racing places MountNav's detector in an established lineage rather than an ad-hoc choice |

**Reading order, if time is short:** 3 (the setup), 1 (the policy), 2 (the data
protocol), 6 (the encoder choice), 8 (the ambition).

### 10.2 «Порівняння аналогів»

Five analogues against six characteristics. The axis that matters is the
combination in the last two columns: nobody else in this table both works
pixels-only without an API **and** learns from human demonstration on one
consumer GPU.

| характеристика | Swift (Kaufmann 2023) | CS:GO BC (Pearce 2022) | VPT (Baker 2022) | API/memory-reading bots | input macros | **MountNav** |
|---|---|---|---|---|---|---|
| Pixels as the primary input | − (state estimate + gates) | + | + | − | − | **+** |
| Works without an environment API | + (real world) | + | + | − | − | **+** |
| Learns from human demonstration | − (RL in simulation) | + | + | − | − | **+** |
| Real time on consumer hardware | + (onboard) | + | − (training scale) | + | + | **+** (40–46 Hz, RTX 3070 8 GB) |
| Generalises to an unseen course | + | + (maps) | + | − | − | **not demonstrated** — see §5 |
| Cost | very high (hardware, track, team) | high (95 h scraped + 190 k expert frames) | very high (~70 k h video, industrial compute) | low | very low | **low** (one GPU, solo, tens of episodes) |

**Where MountNav is genuinely weaker, and the report should say it plainly:**

- **Generalisation to unseen terrain is not demonstrated.** The holdout course
  shares terrain with a training course (§5); it is a leak guard, not a
  transfer test. Both drone-racing analogues and the CS:GO agent do better on
  this axis.
- **Data scale is three orders of magnitude smaller** than VPT or the CS:GO
  pre-training set. 38 episodes / 124,313 ticks [?] against 5.5 M frames and
  ~70 k h respectively.
- **No unaided completion yet.** Swift beat human champions; MountNav flies
  under bounded human rescue.

**Where MountNav is genuinely stronger:**

- **Exact action labels without an inverse dynamics model.** The telemetry
  strip plus `evdev` capture gives ground truth that VPT has to infer and that
  the CS:GO work labels by automated heuristics.
- **The evaluation apparatus.** None of the analogues addresses the problem
  §8 addresses — that under human-rescued evaluation the obvious metric
  measures the operator. That is where the thesis's own contribution sits.

## 11. Readiness — what the defence is actually assessing

The supervisor's letter requires the report to reflect **95–100% readiness** of
the МКР, and the presentation to give a completion percentage per chapter.

**The chapter structure of the МКР does not exist yet in any document in this
repository.** Slides 7, 10 and 14 (per-chapter results and percentage) cannot be
filled until it does. This is the second blocking gap, after §10.

What can be said about readiness on the engineering side:

- **Built and working:** capture, telemetry decode, recorder (frozen format),
  perception, chunked policy, actuation, speed controller, live control UI,
  evaluation apparatus, ring-map metrics.
- **Measured:** everything in §§6–8.
- **Deliberately not built:** traversability head; A→B point-to-point mode;
  ground-mount generalisation.
- **Known open:** per-frame → task-completion correlation (§6);
  `FallbackDetector`'s benefit over either detector alone — no ablation exists
  [?]; whether `p/hY` becomes a ranking metric and at what sample size [?].
- **The honest headline:** the system flies every course under bounded human
  rescue, and no model yet completes the holdout course unaided. The evidence
  criterion the project adopted is duration under rescue, not completion, and
  §8(c) is the measurement that justifies it.

---

## 12. Open — needs the owner

1. **Гентош Л.І.'s position** for the title slide.
2. **Which three hypotheses were declared at the проектно-технологічна
   практика.** The template asks about those specifically; §9 proposes three
   from the evidence, but if a different three were registered, those are what
   the defence will ask about.
3. **The МКР chapter structure** — needed for the per-chapter slides (§11).
4. **The literature** — §10 now exists (9 works, an analogue table). Every
   citation needs checking against the paper itself, and the five marked ★
   need reading properly before the report claims what they say.
5. **Whether `wild_preserve_stalom` may be called a holdout at the defence**
   without the terrain-sharing caveat. Recommended: state the caveat; a reviewer
   who finds it unaided is worse than one who is told.
