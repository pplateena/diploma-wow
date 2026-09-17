# MountNav — vision-based navigation for mounted flight

Master's thesis project. Vision-based AI navigation in a dynamic 3D environment,
evaluated on World of Warcraft skyriding.

This document is the source of truth for scope, architecture, and the current build
phase. **The current phase is Phase 14 — atlas: a frozen recorder and the g6
recording set (§6). Do not build ahead of it**; everything past it is deliberately
sketched, not specified. What stage and generation are active *right now* is kept
in `docs/ACTIVE_STAGE.md`.

This file says what the project *is* and where it stands. What happened, in what
order, with real numbers and the bugs behind them, is `docs/devlog.md` — read the
recent entries before trusting any threshold, detector choice or dataset claim,
including one quoted here.

---

## 1. Goal and scope

**Core task.** Fly a skyriding mount through a sequence of race checkpoint rings,
using screen pixels as the primary input, and produce keyboard/mouse commands that
complete the course competitively (bronze → silver → gold).

**Second mode.** Point-to-point flight to a world coordinate. Since skyriding physics
now apply to ordinary flight, this is *the same controller* with a different target
producer, not a second system.

**Unification.** Both modes emit a common `NavTarget` (screen-space bearing + range
proxy + confidence + age). The planner is target-agnostic. This is an explicit
architectural claim of the thesis, not an implementation detail.

| Mode | Target produced by | Status |
|---|---|---|
| Race | perception head on pixels (ring detection) | primary |
| A→B | world waypoint projected to screen via telemetry heading | secondary |
| Ground mount | traversability head only, no aerial target | stretch / generalization chapter |

**Status of that table, 2026-08-27.** Only the race mode is built; A→B and
ground-mount are unstarted (§6, *Later*). The `NavTarget` unification is built and
flyable on the pure-pursuit path, but it is not what flies: the shipped agent's
steering is the chunked action policy (§6 Phase 8), which consumes a `Detection` +
telemetry vector directly and never constructs a `NavTarget`. The target-agnostic
planner therefore still stands as an architectural claim, not yet as a measured
result.

**Non-goals.** No end-to-end RL. No adversarial attack research (robustness testing
only: noise, blur, lighting). No multi-agent, no PvP, no combat.

---

## 2. Architecture

Seven components. Five online, two offline.

```
                    ┌──────────────────┐
                    │  Screen capture  │  frames + embedded telemetry
                    └────────┬─────────┘
              ┌──────────────┴──────────────┐
              ▼                             ▼
    ┌───────────────────┐        ┌────────────────────┐
    │  ViT perception   │        │ Telemetry decoder  │
    │ frozen DINOv2 +   │        │ pixel strip → dict │
    │ ring/obstacle head│        └──────────┬─────────┘
    └─────────┬─────────┘                   │
              └──────────────┬──────────────┘
                             ▼
                    ┌──────────────────┐
                    │  State tracker   │  NavTarget, short memory,
                    │                  │  state machine
                    └────────┬─────────┘
              ┌──────────────┴──────────────┐
              ▼                             ▼
    ┌───────────────────┐        ┌────────────────────┐
    │   Pure pursuit    │        │   Energy policy    │
    │ steering, deterministic    │ abilities, learned │
    └─────────┬─────────┘        └──────────┬─────────┘
              └──────────────┬──────────────┘
                             ▼
                    ┌──────────────────┐
                    │    Actuator      │  interface; Null / Logging / Windows
                    └──────────────────┘
```

Offline: **recorder** (writes episodes) and **replay harness + viewer** (re-runs the
online path against recorded episodes, no game required).

**Where the shipped agent departs from this diagram (2026-08-22 onward).** Every box
above still exists and still runs; what flies live is a different path through them.

- **Perception** is the four-stage `Frame → Observation → Decision → Detection` stack
  (`perception_v2/`, §6 Phase 11): a two-class YOLO plus two DINOv2 heads, with
  selection as a *pure function* over stored raw evidence. The `Detector` protocol and
  its five implementations remain the offline/replay path.
- **Steering** is the chunked action policy (`policy/`, §6 Phase 8), which takes the
  `Detection` and telemetry directly. The tracker and pure pursuit are built, tested
  and flyable, but the policy path bypasses both.
- **Abilities** are a deterministic rule (`actuation/speed_control.py`, §6 Phase 12),
  not a learned policy — D3's split is inverted in practice; see D3.
- **The actuator** is `UInputActuator` (evdev/uinput), not a Windows one; the game runs
  under Wine/Proton (D8).

### 2.1 Design decisions and rationale

These are load-bearing. Each belongs in the thesis as a decision with a rejected
alternative.

**D1 — Frozen backbone + small heads, not end-to-end.**
Dataset is ~10^5 frames from a handful of courses. Far too few for end-to-end control;
plenty for a linear/MLP head over frozen DINOv2 features. Also yields per-head metrics
(ring center error, traversability IoU) instead of only a black-box success rate.
*Rejected:* end-to-end CNN/ViT policy — data-hungry, uninterpretable, no ablation story.

**D2 — Two clocks, async inference, latest-frame-wins.**
Control loop at fixed 60 Hz. Perception runs in its own thread at whatever rate it
achieves. If no fresh prediction is available, the tracker extrapolates the target
using its screen-space velocity estimate and increments `age_ms`. The control thread
never blocks on the GPU.
*Rejected:* single-threaded perceive→act — one 90 ms spike puts the agent into terrain,
and perception rate becomes inseparable from control rate in experiments.

**D3 — Steering deterministic, energy learned.**
Pure pursuit has a closed-form objective (bring the target to screen center with lead
proportional to closing speed) — learning it wastes data. Momentum/charge management
has delayed reward and awkward physics — behavioral cloning is the right tool. This
split *is* the "hybrid planner" contribution. Noted 2026-08, not investigated yet:
skyriding has a real max turn-rate cap (orientation can't change instantly, same as any
flight physics) — the pursuit controller's output should end up bounded by this
regardless of the closed-form objective's raw output. Relevant when `planning/pursuit.py`
is actually built (Phase 3+); nothing to do about it now.
**Inverted in practice, 2026-08-22/27, and the inversion is a result rather than a
retreat.** Steering is learned (a behaviour-cloned chunked action policy, §6 Phase 8)
and abilities are deterministic (a four-rule proprioceptive controller, §6 Phase 12).
Steering flipped because the human's per-tick mouse deltas are slices of a motor
program, not per-tick decisions, so a chunk is what there is data for; abilities
flipped because the demonstrations disagree with themselves about ability use — 19–39
presses per race in the early runs against 0–7 in the late ones on the same course,
with the *low* count being the better flying — and behaviour cloning has no way to
know which half to imitate. The "hybrid planner" contribution survives the swap: one
half is closed-form and one half is learned, and each is on the side the data
supports. A learned energy policy stays parked (§6, *Later*).

**D4 — Explicit safety/recovery state machine below the policy.**
States: `VISIBLE`, `LOST` (rotate toward last known bearing), `STALLED` (no progress
for N seconds → abort), `DISMOUNTED`, `ABORT`. Without this, failure runs produce
garbage logs.

**D5 — Actuator is an interface from day one.**
`NullActuator` / `LoggingActuator` / `WindowsActuator`. The loop must not know which is
installed. This is what lets the entire system be developed and evaluated in replay
mode before a single keystroke is ever sent.
*Held, with one substitution:* the real actuator is `UInputActuator` (evdev/uinput) and
no Windows actuator was ever written — the game runs under Wine/Proton (D8). Everything
through §6 Phase 5 was developed and evaluated with no input sent at all.

**D6 — Telemetry is ground truth, obtained via the sanctioned addon API and embedded
in the captured frame.** Not memory reading. Not a side channel. See §3.

**D7 — Everything is logged, every tick.** Ablations then cost a replay, not a
re-record.

**D8 — One narrow, logged exception to D5's "no keystroke until Phase 7": a synthetic-
input calibration probe (`scripts/diagnostics/calibrate_input.py`), added 2026-08.** `dyaw`/`dpitch`
counts-per-degree (§7 V7) has no telemetry ground truth for pitch at all (`GetUnitPitch`
unavailable, §3.1) — there's no way to close it by observation alone, and it needs to be
known before real recording/training starts, not discovered as a problem afterward.
Uses `evdev`'s `uinput` to synthesize mouse movement + RMB hold, the same mechanism
`input_capture.py` already reads from, just in reverse. Scoped strictly to this one
calibration measurement, not a step toward building the Phase 7 actuator early — that
still waits its turn. Detection-risk note (WoW here runs under Proton/Wine, not
natively): Warden runs as Windows code inside the Wine prefix and only ever sees
whatever Wine's Windows-API translation surfaces — it has no visibility into the Linux
input layer, so a `uinput` virtual device and real USB HID hardware are indistinguishable
to it by construction, not just in practice. This says nothing about *behavioral*
detection (movement pattern analysis), which matters far more for sustained live
automation (Phase 7) than for a few seconds of one-off offline calibration now.
*Outcome, 2026-08-21:* the probe's mechanism became the real actuator — `UInputActuator`
injects through the same `uinput` path, at the 0.1253°/count constant this calibration
produced (§7 V7). The scoping held: nothing was sent between the calibration and Phase 7.

### 2.2 Repo layout

`README.md` is the full map of the repo — every package with its status, every entry
point, and which parts of `data/` are tracked. The load-bearing shape:

```
mountnav/
├── PROJECT.md                  # this file
├── README.md                   # repo map: packages, entry points, what is frozen
├── addon/
│   └── MountNavTelemetry/      # Lua addon: stripped UI + pixel telemetry strip
│       ├── strip.lua           # encoder + block rendering
│       └── fields.lua          # field table (single source of truth for layout)
├── src/mountnav/
│   ├── schemas.py              # frozen dataclasses — see §4
│   ├── fields.py               # generated from addon/fields.lua; DO NOT hand-edit
│   ├── stages.py               # the only thing that knows data/<kind>/<stage>/
│   ├── capture/                # portal_grab (Wayland/PipeWire), mss_grab (X11, dead here)
│   ├── telemetry/              # strip decoder
│   ├── perception/             # the Detector protocol + baseline_cv / dino_head /
│   │                           # trained_head / yolo_head / fallback / coherence
│   ├── perception_v2/          # the live detection stack: observe → select → emit
│   ├── policy/                 # the thesis centrepiece: chunked BC, features, live
│   ├── tracking/               # NavTarget construction, extrapolation, state machine
│   ├── planning/pursuit.py     # deterministic steering (no energy.py — see D3)
│   ├── actuation/              # uinput actuator, live session, speed rule, live UI
│   ├── loop/replay_driver.py   # the deterministic offline tick loop
│   ├── recorder/               # episode writer, evdev input capture, plan, record UI
│   ├── replay/                 # episode reader, offline scoring
│   └── viewer/                 # label_view.py's screens, overlays, detector_config
├── scripts/                    # gen5/ (current pipeline), perception/, hybrid/,
│   │                           # mvp/ (frozen), diagnostics/, plus loose utilities
│   └── diagnostics/            # capture/decode/input calibration; not routine use
├── data/                       # gitignored except course_plan*.json and stages.json
└── tests/
```

---

## 3. Telemetry addon

### 3.1 Available API (verified against current retail)

| Field | Source | Notes |
|---|---|---|
| position x, y | `UnitPosition("player")` | also returns instanceID; nil in instances |
| facing | `GetPlayerFacing()` | API returns radians → convert to degrees in the addon. 0 = north; **nil in instances/BG/arena** |
| glide speed | `C_PlayerInfo.GetGlidingInfo()` | returns `isGliding, canGlide, forwardSpeed`; **`GetUnitSpeed` does NOT report real values while skyriding** — use this instead. ~65 at max dive, up to ~100 with abilities |
| ground speed | `GetUnitSpeed("player")` | for the ground-mount mode only |
| charges | spell charges API for Skyward Ascent / Surge Forward | vigor is now charges, not a bar — do not do CV on the UI |
| flags | `IsFlying()`, `IsFalling()`, `isGliding`, `canGlide` | |

**Lost data (verified on 12.0.7, 2026-08):** altitude — `UnitPosition` returns z = 0
in the open world; pitch — `GetUnitPitch` was removed in patch 7.1 after exploit abuse.
Neither has a sanctioned replacement, so neither exists in telemetry; `dpitch` remains
as a *command output* only.

**Combat-gated data (verified on 12.0.7, 2026-08):** `GetUnitSpeed("player")`
(`ground_speed`) returns a WoW 12.0 "Secret Value" (opaque, rejects arithmetic) while
the player is in combat — an anti-automation gate, not a bug. The addon detects this
via `issecretvalue()` and freezes `ground_speed` at its last real reading for the
duration of combat rather than crashing (see `addon/MountNavTelemetry/strip.lua`
`Desecret()`). Irrelevant to skyriding races (not instanced combat); only matters if
ground-mount data is ever collected near mobs (§1 stretch goal).

Races and open-world travel are not instanced, so the restricted-area rules should not
apply — **but verify empirically** (see §6 V1).

Read `Dragon Rider` and `Quibbler's Skyriding UI` on CurseForge as reference for which
charge/cooldown queries actually work in the current patch.

**Policy note.** Reading and displaying these values is what dozens of published addons
do. The ToS exposure of this project lives entirely on the output side (§ actuation),
not here. The addon is read-only and must never attempt to send input.

### 3.2 The pixel strip

The addon renders telemetry as colored blocks at a fixed screen position, inside the
capture region. The recorder decodes them from the *same captured frame*.

Rationale: telemetry and pixels are synchronized by construction. No clock skew, no
interpolation, no IPC. If a frame is dropped, its telemetry is dropped with it, which
is the correct behavior.

**Layout** (left to right, 8×8 px blocks, top edge of screen):

```
[MAGIC] [CAL×16] [PAYLOAD×N] [CHECKSUM]
```

- `MAGIC` — fixed known color. Decoder uses it to locate the strip and confirm alignment.
- `CAL×16` — a ramp of 16 known nominal levels. The decoder builds a nearest-neighbor
  lookup from observed → nominal. This absorbs gamma, color grading, and any CVar-driven
  post-processing. **Do not skip this.**
- `PAYLOAD` — 4 bits per channel = 12 bits per block. Coarse on purpose; 8 bits/channel
  is not robust to the above.
- `CHECKSUM` — one block, sum of payload nibbles mod 4096. Decoder discards the frame's
  telemetry on mismatch rather than emitting corrupt values.

**Field table** — defined once in `addon/MountNavTelemetry/fields.lua`, and `src/mountnav/fields.py` is
generated from it. Never let the two drift by hand.

| Field | Bits | Encoding |
|---|---|---|
| seq | 16 | frame counter, **wraps at 65535** — an equality key, not an ordering |
| x, y | 24 each | fixed point, 0.01 yd, biased to unsigned |
| facing | 16 | 0..360° mapped to 0..65535 |
| glide_speed | 12 | 0.05 resolution, **offset −20** so the negative stall regime survives |
| ground_speed | 12 | same resolution, offset 0 |
| charges | 8 | 4 bits integer + 4 bits recharge fraction |
| flags | 8 | isGliding, canGlide, isFlying, isFalling, inRace, raceStarting, spare×2 |
| race_time | 16 | 0..655 s, 0.01 s |
| ring_index | 8 | **always 0** — no addon API exposes checkpoint progress (§7 V9) |
| game_time | 32 | `GetTime()`, 0.001 s (§7 V8) |

176 bits = 44 nibbles = 15 payload blocks. Total strip = 1 + 16 + 15 + 1 = 33 blocks
= 264×8 px. The authoritative numbers are `PAYLOAD_BITS`/`TOTAL_BLOCKS` in the
generated `src/mountnav/fields.py`; this table is a reading of it, not a second source.

Two layout facts worth knowing before touching the table:

- **`FIELDS_SHA`** is a content hash of the field table, written into every recording's
  manifest, so a decoded episode always says which layout produced it. There is no
  hand-maintained version number to forget to bump.
- It exists because of a real loss: `glide_speed` was unsigned with offset 0, so the
  whole negative stall regime clamped to a single 0.0 on ~3% of in-race ticks. The
  re-bias to −20 (2026-08-26) fixes new recordings and makes 0.0 mean two different
  things across the corpus — which is exactly what the hash now records.

The addon updates the strip in `OnUpdate` so it reflects whatever the current game frame
shows.

### 3.3 UI stripping

Separate profile/account for this work. Hide everything: action bars, minimap, chat,
unit frames, quest tracker, nameplates, floating combat text. Fixed resolution, fixed
FOV, fixed camera distance, camera-follow off.

Keep a human-readable text HUD for debugging, positioned **outside** the capture crop.

The capture region must include the pixel strip; the strip is cropped out of the image
before it reaches perception.

---

## 4. Frozen schemas

Freeze these before writing anything else — the recorder format, the replay harness,
and the training code all depend on them. "Frozen" means changing a field invalidates
data collected under the old shape, not that it can never change — when a real gap is
found (see 2026-08 additions below), fix it and eat the cost while the cost is still
small (a couple of Phase-1 smoke-test runs), rather than carry a known-bad schema into
the real dataset. Every amendment gets logged in `docs/devlog.md` with the reasoning.

```python
from dataclasses import dataclass
from typing import Literal
import numpy as np

@dataclass(frozen=True)
class Telemetry:
    x: float; y: float
    facing: float          # deg, 0 = north
    glide_speed: float
    ground_speed: float
    charges: float         # integer part + recharge fraction
    is_gliding: bool
    can_glide: bool
    is_flying: bool
    is_falling: bool
    in_race: bool
    race_starting: bool    # countdown phase, before in_race goes true (added 2026-08, §7 V9)
    race_time: float
    ring_index: int
    game_time: float       # GetTime(), the client's own clock (added 2026-08, §7 V8)

@dataclass(frozen=True)
class Frame:
    seq: int
    t_capture: float       # time.perf_counter(), monotonic
    image: np.ndarray      # HxWx3 uint8, strip already cropped out
    telem: Telemetry | None    # None if checksum failed

@dataclass(frozen=True)
class Perception:
    seq: int               # the Frame.seq this came from
    t_infer_end: float
    latency_ms: float
    target_uv: tuple[float, float] | None   # normalized screen coords, origin center
    target_scale: float                      # log apparent radius ≈ inverse range
    target_visible_p: float
    traversability: np.ndarray | None        # patch grid logits

@dataclass(frozen=True)
class NavTarget:
    uv: tuple[float, float]
    uv_rate: tuple[float, float]   # screen-space velocity, from tracker
    range_proxy: float
    confidence: float
    age_ms: float                  # how stale the underlying perception is

@dataclass(frozen=True)
class Action:
    dyaw: float                    # deg/s command
    dpitch: float
    ability: Literal["none", "surge", "ascent", "whirl", "brake"]
    source: str                    # "human" | "cv_baseline" | "pursuit_bc"
    state: str                     # VISIBLE | LOST | STALLED | DISMOUNTED | ABORT
    mouse_left: bool                # held state, from raw input (added 2026-08)
    mouse_right: bool               # held state - RMB gates whether WoW treats mouse
                                     # movement as turning the character vs. only panning
                                     # the camera, so dyaw/dpitch are ambiguous without it
    keys_held: tuple[str, ...]      # every keyboard key currently down (added 2026-08),
                                     # not just the 4 mapped to `ability`

@dataclass(frozen=True)
class Tick:
    seq: int
    t_tick: float
    telem: Telemetry | None
    perception: Perception | None
    target: NavTarget | None
    action: Action
    stage_latency_ms: dict[str, float]
```

**`seq = -1` is a sentinel, not corruption — and it is never a join key.** Both halves
matter and they have been confused in both directions.

A captured frame whose telemetry strip failed to decode gets `Tick.seq = -1`. That is a
deliberate, documented "unknown" marker (`recorder/session.py`, `actuation/live_session.py`,
`policy/live_chunked.py` all set it the same way, and `EpisodeWriter` counts it as
`decode_failures`), chosen so a failed decode is *visible* rather than interpolated or
guessed — the §8 "degrade, never raise" rule applied to the seq stream. A recording
containing `-1` ticks is not damaged data and needs no repair.

It is also not usable as an identity. Several frames in one episode can share `-1`, so
any join keyed on `seq` must **exclude** it rather than match on it — the rule adopted
for label remapping is *refuse, never guess*: a row carrying `-1` is reported as
unjoinable and aborts the pass. `seq` additionally wraps at 65535, so it is an equality
key and never an ordering.

`decode_failures` is separate from `addon_seq_gaps` (the addon's own counter racing ahead
of our sampling rate). Only the first is data loss; the second is expected under D2.

**Values in practice.** `Action.source` is `"human"`, `"policy"`, `"speed_rule"`,
`"pursuit_bc"` or `"cv_baseline"`; `Action.state` carries the D4 states plus `"POLICY"`,
`"POLICY_CHUNKED"` and `"TAKEOVER"`. Both fields are `str` by design — new producers add
values, they do not change the schema. `state="TAKEOVER"` with `mouse_left` is the mark
that makes a live flight DAgger data (§6 Phase 10).

**Episode on disk** = frames (video file or shard directory) + one Parquet/JSONL row per
`Tick`. Human demonstrations and agent runs use the *identical* format; `Action.source`
is the only difference. This is what makes replay-mode scoring possible.

---

## 5. Loop design

### 5.1 Threads

**Capture/control thread — never blocks.** The "fixed 60 Hz" below is the design
target; measured capture rate on this machine is **~40–46 Hz** and every recorded
episode runs at that, so nothing downstream may assume 60. Steps:

1. Grab frame → locate strip → decode telemetry → crop strip out → build `Frame`.
2. Publish `Frame` to a **size-1 slot** (overwrite; never a growing queue).
3. Read the latest `Perception`. If `seq` is older than current, extrapolate
   `NavTarget.uv` using `uv_rate`, and set `age_ms` accordingly.
4. Update state machine.
5. Pure pursuit → `dyaw`, `dpitch`. Energy policy → ability. (Stage 0: energy policy
   returns `"none"`.)
6. Emit `Action` to the actuator (currently `NullActuator` / `LoggingActuator`).
7. Append `Tick` to the log.

**Perception thread — best effort:** take latest `Frame`, run backbone + heads, stamp
`t_infer_end` and `latency_ms`, publish to a size-1 slot. If a newer frame arrives while
busy, the older one is simply dropped.

`age_ms` is an *input to the policy*, not a hidden failure mode. Expose it.

**Built as specified, 2026-08-23** — `policy/live_chunked.py` is this two-thread
design: control thread at capture rate, inference on its own thread publishing to a
size-1 slot (latest chunk wins, older ones dropped), and a time-integrated
`ChunkExecutor` that delivers exactly the portion of the predicted plan spanned by each
tick's real duration, then commands zero rather than freezing when the plan runs out.
Age reaches the policy as `@cur.log_age` / `@<cls>.recency:<tau>` columns (§6 Phase 11)
rather than as `NavTarget.age_ms`, but it is the same quantity doing the same job.
`policy/live.py` (synchronous, re-plan every tick, execute step 0 only) is kept
unmodified as the comparison baseline.

### 5.2 Live vs replay drivers

The loop body is identical in both. The only difference is the frame source and the
actuator:

| | Frame source | Actuator | Clock |
|---|---|---|---|
| Live | `portal_grab` (Wayland/PipeWire, §7 V5) | `UInputActuator` (evdev) | wall clock, capture rate |
| Replay | episode reader | `Logging` | simulated, as fast as possible |

Replay mode is where the system is developed. It is deterministic, needs no game, and
allows hyperparameter sweeps.

### 5.3 Offline scoring (available before the agent ever flies)

Because human and agent runs share a schema, the replay harness can score predicted
actions against the human's on the same ticks:

- **Steering agreement** — RMSE and correlation of `dyaw`/`dpitch` vs human, per run.
- **Ring center error** in pixels, binned by `range_proxy`.
- **Ability timing** — precision/recall on Surge/Ascent events within ±200 ms.
- **Simulated latency sensitivity** — artificially delay `Perception` by *k* ticks in
  replay and plot steering error vs *k*. A large part of the latency-vs-accuracy result
  comes out of this, with no live flying.

**All of it is a sanity check, not a ranking.** This is the single most-repeated
measured finding in the project and it belongs here rather than only in the devlog:
offline open-loop agreement has now failed to predict live behaviour **six** times —
YOLO's per-frame sweep against live sustain, the optimal-vs-rigged wash, and four
policy rounds where holdout RMSE and `amp_yaw` ordered checkpoints backwards. The
mechanism is structural: an open-loop metric scores "predict the human's next ~170 ms"
on frames the human's own actions produced, and closed-loop failure lives in the states
a policy steers *itself* into. Rounds are settled by flying, with predictions registered
before the flight (`docs/FLIGHT_CARD_FORMAT.md`) and the operator's `review.txt` as
primary evidence; the numbers are the cross-check.

### 5.4 Replay viewer

Build this early. It is the primary debugging tool and the source of most thesis
figures.

Scrubber over an episode showing:
- frame with overlays: predicted ring box, ground-truth box, pursuit aim point,
  traversability grid, current state
- strip charts below: glide speed, charges, `dyaw` predicted vs human, per-stage latency,
  `age_ms`

Without this, "the head is wrong" is indistinguishable from "the controller gains are
wrong."

---

## 6. Build plan

**Phases 0–13 are complete. Phase 14 is the current phase — do not build ahead of it**,
and do not reopen a completed phase's artifacts as material (older policy generations
and the frozen `mvp` perception pipeline are history; their numbers are in
`docs/devlog.md` if a question needs them).

Phases 4–9 in the original sketch predicted a different sequence than the one that
happened. They are kept at their own numbers with their real outcomes, so the plan can
be read against what it got right — Phase 4 was superseded, Phase 6 was never built,
and the original "Phase 8: DAgger + a behavioural-cloned energy policy" split in two and
half of it inverted (§2.1 D3). Phases 10–13 are the ones the sketch never had.

### Phase 0 — Addon and decoder round-trip

Deliverables: `addon/MountNavTelemetry/`, `src/mountnav/telemetry/`,
`src/mountnav/capture/`, `scripts/diagnostics/calibrate.py`.

- [x] Field table in `fields.lua`; codegen to `fields.py`.
- [x] Addon renders MAGIC + calibration ramp + payload + checksum, updating per frame.
- [x] Stripped UI profile saved.
- [x] Capture of the region at a stable rate (`portal_grab.py`, not `mss` — see §7 V5);
      measured and logged actual grab timing.
- [x] Decoder: locate MAGIC, build calibration LUT, unpack payload, verify checksum.
- [x] `scripts/diagnostics/calibrate.py` — dumps observed vs nominal ramp levels, warns on collisions.

**Exit criteria — met 2026-08.** 60 s standing + 60 s flight, 0/3148 and 0/3161 checksum
failures, decoded position/facing/speed matched the debug HUD (`scripts/diagnostics/live_hud.py`).
Decode time p95 ≈0.2 ms per frame, well under the 5 ms budget (capture itself is a
lock-protected read, not measured separately — negligible). See `docs/devlog.md`.

### Phase 1 — Recorder

Deliverables: `src/mountnav/schemas.py`, `src/mountnav/recorder/`, `scripts/record.py`.

- [x] Freeze the schemas in §4 (`src/mountnav/schemas.py`) — amended three times,
      2026-08-03/04, to add `Telemetry.game_time` (§7 V8), `Action.mouse_left`/
      `mouse_right` (the mouselook-ambiguity gap), `Telemetry.race_starting` (§7 V9), and
      `Action.keys_held` (full keyboard hold-state, not just the 4 mapped to `ability`).
      See `docs/devlog.md`.
- [x] Episode writer: frames (`frames.bin`, flat memmap-able shard, strip row-band
      cropped out) + per-tick table (`ticks.jsonl`) + a run manifest (course,
      resolution, FOV, mount, addon version, git SHA) (`src/mountnav/recorder/writer.py`).
- [x] Human input capture (raw keyboard/mouse deltas + LMB/RMB hold state via `evdev`,
      ability keys mapped to the semantic `Action.ability` at capture time) written as
      `Action(source="human")` (`src/mountnav/recorder/input_capture.py`).
- [x] Frame-drop accounting: decode failures marked with an explicit `seq = -1`
      sentinel (never interpolated); gaps in the decoded seq stream recorded as
      `(before, after, missed)` triples in the manifest — not silently smoothed over.
      **This sentinel is by design and is still correct** — see §4 for both halves of
      the rule (it is not corruption; it is also not a join key).
- [x] `scripts/view_episode.py` — lightweight per-run inspector (frame/timeline/
      telemetry/input), not the Phase 2 replay viewer; see that phase's own deliverable.

**Exit criteria — met 2026-08-03, against the pre-amendment schema.** Round-trip
write/read verified byte-for-byte and tick-for-tick via synthetic data
(`tests/test_writer.py`) and against two real runs:

| run | duration | ticks | fps sustained | dropped ticks | decode failures |
|---|---|---|---|---|---|
| `run1` | 90.01 s | 4213 | 46.8 | 0% | 0 |
| `run3` | 30.01 s | 1300 | 43.3 | 0% | 0 |

Both comfortably clear the ≥30fps / <1% floor. See `docs/devlog.md` for the metric bug
found and fixed along the way (`dropped_tick_fraction` initially conflated real decode
failures with the addon's own render-frame counter racing ahead of capture — the latter
is expected under D2, not a drop). *Correction, 2026-08-22:* an earlier version of this
paragraph said `run1`/`run3`/`run4` predated a schema amendment and could no longer be
read. They load fine — they were evidently re-recorded after the amendment. All of
`run1`–`run20` were later retired from policy training and compacted to their labelled
frames only (§6 Phase 13); they survive as labelled stills, not as episodes.

**Recorder UI added 2026-08-16** (`scripts/record_ui.py`, `src/mountnav/recorder/
{session,plan,ui}.py`) — `scripts/record.py`'s capture->decode->write loop factored
out into `session.record_episode()` so a persistent-`Grabber` Tk app can share it
instead of re-paying GStreamer/portal setup per recording. Built in response to
`scripts/record.py`'s course/mount arguments having turned into an ever-growing hand-
typed comment block (13 planned runs deep) — that list now lives in `data/
course_plan.json` (`mountnav.recorder.plan`), and the UI's "fill next from plan"
button reads it directly, skipping courses `data/episodes/*/manifest.json` already
shows as recorded. `scripts/record.py`'s CLI is unchanged in behavior, now a thin
wrapper over the same shared loop.

**Live-tested 2026-08-17 — works, one real bug found and fixed.** Real recording
(`mirror_of_the_sky_dash`, 1624 frames, 0 decode failures) via the portal picker +
GStreamer pipeline succeeded end to end. It landed in `scripts/data/episodes/`
instead of the repo-root `data/episodes/` — `plan.py`'s defaults were cwd-relative,
not repo-root-anchored; fixed (see `docs/devlog.md`), data recovered intact and
moved to `data/episodes/run13/`. Also added same-day: manually-typed course/mount
pairs auto-append to `data/course_plan.json`, the plan reloads live (the user edits
it directly too), course/mount input is space-underscore normalized, and the next
output path is suggested from the plan's own highest `run_hint`, not just existing
episode directories.

### Phase 2 — Replay harness and viewer

Deliverables: `src/mountnav/replay/`, `src/mountnav/viewer/`, `scripts/replay.py`,
and the viewer entry point — which shipped as `scripts/label_view.py`, not the
planned `scripts/view.py`; see the merge note below.

- [x] Episode reader producing `Frame` objects to the same interface as live capture —
      `src/mountnav/replay/reader.py`'s `EpisodeReader`, 2026-08-07. Thin adapter over
      `read_episode()`: `Tick.t_tick` *is* the capture timestamp (`record.py` sets it
      directly from `t_capture`), so `Frame.t_capture` reconstruction is exact, not
      approximated; decode failures (`seq == -1`, `telem is None`) pass through
      unchanged. `scripts/view_episode.py` (Phase 1) already covers per-run inspection
      via `read_episode()` directly and was left untouched — this reader is additive,
      built for the Phase 3 loop, not a viewer dependency.
- [x] Scrubbing viewer with overlays — **done 2026-08-17** as `src/mountnav/viewer/`
      (`canvas.py`, `episodes.py`, `sampling.py`, `labels_io.py`, `rim_color.py`,
      `detector_config.py`, `picker.py`, `random_batch_screen.py`, `timeline_screen.py`,
      `app.py`), entry point `scripts/label_view.py`. Merged `scripts/label_frames.py`
      (random-batch bbox labeling) and `scripts/view_episode.py` (scrubber + detector
      overlay) into one app rather than two near-duplicate ones — both needed the same
      fit-to-canvas/scale/offset/click-mapping logic (the type checker had already
      flagged it as a repeated fragment), and the "viewer" and "labeler" turned out to
      be the same screen: `TimelineScreen` *is* the viewer whenever no relabeling
      happens, and the labeler whenever it does. Detector predictions are now lazy and
      per-frame (background thread, debounced, cached per detector-rebuild epoch)
      instead of `view_episode.py`'s old upfront whole-episode batch pass — switching
      detector config live no longer means re-running over the whole episode, and
      scrubbing never blocks on a slow detector. `scripts/label_frames.py`/`scripts/
      view_episode.py` kept alongside, unchanged, for a transition period — not deleted
      yet (user's explicit call, 2026-08-16 planning discussion).
- [ ] Export of any frame + overlay to PNG (for figures) — still deferred, no figure
      need yet.

**Exit criteria (amended 2026-08-07, met 2026-08-17).** Original: "can scrub a
recorded run end to end, inspect any tick, and export a figure-quality frame" —
scrub/inspect fully met by `src/mountnav/viewer/`'s `TimelineScreen` (plus overlays,
which the original criterion didn't even ask for). PNG export remains the one
carried-forward item, deferred until there's an actual figure need.

### Phase 3 — Loop skeleton, Stage 0 perception, replay-only

Deliverables: `src/mountnav/loop/`, `tracking/`, `planning/pursuit.py`,
`perception/baseline_cv.py`, `actuation/{base,null,logging}.py`.

- [x] Actuator interface + Null and Logging implementations. **No Windows actuator yet.**
      `src/mountnav/actuation/{base,null,logging}.py`, 2026-08-07.
- [x] Loop with the tick contract from §5.1 — **amended scope, replay-only:** implemented
      as a single deterministic loop (`src/mountnav/loop/replay_driver.py`), not real
      two-thread/size-1-slot concurrency. §5.2 already specifies replay's clock as
      "simulated, as fast as possible," not wall-clock — D2's two-thread async design
      exists to stop a *live* 60Hz loop blocking on GPU inference, which isn't a replay
      concern, and real threads would make offline scoring/sweeps (§5.3) nondeterministic.
      A `perception_delay_ticks` parameter simulates the staleness a live async
      perception thread's size-1 slot would produce, without needing real concurrency.
      The literal two-thread/size-1-slot loop is deferred to the live driver — **built
      2026-08-23 as `policy/live_chunked.py`**, see §5.1.
- [x] HSV ring detector with a geometric plausibility check (aspect ratio, area vs
      expected range). `src/mountnav/perception/baseline_cv.py`, 2026-08-07 — generic
      and tested (synthetic colored blobs), but **not calibrated**: the ring's actual
      HSV color has never been measured (checked this file and `docs/devlog.md` — no
      color reference exists anywhere), so `hsv_lower`/`hsv_upper` are required
      constructor args with no default, not a guessed-at "WoW ring color."
- [x] Tracker: `NavTarget` construction, screen-space velocity, extrapolation, state
      machine. `src/mountnav/tracking/tracker.py`, 2026-08-07 — all five D4 states
      (`VISIBLE`/`LOST`/`STALLED`/`DISMOUNTED`/`ABORT`); `DISMOUNTED` reads straight off
      telemetry, `LOST`→`STALLED`→`ABORT` off tunable time-since-last-detection
      thresholds. `age_ms` is exposed on every `NavTarget` rather than folded into
      `confidence` (§5.1's own stated philosophy).
- [x] Pure pursuit controller with exposed, tunable gains. `src/mountnav/planning/
      pursuit.py`, 2026-08-07 — proportional + lead closed-form (D3). No turn-rate cap
      implemented, per D3's own note that this was flagged but explicitly deferred.
- [x] Offline scoring from §5.3. `src/mountnav/replay/scoring.py`, 2026-08-07 —
      `steering_agreement` (RMSE/correlation vs. human), `ability_timing`
      (precision/recall within ±200ms), `latency_sensitivity_sweep` (reruns
      `run_replay` at each `perception_delay_ticks`, returns the (k, error) table —
      not a rendered plot; no plotting dependency exists yet). Wired into
      `scripts/replay.py`, which now always prints steering agreement + ability
      timing against the episode's own recorded human actions
      (`EpisodeReader.human_ticks()`, added for this). **`ring_center_error` is a
      real, tested function but has never been run against real labels** — see
      below, this needed a design decision on where ground truth even comes from.

**Ground-truth decision for `ring_center_error` (2026-08-07).** Geometric
reprojection from world coordinates (ring position -> expected screen position via
player position/facing/FOV) was considered and ruled out: it needs altitude and
camera pitch, and both are already-documented lost telemetry (§3.1 — `UnitPosition`
returns z=0 in the open world, `GetUnitPitch` was removed in patch 7.1, neither has
a sanctioned replacement). **Decision: manual annotation instead.** `scripts/
label_frames.py` samples random frames from one or more recorded episodes and lets
a human mark each one.

**Revised 2026-08-07 after seeing real screenshots (first labeling pass used a
single center-click, produced unusable data):** the ring is a large, mostly
translucent open loop — its interior is see-through (sky/terrain visible through
the hole), and its screen size varies from near-full-screen down to ~10x10px. A
center click samples whatever background happens to be behind the hole, not the
ring's own gold/bronze rim — confirmed by the first 50-label pass, whose sampled
hues spanned nearly the whole color wheel *within single episodes*, not a
coherent color. **Switched to bounding-box labeling**, 2 clicks (opposite
corners, not drag — live rectangle preview between them), one bbox per frame
(or `n` for "not visible"). For partially occluded/cut-off rings, the label is
the *full inferred extent* (best-estimate of the whole ring), not just the
visible fragment — matches what `NavTarget`'s position/size actually represent,
and correctly lets a detector's accuracy degrade under real occlusion rather
than being graded against an artificially shrunk target. Color is sampled from
the bbox's rim band (excluding a central square — the hollow interior) at the
most-saturated pixels there, not a flat mean — meant to directly inform
`baseline_cv.py`'s still-uncalibrated `--hsv-lower`/`--hsv-upper`. Output moved
to `data/labels/ring_bboxes.json` (new schema: `bbox`/`hsv_estimate`, not the
old `uv`/`mean_hsv` — the old `data/labels/ring_labels.json` point-format file
is superseded, not migrated). `ring_center_error` (`src/mountnav/replay/
scoring.py`) updated to consume bboxes: ground truth center is the box midpoint,
and — new, enabled by having real box extent — apparent radius is now also
compared (`size_error_px`), which point labels could never validate.

**Exit criteria — met, but not by Stage 0.** `scripts/replay.py` runs the tick contract
offline against any recorded episode and scores it against that episode's own human
actions (steering agreement, ability timing, optional ring-center error and latency
sweep), and real schema-current human runs have existed since 2026-08-08 — the two
data gaps above closed. The one part that never closed is `baseline_cv.py`'s HSV
calibration, and deliberately: the classical detector was superseded before it was ever
tuned (Phase 4), so `hsv_lower`/`hsv_upper` remain required arguments with no default
rather than a guessed-at "WoW ring colour". The manual-annotation decision above stands
and is what the whole labelling pipeline was built on.

### Phase 4 — Dataset at scale + auto-labelling from the CV detector — **superseded 2026-08-07**

Never built as scoped. `baseline_cv.py` hit a real ceiling in practice — colour
alone is not unique to the ring in a full 3D scene, and geometric plausibility
checks (area/aspect/circularity) cannot rule out the collisions either — so
auto-labelling a large corpus from it would have poisoned the training set. The
project went from hand-labelled data straight into a compressed Phase 5. Not a
wasted detour: it is the outcome D1 predicted, with evidence behind it.

### Phase 5 — Learned perception: frozen backbone, trained head, YOLO — **met 2026-08-21**

Deliverables: `perception/{dino_head,trained_head,yolo_head,fallback}.py`,
`perception/base.py`'s `Detector` protocol, and `scripts/mvp/` (retired
2026-09-05 — see below).

- [x] Domain-gap sanity check (2026-08-07) — frozen DINOv2 separates ring from
      background crops at 90–95% 1-NN accuracy on WoW's stylised rendering, so
      the backbone is worth building a pipeline around.
- [x] `DinoRingDetector` (2026-08-08) — nearest-centroid over DINOv2's native
      patch grid, no training loop. First detector to beat classical CV by an
      order of magnitude. ~10 ms/frame on the 3070 against ~900–1100 on CPU.
- [x] `TrainedHeadDetector` (2026-08-18) — a logistic head over the same frozen
      features. Beat nearest-centroid on precision *and* localisation at once,
      which nearest-centroid's decision boundary structurally could not.
- [x] `YoloRingDetector` (2026-08-21, at the supervisor's direction) — a
      fine-tuned `yolov8n` run against the same labels for an honest
      comparison. ~10x tighter per-frame localisation at comparable recall.
- [x] `FallbackDetector` — YOLO primary, trained head second. The operating
      setup for the whole single-class generation.
- [x] Validated on held-out **episodes**, never a frame split (frames within a
      run are near-duplicates and inflate every metric).

**Two findings outlived every threshold this phase produced.**

1. *A labelling bug that invalidated the earlier numbers.* The gold/blue "ring
   colour" split was never real — `sample_rim_hsv()` was sampling each ring's
   bright interior glow rather than its translucent rim — so a colour filter
   was scoring detectors against a subset of the labels. Removed 2026-08-21;
   usable labels went from ~175 to ~1580.
2. *Per-frame metrics do not predict the live task.* YOLO wins every offline
   column and still cannot pass a route on its own: it fails to **sustain** a
   detection across consecutive frames, conflicts when two rings are on screen,
   and collapses in situations absent from the label distribution. The DINO
   heads, far worse per-frame, are more stable live. Nothing in the holdout
   evaluation measured temporal sustain or multi-ring disambiguation — the two
   things completing a race actually requires. This is the first of the
   offline/live gaps that recur through the rest of this plan.

Every threshold and checkpoint from this phase is superseded — by the two-class
split (Phase 9) and then by perception_v2 (Phase 11). The pipeline was frozen
under `scripts/mvp/` alongside `data/{labels,models}/mvp/` so that its numbers
stayed reproducible. **That is no longer true and the pipeline is retired
(2026-09-05):** the same round deleted `run1`-`run20`, the episodes it was
trained and scored on, so the artifacts could no longer reproduce their own
results. Numbers: `docs/devlog.md`, 2026-08-07 → 2026-08-21.

### Phase 6 — Traversability head — **not built, deliberately**

No obstacle/traversability head exists and none is planned in the current
scope. Traversability survives as a **label axis** instead —
`open`/`partial`/`blocked`/`unsure` on `current` boxes only (`docs/LABELING.md`,
2026-08-23) — collected so the correlation between occlusion and flyability can
be *measured* rather than assumed, and deliberately not collected for `next`
rings, which are not observable from the current frame.
`Perception.traversability` stays in the schema (§4) and is always `None`.

### Phase 7 — Live actuator — **done 2026-08-21**, brought forward at the user's request

Brought forward from its planned position ("i consider the ring detector
plausible, i would like to test it out in real game").

- [x] `mountnav.actuation.uinput_actuator.UInputActuator` — **not** `SendInput`
      as this plan originally assumed: WoW here runs under Wine/Proton (D8), so
      the actuator injects relative `REL_X`/`REL_Y` through the same
      `evdev`/`uinput` mechanism `scripts/diagnostics/calibrate_input.py`
      validated, converting `dyaw`/`dpitch` at V7's measured 0.1253°/count.
- [x] Hotkey arm/disarm (`LiveInputMonitor`, default F3), starts disarmed. The
      human holds RMB and keeps the stick at all times; taking over is one
      mouse movement, and that is what makes this apparatus a DAgger recorder
      (Phase 10) as well as a controller.
- [x] `scripts/live_control.py` (CLI) and `scripts/live_control_ui.py` (Tk,
      persistent connection) over one shared implementation,
      `actuation.live_session.run_live_control`.
- [x] Live recording: every live session writes the same episode format as a
      human demonstration, so a flight is replayable and reviewable.

Ability actuation was **not** part of this phase and did not exist until
Phase 12 — until 2026-08-27, `UInputActuator.send()` ignored `Action.ability`
entirely and 100% of ability presses in every recording were human.

**Real bug found from a recorded session, 2026-08-21:** on losing detection the
agent kept acting on an exhausted target and span off. Fixed; the rule it
produced — never keep executing a plan past its end — is why `ChunkExecutor`
(Phase 8) commands zero rather than freezing on its last value.

### Phase 8 — Chunked action policy: the thesis centrepiece — **built 2026-08-22, flies**

The pivot from engineering to the research contribution, and the point at which
this plan's original Phase 8 (a behavioural-cloned *energy* policy) splits in
two: behaviour cloning moved to **steering**, and abilities became a
deterministic rule (Phase 12). D3's split is inverted in the shipped system;
see §2.1 D3.

The claim, from the user's own account of how they fly: a human processes a
frame, sets a requirement, then executes a *motor program* over the next few
hundred ms open-loop until a later frame confirms or contradicts it. Perception
is intermittent, action is continuous. So the model predicts **the sequence of
`(dyaw, dpitch)` for the next H ticks**, not a per-tick delta. Named honestly
as *action chunking* (the ACT/ALOHA line), arrived at independently here from a
different motivation — live-loop latency plus intermittent human control — and
defended by an ablation grid rather than by novelty.

Deliverables: `src/mountnav/policy/` (`chunks`, `dataset`, `model`, `eval`,
`features*`, `training*`, `live*`), `scripts/train_policy*.py`.

- [x] Chunk extraction as a pure slicing operation over data that already
      exists — every episode stores every tick's raw input counts, and V7's
      constant makes them degrees. **Zero labelling required.**
- [x] Three model variants: **A frame** (ResNet18 over pixels), **B vector**
      (detections + telemetry, no pixels), **C hybrid** (both, with a gate on
      the image branch).
- [x] Persistence-class baselines (`zero`, `repeat_prev`, `train_mean`) scored
      on identical holdout samples in every table. `repeat_prev` is brutally
      strong at short horizons and is the reason RMSE was never the metric.
- [x] Live execution: `policy/live.py` (single-step, re-plan every tick) and
      `policy/live_chunked.py` (2026-08-23) — **the latter is D2's two-thread
      design, finally built**: control thread at capture rate, inference on its
      own thread publishing to a size-1 slot, and a time-integrated
      `ChunkExecutor` that delivers exactly the portion of the plan spanned by
      each tick's real duration.
- [x] `policy.jsonl` sidecar per live session (full predicted chunk, capture
      timestamp, inference latency, commanded rate) so prediction-vs-movement
      timing is analysable offline without touching the frozen `Tick` schema.

**The finding that set the method.** The first policy was trained on ~75%
deliberately-non-optimal demonstrations; flown live, it reproduced their
weirdness exactly on the sections recorded that way and flew well on the
sections recorded well. Offline chunk RMSE could not see the difference at all
(~0.2% apart). Behaviour cloning copies demonstration *quality* — which is
direct evidence the model follows its demonstrations rather than noise, and the
reason **closed-loop evaluation is the primary metric for the policy and
offline chunk RMSE is a sanity check only**.

### Phase 9 — Two-class perception, stages, and a labelling scheme — **done 2026-08-23**

Prompted by the live failure Phase 5 could not measure: the detector locks onto
whichever ring scores highest, which is often the *next* checkpoint.

- [x] **Label schema v2** — several boxes per frame, each carrying a class
      (`current`/`next`) plus two independent axes: occlusion
      (`clear`/`soft`/`solid`/`ring`/`self`) and traversability on `current`
      only. `boxes: []` is an explicit negative, distinct from unlabelled.
      v1 records upgrade in memory, so the frozen mvp tooling still reads them.
- [x] **`docs/LABELING.md`** written *before* the first label, with four
      reference frames and one mechanical extent rule ("box the pixels where
      you can see ring material"). The mvp set's problem was never the count —
      it was that label 1 and label 800 did not mean the same thing. Accepted
      cost, recorded rather than rediscovered: the box centre stops being the
      ring centre, so position-error numbers are not comparable across stages.
- [x] **Stages** (`mountnav.stages`, `data/stages.json`) — one generation of
      labels, the detectors and policies trained from them, and the outputs
      those detectors cached, partitioned as `data/{labels,models,policy_cache}/
      <stage>/`. Holdouts are declared data, not a constant duplicated across
      scripts. Deliberately **no cross-stage fallback**: a silent one is how
      "which labels was this trained on" became unanswerable.
- [x] **Two heads over one backbone pass** (`scripts/hybrid/train_dino_heads.py`),
      each head's negatives including the other class's boxes, plus a two-class
      YOLO. `YoloRingDetector` gained a `target_class` so a high-confidence
      `ring_next` can no longer be steered at.
- [x] **Detector generations 41 → 113 → 213 → 444 → 921 labels**, every
      generation re-scored on one val set. Two wrong calls were made and
      corrected along the way, both from reading a small val sample as a
      plateau; the standing lesson is that "flat across generations" means
      nothing until the range is wide.
- [x] **The coherence pass** (2026-08-24, `perception/coherence.py`) — four
      pure per-frame rules that resolve one ring named twice and elect a single
      `current`, with the losers *relabelled* `next` rather than deleted.
      Selection by **area** (the sequential-race prior); detector confidence
      as a selector is *worse than no culling at all*.

The measurement that mattered here is `wrong-current` — "is the box finally
steered at on the true current ring" — because mAP scores boxes independently
and pools over the set, so it never asks whether one frame's class assignment
is coherent. The deployed detector posted `ring_current` precision 0.983 while
calling the next ring `current` on 45% of both-ring frames.

### Phase 10 — DAgger, an eval protocol, and the policy generations — **2026-08-24 → 2026-08-26**

This is where the original sketch's "Phase 8: DAgger-style recovery data"
actually landed. The Phase 7 apparatus already *was* the DAgger recorder: the
policy flies, the human takes the stick on error, and the takeover stretches
are exactly the recovery data behaviour cloning lacks.

- [x] `docs/DAGGER_PROTOCOL.md` — recovery data is collected as
      `require_source="human"` frames from policy-flown recordings, so the
      policy's own entry into the bad state is dropped for free.
- [x] `docs/EVAL_PROTOCOL.md` — v1 ("wait and see") was thrown away after two
      flights: WoW races auto-fail on a checkpoint timer, so letting a run die
      ends the experiment after one event, and late recoveries poison every
      gate that follows. **v2** recovers promptly to a standard approach, logs
      the miss anyway, and scores interventions and misses *per gate*.
      Measured noise: half-to-half spread inside a single flight reaches
      6.1pp against a 4.2pp range between models, so ~4 flights per model are
      needed to resolve a 4pp difference.
- [x] `docs/FLIGHT_CARD_FORMAT.md` — a table of flights plus predictions
      written **before** flying, never edited afterwards.
- [x] Three policy generations, each retired into `data/models/hybrid/policies/
      retired_*/` with a README rather than deleted (a retired checkpoint is
      the only way to reproduce a flight recorded against it):
      **v1** (`policy_*`, retired 2026-08-26, `policy_fac_gateany_a01` kept as
      the surviving baseline), **gen2** (`g2_*`, folded DAgger data — 51,880
      chunks including 83 takeover episodes; the fold halved yaw reversals),
      **gen3** (`g3_*`, 18-column split-glide vectors).
- [x] **`g3_pass_split` is the model of record.** 5.5% takeover with zero
      flight losses on `wild_preserve`, 87.0 s — the best flight of the
      generation, and the first gen2/gen3 model to reach v1's level there.

**Two results from this phase are load-bearing everywhere downstream.**
*Passthrough is real*: identical 18-column vectors differing only in the image
gate's floor gave 5.5% takeover against 14.9% — 2.7x — and the pattern that
`alpha` buys autonomy at the cost of pace holds on three courses.
*Takeover% is a joint measurement of the policy and the operator*: a flight
nobody rescues scores near-zero and crashes, so a hands-off flight must be
marked as such in `review.txt` and scored on its review alone.

### Phase 11 — perception_v2 — **done 2026-08-25 → 2026-08-26**

The largest architectural change since the policy was introduced. Contract:
`docs/PERCEPTION_V2.md`.

The problem it fixed was ownership, not accuracy: roughly 150 lines of
perception logic — candidate selection, de-duplication, class arbitration,
YOLO-else-head fusion — lived inside `policy/features.py`, operating on cache
rows. So live and offline reached the *same decision by different code*, the
decision was never recorded (`perception=None` on every live tick), and two
modules implemented the same precedence independently.

Four stages, four types, four inspection points:

    Frame  ->  Observation  ->  Decision  ->  Detection

- `Observation` is **raw** detector output: every box (NMS off), plus the full
  patch score grid per head. Stage 2 is stored, so any rule or threshold is
  re-derivable offline, forever, without a GPU.
- `Decision` carries every candidate considered, its score, and the rule that
  chose the winner. Stage 2→3 is a **pure function** — no model, no I/O, no
  device — so a re-select costs 0.1–0.9 ms against 21 ms for a full observe.
- `Detection` is the only type `policy/` may import.

- [x] `perception_v2/{observe,select,emit,metric,record}.py`; drivers under
      `scripts/perception/` (`run`, `emit`, `score`, `derive`, `label_targets`).
- [x] A frozen failure metric scored on three **disjoint** frame sets —
      both-ring, one-ring, empty — because pooling them is what hid detector
      precision. "On the ring" means the point falls inside the labelled bbox,
      so no distance tolerance had to be invented.
- [x] The admission rule **derived, not invented** (`scripts/perception/derive.py`
      ranks every available statistic by AUC first). No statistic exceeds 0.85,
      so every operating point is a trade and is recorded as one.
- [x] `policy/features_v2.py` — a flat read of an already-decided detection and
      nothing else. The vector is **a list of column names**, each the path to
      the number it reads (`cur.uv.0`, `telem.glide_speed`, `@facing_rate`), so
      an input experiment is an edit to a list on a command line, and a
      checkpoint records its input vector literally.
- [x] The **sliding gate**: `@<cls>.recency:<tau>` = `exp(-age/tau)` turns the
      hybrid's hard image gate into a ramp with no model change at all. The
      hard gate makes a 0.9-magnitude swing five times a second; the ramp
      reserves full pixel control for genuine sustained blackouts.
- [x] The live path caught up (2026-08-26): dispatch from the checkpoint's own
      meta, one shared feature implementation, the sensor resolved from the
      detection set's recorded `SelectParams` and md5-checked against the
      weights the lineage names, gate columns re-resolved **by name**.

Like-for-like against v1, everything that got worse is `miss` and `hit` fell by
exactly what `miss` gained: v2 is 2–16x better at not inventing a ring and
worse at answering. Which is preferable is a flight question, not an offline
one.

### Phase 12 — The rule-based speed controller and ability actuation — **done 2026-08-27**

The agent could steer but could not press a key: `UInputActuator.send()`
ignored `Action.ability` and the device declared no keyboard capabilities.

- [x] A second `uinput` device (EV_KEY only, created only when abilities are
      enabled — the mouse device's capability set is load-bearing and must not
      be reclassified), with key codes inverted from
      `recorder.input_capture.ABILITY_KEYS` so the key injected for "surge" is
      the key recorded as "surge". Deferred release rather than a blocking
      hold, so the loop never stalls at the moment the rule fires.
- [x] `actuation/speed_control.py` — four proprioceptive rules: `GROUNDED` →
      ascent, `SLOW` → surge (hysteresis on re-arm), `FALLING` → surge, and
      `IMPACT`, which **suppresses** rather than triggers. 2.42 presses/race
      over 31 clean human runs, against a human mean of 15.3.
- [x] Provenance: `manifest.json` carries `speed_rule` and the whole
      `speed_config`, and the rule's presses are recorded as
      `Action.source="speed_rule"` against the human's `"human"`.

**Why a rule and not a learned policy** (this is D3's inversion, and it is
evidence-backed): the demonstrations disagree with themselves about ability
use — 19–39 presses per race in `run1`–`run9` against 0–7 in `run21`–`run31`
on the same course — and *low* press count is the better flying. Behaviour
cloning has no way to know which half of its demonstrations to imitate, and the
label that separates them ("this pilot knew the route") is not in the data.
The rule also deliberately **does not read detections** (user: "i think it
might be hidden poison") — purely proprioceptive means a misfire is always the
rule's fault.

The generation flown with it, **gen4** (`g4_a010_t10`), completed the α/τ square
on gen3's exact recipe. It had the best offline `amp_yaw` of the three and the
worst flight. It also inherited gen3's training set, which the next phase then
found was contaminated — so the α/τ square is recorded **unresolved**, not
settled.

### Phase 13 — The dataset rebuild and gen5 — **done; superseded 2026-09-08 by Phase 14**

Started from a hunch with nothing behind it ("i feel corruption error in
current dataset"). There was one, and it was semantic rather than structural:
nothing malformed, nothing failing to load.

- [x] **The audit.** The section labels were inverted — measured by the
      operator's own standard (2–10 ability presses per race is a pilot who
      knows the route, 40–60 is one who does not), the pool named `optimal`
      is the **worst** flying in the dataset at 30.4 presses/race, and `clean`
      is the only pool inside the good band. And **40.5% of the 51,880-chunk
      training set was data the project's own rules exclude**: `--sections
      clean` filtered `discover_episodes` only, while `--add-episodes` and
      `--holdout` appended straight past it. 87 of 98 episodes came through
      those two unfiltered doors. The checkpoint meta recorded
      `sections: ['clean']` — the flag, not the outcome, which is how it stayed
      unexamined.
- [x] **The holdout was contaminated too** — it contained `run5`, the single
      worst-flown run in the dataset. Every offline number quoted for gen3 and
      gen4 is scored partly against data now classified unusable.
- [x] **Retirement and compaction.** 18 contaminated demonstrations retired
      from training and kept only for their labels (`compact_takeover.py
      --mode labels-only`, 4.94% of frames kept, 257.6 GiB freed), plus 30
      planless policy flights in takeover mode. `data/course_plan_gen5.json`
      is the live plan: 78 rows, the 20 contaminated ones dropped.
- [x] **The gen5 dataset.** Nine fresh runs, three courses (wild, river,
      vakthros), two `clean-optimal` and one `clean-bad` each, speed rule
      active on all nine, LMB held to mark recovery frames. 25,583 frames, 0
      decode failures, every manifest agreeing with its plan row. Every ability
      press in the set came from the rule; the humans pressed nothing.
- [x] **`scripts/gen5/`** — `observe_gen5` → `emit_gen5` → `train_policy_gen5`,
      resumable and course-batched, keeping the raw stage-2 store so any future
      threshold is re-derivable without a GPU.
- [x] **The composition guard.** All three doors assemble a union and the
      section check runs **last** over that union, so no door bypasses it and a
      fourth is covered by construction; `EpisodeRef` is the only currency
      downstream, so an unvalidated path cannot reach chunk extraction. Verified
      by running it, not by reading it. The checkpoint now records the resolved
      `train_composition`/`holdout_composition` and the door each episode came
      through.
- [x] **A holdout that does not leak.** A contiguous middle slice per
      `clean-optimal` episode with a purge width derived from `extract_chunks`'s
      own footprint (`horizon + target_shift` = 9 ticks), disjointness tested
      on chunk footprints rather than start indices. At `horizon=8, stride=2`
      consecutive chunks share 6 of 8 ticks, so a random-frame holdout measures
      memorisation. All three courses are now both trained on and scored; the
      old holdout measured one.
- [x] **Four policies, five flights on wild.** `g5_pass` (α 0.10 / τ 0.30),
      `g5_a005`, `g5_a010t10`, and an unplanned control `g5_optonly` trained on
      `clean-optimal` alone. The τ bet registered in `docs/G5_FLIGHT_CARD.md`
      **held**; `g5_a005` produced the worst flight of the round.

**Where this stands, and it is not resolved.** The operator's verdict, written
before any number was computed: *"gen3 was times better in general performace.
gen5 has great tendancies behaviurs and lacks execution and commitment of
them."* That maps onto one column — `commit` fell 46%, 34.8 for gen3 against
18.6 for gen5. The cause is measured: the `clean-bad` runs are 49% of the
training chunks, and **6,128 of their ticks (24% of every frame in the dataset)
carry state `VISIBLE`** — the operator flying deliberately wrong with the ring
on screen. Behaviour cloning cannot know those frames are ironic. The
`g5_optonly` control then separated two failure modes that had been confounded:
deleting the bad runs restored `commit` to 33.2 (essentially gen3's) **and
tripled takeover to 17.9%**, because with no bad-run data there is nothing to
learn correction from.

`g3_pass_split` therefore remains the baseline; gen5 has not displaced it.

**The next experiment, and its prediction is registered:** keep the 5,010
`TAKEOVER` ticks, drop the 6,128 `VISIBLE` ones, retrain `g5_pass`'s
configuration on the result, and fly it against `g5_optonly` — expecting
`commit` near 33 and takeover back under gen3's 6%. The marking already exists
per tick (`Action.mouse_left`, `state="TAKEOVER"`); `extract_chunks` has no
filter for it and `training_gen5.py` selects at episode granularity, so this is
a per-tick mask the pipeline cannot currently express. That is the one thing to
build in this phase.

**Standing items, carried from `docs/devlog.md`:**

- **The offline metric cannot rank these models.** Holdout RMSE separates the
  three gen5 policies by 0.26% and `amp_yaw` orders them identically to the
  contaminated generation — clean data reproduced the ordering without
  redeeming it. Counting this round, offline has ranked backwards or failed to
  rank **six** times. `amp_yaw` and holdout RMSE describe a checkpoint; they do
  not order checkpoints for this task. Rounds are settled by flying.
- **No `review.txt` exists for any of the nine recordings** — for the dataset
  the current generation is built on, the primary evidence is missing.
- **Vakthros is the weakest course on every axis at once**: 60.8% `current`
  detection (7.6pp below the 68.4% retained-clean baseline), 40% of the frames, and the worst
  entry-frame ratio of the three bad runs. If gen5 flies badly, this is a
  candidate cause with nothing to do with the gate.
- **Data volume is an unseparated confound on every gen5 row**, and
  `g5_optonly` beating `g5_pass` on 5,627 chunks against 11,023 is evidence
  that *more* is not the axis.

### Phase 14 — Atlas: a frozen recorder, the g6 set, and a matched baseline — **CURRENT PHASE, from 2026-09-08**

The pivot: the apparatus stops being a variable. Every earlier generation changed
the recorder, the labels, the detector and the policy inputs between rounds, so no
result could be attributed to any one of them. Atlas freezes the episode format and
the feature set, and varies only data.

- [x] **Recorder freeze** (`docs/RECORDER_FREEZE.md`). `game_time` is the join
  anchor, never `seq` (16-bit; it wrapped mid-recording in 5 of 38 episodes) and
  never row position. Its §2 `frames_index` is built on the read side and §3
  sparseness is produced by post-hoc pruning; sparse recording in the writer is
  not built — see the freeze's status table. Raw frames are
  retained by owner decision, not deleted.
- [x] **The g6 clean-optimal set.** 38 episodes, 124,313 ticks, 19 courses, each
  flown in `default` and `reverse`. Registry `data/course_plan_atlas.json`. Three
  g5 flights were promoted after their direction was established from the
  trajectory (path-order matching), not the operator-typed `mode`; their
  unchosen duplicates are kept at full resolution and archived at 960 px.
- [x] **Naming** — `{generation}_{course}_{mode}_{section}{n}`; a course whose
  first word collides gets a camelCase disambiguator (`azureSprint`).
- [x] **Holdout: the course `wild_preserve_stalom`, both modes** — with a stated
  limitation: `wild_preserve_circuit`, a training course, sits 138 yd away
  (course-mean centroids) and shares its terrain. The next-nearest course is
  925 yd away.
- [x] **Detector caches** for all 74 clean-optimal + DAgger g6 episodes with the
  hybrid stage's detectors (atlas has none of its own), emitted under the exact
  variant the baselines used. Eval flights have none.
- [x] **The trainer's defaults are the baseline architecture** (`LIVE_BASELINE`,
  18 columns, sliding gate). They were a 14-column, `any`-gate configuration older
  than every surviving model.
- [x] **Matched baseline `g6_baseline`** — identical architecture and
  hyperparameters to `g3_pass_split` / `g5_bigdata` / `g5_gen3clean`; only the
  data differs.
- [~] **Ring maps** — hand-marked in `label_view`, stored under
  `data/courses_routes/`. Only a plan-sourced course may key a route file. First
  route: `wild_preserve_stalom` default, 25 rings, scored by `scripts/ring_eval.py`;
  no other course marked.
- [ ] **Atlas labels and an atlas detector.**
- [x] **`frames_index` + post-hoc pruning** (freeze §2, read side) — built for the
  DAgger round; `read_episode` serves pruned episodes by tick.
- [ ] **Sparse recording in the writer** (freeze §3).
- [x] **DAgger round 1** — 36 episodes over 18 courses, correction + failure each.
- [x] **Clean+DAgger policies** — `g6_clean_dag` (9.7%), `g6_clean_dag_w30` (30%),
  `g6_clean_dag_w50` (50%); flown on the holdout and training courses.
  **`g6_clean_dag_w30` is the reference** (owner, 2026-09-17).
- [ ] **Capture stall** — the synchronous frame write in the live loop blocks on a
  nearly full disk (eval17). Not fixed.
- [ ] **Label view on pruned episodes** — `timeline_screen` does not handle
  `SparseFrames`.

Known, measured, and deliberately not changed for the baseline: `@facing_rate`
holds the last turn rate across an unchanged heading, because its design assumed
~20 Hz telemetry. Heading has no such cap, so on 23.5% of in-race ticks the column
reports a turn > 10 deg/s while flying straight. Every surviving checkpoint was
trained on and flies with this behaviour, so it is kept; a corrected rate would be
a new column, tested as an A/B.

### Later (sketch only — do not build yet)

- **Next YOLO / DINO generation, if there is one: sample labels for location
  coverage, not only for bad detections** (owner, 2026-09-10). Pick frames to
  label so the training set spans the in-game areas the courses fly through,
  not just the frames where the current detector failed.

- **Robustness sweeps and ablations** — noise, blur, lighting; the input and
  horizon ablations the novelty defence rests on. Partially begun (input
  ablations, the α/τ square), never run as a systematic pass.
- **A→B mode** — the world-waypoint target producer feeding the same planner
  (§1). Not started; the `NavTarget` unification claim depends on it.
- **Ground-mount transfer** — the generalisation chapter (§1). Not started.
- **A learned energy/ability policy** — deliberately parked behind the rule
  (Phase 12) until there are demonstrations whose ability use is worth
  imitating.
- **PNG figure export** from the viewer (Phase 2's one carried item).

---

## 7. Empirical questions

Numbered `V*` and settled in order. **An answered question is a result**, so answers are
kept with their questions rather than deleted. V1–V9 are closed; what is genuinely open
is at the end.

### Answered

- **V1.** *Does `GetPlayerFacing()` return non-nil during an active race?* **Yes —
  answered by use, 2026-08.** Races and open-world travel are not instanced, and
  `facing` decodes on in-race ticks of every recorded race. `@facing_rate` (§6 Phase 11)
  is built directly on it; the only caveat measured is cadence, not availability — the
  addon updates telemetry at ~20 Hz against 40–53 Hz capture, so only 46–54% of ticks
  carry a *new* facing reading, which is why that column is recomputed on change rather
  than differenced every tick.
- **V2.** Does `UnitPosition` return valid coordinates in the target race zone?
  *Answered 2026-08:* x/y valid in the open world (z lost — see §3.1).
- **V3.** Which exact charge/cooldown query is correct for Skyward Ascent and Surge
  Forward in the current patch? *Closed 2026-08-27:* `C_Spell.GetSpellCharges(372608)`
  works on 12.0.7 and vigor is reported as charges. The recharge fraction is real and
  usable — the speed rule reads `Telemetry.charges` live, flights record fractional
  minima (4.125, 4.25, 5.0) and one flight ran the bar to **0.000 for 8.7 s**, which is
  the behaviour the field was added to expose.
- **V4.** Does the client apply color grading or post-processing to UI textures at the
  chosen graphics settings? *Answered in practice, never swept:* the CAL×16 ramp
  absorbs it — 0/3148 and 0/3161 checksum failures on the Phase 0 exit runs, and
  `decode_failures: 0` across all nine gen5 recordings. 4 bits/channel is enough **at
  the settings actually used**. `calibrate.py` was never re-run at low vs ultra, so a
  settings change is still an unmeasured risk; `FIELDS_SHA` in the manifest (§3.2) is
  what would let a bad batch be identified after the fact.
- **V5.** *Resolved 2026-08:* `mss` (X11 grab) returns pure black frames on this
  machine — confirmed by eye via `--video`. Root cause: GNOME Wayland blocks the
  legacy X11 screenshot path by design, **and GNOME 49 removed the Xorg session
  entirely**, so there is no X11 fallback session to switch to. Capture backend
  is now `src/mountnav/capture/portal_grab.py` — PipeWire via xdg-desktop-portal
  (`libportal`'s `Xdp` GObject bindings), the same stack GNOME Shell's own screen
  recorder uses. Nothing new was installed: `python3-gobject`, `libportal`, and
  `pipewire-gstreamer` all ship as part of a stock GNOME install; the venv only
  needed `python3 -m venv --system-site-packages` to see them (pip cannot usefully
  install PyGObject's compiled bindings on its own). One-time cost: the portal
  shows a picker dialog (choose the WoW window or monitor) on first run; with
  `persist_mode=PERSISTENT` the choice is cached to `~/.cache/mountnav/` and later
  runs skip the dialog. `mss_grab.py` (`--backend mss`) is kept for X11 machines.
  Sustained rate since measured at **~40–46 Hz** in real recording sessions.
- **V6.** Does hiding the default UI affect any of the above queries? **No** — every
  recording from Phase 0 onward was made on the stripped profile, and every field in
  §3.2 decodes on it. The addon's own strip is the only UI element inside the crop.
- **V7.** What is the counts-per-degree mapping for `Action.dyaw`/`dpitch` at the
  in-game mouse sensitivity setting used for recording? Raw `evdev` `REL_X`/`REL_Y`
  counts are what `input_capture.py` stores; `scripts/diagnostics/calibrate_input.py`
  (D8) measures yaw directly against `facing` telemetry ground truth. **Yaw done
  2026-08:** `+1000` counts → `+125.35°` at the default ~125 Hz/20-counts-per-report
  injection rate, and `+125.35°` again spread over ~8 s (5 counts/report @ 40 ms) —
  same result at two very different delivery speeds, so **0.1253°/count (7.98
  counts/degree) is a confirmed, rate-independent constant**, not an artifact of
  injection speed. **Closed 2026-08 — pitch deliberately not separately measured**
  (user's call): the policy only needs consistent relative deltas, not physically exact
  angles, and `GetUnitPitch` does not exist to check against (§3.1). This constant is
  now load-bearing in two directions — it converts recorded human counts into the
  degrees the policy is trained on, and converts the policy's degrees back into
  injected counts — so in policy mode the sign round-trips **by construction**.
  (Pursuit mode's geometric `--pitch-sign` remains a documented, unverified guess.)
- **V8.** *Done 2026-08.* Real in-game clock, for reconstructing actual frame timing and
  (eventually) scoring race completion speed against gold/silver/bronze thresholds —
  `time.perf_counter()` on the recording machine measures *our* loop, not the game's.
  Added `Telemetry.game_time = GetTime()` (addon's own client clock, ms precision, see §4)
  so decoded ticks carry a timestamp that comes from inside the game, independent of host
  capture jitter. Confirmed by researching community race-timer addons (Percursus,
  SkyridingRaceTracker): they all compute elapsed race time as `GetTime() - raceStartTime`
  themselves — there's no server-exposed race clock, `GetTime()` is exactly what "real
  in-game time" means at the addon-API boundary. Not yet secret-value-tested in combat
  (§3.1) — `GetTime()` isn't movement-related, unlikely to be gated, but unverified.
- **V9.** Race timer / checkpoint (`in_race`, `race_starting`, `race_time`) source —
  *done 2026-08.* Initial research (inspecting `Percursus` / `SkyridingRaceTracker`'s Lua
  source) assumed a per-race spell aura, curated per event like those addons' own
  quest-ID tables. **Corrected empirically:** the user found the real IDs in-game and
  they're universal across every race, not per-event —
  `C_UnitAuras.GetPlayerAuraBySpellID(375810)` = countdown ("starting"),
  `...GetPlayerAuraBySpellID(369968)` = race live ("ongoing"). No per-race curation
  needed after all. Implemented in `strip.lua`: `ReadRaceState()` →
  `Telemetry.in_race`/`race_starting` (existing spare flag bits, §4 — no strip layout
  change); `ReadRaceTime()` → `Telemetry.race_time`, `GetTime()` latched at `in_race`'s
  rising edge and reset to 0 when it goes false (same technique those addons use, V8).
  - **Gate progress is not machine-measurable. Closed 2026-08-25, re-confirmed
    2026-08-27, and the answer is definite.** No addon API exposes which checkpoint the
    player is on, and the `C_UIWidgetManager` fill-up-frames lead did not pan out.
    **`telem.ring_index` is a placeholder the addon never populates** (`strip.lua`
    writes a literal 0) — it is not "0 on these flights", it is 0 everywhere, always,
    and reading it is reading nothing. It keeps its slot in the strip layout only
    because removing it would change the wire format and invalidate every recorded
    episode. The `review.txt` template's structured fields (`gates_cleared`,
    `gates_missed`, `yaw_aggression`, `close_range`, …) are **vestigial** for the same
    reason: only the free-text note is written and only the free text is used, so their
    blankness carries no information either. **Gate counts, and whether a flight
    finished at all, come from the human's free-text `review.txt` and nowhere else** —
    `docs/deprecated/cards/RACE_CARD.md` asks for the race's gate count precisely because the denominator
    cannot be recovered from telemetry, and `race_s` from `score_eval.py` measures the
    *recording*, not the race.

### Open

- **V10.** *Under what condition does the live recorder emit `seq = -1`?* The sentinel
  itself is correct and intended (§4) — the open question is the rate. Most flights
  produce none (all nine gen5 recordings: `n_sentinel_seq: 0`), yet
  `g3_h4_rearm_wild` produced 9 in 3,759 ticks and
  `evalrr40_facing_vec256_wild_preserve` 11 in 158. Something intermittent makes the
  strip undecodable — a partially-composited frame, a capture landing mid-render, or
  the strip leaving the crop — and nothing distinguishes those hypotheses yet. Not
  data loss worth chasing on its own (the affected ticks are correctly marked and
  correctly excluded); worth closing because it is the one condition under which frames
  become unjoinable to their labels.
- **V11.** *Why is vakthros detection below baseline?* 60.8% `current` present-rate on
  the gen5 recordings (50.4% on `g5_vak_opt2`) against 70.6% on wild and 72.1% on
  river, with the same detection variant and the same floors that produced the
  **68.4%** baseline — the `clean` section (`run21`–`run31`, 33,960 frames), i.e. the
  data actually retained after the audit, not the older all-runs 66.1% figure that
  included 19 discarded episodes. Over all nine gen5 runs detection is 67.2%, so the
  generation as a whole is **1.2pp below** the data it replaced and vakthros is the
  reason. Vakthros was 40% of the gen5 training set, so this compounds with
  everything else measured there (§6 Phase 13). Whether it is course lighting, ring
  spacing, or a label-distribution gap is unmeasured.
- **V12.** *Is there any structural record of a flight's outcome?* Today there is none:
  V9 closed off telemetry, and the review template's structured fields are dead. Every
  ranking this project makes therefore rests on free-text notes plus command-stream
  metrics that survive compaction (`yawrev/s`, `|yaw|`, `commit`). The open question is
  whether the review fields are worth reviving as a discipline, or whether free text
  should be accepted as the only channel and the tooling simplified to match.
- **V13.** *Does a direction-balanced training set remove the turn bias?* (owner,
  2026-09-17) Every g6 DAgger model loses the ring and then turns one way by default,
  and the way flips between models: `g6_clean_dag_w30` right (68% of stable
  dropout events), `g6_clean_dag` and `g6_clean_dag_w50` left (41%, 26%). The idea:
  rebalance the chunks before training to 50/50 left/right and 50/50 up/down, by
  each chunk's net commanded yaw and pitch. Open design points:
  - Resampling to balance keeps real data but repeats it.
  - Mirroring (flip the frame, negate yaw and `uv.0`) would give real balance for
    left/right. It is not free here: the game UI is not symmetric and courses have
    handedness. Up/down cannot be mirrored at all.
  - The bias shows up on detection loss, so balancing the whole set may not reach it;
    balancing only the no-detection chunks is the narrower test.
- **V14.** *Where should the next DAgger round be collected?* (owner, 2026-09-17)
  Retrain `g6_clean_dag_w30`'s recipe with human takeover chunks from the holdout
  course's eval flights added, in two arms:
  - **per error cluster**: one model per spatial takeover cluster
    (`takeover_map` / `ring_eval` measure 3);
  - **all clusters at once**.

  Which cluster's data moves the live result most says where DAgger collection pays
  off, and all-at-once measures what real course-specific corrections are worth.
  Takeover chunks only, so the clean route itself is not taught.

  **It still exposes the holdout.** The added chunks are frames and terrain from
  `wild_preserve_stalom`, so those models are no longer scored on an unseen course.
  They need their own control (plain `w30` flown in the same session) and cannot sit
  in the same table as the unseen-course numbers. The eval flights have no detections
  yet, and they are pruned at pad 30.
- **V15.** *Does a second DAgger round beat reweighting the first?* (driver
  suggestion, 2026-09-17) Mix weight 0 → 30% was the largest live change of g6, but
  there are only 6,315 unique DAgger chunks; `g6_clean_dag_w50` repeats each ~9×, and
  more weight bought aggression at the cost of stability ("very unstable", and a
  "doesn't remember the course" flight on Uktulut). The iterative DAgger step:
  - fly `g6_clean_dag_w30`, record the owner's corrections of *its* mistakes, retrain;
  - prune the new runs at **pad 30, not 10**. At pad 10 the exact-state filter
    discarded 46% of DAgger chunks, mostly at span starts with too little history
    behind them.
- **V16.** *How much of the failure is detection?* (driver suggestion, 2026-09-17)
  Over 123 holdout takeover onsets: 54% start with the ring behind and never
  approached, 19% with the ring ahead but undetected, 11% as close misses. About half
  of the "behind" onsets had the ring unseen on approach. Detection is implicated in
  at most ~45%; the rest are control and recovery.
  - The detector was trained on 2,271 hybrid-stage labels, none from atlas courses.
  - `current` presence is 72.4% on clean-optimal frames but 40.7% on DAgger frames,
    the off-route states recovery happens in.

  Measure before labelling:
  1. label ~300 off-route frames from DAgger and eval runs as a test set, to separate
     detector misses from rings that are not in view;
  2. retrain YOLO on 50/75/100% of the existing labels — a flat curve says more random
     labels will not help.

  Predicted, low confidence: targeted off-route labels raise recovery-state presence
  ~41 → ~55% and cut onsets 10–20%. Random extra labels do little. Any detector change
  shifts the policy's inputs, so every policy must be retrained. More clean-optimal
  data is predicted negligible: halving it (the mode models) cost rmse 0.726 → 0.738
  and was near-tied live.
- **V17.** *Does a held last-seen screen position fix the recovery direction?* (driver
  suggestion) Models turn toward the true ring on only 56–69% of detection losses, and
  the default direction flips between models (`w30` right; `clean_dag`, `w50` left).
  v2 deliberately dropped held positions (`features_v2` "age" rationale), but recovery
  is exactly the stale-target case. One new column (e.g. last detected `uv` held after
  loss), A/B on `w30`'s recipe. Pairs with V13.
- **V18.** *Does temporal context help recovery?* (driver suggestion) The policy sees
  one tick of features (`history 1`) and predicts 8 ticks (~0.18 s), while a recovery
  takes seconds. Cheapest test: `--history 4`, which the trainer already supports; a
  small recurrent layer is the larger step. Separately, fine-tuning the last ResNet
  block matters most in recovery, where the gate opens the image branch and frozen
  ImageNet features see sky, walls and terrain. It risks overfitting the few DAgger
  frames.
- **V19.** *Is pitch trustworthy enough to train altitude behaviour?* Yaw's
  counts-per-degree was confirmed against telemetry (V7); pitch's constant and sign
  never were. From 30% DAgger share up, holdout pitch error is worse than predicting
  zero (`w30` 0.669, `w50` 0.707 vs 0.649). The owner reports altitude alignment
  failures (Vakthros eval16). Verify pitch before any altitude or smoothness work
  that leans on it.

- **V20.** *Do the eval flights' own takeovers pay, on courses that are not the
  holdout?* Every eval flight recorded the operator rescuing a policy, and
  `require_source="human"` already keeps only those ticks. The Emberflow,
  Vakthros and Uktulut eval flights are on TRAINING courses, so using them costs
  no holdout exposure and no new recording — they are simply DAgger data nobody
  has trained on. (The wildStalom eval flights are the holdout course and belong
  to V14, not here.) Needs: eval flights carry no plan row by design, so the
  trainer's selection has to reach them the way `gen5_common.select_rows` now
  does, by synthesising the section from the name.
- **V21.** *Does a smoothness penalty buy back the weaving?* Yaw reversals rise
  with DAgger weight (0.65–0.75/s at 0% to 1.05–1.43/s at 30%), and the owner's
  reviews name instability as `w50`'s main fault. The chunk target is a sequence,
  so a penalty on its second difference is a loss change, not a data change.
  Cheap to try, and it directly targets the one complaint that grew with the
  recovery behaviour.
- **V22.** *Which executor settings actually shape the flight?* The temporal
  ensemble (decay 0.3, max 8 plans), `plan_tick_s`, and the sliding gate's alpha
  0.1 / tau 0.30 were never swept against a trained policy. They change live
  behaviour without retraining anything, so a sweep is flights, not GPU hours —
  the cheapest experiment on this list and the one most likely to be confounding
  the model comparisons.
- **V23.** *Is 30% the right DAgger weight, or is the peak between 30 and 50?*
  0 → 9.7% → 30% improved the live result and 50% overshot (aggressive, unstable,
  "doesn't remember the course"). 40% is one training run on existing data. Worth
  it only after V15 doubles the unique DAgger chunks; at 6,315 unique chunks the
  difference between 30% and 40% is mostly how many times each is repeated.

### What is trainable today, with no new recording or labelling

V13 (direction balance), V17 (last-seen screen position), V18 (history /
recurrence / unfreezing), V20 (eval takeovers on training courses), V21
(smoothness penalty), V23 (mix ratio) need only the data on disk. V22 needs
flights but no training. V14 needs the holdout eval flights' detections, which
now exist, and buys holdout exposure — it must carry its own control.

V15 (a second DAgger round) and V16's label work need new recording or
labelling and are therefore not in this round.

---

## 8. Conventions

- Python ≥ 3.11, type hints everywhere, `frozen=True` dataclasses for all schema types.
- All timestamps `time.perf_counter()`, monotonic, seconds as float.
- Screen coordinates normalized to [-1, 1] with origin at screen center.
- Images are RGB uint8 (HxWx3) everywhere; BGR exists only inside OpenCV call
  boundaries. Capture backends convert at the source.
- Angles in degrees throughout. The WoW API returns radians — convert once, in the
  addon (facing), so everything downstream of the strip is already degrees.
- Never mutate a schema object — construct a new one.
- Every module that can fail in the loop must degrade, not raise: a failed telemetry
  decode yields `telem=None`, not an exception — and the tick that carries it is
  marked `seq = -1`, which is a sentinel and never a join key (§4).
- Stages partition every artifact (`data/{labels,models,policy_cache}/<stage>/`) and
  there is deliberately **no cross-stage fallback**: if a stage has no head trained,
  the path simply does not exist. A silent fallback is how "which labels was this
  trained on" became unanswerable once already.
- A rule or threshold is derived from data and its derivation is recorded, or it is
  flagged in the source as a judgement. A magic number that is neither is a bug.
