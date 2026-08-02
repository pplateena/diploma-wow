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
split *is* the "hybrid planner" contribution.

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
│   │   ├── baseline_cv.py      # HSV ring detector (Stage 0)
│   │   └── vit.py              # later
│   ├── tracking/               # NavTarget construction, extrapolation, state machine
│   ├── planning/
│   │   ├── pursuit.py          # deterministic steering
│   │   └── energy.py           # learned policy (later)
│   ├── actuation/              # base.py, null.py, logging.py, windows.py (last)
│   ├── loop/                   # tick contract, threading, live + replay drivers
│   ├── recorder/               # episode writer
│   ├── replay/                 # episode reader, offline scoring
│   └── viewer/                 # scrubber + overlays + strip charts
├── scripts/                    # record.py, replay.py, view.py, calibrate.py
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
and the training code all depend on them. Changing them later invalidates collected
data.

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
    race_time: float
    ring_index: int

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

- [ ] Freeze the schemas in §4 exactly.
- [ ] Episode writer: frames + per-tick table + a run manifest (course, resolution, FOV,
      mount, addon version, git SHA).
- [ ] Human input capture (raw keyboard/mouse deltas) written as `Action(source="human")`.
- [ ] Frame-drop accounting: gaps in `seq` recorded explicitly, not silently interpolated.

**Exit criteria.** A 90 s race recorded at ≥ 30 fps sustained, with < 1% dropped ticks,
loadable back into memory with identical values. Two runs recorded and stored.

### Phase 2 — Replay harness and viewer

Deliverables: `src/mountnav/replay/`, `src/mountnav/viewer/`, `scripts/replay.py`,
`scripts/view.py`.

- [ ] Episode reader producing `Frame` objects to the same interface as live capture.
- [ ] Scrubbing viewer with the overlays and strip charts from §5.4.
- [ ] Export of any frame + overlay to PNG (for figures).

**Exit criteria.** Can scrub a recorded run end to end, inspect any tick, and export a
figure-quality frame.

### Phase 3 — Loop skeleton, Stage 0 perception, replay-only

Deliverables: `src/mountnav/loop/`, `tracking/`, `planning/pursuit.py`,
`perception/baseline_cv.py`, `actuation/{base,null,logging}.py`.

- [ ] Actuator interface + Null and Logging implementations. **No Windows actuator yet.**
- [ ] Two-thread loop with size-1 slots and the tick contract from §5.1.
- [ ] HSV ring detector with a geometric plausibility check (aspect ratio, area vs
      expected range).
- [ ] Tracker: `NavTarget` construction, screen-space velocity, extrapolation, state
      machine.
- [ ] Pure pursuit controller with exposed, tunable gains.
- [ ] Offline scoring from §5.3.

**Exit criteria.** Running `scripts/replay.py` over a recorded human run produces a
`dyaw`/`dpitch` stream scored against the human's, with the steering-error-vs-simulated-
latency curve plotted. No keystroke has ever been sent.

### Later (sketch only — do not build yet)

Phase 4: dataset collection at scale + auto-labeling from the CV detector.
Phase 5: frozen DINOv2 + ring head; validate on a **held-out course**, not a held-out
frame split (frames within a run are near-duplicates and will inflate metrics badly).
Phase 6: traversability head.
Phase 7: Windows actuator (`SendInput` via ctypes, `MOUSEEVENTF_MOVE` relative deltas,
key control as hold-durations — **not** `pyautogui`, whose absolute positioning is the
wrong primitive for mouselook and whose latency eats the budget). First live run on the
easiest course, with an abort key bound to something hittable without looking.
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
