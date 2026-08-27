# MountNav — vision-based navigation for mounted flight

Master's thesis project. Vision-based AI navigation in a dynamic 3D environment,
evaluated on World of Warcraft skyriding.

This document is the source of truth for scope, architecture, and the current build
phase. Everything past Phase 3 is deliberately sketched, not specified — do not build
ahead of it.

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

**D4 — Explicit safety/recovery state machine below the policy.**
States: `VISIBLE`, `LOST` (rotate toward last known bearing), `STALLED` (no progress
for N seconds → abort), `DISMOUNTED`, `ABORT`. Without this, failure runs produce
garbage logs.

**D5 — Actuator is an interface from day one.**
`NullActuator` / `LoggingActuator` / `WindowsActuator`. The loop must not know which is
installed. This is what lets the entire system be developed and evaluated in replay
mode before a single keystroke is ever sent.

**D6 — Telemetry is ground truth, obtained via the sanctioned addon API and embedded
in the captured frame.** Not memory reading. Not a side channel. See §3.

**D7 — Everything is logged, every tick.** Ablations then cost a replay, not a
re-record.

**D8 — One narrow, logged exception to D5's "no keystroke until Phase 7": a synthetic-
input calibration probe (`scripts/calibrate_input.py`), added 2026-08.** `dyaw`/`dpitch`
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

### 2.2 Repo layout

```
mountnav/
├── PROJECT.md                  # this file
├── addon/
│   └── MountNavTelemetry/      # Lua addon: stripped UI + pixel telemetry strip
│       ├── MountNavTelemetry.toc
│       ├── strip.lua           # encoder + block rendering
│       └── fields.lua          # field table (single source of truth for layout)
├── src/mountnav/
│   ├── schemas.py              # frozen dataclasses — see §4
│   ├── fields.py               # generated from addon/fields.lua; DO NOT hand-edit
│   ├── capture/                # mss grab, crop, timing
│   ├── telemetry/             # strip decoder, calibration
│   ├── perception/
│   │   ├── baseline_cv.py      # HSV ring detector (Stage 0, deprioritized 2026-08-07)
│   │   └── dino_head.py        # frozen DINOv2 + nearest-centroid ring detector
│   ├── tracking/               # NavTarget construction, extrapolation, state machine
│   ├── planning/
│   │   ├── pursuit.py          # deterministic steering
│   │   └── energy.py           # learned policy (later)
│   ├── actuation/              # base.py, null.py, logging.py, windows.py (last)
│   ├── loop/                   # tick contract, threading, live + replay drivers
│   ├── recorder/               # episode writer
│   ├── replay/                 # episode reader, offline scoring
│   └── viewer/                 # scrubber + overlays (2026-08-16: label_frames.py/
│                                # view_episode.py's merge target, see docs/devlog.md)
├── scripts/                    # record.py, replay.py, view_episode.py, label_frames.py
│   └── diagnostics/            # calibrate.py, calibrate_input.py, capture_probe.py,
│                                # live_hud.py — Phase 0 tools, kept for re-diagnosing
│                                # capture/decode/input if they ever break, not routine use
├── data/episodes/              # gitignored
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

**Field table** — defined once in `addon/fields.lua`, and `src/mountnav/fields.py` is
generated from it. Never let the two drift by hand.

| Field | Bits | Encoding |
|---|---|---|
| seq | 16 | frame counter, wraps |
| x, y | 24 each | fixed point, 0.01 yd, biased to unsigned |
| facing | 16 | 0..360° mapped to 0..65535 |
| glide_speed | 12 | 0..150, 0.05 resolution |
| ground_speed | 12 | same encoding as glide_speed |
| charges | 8 | 4 bits integer + 4 bits recharge fraction |
| flags | 8 | isGliding, canGlide, isFlying, isFalling, inRace, spare×3 |
| race_time | 16 | 0..655 s, 0.01 s |
| ring_index | 8 | |

Exactly 144 bits = 12 payload blocks. Total strip = 1 + 16 + 12 + 1 = 30 blocks = 240×8 px.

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

**Episode on disk** = frames (video file or shard directory) + one Parquet/JSONL row per
`Tick`. Human demonstrations and agent runs use the *identical* format; `Action.source`
is the only difference. This is what makes replay-mode scoring possible.

---

## 5. Loop design

### 5.1 Threads

**Capture/control thread — fixed 60 Hz, never blocks:**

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

### 5.2 Live vs replay drivers

The loop body is identical in both. The only difference is the frame source and the
actuator:

| | Frame source | Actuator | Clock |
|---|---|---|---|
| Live | `mss` capture | `Windows` (later) | wall clock, 60 Hz |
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

Only Phases 0–3 are in scope right now. Do not build ahead.

### Phase 0 — Addon and decoder round-trip

Deliverables: `addon/MountNavTelemetry/`, `src/mountnav/telemetry/`,
`src/mountnav/capture/`, `scripts/calibrate.py`.

- [x] Field table in `fields.lua`; codegen to `fields.py`.
- [x] Addon renders MAGIC + calibration ramp + payload + checksum, updating per frame.
- [x] Stripped UI profile saved.
- [x] Capture of the region at a stable rate (`portal_grab.py`, not `mss` — see §7 V5);
      measured and logged actual grab timing.
- [x] Decoder: locate MAGIC, build calibration LUT, unpack payload, verify checksum.
- [x] `scripts/calibrate.py` — dumps observed vs nominal ramp levels, warns on collisions.

**Exit criteria — met 2026-08.** 60 s standing + 60 s flight, 0/3148 and 0/3161 checksum
failures, decoded position/facing/speed matched the debug HUD (`scripts/live_hud.py`).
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
is expected under D2, not a drop). **`run1`/`run3`/`run4` all predate at least one schema
amendment above and no longer load via `read_episode`** (missing keys) — they were
Phase-1 smoke-test recordings, not real training data, so each amendment's cost was
accepted deliberately rather than chased as a regression; re-record once real data
collection starts and the schema has stopped moving.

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
`scripts/view.py`.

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
      The literal two-thread/size-1-slot loop is deferred to the live driver (Phase 7).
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

**Exit criteria — not yet met, but closer.** `scripts/replay.py` exists, was verified
end-to-end against a synthetic episode, and now also scores itself against the human
run it replayed (steering agreement + ability timing) plus optionally ring-center
error and a latency sweep. What's still missing is entirely data, not code: (1) a
real, schema-current recorded human run to replay against — `run1`/`run3`/`run4` are
all stale (§6 Phase 1) — and (2) real HSV calibration + manual labels, both waiting
on the 5-run recording + labeling pass above. No keystroke has been sent, and none of
this requires one.

### Later (sketch only — do not build yet)

Phase 4: dataset collection at scale + auto-labeling from the CV detector. **Reconsidered
2026-08-07:** the CV detector (`baseline_cv.py`) hit a real ceiling in practice — color
alone isn't unique to the ring in a full 3D scene, and geometric plausibility checks
(area/aspect/circularity) can't fully rule out collisions either. Auto-labeling a large
corpus from an unreliable detector would poison the training set, so Phase 4 as
originally scoped is likely skippable — go from manually-labeled data (`scripts/
label_frames.py`) straight into a compressed Phase 5 instead. This isn't a wasted
detour: it's the exact outcome D1 already predicted (frozen backbone + trained head over
hand-engineered CV), now with real evidence behind it. Classical CV isn't fully closed
off either — worth reconsidering *after* a trained head exists, e.g. using it to help
auto-label at scale once there's something more reliable to bootstrap from.
Phase 5: frozen DINOv2 + ring head; validate on a **held-out course**, not a held-out
frame split (frames within a run are near-duplicates and will inflate metrics badly).
**Domain-gap sanity check done 2026-08-07** (`scripts/dinov2_sanity_check.py`,
`facebook/dinov2-small`, frozen, CPU): leave-one-out 1-NN classification of ring vs.
background crops (20 gold-labeled positives, matched random negatives) hit 90-95%
accuracy across 4 seeds (chance ~50%), with a consistent within-class vs. cross-class
cosine similarity gap (~0.12-0.16). Frozen DINOv2 produces genuinely informative
features on WoW's stylized rendering — the domain-gap risk flagged earlier is not a
blocker. n=40 is small; this is a sanity check, not a validated result, but it clears
the "is this worth building a training pipeline around at all" bar.

**First real detector built 2026-08-08** (`src/mountnav/perception/dino_head.py`,
`DinoRingDetector`): nearest-centroid over DINOv2's native patch grid (one forward
pass/frame, no sliding window, no training loop — centroids are just the mean of
positive/negative patch embeddings from the gold labels, fit via `scripts/
fit_dino_centroids.py`). Processor's default center-crop would badly clip a
~1.79-aspect frame (checked before using it) — `do_center_crop=False` with an
explicit non-square grid target avoids that at no measured extra cost. **First
result** (`run5`, 35 gold labels, `--detector-stride 15`): median 92px position
error, 0 missed detections — well ahead of classical CV's best attempt (666px mean).
Confirmed on `run1` too (dense pass, 32 labels): median 83px. New
`src/mountnav/perception/base.py` `Detector` Protocol (now genuinely justified — two
real implementations share it).

**GPU + real size/position estimation, 2026-08-08.** This machine has an RTX 3070 —
measured ~10ms/frame on GPU vs ~900-1100ms/frame on CPU (~90-100x), not assumed;
`torch` reinstalled with CUDA support, `DinoRingDetector`/`fit_dino_centroids.py`
auto-select it. Two real bugs found and fixed from live user testing: (1) size used
the flood-filled region's *patch count* as an area proxy instead of its *bounding-box
extent* — a thin rim loop has small area but spans the full ring diameter, so this
was undercounting regardless of threshold; (2) position used the single
best-scoring patch (sits wherever on the rim scored highest) instead of the region's
*centroid*. Both fixed; `region_threshold` (separate, usually stricter than the
visibility threshold) added and swept against 32 real labels on `run1` — clean
minimum at 0.2. **Confirmed end-to-end: mean 54.6px / median 37.1px position error,
mean |size error| 40.5px** (down from 85.4px/70.3px/129.3px at the untuned
threshold). One episode, real result, not yet a validated cross-course benchmark.

**Ground-truth contamination found and fixed, 2026-08-16.** `scripts/label_frames.py`
boxes whichever ring is on screen, one per frame — gold (current checkpoint) or blue
(next) is only knowable after the fact via `hsv_estimate`. `ring_center_error` was
scoring the gold-only detector against *all* labels regardless of color: 70 of 98
real labels turned out to be blue, so the 2026-08-08 numbers above were partly scored
against the wrong ring. Fixed via `gold_only_labels()` (`dino_head.py`), applied at
every call site that scores or overlays ground truth. **Clean gold-only re-sweep
(3 episodes, 20 gold labels) is worse than the contaminated number implied:** mean
60.1px / median 46.2px position error at the old defaults, not 54.6/37.1. Re-tuned
`region_threshold` (0.2 → **0.25**) against clean data — meaningfully tighter size
error (32.5px mean |error| vs. 56.2px) at no recall cost. New reusable asset:
`scripts/sweep_dino_thresholds.py` (caches DINOv2 forward passes once, sweeps the
pure scoring logic cheaply — same method as the original region_threshold sweep,
now covering `score_threshold` too and every episode with labels, not just run1).

**False positives quantified for the first time, 2026-08-16.** `ring_center_error`
silently discarded the "no ring visible" labels it was given — 8 real ones existed
and were never used. Added false-positive counting on them (`n_false_positives`,
`false_positive_rate`). Result: **`score_threshold=0.0` fires on 8/8 no-ring
frames.** Raising it barely moves the needle (still 7/8 at 0.25) until 0.30, which
costs 10 of 20 real detections — nearest-centroid's decision boundary isn't sharp
enough for a scalar threshold to fix this alone. Tried feeding the 70 blue-ring
labels in as hard negatives (`fit_dino_centroids.py --include-blue-as-negative`,
free — no new data collection): inconclusive, same recall/false-positive tradeoff
within the noise of n=8 negative labels. Set `DEFAULT_SCORE_THRESHOLD = 0.15` as a
free partial mitigation (zero recall cost, fp_rate 1.00 → 0.88) pending real negative
data. **Likely real fix: more "no ring visible" labels, and/or a trained head with
an actual margin** — nearest-centroid was always a stopgap (see Phase 4/5 note
above); this is the concrete evidence it's hit its ceiling on precision, not just
localization accuracy.

**Re-tuned with real data, 2026-08-18.** User labeled 400 more frames via the merged
labeler: 98 → 493 labels, no-ring 8 → 56 (across 16 episodes, not 1-2), gold 20 → 45,
across 17 episodes. Re-swept — a real precision/recall curve, not noise: `fp_rate`
1.00/0.88/0.54/0.29/0.11 at `score_threshold` 0.0/0.15/0.20/0.25/0.30, missing 0/1/6/
13/21 of 45 gold detections. **Set `DEFAULT_SCORE_THRESHOLD = 0.20`** — a real cut
(~1.00 → 0.54 fp_rate) for a cheap recall cost (13%), not just the free pick the
earlier n=8 data could support. Blue-as-hard-negative re-tried with the now-392-large
blue set: genuinely conclusive this time, and mixed — a small real win at high recall,
worse than plain at low recall (the curves cross, neither dominates); not adopted as
the shipped default. The structural ceiling is unchanged (even 0.30 only reaches
fp_rate 0.11 by giving up half of all detections), but with 353 positive / 25k+
negative patch embeddings now available, a real trained head is substantially
better-supported by data than at n=20 — the natural next step, not another sweep.

**Trained head built, 2026-08-18** — `mountnav.perception.trained_head` (`LinearHead`,
plain PyTorch logistic regression over frozen DINOv2 patch embeddings), `scripts/
train_dino_head.py`. `dino_head.score_patches` refactored into `localize_from_scores`
(shared flood-fill/region-growth logic) + a thin centroid-diff wrapper, so
`TrainedHeadDetector` reuses the exact same localization as `DinoRingDetector` -
different score source only. Held out 4 episodes never used in training (PROJECT.md's
own methodology: a course, not a frame split). **Real result on those held-out
episodes: at ~80% recall, fp_rate 0.30 with median position error 19.6-23.2px** -
genuinely better than nearest-centroid's ~0.13-0.4/36-47px at comparable recall, on
both axes at once, not a tradeoff. Size error is the one metric that got worse
(45.7px vs. ~27-42px) - the classifier was trained for patch-level separation, not
explicitly for a spatially-smooth score field the flood-fill extends cleanly through.
`DEFAULT_SCORE_THRESHOLD=0.98`/`DEFAULT_REGION_THRESHOLD=0.95` set favoring precision
(missed detections degrade gracefully via D4's extrapolation; false positives don't).
Wired into `scripts/replay.py --dino-head` and the merged viewer's live detector
panel (third kind, "trained") - confirmed end-to-end on a real holdout episode via
both, including live playback detection. n=10/20 holdout labels is still thin - a
real result, not a fully validated benchmark; more labels (especially gold, still
concentrated in just 2 episodes) is the natural way to firm this up further.

**Size error fixed, 2026-08-21** — diagnosed (not assumed) why size error was worse
than nearest-centroid's: the sigmoid score field is saturated (median 0.995 on real
rim patches, but 25% of rim patches score under 0.92), so `region_threshold` alone
can't both keep the position centroid stable (wants loose) and exclude background
bleed from the size extent (wants strict). Added a separate `size_threshold`
(`localize_from_scores`, optional, `None` for `DinoRingDetector` which never needed
it) restricting only which of the grown region's patches count toward the bounding-
box extent, position unaffected. `DEFAULT_SIZE_THRESHOLD=0.995` cut size error
45.7px -> 28.7-31.5px (stable across a wide range, not a fluke), position/fp_rate
unchanged — now *better* than `DinoRingDetector`'s size accuracy, not worse.
Tried `MlpHead` (hidden=8/32) against the same holdout - a real negative result,
consistently worse on position at matched recall/fp_rate (39.6-43.7px vs
`LinearHead`'s 29.5px); not adopted, `LinearHead` isn't underfitting yet at this
label count.

**Retrained on 873 labels, 2026-08-21** — user labeled 370 more frames across every
episode but `run_control`: gold 45→82, no-ring 56→102, and gold coverage spread from
2 dominant episodes to 14. Same `HOLDOUT_EPISODES`, now backed by 19 gold/28 no-ring
(was 10/20) — a real, more trustworthy holdout, not just more data. Re-swept
`score_threshold` on the retrained head: the larger holdout surfaced real cases the
old n=10 sample missed (fp_rate at the old 0.98 default improved to 0.21, but recall
dropped to ~58%) — not a regression, a more honest measurement. **Set
`DEFAULT_SCORE_THRESHOLD=0.96`** (fp_rate 0.32, ~74% recall, mean/median position
27.5/22.1px, size 21.0px — size accuracy improved further with more training data).
`DinoRingDetector`'s centroids refit on the same 873 labels for a current comparison
(not retuned, not the active detector) — its structural ceiling confirmed worse than
previously measured (fp_rate 0.69 at its own default with the bigger, more
representative no-ring set). 107/107 tests still pass.

**YOLO comparison started, at supervisor's direction, 2026-08-21** — not a
continuation of the DINO tuning above, a parallel detector tried against the same
labels for an honest comparison. `scripts/prepare_yolo_dataset.py` builds an
Ultralytics-format dataset from `ring_bboxes.json` (single class, same
`HOLDOUT_EPISODES` split as the DINO head); `scripts/train_yolo.py` fine-tunes
`yolov8n.pt` and holdout-evaluates with the same metric definitions as
`train_dino_head.py`'s table. First run (100 epochs): at matched recall (~74%,
conf_threshold=0.25), fp_rate 0.08 (vs. DINO's 0.32), median position 6.2px (vs.
22.1px), size error 4.4px (vs. 21.0px), inference 4.4ms/frame (vs. ~10ms). One real
caveat: YOLO's *mean* position error (70.1px) is far above its median (6.2px) —
DINO's mean/median sit close together — meaning a handful of holdout frames get a
badly-wrong detection while most are very tight; not yet investigated. Wired into
`label_view.py`'s detector panel as a fourth kind (`YoloRingDetector`,
`src/mountnav/perception/yolo_head.py`, same `Detector` protocol/conventions as the
DINO detectors). Not yet tested live, not yet swept further (epochs, base model
size). `ultralytics` added as a dependency.

**Found and fixed a critical bug: the gold/blue ring-color split was never real,
2026-08-21.** Redoing the comparison on a larger label set surfaced it - rebuilding
the YOLO dataset only produced 368 of 1580 labels, and the user caught it
immediately. Visual inspection of real crops from both hue clusters showed the same
gold-rimmed ring in every case: `sample_rim_hsv()`'s "most saturated pixel" rim-color
sampling was picking up each ring's bright interior glow effect instead of its rim on
most frames, since the glow is often more saturated than the translucent gold rim -
not a real second ring color. `GOLD_HUE_MAX`/`gold_only_labels()` and every call site
that filtered on it (DINO training, both YOLO scripts, `fit_dino_centroids.py`,
`replay.py`, `view_episode.py`, the timeline viewer's GT overlay) removed - every
bbox label is now treated as positive. Usable labels went from ~175 to ~1580.

**Retrained all 4 detector variants on the corrected full dataset (1226 train / 354
val images):** YOLO nano/small (`runs/detect/yolo_ring/{nano,small}_full/`) and DINO
Linear/MLP (`data/models/dino_{linear,mlp}_full.pt`) - MLP re-tried since the earlier
negative result was measured at only ~350 positive patches, now 12,833. Holdout
(310 gold/44 no-ring): **YOLO still wins decisively** (~10x tighter position/size
error than DINO at comparable-or-better recall/fp_rate), and **MLP now beats Linear**
for DINO, reversing the earlier verdict. DINO's full-dataset recall is still below
its old flawed-subset number despite better fp_rate - the previously-excluded frames
are genuinely harder cases, not just more of the same. All 5 trained checkpoints
(including the pre-fix reference) consolidated into `data/models/`; `scripts/
live_control.py` reworked to select detector kind + weights via `--detector`/
`--weights` (same `build_detector()` the viewer uses), so any of them can be tried
live without editing code. See `docs/devlog.md` for full numbers.
Phase 6: traversability head.
Phase 7: live actuator — steering only, brought forward early to 2026-08-21 at the
user's request ("i consider the ring detector plausible, i would like to test it out
in real game"). `mountnav.actuation.uinput_actuator.UInputActuator` — **not**
`SendInput`/ctypes as originally planned here: this machine runs WoW under Wine/
Proton (D8), not a native Windows client, so the real actuator uses the same
`evdev`/`uinput` mechanism `scripts/diagnostics/calibrate_input.py` already validated,
converting `dyaw`/`dpitch` to relative `REL_X`/`REL_Y` counts via V7's measured
0.1253°/count constant. Injects motion only, never a button — the user holds RMB and
manages speed/abilities themselves, so steering is fully the model's. Toggled by a
hotkey (default F3, `mountnav.actuation.live_input.LiveInputMonitor`), starts
disarmed. `scripts/live_control.py` runs the loop synchronously (not D2's async
design — the trained head's ~10ms/frame GPU cost doesn't need it yet). Pitch's sign
is a documented, unverified assumption (`--pitch-sign`) — yaw's was confirmed against
telemetry in V7, pitch never was (no ground truth exists). Not yet run against the
live game; not committed as of this writing. Ability control, speed, and a real abort
key are still open — this first pass is steering only, per the scope actually asked
for.
Phase 8: DAgger-style recovery data + behavioral-cloned energy policy.
Phase 9: robustness sweeps, ablations, A→B mode, ground-mount transfer.

---

## 7. Open questions to resolve empirically

- **V1.** Does `GetPlayerFacing()` return non-nil during an active race? Races are
  believed to be open-world, but confirm before depending on facing.
- **V2.** Does `UnitPosition` return valid coordinates in the target race zone?
  *Answered 2026-08:* x/y valid in the open world (z lost — see §3.1).
- **V3.** Which exact charge/cooldown query is correct for Skyward Ascent and Surge
  Forward in the current patch? *Mostly answered 2026-08:*
  `C_Spell.GetSpellCharges(372608)` works on 12.0.7, vigor reported as charges
  (observed 5/6); recharge-fraction behavior still to verify in flight.
- **V4.** Does the client apply color grading or post-processing to UI textures at the
  chosen graphics settings? Determines whether 4 bits/channel is enough. Run
  `calibrate.py` at low and ultra settings.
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
  Sustained-rate numbers pending a run against the live game.
- **V6.** Does hiding the default UI affect any of the above queries?
- **V7.** What is the counts-per-degree mapping for `Action.dyaw`/`dpitch` at the
  in-game mouse sensitivity setting used for recording? Currently stored as raw
  `evdev` `REL_X`/`REL_Y` counts (`src/mountnav/recorder/input_capture.py`), not
  calibrated degrees. `scripts/calibrate_input.py` (D8, added 2026-08) measures yaw
  directly against `facing` telemetry ground truth; pitch has no telemetry equivalent
  (`GetUnitPitch` was removed in 7.1 — see §3.1) so the tool can inject a known
  `REL_Y` count but can't confirm the resulting angle itself — needs a manual/visual
  check. Not blocking Phase 1 (raw counts round-trip fine); needed before `dyaw`/
  `dpitch` are used as literal degrees/s anywhere downstream. **Yaw done 2026-08:**
  `+1000` counts → `+125.35°` at the default ~125Hz/20-counts-per-report injection
  rate, and `+125.35°` again spread over ~8s (5 counts/report @ 40ms) — same result
  at two very different delivery speeds, so **0.1253°/count (7.98 counts/degree) is
  a confirmed, rate-independent constant**, not an artifact of injection speed (no
  meaningful WoW mouse acceleration in effect at this sensitivity setting). **V7
  closed 2026-08 — pitch deliberately not separately measured** (user's call): the
  policy only needs consistent relative deltas, not physically exact angles, and
  yaw/pitch mouse sensitivity feel the same in practice, so `dpitch` uses the same
  0.1253°/count constant as `dyaw` rather than chasing pitch-specific ground truth
  that doesn't exist (`GetUnitPitch` unavailable). Revisit only if replay scoring
  later shows this approximation doesn't hold.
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
- **V9.** Race timer / checkpoint (`in_race`, `race_starting`, `race_time`)
  source — *done 2026-08. Checkpoint progress is not obtainable; see below.*
  Initial research (inspecting `Percursus` / `SkyridingRaceTracker`'s Lua source) assumed
  a per-race spell aura, curated per event like those addons' own quest-ID tables.
  **Corrected empirically:** the user found the real IDs in-game and they're universal
  across every race, not per-event — `C_UnitAuras.GetPlayerAuraBySpellID(375810)` =
  countdown ("starting"), `...GetPlayerAuraBySpellID(369968)` = race live ("ongoing"). No
  per-race curation needed after all; those addons' curated tables are apparently for
  other things (map ID, personal-best currency, widget-set ID for their own HUD), not
  core race-active detection. Implemented in `strip.lua`: `ReadRaceState()` →
  `Telemetry.in_race`/`race_starting` (existing spare flag bits, §4 — no strip layout
  change); `ReadRaceTime()` → `Telemetry.race_time`, `GetTime()` latched at `in_race`'s
  rising edge and reset to 0 when it goes false (same technique those addons use, V8).
  - **`ring_index` / checkpoint progress — not available, closed 2026-08-25.** No addon
    API exposes which checkpoint the player is on, and the `C_UIWidgetManager`
    fill-up-frames lead did not pan out. The `ring_index` field remains in the strip
    layout (always 0) only because removing it would change the wire format and
    invalidate every recorded episode. **Gate counts come from the human's `review.txt`**
    — `docs/RACE_CARD.md` asks for the race's gate count precisely because the
    denominator cannot be recovered from telemetry.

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
  decode yields `telem=None`, not an exception.
