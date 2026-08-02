# Dev log

Chronological record of issues hit, decisions made, and results achieved. Kept
separate from `PROJECT.md` on purpose: `PROJECT.md` describes the system as it
*is*; this file is the history of how it got there — backlog material for the
diploma's methodology/implementation chapters (dead ends and their reasons are
often as citable as the final design).

Format per entry: **Issue** (what broke / what was unknown) → **Decision /
fix** → **Result** (measured, where possible).

---

## Phase 0 — 2026-08-02

### Convention change: radians → degrees
- **Decision:** switched the whole project convention from radians to degrees
  (telemetry, schemas, `Action.dyaw`/`dpitch`) before any data existed to
  invalidate. Conversion happens once, in the addon, at the API boundary —
  everything downstream is already degrees.

### Addon skeleton and strip encoding
- **Decision:** built `addon/MountNavTelemetry/` from scratch (`fields.lua` as
  the single source of truth for the strip layout, `strip.lua` as
  encoder+HUD), rather than adapting the old reference addon directly — the
  old code mixed UI, input, and ad hoc pixel math with no layout table.
- **Result:** verified the encode/decode round-trip arithmetic in a plain
  Python simulation *before* touching the game — 180 bits packed into exactly
  45 nibbles / 15 blocks, all fields round-tripped within quantization error.

### Interface-version mismatch
- **Issue:** addon reported "incompatible version" on load.
- **Fix:** `.toc` guessed `## Interface: 110200`; actual client is 12.0.7
  build 68887 (interface `120007`), confirmed by reading other installed
  addons' `.toc` files and later by an in-game diagnostics dump.

### In-game log window
- **Issue:** no visibility into Lua errors without relying on client error
  display settings.
- **Fix:** added `log.lua` — `/mnavlog` window, per-tick `pcall` wrapping so
  errors are caught and shown once (not spammed at 60/s), plus a login
  diagnostics dump of raw API return values.

### Lost telemetry: altitude (z) and pitch
- **Issue:** `z` always decoded to 0; `pitch` always decoded to 0.
- **Investigation:** `/mnavlog` diagnostics showed `GetUnitPitch: MISSING
  from this client`. Web research (WoWInterface forums, the FlyPitch addon's
  own changelog — *"Blizzard broke it again and now there is no way to make
  this work again"*) confirmed `GetUnitPitch` was removed in **patch 7.1
  (2016)**, not something specific to this session. `UnitPosition`'s z
  component is a known long-standing API limitation (always 0 in the open
  world) with no sanctioned replacement.
- **Decision:** purge both fields entirely rather than keep dead placeholders
  — no addon API path exists for either, confirmed via research, not just
  local testing. `dyaw`/`dpitch` stay as *command* outputs (evaluated against
  human/screen-space steering agreement, not a telemetry ground truth).
- **Result:** strip payload shrank from 180 bits/15 blocks to 144 bits/12
  blocks (30 blocks total, 240×8 px).

### Secret Values (Midnight 12.0 anti-automation API)
- **Issue:** `strip.lua:141: attempt to perform arithmetic on local 'value'
  (a secret number value...)`, reproducible on combat entry only.
- **Investigation:** Patch 12.0 introduced "Secret Values" — opaque numeric
  types for certain live combat/movement APIs that reject arithmetic outright
  (`issecretvalue()` is the sanctioned way to detect them). Narrowed the
  candidate fields to the five that flow through `Quantize()` (`x`, `y`,
  `facing`, `glide_speed`, `ground_speed` — `charges`/`flags` bypass it).
  First fix attempt appeared not to work; root cause turned out to be a
  stale deploy — the AddOns folder was a plain `cp`, not a symlink to this
  repo, so the in-game addon was still running the pre-fix code. Confirmed
  via `diff` and fixed by replacing the copy with a symlink (see below).
  With the real fix live, `/mnavlog` identified the exact field: **`ground_speed`
  (`GetUnitSpeed("player")`) goes secret specifically in combat** — a
  movement value gated for the same anti-automation reason `GetUnitPitch`
  was removed outright in 7.1, but here only *conditionally* (combat-gated,
  not removed).
- **Fix:** `Desecret(name, value, fallback)` helper in `strip.lua` — checks
  `issecretvalue()` before any arithmetic touches a value, degrades to the
  last known-good reading instead of crashing the tick (matches PROJECT.md
  §8's "degrade, don't raise"), and logs the first occurrence per field so
  future secret-gated fields are diagnosed, not guessed. Applied to all five
  `Quantize()`-bound fields defensively, even though only `ground_speed` was
  confirmed to trip it.
- **Result:** confirmed no longer crashing; `ground_speed` freezes at its
  last real reading for the duration of combat, then resumes. **Caveat for
  later phases:** any tick recorded mid-combat has a stale `ground_speed` —
  irrelevant for skyriding races (not instanced combat), but worth remembering
  if ground-mount data (stretch goal, §1) is ever collected near mobs.
- **Deploy lesson:** the AddOns folder is now a symlink into
  `addon/MountNavTelemetry/`, not a copy — no more silent stale-fix bugs.

### Python decoder + codegen
- **Decision:** `scripts/gen_fields.py` generates `src/mountnav/fields.py`
  from `fields.lua` (regex-parsed, arithmetic-only `eval` for scale/offset
  expressions) so the two never drift by hand.
- **Result:** `src/mountnav/telemetry/decoder.py` (MAGIC locate, calibration
  LUT, checksum verify) passes 6/6 tests including gamma-distortion
  robustness (0.8×/1.25× gamma still decodes correctly via the calibration
  ramp) and checksum rejection of a corrupted payload block.

### Capture layer: reviewed and replaced the reference `capture.py`
- **Issue:** the old reference implementation created a fresh `mss` context
  per call (dominates cost at 60 Hz), injected keypresses from inside the
  capture function (violates the read-only capture / actuator-boundary
  split), used hardcoded per-mode pixel regions, and synchronized via
  `sleep()` — exactly what the telemetry strip exists to eliminate.
- **Decision:** `Grabber` protocol (`capture/base.py`) + `MssGrabber`, one
  persistent `mss` context, no side effects, interface-first (PROJECT.md D5).

### mss/X11 capture returns black frames on GNOME Wayland
- **Issue:** `capture_probe.py` reported 133 fps but every frame uniform.
  Sent the user an actual `cv2`-encoded video to confirm visually rather than
  trust a heuristic — genuinely black, not a detection bug.
- **Investigation:** GNOME Wayland deliberately blocks the legacy X11
  screenshot path `mss` relies on.
- **Dead end:** proposed switching to a "GNOME on Xorg" session as the fix.
  Discovered **GNOME 49 (this Fedora release) removed the Xorg session
  entirely upstream** — no X11 fallback exists on this machine at all, not a
  missing-package issue. Ruled out.

### PipeWire/portal capture backend
- **Decision:** built `src/mountnav/capture/portal_grab.py` —
  `PortalGrabber` using `libportal`'s `Xdp` GObject bindings to negotiate an
  xdg-desktop-portal ScreenCast session, feeding a GStreamer pipeline
  (`pipewiresrc → videoconvert → RGB → appsink`, `max-buffers=1 drop=true
  sync=false` — latest-frame-wins, matching PROJECT.md D2 exactly) on a
  dedicated GLib-mainloop thread.
- **Result:** confirmed `python3-gobject`, `libportal`, and
  `pipewire-gstreamer` were already present system-wide (GNOME Shell's own
  screen recorder depends on the same stack) — **zero new packages
  installed**. The only fix needed was recreating the venv with
  `--system-site-packages` (pip cannot usefully install PyGObject's compiled
  bindings on its own). `persist_mode=PERSISTENT` + a cached restore token
  means the picker dialog is one-time, not per-run.

### PyGObject async-callback signature bug
- **Issue:** `TypeError: PortalGrabber._on_session_created() missing 1
  required positional argument: '_data'`.
- **Fix:** PyGObject does not forward a `user_data` argument to the callback
  when the caller doesn't pass one explicitly at the call site — defaulted
  `_data=None` in both async callbacks.

### Frame-rate ceiling investigation
- **Issue:** sustained window-capture rate measured at ~47.8 fps against a
  120 Hz monitor and 110+ fps in-game — well short of the 60 Hz control-loop
  target.
- **Investigation:** two apparently-broken low-fps test runs (2.4 fps, 0.1
  fps) were fully explained by damage-tracked compositor behavior — Mutter
  only emits a new PipeWire frame when the captured content visually changes,
  so tabbing away / an idle screen legitimately produces near-zero frames.
  Not a bug. Separately, tab-switching away from WoW during window-mode
  capture stops frame delivery outright (backgrounded/occluded windows aren't
  composited) — a real limitation of window-mode specifically.
- **Ruled out as a code-level cause:** GPU is a single dedicated RTX 3070
  (driver 580.173, current — no hybrid-GPU/PRIME copy overhead);
  `pipewiresrc` exposes no framerate-limiting property at all
  (`min/max-buffers` only affect buffer-pool depth); the consumer pipeline
  was already maximally permissive. Added `PortalGrabber.negotiated_caps()`
  to read PipeWire's actually-negotiated framerate directly, as authoritative
  evidence over timestamp inference.
- **Result:** user tested all window/monitor combinations — no configuration
  recovered more than ~48 fps. **Conclusion: the ceiling is compositor/driver
  frame-production rate (Mutter's ScreenCast source), not fixable in
  application code.** Worth a paragraph in the thesis limitations section —
  GNOME Wayland screencast throughput is a real constraint on this platform,
  independent of implementation quality.

### Video-export slow-motion bug
- **Issue:** `--video` output was 15 s long for a 10 s capture; needed ~1.5×
  playback speed to look like real gameplay.
- **Root cause:** the video writer declared a fixed default 30 fps while real
  capture ran at ~47.8 fps (478 frames ÷ 30 fps = 15.9 s; 47.8/30 ≈ 1.59× —
  matches the empirically-found correction factor almost exactly).
- **Fix:** two-pass encode — raw frames buffered to a scratch temp file
  during capture, final video encoded afterward at the *measured* fps
  (`1000 / mean(frame_interval_ms)`) rather than a guessed constant.
- **Result:** verified via a synthetic round-trip test (48 frames at 20.8 ms
  spacing → container correctly reports 48.08 fps, 1.00 s duration).

### Live decode/HUD comparison tool
- **Decision:** `scripts/live_hud.py` — a tkinter always-on-top window
  decoding the strip live and rendering it in the same layout as the addon's
  own in-game debug HUD, with explicit state coloring (green = fresh decode,
  red = frames arriving but not decoding, orange = stale/capture stalled)
  rather than a silent freeze on failure.
- **Result:** user confirmed decoded values match the addon's own HUD in
  real time — **empirically closes Phase 0's core exit criterion** ("decoded
  position/facing/speed matching the debug HUD to within quantization
  error").

### Phase 0 closeout — 2026-08

Went back through the remaining checklist items with the fixes above deployed:

- **Calibration** (§7 V4): `calibrate.py --grab` at both low and ultra
  graphics settings — no collisions, ramp levels ≥15 apart per channel
  (floor is 4). V4 closed.
- **Formal exit-criteria test**: two 60 s `capture_probe.py --decode` runs
  (standing, flying) — 0/3148 and 0/3161 checksum failures, decode time p95
  ≈0.2 ms (well under the 5 ms/frame budget), ~52.5 fps sustained (lowering
  graphics settings recovered a few fps over the earlier ultra-settings
  measurement).
- **UI profile**: stripped and confirmed — action bars, minimap, unit
  frames, nameplates, quest tracker, floating combat text all hidden; only
  the addon's own debug HUD (outside the capture crop) remains visible.
- **`capture_probe.py` decode-timing stats**: now aggregates mean/p50/p95/max
  across every frame (previously only reported the *last* frame's decode
  time), so the <5 ms/frame criterion is actually checked, not eyeballed
  from one sample.

Phase 0 exit criteria (§6) are now met.

---

## Open items carried forward

- `race_time`, `ring_index`, `in_race` are still encoded as placeholder
  zeros — no race-widget/aura source identified yet (PROJECT.md §7 is
  silent on this; needs its own V-item).
- Sustained capture rate capped at ~48-53 fps on this machine regardless of
  window/monitor capture mode — a platform constraint, not yet worked around.
