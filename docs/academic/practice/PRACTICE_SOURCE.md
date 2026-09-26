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

## 2. Problem statement — settled by the supervisor, 2026-09-24

**No longer my proposal.** Леся Ігорівна rewrote these in `Правки.docx`; the
Ukrainian wording is authoritative and reproduced verbatim in
`review/REVIEW_2026-09-24.md` §1. In English, for working with:

- **Мета.** Reduce the prediction error of the agent's control actions **under
  temporary loss of checkpoint visibility**, by improving the vision-guided
  navigation method through **combining visual features with telemetry,
  weighted by checkpoint visibility**.
- **Об'єкт.** Vision-guided navigation in a dynamic environment with obstacles
  **under incomplete checkpoint visibility**.
- **Предмет.** Methods of forming the control-action sequence from combined
  visual features and telemetry, **accounting for checkpoint visibility**.
- **Наукова новизна.** The method improved by *coordinated* combination of
  visual features and telemetry **with their contribution changing according to
  checkpoint visibility**.
- **Практична цінність.** The software complex, with **copyright registration
  certificate № 150811, 10.09.2026**.

**What this means for this file.** The supervisor has framed the whole thesis
around **the sliding gate** (§3.7) — the mechanism this file already named as
the strongest novelty claim. The framing is right and the mechanism is real.

**But its headline number is not safe**, and that is now the most important
open issue in this tree. The 1.068 → 0.891 RMSE comparison she placed in the
мета, the новизна, slide 10 and conclusion 2 was **retracted by this project on
the day it was measured** (`docs/devlog.md:6359`): RMSE favoured the image
branch because it hedged harder, and on a scale-invariant metric the ordering
reverses. It is also a gen2 measurement, and **no g6 model without an image
branch exists**, so the current generation has no evidence either way.
`review/REVIEW_2026-09-24.md` §4 carries the full trace and the single training
run that would close it honestly.

**Seven завдання** were also written by her and go into the blank verbatim —
`review/REVIEW_2026-09-24.md` §2, applied in `02_завдання_v2.docx`.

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

**Run from this tree on 2026-09-20: `1,376 passed, 3 skipped in 26.41 s`.**
Not quoted from a document — executed. (`docs/devlog.md` records 1,354 passed /
3 skipped on 2026-09-18; the suite has grown by 22 tests since.) A suite that
runs in **under thirty seconds** is a suite that actually gets run, which is the
property that matters.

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
  **40–46 Hz** in real sessions — corroborated by the flight cards' own `hz`
  column: 42.3, 42.9, 43.0 and 43.8 Hz on four of the five g6 flights that
  record it, and 35.5 Hz on eval17, the one with the stall problem (§7.2).
- **Perception (`perception_v2`).** Four stages with a frozen contract,
  `Frame → Observation → Decision → Detection`: a two-class YOLO plus two heads
  over a frozen DINOv2 backbone, with **selection as a pure function over stored
  raw evidence**. That purity is what lets a selection policy be re-run offline
  against recorded evidence instead of re-recorded. **Verified in
  `perception_v2/types.py`:** nine frozen dataclasses — `Box`, `PatchGrid`,
  `Preprocess`, `Observation`, `Candidate`, `ClassDecision`, `Decision`,
  `ClassDetection`, `Detection` — across the modules `observe`, `select`,
  `emit`, `pipeline`, `record`, `metric`, `config`, `compat`.
- **Policy.** Chunked behavioural cloning over two branches — a frozen
  ResNet18 on the frame and an 18-column feature vector — fused through a
  measured gate. Full architecture in §3.6, the gate in §3.7.
- **Abilities.** A deterministic four-rule proprioceptive controller
  (`actuation/speed_control.py`), **not** a learned policy.
- **Actuation.** `UInputActuator` over `evdev`/`uinput`, at
  **0.1253°/count (7.98 counts/degree)** — `DEG_PER_COUNT` in
  `actuation/uinput_actuator.py:56`, verified. The game runs under Wine/Proton;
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
| D4 | Explicit safety/recovery state machine (`VISIBLE`/`LOST`/`STALLED`/`DISMOUNTED`/`ABORT`) — verified in `tracking/tracker.py`, a ladder off *time since the last real detection*, with `DISMOUNTED` coming straight from telemetry and overriding everything | none | without it, failure runs produce garbage logs |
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

### 3.6 The policy architecture — verified from `policy/model.py` and the state dict

`HybridPolicy`, and every layer width below was read out of
`g6_baseline.pt`'s own tensors, not from a document.

```
frame 144×256 ──▶ ResNet18 (conv frozen) ──▶ 512 ──▶ [GATE] ──┐
                                                              ├──▶ concat 576 ──▶ 256 ──ReLU──▶ horizon×2
18 features ────▶ Linear(18→64) + ReLU ───▶ 64 ───────────────┘
```

| layer | shape | source |
|---|---|---|
| `vec_encoder.0.weight` | (64, 18) | 18 features → 64 |
| `head.0.weight` | (256, **576**) | 512 image + 64 vector |
| output | `horizon × 2` = 8 × (Δyaw, Δpitch) | degrees per tick |

`freeze_backbone = True`, `target_shift = 1`, so one forward pass covers nine
ticks.

**Correction worth recording:** `img_embed = 0` in the checkpoint meta does
**not** mean the image branch is absent. `img_dim = self.img_embed or
BACKBONE_DIM` — zero selects `nn.Identity()`, i.e. the image features enter the
head at their full 512 width with *no bottleneck*. The bottleneck is the opt-in.

**The eighteen features, verified in order:**

| # | column | what it is |
|---|---|---|
| 0–2 | `cur.uv.0`, `cur.uv.1`, `cur.present` | current ring, screen coordinates + presence |
| 3–5 | `nxt.uv.0`, `nxt.uv.1`, `nxt.present` | next ring |
| 6–8 | `telem.glide_speed`, `telem.is_gliding`, `telem.is_falling` | proprioception from the strip |
| 9–10 | `@facing_rate`, `@facing_delta:0.50` | **measured turn rate** — see §4.4(a) |
| 11–14 | `@cur.log_age`, `@cur.last_size`, `@cur.seen`, `@cur.recency:0.30` | how stale the current detection is |
| 15 | `@nxt.recency:0.30` | same, next ring |
| 16–17 | `@glide_decel`, `@boost` | derived energy state |

Six of eighteen are raw detection, three are raw telemetry, **nine are derived**
— and the derived ones include the single most valuable column in the set.

### 3.7 The sliding gate — the mechanism most worth claiming as novel

Verified from the checkpoint meta: `gate = sliding`, `gate_alpha = 0.1`,
`gate_tau = 0.3`, `gate_cols = [14, 15]` — the two recency columns, i.e. *"has
either ring been seen recently"*.

The forward pass, verbatim in effect:

```python
present = vectors[:, gate_cols].max(dim=1, keepdim=True).values   # any ring detected
img = img * (1.0 - (1.0 - gate_alpha) * present)                  # detected -> 0.1, lost -> 1.0
```

So the image branch is attenuated to **10%** while a ring is in view and runs at
**full strength the moment detection is lost.**

**Why it exists, and this is the argument that makes it a contribution.** The
two branches were measured to win in *opposite* regimes:

- as pixel influence rises, steering toward the ring falls **92.6% → 75.5%** —
  an image of the course is an absolute position fix, and the policy prefers
  **recalling the course** to reading the ring in front of it;
- and yet the same branch was reported as the **best available input when no
  ring is visible** — rmse **0.891** against the detection-only policy's
  **1.068**. **That half is retracted** (`docs/devlog.md:6359`): the comparison
  is an RMSE artifact, the ordering reverses on a scale-invariant metric, and
  no g6 model without an image branch exists to re-test it. **Do not quote it.**
  The deliverables cite the dose-response instead.

> Gating routes each branch to the regime it wins in rather than averaging the
> two.

This is the same course-memorisation failure as §4.4(b), but turned into a
mechanism instead of being removed. It is a defensible novelty claim: not a new
architecture, but a **measured, regime-switched fusion rule between a
perception-derived signal and a raw-pixel signal, where the second is known to
memorise.**

**The honest cost, stated in the code's own docstring:** the image branch now
receives gradient only from no-detection frames — **~13% of the training set** —
so it trains on far fewer samples than an ungated hybrid would.

`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md` §2.6 already describes this as
a standalone method, in Ukrainian, vetted for the copyright filing. **Reuse that
wording rather than inventing new terminology.**

### 3.8 The deterministic half — the speed rule

`actuation/speed_control.py`. **All twelve thresholds verified in the source on
2026-09-20**, and they match what the registration material states: `SLOW_SPEED
35.0`, `SLOW_CLEAR_SPEED 45.0`, `SLOW_REARM_S 8.0`, `FALL_SPEED 20.0`,
`ESCALATE_AFTER 2`, `RECHARGE_BELOW 3.0`, `min_charges 2.0`, `IMPACT_LOSS 50.0`,
`LOSS_WINDOW_S 0.5`, `GROUND_HOLD_S 0.5`, `IMPACT_HOLD_S 1.0`, `COOLDOWN_S 1.5`.

Five behaviours, driven **by telemetry alone** — no image, no detector, no
network. Deliberately: if it misfires, a rule is to blame and the error is
reproducible.

| rule | emits | fires/race | what sized it |
|---|---|---|---|
| `GROUNDED` | ascent | 0.84 | 46 ground episodes, median 0.54 s; 54% exceed the 0.5 s hold, which is what separates *landed* from *clipped terrain* |
| `SLOW` | surge | 1.00 | threshold 35, edge-triggered, re-arms only above 45 |
| `FALLING` | surge | 0.58 | 53 fall episodes, median 0.46 s |
| `RECHARGE` | recovery | — | charges below 3.0 |
| `IMPACT` | *suppresses the others* | — | ≥50 speed lost within 0.5 s, on **0.393%** of ticks (median drop 82) — rare and clean |

**The headline number: 2.42 presses per race over 31 clean runs, against a
human mean of 15.3.** A 6.3× reduction — and §4.3 establishes that *fewer*
presses is the better flying, since the episodes labelled `optimal` were the
worst in the set at 30.4 presses per race. The deterministic rule lands on the
right side of that relationship without being told to.

**Three design points worth a paragraph each in the thesis:**

1. **`IMPACT` suppresses rather than triggers.** Hitting terrain is
   momentum-based; boosting into a wall you are still scraping wastes a charge
   and pushes you further in. The rule waits for *"no further major loss for
   `impact_hold_s`"* before allowing any press.
2. **Escalation.** After two ineffective rescue attempts the action is upgraded
   from surge to the stronger ability. Repeating an action that is not working
   only spends a limited resource.
3. **The absolute re-arm, which exists because hysteresis disabled the rule for
   an entire race.** In the measured case median speed was 43.6 and never
   crossed the clear threshold of 45, so `SLOW` fired once and the aircraft
   spent **46.0 s — 41.2% of the race — below threshold with the rescue rule
   switched off** [?]. `SLOW_REARM_S = 8.0` is the fix. This is a compact,
   self-contained control-engineering anecdote and it is worth telling in full.

**A measurement that redirected the design:** of ticks below speed 35, **91%
are already calm** (loss under 10 over 0.5 s). So a speed-delta gate on `SLOW`
would remove 9% and belongs on `IMPACT` instead — *being slow and being in a
crash are near-disjoint.* Only `ascent` and `surge` are ever emitted; no path
produces `whirl` or `brake`.

### 3.9 Temporal ensemble — why the commands are smooth [?]

Each forward pass yields a plan eight ticks ahead, and new plans arrive faster
than old ones expire, so several overlapping plans cover any given tick. They
are averaged with weights `w = exp(−0.3 · i)` in the plan's age `i`, at most
eight plans held at once.

The sizing argument is the good part: **spurious control deviations last about
80 ms (90th percentile 175 ms), and the averaging window spans roughly 170 ms**,
so they cancel. The cost is reaction latency, which is why the decay constant is
exposed in the interface rather than fixed.

### 3.10 An architectural claim that is not yet a measured result

Both the race mode and the point-to-point mode emit a common `NavTarget`, so
the planner is target-agnostic. The unification is built and flyable on the
pure-pursuit path — but what actually flies is the chunked policy, which
consumes `Detection` plus telemetry directly and **never constructs a
`NavTarget`**. `PROJECT.md` §1 says so explicitly. It stands as an architectural
claim only, and the report must not upgrade it.

## 4. The path — what was built, and what it cost

History is legitimate material here; the report is expected to show the route,
not just the destination. The record is `docs/devlog.md` — **127 entries,
15,720 lines, 2026-08-02 to 2026-09-18** (counted). Everything in this section
is sourced from it and carries `[?]` unless separately verified.

### 4.1 The phases

| phase | what | outcome |
|---|---|---|
| 0–2 | addon, decoder round-trip, recorder, replay harness | 0 checksum failures across every recording [?] |
| 3 | loop skeleton, classical-CV perception | **ceiling reached** 2026-08-07 — classical CV could not hold a ring [?] |
| 4 | auto-labelling from the CV detector | **superseded** 2026-08-07 — you cannot bootstrap labels from a detector that is not good enough [?] |
| 5 | learned perception: frozen DINOv2, trained head, then YOLO | met 2026-08-21 [?] |
| 6 | traversability head | **deliberately not built** — no measurement existed that would have said whether it helped [?] |
| 7 | live actuator | done 2026-08-21, **brought forward** at the owner's request [?] |
| 8 | chunked action policy — the centrepiece | built 2026-08-22, flies [?] |
| 9 | two-class perception, stages, labelling scheme | done 2026-08-23 [?] |
| 10 | DAgger, eval protocol, the policy generations | 2026-08-24 → 08-26 [?] |
| 11 | `perception_v2` | done 2026-08-26 [?] |
| 12 | rule-based speed controller, ability actuation | done 2026-08-27 [?] |
| 13 | dataset rebuild, gen5 | superseded 2026-09-08 [?] |
| 14 | **atlas / g6** — frozen recorder, clean set, matched baseline | current, from 2026-09-08 |

### 4.2 The perception ladder, in order

1. **Classical CV** — ceiling reached in five days. The devlog entry is titled
   exactly that [?].
2. **Frozen DINOv2, nearest-centroid** (`DinoRingDetector`, 2026-08-08). A
   de-risking probe first: 20 gold-labelled positives against negatives, CLS
   embeddings from `facebook/dinov2-small` on CPU, no fine-tuning — to establish
   that a backbone pretrained on natural images says anything useful about a
   game renderer *before* building on it [?]. It did.
3. **A trained head** on frozen features (2026-08-18) — first real result,
   beats nearest-centroid [?]. An `MlpHead` was tried and **not adopted: a real
   negative result, recorded as one** [?].
4. **YOLO, at the supervisor's direction** (2026-08-21) — and it won decisively
   on the corrected dataset [?]. Verified metrics in §6.2.
5. **`FallbackDetector`** (2026-08-21) — YOLO's precision with the trained
   head's recall. Never ablated (§6.3) [?].
6. **`perception_v2`** (2026-08-25/26) — the rebuilt four-stage stack [?].

**Verified in `src/mountnav/perception/`:** the `Detector` protocol with five
independent implementations — `HsvRingDetector` (classical CV),
`DinoRingDetector`, `TrainedHeadDetector`, `YoloRingDetector` and the composing
`FallbackDetector` — plus `PerceiverDetector` bridging to `perception_v2`. Every
rung of the ladder is still in the tree and still runnable, which is what makes
the comparison in §6.2 reproducible rather than remembered.

**A labelling bug worth telling:** a gold/blue ring-colour split that looked
like a real visual class turned out to be **a sampling artifact** (2026-08-21).
Four experiments were re-run on the corrected dataset [?]. This is the cheapest
possible illustration of why the dataset, not the model, is where the errors
live.

### 4.3 The pivot — 2026-08-22

The thesis direction settles on the **chunked action policy**: imitation, not
pursuit. The reason is in the data, not the literature — the human's per-tick
mouse deltas are slices of a motor program, so a chunk is the unit there is data
for (§3.5, D3). Two days later the same reasoning inverts the ability side into
a deterministic rule.

**Behaviour cloning copies demonstration quality — confirmed live** (2026-08-22),
which is why the g6 set is *clean-optimal* runs and why the dataset audit
(2026-08-27) mattered: it found that the episodes labelled `optimal` were **the
worst flying in the set**, at 30.4 ability presses per race against the good
runs' 0–7 [?]. A label that says "optimal" is not evidence that it is.

### 4.4 Two findings that belong in the thesis on their own merits

**(a) Proprioception beats perception, by a measured factor** (2026-08-25).
An input ablation, reproduced on two independent holdouts:

| holdout | `u,v` only | `+facing_rate` (2 cols) | all 23 columns |
|---|---|---|---|
| new (846) | 2.862 | 2.742 | 2.668 |
| old (553) | 1.799 | 1.718 | 1.666 |

Decomposed: adding **two columns of measured yaw rate** buys −0.120 / −0.081,
and adding **the other nineteen** buys −0.074 / −0.052. So `facing_rate`
delivers **~61% of everything the full feature vector contributes and outweighs
the entire detection-metadata and telemetry block by 1.6×** — reproduced
independently on both holdouts [?].

> It is the only input that tells the policy whether the character actually
> turned.

Two consequences the report should draw: feature engineering over *which
detection columns to include* is a dead end (the other nineteen are mutually
redundant to within 0.036), and the agent's own motion is a more valuable
signal than any refinement of what it sees. **The missing cell is honest and
should be stated:** dropping `facing_rate` alone from the full model was never
run [?].

**(b) The image branch memorises the course** (2026-08-24). Two hypotheses
were registered and **both were falsified by the measurement**:

- *stale inputs were the problem* — falsified: retraining with current inputs
  left `train_mse` essentially unchanged (0.0476, holdout 0.813 against the
  vector policy's 0.775);
- *freezing the backbone stops the memorisation* — falsified: with a frozen
  trunk, `train_mse` still falls to **0.0357, below anything the vector policy
  ever reaches (~0.098)**, while holdout RMSE degrades **monotonically from
  epoch 10 (0.829) to epoch 60 (0.896)** — against a zero-output baseline of
  0.908 [?].

> The memorising capacity is not the trunk. A frozen ImageNet ResNet18's 512-d
> embedding is by itself expressive enough to fingerprint individual frames.

This is why the shipped policy has **`img_embed = 0`** (§3.4, verified): the
pixel branch was removed because it was measured to be a course-memory module,
not because of a design preference. It is also a clean, textbook demonstration
of overfitting with a registered prediction in front of it.

### 4.5 The failures the project caught in itself

These belong in the report. A reviewer trusts a project more for finding its own
errors than for having none.

- **A metric wrong by 14×, undetected for weeks.** `takeover_pct` read from
  `policy.jsonl` on a compacted episode: compaction rewrites that file keeping
  takeover runs plus padding, so the numerator survives and the denominator does
  not. Measured on `g3_h4_rearm_wild`: **26.44% against a true 1.84%** [?].
- **A clustering method that chained.** The largest "cluster" was 150 onsets
  smeared along ~900 yd with a centroid in open air *inside* the loop, where no
  flight ever passed. **Every 2-D cluster figure before 2026-08-28 is an
  artifact and must not be quoted.** Replaced with Gaussian mean-shift [?].
- **A framing error in an ablation round.** A twelve-model round concluded "the
  inputs do not matter" — because every model in it carried `facing_rate`. The
  devlog records the correction as *"my error in framing the round, not a
  property of the model"* [?].
- **A trainer that would have trained on the held-out course** and called it the
  previous generation — caught 2026-09-10, before any result was drawn from it [?].
- **A recorder field that silently clamped 3.14% of in-race ticks** (§3.3).
- **A UI bug hunted three times** before the real recurring trigger was found
  (2026-08-23) [?].

### 4.6 The retirements

The project deletes its own history deliberately, and the amounts are worth
quoting as a data-management result:

- **2026-08-27:** labels-only compaction — 18 retired demonstrations, **257.6
  GiB freed** [?].
- **2026-09-05:** the retirement — **138 episodes and 107 checkpoints deleted**,
  1,364 labelled frames lifted out first. The `mvp` stage is kept *declared* so
  old references resolve to an honest answer rather than a `KeyError`; its
  labels (1,582 records) survive but are **orphaned — every episode they point
  at is gone.** Verified in `data/stages.json`.
- **2026-09-18:** the 7 pre-g6 `dag_*` episodes retired, **51.64 GiB** of frames
  deleted — but 13,839 observation and detection rows for them survive, written
  before compaction [?].

> Artifacts that cannot reach their own inputs only look reproducible.
> — `data/stages.json`, on why the frozen `mvp` stage was deleted anyway

## 5. The data

**Everything in 5.1 and 5.2 was verified on 2026-09-20** against
`data/course_plan_atlas.json`, the episode directory listing, and the training
checkpoints' own `meta`. No episode contents were opened.

### 5.0 Scale, in frames and flight time — scanned 2026-09-27

Every episode's `manifest.json` and `ticks.jsonl` read directly (owner asked
for this on 2026-09-27; it is the first time this tree has opened
`data/episodes/`). Frames are the manifest's `n_frames`; time is the span of
`telem.game_time`, the in-game clock; "operator" means `action.source ==
"human"`.

| набір | заїздів | кадрів | тактів | тактів оператора | з рухом миші | час | час оператора |
|---|---|---|---|---|---|---|---|
| чисті демонстрації | 38 | 124,313 | 124,313 | 124,103 | 71,606 | 46 хв 25 с | 46 хв 21 с |
| виправлення (DAgger) | 36 | 43,375 | 147,274 | 29,172 | 22,631 | 55 хв 42 с | 11 хв 02 с |
| оцінювальні заїзди | 29 | 30,819 | 132,508 | 12,813 | 10,192 | 52 хв 05 с | 5 хв 02 с |
| **g6 разом** | **103** | **198,507** | **404,095** | **166,088** | **104,429** | **2 год 34 хв** | **1 год 03 хв** |
| дог6 (архів) | 11 | 19,238 | 19,238 | 16,636 | 11,017 | 13 хв 14 с | 11 хв 27 с |

- **Recording rate 43.7 Hz**, measured as ticks ÷ elapsed game time — inside
  the 40–46 Hz the documents claim, now measured rather than quoted.
- **0 decode failures across all 114 episodes.** That `[?]` is resolved.
- **124,313 ticks on the clean-optimal set** — exactly the devlog's figure.
  Resolved.
- **402,866 of 404,095 g6 ticks are in-race** (99.7%); the rest is the moment
  before the start gun.
- Average episode: **90 s**.
- Of the operator's 1 h 03 m at the controls, **63% of ticks carry actual mouse
  movement** (104,429 of 166,088) — the rest are held-steady ticks.
- Policy-controlled time across g6: **1 h 30 m** (238,007 ticks).

**Two cautions when quoting these.**

1. `n_frames` is what was **recorded**, not what is still on disk. DAgger and
   eval episodes were pruned to their takeover spans afterwards (`frames.bin`
   only — ticks stay dense), so 43,375 and 30,819 are the recorded counts, and
   far fewer frames survive. The clean-optimal 124,313 are intact.
2. On DAgger and eval runs a non-zero `dyaw`/`dpitch` is usually the **policy**
   steering, not the operator. The operator columns above are conditioned on
   `action.source == "human"`, which is why they are much smaller than the
   raw movement count.

**Uncompressed, the clean-optimal set alone is ≈715 GB** at 6.17 MB per frame.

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
`epochs = 8`, `lr = 3e-4`, `batch_size = 64`, `vec_embed = 64`, `img_embed = 0`
(no bottleneck — §3.6), `freeze_backbone = True`, `gate = sliding` at
`alpha = 0.1` / `tau = 0.3`, perception `v2`, model `hybrid`.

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

### 6.1 The detector dataset — verified 2026-09-20 by counting `data/yolo/`

| set | classes | train | val | negatives | boxes |
|---|---|---|---|---|---|
| single-class (mvp, retired) | `ring` | 1,226 | 354 | — | — |
| two-class `hybrid` | `ring_current`, `ring_next` | 1,010 | 131 | — | — |
| two-class `hybrid_weighted` (current) | `ring_current`, `ring_next` | **1,109** | **132** | 68 train / 16 val | 1,009 + 622 train, 116 + 61 val |

**Two things are worth saying about this table at a defence.**

1. **The whole detector rests on ~1,240 hand-labelled frames.** That is the
   real cost centre of the project — not GPU time. It is also the direct
   consequence of D1 (§3.5): a frozen backbone with a small head is what 10³
   labels can support, and an end-to-end policy is not.
2. **6.1% of the training images are deliberate negatives** — frames with no
   ring at all. They exist because of the blackout finding (§6.3): the frames
   where the detector produced nothing turned out to be mostly frames with
   nothing in them.

The split is by frame, not by episode, in `hybrid_weighted`; the **episode-
disjoint** evaluation that the 0.961 figure comes from is a separate
arrangement [?].

### 6.2 Detector metrics — verified from `runs/detect/*/results.csv`

Model `yolo11n`, `imgsz = 960`, `batch = 8`.

| run | epochs | best mAP50 | best mAP50-95 | final precision / recall |
|---|---|---|---|---|
| `yolo_e40_weighted` | 40 | **0.9612** | 0.8075 | 0.951 / 0.895 |
| `yolo_e40-2` | 40 | 0.9406 | 0.7996 | — |
| `yolo_hybrid-2` | 200 | 0.9950 | **0.8455** | 0.973 / 0.500 |
| `yolo_hybrid-6` | 200 | 0.9572 | 0.8093 | 0.982 / 0.920 |
| `yolo_lab2` | 40 | 0.8255 | 0.6820 | — |
| `smoke_patience` | 2 | 0.6540 | 0.4970 | — |

**`0.9612` corroborates the 0.961 quoted in `docs/METRICS.md`** — that marker
is now resolved against the artifact. The document attributes it to an
episode-disjoint holdout over `run20/run4/run22`; the run on disk that produces
it is `yolo_e40_weighted`, so the *number* is confirmed and the *split it was
computed on* still needs one check before it is quoted as episode-disjoint.

**Read `yolo_hybrid-2` carefully before quoting it.** Its best mAP50 is 0.9950,
and its final epoch reads precision 0.973 with **recall 0.500**. A model that
finds half the rings with high confidence is not a better detector for this
task; it is the exact failure mode the next section is about.

### 6.3 What the detector cannot do, and it is the project's sharpest result

- **YOLO wins every per-frame metric and cannot pass a route on its own** [?].
  0.9612 mAP50 against zero completed courses on detection alone.
- **Nothing in that metric measures temporal sustain or multi-ring
  disambiguation** — the two capabilities completing a race actually
  requires [?]. `mAP50` asks "is there a ring here, in this frame". The task
  asks "is this the same ring as 400 ms ago, and is it the one I am supposed to
  be flying at".
- **Per-frame → task-completion correlation was never built.** `METRICS.md` §8
  names it as the exact measurement the perception argument needs, and its
  absence is an honest gap to declare rather than hide [?].
- **More labelling does not close the blackouts, because the blackouts are
  mostly empty.** The detection-rate gap between clean flights and policy
  flights is ~20 pp; that drove targeted labelling of 1,844 frames sampled
  *from the blackouts* rather than along the timeline, and the finding was that
  most blackout frames contain no ring to find [?].
- **`FallbackDetector`'s benefit over either detector alone has no ablation.**
  Declared open in `METRICS.md` §8 [?].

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

### 7.2 Live — the flight record

Source: `docs/FLIGHT_CARDS.md`, append-only, **four completed rounds and
15 recorded flights**, counted 2026-09-20. Every row's prediction was written
*before* the flight and is never edited afterwards (§9.5).

**All flights on the holdout course `wild_preserve_stalom`, default mode:**

| flight | policy | race s | tko % | commit | \|yaw\| | yawrev/s | slow % | loss P/H |
|---|---|---|---|---|---|---|---|---|
| eval1 | `g6_baseline` | 73.5 | 14.8 | 26.3 | 19.81 | 0.75 | 3.1 | 0/1 |
| eval2 | `g6_baseline` | 89.1 | 12.6 | 29.4 | 19.08 | 0.65 | 11.8 | 0/1 |
| eval3 | `g6_default_only` | — | 11.9 | 28.3 | 18.56 | — | 9.1 | 0/0 |
| eval5 | `g6_default_only` | — | 8.8 | 30.7 | 18.92 | — | 9.0 | 0/0 |
| eval4 | `g6_reverse_only` | — | 12.2 | 31.0 | 18.50 | — | 4.0 | 0/0 |
| eval6 | `g6_reverse_only` | — | 15.6 | 25.9 | 15.15 | — | 26.1 | 0/0 |
| eval7 | `g6_clean_dag` | 142.2 | 11.7 | 27.8 | 17.73 | 0.64 | 14.2 | 2/0 |
| eval8 | `g6_clean_dag` | 99.5 | 9.0 | 22.9 | 19.75 | 0.86 | 8.3 | 1/1 |
| eval9 | `g6_clean_dag_w30` | 132.6 | 7.0 | 18.9 | 27.01 | 1.43 | 26.3 | 3/0 |
| eval10 | `g6_clean_dag_w30` | 130.7 | 7.1 | 29.9 | 31.23 | 1.05 | 17.5 | 3/0 |
| eval17 | `g6_clean_dag_w50` | 106.7 | 4.8 | 34.0 | 43.76 | 1.29 | 19.3 | 4/0 |
| eval18 | `g6_clean_dag_w50` | 114.9 | 8.5 | 19.6 | 26.93 | 1.37 | 38.3 | 3/0 |

Plus three on training courses: eval15/16 (`w30`, Vakthros) at 11.8 / 7.0%
takeover, and eval19 (`w50`, Uktulut) at 9.1%.

**The trap in this table, and it must be stated wherever the table appears.**
eval1–6 were flown with ordinary rescues (race 73–91 s); **eval7–10 were
deliberately allowed to go far off route before rescue, which roughly doubled
race time**. The card says so itself: *takeover% is not comparable across the
two sessions.* The apparent improvement from 14.8% to 7.0% is partly the
operator changing when they intervened — the same confound §8(a) measures at
3.8×. The 2026-09-19 card exists precisely to re-fly `w30` as a control under
one fixed rescue rule; **it is planned and not yet flown.**

### 7.3 Ring-indexed results — where the flights actually fail

From `scripts/ring_eval.py`, holdout course, 25 rings. **All twelve flights
pass all 25 rings** (largest closest approach 23.3 yd).

| model | onsets | behind-far | ahead-undetected | hand-back → next onset | held time vs reference | held distance | right-turn share on stable dropout |
|---|---|---|---|---|---|---|---|
| `g6_baseline` | 24 | 12 | 4 | 4.6 s | 1.13× | 3.3 yd | 48% |
| `g6_clean_dag` | 23 | 17 | — | 6.7 s | 1.42× | 4.0 yd | — |
| `g6_clean_dag_w30` | 19 | 7 | 3 | 8.1 s | 1.98× | 6.0 yd | 68% |
| `g6_clean_dag_w50` | 17 | 6 | 7 | 9.2 s | 1.61× | 4.9 yd | 26% |

**Three readings, and the third is the interesting one:**

1. **More DAgger → fewer takeover onsets** (24 → 23 → 19 → 17) and **longer
   between them** (4.6 → 6.7 → 8.1 → 9.2 s). That is a recovery effect, and it
   is monotone — unlike anything offline.
2. **It is paid for in line quality.** Held segments run 1.13× the reference
   time for the baseline against 1.98× for `w30`, and drift from the human line
   rises 3.3 → 6.0 yd. The recovery-trained models fly *slower and wider* when
   they are flying unaided.
3. **The turn bias is not a fixed hand.** `w30` turns right on 68% of stable
   detection losses; `w50` turns right on 26%, and on eval18 turned **left on 11
   of 12**. Two models from the same recipe, opposite biases. So the bias is a
   property of a trained model, not of the course or the architecture — which
   is what `g6_w30_lastuv` (telling the policy where the ring was last seen) is
   built to test, and that flight is **planned, not yet flown**.

**Policy-versus-operator yaw during takeover ticks:** 0.16/0.19 (baseline),
0.35/0.17 (`g6_clean_dag`), 0.33/0.28 (`w30`), 0.16/0.30 (`w50`) — consistent
with §8's standing finding that every generation under-commits relative to the
operator at the moments the operator intervened.

**One measurement artifact worth reporting honestly:** eval17 recorded at
**35.5 Hz** against 41–44 Hz on every other g6 eval flight — 55 stalls of
236–488 ms, 21.9 s in total, 48 of them starting on policy-held ticks.
**Weighted by time instead of rows, its takeover is 6.14%, not 4.8%.** The
cause was not investigated.

### 7.4 The executor result [?]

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
| P1 | A per-frame detector that scores well on a held-out set is sufficient to navigate a route. | **refuted** | YOLO mAP50 **0.9612** — verified in `runs/detect/yolo_e40_weighted/results.csv` — and cannot pass a route on its own [?] |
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
| T8 | Two columns of measured turn rate are worth less than the nineteen detection and telemetry columns. | **refuted** | `facing_rate` buys −0.120 / −0.081 against the other nineteen columns' −0.074 / −0.052 — **~61% of the vector's whole contribution, 1.6× the rest combined**, reproduced on two holdouts [?] |
| T9 | A frozen backbone prevents the image branch from memorising the course. | **refuted** | frozen trunk, `train_mse` still falls to **0.0357** — below anything the vector policy reaches (~0.098) — while holdout RMSE degrades monotonically 0.829 (epoch 10) → 0.896 (epoch 60), against a zero-output baseline of 0.908 [?] |
| T10 | Attenuating the image branch while a ring is visible costs nothing and helps when it is lost. | **supported** | steering toward the ring falls **92.6% → 75.5%** as pixel influence rises, yet the same branch scores rmse **0.891** against the detection-only policy's **1.068** with no ring visible. The gate (α 0.10) routes each branch to its regime [?] |
| T11 | More DAgger weight buys recovery. | **supported on the ring measure, at a cost** | takeover onsets fall **24 → 23 → 19 → 17** and the gap between them lengthens **4.6 → 6.7 → 8.1 → 9.2 s** with DAgger share; held segments rise to **1.98×** the reference time and drift from the human line **3.3 → 6.0 yd** |
| T12 | The recovery turn bias is a property of the course or the architecture. | **refuted** | two models from the same recipe have opposite biases — `w30` turns right on **68%** of stable detection losses, `w50` on **26%**, and `w50`'s eval18 turned left on **11 of 12** |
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

| M9 | Failure is mostly the detector losing the ring. | **refuted as "mostly"** | over **123 holdout onsets**: 54% begin with the ring behind and never approached, 19% ahead but undetected, 11% close misses — detection is implicated in **at most ~45%** [?] |
| M10 | The project's own pre-registered predictions are usually right. | **held 63% of the time — and that is the point** | 4 cards, 15 flights, 20 registered expectations, **27 verdicts: 17 held, 10 wrong** (§9.5) |

### 9.4 System feasibility

| # | hypothesis | status | the number |
|---|---|---|---|
| S1 | Vision-only navigation runs in real time on one consumer GPU. | **supported** | sustained **40–46 Hz** capture-to-actuation on an RTX 3070 (8 GB) in real recording sessions [?] |
| S2 | Ground truth can be obtained without an environment API. | **supported** | the addon's pixel strip decodes with **0 checksum failures** across every recording and 0 decode failures on the 38-episode atlas set [?] |
| S3 | The policy holds a human-quality line when it holds at all. | **supported** | on unaided segments the policy tracks the human line to **3.3–3.6 yd** mean deviation, against 32–38 yd on segments with a takeover — at 13–27% slower than the reference [?] |
| S4 | A deterministic rule can manage the energy budget as well as a human. | **supported, and better than "as well as"** | **2.42 ability presses per race** over 31 clean runs against a human mean of **15.3** — and fewer presses is the better flying, since the runs labelled `optimal` were the worst in the set at 30.4 [?] |
| S5 | Pitch can be trusted the way yaw can. | **open, and leaning refuted** | yaw's counts-per-degree was confirmed against telemetry; pitch's constant and sign never were, and above 30% DAgger share holdout pitch error is **worse than predicting zero** (0.669 / 0.707 against 0.649) [?] |

### 9.5 The project already pre-registers its hypotheses — and this is the answer to the slide

**This is the most defensible methodological fact available, and it was in the
repository the whole time.** `docs/FLIGHT_CARD_FORMAT.md` (fixed 2026-08-27)
mandates, for every round of flights:

- a table written **before flying**: policy, recording name, *the one question
  this flight answers*, and a **falsifiable** expectation — the format
  explicitly rejects *"should fly well"* and requires the form *"takeover
  12–25%, like `g5_optonly`"*;
- results underneath, with one line per expectation, **held or wrong**;
- **"Never edit the expectations."**
- **two flights minimum per claim**, because session variance is 1.7×.

**The tally, counted 2026-09-20 across the four completed cards:**

| | |
|---|---|
| completed rounds | 4 |
| flights recorded | 15 |
| expectations registered | 20 |
| per-flight verdicts | **27** |
| **held** | **17 (63.0%)** |
| **wrong** | **10 (37.0%)** |

**Why 63% is a better number than 95% would be.** A prediction set that is
almost always right is not falsifiable — it is a description. These were
registered in advance, in a form that could fail, and they failed ten times out
of twenty-seven. That is what a pre-registration record is supposed to look
like, and it is directly checkable by a reviewer, because the cards are
append-only and the expectations are never edited.

**Examples of registered predictions that failed, with the number:**

- *`g6_default_only` takeover 12–20%* → **11.9 and 8.8**, wrong on the low side —
  a model trained on half the data intervened less than the full one.
- *`g6_clean_dag` shorter takeovers* → **wrong**: takeover seconds per onset
  rose to 1.13 s from the baseline's 0.92.
- *`g6_clean_dag_w50` takeover 5–12%* → **4.8%**, wrong on the low side, and
  the flight it came from was the 35.5 Hz one whose time-weighted takeover is
  6.14% (§7.2).

**How to use this on the hypothesis slides.** Whichever three claims are
chosen, the `[?]`-free version of "here is my hypothesis and here is the
number" already exists for this project as a standing practice, not as
something assembled for the defence. If the supervisor asks *when* the
hypotheses were formulated, the answer is dated and in the repository.

### 9.6 How to pick three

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
the МКР and the presentation to give a completion percentage per chapter.

**The МКР chapter structure does not exist in any document in this repository.**
Until it does, slides 7, 10 and 14 have no denominator. §11.4 proposes one.

### 11.1 Built, working, and measured

| subsystem | state | the evidence |
|---|---|---|
| capture | done | 40–46 Hz sustained, PipeWire/portal [?] |
| telemetry without an API | done | 11 fields, 33 blocks, 0 decode failures on the atlas set [?]; layout verified §3.3 |
| recorder | **frozen format** | `docs/RECORDER_FREEZE.md` is binding; `game_time` is the join anchor |
| perception | done | mAP50 0.9612 verified; two classes, 1,241 labelled frames |
| policy | done | 14 atlas checkpoints, all holdout metrics verified |
| sliding gate | done | α 0.10 / τ 0.30, verified in every g6 checkpoint |
| actuation | done | 0.1253°/count verified in source |
| speed rule | done | 12 thresholds verified; 2.42 presses/race against a human 15.3 |
| evaluation apparatus | done | `score_eval.py`, `takeover_map.py`, `ring_eval.py` |
| ring-map metrics | done | 25-ring route, DP passage, all 12 flights pass all 25 rings |
| flight-card pre-registration | **standing practice** | 4 cards, 27 verdicts, 17 held |

### 11.2 Trained but not yet flown — the immediate next step

Six checkpoints exist on disk that no flight has scored. They are the current
round, and the flight card for them is **written and dated 2026-09-19** but not
executed:

| checkpoint | the open question it tests | holdout rmse |
|---|---|---|
| `g6_w30_hist4` | V18 — does four ticks of feature history steady it without losing recovery? | **0.7282** — the only lever that recovers the clean baseline's error while keeping recovery-sized amplitude |
| `g6_w30_lastuv` | V17 — does holding the ring's last screen position fix the recovery *direction*? | 0.7575 |
| `g6_w30_smooth` | V21 — does a smoothness penalty buy back the weaving? | 0.7639 |
| `g6_w30_balanced` | V13 — does a direction-balanced set remove the turn bias? | 0.7703 |
| `g6_w30_evaltko` | V20 — do eval-flight takeovers on training courses pay? | 0.7714 |
| `g6_clean_dag_w40` | V23 — is the DAgger peak between 30% and 50%? | 0.7980 |

The card also records **why three of them are not being flown yet**, which is
itself good methodology to show: `balanced` adds only 983 chunks of 83,620,
`evaltko`'s eval takeovers are 0.9% of the mix, and `smooth` is worth flying
only if `hist4` fails to fix the weaving — *one axis at a time*.

**Six flights are planned** (eval20–25), including a **re-flight of
`g6_clean_dag_w30` as a session control**, because eval9/10 were rescued far
later than eval1–6 and their takeover% is therefore not comparable (§7.2).
Designing the control into the round is the fix for the confound §8(a) found.

### 11.3 Open, and honest about it

**Twelve numbered questions are open** (`PROJECT.md` §7, V10–V23). The ones
that matter to a defence:

- **V16 — how much of the failure is actually detection?** Measured over 123
  holdout takeover onsets: **54% begin with the ring behind and never
  approached, 19% with the ring ahead but undetected, 11% are close misses.**
  Detection is implicated in **at most ~45%**; the rest is control and recovery.
  The supporting gap: `current` presence is **72.4% on clean-optimal frames
  against 40.7% on DAgger frames** — the off-route states recovery happens in.
  The detector was trained on 2,271 hybrid-stage labels, **none from atlas
  courses** [?].
- **V19 — is pitch trustworthy at all?** Yaw's counts-per-degree was confirmed
  against telemetry; **pitch's constant and sign never were.** From 30% DAgger
  share upward, holdout pitch error is **worse than predicting zero** (`w30`
  0.669, `w50` 0.707 against 0.649) [?]. Anything that leans on altitude
  behaviour is unsafe until this closes. **This is the most important open item
  and the report should say so.**
- **V22 — the executor settings were never swept against a trained policy.**
  The temporal ensemble decay, the plan tick, and the gate's α/τ change live
  behaviour with no retraining, so a sweep costs flights rather than GPU hours
  — *"the cheapest experiment on this list and the one most likely to be
  confounding the model comparisons."*
- **V12 — there is no structural record of a flight's outcome**, so every
  ranking rests on free-text notes plus the command-stream metrics that survive
  compaction.
- Never built: per-frame → task-completion correlation (§6.3); a
  `FallbackDetector` ablation; A→B point-to-point mode; the traversability head;
  ground-mount generalisation.

### 11.4 A proposed chapter mapping — **needs the supervisor's confirmation**

| розділ | content | source sections | min pages |
|---|---|---|---|
| 1. Аналіз предметної області | the task, why vision-only, the analogues and the gap | §§1, 2, 10 | 10 |
| 2. Проєктування та реалізація | capture, telemetry without an API, perception, the policy and the gate, actuation, the speed rule | §§3, 5 | 15 |
| 3. Експериментальні дослідження | the metric work, the pre-registered predictions, the results | §§4, 6, 7, 8, 9 | 15 |

On that mapping the source material already carries substantially more than
40 pages of content, and the binding constraint is **selection and Ukrainian
drafting, not missing material** — with two exceptions: chapter 1 needs the
literature read properly (§10's five ★ works), and chapter 3's final numbers
want the eval20–25 round flown.

### 11.5 The honest headline

**The system flies every course under bounded human rescue, and no model
completes the holdout course unaided.** The evidence criterion the project
adopted is duration under rescue rather than completion, and §8(c) is the
measurement that justifies it: a DNF and a finish *of the same policy* differ
no more than two finishes do.

`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md` §8 forbids claiming full
autonomous completion, and that prohibition carries here unchanged
(`TERMINOLOGY.md`).

## 12. Open — needs the owner

1. **Гентош Л.І.'s position** for the title slide.
2. **Which three hypotheses were declared at the проектно-технологічна
   практика.** The template asks about those specifically; §9 proposes three
   from the evidence, but if a different three were registered, those are what
   the defence will ask about.
3. **The МКР chapter structure** — §11.4 proposes a three-chapter mapping
   that the source material already fills; it needs the supervisor's
   confirmation, or their own structure to re-map onto.
4. **The literature** — §10 now exists (9 works, an analogue table). Every
   citation needs checking against the paper itself, and the five marked ★
   need reading properly before the report claims what they say.
5. **Whether `wild_preserve_stalom` may be called a holdout at the defence**
   without the terrain-sharing caveat. Recommended: state the caveat; a reviewer
   who finds it unaided is worse than one who is told.
