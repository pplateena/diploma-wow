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

## Phase 1 — 2026-08-03

### Frame storage: raw arrays, full resolution, memmap shard
- **Decision:** frames stored as raw uint8 arrays (not video-encoded) to avoid
  codec encode/decode overhead in the long-term training pipeline, at full
  1920×1080 capture resolution rather than downscaled — resolution loss is
  reversible (`cv2.resize` anytime against the raw archive) while lost detail
  from downscaling at capture time is not; local disk headroom (1.3TB free)
  covers the ~622GB implied by PROJECT.md D1's ~10^5-frame dataset target,
  with a 5TB Google Drive as overflow if needed.
- **Decision:** one flat binary shard per episode (`frames.bin`, fixed HxWx3
  per-frame size) + a small JSON sidecar, read back via `np.memmap` for
  array-like random access with no decode step — chosen over many small
  per-frame files (filesystem/inode overhead at 10^5+ files) and over a
  compressed format (defeats the "no processing overhead" goal).
- **Decision:** per-tick table is JSONL, not Parquet (§4 allows either) — zero
  new dependency, and each tick is durably appended as it's recorded rather
  than buffered for one write at close, so a crash mid-recording still leaves
  a loadable prefix (PROJECT.md D7).

### Human input capture: evdev, not a display-server hook
- **Issue:** GNOME Wayland has no sanctioned system-wide input-hook API (by
  design — the same restriction class that ruled out `mss` for capture, see
  V5). `pynput`-style X11 hooks would not see input under Wayland.
- **Decision:** `src/mountnav/recorder/input_capture.py` reads
  `/dev/input/event*` directly via `evdev`, bypassing the compositor —
  requires the recording account to be in the `input` group (device nodes
  are `root:input`); one-time `sudo usermod -aG input $USER` + re-login.
  Mouse relative deltas accumulate as raw `dyaw`/`dpitch` counts (not yet
  calibrated to degrees — see §7 V7); ability keys are mapped to the
  semantic `Action.ability` name at capture time via a hardcoded
  key→ability table (current bind: `1`=surge, `2`=ascent, `3`=whirl,
  `4`=brake) rather than inferred from raw key codes downstream, so
  rebinding only touches one table and the raw key never enters the
  dataset. Ability source is the raw keybind, not addon combat-log
  detection — a deliberate simplification accepted for Phase 1 (the
  combat-log route would be more robust to rebinding/macros but wasn't
  needed yet).
- **Status:** code written and unit-tested (`tests/test_writer.py`, synthetic
  data, no devices needed); live verification blocked on the `input` group
  membership change taking effect after re-login.

### Frame-drop / seq-gap accounting
- **Decision:** a captured frame whose telemetry strip fails to decode is
  written with `Tick.seq = -1` — an explicit sentinel, never a
  guessed/interpolated seq. Gaps in the decoded seq stream (consecutive
  ticks more than 1 apart, mod 65536) are recorded as
  `(before, after, missed)` triples in the manifest. `EpisodeWriter` computes
  `dropped_tick_fraction` from both sources combined at close.

### Strip crop before storage
- **Decision:** `Frame.image` is documented as "strip already cropped out"
  (§4); the recorder drops the strip's fixed top row-band
  (`fields.BLOCK_PX` rows, full width) rather than masking just the 240px-
  wide strip rectangle, since every stored frame must be the same shape for
  `frames.bin`'s flat memmap layout.

### First live recording, and a metric bug it exposed
- **Run:** `data/episodes/run1`, 90.01 s, Sundapple Copse Circuit / Bronze
  courier — 4213 ticks, 46.8 fps sustained, 0 decode failures.
- **Issue:** `dropped_tick_fraction` initially reported **164%**.
  Investigation: it summed *two different things* — real data loss (decode
  failures, correctly 0 here) and gaps in the addon's own per-rendered-frame
  `seq` counter, which routinely jumps by 1-4 between our samples because
  WoW renders well over 100fps in open sky while capture is fixed at
  ~47fps (§7 V5) — exactly the independent-clocks behavior PROJECT.md D2
  describes as normal, not a defect. Folding it into a "dropped" percentage
  was simply the wrong metric.
- **Fix:** split the two in `EpisodeWriter`/manifest — `dropped_tick_fraction`
  now derives from `decode_failures` only (the real exit-criteria number);
  the addon-side counter gaps are kept as `addon_seq_gaps` /
  `addon_seq_gaps_missed_total`, explicit provenance data, not a drop count.
  `run1`'s manifest recomputed in place (no re-recording needed — the
  underlying `decode_failures` value was always correct).
- **Result:** `run1` actually reads 90.01 s @ 46.8 fps, **0% dropped ticks**
  — meets the ≥30fps / <1% bar.

### Second run stalled, third run closed Phase 1
- **`run2` (failed):** produced only 1 frame over what should have been 90 s.
  Root cause: `PortalGrabber.grab()` is non-blocking — it just returns the
  last cached frame — so the capture loop doesn't hang, it silently spins
  for the full duration when the compositor isn't producing new frames
  (Mutter only emits a new PipeWire frame on visible content change, see
  above). `scripts/record.py` launched the recording loop immediately, with
  no grace period to alt-tab back into WoW after typing the command in the
  terminal — `capture_probe.py` already solved this exact problem with a
  `sleep(3)` at the top of `main()`, which I'd failed to carry over.
- **Fix:** added the same "switch to WoW now — recording starts in 3s"
  countdown to `scripts/record.py`, before the timed loop starts.
- **`run3` (success):** 30.01 s, 1300 ticks, 43.3 fps sustained, 0% dropped,
  0 decode failures. Round-trips identically via `read_episode`. Combined
  with `run1`, **Phase 1 exit criteria are met** — see PROJECT.md §6.
- **Disk cost note:** `run1` alone is 25GB (`frames.bin` at raw 1920×1072×3,
  90s @ ~47fps) — confirms the ~6.2MB/frame raw-storage math from the
  frame-storage decision above translates directly into real per-run size;
  worth watching as more/longer runs accumulate (1.3TB free as of this
  writing).

### Episode viewer
- **Decision:** `scripts/view_episode.py` — a lightweight Tk inspector for a
  stored run (frame + scrubber timeline + telemetry panel + an input-vector
  circle for `dyaw`/`dpitch`/ability), explicitly scoped below the Phase 2
  replay viewer (no prediction overlays — there's no perception model yet).
  Iterated with the user afterward: fixed an infinite-recursion bug where
  `ttk.Scale.set()` re-triggered its own `command` callback; switched the
  layout to `grid` with weighted rows/columns so the frame image and input
  panel both resize live with the window; added a playback-speed slider; and
  gave each ability its own color (yellow/orange/purple/blue for
  surge/whirl/brake/ascent) with the input circle's fill+outline+arrow
  fading back to neutral over 0.2 real seconds after a press, driven by
  wall-clock time so it looks right at any scrub/playback speed.

### Schema gaps found by using the recorder, and researching what's fixable
User feedback after trying the recorder surfaced three real gaps:

1. **Mouse button hold state was never captured.** WoW's mouselook is
   button-gated — holding RMB turns the character as the mouse moves, LMB
   alone only pans the camera — so `dyaw`/`dpitch` alone are ambiguous
   without knowing which button(s) were held. **Fix:** `Action.mouse_left` /
   `mouse_right`, tracked in `input_capture.py` as *hold state* (not an
   edge, unlike ability) via `evdev` `BTN_LEFT`/`BTN_RIGHT`. Explicitly from
   raw host input, not a WoW API query — the user's call, to keep this
   symmetric with `dyaw`/`dpitch`'s existing source and avoid depending on
   whatever mouselook-state introspection WoW's addon sandbox may or may not
   expose.
2. **No real in-game clock.** `t_capture`/`t_tick` are `perf_counter()` on
   the *recording machine* — fine for frame-to-frame deltas, but not a
   ground truth for the game's own timing, and not usable for scoring race
   completion speed later. **Fix:** `Telemetry.game_time = GetTime()` (§7 V8).
3. **Whether a real race timer/checkpoint API exists at all** — asked to
   research this properly rather than guess. Findings (full detail in §7
   V9): inspected the Lua source of two community race-timer addons,
   `Percursus` and `SkyridingRaceTracker` (`raw.githubusercontent.com`, not
   just their CurseForge pages). Neither reads a server-exposed race clock —
   both watch a per-race spell aura to detect start, then compute elapsed
   time as `GetTime() - startTime` themselves, which independently confirms
   `game_time`/V8 is exactly the right primitive. Race identification needs
   a hand-curated quest-ID → spell-ID table per race event (what those
   addons' `data/expansion/*.lua` files are for) — real but bounded work if
   scoped to just the course(s) we record on. `ring_index` has **no known
   sanctioned source**: one addon skips it entirely, another infers it from
   movement heuristics. One unconfirmed lead (`C_UIWidgetManager` fill-up-
   frames widgets, keyed by the same per-race widget-set IDs those addons
   already catalog) is noted in §7 V9 for whoever picks this up next.

**Schema change:** `Telemetry.game_time` and `Action.mouse_left`/`mouse_right`
added (PROJECT.md §4). This breaks `run1`/`run3` (`read_episode` needs both
keys present in `ticks.jsonl`) — accepted deliberately: they were Phase-1
exit-criteria smoke tests, not real data, and the schema was always going to
be revised before real collection started. Re-verified end to end:
`fields.lua` → `gen_fields.py` → `fields.py` (144→176 payload bits, 12→15
payload blocks, 240→264px strip width) → `decoder.py` (no logic changes
needed, already fully data-driven) → `schemas.py` → `test_decoder.py` /
`test_writer.py` updated and passing (9/9) → `view_episode.py` updated to
display both new fields, including per-button LMB/RMB indicators on the
input-vector circle.

### Viewer playback was silently 2-5x too slow
- **Issue:** at "1.0x" speed, `view_episode.py` took ~220s of wall-clock to
  play back a 45s recording (`run4`, user-reported) — visibly wrong motion.
- **First attempt (insufficient):** switched from a fixed-fps player to
  scheduling each step's delay from `t_tick` deltas between consecutive
  frames. Mathematically correct, but user feedback ("issue persists")
  plus their own back-of-envelope check (4500 frames over a 90s game-time
  span should mean 50fps, i.e. a *constant* rate) pointed at the real
  problem: **local frame-to-frame gaps are noisy** — we only ever capture a
  fraction of the game's own render rate (addon_seq_gaps), so which capture
  lands in which real-time slot varies, and jittery local deltas produced
  jittery playback even though the math per-step was "correct."
- **Real fix, in two parts:**
  1. Playback rate now comes from a single constant: `n_frames / (game_time
     max − min)`, computed once at load (not per-frame local deltas) — the
     low-noise number, shown live in the header as "X fps avg."
  2. Even with correct target timing, **actual measured wall-clock came out
     ~2x too slow** (`89s` for a `run4` playback that should take `45s`,
     confirmed with a real `mainloop()`-driven test, not just the math).
     Root cause: `root.after(delay_ms, ...)` waits `delay_ms` *from when
     it's called*, so real cadence was `target_delay + render_cost`, not
     `target_delay` — and render cost (~20ms/frame: bilinear-resizing the
     full 1920×1072 frame, then `canvas.delete("all")` + rebuilding the
     image item from scratch) was roughly *equal to* the target frame
     budget on its own, silently doubling total playback time before any
     user-visible "speed" setting even came into play. The user's actual
     220s (vs. my locally-reproduced 89s) is explained by their real
     window/display setup pushing render cost even higher.
- **Fix:** (a) self-correcting scheduler — measure actual render time each
  frame, subtract it from the target delay, so real elapsed time tracks
  the target regardless of how expensive drawing happens to be on a given
  machine; (b) cut render cost itself — nearest-neighbor resize during
  playback instead of bilinear (~6x cheaper, measured 11ms→1.7ms), full
  quality kept for paused/single-step viewing; canvas image updated via
  `itemconfig`/`coords` instead of `delete("all")` + `create_image` every
  frame.
- **Result:** re-measured with the same real `mainloop()` test — `run4`
  now plays in `45.08s` against an expected `44.99s`.

### Race state: found via user, not research
- User empirically found the actual spell IDs in-game: `369968` = race
  ongoing, `375810` = race starting (countdown). Confirmed **universal
  across every race event**, not per-race — contradicting the earlier
  reading of `Percursus`'s source (§7 V9, previous entry), which assumed a
  curated per-race aura because that's how *some* of its data is keyed.
  Those addons' curated tables are apparently for other things (map ID,
  personal-best currency, HUD widget-set ID), not core race-active
  detection. Worth remembering: addon source tells you *a* way something
  can be solved, not necessarily *why* the API itself is shaped that way —
  empirical in-game confirmation (aura inspection) is the actual ground
  truth PROJECT.md's V-items are supposed to hold out for.
- **Implemented:** `strip.lua`'s `ReadRaceState()` checks both auras via
  `C_UnitAuras.GetPlayerAuraBySpellID`; `Telemetry.in_race`/`race_starting`
  now reflect real state instead of hardcoded `false`. Used the two
  remaining spare flag bits in the existing 8-bit flags byte (§4) — zero
  strip layout growth, still 176 payload bits.
- **Not done yet:** `race_time` is still 0 — now trivial to wire up
  (`GetTime()` at `in_race`'s rising edge, matching V8/community-addon
  technique) but wasn't part of what was asked this round. `ring_index`
  unchanged, still no known API.

### race_time wired up; full keyboard hold-state added
- **`race_time`:** implemented exactly as the previous entry predicted —
  `strip.lua`'s `ReadRaceTime(inRace)` latches `GetTime()` on `in_race`'s
  rising edge, returns `GetTime() - start` while racing, resets to 0 the
  tick `in_race` goes false. No strip layout change (reuses the existing
  `race_time` field, previously always 0).
- **Issue:** only the 4 keys mapped to `Action.ability` were ever recorded
  — any other key the player pressed (movement, jump, modifiers) left no
  trace at all, so a big part of what the player actually did during a run
  was invisible to the dataset.
- **Fix:** `Action.keys_held` — every currently-held *keyboard* key (evdev
  name, e.g. `"KEY_W"`), read as hold state alongside `mouse_left`/
  `mouse_right` rather than drained like `ability`'s edge. Filtered to
  `KEY_*` codes specifically (excludes stray `BTN_*` mouse buttons, which
  already have their own dedicated fields) via evdev's reverse code→name
  table (`ecodes.keys`, which returns either a bare name or a tuple of
  aliases — handled both). `ability` stays the curated, edge-triggered
  semantic translation of the 4 mapped keys; `keys_held` is the raw,
  complete snapshot underneath it, so nothing is lost just because it
  isn't a recognized dragonriding action.
- **Round-trip gotcha:** `keys_held` is a `tuple` on `Action` (matches the
  rest of the schema's tuple-typed fields, hashable), but JSON has no tuple
  type — `read_episode` was returning it as a `list` after reload, which
  silently failed the round-trip identity test (`tuple != list` even with
  identical contents). Fixed by casting back to `tuple` in
  `writer._tick_from_dict`. Caught immediately by
  `test_round_trip_identical_values` rather than surviving unnoticed —
  exactly why that test compares whole dataclass instances, not just
  spot-checked fields.
- `view_episode.py`: action panel now shows a `keys` line (space-joined,
  `KEY_` prefix stripped for readability).

### Synthetic input for V7 calibration (D8, a deliberate D5 exception)
- **Motivation:** `dyaw`/`dpitch` are stored as raw mouse counts, not
  calibrated degrees (§7 V7). Yaw has a telemetry-only path to close it
  (compare raw counts against real `facing` deltas from any recorded run —
  no synthetic input needed). Pitch does not: `GetUnitPitch` was removed
  client-side in patch 7.1, so nothing observes camera pitch at all. That
  gap can't be closed by watching more human play; it needs a controlled
  test.
- **Discussion:** building any input-sending tool ahead of Phase 7
  conflicts with D5 ("no keystroke until Phase 7") on its face. User's
  call: build it anyway, narrowly scoped to calibration, with the
  exception logged rather than silently bent — now PROJECT.md D8.
- **Detection-risk question:** user specifically asked for "the smartest
  possible solution" regarding Blizzard's anti-cheat (Warden), and whether
  synthesizing input via a virtual device vs. real USB HID hardware
  mattered. Checked how WoW actually runs here first (`ps aux`) rather
  than assuming: Battle.net → Proton-GE, i.e. Wine, not a native client.
  This matters a lot: Warden runs as Windows code *inside* the Wine
  prefix and only ever observes what Wine's Windows-API translation
  surfaces (raw input messages, cursor position, etc.) — it has no path
  to Linux-level device metadata (bus type, vendor/product ID) at all. So
  in this specific setup, a Linux `uinput` virtual device and genuine USB
  HID hardware are indistinguishable to Warden *by construction*, not
  just as a practical matter — real hardware would buy nothing here.
  Recorded explicitly as a caveat: this says nothing about *behavioral*
  detection (motion-pattern analysis), which is a separate risk that
  matters far more for sustained live automation (Phase 7) than a few
  seconds of offline calibration now.
- **Built:** `scripts/calibrate_input.py` — creates a virtual mouse via
  `evdev.UInput` (same library `input_capture.py` already depends on, used
  in reverse), holds synthetic RMB, injects a requested `(dyaw, dpitch)`
  count pair in small chunks at ~125Hz (not one instant jump — meant to
  look like a real mouse's report cadence), and for yaw compares `facing`
  telemetry before/after (shortest-path angle math, handles the 0/360
  wrap) to compute counts-per-degree directly. Pitch has no ground truth
  to compare against, so the tool just reports what it injected and says
  so plainly rather than fabricating a number.
- **Verified so far (offline only, no live game run yet):** script
  imports and argparses cleanly; `/dev/uinput` is writable and
  `evdev.UInput()` constructs successfully without extra setup; the
  chunking arithmetic sums to exactly the requested total for a range of
  positive/negative/small inputs (no integer-division drift); the
  wrap-around angle-delta formula checked against hand-worked cases
  crossing 0°/360° in both directions. **Not yet run against the live
  game** — that needs the user present and focused on WoW, in a safe open
  area, which isn't something to do unsupervised.

### First live measurement, and a linearity question it raised
- **Result:** `+1000` counts injected → facing went `313.74° → 79.09°` →
  `+125.35°` turned (shortest-path, correctly wrapped through 0°/360°) →
  **0.1253°/count**. Sign convention checks out (positive `REL_X` →
  positive/clockwise turn), so the mechanism genuinely works — `uinput`
  input is being read by WoW the same way real mouse input would be.
- **Concern:** 125° from 1000 counts is a lot of rotation for what's
  supposed to be "raw" input, which raises the question of whether WoW's
  mouse acceleration setting (if enabled) is inflating the result — if so,
  counts-per-degree wouldn't be a fixed constant at all, it'd depend on how
  fast the counts were delivered, not just how many. The tool's injection
  rate was hardcoded (20 counts/report @ ~125Hz), so this one run can't
  tell fixed-ratio apart from rate-dependent.
- **Fix:** added `--chunk-counts`/`--chunk-interval-ms` so the same total
  count can be re-tested at very different delivery speeds — if
  degrees/count stays ~0.1253 regardless of speed, acceleration isn't a
  factor and the constant is trustworthy; if it changes, it is, and
  `dyaw`/`dpitch` calibration needs to account for injection rate (or WoW's
  mouse acceleration needs to be turned off in-game before this is usable
  as a fixed conversion).
- **Rate-comparison result:** same `+1000` counts, delivered as 5
  counts/report @ 40ms (~8s total burst, vs. the original ~400ms) — facing
  went `189.06° → 314.41°`, `+125.35°` turned, 0.1254°/count. Matches the
  fast-burst result (0.1253°/count) essentially exactly. **Yaw calibration
  closed:** 0.1253°/count is rate-independent, confirmed at two very
  different injection speeds, not just asserted from one run. §7 V7 updated.

### V7 fully closed: pitch uses yaw's constant, not separately measured
- **User's call:** the policy only needs to make consistent *relative*
  steering decisions, not recover physically exact angles, and yaw/pitch
  mouse sensitivity feel the same in play. Rather than inventing a manual/
  visual measurement protocol for pitch (no telemetry ground truth exists
  for it at all — `GetUnitPitch` was removed client-side in 7.1), `dpitch`
  just uses the same 0.1253°/count constant as `dyaw`. Revisit only if
  replay scoring later shows the approximation doesn't hold.
- Also noted in passing, not investigated: skyriding has a real max
  turn-rate cap (orientation can't change instantly), so the eventual pure
  pursuit controller's output will need to respect that regardless of its
  closed-form objective. Logged against D3 for whenever `planning/
  pursuit.py` actually gets built (Phase 3+) — nothing to act on now.

---

## Phase 2 — 2026-08-07

### Scope check: Phase 2 as originally written mostly duplicated Phase 1
- **Issue:** re-reading Phase 2's checklist ("episode reader... scrubbing
  viewer with overlays... PNG export") against what already existed after
  Phase 1, two of the three items were already substantially covered by
  `scripts/view_episode.py` (scrubbing, per-tick inspection, frame display).
  The overlay item specifically (predicted ring box, pursuit aim point,
  traversability grid) has nothing to draw yet — Phase 3's detector/tracker
  don't exist. Building a viewer for a detector that doesn't exist is ahead
  of need.
- **Decision:** narrow Phase 2 to the one item that (a) doesn't already
  exist and (b) is a real blocker for Phase 3: an episode reader producing
  `Frame` objects through the same interface live capture will use. Defer
  the overlay/export viewer work until Phase 3 has something to overlay,
  and extend `view_episode.py` then rather than build a second viewer.
  `PROJECT.md` §6 Phase 2 amended accordingly.

### `EpisodeReader` — `src/mountnav/replay/reader.py`
- **Design:** thin adapter over `read_episode()`. Checked before writing
  any code whether reconstructing `Frame` (`seq, t_capture, image, telem`)
  from stored `Tick`s (`seq, t_tick, telem, ...` — no `t_capture`/`image`
  fields; those live in the separate `frames.bin` memmap) would need any
  approximation. It doesn't: `record.py` sets `Tick.t_tick` directly from
  `t_capture` at grab time (`tick = Tick(seq=seq, t_tick=t_capture, ...)`),
  and `Frame.image` and the stored memmap frames are both already
  strip-cropped. So reconstruction is exact:
  `Frame(seq=tick.seq, t_capture=tick.t_tick, image=frames[i], telem=tick.telem)`.
  No new Protocol introduced — the only existing one in the codebase
  (`capture.base.Grabber`) exists because two concrete backends (`mss`,
  `portal`) need to satisfy it; there's only one replay reader
  implementation, so a Protocol here would be an abstraction with no
  second implementor yet.
- **Result:** `tests/test_replay_reader.py` — 3 tests (frame reconstruction
  matches source, iteration matches indexing, decode failures pass through
  unchanged as `seq=-1`/`telem=None`, not filtered or interpolated). Full
  suite: 13/13 passing. Hit one bug along the way: `Frame` has an
  `image: np.ndarray` field, so its dataclass-generated `__eq__` raises
  (`ValueError: truth value of an array... is ambiguous`) rather than
  compare — a pre-existing property of the frozen schema, not something to
  change; fixed the *test* to compare fields explicitly instead of relying
  on `Frame == Frame`.

---

## Phase 3 (loop skeleton) — 2026-08-07

### Walking skeleton: build the whole tick contract thin-but-real, before tuning any one piece
- **Decision:** rather than build the HSV detector, tracker, and pursuit
  controller in isolation and wire them together last, built all five
  Phase 3 modules (actuation, tracking, planning/pursuit, perception/
  baseline_cv, loop/replay_driver) at once, each a real (if simple, if
  uncalibrated) implementation, and proved them end to end against a
  synthetic episode via `scripts/replay.py` before considering any one
  piece "done." Reasoning: this validates the wiring/tick contract itself
  - the thing all of Phase 3 actually depends on - rather than risking
  discovering an interface mismatch only after sinking time into tuning
  the detector or the pursuit gains individually.

### Replay driver: single deterministic loop, not real threads
- **Issue:** PROJECT.md's Phase 3 checklist literally says "two-thread loop
  with size-1 slots," matching D2's live-driver design. Building that
  literally for replay would mean real OS threads/locks in
  `scripts/replay.py`, which conflicts with §5.2's own claim that replay
  is "deterministic, needs no game, and allows hyperparameter sweeps" -
  real thread interleaving isn't deterministic.
- **Decision:** `replay_driver.py` runs perception -> tracking -> pursuit
  inline, per tick, as one loop. D2's two-thread design exists specifically
  so a *live* 60Hz control loop never blocks on GPU inference - a
  real-time constraint replay doesn't have (§5.2: clock is "simulated, as
  fast as possible," not wall-clock). Added a `perception_delay_ticks`
  parameter to simulate the staleness a live async perception thread's
  size-1 slot would produce, without needing real concurrency - this is
  exactly what §5.3's future latency-sensitivity sweep needs (delay
  Perception by k ticks, replot steering error vs k). Real two-thread
  concurrency is now explicitly a live-driver (Phase 7) concern, logged as
  such in PROJECT.md §6 rather than silently dropped.

### HSV ring detector built generic, deliberately not calibrated
- **Issue:** checked PROJECT.md and this devlog for any prior
  characterization of the ring's actual color/shape - none exists. Every
  prior "ring" mention is architectural (the detection head, `ring_index`
  telemetry) or a forward-looking TODO.
- **Decision:** `baseline_cv.py`'s `HsvRingDetector` takes `hsv_lower`/
  `hsv_upper` as required constructor args, not a hardcoded default -
  same pattern as V7's mouse calibration: build the real, generic,
  tested mechanism now (HSV range + geometric plausibility on area and
  aspect ratio, exactly the two checks PROJECT.md's checklist names),
  calibrate it against the actual game later as its own empirical step.
  Tested against synthetic colored circles/rectangles (`tests/
  test_baseline_cv.py`) - detection, no-match, and both plausibility
  rejections (too small, too elongated) all covered.
- **Open:** the real WoW ring HSV range is still unknown. Needs a
  reference screenshot with a ring actually visible to sample real
  values from - carried forward below.

### Tracker: D4's five states off one staleness ladder
- **Design:** all five D4 states derive from time-since-last-real-
  detection, except `DISMOUNTED` which reads straight off telemetry
  (`is_gliding`/`is_flying`/`is_falling` all false) and overrides
  everything else - a grounded player was never going to have a ring in
  frame regardless of what perception thinks it saw. `LOST` -> `STALLED`
  -> `ABORT` are tunable time thresholds (constructor args), matching how
  pursuit's gains are exposed rather than baked in (D3).
- **Note:** D4's "LOST (rotate toward last known bearing)" behavior needed
  no special-casing in the pursuit controller - `Tracker` keeps returning
  an extrapolated `NavTarget` toward the last real detection while `LOST`,
  so pursuit steering toward it *is* that rotation, for free.
- **Note:** `age_ms` is exposed on every `NavTarget` rather than folded
  into `confidence`, matching §5.1's explicit design philosophy
  ("`age_ms` is an input to the policy, not a hidden failure mode. Expose
  it.") - `confidence` is left as the last real detection's value, not
  artificially decayed with staleness.

### `scripts/replay.py` verified against a synthetic episode
- Built a throwaway synthetic episode (a green circle drifting across a
  64x64 frame, real `Telemetry`/`Tick` via the same `EpisodeWriter` path
  as `record.py`) purely to smoke-test the CLI end to end, then deleted
  it - not committed, not real data. **Result:** 4 ticks replayed, all
  `VISIBLE`, plausible non-zero `dyaw` in the expected direction as the
  blob drifted off-center. Confirms the whole reader -> detector ->
  tracker -> pursuit -> actuator -> Tick chain actually runs, not just
  that each piece's unit tests pass in isolation.
- Full suite after this phase: 32/32 passing (13 pre-existing + 4
  baseline_cv + 2 actuation + 7 tracker + 4 pursuit + 2 loop integration).

### Offline scoring (§5.3) + ring-center-error ground-truth decision
- **Issue:** the last open Phase 3 checklist item, "offline scoring from
  §5.3," includes ring-center error, which needs a ground-truth ring
  screen position. Nothing in the project produces one. Considered
  geometric reprojection (ring world position -> expected screen position
  via player position/facing/FOV) before ruling it out: it needs altitude
  and camera pitch, and both are *already* documented as permanently lost
  telemetry (§3.1 - `UnitPosition` returns z=0 in the open world;
  `GetUnitPitch` was removed client-side in patch 7.1, no sanctioned
  replacement for either). Revisiting that would just rediscover a wall
  the project already hit once.
- **Decision (user's call):** record 5 fresh episodes from different
  locations, then manually label 20-50 random frames with a purpose-built
  tool, and decide the real detector-tuning approach from what that data
  looks like - rather than either guessing at reprojection or reaching
  into old stale runs' raw frame bytes as a shortcut (rejected - see
  `feedback_dont-inspect-user-data` memory).
- **Built:** `scripts/label_frames.py` - pools frames across one or more
  episodes, samples N at random, click-to-label the ring center (or 'n'
  for "not visible"), saves incrementally so an interrupted session loses
  nothing (same D7 "log everything" instinct as the recorder). On a
  positive label it also samples the mean HSV of a small patch around the
  click - directly feeds `baseline_cv.py`'s still-missing
  `--hsv-lower`/`--hsv-upper` calibration, not a separate follow-up pass.
  Smoke-tested the data-loading/label-round-trip logic against a synthetic
  episode (the GUI click-handling itself isn't unit-tested, same as
  `view_episode.py` - it's inherently interactive).
- **Built:** `src/mountnav/replay/scoring.py` - `steering_agreement`
  (RMSE/correlation of dyaw/dpitch vs. human), `ability_timing`
  (precision/recall on ability events within a configurable window,
  default ±200ms per §5.3's own wording), `ring_center_error` (consumes
  `label_frames.py`'s output directly), `latency_sensitivity_sweep`
  (reruns `run_replay` at each `perception_delay_ticks`, returns a
  `(k, error)` table - not a rendered plot; matplotlib isn't a dependency
  yet and `pyproject.toml` was mid-edit by the user this session, so that
  decision was left alone rather than made unilaterally).
- **Note:** `ring_center_error` does not implement §5.3's "binned by
  range_proxy" as a fixed bucketing scheme - it returns raw per-label
  `(error_px, range_proxy)` records so real bin edges can be chosen once
  there's an actual error distribution to look at, rather than guessed at
  with zero real data.
- **Added:** `EpisodeReader.human_ticks()` and `.image_size` - `Frame`
  never carries an `Action` (live capture can't know the future), so
  scoring code needs a separate way to get at the *recorded* human
  actions for the same episode it's replaying.
- **Wired into `scripts/replay.py`:** now always prints steering agreement
  + ability timing (both computable with zero extra data, since the human
  actions are already in the episode being replayed); `--labels` and
  `--latency-sweep-ks` are opt-in. Verified end-to-end against a synthetic
  episode + synthetic labels file (built and deleted, not committed) -
  all four scoring outputs printed correctly, including a deliberately
  induced ability-timing miss and a deliberately "not visible" label being
  skipped.
- **Result:** full suite 41/41 passing (32 prior + 9 scoring tests).
- **Still open, blocked on data the user is recording:** real HSV
  calibration, and a real schema-current human run to replay/score
  against. Both wait on the 5-run recording + labeling pass.

### First labeling pass revealed the point-click design was wrong
- **User recorded 5 real episodes and labeled 50 frames** (46 positive, 4
  "not visible") with the point-click version of `label_frames.py`.
  Checked the sampled `mean_hsv` values before recommending any threshold
  (numbers only, not images - see `feedback_dont-inspect-user-data`
  memory): hue spanned nearly the whole color wheel, and critically, this
  held **within single episodes**, not just across different courses
  (e.g. `run1` alone: H from 30 to 119). Not consistent-color noise - a
  real signal something was wrong with what was being sampled.
- **User shared two real screenshots.** First confirmed the hypothesis:
  the ring is a large, mostly translucent open loop - the interior is
  see-through (sky/clouds visible through the hole), with an ornate
  gold/bronze rim. A center-point click was always going to sample
  whatever background happened to be behind the hole, not the rim itself
  - exactly explains the incoherent hue spread. Second screenshot showed
  the ring can also be cut off by the screen edge or occluded by
  terrain/particle effects, and ranges from near-full-screen down to
  ~10x10px.
- **User's proposal, adopted:** bounding-box labeling instead of a single
  point - gives a real region to exclude the hollow center from when
  sampling color, and (bonus) real ground truth for apparent size, not
  just position. Two refinements settled before building:
  - **Interaction: 2 clicks (opposite corners), not click-drag** - user's
    explicit preference. Added a live rectangle preview between the two
    clicks so precision doesn't suffer from not being able to drag.
  - **Occlusion policy: box the full inferred extent, not just the
    visible fragment** (user's call, after I laid out the trade-off).
    Reasoning: `NavTarget`'s position/size represent the *true* target,
    not whatever fragment survived occlusion - a detector missing the
    true center under real occlusion should score worse, not be graded
    against an easier, shrunk target that happens to match only the
    unoccluded pixels. Rings are a fixed, known shape, so extrapolating a
    partial view is a reasonable ask of a human labeler; `n` still exists
    for genuinely unguessable frames.
- **Color sampling redesigned** (`_sample_rim_hsv` in `label_frames.py`):
  excludes a central square (default 50% of the box's side length - the
  hollow interior) from consideration, then takes the median HSV of the
  most-saturated 10% of what's left (the rim band), rather than a flat
  mean of a small patch. Smoke-tested against a synthetic image with three
  distinct colors (dull-gray background, vivid-green "rim" annulus,
  blue "sky" filling the hollow center) - correctly recovered the green
  rim color, ignoring both the background and the center-fill color.
- **Label schema changed:** `uv`/`mean_hsv` (point) -> `bbox`/
  `hsv_estimate` (box, `[u0,v0,u1,v1]` normalized corners). Not
  compatible with the old format - default output path changed to
  `data/labels/ring_bboxes.json` so the two don't get silently mixed
  under one filename. The old `data/labels/ring_labels.json` (50
  point-labels) is superseded, left in place, not deleted or migrated -
  user's call whether to keep it.
- **`ring_center_error` (`scoring.py`) updated** to consume bboxes:
  ground-truth center is the box midpoint; ground-truth apparent radius
  now comes from the box's area (`sqrt(area_px / pi)`, same convention as
  `Perception.target_scale`'s "log apparent radius"), compared against
  the detector's own predicted radius as a new `size_error_px` field -
  something point labels could never validate. Tests updated to match
  (`tests/test_scoring.py`).
- **Result:** full suite 41/41 passing. End-to-end smoke-tested
  `scripts/replay.py --labels` against a synthetic bbox labels file
  (built and deleted, not committed) - `size_error_px` computed
  correctly alongside the existing position error.
- **Lesson:** the original point-click design was a reasonable first
  guess, but the wide, incoherent HSV spread from the first real labeling
  pass was the tell that something was wrong *before* any detector
  tuning was attempted on top of it - worth checking label sanity (spread
  within a single episode, not just across episodes) before trusting
  sampled statistics, not after building on them.

---

## Classical CV ceiling reached, DINOv2 sanity check - 2026-08-07

### Gold vs. blue distinction found: two ring types, not detector confusion
- **User's key insight:** gold = current checkpoint, blue = next checkpoint
  (only accessible after reaching current). This reframed the earlier
  "two incoherent HSV clusters" finding from the first labeling pass
  entirely - it wasn't detector noise or label imprecision, it was two
  legitimately different, differently-colored targets, and the original
  labeling task never distinguished between them.
- Retroactively classified existing labels by hue (`H<40` = gold) rather
  than relabeling from scratch. Across the full labeled set (98 labels by
  the end of this): 20 gold, 70 blue, 8 not-visible - gold is genuinely
  rare (~12-20% of positive sightings), consistent across every episode,
  not sampling luck for any single one. `run3`/`run4` had **zero** gold
  labels even after a second labeling pass - flagged as worth watching,
  not yet explained.

### `view_episode.py` gained detector-prediction + ground-truth overlays
- Extended (not duplicated) with `--hsv-lower/--hsv-upper` (runs the
  detector once upfront over every tick, orange circle) and `--labels`
  (green box, wherever this episode has a manually labeled frame_idx) -
  the part of Phase 2's originally-deferred viewer that's now unblocked
  since a real detector exists. Also added the same `--close-kernel-px`/
  `--min-circularity` knobs to `scripts/replay.py` for the numeric side.

### Two detector improvements tried, both real, tested first on synthetic shapes
- **Fragmented rim → merged via morphological close.** User's live
  testing found small orange (predicted) circles sitting *inside* the
  true ring rather than covering it - position roughly right, size badly
  undersized. Cause: a color mask that only catches part of a real,
  gradient/unevenly-lit rim produces several small disjoint contour
  fragments, and "pick the largest" grabs one fragment, not the whole
  ring. `close_kernel_px` (morphological close before `findContours`)
  bridges gaps up to about that many px, merging fragments back into one
  contour. Small synthetic test first (arced rim with 15° gaps): with
  `close_kernel_px=9`, position error went from noticeably-off to
  matching the true center almost exactly, apparent radius from ~12px to
  ~65px (true outer radius ~66px) - confirmed with a real pytest test
  (`test_close_kernel_merges_fragments_into_full_ring`), default 0 (off).
- **Circularity, on top of area/aspect plausibility.** User's report after
  trying gold thresholds live: "color can happen anywhere" - true. Aspect
  ratio is a weak shape filter (a square and a star can both have
  aspect~1.0); circularity (`4*pi*area/perimeter^2`, 1.0 for a perfect
  circle) is a real geometric check those can't fake. Synthetic test
  first: true circle scored 0.887, a same-aspect-ratio star-shaped blob
  scored 0.372 - clean separation. Added `min_circularity` (default 0,
  off), tested (`test_circularity_rejects_larger_non_circular_blob...`).

### Verdict: classical CV hit a real ceiling - user's call, backed by evidence
- **User's assessment after trying gold thresholds + both improvements
  live:** "too much possible collisions, impossible to pre-calculate
  upper/lower, impossible to predict circularity... current approach is
  dead." Correct call, not a setback - PROJECT.md's own D1 rationale
  already predicted classical CV wouldn't generalize across a full 3D
  scene's lighting/occlusion/background variety; this is now a real,
  citable empirical finding, not just an assumption. Nothing built this
  phase is wasted - the loop/tracker/pursuit/scoring machinery is
  detector-agnostic, wired against `detect(frame) -> Perception`.
- **Decision:** skip Phase 4 (auto-labeling from the CV detector) as
  originally scoped - an unreliable detector would poison a pseudo-labeled
  training set. Go from manually-labeled data straight into a compressed
  Phase 5 (frozen backbone + small trained head) instead. Classical CV
  isn't fully closed off - user's explicit framing: worth reconsidering
  *after* a trained head exists, e.g. to help auto-label at scale once
  there's something more reliable to bootstrap from. Minimap considered
  and explicitly rejected by the user: 2D, no landscape information,
  irrelevant for open-space navigation - not the same situation as the
  earlier docs/ideas.md note assumed.

### DINOv2 domain-gap sanity check - de-risked before building anything
- **Why now, not after building a training pipeline:** flagged as a real
  risk back when Phase 3 started - DINOv2 was pretrained on natural
  photos, and nothing guaranteed its frozen features would be informative
  on WoW's stylized rendering. Cheap to check, expensive to discover late.
- **Built `scripts/dinov2_sanity_check.py`:** 20 gold-labeled positive
  crops (bbox + 20% context margin) vs. matched-size random
  non-overlapping negative crops from the same frames, frozen
  `facebook/dinov2-small` (CPU, no fine-tuning) CLS embeddings,
  leave-one-out 1-NN classification + within/cross-class cosine
  similarity. Installed `torch`/`torchvision`/`transformers` ad hoc into
  `.venv` for this - not yet in `pyproject.toml` (mid-edit by the user
  this session, left alone; add for real if this direction is adopted).
- **Result: 90-95% leave-one-out 1-NN accuracy across 4 random seeds**
  (chance ~50% with a balanced 20/20 set), consistent within-class vs.
  cross-class cosine similarity gap (~0.12-0.16 across all seeds). Frozen
  DINOv2 features are genuinely informative on this game's rendering -
  the domain-gap risk is not a blocker. Caveat: n=40 is small, this is a
  sanity check clearing the "worth building a pipeline around this" bar,
  not a validated benchmark result.
- **Next, not yet started:** an actual small trained head (linear/MLP) on
  frozen DINOv2 features, using the growing manually-labeled set as
  training data directly - no auto-labeling step. More gold labels likely
  still needed (n=20 is thin for real training, even for a shallow head).

## `DinoRingDetector` - first real detector on frozen DINOv2 - 2026-08-08

### `pyproject.toml`: user handed over control mid-session
- User: "you can edit toml, forget about my changes" - dropped the earlier
  hands-off constraint. Moved `opencv-python-headless` from `dev` to core
  deps (flagged as wrong back on 2026-08-07, `baseline_cv.py`/
  `label_frames.py` are runtime code, not dev tools) and added
  `torch`/`torchvision`/`transformers` as real core deps (were ad hoc in
  `.venv` only, for the sanity check). `pip check`: no broken requirements.

### Why not a sliding-window / cropped approach: the processor's default center-crop badly clips a wide frame
- **Checked before building anything:** `AutoImageProcessor`'s default
  behavior (resize shortest edge to 256, center-crop to 224x224) would
  discard most of a ~1.79-aspect gameplay frame's width (resize gives
  ~468x256, crop keeps only the central 224 - well under half). Would
  silently miss any off-center ring. Fixed with `do_center_crop=False` +
  explicit non-square `size` (252x448, multiples of 14, ~1.78 aspect) -
  the whole frame gets one forward pass, patch grid maps back to original
  pixel coordinates with no crop offset to account for.
- **CPU timing, measured before committing to an approach:** ~0.9-1.1s per
  forward pass, essentially flat across every grid size tried (256 to 720
  patch tokens) - the bottleneck is fixed model-forward cost on this CPU,
  not resolution. So the wider, uncropped grid costs nothing extra over
  the (badly-cropped) default - no real tradeoff to make, just use it.
  Consequence: a dense per-tick sweep over a multi-thousand-frame episode
  would take ~30-45 minutes. Added `--detector-stride` (run the detector
  every Nth tick only; the tracker already extrapolates through gaps) to
  both `scripts/replay.py` and `scripts/view_episode.py`.

### `src/mountnav/perception/dino_head.py` - nearest-centroid, no training loop
- **Design:** extends the sanity check's validated approach (crop
  classification via cosine similarity to a positive/negative centroid)
  from "classify a given crop" to "localize within a whole frame," using
  DINOv2's native patch grid instead of a sliding window - one forward
  pass per frame, not many. `score_patches` (pure, no model) picks the
  patch with the highest `sim_pos - sim_neg`, converts its grid position
  to normalized `uv`. No training loop, no gradient descent - literally
  averaging embeddings, the simplest possible classifier over frozen
  features, same spirit as the sanity check.
- **`src/mountnav/perception/base.py` added:** a `Detector` Protocol,
  mirroring `capture.base.Grabber`/`actuation.base.Actuator` - now
  genuinely justified since there are two real detector implementations
  sharing the same interface (`baseline_cv.py` reasoned explicitly, back
  when it was the only one, that a Protocol wasn't worth it yet).
- **Known gap, not fixed:** `target_scale` is set from a single grid
  cell's size, not a real extent estimate (no equivalent of the HSV
  detector's contour-area-based size) - `size_error_px` in the results
  below is consistently, substantially negative (predicted radius too
  small) because of this, not because DINOv2's localization is bad.

### `scripts/fit_dino_centroids.py` - centroids fit from real gold labels
- For each of the 20 gold-labeled frames: one forward pass (same grid
  config the detector uses - consistency matters for nearest-centroid),
  classify grid patches as positive (center inside the labeled bbox) or
  negative (clearly outside it, margin buffer excluded as ambiguous) via
  new `classify_patches_by_bbox`, accumulate, average. **Result: 164
  positive / 11,267 negative patch embeddings -> `data/labels/
  dino_centroids.npz`.**

### Caught a real measurement bug before trusting the first result
- First `scripts/replay.py --dino-centroids ... --detector-stride 15` run
  against `run5` (2798 ticks, 42 labels) came back with `n_missed: 32/35`
  positive labels - looked like DINO barely worked at all. **Root cause:
  `--detector-stride 15` was skipping the detector on most of the exact
  ticks the labels were scoring against** - a labeled frame_idx landing on
  a skipped tick reports `error_px: None` regardless of how good the
  detector actually is there. Not a detector failure, a scoring bug.
- **Fix:** `run_replay` gained `always_run_on: set[int]` - forces a real
  detection on specific tick indices regardless of stride.
  `scripts/replay.py` now loads `--labels` *before* calling `run_replay`
  and passes every labeled frame_idx for this episode through
  `always_run_on`, so scoring never silently skips the exact frames it's
  measuring. Re-ran after the fix.
- **Lesson, same shape as the labeling-tool lesson above:** check whether
  a bad number reflects the thing being measured or the measurement
  itself, before drawing a conclusion from it - the first `n_missed: 32/35`
  would have read as "DINO doesn't work," which was simply false.

### First real result: median 92px position error, zero training
- **`run5`, 35 gold labels, `--detector-stride 15`, `always_run_on` fix
  applied:** mean error 117.0px, **median 92.1px**, 19/35 (54%) under
  100px, one outlier at 811px. `n_missed: 0` - a detection was produced
  for every single labeled frame (the earlier classical-CV result missed
  7/10 and, when it did detect something, averaged 666px error on a
  *different* HSV range - not a clean apples-to-apples number, but
  directionally: nearest-centroid DINOv2 with zero gradient-descent
  training is already clearly ahead of the tuned classical detector's best
  attempt).
- **Not yet run on `run1`/`run2`** (also have gold labels) or with a
  denser stride - `run5` alone, one pass, is a first look, not a
  validated result.

## GPU support + real size estimation - 2026-08-08

### User tested run1 live: "predictions almost never capture full size, almost always fire close to rim(edge), consistently precise"
- Matches the known gap flagged in `dino_head.py`'s docstring
  (`target_scale` was a fixed one-grid-cell floor, not a real extent) -
  and independently confirms the nearest-centroid *position* signal is
  good even before any fix: the best-scoring patch reliably lands on the
  rim itself, not on background or the hollow interior.

### GPU: measured, not assumed - ~90-100x faster
- This machine has an RTX 3070 (checked via `nvidia-smi`/`lspci`, wasn't
  obvious from context alone). The `torch` installed earlier was the
  CPU-only build. Reinstalled with CUDA support (`torch==2.13.0+cu130`,
  `torch.cuda.is_available()` now `True`), benchmarked the exact same
  workload (252x448 grid, no-crop) before touching the detector: **~10ms/
  frame on GPU vs ~900-1100ms/frame on CPU, steady-state, 20-call
  average.** `DinoRingDetector`/`fit_dino_centroids.py` now auto-select
  CUDA via `default_device()`, falling back to CPU. Re-fit centroids in
  6.4s (previously ~20s+). Ran a **dense** (`--detector-stride 1`) full
  pass over `run1` (2348 ticks) in 1m51s wall-clock - would have been
  ~35-40 minutes on CPU.
- `dinov2_sanity_check.py` left CPU-only (unchanged) - not a bottleneck at
  n=40 crops, not worth the churn.

### Real size estimation: connected-region flood fill, not a fixed floor
- **Fix:** `_connected_extent` flood-fills from the best-scoring patch
  across every 4-connected neighbor that also scores >= `score_threshold`
  - the same boundary already used for "is anything here at all" now also
  decides which patches belong to the same detected blob. Patch count ->
  area (same `sqrt(area/pi)` convention as `HsvRingDetector`/label bboxes)
  -> real `target_scale`, not `0.5 * one grid cell`. Tested first
  (`test_target_scale_reflects_connected_extent_not_one_patch`): a 2x2
  connected block correctly produces a larger apparent radius than a
  single patch, exact expected values checked.
- **Real-data result, `run1` dense, 32 labels, before -> after:**
  `size_error_px` was consistently very negative (predicted radius far
  too small, e.g. -20 to -250px) -> now mostly positive (mean |error|
  ~81px, now often *too large*). **Bias flipped, magnitude didn't
  meaningfully shrink.** Honest read: the mechanism is now real (no longer
  a nonsensical fixed floor), but reusing the same threshold for
  visibility *and* region growth is too permissive for the growth step -
  patches that are "ring-ish enough to say something's there" aren't all
  "confidently rim material," so the flood fill overshoots. `error_px`
  (position) is untouched by this change and remains the trustworthy
  number.
- **Not done:** a separate, stricter `region_threshold` for the flood
  fill vs. the visibility decision - the obvious next tuning knob, not
  built yet (didn't want to guess at a value without more real data to
  check it against).

## Region-growth fix: bbox extent not patch count, centroid not single patch - 2026-08-08

### User tested run1 again, live screenshot: predicted circle overflows the true ring outward, not inward
- Correctly diagnosed by the user as more than a threshold-tuning problem.
  Root cause, on inspection: `_connected_extent` returned *patch count*
  (the filled region's area) as the size proxy. A thin rim loop has a
  *small* filled area but *spans the full ring diameter* - area and
  extent are different properties, and using area was simply the wrong
  measurement, not a tuning issue. The "outward not inward" asymmetry
  follows naturally: the hollow interior doesn't look ring-like (dissimilar
  background through the hole) so it was never going to join the fill
  either way; area *undercounts* real diameter regardless of threshold.

### Fix: bounding-box extent for size, region centroid for position
- **Insight used:** a ring's rim is an *unbroken loop* in the patch grid,
  so a flood fill starting anywhere on it reaches every side of the ring
  through the rim itself - connectivity was never the problem, measuring
  area instead of bounding-box extent was. Switched `target_scale` to the
  connected region's bbox extent (`max(rows)-min(rows)+1` etc., converted
  to px, same `sqrt(area/pi)` convention as `HsvRingDetector`/label
  bboxes) instead of patch count.
- **Bonus fix, same root cause:** position was the single best-scoring
  patch, which sits wherever on the rim happened to score highest - not
  the ring's center. Explains the user's "fires close to rim edge"
  observation directly. Switched to the connected region's *centroid*
  (mean row/col of every patch in the component).
- **Tested on a synthetic hollow-loop grid before trusting it**
  (`test_ring_loop_extent_spans_full_diameter_not_just_filled_area`): a
  5x5 grid with only the 16 border cells "ring-like" (3x3 hollow interior
  "background") - centroid comes out to the exact geometric center (not a
  corner), and bbox extent correctly spans the *full* 5x5 grid despite
  only 16/25 patches being filled. Also added a `region_threshold`
  parameter (separate from `score_threshold` - the two want different
  values: loose enough to not miss a faint ring vs. strict enough not to
  bleed into similar background past the rim's edge) and a test proving a
  stricter threshold measurably shrinks the region.

### Region threshold: swept against real data, not guessed
- Cached the (expensive) DINOv2 patch-grid extraction for `run1`'s 32
  gold-labeled frames *once*, then cheaply re-ran the (pure, no-model)
  scoring logic across 7 candidate `region_threshold` values against that
  cache - GPU + the cache made this a ~2-minute experiment, not a
  multi-hour one. **Clean U-shaped curve, minimum at 0.15-0.2:**

  | region_threshold | mean pos err | median pos err | mean \|size err\| |
  |---|---|---|---|
  | 0.00 | 85.4px | 70.3px | 129.3px |
  | 0.10 | 60.9px | 45.3px | 82.2px |
  | **0.20** | **54.6px** | **37.1px** | **40.5px** |
  | 0.30 | 79.8px | 63.7px | 40.6px |
  | 0.40 | 88.6px | 75.9px | 46.1px |

  Both position *and* size degrade past 0.3 (over-shrinking starts
  excluding real rim patches, not just background). **Set
  `DEFAULT_REGION_THRESHOLD = 0.2`** as `DinoRingDetector`'s real default
  (was falling back to `score_threshold`, i.e. the untuned 0.0 case).
  `--dino-region-threshold` CLI default updated to match in both scripts -
  had to fix a real bug in the process: the CLI's own `argparse` default
  of `None` was overriding the class's default even when the flag wasn't
  passed (explicit `None` beats a Python default arg), so the class-level
  default alone wasn't reachable from the CLI until this was caught.
- **Confirmed end-to-end** via the actual `scripts/replay.py` pipeline
  (not just the sweep script), `run1` dense pass: **mean 54.6px, median
  37.1px position error; mean |size error| 40.5px** - down from the
  region-threshold=0.0 baseline's 85.4px/70.3px/129.3px. n=32, one
  episode - a real result, not yet a validated benchmark across
  episodes/courses.
- **Not swept:** `score_threshold` itself (the visibility decision) -
  `n_missed: 0` held across the whole sweep, so it wasn't the bottleneck
  here; left at 0.0.

---

## Ground-truth contamination fix, false-positive metric, re-sweep - 2026-08-16

### User ran the detector on unlabeled runs, live: two issues
- "we have issue with matching anything, not specifically ring... best
  scenario would be to return 0 rings, if there are none" - false
  positives on ring-free frames.
- "rings are a bit too big, now big issue" - still oversized after the
  2026-08-08 region-growth fix, though less severe.
- User's own framing for how to spend time right now: more labels are
  the definite next step (20 runs, 50 random frames each, then train,
  then AI-assisted labeling reviewed by hand) - but wanted to exhaust the
  cheap threshold/knob ideas *before* that, not instead of it.

### Investigated the label data before touching thresholds - found a real bug
- `scripts/label_frames.py` boxes exactly one ring per frame - whichever
  was on screen - and only `hsv_estimate` reveals after the fact whether
  it was gold (current checkpoint) or blue (next). Checked the real
  label set (98 labels): **70 are blue, only 20 are gold.** Hue values
  are a clean bimodal split (7-30 vs. 62-120, nothing between) so the
  color call itself isn't ambiguous.
- `ring_center_error` (`scoring.py`) never filtered by color - every
  detector here only tracks gold, so on the 70 blue-labeled frames it
  was measuring the gold-only prediction against the *wrong ring's* box.
  The 2026-08-08 result (mean 54.6px/median 37.1px on "32 labels") was
  actually 12 gold + 20 blue on `run1` - contaminated, not the number to
  trust.
- **Fix:** `gold_only_labels()` added to `dino_head.py` (`bbox is None or
  hsv_estimate[0] < GOLD_HUE_MAX`), applied at every site that consumes
  labels as ground truth: `scripts/replay.py` (filters before scoring
  and before building `always_run_on`, prints how many blue labels were
  dropped) and `scripts/view_episode.py` (filters the GT overlay too -
  drawing a blue box next to an orange gold prediction was reading as a
  wrong detection when the two aren't comparable at all).

### Also found: 8 real "no ring visible" labels existed and were silently discarded
- `ring_center_error` skipped every `bbox=None` label - correct for
  position/size (nothing to measure distance to) but it threw away the
  *only* real negative ground truth available, and nothing computed a
  false-positive rate at all despite the user's complaint being exactly
  that. Added `n_no_ring_labels`/`n_false_positives`/
  `false_positive_rate` to `ring_center_error`'s return dict, reusing
  the same already-passed-in labels rather than a new function.

### Re-swept against clean data - genuinely different numbers, not just re-labeled
- New `scripts/sweep_dino_thresholds.py`: same cache-once-sweep-cheap
  method as 2026-08-08's region_threshold sweep, extended to cover
  `score_threshold` too (never swept before) and every episode with
  labels (run1/run2/run5, 20 gold + 8 no-ring), not just run1.
- **Clean gold-only baseline is worse than the contaminated number
  implied:** mean 60.1px / median 46.2px / mean |size err| 56.2px at the
  old defaults (region_threshold=0.2, score_threshold=0.0) - vs. the
  reported 54.6/37.1/40.5. The earlier result was partly an artifact of
  scoring against the wrong ring, not purely a better detector.
- **region_threshold re-tuned: 0.25 beats 0.2 on clean data** - mean
  |size err| drops to 32.5px (from 56.2px) with position error
  unaffected (n_missed=0 holds across the whole 0.0-0.25 score_threshold
  range regardless of region_threshold). Set as the new
  `DEFAULT_REGION_THRESHOLD`.
- **score_threshold: swept for the first time, and it's bad news.**
  `fp_rate` (false positives on the 8 no-ring labels) is 1.00 at
  threshold 0.0 and barely moves - still 0.88 at 0.25 - only dropping to
  0.38 at 0.30, which costs 10 of 20 real detections (n_missed jumps
  from 0 to 10). Nearest-centroid's positive/negative gap just isn't
  sharp enough for a scalar cutoff to separate "ring" from "confident
  wrong guess" - this is a boundary-sharpness problem, not a
  threshold-tuning problem, mirroring how the 2026-08-07 classical-CV
  dead end was a *representation* problem, not a color-range-tuning one.
  Set `DEFAULT_SCORE_THRESHOLD = 0.15` anyway, since it's a strictly
  free move in this data (fp_rate 1.00 -> 0.88, n_missed stays 0).
- **Tried the one free lever available: blue-ring patches as hard
  negatives.** 70 blue labels already exist and were entirely unused for
  fitting - added `--include-blue-as-negative` to
  `fit_dino_centroids.py` (feeds every patch inside a blue bbox into the
  negative centroid). Result: inconclusive. At matched recall the
  false-positive rate lands in the same place as the plain fit; n=8
  no-ring labels is too thin to distinguish a real effect from sampling
  noise. Not adopted as the default fit. Kept as an opt-in flag - worth
  revisiting once there are more no-ring labels to evaluate against.
- **Confirmed end-to-end** via `scripts/replay.py` (not just the sweep
  script) on `run1` with the fix applied: 33 raw labels -> 20 dropped as
  blue -> 13 remain (12 gold + 1 no-ring); mean_error_px=55.1, n_missed=0,
  false_positive_rate=1.0 (1/1, consistent with the cross-episode 0.88-1.00
  finding above, just a smaller sample on this one episode).

### Read on the two user-reported symptoms
- "too big": real, and now correctly measured (was previously
  underestimated by the blue-label contamination) - `region_threshold=
  0.25` is a genuine improvement, not a full fix.
- "matches anything": real, quantified, and **not fixable by threshold
  tuning alone** - the honest next step is more negative-labeled data
  (the user's own planned next round of labeling should include
  explicit "no ring visible" frames, not just ring frames) and/or an
  actual trained head, not further knob search. This matches the
  "not started: trained head" item already open below - the false-
  positive problem is a second, independent reason to prioritize it,
  not just the size/position accuracy ceiling.

---

## Open items carried forward

- `ring_index` / checkpoint progress has no known sanctioned API (§7 V9) —
  the `C_UIWidgetManager` fill-up-frames lead is still unconfirmed.
- `race_time` not yet tested against a real race (no live in-game
  verification that `ReadRaceTime`'s rising/falling edge logic behaves as
  expected — only exercised via synthetic data so far).
- Sustained capture rate capped at ~48-53 fps on this machine regardless of
  window/monitor capture mode — a platform constraint, not yet worked around.
- Ability source is raw keybind detection, not addon combat-log spell-cast
  detection — accepted simplification for Phase 1, see above.
- `game_time`/`race_time` not yet tested for WoW 12.0 Secret Values gating
  in combat (§7 V8) — low risk (not movement-related) but unverified.
- `run1`/`run3`/`run4` no longer load (each predates at least one schema
  amendment) — not a bug, just stale; re-record once real data collection
  starts and the schema has stopped moving.
- Phase 2's scrubbing-viewer/overlay/PNG-export checklist items are
  deferred, not done — no detector/tracker output exists yet to overlay.
  Pick up once Phase 3 exists, extending `view_episode.py`.
- **Classical CV (`HsvRingDetector`) is deprioritized, not deleted** — see
  2026-08-07 entry above. Don't propose further color/shape threshold
  tuning as the main path; it's a documented dead end for now. Fine to
  revisit later specifically as an auto-labeling aid once a trained head
  exists (user's explicit framing).
- **`DinoRingDetector` (nearest-centroid, no training), current real result
  on clean gold-only ground truth (2026-08-16, 3 episodes, 20 gold + 8
  no-ring labels):** mean 60.1px / median 46.2px position error, mean
  |size err| 32.5px at the current tuned defaults (`region_threshold=
  0.25`, `score_threshold=0.15`). The earlier 54.6/37.1/40.5 numbers were
  contaminated by blue-ring labels scored as gold — see the 2026-08-16
  entry above, don't cite the old numbers as current.
- **False-positive rate is the real open problem, not position/size
  accuracy**: `score_threshold` swept for the first time (2026-08-16) —
  fp_rate on real no-ring frames stays 0.88-1.00 across nearly the whole
  range, only dropping at the cost of half of all true detections.
  Nearest-centroid's decision boundary isn't sharp enough; a scalar
  threshold can't fix it alone. n=8 no-ring labels is thin — more
  explicit "no ring visible" labeling would directly help diagnose this
  further, not just more ring labels.
- **Real next step: an actual trained head** (linear/MLP on frozen DINOv2
  features) instead of the nearest-centroid stopgap — two independent
  reasons now, not just localization accuracy: (1) should beat
  nearest-centroid on position/size once there's enough labeled data, and
  (2) a real margin/decision boundary is very likely required to fix the
  false-positive problem above, which threshold tuning alone can't.
  n=20 gold labels is thin even for a shallow head. `run3`/`run4` still
  have zero gold labels after two labeling passes. User's own plan:
  record ~20 more runs, label 50 random frames each, train, then use the
  trained model to assist further labeling (human-reviewed) — include
  explicit no-ring frames in that pass, not just ring ones.
- `ring_center_error` (`src/mountnav/replay/scoring.py`) has run against
  real labels now (`run5`, DINOv2 only) — HSV detector still only tested
  against synthetic data for this metric. Also still open: real bin edges
  for "binned by range_proxy" (§5.3) - deliberately not guessed at without
  a bigger real error distribution to look at.
- No plotting exists for the latency-sensitivity sweep — `scripts/
  replay.py --latency-sweep-ks` prints a `(k, error)` table, not a curve.
  matplotlib still isn't a dependency (unlike torch/opencv, not yet needed
  for anything actually run).
- `scripts/replay.py`'s ring color is a required CLI arg (`--hsv-lower`/
  `--hsv-upper`), not a config default anywhere yet — fine for now, revisit
  once real values exist and get used repeatedly.
- DINOv2 forward inference: ~0.9-1.1s/frame on CPU regardless of
  patch-grid resolution tried — **resolved 2026-08-08, GPU available
  (RTX 3070), ~10ms/frame, ~90-100x faster.** `--detector-stride` is now
  rarely necessary on this machine; still useful as a CPU fallback.
- **Resolved 2026-08-08, revised 2026-08-16**: region-growth used
  patch-count (area) instead of bbox extent for size, and
  single-best-patch instead of region centroid for position - both
  fixed. `region_threshold` re-swept 2026-08-16 against clean gold-only
  ground truth (the 2026-08-08 sweep was contaminated by blue-ring
  labels) - new default 0.25, not 0.2. Current real result: mean 60.1px
  / median 46.2px position error, mean |size err| 32.5px. See the
  2026-08-16 entry above for the full story.
- With GPU headroom now available, a finer patch grid (more than 252x448)
  is worth trying for sharper localization - untested so far, resolution
  was previously capped by flat CPU cost across sizes.
- **Resolved 2026-08-16**: `score_threshold` swept for the first time
  (`scripts/sweep_dino_thresholds.py`) - bad news, not a clean win like
  `region_threshold`. False positives on real no-ring frames stay
  near-total (fp_rate 0.88-1.00) until threshold >=0.30, which costs half
  of all true detections. Set to 0.15 as a free partial mitigation
  (zero recall cost). The false-positive problem itself is still open -
  see the entry above and the trained-head bullet below.
- Real trained head (linear/MLP on frozen features) still not started -
  now has two independent motivations: better position/size accuracy,
  and (found 2026-08-16) a real decision boundary/margin that
  nearest-centroid's threshold can't provide, needed to fix the
  false-positive rate. n=20 gold labels thin; `run3`/`run4` still have
  zero. Tried the one free lever available without new labeling - blue
  labels as hard negatives (`fit_dino_centroids.py
  --include-blue-as-negative`) - inconclusive at n=8 no-ring labels, not
  adopted as default.

---

## Repo cleanup + persistent-grabber recorder UI - 2026-08-16

### User's ask, investigated before any changes
Three non-breakthrough requests: (1) clean out not-needed/deprecated code,
(2) a simple record UI - create the `PortalGrabber` (window picker) once,
then start/restart recording sessions by request with new course/mount/
output-path args, (3) a labeler UI (file browser w/ labeled-unlabeled
status, random-slicing-pool selection, per-run timeline for manual
labeling, later an assisted-labeler upgrade) and possibly a merged viewer
- explicitly "investigate what can be done, discuss the plan, only then
changes." Full investigation + plan discussed via AskUserQuestion before
any code moved - see below for what was decided.

### Cleanup
- Repo is small (~5k lines) - no real dead weight, but real clutter:
  deleted `scripts/dinov2_sanity_check.py` (one-off, already run,
  conclusion is in this file/PROJECT.md, memory already says don't
  re-run it); moved `calibrate.py`/`calibrate_input.py`/
  `capture_probe.py`/`live_hud.py` to `scripts/diagnostics/` (Phase-0
  exit-criteria tools, not routine-use, but the ones you'd reach for
  again if capture/decode/input ever breaks - not deleted); fixed a
  stale `perception/vit.py` reference in `docs/ideas.md` (never built,
  `dino_head.py` superseded that plan).
  `perception/baseline_cv.py` explicitly NOT touched - user already
  decided (2026-08-07) to keep it as a possible future auto-labeling
  aid, not a cleanup candidate.
- Decided via AskUserQuestion: labeler+viewer merge into one app under
  `src/mountnav/viewer/` (matches `PROJECT.md` §2.2's original,
  never-built repo-layout plan for that path) - recorder stays a
  separate app (different lifecycle: live capture needs WoW running,
  labeler/viewer is offline browsing of saved episodes). Old
  `label_frames.py`/`view_episode.py` kept alongside the new app for a
  transition period, not deleted immediately. `record.py`'s CLI stays
  as-is, UI is additive (headless/scripted recording still needs it).
  Sequential build with checkpoints, not all three phases in one pass -
  live-tests the recorder UI against real WoW before starting the
  bigger labeler/viewer merge.

### Found live, mid-investigation: record.py's course/mount comment block was real, in-progress user data
- While reading `record.py` to scope the recorder UI, its comment block
  of past invocations (originally run1-run5) had grown to run6-run12
  plus a separate `run_control` entry, added by the user directly to
  the working tree *during this conversation* - genuine uncommitted
  planning data, not clutter, caught before doing anything destructive
  with it (the original plan had been to just delete this block as
  part of the UI work). Flagged to the user rather than touched. User
  confirmed: extract it, don't just delete it.
- Separately noticed (via `recorded_courses()`, built for the UI, run
  against real `data/episodes/`): **all 13 planned runs (`run1`-
  `run12` + `run_control`) already exist on disk** - recorded live by
  the user between messages in this same conversation, not something
  I did. Relevant to know before any future recording-strategy
  discussion; not otherwise acted on here.

### Recorder UI
- Extracted `scripts/record.py`'s capture->decode->write loop into
  `mountnav.recorder.session.record_episode()` - takes an already-
  constructed `Grabber`/`InputReader` (never owns their lifecycle) plus
  either a `deadline` (perf_counter time, what the CLI uses) or a
  `stop_event` (what the UI's Stop button sets), and an `on_tick`
  callback for live progress. `scripts/record.py` is now a thin wrapper
  over this - same CLI, same behavior, verified via the existing test
  suite plus new tests using a fake duck-typed Grabber/InputReader (no
  real capture device or display needed - `tests/
  test_recorder_session.py`).
- `mountnav.recorder.plan` - the extracted course/mount list
  (`data/course_plan.json`, tracked in git - only `data/episodes/` and
  `data/labels/` are gitignored, not `data/` itself), plus
  `recorded_courses()` (reads live from `data/episodes/*/manifest.json`
  - deliberately not a stored status field, can't go stale) and
  `next_unrecorded_entry()` (first plan entry not yet recorded, in plan
  order). `tests/test_recorder_plan.py` covers all of it with temp
  dirs, no real episodes needed.
- `mountnav.recorder.ui.RecorderApp` (`scripts/record_ui.py`): Connect
  once (backend choice + Connect button, builds one `Grabber` + one
  `InputReader` on a background thread so Tk keeps rendering while the
  portal picker, if it appears, blocks for up to 120s), then a form
  (course/mount/fov/out/optional seconds, "Fill next from plan") with
  Start/Stop reusing the same connected grabber for as many sessions as
  wanted. Every worker thread (connect, each recording session) reports
  back through a `queue.Queue` drained by a `root.after()` poll - direct
  Tk widget access from a non-main thread isn't safe, this is the
  standard pattern around that.
- Smoke-tested widget construction (`RecorderApp()` builds without
  error, correctly suggests `run13` as the next output dir given the
  real `data/episodes/` state) - a real display was available in this
  environment for that. **Not tested against a real portal picker,
  GStreamer pipeline, or WoW window** - no live game available here.
  Next step before trusting it for real recording: run it live.

### User's live test, 2026-08-17: worked, found one real bug
- User ran the recorder live: `mirror_of_the_sky_dash`/
  `crimson_shreddertank`, 1624 frames, **0 decode failures, 0% dropped
  fraction** - portal picker, GStreamer pipeline, capture->decode->write
  loop all genuinely work end to end.
- Landed in the wrong place: `scripts/data/episodes/run13/` instead of
  the repo-root `data/episodes/run13/`. Root cause: `plan.py`'s
  `DEFAULT_PLAN_PATH`/`DEFAULT_EPISODES_ROOT` were plain
  `Path("data/...")` - cwd-relative, so launching `record_ui.py` from
  inside `scripts/` (not the repo root) silently wrote there instead.
  Found by noticing an unexpected `?? scripts/data/` in `git status`,
  not by the user reporting it directly - verified real (byte-exact
  `frames.bin` size check against the manifest, `ticks.jsonl` line
  count matched `n_frames`) and moved intact to `data/episodes/run13/`
  before touching any code, then fixed: both defaults now anchor to
  `Path(__file__).resolve()...` (repo root), same pattern
  `session.py`'s `REPO_ROOT` already used. `scripts/record.py`'s own
  `--out` is unaffected (always a plain user-supplied CLI arg, not one
  of these defaults).
- User's follow-up requests, same session: manually-typed course/mount
  pairs that aren't already in the plan get auto-appended to `data/
  course_plan.json` (tagged `section="manual"`) when a recording
  starts; the plan is reloaded live (mtime-checked every UI poll tick,
  not just once at startup) since the user edits the file directly too;
  course/mount input gets `" " -> "_"` normalized (`normalize_name`);
  and the "next out dir" suggestion is now driven by the *plan's*
  highest `run_hint` number (not just existing `data/episodes/`
  directories) so a plan entry added ahead of actually recording it
  still reserves its number - `next_run_out_dir` takes the max across
  both sources, never colliding with either. `save_plan` writes one
  entry per line with a blank line between `section` groups (not
  `json.dumps`'s single-line default) to preserve the file's existing
  hand-edited, human-readable style.
- 72/72 tests pass (`tests/test_recorder_plan.py` extended with
  `save_plan`/`normalize_name`/updated `next_run_out_dir` coverage).

---

## Merged labeler/viewer - src/mountnav/viewer/ - 2026-08-17

### The last piece of the 2026-08-16 plan, built after the recorder UI's live test passed
User: recording works, hasn't reviewed footage yet, wants the merged
labeler/viewer built before committing anything so they can review
everything together. Re-read scripts/label_frames.py and scripts/
view_episode.py in full (not from memory) before designing, to build on
exact current behavior rather than a stale recollection.

### Package layout - pure logic separated from Tk, matching this project's usual split
- `episodes.py` - `discover_episodes()` reads only manifest.json per
  episode (never `read_episode()`, which memmaps frames.bin and parses
  every ticks.jsonl line) - the picker screen listing 20 real episodes
  stays instant regardless of episode size. `DEFAULT_EPISODES_ROOT`/
  `DEFAULT_LABELS_PATH` are plain relative paths, deliberately **not**
  repo-root-anchored like `mountnav.recorder.plan` - the 98 real labels
  already store `episode` as a relative path string
  (`str(Path("data/episodes/runN"))`), and anchoring here would silently
  stop matching them. Run `scripts/label_view.py` from the repo root,
  same unwritten requirement the two older scripts already had.
- `sampling.py` - random-batch pool built from each episode's manifest
  `n_frames` directly, not by loading every tick like the original
  `label_frames.py._load_pool` did - doesn't scale as episode count grows
  (already at 20).
- `labels_io.py` - same `data/labels/ring_bboxes.json` schema, unchanged.
  New: `upsert_label()` - replaces an existing (episode, frame_idx) entry
  instead of appending a duplicate, needed because the timeline screen
  (unlike the original append-only `label_frames.py`) lets the user
  revisit and relabel *any* frame, including already-labeled ones.
  Without this, a duplicate would corrupt every consumer that assumes one
  label per frame (`sampling.py`'s exclusion set, `ring_center_error`,
  the GT-overlay lookup).
- `rim_color.py` - `_sample_rim_hsv` extracted from `label_frames.py`
  unchanged, now actually tested directly (it wasn't before).
- `canvas.py` - `FrameCanvas`: the fit-to-canvas/scale/offset/click-
  mapping/overlay-drawing logic that had grown independently in both old
  scripts (the type checker had flagged the duplication), now one widget
  both new screens share.
- `detector_config.py` - live detector picker (none/HSV/DINOv2) +
  parameters, replacing `view_episode.py`'s CLI-only flags. Split
  `get_config()` (Tk-thread-only, reads StringVars) from `build_detector()`
  (pure, thread-safe) on purpose - DINOv2 construction loads a real model
  and must not block the UI, same reasoning as `mountnav.recorder.ui`'s
  worker-thread pattern.
- `picker.py` / `random_batch_screen.py` / `timeline_screen.py` / `app.py`
  - the three screens plus the app that swaps between them.

### Design call the user explicitly deferred to me (2026-08-16): merge viewer into the labeler
Went with one screen, not two: `TimelineScreen` **is** the viewer whenever
no relabeling happens, and the labeler whenever it does - same widget,
same overlays, no mode toggle needed. Reasoning already recorded in the
2026-08-16 investigation entry (>70% feature overlap, shared canvas math);
this session confirmed it in practice - viewing and relabeling share every
piece of state (loaded episode, GT overlay, detector overlay) so a
separate mode would have meant either duplicating that state or awkwardly
passing it between two screens for no benefit.

### Real behavior changes from the two old scripts, not just a straight port
- **Detector predictions are lazy, not an upfront batch pass.** The old
  `view_episode.py` ran the detector over every `stride`-th tick *before*
  the window even appeared, blocking on it - fine for a fixed CLI config,
  bad for a live "change detector settings" panel (would mean re-running
  over the whole episode on every config change). Now: background thread,
  per-frame, cached by `(detector_rebuild_epoch, frame_idx)`, ~150ms
  debounced against the slider so fast scrubbing doesn't fire a detection
  per intermediate frame. Verified live: applied an HSV detector against a
  real 2348-tick episode, scrubbed, relabeled, cleared - no stutter, no
  stale predictions left showing after a config change (epoch bump makes
  old cache entries simply unreachable, not explicitly cleared).
- **GT overlay color-codes gold vs. blue instead of filtering to gold-
  only.** `view_episode.py` filtered to `gold_only_labels()` (2026-08-16
  fix) because it only ever scored a gold-only detector. This tool is for
  *editing* labels, so it shows whatever's there regardless of color -
  gold-tinted outline vs. blue-tinted outline - rather than hiding a real
  blue-ring label the user might want to look at or fix.
- **Undo semantics differ by screen on purpose, not by oversight.**
  Random-batch mode: 'u' undoes the *last thing this session labeled* and
  steps back (matches the original sequential-queue behavior). Timeline
  mode: 'u' clears whatever label exists for the *currently displayed*
  frame - there's no "last" in a random-access scrubber, so "undo" has to
  mean something else there.

### Bug caught before it shipped: double-destroy on "< Back"
First draft had each screen's own "< Back" button call `self.destroy()`
*and then* call `on_back()` (→ `app.show_picker` → `_swap()` → destroys
`self._screen` again) - would have raised `TclError` on an already-
destroyed Tk frame every single time a screen was left. Caught by
reasoning through the callback chain before testing, not by hitting the
crash - fixed by making `_swap()` the *only* place that ever calls
`.destroy()`; both screens' "< Back" buttons now just call `on_back`
directly. Documented in both screens' `destroy()` docstrings so it isn't
reintroduced.

### Tested for real, not just constructed
A display was available in this sandbox (as with the recorder UI), so
beyond widget-construction smoke tests: ran the actual 2-click-bbox flow
against real episode data (`data/episodes/run1`, 1920x1072 frames) via
synthetic click events into a **temp** labels file - verified `n`/undo,
verified the timeline screen's live HSV-detector apply (background thread
+ poll loop) actually activates and the debounced detection populates a
prediction, verified relabel-and-clear round-trips correctly, and ran a
7-step navigation sequence (picker → random batch → picker → timeline →
picker → timeline → picker) with no double-destroy crash. Confirmed
`data/labels/ring_bboxes.json` (98 real labels) was untouched by any of
this afterward. Not tested: DINOv2 detector construction specifically (no
need to pay the model-load cost in a smoke test; the construction path is
identical to what `fit_dino_centroids.py`/`replay.py` already exercise for
real) - real interactive mouse/keyboard use by the user is still the next
real test, same caveat as the recorder UI before its live test.
93/93 tests pass (21 new: `test_viewer_episodes.py`, `test_viewer_
sampling.py`, `test_viewer_labels_io.py`, `test_viewer_rim_color.py`,
`test_viewer_detector_config.py`).

### Bug: live detection never actually ran during playback - 2026-08-17
User: "any chance we have dino live when space is pressed and video is
playing?" - it should have already been live, and wasn't. Root cause: the
150ms debounce-after-idle (`_schedule_detection`) was designed for
scrubbing (don't fire a detection for every intermediate frame while
dragging the slider), but playback re-renders every ~20-30ms at normal
speed - *faster* than the 150ms window - so every frame during Play
cancelled and rescheduled the previous frame's pending detection before it
ever fired. Detection only ever ran once scrubbing/playback actually
stopped and stayed idle past 150ms - i.e. never during continuous
playback, exactly the reported symptom.

**Fix: replaced the debounce with a single-in-flight, chase-the-latest-
frame design** (`_request_detection`/`_launch_detection`, `mountnav.
viewer.timeline_screen`). At most one detection thread runs at a time; if
one's already running when a new frame renders, the new frame's index is
just remembered (`_latest_wanted_idx`) and picked up the instant the
current one finishes (`_poll()`'s `detect_done`/`detect_error` handling).
This self-throttles to whatever the detector can actually keep up with -
every frame for a fast one, only the newest frame for a slow one - with no
arbitrary timeout to tune, and it's strictly better for scrubbing too (a
paused frame's prediction now appears immediately instead of after a
150ms wait). No new dependency, no new thread-safety surface - same
queue+poll pattern already in use, just a different trigger policy.

**Verified live, not just by re-reading the logic:** applied an HSV
detector, started Play, and confirmed 22 distinct frame indices actually
received real (not stale/cached-only) detections during a single ~1.2s
playback burst (idx 0 -> 73) - real evidence detection is running
continuously during playback now, not just once per pause. 93/93 tests
still pass (no test coverage added specifically for this - it's a Tk
timing/threading interaction, exercised via the same live playback
smoke-test method as the rest of this tool, not a unit-testable pure
function).

### That fix was incomplete - real DINO still didn't show live, second bug found
User tried it for real: "doesn't seem like it started to work live." The
first fix's live test only used `HsvRingDetector` (near-instant, <1ms) -
re-tested with the real `DinoRingDetector` (GPU, ~10-30ms/frame in this
UI's actual per-call overhead) and found the overlay still never updated
during playback, despite detection genuinely running: 44 real results
computed over one 5s playback burst, `canvas._pred` changed **zero**
times. Root cause: `_apply_perception`'s staleness guard was
`key != (self._detector_epoch, self.idx)` - it discarded any result that
didn't match the *exact* frame currently on screen. During continuous
playback the displayed frame has essentially always advanced by the time
even a fast detection completes, so every result was "stale" by this
check and got silently thrown away - the chase-the-latest-frame fix above
made detection *run* continuously, but nothing it produced was ever
allowed to actually show.

**Fix:** dropped the frame-index half of the check, keeping only
`key[0] != self._detector_epoch` (still discard a result from a since-
replaced detector - that one's a real correctness issue, not a staleness
nitpick). A same-epoch prediction lagging the display by a frame or two
during smooth playback is what "live" is supposed to look like for a
detector slower than the frame rate - exact per-frame accuracy was never
the ask. Re-ran the identical DINO playback test: 31 visible overlay
updates in 5s, all carrying a real detection.

**Lesson, noted for next time:** the first fix's live test used the fast
detector as a stand-in for "a detector," which hid a bug that only shows
up with a slower one - should have tested with the specific detector the
user actually asked about (DINO) the first time, not the cheapest one
available.

### Stratified random-batch sampling - 2026-08-18
User asked directly: "have you introduced smart video slicing to receive
maximum amount of useful frames?" Honest answer at the time: no -
`sample_pool` was plain independent-uniform random. That can (and, over
enough draws, will) clump picks close together in time by chance - at
~50fps capture, several picks landing within a couple seconds of each
other are near-duplicates, wasting labeling effort instead of covering
more of the episode.

**Fix:** `sample_pool` now defaults to `stratified=True` - divides the
pool (already ordered episode-by-episode, frame_idx ascending within each
- see `build_pool`) into `n` roughly equal contiguous chunks and picks one
random element per chunk, guaranteeing spread instead of hoping for it.
`stratified=False` keeps the old plain-random behavior available. No
picker.py change needed - `PickerScreen._start_random_batch` already just
calls `sample_pool(pool, n)`, so it picked up the new default for free.

Verified against the real pool (20 episodes, 52,586 unlabeled frames): a
50-frame draw landed in every episode, worst-case gap between two picks in
the same episode was 110 frames (~2s at ~50fps), most gaps in the
hundreds-to-thousands range. 97/97 tests pass (`tests/
test_viewer_sampling.py` extended with stratified-spread, default-is-
stratified, and n<=0 coverage).

### Picker checkboxes invisible on Linux/GTK - "black on black" - 2026-08-18
User: "make checks more visible, they are black on black background,
maybe thats fedora themes." Real cause, not actually Fedora-specific:
`tk.Checkbutton`'s indicator glyph is drawn by the native GTK theme engine
on Linux, and `selectcolor`/`fg` frequently can't override that native
rendering - a known, long-standing Tk annoyance, not something specific
to this app's dark palette or this user's distro.

**Fix:** replaced `tk.Checkbutton` in `picker.py` with `_CheckToggle` - a
plain clickable `Label` showing `[x]`/`[ ]` as literal text, colored
directly (`_ACCENT` green when checked, `_FG_DIM` gray when unchecked) -
no native indicator involved at all, so no theme engine can override it.
ASCII text, not a unicode checkbox glyph, to avoid any font-availability
risk. No Tk variable trace to stay in sync with "Select all"/"Deselect
all" (a trace callback would try to reconfigure an already-destroyed
Label after the next `refresh()` rebuilds every row, since the underlying
`BooleanVar`s persist across refreshes but the widgets don't) - callers
that mutate the variable directly now call `.render()` explicitly instead
(`PickerScreen._set_all`). Verified live: click-to-toggle, Select
all/Deselect all, and refresh all update the visible glyph and color
correctly, in sync with the underlying `BooleanVar` state. 97/97 tests
still pass (no new tests - this is a rendering/color fix, not new
logic).

---

## Re-tuned with 5x the label data - 2026-08-18

User labeled 400 new frames with the merged labeler. Real jump: 98 ->
**493 labels total**, no-ring 8 -> **56** (across 16 episodes, not
clustered in 1-2), gold 20 -> **45**, spanning **17 episodes** instead of
3. This is the first time the false-positive sweep has had enough data to
actually trust, not just the best available.

- Refit centroids (`fit_dino_centroids.py`, now 353 positive / 25,357
  negative patch embeddings from 45 gold frames, up from 164/11,267).
- Re-swept (`sweep_dino_thresholds.py`) - a real, smooth precision/recall
  curve is visible now, not noise: `fp_rate` 1.00 / 0.88 / 0.54 / 0.29 /
  0.11 at `score_threshold` 0.0 / 0.15 / 0.20 / 0.25 / 0.30, missing 0 / 1
  / 6 / 13 / 21 of 45 gold detections respectively. **Set
  `DEFAULT_SCORE_THRESHOLD = 0.20`** (was 0.15) - a real fp_rate cut
  (~1.00 -> 0.54) for a cheap recall cost (13%), not just the "free, zero-
  cost" pick the thin n=8 data could only support before.
  `region_threshold` re-checked, still 0.25 - same tradeoff shape as
  before, no change.
- Re-tried blue-ring-as-hard-negative with the much larger blue set (392,
  up from 70): genuinely conclusive this time, and the answer is mixed,
  not a clean win. At the high-recall end it's a real small improvement
  (fp_rate 0.54 -> 0.50 at ~87% recall, score_threshold 0.20 -> 0.15).
  At the aggressive/low-recall end it's actually *worse* than the plain
  fit (e.g. ~45-55% recall: plain interpolates to roughly fp≈0.13, blue-
  neg measures 0.21) - the two curves cross rather than one dominating.
  Not adopted as the shipped centroid default; `--include-blue-as-
  negative` stays available for whoever wants that specific tradeoff.
- Confirmed end-to-end via `scripts/replay.py` on `run1` (not just the
  sweep script): mean_error_px=60.8, n_missed=1/12, consistent with the
  aggregate sweep.

**Read on the bigger picture:** false positives are measurably, genuinely
better now (real evidence, not a guess) - but the structural ceiling
described in the 2026-08-16 entry is unchanged: even the most aggressive
setting swept (0.30) only gets fp_rate to 0.11 by giving up nearly half of
all real detections. Nearest-centroid still can't get both good precision
*and* good recall at once. With 353 positive / 25k+ negative patch
embeddings and explicit no-ring image-level examples now available, a
real trained head (linear/MLP probe on frozen DINOv2 features) is
substantially better-supported by data than it was at n=20 gold labels -
this is the natural next step, not another threshold sweep.

---

## Trained head: first real result beats nearest-centroid - 2026-08-18

User: "start on the trained head." Built `mountnav.perception.trained_head`
(`LinearHead`/`MlpHead` - plain PyTorch, not scikit-learn, since torch is
already a dependency and it keeps the door open to an MLP without a
second training-loop implementation; `TrainedHeadDetector`,
`save_head`/`load_head`) and `scripts/train_dino_head.py`.

### Refactor first: shared localization, not a second copy
`dino_head.score_patches` did two jobs at once - compute the nearest-
centroid score, then flood-fill/extent/position localization. Split into
`localize_from_scores(score, gh, gw, w, h, score_threshold,
region_threshold)` (pure, score-source-agnostic) + `score_patches` as a
thin wrapper computing the centroid-diff score and calling it.
`TrainedHeadDetector` calls `localize_from_scores` directly with
`sigmoid(head(patch))` as the score - same downstream logic, not a fork.
Confirmed behavior-preserving: all of `tests/test_dino_head.py` passed
unchanged after the refactor, no test edits needed.

### Held out by episode, not frame - and had to pick which ones carefully
`HOLDOUT_EPISODES = {run5, run10, run15, run20}` - PROJECT.md's own stated
methodology (hold out a *course*, frames within a run are near-duplicates
and inflate metrics). Real constraint: gold labels are heavily
concentrated (run1: 12, run18: 17 - together 29 of all 45 gold labels).
Held out 4 *other* episodes with decent-but-not-dominant coverage instead
(10 gold / 20 no-ring combined) so training doesn't lose a third of its
already-thin positive signal. Provisional, not permanent - revisit once
gold labels are less concentrated.

### Training data: the no-ring class nearest-centroid's fit never used at the patch level
Gold labels -> positive/negative patches via `classify_patches_by_bbox`
(same as `fit_dino_centroids.py`). No-ring labels -> *every* patch in the
frame is negative - 234 positive / 40,525 negative patches available from
training episodes alone. Subsampled negatives to 30:1 against positives
(7,020 kept) rather than using the raw ~173:1 imbalance directly as a
`pos_weight` - better-conditioned optimization for this little data,
standard practice at this imbalance level. `BCEWithLogitsLoss` with
`pos_weight` matching the post-subsample ratio, Adam, 200 epochs,
weight_decay=1e-4. Trained in seconds on GPU.

### First result: real, but the initial threshold sweep range was wrong
`--score-thresholds 0.3...0.8` showed fp_rate stuck at ~1.0 the whole
range and identical position/size numbers across it - looked broken.
Checked score distributions directly on a holdout no-ring frame before
concluding anything: most patches score very low (median 0.005) but
occasional confident spikes (max 0.99) appear even on frames with no
ring - the swept range simply never got high enough to exclude them.
Added `--eval-only` to the training script (load an already-trained head,
skip training, just re-sweep - cheap to explore thresholds without
retraining every time) and swept up to 0.999.

### Real result, held-out episodes, never seen during training:
| score_th | region_th | recall | fp_rate | mean pos | median pos | mean\|size\| |
|---|---|---|---|---|---|---|
| 0.90 | 0.95 | 100% | 0.75 | 41.1 | 21.4 | 40.7 |
| 0.95 | 0.95 | 90% | 0.50 | 31.0 | 21.0 | 43.1 |
| 0.98 | 0.95 | 80% | 0.30 | 29.5 | 19.6 | 45.7 |

`region_threshold` swept 0.4->0.99: same U-shape as `DinoRingDetector`'s
region_threshold sweep - size error keeps improving with a stricter
threshold, position error gets worse past ~0.95 (over-shrinking excludes
real rim patches). **0.95 balances both.**

**Beats nearest-centroid at matched recall, on both axes that matter:**
at ~80% recall, nearest-centroid interpolates to roughly fp_rate≈0.13-0.4
depending on exact recall point with median position 36-47px; the trained
head gets fp_rate 0.30 with median position 19.6-23.2px - genuinely
better precision *and* better localization, not a tradeoff between them.
Size error is the one metric that's *worse* than nearest-centroid (45.7px
vs. ~27-42px) - plausible explanation: the classifier was trained purely
for patch-level positive/negative separation, never explicitly for
"produce a spatially smooth score field the flood-fill can extend
correctly through" - not investigated further yet.

Set `DEFAULT_SCORE_THRESHOLD = 0.98`, `DEFAULT_REGION_THRESHOLD = 0.95` in
`trained_head.py` - favors precision over recall deliberately (missed
detections degrade gracefully via the tracker's D4 extrapolation; a
confident false positive doesn't - same reasoning already applied to
`DinoRingDetector`'s threshold choice). n=10 gold / 20 no-ring holdout is
still thin - a real result, not a fully validated benchmark.

### Wired into the real tools, not just the sweep script
`scripts/replay.py --dino-head <path>` (`TrainedHeadDetector`, alongside
`--hsv-lower`/`--dino-centroids`) and `mountnav.viewer.detector_config`
(third detector kind, "trained", in the timeline screen's live panel).
Confirmed end-to-end on `run5` (holdout episode) via the real
`replay.py` pipeline: mean_error_px=20.9, n_missed=0/6,
false_positive_rate=0.57 (4/7) - consistent with the aggregate sweep
given the much smaller per-episode n. Live-tested in the merged
viewer: applied the trained detector, pressed Play, confirmed 26 visible
prediction updates over a 4s playback burst - live detection (the
2026-08-17 fix) works for this detector kind too, not just DINO/HSV.

104/104 tests pass (7 new: `tests/test_trained_head.py` - `LinearHead`/
`MlpHead` forward-pass shapes, save/load round-trips including a real bug
caught and fixed - `load_head` wasn't persisting `MlpHead`'s `hidden`
size, always reconstructing with the default regardless of what was
actually trained - plus `localize_from_scores` exercised directly with a
synthetic score array).

## Trained head size error fixed: decoupled size threshold - 2026-08-21

User: "where can we go further on the trained head? prediction size is
the real issue currently." Ran the `region_threshold` sweep first
(`--eval-only`, wider range 0.5->0.99): a real U-shape, same as the
2026-08-18 entry describes, but no single value serves both metrics -
size error keeps improving all the way to 0.99 (29.1px) while position
error gets sharply worse past ~0.95 (mean 29.5px -> 52.2px, median 19.6px
-> 36.2px). The shipped default (0.95) already sits at the position-error
minimum, so retuning this one knob only trades position accuracy for size
accuracy, not a free win.

### Diagnosis: the sigmoid score field is saturated
Checked real score distributions on true rim patches from 5 holdout gold
frames before assuming anything: median score 0.995, p75 0.999 - but 25%
of rim patches (occluded/partial-rim ones) score under 0.92, some as low
as 0.02. The sigmoid squashes almost the entire "yes, ring" range into
[0.9, 1.0]. That explains both symptoms from one cause: a loose threshold
lets ambiguous background patches bleed into the region (size
overestimated, echoes the 2026-08-08 "overflowing outward" bug in
`DinoRingDetector`'s early tuning); a strict threshold keeps only the
highest-confidence core, so the region shrinks to a noisy few-patch
cluster and the centroid destabilizes (echoes the 2026-08-08 "sits on rim
edge" bug). One threshold can't hit both targets because it's answering
two different questions.

Tested (not assumed) whether a monotonic reparametrization could help -
ran the same sweep in raw pre-sigmoid logit space instead of post-sigmoid
probability. Reproduced the *exact same* curve (region_th=3.0 logits ~
mean_pos 30.6/median 19.6/size 43.0, matching sigmoid region_th=0.94
almost exactly) - expected in hindsight, since flood-fill only depends on
rank order and sigmoid is monotonic, but worth confirming empirically
rather than chasing a dead end.

### Fix: a third, separate threshold for size only
Added `size_threshold` (optional, default `None`) to
`localize_from_scores` - the region still grows via `region_threshold`
(so position, which uses the whole region's centroid, is untouched), but
the size extent is computed from only the subset of that region scoring
above the stricter `size_threshold`, falling back to the full region if
nothing qualifies. `DinoRingDetector` passes `None` (unaffected, cosine-
difference score field is smooth and was never observed to need this -
`score_patches`'s tests still pass unchanged).

Swept against the 4 held-out episodes at the shipped `region_threshold=
0.95`: size error dropped from 45.7px to a stable 28.7-31.5px across the
whole `size_threshold in [0.985, 0.998]` range - not a knife-edge fluke.
Position (29.5px mean / 19.6px median) and fp_rate (0.30) both completely
unchanged, since they never depended on this threshold. **Set
`DEFAULT_SIZE_THRESHOLD = 0.995`** in `trained_head.py` (middle of the
stable range). Trained head's size accuracy is now *better* than
`DinoRingDetector`'s (28.7-31.5px vs. ~27-42px) rather than the one
metric it lost on.

Wired through: `TrainedHeadDetector.__init__`/`.detect()`,
`scripts/replay.py --head-size-threshold`, the viewer's `detector_config`
panel (third field for the "trained" kind), `scripts/
train_dino_head.py`'s `--eval-only` sweep (`--size-thresholds`, now a 3D
sweep). 107/107 tests pass (3 new in `test_trained_head.py`: shrinks
extent without moving position, falls back to the full region when
nothing clears the stricter bar, default ordering sanity check).

## MlpHead tried, real negative result - not adopted - 2026-08-21

User: "try mlp head." Trained `MlpHead` (`--kind mlp`) at hidden=32 and
hidden=8, evaluated against the same 4 held-out episodes and the same
`LinearHead`-matched operating points (`score_threshold=0.98`,
`region_threshold=0.95`, `size_threshold=0.995`) for a fair comparison,
not just eyeballing different rows of a sweep table.

At the linear head's own shipped operating point (fp_rate=0.30, 2/10
gold missed), both MLP variants are worse on position, not better:

| head | mean pos | median pos | mean\|size\| |
|---|---|---|---|
| LinearHead (shipped) | 29.5 | 19.6 | 30.5 |
| MlpHead, hidden=32 | 43.7 | 25.7 | 28.3 |
| MlpHead, hidden=8 | 39.6 | 22.2 | 27.0 |

Consistent across both hidden sizes and across other threshold rows in
the sweep, not a one-row fluke. Size accuracy is roughly a wash (MLP
occasionally slightly better), but position is clearly worse both times.
Plausible cause: with only ~350 positive training patches, the MLP's
extra capacity doesn't fix an underfitting problem (`LinearHead` was
already at train_acc 0.995, i.e. not underfitting) - it just has more
freedom to fit training-set idiosyncrasies that don't generalize as
cleanly as the simpler linear decision boundary does. Matches the
module's own docstring caveat on `MlpHead` ("only worth reaching for if
`LinearHead` measurably underfits, checked via held-out eval, not
assumed to be needed").

**Not adopted** - `dino_head_linear.pt`/`LinearHead` stays the shipped
default, nothing in `trained_head.py` or `train_dino_head.py`'s defaults
changed. Experiment checkpoints were written to a scratch path, not
`data/labels/`. Worth revisiting once there's meaningfully more gold
label data (the user started a new labeling pass alongside this) - an
MLP might earn its capacity once there's enough data that `LinearHead`
starts to actually underfit, which it doesn't yet.

## Retrained on 873 labels (up from 493) - real threshold shift, not a regression - 2026-08-21

User labeled 370 more frames across every episode except `run_control`:
493 -> 873 total labels, gold 45 -> 82, blue 392 -> 689, no-ring 56 -> 102.
Real qualitative improvement, not just more of the same: gold labels went
from concentrated almost entirely in `run1`/`run18` (29/45 = 64%) to
spread across 14 episodes (44/82 = 54%, and the previously gold-empty
`run3`/`run4` now have 2 each). `HOLDOUT_EPISODES` (`run5`/`run10`/
`run15`/`run20`) kept unchanged - no reason to churn a working split,
and it now carries 19 gold / 28 no-ring, a far more trustworthy holdout
than the previous n=10/20.

### Trained head retrained
`LinearHead` retrained on the larger set (475 positive / 78,123 negative
patches available, same 30:1 subsample ratio). Re-swept `score_threshold`
against the bigger holdout: at the old shipped default (0.98), fp_rate
*improved* to 0.21, but recall dropped hard - 8/19 missed (~58%, down
from ~80% on the old n=10 holdout). Not a retraining regression - it's
the larger, more representative holdout surfacing real hard cases the
tiny n=10 sample never had a chance to include. Re-swept a finer
`score_threshold` range (0.90-0.98) to find the new right balance:

| score_th | recall | fp_rate | mean pos | median pos | mean\|size\| |
|---|---|---|---|---|---|
| 0.94 | 79% (15/19) | 0.46 | 36.6 | 23.5 | 21.9 |
| 0.96 | 74% (14/19) | 0.32 | 27.5 | 22.1 | 21.0 |
| 0.97 | 63% (12/19) | 0.29 | 22.9 | 20.7 | 22.0 |
| 0.98 (old default) | 58% (11/19) | 0.21 | 19.8 | 20.6 | 23.8 |

**Set `DEFAULT_SCORE_THRESHOLD = 0.96`** (down from 0.98) - closest match
to the old fp_rate≈0.30 target while keeping recall closer to the
previous ~80% ballpark than 0.97/0.98 do. `region_threshold` re-checked
at 0.85/0.90/0.95 with `size_threshold` fixed at 0.995: 0.90 gives
slightly better position (24.1/17.0px vs 0.95's 27.5/22.1px) but worse
size (~27px vs 21-25.8px) - kept `region_threshold=0.95` to preserve the
2026-08-21 size-accuracy fix rather than trade it back away. Size
accuracy itself also improved with more training data regardless of
threshold choice (21-22px vs the previous 28.7-31.5px).

Confirmed end-to-end via `replay.py --labels` on holdout `run5` (now 12
gold / 11 no-ring labels, up from 6/7): mean_error_px=26.0, n_missed=1/12,
fp_rate=0.55 (6/11) - consistent with the aggregate sweep numbers
(mean_pos=27.5 across all 4 holdout episodes). 107/107 tests pass
(nothing added - the retrain only changes a checkpoint file and one
module constant, no new logic).

### Nearest-centroid baseline refit too, for a current comparison
Refit `DinoRingDetector`'s centroids on the same 873 labels (`scripts/
fit_dino_centroids.py` - 633 positive / 46,199 negative patches) and
re-swept `score_threshold` (`scripts/sweep_dino_thresholds.py`, same
non-held-out methodology as always used for this detector) purely to
keep the documented comparison current - not retuning `DinoRingDetector`
itself, it's not the active detector. The bigger, more representative
no-ring set shows its structural ceiling is worse than previously
measured: fp_rate 0.69 at the old shipped default (was 0.54 on the
smaller set), and even the most aggressive swept value (0.30) still
costs ~45% of detections for fp_rate 0.15 - consistent with the
2026-08-18 estimate ("~47%"), just measured on better data now.
`DinoRingDetector.DEFAULT_SCORE_THRESHOLD` (0.20) left unchanged.

## First live-control build: Phase 7 brought forward - 2026-08-21

User: "at this point i consider the ring detector plausible, i would like
to test it out in real game" - implement mouse-movement steering off the
trained head, speed/abilities managed by the user, RMB held by the user
throughout (steering fully on the model), toggled by F3. This is
PROJECT.md's Phase 7 (originally scoped for well after Phases 6/8/9),
brought forward early at the user's explicit request now that the
detector itself is trusted enough to try live - the code below is scoped
narrowly to exactly what was asked, not the full Phase 7 plan.

### Reused, not rebuilt
`scripts/diagnostics/calibrate_input.py` (2026-08, D8) had already solved
the hard parts: confirmed `evdev.UInput` synthetic mouse input is read by
WoW identically to real input (Wine/Proton, GNOME Wayland), confirmed the
Warden-visibility reasoning for why that's safe here specifically, and
measured a real, rate-independent calibration constant - 0.1253°/count
(7.98 counts/degree) for yaw, confirmed at two very different injection
speeds. `mountnav.recorder.session.record_episode`'s capture->decode loop
(grab, compare timestamps to detect a genuinely new frame, `decode_strip`,
crop `F.BLOCK_PX` off the top) is the exact same shape the live loop
needs, just swapping "write to disk" for "detect/track/steer/inject."
`TrainedHeadDetector`/`Tracker`/`PurePursuit` are used completely
unmodified - this is the same `Detector -> Tracker -> PurePursuit ->
Actuator` tick contract `scripts/replay.py` already runs offline (§5.1/
§5.2), just against a live capture and a real actuator instead of a
recorded episode and `LoggingActuator`.

### Built
- `mountnav.actuation.uinput_actuator.UInputActuator` - the first real
  `Actuator`. Converts `Action.dyaw`/`dpitch` (deg/s) into integer
  `REL_X`/`REL_Y` counts using the measured 0.1253°/count constant,
  tracking wall-clock dt between `send()` calls itself (the `Actuator`
  interface carries no timestamp). Only ever injects relative motion -
  never touches any button, so it can compose with the user's own
  physically-held RMB (two evdev devices merging at the compositor's
  logical pointer, same as calibrate_input.py's own synthetic-RMB +
  synthetic-motion combination already proved works) without any risk of
  leaving RMB "stuck." A real correctness bug avoided up front, not found
  after: naively truncating each tick's fractional count to an integer
  would silently drop any sustained command under ~1 count/tick (a slow
  but real turn command could truncate to 0 forever) - `_rate_to_counts`
  carries the fractional remainder across ticks so small commands still
  accumulate into real motion. Tested directly (5 tests,
  `tests/test_uinput_actuator.py`) since it's pure math; the device I/O
  itself was smoke-tested the same way calibrate_input.py's was
  (construct-and-close, confirms `/dev/uinput` permissions, no real
  injection) rather than unit-tested.
- `mountnav.actuation.live_input.LiveInputMonitor` - background evdev
  listener (same device-discovery pattern as `mountnav.recorder.
  input_capture.InputReader`, stripped to two signals) for the toggle
  key's down-edge (arm/disarm) and RMB's real hold state - a sanity check
  the user really is holding RMB, since dyaw/dpitch are meaningless
  without it (WoW only pans the camera otherwise). Warns, doesn't block,
  if armed while RMB isn't detected as held.
- `scripts/live_control.py` - the live loop itself. Starts disarmed;
  toggled by F3 (`--toggle-key`, any evdev key name). Deliberately
  single-threaded/synchronous rather than PROJECT.md D2's real two-thread
  async design - D2 exists to stop a *slow* detector blocking a live
  loop, and the original motivation (CPU DINOv2, ~900-1100ms/frame) does
  not apply to the trained head on this machine's GPU (~10ms/frame,
  2026-08-08) - logged as a deliberate simplification to revisit if real
  testing shows tick rate is actually a problem, not silently scoped down.
  While disarmed the loop still runs end-to-end every tick (capture,
  detect, track, steer, and *still* calls `actuator.send()` with a
  zeroed action) rather than skipping actuator calls - this keeps
  `UInputActuator`'s internal dt tracking continuous, so arming doesn't
  produce one big injected jump from a stale timestamp. `--dry-run` swaps
  in `LoggingActuator` for testing the loop without any real injection.

### Left honestly unverified: pitch sign
Yaw's sign was empirically confirmed end-to-end back in the V7
calibration work (positive `REL_X` -> positive/clockwise `facing` delta,
matching `PurePursuit`'s `u>0` -> positive `dyaw` convention). Pitch was
never separately measured - no telemetry ground truth exists for it
(`GetUnitPitch` removed client-side in 7.1) - and whether positive
`dpitch` should map to positive or negative `REL_Y` depends on the
in-game mouse-invert setting, which isn't something code can check.
Shipped a geometrically-reasoned default (un-inverted) behind
`--pitch-sign {1,-1}`, documented prominently in both the module and
script docstrings and the runtime SAFETY notes, rather than either
guessing silently or blocking the whole feature on a measurement that
needs the user present and watching the camera. First live test should
isolate/verify this before trusting closed-loop control near terrain.

112/112 tests passing (5 new). Not committed yet.

### Bug found on first real run: mouse never moved, no errors anywhere
User ran it against the live game: clean startup log, F3 armed
successfully (tracker state printed VISIBLE, so detection was working),
but the mouse never actually moved at all. Root cause: `UInputActuator`'s
virtual device declared *only* `{EV_REL: [REL_X, REL_Y]}` - no `EV_KEY`
capabilities at all - unlike `calibrate_input.py`'s already-proven-working
device, which declares `BTN_LEFT`/`BTN_RIGHT` too (even though it only
ever writes `BTN_RIGHT`). A relative-motion device with *zero* buttons can
fail udev's `ID_INPUT_MOUSE` classification, so libinput never creates a
pointer for it - every `REL_X`/`REL_Y` event goes nowhere, silently, no
exception anywhere in the stack, exactly matching what was observed.
Fixed by matching calibrate_input.py's exact capability set
(`BTN_LEFT`/`BTN_RIGHT` declared, never written to - declaring a
capability isn't the same as sending that event, so "never touches any
button" still holds behaviorally). Also added the same 0.5s post-
construction settle delay `calibrate_input.py` already uses (let udev/the
compositor notice the new device) - not confirmed to be the actual cause
here, but cheap and matches the one precedent that's known to work rather
than leaving an unexplained difference in place. 112/112 tests still pass
(the fix doesn't touch `_rate_to_counts`, only device construction).
Not yet re-tested against the live game.

### Second live report: direction correct, steering too slow to converge
User re-tested after the udev fix: mouse now moves, in the correct
direction, but too slowly to actually reach the required heading before
the character passes a checkpoint - "if it has limitations for the
amount of movement, those limitations should be raised higher." The real
limitation is `PurePursuit`'s `k_p=30.0`/`k_lead=1.0` - `_rate_to_counts`
itself has no cap, it's a straight multiply.

Raised `scripts/live_control.py`'s own `--k-p`/`--k-lead` CLI *defaults*
only (90.0/3.0, a 3x bump) - deliberately not `PurePursuit`'s class
default or `replay.py`'s own `--k-p`/`--k-lead` defaults, both of which
also serve as the offline-scoring baseline compared against real human
runs (`scripts/test_pursuit.py`, `replay.py`'s steering-agreement RMSE) -
changing those would silently move an unrelated, already-established
comparison point. This keeps the blast radius to exactly the live-control
script being iterated on.

3x is an untuned first guess, not a measurement - flagged as such in the
new default's own help text. Also added a periodic status line
(`--status-interval-s`, default 1s) printing tick rate, commanded dyaw/
dpitch, and `UInputActuator`'s actual injected counts
(`last_injected`/`last_dt`, new public attributes added for exactly this)
- so the next report can distinguish "gain is still too low" from "tick
rate is the real bottleneck" (screen capture + DINOv2 + Python overhead
in the live path could plausibly be slower than replay's offline ~10ms/
frame GPU number) from "WoW's own skyriding turn-rate cap is the actual
ceiling" (noted as a real possibility, never investigated, in `pursuit.
py`'s own docstring since Phase 3) - measuring instead of guessing again
if raising the gain alone doesn't fully fix it. 112/112 tests still pass
(no logic changed, just defaults + diagnostics). Not yet re-tested live.

## YOLO comparison, at supervisor's direction - 2026-08-21
Development shift, not a continuation of the live-control tuning above:
supervisor wants a YOLO detector tried against the exact same manual
labels the DINO trained head uses, so the two can be compared honestly
rather than assumed. Added:

- `scripts/prepare_yolo_dataset.py`: builds an Ultralytics-format dataset
  (`data/yolo/`, gitignored - regenerable) from `ring_bboxes.json` -
  single class `gold_ring`, split by the *exact same* `HOLDOUT_EPISODES`
  as `train_dino_head.py` (val = holdout) so the two detectors' held-out
  numbers sit on the same episodes. No-ring frames -> background images
  (empty label). Blue (next-checkpoint) frames excluded by default,
  mirroring `train_dino_head.py`'s own default (a blue label contributes
  nothing there unless `--include-blue-as-negative`) -
  `--include-blue-as-background` available if that's worth revisiting.
- `scripts/train_yolo.py`: fine-tunes `yolov8n.pt` (nano - ~130 positive
  training images is squarely "don't hand it more capacity than it can
  support" territory, same reasoning that picked `LinearHead` over
  `MlpHead`), then runs a holdout evaluation using the *same metric
  definitions* as `train_dino_head.py`'s table (mean/median position
  error px, mean size error px, n_missed, fp_rate) so the numbers are
  directly comparable, not eyeballed. Only one sweep axis (confidence
  threshold on the top box) vs. DINO's three (score/region/size) - YOLO
  regresses a box directly, no flood-fill localization step needed.
- `src/mountnav/perception/yolo_head.py`: `YoloRingDetector`, same
  `Detector` protocol and `target_uv`/`target_scale` conventions as the
  DINO detectors - drop-in for `Tracker`/`PurePursuit`.
- Wired into `label_view.py`'s detector config panel (`detector_config.
  py`): `"yolo"` kind, weights-path + conf-threshold fields, same
  main-thread-config/background-thread-build split as the other kinds.
- `ultralytics>=8.4` added to `pyproject.toml`. Installing it pulled in
  GUI `opencv-python` alongside the project's already-pinned
  `opencv-python-headless`, both writing into the same `cv2/` package dir
  - a real conflict (silently made whichever installed last "win" on
  disk). Fixed by uninstalling the GUI variant and force-reinstalling
  headless clean. `.gitignore` gained `data/yolo/`, `runs/` (ultralytics'
  own training-output dir), and root-level `/*.pt` (auto-downloaded base
  checkpoints - scoped to repo-root only so it doesn't shadow
  `data/labels/*.pt`, which is tracked).

First real run, 100 epochs, GPU (~2-3s/epoch): holdout eval against the
same 27 gold / 39 no-ring holdout labels `train_dino_head.py` uses -

    conf_th  mean_pos  median_pos  mean_size  n_missed  fp_rate
       0.10      75.9         6.5        5.6         6     0.15
       0.25      70.1         6.2        4.4         7     0.08
       0.40      43.9         4.9        4.2        10     0.05
       0.50      46.5         5.4        4.4        11     0.05

vs. the DINO trained head's current numbers at its own best operating
point (score_th=0.96): fp_rate 0.32, ~74% recall, mean/median position
27.5/22.1px, size 21.0px (against a smaller, 19-gold holdout at the time
that table was built; the holdout has since grown to 27 gold as more
runs got labeled). At YOLO's conf_th=0.25 (7/27 missed = 74% recall,
matching DINO's recall almost exactly): fp_rate less than half (0.08 vs
0.32), median position 6.2px vs 22.1px (~3.5x tighter), size error 4.4px
vs 21.0px (~5x tighter). Steady-state inference measured at 4.4ms/frame
(GPU) vs DINO's measured ~10ms/frame - also faster, not just more
accurate here.

One real caveat, not glossed over: YOLO's *mean* position error (70.1px)
is far higher than its *median* (6.2px) - DINO's mean/median are much
closer together (27.5/22.1). That gap means a handful of holdout frames
get a badly-wrong detection (probably a confident false-positive-shaped
box on background clutter) while most are very tight - worth digging into
before calling this a clean win, not just reporting the median. Recall is
also still capped similarly to DINO's (both miss roughly a quarter of
holdout golds) - a difference in *how wrong the misses/wrong ones are*,
not yet a difference in *whether it detects at all*.

Not yet swept further (hyperparameters, more epochs, `yolov8s`/other base
sizes) or tested live. Training run: `runs/detect/runs/yolo_ring/train/`
(gitignored; the doubled `runs/` in the path is a one-off from the first
invocation passing `--project runs/yolo_ring` against ultralytics' own
`runs_dir` setting, which already anchors at this repo's `runs/` -
`train_yolo.py`'s default is now just `yolo_ring`, so future runs land at
`runs/detect/yolo_ring/<name>/` without the duplication).

## Found and fixed: gold/blue split was a sampling bug, not a real ring color - 2026-08-21
User added many more labels and asked to redo the YOLO/DINO comparison on
the full set. Rebuilding the YOLO dataset only produced 368 usable images
out of 1580 total labels - user immediately flagged this as wrong ("i was
labeling all the images as current checkpoint or missing, what is
happening here?"). Investigated instead of assuming either side was
right: pulled real crops from both the "gold" (hue <40) and "blue" (hue
60-130) hue clusters and looked at them directly. **All of them show the
same gold-rimmed ring** - the hue split has never tracked ring color at
all. Root cause: `sample_rim_hsv()` (`src/mountnav/viewer/rim_color.py`)
excludes a small central square as "hollow interior" then picks the most
*saturated* pixels in what's left as the rim color - but every ring's
interior has a bright, saturated teal/cyan glow effect that often extends
past that small excluded square, and that glow is frequently more
saturated than the semi-translucent gold rim itself (especially against
dim backgrounds) - so the sampler was grabbing glow color, not rim color,
on a majority of frames. The "clean bimodal split" the original
2026-08-16 `GOLD_HUE_MAX=40.0` default was tuned against was real, but it
reflected "did the sampler grab glow or rim," never "which ring is this."

This means **every gold/blue filter across the whole perception pipeline
has been silently discarding real positive labels since 2026-08-16** -
`gold_only_labels()`, `build_training_patches()`'s `is_gold` branch, both
`prepare_yolo_dataset.py` and `train_yolo.py`'s holdout filtering, the
`fit_dino_centroids.py --include-blue-as-negative` flag, and the
timeline viewer's gold/blue GT overlay coloring. Confirmed with the user
there's no second ring color to preserve (every bbox label is the current
checkpoint) and removed the whole split rather than patching the
sampler: `GOLD_HUE_MAX`/`gold_only_labels()` deleted from `dino_head.py`,
every call site (`train_dino_head.py`, `prepare_yolo_dataset.py`,
`train_yolo.py`, `replay.py`, `view_episode.py`, `sweep_dino_thresholds.py`,
`fit_dino_centroids.py`, `timeline_screen.py`) updated to treat every
bbox label as positive. `hsv_estimate` stays in the label data (still
useful to eyeball a frame) but nothing filters on it anymore. 111/111
tests pass (1 test for the removed function deleted, not replaced -
there's nothing left to test).

**Real effect: usable positive labels went from ~175 to ~1580 for both
detector families**, and the label set is now episode-diverse instead of
concentrated wherever the sampler happened to land on the rim.

## Full corrected-dataset comparison: 4 experiments, YOLO wins decisively - 2026-08-21
Rebuilt `data/yolo/` (1226 train / 354 val images, up from 368 total) and
retrained everything on the corrected labels, per the user's request to
also "experiment with yolo/dino training to test whether enhancement of
results is possible" - kept every run in its own named directory/file so
they're directly comparable, not overwritten:

- `runs/detect/yolo_ring/nano_full/` - yolov8n, 100 epochs.
- `runs/detect/yolo_ring/small_full/` - yolov8s, 100 epochs (interrupted
  by the user stopping their shell at epoch 51/100 - `results.csv`/
  `last.pt` were intact, so resumed via `YOLO(last.pt).train(resume=True)`
  rather than restarting from scratch; completed cleanly to epoch 100).
- `data/models/dino_linear_full.pt` - `LinearHead` retrained on the full
  set. Default sweep range (0.3-0.8) came back fp_rate=1.00 everywhere -
  the much larger, more diverse positive class (12,833 patches vs. the
  old ~350) shifted the useful threshold range much higher; re-swept
  0.9-0.999 instead.
- `data/models/dino_mlp_full.pt` - `MlpHead` retrained on the full set -
  worth re-trying since the earlier negative result (docs/devlog.md,
  2026-08-21 "MlpHead tried") was measured at only ~350 positive patches;
  now there are 12,833.

Holdout eval, same 310 gold / 44 no-ring labels (episodes run5/10/15/20,
grown from 19/28 - the corrected filter recovers real labels in these
episodes too, not just training ones):

    detector      operating point   recall   fp_rate  mean_pos  median_pos  size
    YOLO nano     conf=0.25         96%      0.09      6.3px     3.7px     3.3px
    YOLO nano     conf=0.50         93%      0.00      4.6px     3.7px     3.1px
    YOLO small    conf=0.25         94.5%    0.02      6.2px     3.4px     3.0px
    YOLO small    conf=0.40         93.9%    0.00      4.9px     3.4px     3.0px
    DINO Linear   score=0.98        68.7%    0.16     50.1px    24.5px    31.8px
    DINO MLP      score=0.98        87.1%    0.18     47.4px    22.3px    29.7px
    DINO MLP      score=0.99        79.7%    0.14     44.0px    21.4px    30.3px

**YOLO wins decisively either size** - roughly 10x tighter position/size
error than DINO at comparable or better recall/fp_rate, and nano is
already excellent (the nano-vs-small gap is minor next to the YOLO-vs-DINO
gap) - plus nano's faster (~4.4ms/frame measured vs. DINO's ~10ms).
**MLP now beats Linear for DINO, reversing the earlier verdict** - real
capacity headroom once there's enough data. **DINO's full-dataset recall
is still below its old flawed-subset number** (68.7-87.1% vs. the old
~74%) even though fp_rate improved - the previously-excluded
glow-contaminated-hue frames appear to be genuinely harder cases (dimmer/
occluded), so the corrected model has to generalize across a broader,
harder distribution than before, not an easier one.

## Consolidated all trained checkpoints into data/models/ - 2026-08-21
User wants to try live control with all 5 trained models themselves, so
needs to switch between them without editing paths across two separate
training-script output locations. Moved/copied every checkpoint into one
flat, gitignored directory with distinct names: `dino_linear_smallset.pt`
(the original, pre-fix small-subset training - kept as a reference point,
not deleted), `dino_linear_full.pt`, `dino_mlp_full.pt`,
`yolo_nano_full.pt`, `yolo_small_full.pt` (YOLO copied rather than moved -
the source `runs/detect/yolo_ring/<name>/` directories keep their full
training provenance: `results.csv`, `args.yaml`, loss plots).

`scripts/live_control.py` gained `--detector {trained,yolo}` + `--weights`
(replacing the old `--dino-head`-only, trained-detector-only CLI), now
built via `mountnav.viewer.detector_config.build_detector()` - the exact
same builder `label_view.py`'s detector panel already uses, so live
control and the offline viewer pick models the identical way rather than
two parallel construction paths. `DetectorConfigPanel`'s default paths
(head/yolo browse dialogs, `DEFAULT_HEAD_PATH`) updated to point at
`data/models/` too. 111/111 tests pass; smoke-tested both `--detector
trained` and `--detector yolo` build all the way through to the portal
picker step (real screen-capture interaction needed past that point,
can't automate further).

## Live-control UI, reusing the recorder UI's pattern - 2026-08-21
User wants to try live control with all 5 models themselves, without
retyping the CLI per model. Same actual shape as `mountnav.recorder.ui.
RecorderApp` solved for recording (2026-08-16): connect the expensive
stuff once, then Start/Stop many sessions against it.

First extracted `scripts/live_control.py`'s loop into `mountnav.
actuation.live_session.run_live_control()` - same duplication concern
that motivated `record_episode`'s extraction from `scripts/record.py` -
so the CLI and a new UI share one loop instead of two copies.
`scripts/live_control.py` is now a thin wrapper around it (built/closes
its own `Grabber`/`LiveInputMonitor`/detector/actuator per invocation,
same as before - CLI behavior unchanged, just the loop body moved).

New `mountnav.actuation.ui.LiveControlApp` (`scripts/live_control_ui.py`)
- Connect/Disconnect for `Grabber`+`LiveInputMonitor` (persistent across
sessions, mirrors `RecorderApp`'s `Grabber`+`InputReader`); embeds
`mountnav.viewer.detector_config.DetectorConfigPanel` directly for model
selection - the *same* widget `label_view.py`'s timeline screen uses, not
a reimplementation, so picking a model here is the identical choice
(validated at Start time that the chosen kind is `trained`/`yolo`, since
the panel also offers `none`/`hsv`/`dino` which don't make sense for live
control - left the panel itself untouched rather than restricting it for
one caller). k_p/k_lead/pitch-sign/record-dir/dry-run exposed; toggle key
and counts-per-degree left at their CLI defaults, not exposed, to keep
the interface small. Detector construction and the session loop both run
on a background thread, same `queue.Queue` + `root.after()` poll pattern
as `RecorderApp`.

111/111 tests pass. Constructed and rendered the real Tk window
(`root.update()`) to catch layout errors - no visual screenshot possible
(this is the Wayland/portal-capture machine; X screenshot tools like
`import`/`xdotool` don't see Wayland-native windows, the same restriction
`capture/portal_grab.py` exists to work around).

## Real bug found from a recorded session: "spinning off" on lost detections - 2026-08-21
User: "seems like after detection ring was found, then sent signal to move
mouse and if next frames there are no new detections, old mouse move keeps
being sent resulting in spins off." Investigated the recorded episode
(`data/episodes/live_dino_linear`, `rt=36-38s` requested, found the exact
window by scanning `ticks.jsonl` for `telem.race_time`, not the timeline
UI's frame scrubber - the user flagged its frame-index display gets cut
off/hard to use for this).

**Confirmed with real numbers, `rt=36.58-37.39`:**
```
rt=36.58  normal: uv=(-0.036,-0.001), dyaw=-7.3
rt=36.65  ONE noisy detection: uv jumps to (0.204,0.124) - a huge jump vs.
          the last ~10 ticks sitting near (-0.02,-0.02). Tracker computes
          rate = Δuv/Δt = (3.26, 1.70) uv/s.
rt=36.74  no more detections - tracker extrapolates: uv = last_uv +
          rate·age_s, clamped to [-1,1]
rt=36.85  extrapolated uv already pinned at u=1.0 (screen edge)
rt=37.00-37.31  state=LOST, dyaw FROZEN at 209.8 for 6 straight ticks
          (~650ms), dpitch climbing to 205 - injecting large mouse counts
          every tick with literally nothing detected
rt=37.39  a real detection arrives, snaps back to normal
rt=37.70  DISMOUNTED (plausibly caused by the spin itself)
```
Scanned the whole ~100s episode for `|dyaw|`/`|dpitch| > 100`: **35+
occurrences** - not a fluke, a systemic pattern.

**Root cause, two compounding gaps:** (1) `Tracker.update()`'s rate
estimate is a raw, unbounded one-step finite difference - one noisy/
false-positive detection can produce an implausible "velocity." (2) That
rate gets frozen and reused unchanged for the *entire* extrapolation
window - the extrapolated *position* is clamped to the screen edge, but
the *rate* isn't clamped or decayed, and `PurePursuit.steer()` never
reads `NavTarget.age_ms` at all despite the tracker's own docstring
explicitly designing `age_ms` to be "an input to the policy" (D4).

**Not fixed at the Tracker/PurePursuit level** (both are shared with
offline replay/scoring; more than one reasonable fix exists - decay the
rate, cap pursuit's output, reject implausible jumps - not decided). Per
the user's explicit request while evaluating detector quality in
isolation ("i want to only steer while the actual detection is caught,
so no detection would be no movement... to better understand where it
lacks and whether any of models is good enough"): added
`steer_on_fresh_detection_only` to `mountnav.actuation.live_session.
run_live_control` (default **True**) - only a NavTarget with `age_ms ==
0.0` (this exact tick's real detection) ever drives `pursuit.steer()`;
every extrapolated/stale tick commands zero. The full `target` (including
extrapolation) is still recorded, so nothing is lost for later analysis -
only the *acted-on* steering is gated. `scripts/live_control.py` gained
`--extrapolate-steering` to restore the old behavior; the UI gained a
matching checkbox (checked by default). Also fixed a real gap in the UI's
recorded manifest while touching this code - it wasn't recording the
detector's own thresholds (score/region/size or conf), unlike the CLI.

New `tests/test_live_session.py` (3 tests, real fakes for grabber/
monitor/detector, no mocking framework - same style as `test_loop.py`):
reproduces the exact bug scenario (two detections establishing a big
rate, then silence) and confirms zero command by default, a real nonzero
command with `steer_on_fresh_detection_only=False`, and that normal fresh
detections still steer correctly. 114/114 tests pass.

## FallbackDetector: combine YOLO's precision with the trained head's recall - 2026-08-21
User, after live-testing both: "yolo is very precise, but often can't
find the ring, while trained head is worse in precision and sizes while
providing best overall results - seeing the rings in harder moments...
use yolo when it works, if yolo doesn't find nothing, try to use trained
head." New `mountnav.perception.fallback.FallbackDetector` - generic over
`Detector`, not YOLO/DINO-specific: runs `primary.detect()`, and only if
`target_uv is None`, runs `secondary.detect()` instead. Wraps the combined
latency as one measurement (not just the primary's or just the
secondary's own number). 3 new tests (`tests/test_fallback.py`, fake
detectors, no mocking framework).

Wired into both entry points: `scripts/live_control.py` gained
`--fallback-detector`/`--fallback-weights` (+ mirrored threshold flags,
same shapes as the primary's) - omit for the old single-detector
behavior. `live_control_ui.py` gained a second, optional
`DetectorConfigPanel` labeled "fallback detector" - leaving it at kind
`none` (the default) disables it; any other kind wraps the primary in a
`FallbackDetector`. Both record which fallback (if any) was used into the
episode manifest. 117/117 tests pass.

**Known follow-up, explicitly deferred by the user until after testing
this:** YOLO sometimes locks onto the next/blue checkpoint ring instead
of the current/bigger one when both are visible in frame - a real
multi-detection disambiguation problem (which ring is "the" target when
more than one plausible detection exists), not something
`FallbackDetector` addresses at all (it only ever asks "did the primary
find *something*", not "did it find the *right* something"). Not started.

## UI: auto-suggested recording name + launch-cwd fix - 2026-08-21
Two small additions to `live_control_ui.py`. (1) The record-dir field now
auto-fills as `data/episodes/live_<primary>_<fallback-if-any>_<n>`
(weights filename stems, `n` picked to skip existing dirs) - regenerated
via `trace_add("write", ...)` on both panels' `kind_var`/`head_path_var`/
`yolo_weights_var`, no changes to `DetectorConfigPanel` itself needed.
Only overwrites the field while it still holds the last auto-suggested
value (or is empty) - typing a name of your own stops it from being
clobbered on the next model change (verified directly). (2)
`scripts/live_control_ui.py` now `os.chdir()`s to the repo root as the
first thing in `main()`, before constructing the app - every relative
path the UI touches (`data/models/` browse defaults, the new
`data/episodes/...` auto-suggestion) is repo-root-relative, and launching
from a shortcut/different terminal/cwd would otherwise silently break
them (`mountnav` itself already imports fine from any cwd via its
editable install, so this was the one remaining gap). Deliberately NOT
applied to `scripts/live_control.py`'s CLI - every path there is an
explicit required argument, and forcing repo-root cwd would risk breaking
a legitimate relative-to-caller's-cwd path the user typed themselves.

## Thesis direction settled: chunked action policy (imitation) - 2026-08-22

Development pivots from engineering to the research/novelty part of the
thesis. Timeline driving everything: supervisor show 2026-08-26, real
demo 2026-08-28. Decisions below came out of a long direction discussion
with the user; recorded here because they change what gets built next.

### Live verdict on YOLO, recorded properly: per-frame metrics != task
The 2026-08-21 "YOLO wins decisively" table is real but does not
translate to the live task, per the user's extensive live testing: YOLO
cannot *sustain* a detection across consecutive frames for the required
duration, conflicts badly when 2+ rings are on screen, and fails hardest
in situations absent from the label distribution (most visible on the
never-labeled `run_control`) - it cannot pass a route on its own. The
DINO heads, with much worse per-frame numbers, are more stable live
("seeing the rings in harder moments"). The FallbackDetector combination
(YOLO primary -> trained head) remains the operating setup. Load-bearing
methodological finding: the current holdout evaluation measures
per-frame localization only - nothing measures temporal sustain or
multi-ring disambiguation, which are what completing a race actually
requires. Recordings of the YOLO live failures exist but are noisy; the
user plans a cleaner re-record later, so no temporal metric is being
built against them yet.

### The decision: predict chunks of actions, not per-tick actions
The user's own observation of their flying behavior, formalized: a human
processes a frame, sets a *requirement* (e.g. "ring centered"), then
executes a motor program - a sequence of inputs over the next several
hundred ms - open-loop, until a later frame either satisfies the
requirement (stop, idle) or contradicts it (new program). Perception is
intermittent; action is continuous. Two consequences:
(1) per-tick mouse deltas in recordings are *slices of one motor
program*, not per-tick decisions - "frame at tick t -> delta at tick t"
regression forces the model to learn a mapping the human never computed,
with phase-dependent targets (same visual situation, wildly different
instantaneous delta depending on where in the turn you are);
(2) the live loop physically needs it - capture+inference+injection
latency means a single-step action always lands in a world that has
moved past the frame that justified it, while a chunk keeps the actuator
busy with the tail of the current prediction while the next inference is
in flight (the same asymmetry D2's two clocks were designed around,
extended into the policy itself).
So: model = frame (later: + detections + telemetry-derived inputs) ->
the sequence of (dyaw, dpitch) for the next H ticks, trained on recorded
human runs. Ground-truth chunks are a pure slicing operation over data
that already exists - every episode stores every tick's raw input counts
(`input_capture.py`), and V7's 0.1253 deg/count constant makes them
physical degrees. Zero labeling required - the one real bottleneck
(user's hands) does not apply to this direction.

### Prior art, named honestly
This is what recent imitation-learning literature calls *action
chunking* (ACT / ALOHA line, ~2023, where it was the change that made
behavioral cloning work on real robot hardware; their "temporal
ensembling" is the same mechanism as the user's "new frame confirms or
replaces the current program"). Independently arrived at here, with a
different motivation (live-loop latency + human intermittent control in
a game environment) and a different planned input fusion (detector
outputs + in-frame telemetry). On the user's own novelty ladder this
sits at the "combination fed into a newly created model - good, must be
thoroughly compared and defended" tier - the defense IS the ablation
grid: chunk horizon sweep, sequence-vs-compound output, input-modality
ablations, and the action-input ablation below.

### Risks, named before building
- **Compounding error / offline-live gap.** BC's classic failure; this
  project has already lived the offline-live gap once (YOLO above), and
  a policy feeds its own errors back where a detector doesn't. Good
  offline agreement numbers will NOT guarantee a completed race.
  Mitigation path exists and is already built: the F3 arm/disarm live
  loop with recording on is a ready-made DAgger apparatus (policy flies,
  human takes over on error, takeover segments are exactly the recovery
  data BC lacks) - Phase 8's sketch becomes load-bearing.
- **The inertia trap.** Feeding past actions as inputs lets a chunked
  policy learn "continue the previous motion" and ignore pixels. The MVP
  feeds no action history; "repeat previous action" exists as a
  *baseline* instead of an input. If action history is ever added, the
  shuffled/zeroed-action ablation is the mandatory test that the model
  still looks at the screen.
- **Persistence-class baselines are mandatory.** In smooth flight at
  short horizons, zero-action and repeat-previous-action are brutally
  strong; the model only means something where it beats them, and the
  horizon sweep is exactly what turns the task from trivial to
  interesting.

### MVP scope (user: "reuse the already built methods, build new
infrastructure for steering and training")
New `src/mountnav/policy/` package + `scripts/train_policy.py` - not a
retrofit of Tracker/PurePursuit. Pixels-only ResNet18 (ImageNet init) ->
MLP head -> H x (dyaw, dpitch) degree deltas; trained on `data/episodes/
run*` human recordings (RMB-held + in-race ticks only), held out by
episode (same run5/10/15/20 split as the detectors, `run_control` kept
untouched as a second-stage test); metrics: per-tick RMSE + compound
(summed-chunk) RMSE vs zero / repeat-prev / train-mean baselines.
Detector/telemetry input modules and the live steering runner come after
the offline signal exists.

### MVP built + first real training run - 2026-08-22
Built as scoped above: `src/mountnav/policy/{chunks,dataset,model,eval}.py`,
`scripts/train_policy.py`, `tests/test_policy.py` (8 tests covering the
load-bearing details: chunk targets are ticks t+1..t+H, counts->degrees
via the V7 constant, each gate actually gates). 125/125 tests pass.
Surprise: run1/run3/run4 load fine (evidently re-recorded post-amendment;
PROJECT.md §6's "no longer load" note is stale for them).

First run (defaults: horizon=8, stride=2, 8 epochs, ~97s/epoch on the
3070, 16,454 train / 4,214 holdout chunks, zero labels involved):

    predictor       rmse     yaw   pitch  cmp_yaw  cmp_pitch
    policy         1.670   1.783   1.548   11.387     10.356
    zero           1.789   1.955   1.607   13.173     10.991
    repeat_prev    1.757   1.955   1.534   13.175     10.299
    train_mean     1.789   1.955   1.607   13.173     10.992

(degrees per tick; cmp_* = summed-chunk displacement over the 8-tick
horizon.) **Reading, honest: the theory passes its first test on yaw and
not yet on pitch.** Yaw — the task-relevant steering axis — beats every
baseline on both metrics (~9% per-tick, ~14% compound vs. persistence),
so the model extracts real visual signal, not just motion statistics.
Pitch is at persistence level (policy 1.548/10.356 vs. repeat_prev
1.534/10.299 — a slight *loss*): either human pitch control is more
inertial/less frame-driven than yaw, or the model isn't finding the
vertical cues yet. train_mean ≈ zero confirms mean chunk ~0 (turns
cancel); train_mse was still falling at epoch 8 (2.11 -> 0.58) so this
is undertrained, not converged. Checkpoint:
`data/models/policy_resnet18_h8.pt`. Untouched knobs, deliberately:
epochs/lr schedule, horizon sweep, detector/telemetry inputs,
per-tick-position analysis within the chunk - this run's only job was
to test whether the chunk-prediction signal exists at all. It does, on
the axis that steers.

## Policy live steering wired into the UI + chunk sidecar recording - 2026-08-22
User wants to fly the chunked policy live immediately, and wants the
recordings to capture predictions so the *actual* time gaps between a
prediction and the movement that got executed can be analyzed offline
afterward - that analysis, not a guess, will decide the real chunk
execution strategy.

### `mountnav.policy.live.run_policy_control` - a separate loop, on purpose
The policy path has no detector/tracker/pursuit (frame -> ChunkPolicy ->
mouse deltas), so it is NOT wedged behind the `Detector` protocol -
new loop function mirroring `run_live_control`'s proven shape: same
grab/dedupe/decode/crop tick, same F3-arm/RMB-warning monitor logic,
same `Actuator` interface (dry-run works identically), same
`EpisodeWriter` recording. MVP execution semantics, deliberate: re-plan
every tick, execute only chunk step 0, commanded as `chunk[0] /
plan_tick_s` deg/s (`plan_tick_s` default 0.021 - the ~47fps recording
tick one chunk step was trained to cover; exposed in the UI). Measured
policy forward: **1.05ms/frame on the 3070** - re-planning per tick
costs nothing.

### `policy.jsonl` sidecar - the gap-analysis data, without a schema change
`Tick` is frozen and shared by every episode ever recorded - the full
predicted chunk rides in a sidecar instead: one JSON line per recorded
tick (flushed like ticks.jsonl), carrying `frame_idx`, `t_capture`,
inference `latency_ms`, `armed`, `plan_tick_s`, the full `chunk_deg`
(horizon x 2), and the actually-commanded deg/s. Joined with
ticks.jsonl's own `t_tick`/telemetry (facing deltas = ground truth of
what actually happened), that's everything the prediction-vs-movement
gap analysis needs. Old tools never need to know the file exists.

### Pitch sign: correct by construction in policy mode
Unlike pursuit mode's geometric `--pitch-sign` guess, the policy
predicts the same raw-device-delta units the human's mouse produced and
the actuator replays them through the same V7 constant - the sign
round-trips by construction. `pitch_sign` kept as a safety override,
default 1.0.

### UI wiring (`mountnav.actuation.ui`)
New "steering" combobox (`pursuit`/`policy`) + policy-weights and
plan-tick fields; in policy mode the detector panels are ignored
entirely and Start validates weights/plan-tick instead. Record-dir
auto-suggestion handles policy mode (`live_<policy-stem>_<n>`). Manifest
records kind="live_policy", weights, plan_tick_s, pitch_sign, horizon.
Loading runs on the session worker thread like detector construction.

Tested: 3 new tests (`tests/test_policy_live.py` - fake grabber/monitor/
policy, same style as test_live_session.py) covering chunk-step-0-as-
rate + pitch_sign, disarmed => zero command, and the sidecar's content/
join key; **128/128 passing**. Real-checkpoint smoke test: loads on
cuda, horizon 8, forward 1.05ms. Real Tk window rendered and policy-mode
error paths exercised (missing weights, bad plan tick) - no crash, both
surfaced to the log. Not yet flown against the live game.

## BC copies demonstration quality - live confirmation + optimal-only retrain - 2026-08-22
User flew the first checkpoint live immediately, and reported the single
most informative result so far: **on course sections that were recorded
as normal flying, behavior was "beyond expectations, really good"; on
sections that were recorded deliberately weird, the policy reproduces
the weirdness.** Then the correction that explains it: the recordings
were never uniformly demonstration-quality - `data/course_plan.json`'s
`section` field (which existed all along) says only **run1-5 are
"optimal"** (real, mostly-optimal race flying); **run6-20 are "dirty"**
- recorded specifically to create varied situations/positions for
detector-label diversity, not to fly well; `run_control` is its own
"control" section. The first training (16,454 chunks) was therefore
unknowingly ~75% deliberately-non-optimal demonstrations - "rigged," the
user's word.

Two things follow, both kept:
- **As a bug:** the policy must be retrained on the optimal section only.
- **As a finding:** this is a *live-confirmed* demonstration that the
  chunked BC policy imitates faithfully - including flaws - which is (a)
  direct evidence the model follows its demonstrations rather than
  noise, and (b) the cleanest possible motivation for the data-quality
  ablation (optimal-only vs. all-data on identical holdout) as a thesis
  table. The dirty sections may later serve deliberately: they are
  exactly the "varied situations" data a DAgger-style recovery phase
  wants as *states*, just not as *action supervision*.

Changes:
- `scripts/train_policy.py` is now section-aware: reads `course_plan.
  json`, trains on `--sections optimal` by default (`--sections optimal
  dirty` reproduces the old rigged behavior for comparison); `--holdout`
  is explicit and intersected with the section selection (optimal-only
  => holdout is just run5); episodes on disk but absent from the plan
  (run15) are section "unknown" and only selected explicitly. Also
  added `--eval-only <ckpt>` (score an existing checkpoint on the
  current selection's holdout - honest old-vs-new on identical samples,
  same pattern as train_dino_head.py) and `--eval-every N`.
- **Checkpoints now carry their own labels** (user's request):
  `save_policy` embeds a `meta` dict (sections, train/holdout episodes,
  chunk counts, hyperparameters, seed, date, git sha); `load_policy`
  exposes it as `policy.meta`. The first checkpoint was renamed
  `policy_resnet18_h8_alldata.pt` with retroactive meta embedded
  (including a plain-language label recording the rigged-data caveat) -
  kept as the ablation reference, not deleted. UI default weights ->
  `policy_resnet18_h8_optimal.pt`.
128/128 tests pass.

### Results: the data-quality effect is INVISIBLE to offline chunk metrics
Optimal-only retrain (train run1-4, 8,215 chunks stride 1, 16 epochs,
holdout run5 = 1,612 chunks) vs. the alldata checkpoint scored via
`--eval-only` on the *identical* holdout samples:

    predictor          rmse      yaw    pitch   cmp_yaw  cmp_pitch
    optimal-only      1.566    1.985    0.982    12.569      6.736
    alldata (rigged)  1.569    2.003    0.957    12.922      6.782
    zero              1.592    2.072    0.882    13.681      6.294
    repeat_prev       1.572    2.104    0.720    13.989      4.794
    train_mean        1.599    2.082    0.881    13.786      6.284

Offline, the two checkpoints are a wash (~0.2% apart) - yet live, the
user saw a dramatic behavioral difference between well-recorded and
dirty-recorded sections. Reading: per-chunk open-loop agreement on an
optimal course measures "predict the human's next ~170ms," which both
models do about equally on optimal-*looking* frames - the all-data
model's dirty behavior is *conditioned on dirty-looking situations*,
which run5's optimal distribution barely contains. The style difference
lives in closed-loop rollouts, where the agent's own actions steer it
into (or away from) those situations - exactly the regime offline
open-loop metrics cannot see. This is the third offline/closed-loop
metric gap this project has hit (YOLO's per-frame table vs. live
sustain; BC compounding-error warnings; now this) - **closed-loop
evaluation (live runs, and eventually route-completion metrics) is the
primary metric for the policy from here; offline chunk RMSE is a sanity
check only.** One counter-hypothesis to keep honest: the optimal-only
model has NO supervision at all in weird states (the dirty model at
least has dirty coverage) - it could plausibly be *worse* off-manifold
live. The user's next live flights decide it.

Also real, on both models: **pitch is worse than every baseline on
optimal data** (policy ~0.96-0.98 vs. repeat_prev 0.720) - optimal
flying holds pitch nearly constant (repeat_prev pitch RMSE 0.720 here
vs. ~1.53 on the dirty-heavy holdout), and the models add noise on top.
Yaw beats all baselines but modestly (~4% per-tick, ~8% compound).
Checkpoint: `data/models/policy_resnet18_h8_optimal.pt`, meta embedded.

## Detection-conditioned policy: inputs, A/B/C variants, input sweep - 2026-08-23
Follow-up to the user's live diagnosis of the optimal-only frame policy
(weak yaw authority most of the time but sharp reacquisition snaps; an
unexplained right-turn bias; "doesn't seem to put much emphasis on
detections" - correct, it had never seen one). Direction set by the
user: "the decision should be driven by reliable data, not frame
structure."

### Input decisions (user's verdicts, from the joint input review)
IN: ring center uv as LAST-KNOWN + fresh flag + **age** (D4's "age_ms is
an input to the policy," finally implemented at the policy level - the
network can learn its own coast/decay from how the human behaves when
sight of the ring is lost); fused-detection confidence; glide_speed +
regime flags ("definitely, great truth source - test present/absent and
comboed"); top-k YOLO slots (attacks the known blue-ring/next-checkpoint
lock-on); detector-source one-hot (yolo=tight/head=loose, "might be
big"); detection history ("naturally jumps at checkpoint change - on
second thought this gives derivable big insight"); uv_rate as a 3-way
sweep axis (with / without / with+history) after explanation.
OUT: **ring size** (user: half-visible ring looks smaller != actually
farther; noted for the record that labels/YOLO were trained on
full-inferred extent, but live experience outranks - excluded, cheap to
revisit); **absolute position/facing/race_time** ("pure poison" -
course memorization); **commanded action history** (inertia trap - the
legitimate part of that signal would come from telemetry facing-rate
instead, not implemented yet); **charges** (belongs to the future
ability policy).

### Built
- `scripts/cache_detections.py` -> `data/policy_cache/<ep>.jsonl`: ALL
  YOLO boxes above a 0.10 floor + trained head on EVERY frame (superset;
  fusion applied at feature-build time so it stays sweepable), same
  weights the user flies (`yolo_nano_full.pt`/`dino_mlp_full.pt`) so
  train and live see the same sensor including its mistakes. ~45-50ms/
  frame, ~8min for run1-5.
- `mountnav/policy/features.py`: FeatureConfig -> per-tick vectors
  (presence flags on every optional quantity - zeros are valid values),
  fusion mirroring FallbackDetector, uv_rate clipped +-5/s (the
  spin-off lesson), z-score normalization with stats stored in
  checkpoint meta.
- `VectorPolicy` (B: no pixels) / `HybridPolicy` (C: ResNet + vector
  branch through its own 64-wide encoder) in `model.py`; kind-aware
  save/load, pre-existing checkpoints load as kind "frame".
- `scripts/sweep_policy_inputs.py`: the agreed 9-combo grid, identical
  holdout samples, same baselines. `train_policy.py --model
  {frame,vector,hybrid}` + feature flags; feature config + norm stats
  embedded in meta. 136/136 tests (8 new).

### Sweep result: a real negative - pixel-free variants beat NOTHING
All 9 combos, train run1-4 / holdout run5, 300 epochs: every variant
WORSE than the zero baseline (best 1.651 vs zero's 1.592); history-8
worst of all (1.815-1.862 - classic overfit at dim 192 on 8.2k
samples). At 60 epochs (overfitting confirmed as a factor): best combos
(det+telem+uvrate, full_state) reach 1.595/yaw 2.061 - statistically a
TIE with zero (1.592/2.072), nothing more. Meanwhile the frame-only
model scores 1.566/yaw 1.985 on the same holdout. **Offline verdict: on
this data, pixels carry real chunk-prediction signal and the detection+
telemetry vector alone carries almost none beyond baselines** - the
opposite of the "reliable data > frame structure" expectation, worth
stating plainly.
Mitigating context, also real: (1) **input distribution shift** - fused
coverage is ~90% everywhere, but run5's detections are 38% YOLO / 52%
head vs ~65%/25% on train runs - the vector policy trains on
YOLO-tight positions and is evaluated mostly on head-loose ones,
exactly the kind of sensor-domain gap pixels don't have; (2) top-1
fused uv carries wrong-ring noise (10-19% of train frames have 2+ YOLO
boxes above threshold); (3) one holdout course; (4) offline open-loop
metrics have already twice failed to predict live behavior in this
project. Hybrid (C) result appended below when training completes.

### SUPERSEDING CAVEAT, same day: run5 itself is contaminated
User, after seeing these results: run5 is the run where they "rotated
the camera via lmb, and started to mess with dataset." That makes the
policy holdout a corrupted demonstration: LMB-only mouse motion pans
the camera without steering, and a rotated camera decouples the visual
frame from the flight direction - which also cleanly explains the
"input distribution shift" in (1) above (YOLO carrying only 38% on
run5: the detector was looking at camera-rotated frames unlike anything
in its own training distribution). **Every policy holdout number
measured against run5 - the frame policy's 1.566, the optimal-vs-
alldata wash, the entire vector-sweep negative result, the hybrid run -
is hereby downgraded to provisional.** In particular the "pixel-free
variants beat nothing" verdict must be re-tested against a clean
holdout before being believed or cited; do not carry it into the thesis
as-is. Plan: re-record a clean optimal section (see next entry when it
happens); re-run the full A/B/C + sweep against it - everything is
scripted, so the re-run is cheap (cache_detections + sweep +
train_policy).

Cleanliness verified with recorded input flags, not memory: in-race
RMB/LMB hold rates - run1 100%/0%, run2 99%/0% (clean); run3 99.6%/
**85.5%** (flown with both buttons held); run4 97.7%/14.5% (mixed);
run5 **66.5%**/48.4% (a third of in-race ticks had no RMB at all -
camera-only motion, confirming the user's recollection). So the
*training* side wasn't uniform either (run3/run4). This scan is now the
standard post-recording acceptance check for demonstration data.

### QUEUED: the timing/latency program (user: possible thesis material,
### "possible breakthrough requirement for bot to fly")
From the 2026-08-23 timing discussion - ordered by expected value:
1. **Sidecar gap analysis** - the `policy.jsonl` chunk sidecars from live
   policy sessions already hold everything (per-tick full chunk, capture
   timestamp, inference latency, commanded rate) vs. ticks.jsonl's
   telemetry facing deltas (ground truth of actual motion). Quantifies
   the chunk[0]-only execution error (live dt ~20-33ms vs plan_tick_s
   0.021 means each executed step is scaled by dt/0.021 while later
   steps are dropped on replan).
2. **Target-shift training sweep** - user's explicit ask: train the
   chunk to start at t+shift instead of t+1 ("guess movement t ticks
   after the frame") and see where holdout predictability peaks. This
   directly measures the human reaction lag embedded in the
   demonstrations (~150-250ms => peak plausibly at shift 4-10).
   Expectation to check: per-tick RMSE is shift-sensitive, compound
   nearly isn't - divergence between the two across shifts is itself a
   result. IMPLEMENTED as `extract_chunks(target_shift=...)` /
   `train_policy.py --target-shift N` (default 1 = old behavior) -
   sweep queued behind the clean A/B/C runs.
3. **Latency-compensated execution** - execute chunk[k] live instead of
   chunk[0] to absorb capture-pipeline staleness (`--exec-offset`, not
   yet implemented) - the principled use of chunking's whole design.
4. **Temporal ensembling** (ACT-style) - blend overlapping chunks from
   consecutive inferences instead of hard-replacing.
5. **plan_tick_s from data** - store each training set's true mean tick
   dt in checkpoint meta instead of the 0.021 constant; live reads it.
6. **Capture-latency diagnostic** - bound compositor-pipeline staleness
   by comparing addon seq gaps (per rendered game frame) against
   wall-clock grab gaps.

## Clean batch (run21-25): A/B/C re-run + vector/hybrid made flyable - 2026-08-23
Clean re-record accepted (RMB >=99% / LMB <=1% in-race on all five - the
scan is now the standard acceptance check), cached, and everything
re-measured on holdout run22. **The contaminated-holdout negative result
flipped, as suspected.** All numbers degrees, identical holdout samples:

    predictor                   rmse    yaw   pitch  cmp_yaw
    A frame  (16ep)            0.848  1.012  0.644    6.910
    B vector det+telem+uvrate  0.812  0.976  0.605    6.731   <- best yaw
    C hybrid (same features)   0.845  1.028  0.610    7.060
    zero                       0.908  1.125  0.618    8.083
    repeat_prev                0.741  0.908  0.522    6.092
    train_mean                 0.912  1.132  0.617    8.143

Readings: (1) clean flying halved the error floor across the board
(demonstration consistency, not model capacity, dominated the old floor);
(2) **a 13-input vector MLP now beats the whole ResNet18 on yaw** - the
"reliable data" hypothesis is alive and well on honest data; (3) hybrid
adds nothing over its parts offline (first pass, features dim 13);
(4) EVERYTHING still loses to repeat_prev - single-tick persistence -
consistent with the motion-state gap: none of the inputs carry the
agent's own current turn rate (deliberately - commanded-action history
is the inertia trap; telemetry facing-rate is the legitimate
alternative, still unimplemented); (5) full input sweep on clean data:
det_only/det+telem/uvrate variants all beat zero on yaw (0.845-0.875
rmse), hist8 still hurts (0.942-0.959) - stacked history in an MLP is
not delivering motion signal, argument for the GRU or facing-rate.
User's live report of the clean frame model, for the record: "flight
looks far more stable, and close to required minimum to run without
help," but yaw remains the big live issue - hence the priority below.

### Vector/hybrid policies made LIVE-flyable (user: "next go for me 100%")
- `features.py`: extraction refactored into an incremental
  `FeatureState` (build_base_matrix now delegates to it) - one code path
  for offline training and live, with a train/live parity test proving
  runtime.step() == build_base_matrix() on the same inputs.
- `live.py`: `PolicyFeatureRuntime` (state + checkpoint-meta
  normalization + history deque) and `build_feature_runtime(policy,
  device)` - loads the SAME detector stack the training cache used
  (yolo_nano_full + dino_mlp_full, floor 0.10, fixed - not a UI choice,
  train/live sensor parity). `run_policy_control` dispatches on
  policy.kind; vector/hybrid require the runtime (ValueError otherwise).
- **Lazy head optimization, exact by construction**: `fuse_detection`
  only reads the head when no YOLO box clears yolo_conf, so live runs
  the (expensive, DINOv2) head only on YOLO-miss ticks - byte-identical
  features, roughly half the per-tick GPU cost on YOLO-hit ticks.
- `actuation/ui.py`: policy worker builds the runtime for vector/hybrid
  kinds automatically; manifest records policy_kind + feature_config +
  detector stack. Smoke-tested end-to-end with the real hybrid
  checkpoint (steady-state ~95ms/tick measured UNDER shift-sweep GPU
  contention - re-measure uncontended before judging tick rate).
- `yolo_head.all_boxes()` - the parallel label_view session added it
  concurrently (5-tuple with box sizes); one duplicate-name near-miss
  caught and resolved in its favor. 164/164 tests pass (both sessions'
  work combined).
Flyable checkpoints now: `policy_frame_h8_clean.pt`,
`policy_vector_h8_clean.pt`, `policy_hybrid_h8_clean.pt` (+ the older
labeled frame ones). Target-shift sweep (timing program #2) running in
the background as of this entry - results in a follow-up entry.

### Live verdict on the clean batch (user, 2026-08-23) - "both models are one leg"
Frame model: "flight looks far more stable, close to required minimum to
run without help," but **yaw is the big live issue**. Vector model:
"**very precise and snappy** - yaw is addressed." And the synthesis, which
is the most important qualitative finding of the day:

> "Generally both models function as 1 leg. Good that it's there, not
> good enough to run. If we take best parts from both, we receive
> capable flying bot even on holdout."

Note the tension with the offline table: the naive hybrid (feature-level
concat, trained jointly) scored *no better than its parts* (0.845 vs
0.812/0.848), yet the user's live experience says the two models'
strengths are complementary and separable - vector gives decisive,
precise yaw; frame gives stability and whatever terrain/attitude sense
pixels carry. **So "combine them" is not yet solved by the hybrid we
have** - the open question is HOW: candidates are output-level blending
(per-axis or confidence-weighted) rather than feature concat, separate
training then fusion, letting the vector own yaw while the frame owns
pitch, or giving the image branch a much smaller learning rate so it
can't dominate the shared head. This is the next real experiment, and
it is also thesis material: the ablation already shows the naive
combination is NOT automatically the best of both.

### MILESTONE: first full course completion (hybrid, 2026-08-23)
User, after re-testing with the correct checkpoint: **the hybrid policy
flew a full race course end to end** (run21's course,
`sundapple_copse_circuit`) - "this hybrid state is 95% capable, landed
several times but passed with 4 corrections." First time any model in
this project has completed a course. Honest scoping of the claim, for
the thesis: (a) run21 is a TRAINING course, so this is not yet
generalization evidence - the holdout-course run is the number that
counts; (b) 4 human corrections means it is not autonomous yet; (c) the
same failure modes remain - multi-ring confusion (user has a theory,
deferred), and worse-than-frame behavior when no ring is visible
(user's guess: the age input - which matches the audit finding that
`age_s` normalization blows up beyond z=+16 on gaps longer than
anything in training, see the queued normalization work below).
Qualitative deltas the user reported per model: hybrid = snappy ring
adjustments, outliers ruin the parade; vector = precise and snappy, yaw
addressed; frame = stable but weak yaw.

### Chunked execution: play the whole plan, re-plan asynchronously
User: "we predict 8 steps, use single... wire the controller the way it
would perform predictions until new chunk arrives, if new chunk arrived
- change chunk move to start." That is not a tweak of the existing loop:
inference there is synchronous, so nothing can play out *while* the next
plan is computed. Built as a separate module per the user's instruction
to leave the current controller stale - `mountnav.policy.live_chunked.
run_chunked_policy_control` - and it is finally PROJECT.md **D2's
two-thread design**, deferred since Phase 3: control thread at capture
rate, background inference thread publishing plans to a size-1 slot
(latest wins, stale plans dropped).

Execution is time-integrated rather than index-stepped: `ChunkExecutor`
keeps a cursor into the plan's own timeline (step i covers
`[i*plan_tick_s, (i+1)*plan_tick_s)`) and each control tick delivers
exactly the plan-portion its real duration spans - so a control loop
faster than `plan_tick_s` splits a step across ticks, a slower one
merges steps, and neither double-counts nor skips. Property proven by
test: total degrees delivered equals the plan's own sum for tick sizes
0.02/0.07/0.1/0.25s. A new plan resets the cursor to its head (exactly
what was asked); an exhausted plan commands zero rather than freezing on
its last step (same reasoning as the 2026-08-21 spin-off fix).
`latency_compensate=True` instead starts a new plan at the cursor
position matching its own inference latency - timing-program item #3,
now available as a flag. Sidecar records plan generation/step/cursor per
tick for the gap analysis. UI: two checkboxes in policy mode (chunked
execution, latency-compensate); manifest records which mode ran.
11 new tests, 175/175 pass.

### Target-shift sweep result: the crossover, not a flat curve (timing #2)
Frame model, clean batch, holdout run22, 8 epochs per shift, everything
else identical. **The policy's own error is nearly flat across shifts -
it is the BASELINES that move**, which is the actual finding:

    shift  ~ms | policy   zero  rep_prev | pol_yaw  rep_yaw | vs best baseline
        1   21 |  0.881  0.908     0.741 |   1.080    0.908 | -18.9%  loses
        2   42 |  0.861  0.908     0.830 |   1.053    1.035 |  -3.7%  loses
        4   84 |  0.863  0.908     0.942 |   1.050    1.183 |  +5.0%  WINS
        6  126 |  0.866  0.908     0.995 |   1.063    1.243 |  +4.6%  WINS
        8  168 |  0.875  0.908     1.029 |   1.073    1.280 |  +3.6%  WINS
       10  210 |  0.870  0.908     1.107 |   1.066    1.392 |  +4.2%  WINS

Persistence collapses as the prediction moves further from the frame
(0.741 -> 1.107) while the learned policy holds steady (0.861-0.881).
**Crossover at shift ~4 (~84ms): below it, motion continuity explains
the next action better than vision; above it, only perception does.**
Two consequences:
1. The "everything loses to repeat_prev" verdict from every table so far
   is an artifact of measuring at shift 1 - i.e. of asking "what happens
   in the next 21ms," a question momentum answers trivially and vision
   cannot beat. It was never evidence the models are weak.
2. The live loop does NOT operate at shift 1. Real end-to-end latency
   (capture pipeline + inference + injection, §V5/§timing) plausibly
   sits in the 40-100ms+ band - exactly the regime where the model wins
   and persistence is worthless. So **training target shift should be
   matched to the deployed loop's latency**, and shift=1 (the causal
   minimum) is probably the wrong default for a model that has to fly.
   This is the concrete, measurable form of the user's intuition that
   timing might be "a breakthrough requirement for the bot to fly."
Next: retrain vector/hybrid at shift 4-6 and fly them, ideally together
with chunked execution + latency-compensate (all three are the same
"make the timing honest" thesis thread). Also worth re-running the sweep
on the vector model - its inputs are more directly causal, so its
crossover may sit elsewhere.

### Diagnosed: why yaw is timid - MSE hedging, measured (2026-08-23)
User: "why is the model so reluctant to work with yaw?" Measured on
holdout run22 (2137 chunks) instead of guessed - predicted vs target
amplitude, correlation, and the best rescaling gain, per axis:

    model         yaw pred_std/target_std   corr   pitch ratio   pitch corr
    human target  1.125 deg/tick (ref)       -      0.617 (ref)      -
    frame              0.41                 0.439      0.26        0.009
    vector             0.68                 0.525      0.59        0.399
    hybrid             0.41                 0.437      0.25        0.205
    repeat_prev        1.04                 0.689      0.99        0.639

**The models emit 41-68% of the human's turn amplitude - and that is the
mathematically correct thing for them to do under MSE.** For a
least-squares regressor the optimal output std is `corr x target_std`:
frame 0.439x1.125 = 0.494 (actual 0.456), hybrid 0.437x1.125 = 0.492
(actual 0.459). Both sit essentially exactly on the hedging optimum. Two
confirmations that this is loss-driven, not a capacity or data problem:
(1) rescaling the frame model's output to full amplitude does NOT
improve RMSE (1.012 -> 1.011) - the metric actively *rewards* hedging;
(2) shrinkage deepens along the chunk (frame yaw ratio 0.44 -> 0.36 from
step 0 to step 7) exactly as uncertainty grows.

So: **the offline objective and the flying task disagree.** When the
model is unsure which way/when the human will turn, MSE says "output the
average" (near zero) while flying requires committing to a turn. This is
the classic multimodality-averaging failure of L2 behavioral cloning,
and it is why yaw feels reluctant live while the numbers look fine.

Three consequences worth acting on:
1. **Raise correlation, not gain.** The vector model's inputs (ring
   position + velocity) push corr 0.439 -> 0.525 and amplitude 0.41 ->
   0.68 with no loss change - matching the user's live verdict that the
   vector model "addressed yaw." Better inputs directly buy decisiveness.
2. **Change the loss.** L1/quantile regression, or discretizing the
   action into bins with cross-entropy (then argmax/sample), removes
   mean-hedging entirely - the standard fix in imitation learning, and
   the reason ACT uses L1. Highest-value next experiment on the model
   side; cheap to try on the vector variant.
3. **Execution gain is a legitimate stopgap** (multiply commanded yaw by
   ~1/ratio) but it amplifies noise as well as signal and cannot fix
   correlation - use it to test the hypothesis live, not as the answer.

**Also found, and it explains "hybrid isn't the best of both": the
hybrid's yaw statistics are identical to the frame model's (ratio 0.41,
corr 0.437), not the vector's (0.68, 0.525).** The ResNet branch is
dominating and the 13-number vector branch is effectively ignored - 512
image features vs 64 encoded vector features into a shared head, trained
jointly from scratch. That is a concrete, fixable cause for the
offline hybrid disappointment: rebalance the branches (smaller/frozen
image branch, lower LR on it, dropout on image features, or train the
vector head first and add pixels after). Pitch corr also degrades
frame 0.009 (learned nothing - it outputs a near-constant attitude) vs
vector 0.399 vs hybrid 0.205.

### Queued vector-input work (user's notes, 2026-08-23)
1. **All boxes, not single best.** How it works *now*: `fuse_detection`
   takes the single highest-confidence YOLO box above `yolo_conf` (0.25),
   else falls back to the trained head's single detection - so the policy
   sees exactly one ring candidate and never learns disambiguation. The
   machinery for more already exists (`FeatureConfig.topk` -> K slots of
   (u, v, conf, present), and the cache already stores every box above
   0.10), but the SAVED vector checkpoint has `topk=0` because
   `det+telem+top3` scored marginally worse in the sweep (0.872 vs 0.851
   rmse) - a thin, single-holdout margin that the user's live experience
   (multi-ring lock-on is a real failure) outweighs. Re-try top-k as a
   live comparison, not an offline one; also consider feeding YOLO and
   head detections as *separate* slots rather than fusing them at all
   ("run both detections simultaneously and pass both results").
2. **Normalize everything.** Current scheme z-scores only the continuous
   columns (flags pass through as 0/1). The real defect found while
   auditing: `age_s` has train mean 0.0037 / std 0.0200 (93.9% of ticks
   have a fresh detection, longest training gap 0.33s), so a live
   0.5s/1s/2s dropout feeds the policy z = +25/+50/+100 - far outside
   anything in training, on a linear layer, i.e. arbitrary output. Same
   failure *shape* as the 2026-08-21 spin-off bug through a different
   door, and it affects vector/hybrid only (frame has no age input).
   Fix direction: bounded/robust scaling (percentile- or
   physically-derived scales, e.g. age/age_cap) plus a hard clamp on
   normalized inputs, instead of raw train-std z-scoring on degenerate
   distributions. Needs a retrain to take effect.

### Hybrid (C) completed - same contaminated-holdout caveat applies
`policy_hybrid_h8_optimal.pt` (frame + det/telem/uvrate vector, dim 13,
16 epochs): holdout rmse 1.599 / yaw 2.044 / pitch 0.968 - *worse* than
frame-only (1.566/1.985/0.982) on the identical samples. Provisional
A > C > B ~ zero on run5 - but run5 is the contaminated episode, and
the hybrid's vector branch feeds it run5's camera-rotated detection
stream directly, so this ordering is exactly what contamination would
produce and proves nothing yet. Re-measure all three on the clean
re-recorded holdout before drawing any conclusion.

## label_view UI polish: T3/T4/T5+T6 from docs/label_view_ui_tasks.md - 2026-08-23
Working through the handoff doc's task list in order (T1/T2 - fallback
detector panel + multi-pipeline prediction overlay - still open).

- **T3** (frame id/seq obstructed by the timeline): moved `pos_label`
  out of the bottom slider row into the top of the side panel
  (`timeline_screen.py`) - same text (`idx/n seq=...`), just relocated.
- **T4** (episode list sort order): `discover_episodes`
  (`viewer/episodes.py`) sorted plain-lexicographically, so `run10` came
  before `run2`. Added `natural_sort_key` (splits name into text/digit
  runs via regex, digit runs compared as int) and sorted `root.iterdir()`
  by it; `picker.py` consumes `discover_episodes` directly so this fixes
  the picker list too. Verified:
  `['run1','run2','run5','run10','run20']` and
  `['live_dino_linear_1','..._2','..._10']` order correctly now.
- **T5+T6** (window/element auto-sizing): `app.py` no longer hardcodes
  `geometry("1200x760")` - `ViewerApp._fit_to_content()` runs after every
  screen swap: `update_idletasks()` then size from the root's requested
  width/height, clamped to `winfo_screenwidth/height() - 80px margin`,
  floored at the existing 800x520 `minsize`. For this to size around
  something meaningful rather than Tk's tiny default canvas size,
  `FrameCanvas` (`viewer/canvas.py`) now takes explicit `width=960,
  height=540` defaults on its underlying `tk.Canvas` - it still `pack
  (fill="both", expand=True)`s and the existing letterbox math in
  `_redraw()` handles any actual size, so this only affects the
  *initial* requested/window size, not live resizing. Side panels
  (`timeline_screen.py`) already used `weight`/`minsize` grid config
  correctly, no fixed-width overflow found there or in
  `RandomBatchScreen`/`PickerScreen`.
- Couldn't visually verify (no X/Wayland display in this environment,
  same limitation noted 2026-08-21) - logic reviewed against
  `canvas.py`'s grid/pack config, not screenshot-tested. 136/136 tests
  pass throughout; none of T3/T4/T5/T6 touch anything under test.
- User live-tested T3/T4/T5+T6: all correct. New bug found: on window
  resize, the detector panel flickers and parts of it render as solid
  black; hovering partially repaints, but text stays in black boxes.
  Same bug class already root-caused once in this codebase - `picker.
  py`'s `_CheckToggle` docstring (2026-08-18): ttk widgets on this
  machine delegate painting to the GTK theme engine, which mishandles a
  dark background (there it made `tk.Checkbutton`'s indicator glyph
  invisible; here it's `ttk.Combobox`, the only ttk widget in the
  detector panel, glitching on resize). Fixed at the root this time
  instead of routing around one widget: `ViewerApp._configure_style()`
  (`app.py`) sets `ttk.Style().theme_use("clam")` - a theme Tk draws
  itself rather than delegating to GTK - plus explicit dark colors for
  `TCombobox`/`TScale`/`TScrollbar` and the Combobox popdown listbox
  (a plain `tk.Listbox`, styled via `option_add`, not part of ttk style
  at all). Not yet re-tested live (no display here) - please confirm the
  flicker/black-box is actually gone.
- **Code-path consistency**: `scripts/label_view.py` and `scripts/
  record_ui.py` required running from the repo root (relative default
  paths - `data/episodes/`, `data/models/`, `data/course_plan.json`);
  neither had the `os.chdir(Path(__file__).resolve().parent.parent)`
  fix `live_control_ui.py` already used. Applied it to both, so all
  three GUI launchers now work opened from anywhere.
- **T1** ("mirror main/fallback detector selection when viewing an
  episode"): `TimelineScreen` (`timeline_screen.py`) gained a second
  `DetectorConfigPanel` (`self.fallback_panel`, default kind `none`) in
  the same `detector_frame`, mirroring `LiveControlApp`'s pattern
  exactly. `_apply_detector`'s worker now builds the primary via
  `build_detector(config)` and, only when the primary actually built
  (a `"none"` primary keeps existing "no detector" semantics - the
  fallback panel is meaningless without a primary to fall back from)
  and the fallback panel isn't `"none"`, wraps it in
  `FallbackDetector(detector, build_detector(fallback_config))` - same
  composition `live_control.py`/`LiveControlApp` use. No change needed
  to the epoch-bump/cache mechanism: it's already keyed off the
  `"detector_ready"` queue message, agnostic to whether that message
  carries a plain detector or a `FallbackDetector`.
- **T2** ("compare real movement vs predicted decisions, arrows over
  screen center, red=recorded green=predicted, multiple model setups
  simultaneously"): new `mountnav/viewer/comparison.py` - pure, testable
  prediction logic (per the doc's own convention reminder), kept out of
  Tk callbacks:
  - `recorded_deg_s(ticks, idx)`: the episode's own action converted to
    deg/s - human recordings are raw evdev counts (x `DEG_PER_COUNT` /
    tick_dt), live-agent recordings already store deg/s.
  - `pursuit_deg_s(perception, k_p, k_lead)`: tracker-less
    `PurePursuit.steer()` on one frame's raw detection (`uv_rate=(0,0)`,
    `age_ms=0`) - explicitly NOT the exact live behavior, no
    extrapolation/lead from history.
  - `PursuitPipeline` (detector [+fallback] pair, snapshotted from the
    T1 panels at "add comparison" time) and `PolicyPipeline` (any
    `load_policy` kind) both expose one blocking `.predict(episode_dir,
    ticks, frames, idx)`. Frame policies forward on the image directly;
    vector/hybrid build+normalize the whole episode's feature matrix
    once (`build_base_matrix` -> `apply_normalization`, in that order -
    matches how `mountnav.policy.training` actually normalizes, base
    matrix first, *then* `stack_history` - doing it the other way
    around would silently normalize post-stacking columns against the
    wrong stats) and cache it per pipeline instance; a missing
    `data/policy_cache/<ep>.jsonl` raises `FileNotFoundError` once, then
    re-raises the same cached instance on every later frame instead of
    re-hitting disk every scrub.
  - `TimelineScreen` gained a "comparisons" panel: pick pursuit (uses
    the current detector+fallback panel + k_p/k_lead) or policy (a
    weights path), "Add comparison" snapshots it into a `Pursuit`/
    `PolicyPipeline` built on a background thread (mirrors
    `_apply_detector`'s worker pattern), listed with a colored dot +
    remove button. Per-pipeline prediction requests/caching/redraw
    (`_request_comparison`/`_launch_comparison`/`_apply_comparison`)
    directly mirror the screen's existing single-detector
    `_request_detection`/`_launch_detection`/`_apply_perception` flow,
    generalized from one global in-flight flag to one per pipeline id
    (no "epoch" concept needed here - unlike the main detector, a
    pipeline is never rebuilt in place, only added/removed, so its
    cache key is just `(pipeline id, frame idx)`). Same lag-tolerant
    philosophy as `_apply_perception`: a pipeline's arrow shows its
    latest result whenever it arrives, not gated on exact-frame match.
  - `FrameCanvas.set_comparison_arrows()` (`canvas.py`) draws arrows
    from screen center with their own fixed px-per-deg/s scale
    (`_CMP_PX_PER_DEGS=2.0`, clamped to `_CMP_MAX_R=90px`) - deliberately
    NOT the image-fit scale `set_pred`/`set_gt_bbox` use, since these
    are angular rates, not screen positions. Tag-based delete+recreate
    each redraw (count changes dynamically as comparisons are added/
    removed; negligible next to redrawing the actual video frame).
  - 7 new tests (`tests/test_comparison.py`) cover the pure functions
    (`recorded_deg_s`'s human-conversion/first-tick/live-agent-
    passthrough cases, `pursuit_deg_s`'s none-perception/no-detection/
    matches-`PurePursuit`-directly cases, `next_color` cycling) - the
    two `Pipeline` classes need a real detector/GPU model and aren't
    unit-tested (project convention: fast suite, no GPU). Manually
    smoke-tested both end-to-end outside Tk with real weights on
    synthetic (not real episode) data: `PolicyPipeline` against
    `policy_resnet18_h8_alldata.pt` produced a sane deg/s pair on a
    random RGB frame; `PursuitPipeline` against a real `HsvRingDetector`
    correctly returned `None` on a ring-less blank frame. Couldn't
    smoke-test the vector/hybrid feature path (no such checkpoint exists
    under `data/models/` yet) - it's a thin wrapper around already-
    tested `mountnav.policy.training`/`features` functions, not new
    logic, so this is lower-risk than the untested parts would suggest.
  143/143 tests pass throughout (136 + 7 new). Not visually verified
  live (no display here) - please try adding a couple of pursuit/policy
  comparisons against a real episode and confirm the arrows/colors/
  remove button behave as expected.

## Black-box/flicker bug, round 2: real fix (`update()` vs `update_idletasks()`) - 2026-08-23
User re-reported the same bug via screenshot after the `clam` ttk-theme
fix: still flickering to solid black on resize, and now visibly hitting
plain `tk.Entry`/`tk.Label` widgets too - which aren't ttk and were never
GTK-theme-affected in the first place, so the theme fix was necessary but
incomplete, not wrong. Actual root cause: `ViewerApp._fit_to_content()`
(`app.py`) called `update_idletasks()` before resizing the window -
idletasks only runs pending *geometry* callbacks, it never processes real
X/Wayland Expose events, so a freshly-packed widget can still be
completely unpainted (solid black backing store) the first time it's
shown, exactly matching the report ("hovering partly fixes it" - a Motion
event is one of the things that *does* force a repaint). Fixed by using
`update()` instead (forces a full event-processing pass, painting
included) before `geometry()`, plus one more `update()` after it so the
resize itself gets fully painted too. Not visually re-verified (still no
display here) - please confirm this time.

## T2.5: in-place episode trimming, triggered by 'c' - 2026-08-23
User request while still testing label_view: a way to permanently cut an
episode down to a chosen frame range from inside the timeline screen,
without a separate script. UX exactly as specified: 'c' marks the trim
start at the current frame, 'c' again marks the end (live status shows
the tentative range while scrubbing between the two presses), then an
explicit Confirm/Cancel button pair before anything touches disk - user
chose in-place overwrite over a new-directory copy when asked.

- New `mountnav/viewer/trim.py :: trim_episode(episode_dir, start_idx,
  end_idx, labels_path)` - pure, disk-mutating, kept out of Tk. Rebuilds
  `frames.bin`/`ticks.jsonl` as `.tmp` files, `os.replace()`s them onto
  the originals only once both are fully written, writes `manifest.json`
  last (recomputing `decode_failures`/`dropped_tick_fraction`/
  `addon_seq_gaps` for the kept subset the same way `EpisodeWriter.close()`
  would have, plus a new `"trim": {original_n_frames, start_idx, end_idx}`
  provenance field) - a crash mid-trim can't leave a manifest claiming a
  frame count the actual files don't back.
- Also trims `data/labels/ring_bboxes.json`: without this, ground-truth
  labels for this episode would silently point at the wrong frame (or a
  now-nonexistent one) after the index shift - the same *class* of silent
  label/frame mismatch as the gold/blue rim-color bug (2026-08-21), so it
  gets the same treatment: labels outside the kept range are dropped,
  labels inside it are reindexed to `frame_idx - start_idx`.
- Explicitly NOT handled (flagged in the module docstring rather than
  silently left broken): `data/policy_cache/<episode>.jsonl` is
  positional (zipped against `ticks` by list index, not an id field) and
  goes stale after a trim - rerun `scripts/cache_detections.py <episode>`
  before training/comparing against a trimmed episode again.
- `TimelineScreen`: 'c' bound alongside the existing `n`/`u` label keys;
  a status label + Confirm/Cancel row (hidden until both bounds are
  marked) sits above the detector panel. Confirm runs `trim_episode` on a
  background thread (mirrors `_apply_detector`'s worker pattern - a large
  episode's frames.bin rewrite shouldn't freeze the UI), then
  `_reload_episode()` re-reads everything from disk and clears every
  frame-idx-keyed cache (`_perception_cache`, `_cmp_cache`/`_cmp_shown`)
  - the old `self.frames` memmap still safely points at the pre-trim data
  until GC'd (Linux: `os.replace` doesn't disturb an fd/mmap already open
  on the old inode), it just isn't reloaded, so this is required, not
  just cleanup.
- 5 new tests (`tests/test_trim.py`, synthetic episodes only, no real
  recorded data): range selection keeps the right frames/ticks/manifest,
  provenance field, out-of-range rejection, label drop+reindex (including
  a same-frame-idx collision case: the surviving remap can land on the
  same new index a dropped label used to have - verified by content, not
  presence), and that no `.tmp` files are left behind. Also independently
  verified the underlying `asdict(tick)`-after-`read_episode` round-trip
  is lossless (`Tick.perception`/`.target` come back as plain dicts, not
  reconstructed dataclasses, per `read_episode`'s own `_tick_from_dict` -
  `asdict()` still round-trips them correctly since it only recurses into
  actual dataclass instances) before trusting `trim_episode` to reuse it.
  148/148 tests pass (143 + 5 new). Not live-tested against a real
  recording (no display here, and this one's destructive - please try it
  on a disposable/already-labeled test episode first, not a valuable one).

## Trim OOM'd the machine - real bug, root cause + fix, measured - 2026-08-23
User tried the trim feature above on a real ~6275-frame episode: it ate
all memory and Fedora's OOM daemon killed it (and PyCharm alongside it).
Root cause was exactly what it looked like: `trim_episode` went through
`read_episode`'s memmap, sliced the kept range, then called
`.copy().tobytes()` on it - `.tobytes()` forces the *entire* kept frame
range to materialize as one in-memory buffer, and on a several-thousand-
frame episode that's many GB, all at once, in a single Python object.

Rewrote `mountnav/viewer/trim.py` to never touch `numpy`/`read_episode`
at all: `frames.bin` is copied with plain `open()`/`seek()`/`read()`/
`write()` in fixed 16 MiB chunks (`_CHUNK_BYTES`) regardless of episode
size or trim range - peak memory for the frame copy is now a constant,
not proportional to anything. `ticks.jsonl` is handled the same way in
spirit: kept lines pass through unparsed (trimming never changes a kept
tick's content, so there's no need to reconstruct `Tick`/`Action`/
`Telemetry` objects at all - `seq`, needed for the frame-drop-accounting
recount, is read via a cheap per-line `json.loads` instead). Also added
two defensive checks before any write happens: `frames.bin`'s actual
byte size must match what the manifest implies, and `ticks.jsonl`'s line
count must match `n_frames` - both refuse-to-trim rather than silently
seeking into garbage if an episode's on-disk state doesn't match its own
manifest.

Measured before/after on a synthetic 3000-frame, 480x270 episode (1.17 GB
of frames.bin, well short of the real 6275-frame report - scaled down
only because /tmp on this machine is a 16 GB tmpfs, i.e. RAM-backed, and
a full-scale repro almost filled it and briefly broke the sandbox shell
mid-investigation; reproduced instead under the repo's real disk),
trimming to keep 2801 of 3000 frames:
- **old approach** (`frames[start:end].copy().tobytes()`, run standalone
  to isolate the exact call that broke): **3.2 GB** peak RSS, ~3x the
  1.09 GB actually kept (the `.copy()` and `.tobytes()` each hold their
  own full copy in memory simultaneously for a moment).
- **new approach** (`trim_episode`, real end-to-end run including the
  ticks/manifest/labels work): **67 MB** peak RSS - flat, not scaling
  with the kept range at all.
At the real 6275-frame scale (and likely a higher resolution than this
480x270 synthetic test), the old approach's memory use would have been
correspondingly larger still - consistent with taking the whole machine
down rather than just the one process.
6 new/updated tests (`tests/test_trim.py`) - the 5 from before still pass
unchanged against the rewrite (output format didn't change, only how it
gets there), plus one new test that forces `_CHUNK_BYTES` down via
`monkeypatch` to actually exercise the multi-chunk-boundary code path,
not just the trivially-single-chunk case every synthetic test above uses
(real episodes are always many chunks; a chunking bug that only breaks
across a boundary would sail through single-chunk tests). 149/149 tests
pass. Real memory numbers measured directly (`/usr/bin/time -v`) on a
synthetic episode - genuine before/after evidence this time, not just
"should be better."

## label_view round 2: raw multi-detection display - docs/label_view_detections_tasks.md - 2026-08-23
"It might be useful to run both detections simultaneously and pass both
results if available. For now I want to eyeball them." Today's viewer
only showed each detector's single fused top-1 pick - the raw
multi-detection reality (every YOLO box, the head's whole score field) was
invisible, and that's exactly where the known failure modes live (blue/
next-ring lock-on, head score saturation). `Detector` protocol untouched
(`detect(Frame) -> Perception` stays single-target) - this is all
additive viewer-side plumbing.

- **Extraction, additive methods on the detector classes themselves**
  (so it's covered by their own fast tests, no real model needed):
  `YoloRingDetector.all_boxes(frame, conf_floor)` (`yolo_head.py`) -
  every box above a floor independent of the detector's own live
  `conf_threshold`, sorted best-first. `DinoRingDetector`/
  `TrainedHeadDetector.score_grid(frame)` (`dino_head.py`/
  `trained_head.py`) - the whole per-patch score array, no localization
  step; factored `dino_head.py`'s cosine-sim-diff computation out of
  `score_patches` into a standalone `cosine_score()` so both the
  localized path and the new raw-grid path share it instead of forking.
  4 new YOLO tests (fake ultralytics-shaped result via `__new__` to skip
  the real-weights `__init__`) + 1 new dino test (`cosine_score` matches
  the pre-refactor inline computation).
- **`mountnav/viewer/rich_detections.py`** (new, mirrors `comparison.py`'s
  pipeline shape exactly): `BoxesPipeline`/`ScoreGridPipeline`, each
  `.compute(episode_dir, ticks, frames, idx)`. Key design point: the
  *compute-time* floor/nothing-filtered is always the full low-floor set
  (YOLO) or the full raw score array (heads) - a separate, freely
  mutable *display-time-only* attribute (`display_min_conf`/
  `display_threshold`) does the actual filtering at draw time, so a UI
  slider/entry changing it never triggers a recompute. `score_alpha()` -
  saturation-aware: a linear ramp over the raw score would look nearly
  binary (median score on real rim patches is 0.995 per
  `trained_head.py`'s own docstring), so alpha ramps from the display
  threshold to 1 instead. 6 new tests (fake detector objects, no GPU).
- **`canvas.py :: set_rich_detections(entries)`**: boxes drawn as
  rectangles in the pipeline's color, line width proportional to
  confidence, confidence value printed at the corner - the blue-ring
  lock-on case is literally two similar boxes, and making that visible
  is the whole point. Patch-scores drawn as per-cell rectangles using Tk
  canvas stipple bitmaps (`gray25/50/75`) as a coarse alpha
  approximation (no true alpha channel on canvas fills) - a few hundred
  cells is real per-redraw cost, acceptable for an eyeballing tool
  paused/scrubbing, heavier during Play with several score-grid entries
  active at once (noted, not solved - out of scope for "eyeball them").
- **`timeline_screen.py`**: new "raw detections" panel, same UX shape as
  T2's comparisons (add/list/remove, `next_color`, background-worker +
  per-(pipeline id, frame idx) cache, same lag-tolerant "show whatever
  arrived most recently" philosophy) - "Add detection display" snapshots
  either the main or fallback detector panel (whichever the user picks),
  derives display mode from the snapshotted kind (yolo -> boxes, dino/
  trained -> patch-scores; hsv/none rejected with a message), and each
  added row gets a live-editable threshold field (`trace_add` on its Tk
  var writes straight into the pipeline's display attribute and
  redraws - no recompute, per the design point above).
- Manually smoke-tested both pipelines end-to-end outside Tk with real
  weights on a synthetic (not real episode) frame:
  `BoxesPipeline`/`yolo_nano_full.pt` ran cleanly (0 boxes on pure
  noise, as expected); `ScoreGridPipeline`/`dino_mlp_full.pt` returned a
  (576,) score array matching the expected 18x32 grid
  (`DEFAULT_GRID_TARGET` (252,448) / 14px patches), max score 0.60 on
  noise (well under the 0.96 display threshold, alpha correctly 0.0).
  161/161 tests pass. Not visually verified live (no display here,
  same limitation as every prior round) - please add a couple of boxes/
  patch-scores displays against a real episode with a real ring in frame
  and confirm the overlay is actually legible.

## Black-box bug, round 3: the real recurring trigger + side panel too tall - 2026-08-23
User sent screenshots: the black-box/flicker bug from earlier still
persists, and separately the side panel (detector + comparisons + raw
detections + telemetry/action/label-status, all now stacked) is taller
than the window. Both screenshots showed the SAME detector-panel fields
stuck solid black in an otherwise-settled, non-resizing screenshot - not
a transient repaint-during-resize glitch like the first two rounds, a
*persistent* one. That ruled out `app.py`'s `_fit_to_content` fix as the
missing piece (it only runs once, right after a screen swap) and pointed
at whatever ELSE toggles widget visibility *after* that point.

Found it: `DetectorConfigPanel._show_fields()` (`detector_config.py`) -
called every time the kind combobox changes (`<<ComboboxSelected>>`),
which is exactly what setting up a detector/fallback pair does, well
after the one-time startup repaint. It `pack_forget()`s all 4 kind-
specific field frames then `pack()`s the selected one back - the exact
same class of bug, a new trigger site. Extracted the fix into a shared
`mountnav/viewer/tk_utils.py :: repaint_now(widget)` (calls `.update()`,
not `update_idletasks()` - see its docstring for why) and call it at the
end of `_show_fields()`. Also found and fixed the same latent bug in
`timeline_screen.py`'s trim-mode Confirm/Cancel buttons
(`_update_trim_ui()`'s `_trim_btns.pack_forget()`/`.pack()`) before it
got reported too - guarded with `winfo_ismapped()` so the fix (calling
`update()`) only fires on the actual hidden->shown transition, not on
every `_render()` call (this one runs every playback frame - an
unconditional `update()` there would be a real perf/reentrancy risk).

Also this round, three more UI asks:
- **Scrollable side panel**: wrapped `side` in a `Canvas` + `Scrollbar`
  viewport (same pattern `picker.py`'s episode list already used) -
  `side` itself keeps meaning "pack side-panel widgets here" unchanged,
  only what's around it changed, so no other line in `__init__` needed
  touching. `tk_utils.py :: bind_mousewheel(canvas)` - the standard Tk
  recipe (bind/unbind `bind_all` on the canvas's Enter/Leave, since
  individual child widgets like an Entry receive wheel events directly
  and never let them bubble to the canvas) - added here and to
  `picker.py`'s episode list (a separate, explicit ask: "add scroll
  abilities to files list" - it had a working scrollbar already but no
  wheel support, drag-only).
- **Collapsible panels**: `TimelineScreen._collapsible(parent, title)` -
  `tk.LabelFrame`'s own title isn't clickable, so this hand-builds a
  header `Label` (bound to toggle) + body `Frame` and returns the body -
  a drop-in replacement for the `tk.LabelFrame(...)` calls that built
  "detector"/"comparisons"/"raw detections" (their children's own
  `.pack(...)` calls needed no changes). Clicking the header
  collapses/expands the body and flips a ▾/▸ prefix; re-expanding
  reuses the same `repaint_now` fix, for the same reason.
164/164 tests pass (no new pure-logic surface here - this round is Tk
wiring only, and this repo's convention is Tk isn't unit-tested, only
the logic underneath it). Not visually verified live (no display here,
same standing limitation) - please confirm both the black-box fix and
that scrolling/collapsing actually work this time.

## Roadmap tracker created + items that were only ever spoken - 2026-08-23
User: "create a todo list with possible improvements across all the fronts...
ensure everything is in devlog... we create .md to track progress on the
different paths." New `docs/ROADMAP.md` - 39 tracked items across seven
paths (P1 model/loss, P2 inputs, P3 timing, P4 data, P5 evaluation, P6
perception, P7 thesis), each with status markers, plus a concrete "next
training round" recipe. Division of labour: ROADMAP.md tracks what is
in flight, devlog.md stays the chronological record of what happened and
why, `docs/ideas.md` (2026-08-06) remains the untouched pre-sequencing
parking lot, PROJECT.md keeps the original phase plan (now partly
overtaken by the policy work).

Items that had been discussed in session but never written down anywhere,
recorded here so the roadmap has a devlog backing:
- **Output-level model combination** (blend the frame and vector policies'
  outputs, or split axes - vector owns yaw, frame owns pitch) as an
  alternative to the feature-concat hybrid, motivated by the live evidence
  that their strengths are separable while the concat did not capture that.
- **Telemetry facing-rate as motion state**: every variant loses to
  `repeat_prev` at short horizons because none of them know the agent's own
  current turn rate. Facing-rate comes from the game's own telemetry rather
  than from our commands, so it supplies that signal without the inertia
  trap that rules out commanded-action history.
- **Wall/ground proximity inputs are blocked, not merely unbuilt**: no
  altitude (z lost since 12.0.7), no pitch telemetry (GetUnitPitch removed
  in 7.1), no depth channel - pixels are the only carrier of "terrain
  ahead" until a traversability head (PROJECT.md Phase 6) exists.
- **A second holdout course and a repeated take of one course**: one
  holdout proved fragile (the run5 contamination invalidated a day of
  conclusions), and two human takes of the same course would give the
  human-vs-human variance that the policy's error should be judged against.
- **The dirty runs are recovery STATES, not action supervision** - they are
  exactly the varied-situation coverage a DAgger phase wants, just with
  their actions ignored.
- **Detectors have never been retrained on the clean batch** (run21-25 is
  unlabeled and covers courses the detectors never saw); the policy's
  sensor is therefore slightly stale relative to its own training data.
- **Closed-loop evaluation should become the primary metric** (completion,
  corrections per run, medal time, dismounts): offline chunk RMSE has now
  failed three separate times to predict live behaviour - YOLO's per-frame
  table vs. live sustain, the dirty-vs-optimal offline wash vs. visibly
  different flying, and the persistence artifact at shift 1.

## Detection inputs round 1: box de-duplication + a 6x faster head - 2026-08-23

User's direction: "first of all we would work on the detection inputs",
with four pointers - fix bbox overlaps, optimize inference, add a
next-checkpoint class, and record more once detection improves.

### Sizing the overlap problem before fixing it
Boxes >= 0.25 conf, per frame, on the clean batch:

    run21 16.9% of frames have >=2 boxes  |  10.6% of those pairs <0.10 uv apart
    run22 20.5%                           |   5.9%
    run23 14.5%                           |  18.4%
    run24 12.5%                           |  14.9%
    run25  2.6%                           |  25.2%

Median pair separation 0.25-0.39 uv. **Most multi-box frames are two
different objects, not duplicates** - so de-duplication had to be
conservative from the start, and merging the "hard case" (current + next
checkpoint, the user's image #3) would place a phantom target between two
real rings, strictly worse than picking either.

### Why IoU cannot do it, and why IoS alone cannot either
Ultralytics' NMS suppresses by IoU at 0.7; a box 40% the area and *fully
contained* in another scores IoU 0.4 and survives. Intersection-over-
smaller (IoS) scores it 1.0 regardless of size ratio, so it removes nested
duplicates - `mountnav/perception/boxes.py`, transitive grouping via
union-find, `mode="best"|"union"`.

But shipping IoS alone would have been a real bug, caught by measuring
rather than by eyeballing. Over the 10-episode cache, 601 pairs matched
IoS 0.70, and separation tracked size disparity exactly:

    area ratio    n    median center separation
      1 -  3x    434            0.030      genuine duplicates
      3 -  8x     81            0.110
      8 - 15x     49            0.149
     15 - 40x     32            0.188      next checkpoint through the gate
     40+          5             0.151

Every wide merge was the same picture: a huge near ring (0.4-0.5 wide,
being flown at) swallowing a tiny distant ring (0.07-0.09 wide) visible
*through its opening*. Worst case run23 frame 493 - IoS 0.87, area ratio
34x, centers 0.39 uv apart. Containment cannot distinguish "boxed twice"
from "small object seen through a big one", and in this game the second
case is common because flying at a gate means looking through it.

Fix: refuse a merge when areas differ by more than `max_area_ratio`
(default 8x). Harm is deliberately asymmetric - a wrong merge deletes the
next-checkpoint ring, which is exactly the signal the two-class work is
meant to add; a missed merge only wastes a top-k slot. Both cases are
pinned by tests using the real run23 numbers, including one asserting
that *without* the guard the next checkpoint is deleted.

### What de-duplication actually changes
With the 8x guard, over all 10 episodes (20,579 boxes above 0.25):

    463 boxes removed (2.2%)
    multi-box frames 3256 -> 2939 (9.7% resolved)
    top-1 pick changed on 0 frames
    merged-pair separation: median 0.035, p95 0.137, max 0.195
      (without the guard: max 0.389, 64 pairs >0.15 apart; with it, 16)

**Top-1 never changes**, so the fused single-target path is untouched -
de-duplication only matters once `topk > 0`, i.e. it is a prerequisite
for P2.1 rather than an improvement on its own. Worth stating plainly so
it isn't credited with a win it didn't earn.

### Perception latency: the head was 5x more expensive than recorded
The devlog's long-standing "~10ms/frame" for the trained head was the
**GPU forward pass alone**. Measured end to end at 1920x1072 on the 3070,
`scripts/bench_perception.py`, 200 real run21 frames:

    head baseline (PIL, fp32)  : 50.88ms mean, 66.18ms p95
    head fast (GPU prep, fp32) : 13.39ms mean, 17.01ms p95
    head fast + half (fp16)    :  8.39ms mean, 10.53ms p95
    yolo (unchanged)           :  8.22ms mean, 10.23ms p95

Profile of the baseline: 21.7ms CPU preprocessing (PIL + HF
`AutoImageProcessor` resizing a 2MP frame in Python), 9.8ms GPU forward.
`preprocess_on_device` uploads the raw uint8 frame and resizes on the GPU
instead - 1.0ms. Counter-intuitive result worth keeping: resizing on the
**CPU first is slower** (cv2 INTER_AREA + small upload 3.42ms vs raw
upload + GPU resize 1.62ms) - a 2MP CPU resize costs more than the 6.2MB
PCIe transfer it avoids. fp16 halves the forward (10.2 -> 5.2ms); YOLO
nano gains nothing from fp16 (already 3.4ms inference + 2.2ms letterbox).

Agreement was measured, not assumed, because the heads were fit through
the PIL path: **0/200 detect-or-not flips**, mean `target_uv` shift
0.0031, p95 0.013 - far under one patch cell (~0.06 uv). fp16's shift is
marginally *smaller* than fp32-fast's. `fast`/`half` therefore default ON
in `TrainedHeadDetector` and `DinoRingDetector`; `fast=False, half=False`
reproduces the old numbers.

**Consequence for P2.2**: running both detectors on every frame now costs
~16.6ms instead of ~59ms, which removes the latency objection to giving
the policy separate YOLO and head slots. Re-caching all 10 episodes took
9.4 minutes at 19-24ms/frame including episode reads and JSON writes.

### Detection cache v2
`{"yolo": [[u, v, conf, w, h], ...], "head": [u, v, conf, scale] | null}` -
extents appended, so v1 caches still load (everything reads `b[0:3]`) but
de-duplication silently no-ops without them. The cache stores the **raw**
superset; de-duplication is a feature-builder decision so the threshold
stays sweepable. `policy/live.py` was truncating boxes to `[u, v, conf]`,
which would have left de-duplication working offline and silently dead
live - fixed.

### label_view: raw-detections review
`BoxesPipeline.visible()` applies conf filter then de-duplication as a
**display-time** transform over the already-computed box list, so raw vs
de-duped toggles with zero GPU work - a per-row `dd` checkbox flips it
live, and the add-row's checkbox + IoS entry lets two rows (raw and
de-duped) run side by side, distinguished by name (`+dd0.7`). The panel
also now mirrors the selected detector panel: a summary line showing what
`main`/`fallback` currently resolves to, and the display threshold
prefilled from that panel's own operating point instead of a fixed
default. Frames where the guard still merges boxes >0.15 apart, for
eyeballing: run4 1466/1463/2252/2249, run2 1448, run24 1444/1766,
run3 253, run1 1253.

### Two-class / two-head work: blocked on the label schema
`data/labels/ring_bboxes.json` holds **one bbox per (episode, frame_idx)**
(`upsert_label` replaces by that key). Two classes need a frame to carry a
current *and* a next ring, which the schema cannot express - a v2
(`boxes: [{bbox, cls}, ...]`, old rows upgraded to `cls: "current"`) plus
class selection in label_view has to land before any new labelling is
worth doing. Also relevant: 1582 labels exist across run1-20 and **zero on
run21-25**, and the earlier gold/blue hue split was removed on 2026-08-21
as a sampling artifact (`sample_rim_hsv` grabs the ring's interior glow,
not its rim) - so a colour-threshold shortcut to "which ring is this" has
already failed once and should not be retried as a hand-tuned rule.

Architecture note for when it unblocks: **two DINO heads are nearly free**
- the 5.2ms is the frozen backbone forward, shared; a second MLP over the
same patch grid costs ~0.05ms. Two heads rather than one 2-output head
also lets current/next carry independent thresholds, which they will need.
And the next ring is not merely a distractor to suppress: as its own class
it tells the policy where the line goes *after* the current gate, which is
what a human uses to choose an entry line - a new input, not just hygiene.

197 tests pass.

## Dataset assessment, project stages, two-class labelling - 2026-08-23

### What is actually on disk

Cross-referencing `data/course_plan.json` against `data/episodes/` and the
label file, by section:

    section   runs   frames   share   bbox labels
    optimal      5    12441   19.1%       287
    dirty       14    34673   53.1%       916
    control      1     2814    4.3%         2
    clean        5    15367   23.5%         0
    TOTAL       25    65295

Two bookkeeping gaps surfaced: **run14 (`river_rapids`) is planned but was
never recorded**, and **run15 was recorded but is missing from the course
plan** despite carrying 85 labels and being one of the four hardcoded MVP
holdout episodes. Neither had been noticed.

The `clean` section - the only section the policy trains on - carries
**zero labels**, so every detector in use was blind to the courses the best
policies were trained on.

### Section semantics (user's own characterization, recorded so it stops
### being tacit knowledge)

- `optimal` (run1-5) - was the optimal flight path, but dirty from initial
  dataset-preparation shenanigans; small scene variance (camera mostly
  locked on target), fast pace, low insight. **Detection only.**
- `dirty` (run6-20) - deliberately bad flight to pick up unusual positions.
  Largest scene variety, largest section. **Detection only** - its actions
  are not supervision, its *states* are coverage.
- `control` (run_control) - the original holdout idea. Leave alone; to be
  re-recorded.
- `clean` (run21-25) - good control patterns, camera mostly on target, with
  the slight delays of real human racing behaviour, recorded so the bot sees
  "I passed a checkpoint, now I rotate for the next one" rather than
  "maximize efficiency for the current checkpoint". **Decision + detection.**

### Training strategy (user's call)

Detection: **70% dirty / 15% optimal / 15% clean**, holdouts drawn per
section. Decision: **clean only**. Implemented as
`viewer.sampling.sample_by_section` and a "section mix" toggle in the
picker; a 200-frame batch comes out at exactly 140/30/30.

Holdouts are now **declared data** (`data/stages.json` per stage) rather
than a hardcoded set duplicated across `train_dino_head.py` and
`prepare_yolo_dataset.py` - which is how those two scripts came to disagree
about what a holdout was. The hybrid holdout is `run20` (dirty), `run4`
(optimal), `run22` (clean). Label sampling excludes them: labelling a
holdout episode defeats holding it out.

**`run22` is deliberately both the detection and the policy holdout.**
Otherwise the policy's holdout evaluation would run through a detector that
had memorised those exact frames - the holdout would only be holding out
half the pipeline.

### Project stages (`mountnav/stages.py`)

The artifacts were entangled: `dino_mlp_full.pt` meant "the head as of
2026-08-21" and nothing recorded which label set that was. A **stage**
freezes one generation across all three artifact kinds -
`data/{labels,models,policy_cache}/<stage>/` - declared in
`data/stages.json` with a README per directory.

Deliberately **no cross-stage fallback**. A silent fallback is exactly how
"which labels was this trained on" became unanswerable; if a stage has no
head trained yet, the path simply does not exist and the UI says so.

- `mvp` (archived): everything through today - 1582 single-class labels,
  the DINO heads, both YOLOs, six policy checkpoints, the v2 caches those
  detectors produced. Frozen so every devlog number stays reproducible.
- `hybrid` (active): the two-class world. Empty until labelling.

label_view gained a stage switcher in the picker; it moves the label file
and the detector panel's model defaults together, and marks an archived
stage "do not add labels".

### Label schema v2

v1 held **one bbox per (episode, frame_idx)** and could not express a frame
containing both a current and a next ring - the exact case two classes
exist for, so the schema had to change rather than gain a `cls` field:

    {"episode", "frame_idx", "seq",
     "boxes": [{"bbox": [...], "cls": "current"},
               {"bbox": [...], "cls": "next"}]}

`boxes: []` is an explicit "no ring visible" negative, distinct from a
frame that was never labelled (`has_label` tells them apart).
`load_labels` upgrades v1 records in memory and leaves a derived `bbox`
mirror, so `train_dino_head`, `prepare_yolo_dataset`, `fit_dino_centroids`,
`sweep_dino_thresholds` and `viewer.trim` keep working against either file
untouched. Writes are always v2 and the mirror is never stored, so the two
cannot drift.

One real bug caught by the existing trim test while doing this: `save_labels`
stripped `bbox` before upgrading, so a caller handing back a raw v1 record it
had never routed through `load_labels` (`viewer.trim` does exactly that) would
have had its labels silently deleted. Fixed by upgrading before stripping.

Labelling UI: `1`/`2` switch class, boxes are colour-coded in the overlay
(gold = current, blue = next), a frame holds one box per class, and drawing
a class again replaces only that class. `hsv_estimate` is no longer written -
it is documented as a misleading field (it samples the ring's interior glow
rather than its rim) and a colour rule built on it already failed once.

212 tests pass.

### Labeling scheme settled before the first label - 2026-08-23

`docs/LABELING.md` written with the four reference frames, because the MVP
set's real problem was never the count - it was that label 1 and label 800
did not mean the same thing.

**Extent: visible material only**, stated as one mechanical rule ("box the
pixels where you can see ring material") rather than per-case judgement.
The user's four examples originally read as two rules - "whole visible" for
a ring whose silhouette shows through foliage, "only the part" for one where
a fragment shows - but they collapse to the single rule, which is what keeps
it applicable at label 180.

Accepted cost, recorded so it is not rediscovered as a bug: **the box centre
stops being the ring centre.** The policy is unaffected (it consumes cached
detector output, never ground truth, so a *consistent* offset is learnable -
which is the real reason the rule must be mechanical); pure pursuit is
mildly harmed; and position-error numbers stop being comparable to the mvp
set's 27.5px. Not to be put in one table.

**Two independent axes, not one flat list.** Occlusion
(`clear`/`soft`/`solid`/`ring`/`self`) on every box; traversability
(`open`/`partial`/`blocked`/`unsure`) on `current` boxes only. Flattening
them would encode the correlation the scheme exists to *measure*.

- `self` (own mount) earns its own class as the one occluder that is opaque
  yet blocks nothing - the counterexample to "opaque implies blocked". Folds
  into `soft`, not `solid`, if it proves rare at 30 labels.
- Traversability is deliberately **not** collected for `next`: it is not
  observable from the current frame, and a guessed label is downstream
  indistinguishable from a measured one. `unsure` exists for the same reason.
- Severity is deliberately absent. Examples 1 and 2 collapse to the same
  cell despite looking nothing alike; box size is the partial proxy, and the
  gap is named rather than papered over.

**`edge` is derived, not labeled**: a box within ~20px of a frame border,
computed at analysis time from geometry. Keeps the threshold sweepable
instead of frozen, costs no keypresses. Two implementation notes recorded:
20px is asymmetric in normalized uv (0.021 in u vs 0.037 in v at
1920x1072), and the top border is post-telemetry-strip-crop. It measures
*near the edge*, not *truncated* - telling those apart by eye is unreliable.

**Small rings are skipped**, with the consequence stated: an unlabeled
region of a labeled image is a negative, so skipping distant specks trains
the detector to ignore them. Intended (it should reduce multi-ring
confusion) but it means distant-ring recall is measured against a ground
truth that excludes them.

Since only one `next` ring is realistically visible at a time, the policy's
`next` input can be a single slot rather than a top-k list - the schema
still allows several, at no cost.

Cross-product slices the scheme is built to support: **vision-hard /
flight-easy** (`soft`|`ring`|`self` x `open`) is the pure perception-failure
set and the best candidate for a metric that finally predicts live sustain
loss; **vision-easy / flight-hard** (`clear` x `partial`|`blocked`) tests
whether the policy learned anything beyond flying at whatever is detected.

Process: **30 labels, review, then the remaining 170** - the extent rule and
class boundaries are cheap to correct at 30 and expensive at 200.

### Two-class labeling UX built - 2026-08-23

`viewer/class_prompt.py` + rewritten `random_batch_screen.py`, matching
`docs/LABELING.md`. Live-driven end to end against real run21 frames in
both screens (headless Tk), not just unit-tested.

- **Class comes from the mouse button**, LMB = `current`, RMB = `next`.
  No mode to remember, and the in-flight box is tinted by class while
  dragging. A box started with one button and continued with the other is
  ambiguous, so the new button wins and the box restarts - verified.
- **Modal prompt, `Enter` for the common case.** Not a `Toplevel`+`grab_set`
  (a window create/destroy per box, ~300 times a session) but an inline
  panel that owns the keyboard while active; screens guard their own
  handlers with `if prompt.active: return`, so one place decides what a
  keystroke means. A key belonging to the *other* axis is ignored rather
  than written to the axis being asked. `Esc` discards the box rather than
  saving it unclassified.
- **Frames no longer auto-advance.** They can't: a frame may carry both a
  `current` and a `next`, and advancing on the first box would make the
  second unreachable without an order-dependent rule. `space`/`Enter`/`->`
  advances and **refuses on a frame with no record**, so a 200-frame batch
  cannot quietly return 180.
- **Undo is step-wise**: pending corner, then the last box on the frame
  (`pop_last_box`, which keeps the record so "undo a box" stays distinct
  from "un-label the frame"), then the previous frame.
- `add_box` enforces the asymmetry from the guide: at most one `current`
  (re-drawing replaces), several `next` allowed. Traversability on a `next`
  box raises rather than being silently accepted.

**Latent bug found while building the headless drive:** `FrameCanvas._redraw`
had `winfo_width() or 800` as its not-yet-laid-out fallback, but an unmapped
Tk canvas reports width **1**, not 0 - so the fallback never fired and the
image scale collapsed to ~1/1920, putting every click outside the image.
Invisible in the app (`ViewerApp._fit_to_content` forces a layout pass
first), but the guard was a lie and it made headless UI drives impossible.
Now treats <= 1 as unlaid-out.

227 tests pass.

### Labeling overlay: two-axis tints, live classification, undo everywhere - 2026-08-23

- **Boxes are tinted in halves** - left = occlusion, right = traversability -
  so both axes are readable off the frame without opening the label file
  (`viewer/label_colors.py`, one table shared by the overlay, the prompt's
  option list and the screens' legends, so they cannot disagree). 25%
  stipple rather than a solid fill: the whole reason to look at a labelled
  frame is re-checking the extent call, and a solid fill would hide the ring
  the box describes. `clear -> soft -> solid` runs blue -> purple as a
  severity ramp; `self` and `ring` sit off it (green, orange) because they
  are kinds of occluder, not degrees of one.
- **The box being classified stays on screen** and its halves fill in as the
  answers come (`ClassPrompt.ask(..., on_change=)`), so the class is chosen
  while looking at what it describes. An unclassified box has no tint at
  all, so "not answered yet" never reads as an answer.
- **Undo inside the prompt**: traversability -> occlusion (dropping the
  answer and its tint) -> discard the box. Same peel-back-one-step shape the
  screens already used outside it.
- **Tab / checkbox toggles the overlay** in both screens, for re-checking a
  frame unobstructed.

**Bug avoided while adding prompt-undo:** the prompt binds `u`/backspace,
which the screens already bind for their own undo. The prompt's original
`_unbind` called `root.unbind(key)`, which removes *every* handler for a
key rather than just its own - so closing the prompt once would have
silently killed the screen's undo for the rest of the session. `_bind` now
saves the previous binding and `_unbind` restores it; covered by a test
that shadows `u` and checks it comes back.

235 tests pass. Both screens driven end to end against real run21 frames.

### Box captions - 2026-08-23

Each labelled box now carries a small caption above it (`soft-open`, or just
`clear` for a `next` box), styled like the raw-detection overlay's
confidence readout. The half-tints are faster to scan but two adjacent hues
are easy to confuse at a glance, and a caption is what makes a screenshot of
a labelled frame quotable in the thesis. Unclassified boxes get no caption,
matching the no-tint rule: "not answered yet" never reads as an answer.

Caption placement flips *inside* the box when the box is flush with the top
of the frame - rings sit high on screen constantly while climbing, and text
drawn above such a box lands off-canvas and is simply lost. Verified against
a box at v0 = -1.0 (anchor flips nw, y stays on-canvas).

237 tests pass.

## First 30-label review (41 after recovery) - 2026-08-23

`scripts/label_stats.py --stage hybrid`, the checkpoint docs/LABELING.md
calls for. All numbers below are on 41 frames / 56 boxes.

### The two axes are perfectly correlated so far

    occlusion x traversability (current boxes)
                  open  partial  blocked   unsure
      clear          8        0        0        0
      soft          14        0        0        0
      solid          0        4        1        1
      ring           1        0        0        0
      self          11        0        0        0

**Every non-`solid` occlusion is `open`; every `solid` is not-open.** n=40,
zero exceptions. Two readings, both true:

1. It **validates the design premise** - `soft`/`self`/`ring` really do
   decouple vision from flight, `solid` really does couple them. That was
   the hypothesis the two-axis scheme was built on, and it holds.
2. It also means **axis B currently carries no information beyond axis A**.
   If the separation is still perfect at 200, the second keypress is
   redundant and traversability should be derived from occlusion rather than
   collected. Worth re-checking at 200 rather than deciding now - the
   interesting off-diagonal cells (`soft x blocked`: see-through foliage
   with something solid behind) are exactly the rare ones a 41-frame sample
   would miss.

### The vision-easy / flight-hard cell is EMPTY

`clear x partial|blocked` = **0**. That was one of the two headline slices
the scheme exists to isolate (does the policy do anything beyond flying at
whatever is detected?). If geometry blocks the line it is usually the same
rock that occludes the ring, so "clear view of a ring you cannot reach" may
be genuinely rare in this game - a real property of the domain, not a
labelling failure. **If it is still empty at 200, that ablation is not
available and should be dropped from the plan rather than reported as a
null result.**

The other slice is healthy: `soft|ring|self x open` = **26/40 (65%)** of
current boxes are "hard to see, easy to fly" - the pure perception-failure
set, and the best candidate for a metric that finally predicts live sustain
loss.

### The extent rule is being applied consistently

Median box area falls monotonically with occlusion severity:

    clear  0.0461      soft  0.0257      solid  0.0122      ring  0.0086

Exactly what visible-only extent predicts - more occlusion, less visible
material, smaller box. (Confounded with distance: solid-occluded rings may
simply be farther. Cannot separate without depth.) `next` boxes are 3.75x
smaller than `current` (median 0.0072 vs 0.0270), consistent with "the next
ring is farther".

### Decisions the guide asked to make at 30

- **`self` stays its own class.** 12/56 boxes (21%) - far from rare. My own
  "fold it if under ~10 boxes" rule of thumb was wrong: it was written for a
  200-frame set and applied to a 30-frame sample. `label_stats.py` now uses
  a **share** (5%), not an absolute count.
- **`unsure` is healthy** at 1/40 (2%) - used, but not as a dodge.
- **`soft` is the largest class** (30% of boxes). Foliage is everywhere;
  this is the dominant real-world occluder.
- **No `next` box is `clear`** (0/16). Every next ring is occluded by
  something - it is seen through or behind the current ring, or through
  terrain. Reinforces that `next` is structurally a harder detection target.
- **39% of frames carry both classes** - plenty of two-class signal.
- Coverage is well spread: 20 distinct episodes in 30 frames, no clumping.

### Two problems found

**1. `edge` proximity is 0/56.** Not one labelled box comes within 20px of a
frame border. Live failures concentrate during turns, when the ring is
sliding off the edge - if the label set never contains those, the detector
will be worst exactly where it matters most. Either the sampler is not
hitting turn moments, or border rings are being skipped as hard to judge.
**Needs a decision before the remaining labels.**

**2. "Holdout episodes must not be labelled" was wrong, and docs/LABELING.md
said so.** A holdout needs ground truth - that is how recall on it is
measured at all. What must not happen is *training* on it, which is the
dataset-prep split's job (`prepare_yolo_dataset.py` already puts holdout
episodes in `val`, using their labels). `sample_by_section` excludes holdout
episodes entirely, so the current batch will produce **zero val labels**.
The fix is a separate small val batch drawn from the holdout episodes, kept
distinct from the training batch - not a change to how the training batch is
drawn. `label_stats.py` now reports holdout frames as *val coverage* and
warns when there are none.

### Recovered: 11 stray labels written into the archived `mvp` set

The user labelled 11 frames while the UI was still on the `mvp` stage. They
were trivially identifiable - the last 11 records, the only ones carrying
`occlusion` fields and the only ones without the legacy `hsv_estimate` key -
so they were **moved to `hybrid` rather than deleted**: same rules, same
guide, same session, and 7 dirty / 2 optimal / 2 clean is close to the
intended mix. No duplicates with the existing 30. `mvp` verified back to
exactly 1582 records / 1389 bboxes / 193 negatives.

Two of the eleven are on `run4` and `run22` - hybrid holdout episodes - and
are kept deliberately, as the beginning of the val set (see problem 2).

Side effect worth recording: writing to `mvp` rewrote that whole file from
schema v1 to v2. Verified lossless (1582 legacy records intact, `bbox` ->
one `current` box, `hsv_estimate` preserved), so the archived set still
reproduces, but its file is now v2 on disk while its README describes v1.

**Prevented from recurring:** the UI now reopens on the last stage selected
(`stages.active`, `mountnav.stages.active_stage/set_active_stage`), so a
session can no longer quietly resume on the archived set.

237 tests pass.

### Mount-vs-world occlusion rule, and filtered label re-review - 2026-08-23

**The conflict the user hit:** `self` and `solid` occlusion often co-occur,
which made traversability look ambiguous - the mount says "traversable", the
terrain says "blocked". Their instinct was to mark those `unsure`.

Resolved without a redesign or losing the data, because the two occluders
are not symmetric:

- **Traversability is judged as if the mount weren't there.** `self` is a
  class precisely because it never blocks flight, so it can never make a
  ring less traversable; mount + terrain means the terrain alone decides.
  There was never a conflict - only one of the two is a candidate.
- **Occlusion prefers the world occluder** when both apply. Mount position
  is a transient artifact of camera placement and gone in 100ms; terrain is
  a fact about the world, and the persistent one is what a detector should
  learn from. `self` now means "my mount is the only thing in the way".

`unsure` keeps its original job (frames you genuinely cannot read) rather
than absorbing a resolvable case - which matters, since `solid x
partial|blocked` is already the thinnest populated cell at n=5.

**Filtered re-review** (`viewer/label_filter.py` + a panel in the picker):
pull up every frame matching a condition and walk it through the *same*
labeling screen. A rule that changes mid-session can then be applied
backwards instead of leaving a seam in the data - which is exactly what the
mount rule needs (`occl = self` -> the 12 existing `self` boxes).

Design notes:
- Frame-level conditions (section, episode) and box-level ones (class,
  occlusion, traversability, edge) compose differently on purpose: a frame
  matches if **any one of its boxes** satisfies all box-level conditions.
  Filtering `solid` finds frames *containing* a solid box.
- Negatives are a pseudo-class (`none`) rather than a separate mode, and can
  never satisfy a box-level condition - they have no boxes, so combining
  them with an occlusion filter must not smuggle them in.
- `edge` is derived here too, never stored, per-axis in pixels.
- Reuses `RandomBatchScreen` verbatim rather than growing a second editor -
  it already walks a list of (episode, frame_idx) and labels each, which is
  what reviewing is. Only a `title` was added so the header reads honestly.

Verified live: `self` -> 12, `solid`+`partial` -> 4, `next` -> 16,
negatives -> 1, `edge=near` -> 0, `episode~run2` -> 8 (substring, so it also
catches run21-25 - intended, and the `~` in the label says so).

249 tests pass.

## Hybrid pipeline built; small-data probe trained - 2026-08-23

### Stashing, applied to code

Same bookkeeping as the models/labels split, at the user's instruction:
adapt nothing, freeze the old, build new alongside.

- `scripts/mvp/` - the frozen single-class pipeline
  (`prepare_yolo_dataset.py`, `train_yolo.py`, `train_dino_head.py`,
  `fit_dino_centroids.py`, `sweep_dino_thresholds.py`) + a README saying
  explicitly not to add two-class support here. Every devlog number up to
  today came from this code; editing it in place would make those
  unreproducible while leaving nothing that reproduces them.
- `scripts/hybrid/` - new two-class versions, all `--stage`-aware, all
  reading holdouts from `data/stages.json` rather than a constant (the two
  mvp scripts each carried their own copy and had already drifted apart).
- `mountnav/perception/head_training.py` - the class-agnostic training/eval
  core, used **only** by the hybrid script. The mvp script keeps its own
  inline copies rather than being refactored onto the library, so "frozen"
  means frozen.

### Two heads, one backbone pass

`train_dino_heads.py` trains a head per class over a shared `PatchCache`,
so the DINOv2 forward is paid once per frame regardless of how many heads
are trained. Crucially **each head's negatives include the other class's
boxes**: the `current` head is explicitly taught to reject `next` rings
rather than never having seen one. That is the multi-ring lock-on failure
the two-class split exists to fix.

### The probe, on 41 frames - what it can and cannot say

    train 39 frames / val 2 frames        (holdout run20, run4, run22)
    current head:  38 boxes ->  359 positive patches
    next head:     16 boxes ->   23 positive patches

**The `next` head is not a model.** 23 positive patches, train accuracy
1.000 by epoch 81 - that is memorization of 23 vectors, not learning. Do
not read anything into its behaviour either way. The `current` head's 359
patches are within the range the original D1 head worked at (~350 from 45
labels), so it is the only one worth eyeballing live.

**There are no usable metrics at this size** and the table proves it: the
val split is 2 frames, so the `current` sweep reads "1 missed, 198.9px on
the other" across every threshold, and the `next` sweep has zero positives
(`fp_rate` 1.00 at score 0.90 falling to 0.00 at 0.98 - on n=2). Reported
here only to be explicit that they mean nothing; the value of this probe is
the live eyeball, nothing else.

This is a direct consequence of the holdout error corrected earlier today:
2 val frames exist only because 2 of the 11 stray labels happened to land on
`run4`/`run22`. A **separate val batch drawn from the holdout episodes** is
now the highest-value labelling work, ahead of more training frames - without
it there is nothing to measure against at any dataset size.

### YOLO probe result, and why 0.995 mAP50 means nothing

    per-class holdout metrics (yolo_2class.pt)
               class       P       R   mAP50  mAP50-95
        ring_current   0.990   1.000   0.995     0.945

**Do not quote this number.** The val split is **2 images, 2 instances**.
`ring_next` is absent from the table entirely because the val set contains
zero `next` instances - there is no class to score. A near-perfect mAP on
n=2 is a property of the sample size, not the detector, and this project has
already been burned three separate times by offline metrics that failed to
predict live behaviour. This is the same trap with a smaller n.

Training itself: 150 epochs in 1.9 minutes (39 images), YOLO11n, 2.6M
params, 2.1ms inference at 960px.

Sanity check on eight **training** frames (memorization, not generalization -
stated so it is not mistaken for a result):

- `current` head lands within ~0.03 uv of the labelled centre on all eight.
  Plumbing is correct end to end.
- `next` head fires on 3/8 and, on run8 f1157, returns a point 0.11 uv from
  its own `current` prediction - the two heads are not yet separating.
- **YOLO never emits `ring_next` at conf >= 0.25 on any of the eight.** With
  16 boxes it is untrained, exactly as predicted.

Flyable now via the `hybrid` stage in label_view / live control:
`data/models/hybrid/dino_head_current.pt` is the only one worth eyeballing.

`stages.default_model(kind, stage)` now resolves per-stage checkpoint names
(`mvp` has `dino_mlp_full.pt`/`yolo_nano_full.pt`; `hybrid` has
`dino_head_current.pt`/`yolo_2class.pt`), so switching stage in the UI no
longer leaves the detector panel pointing at a filename that stage never had.
Still no cross-stage fallback - candidates are only ever looked for inside
the named stage.

## decision / showcase split, class-aware detection - 2026-08-23

### A real bug: the two-class weights would steer at the wrong ring

`YoloRingDetector.detect()` took `conf.argmax()` over **all** classes. With
the two-class weights that means a `ring_next` box outscoring the current
one steers the bot at the next checkpoint - reintroducing, at the very last
step, the exact multi-ring failure the two-class split was built to remove.

Measured on 25 labelled frames: **3 of 25 would have steered at the wrong
ring.** The clearest is run12 f100 -

    boxes: ring_next 0.97, ring_next 0.35, ring_current 0.14

`detect()` would have picked the 0.97 `ring_next`. Fixed with a named
`target_class` (default `ring_current`), resolved to an id at construction;
weights that don't carry that name (the mvp single-class `ring`) leave the
filter inactive, so both generations load unchanged. `all_boxes()`
deliberately still returns every class - showing only the steering class
would defeat what a raw display is for.

### Class-aware de-duplication

Boxes gained an optional appended class name, and `dedupe_boxes` never
merges two boxes whose classes differ. This **supersedes the 8x size guard
for the case it was invented for**: a distant ring seen through a near one
is now rejected *exactly* rather than statistically. The guard stays as the
backstop for single-class weights and for same-class boxes at wild size
ratios.

`features.candidate_boxes` had to change `b[:5]` to `b[:6]` - stripping the
class before de-duplication would have silently reinstated cross-class
merging in the policy feature path while the viewer looked correct.

### The convention: `decision` vs `showcase`

The showcase panel borrowing its config from the detector panel was wrong
(user: "pure bad"). Two roles now, with no shared state:

- **`decision`** - THE pipeline. One detector (+fallback), one fused target,
  one action: what the bot would actually do on this frame.
- **`showcase`** - N independent observers, each carrying **its own**
  weights and thresholds via its own `DetectorConfigPanel`. Raw output only,
  never a fused pick.

The invariant that keeps them apart: **removing every showcase cannot change
what `decision` reports, and vice versa.** The `panel: main|fallback`
selector is gone.

Each showcase row now renders its full arguments, so two showcases of the
same kind are distinguishable by what actually differs:

    yolo:boxes            yolo_2class.pt conf_threshold=0.25 disp=0.15
                          48ms  2 boxes  IoU 0.86
    trained:patch-scores  dino_head_next.pt region_threshold=0.95
                          score_threshold=0.96 size_threshold=0.995 disp=0.96
                          9ms

Plus two additions: **per-frame latency** (so "is this flyable" is answerable
while comparing, not as a separate exercise) and **IoU against the frame's
ground truth** (so eyeballing becomes quantitative without an eval run).

Prediction boxes are coloured **by class**, sharing the label palette, so a
prediction and the ground truth of the same class come out the same hue and
agreement is visible without reading anything. Caption is `current 0.72`.

### UI compatibility note (deliberate, per the user's call)

Chosen path: **note the breakage, do not stash the UI, do not build
stage-invariant UI modules.** The UI is not what makes a stage reproducible.

What changed and will not match older screenshots or muscle memory:
- the `detector` section is now `decision`; `raw detections` is now
  `showcase` and has its own detector panel
- showcase entries no longer inherit from the decision panel; anything that
  relied on `panel: main|fallback` is gone
- `YoloBox` gained a `cls` field; `all_boxes()` returns 6-tuples
- prediction box colours are now class-derived, not per-pipeline

What is deliberately untouched, because this is the part that has to
survive: **the label schema, the detection-cache format, and checkpoint
`meta`.** The archived `mvp` stage still trains, evaluates and reproduces
exactly as before - only the affordances for driving it moved.

258 tests pass.

### Model-assisted labeling - 2026-08-23

The stage's YOLO runs per displayed frame and draws proposals; `a` accepts
the best `current`, `d` the best `next`. An accepted proposal becomes a box
and **then goes through the ordinary class prompt** - so nothing reaches the
label file that was not explicitly accepted and classified by hand. The
model saves the two corner clicks, nothing else.

Deliberate choices:

- **Configured from the stage, not another panel.** The stage's current
  detector is exactly the one worth being assisted by; anything else is a
  showcase question. Auto-disabled (and the checkbox greyed) when the stage
  has no trained YOLO.
- **Proposals ride the showcase overlay**, so they render the way every
  other prediction does - class-coloured, captioned `current 0.72` - and are
  visually distinct from the solid, tinted ground-truth boxes. No new
  drawing path.
- **Inference is off the UI thread**, keyed on a sequence number so walking
  frames quickly discards stale proposals rather than drawing them over the
  wrong image.

**Bug found by driving it end to end:** assist was re-requested on every
`_render()`, and `_render()` runs after each save. So accepting a `current`
proposal blanked the proposal list, and pressing `d` immediately after
failed with "no next proposal" - while also re-running inference on an image
that had not changed. Now keyed on the frame identity: same image, same
proposals, one inference. Verified both classes accepted on one frame with a
single inference.

Written into docs/LABELING.md with the warning that matters: a proposal
accepted out of laziness is a wrong label that also teaches the next model
to be wrong the same way - the one failure mode assisted labeling has that
hand labeling does not.

258 tests pass.

## Skip, coverage-prioritised sampling, model aliases - 2026-08-23

### The multi-active-ring mode has no honest label - so it gets skipped

User surfaced a race mode (run13, `mirror_of_the_sky_dash`) where **every
checkpoint is live at once and all of them render gold**. Their instinct -
"best bet as `current`, the rest as `next`, though this would pollute" - was
right to worry, and the mechanism is worse than dilution:

- In a sequential race `current` is grounded in a **game-state fact**: that
  ring is active, and the game renders it gold while upcoming ones are
  dimmer. That rendering difference is the strongest cue the two-class split
  has. Labelling gold rings `next` argues directly against it.
- Which ring is `current` here is a function of the **labeller's route
  choice**, not of anything in the pixels. Two visually identical gold rings
  differ in class only because someone decided to go left. There is no
  evidence to learn from, so the model learns noise - and learns to be
  uncertain exactly where it should be confident.

The semantically exact answer is probably *all of them are `current`* -
"a checkpoint you can fly through now" is true of each, and there is no
`next` because nothing becomes available later. That needs the **at-most-one-
`current` invariant relaxed**, which was itself the sequential case
generalised too far (my over-constraint, this frame is the counterexample).

**Parked at the user's call** - "avoid any contradictions, we don't have much
budget to fail". Correct call mid-batch.

But parking exposed a blocker: **there was no way to skip a frame.** `space`
refuses on an unlabelled frame and `n` would record "no ring visible", which
is actively false here - so the tool *forced* the contradiction being
avoided. Hence `s`:

- `n` = "I looked, there is no ring" (training signal).
- `s` = "there IS something here, not labelling it yet" (not data, either way).

Conflating them would teach the detector that a frame full of rings contains
none - the worst label the set could hold. Skips are excluded via one
chokepoint, `labels_io.trainable()`, so a future consumer cannot quietly
treat a skip as a negative; they stay out of the sampling pool, and
`review labels` -> class `skipped` finds them when the question is settled.

### Coverage-prioritised sampling

Uniform sampling within a section follows **episode length**, so long runs
dominate and short ones can go unlabelled entirely - and it compounds,
because the next batch is drawn the same way. Real coverage at 113 labels
showed it: run7/run9/run12 at 14 labels each while run13/run17 sat at 1.

`_draw_spread` now round-robins across a section's episodes in ascending
order of existing label count. Every episode gets its first frame before any
gets its second. Verified on the live set at n=7: picks came out run13(1),
run17(1), run18(2), run16(3), run19(4) - ascending coverage, with the
14-label runs untouched.

It is a priority, not an exclusion: at n=30 across 11 dirty episodes
everyone still gets ~2, which is the point.

Also confirmed rather than rebuilt: **deselecting episodes in the picker
already excludes them** from the random batch (verified - deselecting all but
run6/run1/run21 gave exactly 28/6/6).

### Model aliases

The 41-frame probe models are archived in place as
`dino_head_current_initial.pt`, `dino_head_next_initial.pt`,
`yolo_2class_initial.pt`. Convention: **a plain name is the current best, a
suffixed name is a frozen generation**, so `stages.default_model` keeps
resolving to the live one without knowing about generations.

### Retrain on 113 frames (2.8x the probe) - 2026-08-23

Probe models archived in place as `*_initial.pt`; new ones take the plain
names. Convention recorded in `data/models/hybrid/README.md`: plain = current
best, suffixed = frozen generation, so `default_model()` needs no knowledge
of generations.

    generation   frames  boxes   current head positives   next head positives
    _initial         41     56                      359                    23
    current         113    135                     1103                    56

**Metrics are still uninterpretable** - the val split is 2 frames, so
`P 1.000 / R 0.981 / mAP50 0.995` says nothing, the head sweep tables come
out empty (2 positives, 0 negatives), and `ring_next` is absent from the
YOLO table because val holds zero `next` instances. Recorded in the README
explicitly labelled as unquotable.

So the only honest comparison available is **behavioural, on frames neither
model was trained on.** run17 has exactly 1 labelled frame in the episode;
10 unseen frames from it:

    yolo  fires: new 9/10   initial 8/10   agree on 8
    head  fires: new 9/10   initial 9/10   agree on 9

Both generations agree with each other far more than they differ, which at
this sample size is the expected and uninformative outcome - it says the
retrain did not break anything, not that it improved anything. Consistency
is what the user reported wanting from more data, and 10 frames cannot
measure it.

**Training-set caveat**: labelling was mid-batch, so this generation saw
**89% dirty / 5% optimal / 5% clean** against the 70/15/15 target (the batch
is ordered dirty-first). It is weighted toward unusual attitudes and away
from clean racing lines until the batch completes - worth remembering before
reading anything into its behaviour on clean-section footage.

270 tests pass.

### Proposal review reworked: one at a time, in isolation - 2026-08-23

The first assist build drew every proposal at once with `a`/`d` accepting
the best of each class. User feedback, all of it fair:

- accepted proposals stayed on screen next to the box they had just become
- there was no way to *decline* one
- with several proposals and several saved boxes drawn together, "what is
  happening when I accept one and want to decline the second" had no
  answer visible on screen
- a proposal in the right place with the wrong class had to be thrown away
  and redrawn by hand

Reworked into a queue, decided one at a time:

    a  accept as predicted class
    f  accept as the OTHER class   (right place, wrong class)
    d  decline, move to the next
    x  dismiss all remaining

**While a decision is pending, only that proposal is drawn** - ground truth
and the other proposals are both suppressed. That isolation is what makes
the interaction legible: whatever is on screen is what the next keypress
applies to. Once the queue empties, proposals vanish and saved boxes return.

`f` earns its place: a proposal in the right place with the wrong class is
common, and throwing away a good box over a one-key correction would be the
worst trade in the loop.

Also fixed: during the class prompt the proposal *and* the box being
classified were both drawn - the same box twice. `_pending` now returns None
while a box is under the prompt, since the box under the prompt already is
that proposal, tinting live as the answers come in.

Drawing by hand, `n`, `s` and advancing all end a pending review - each of
them answers the frame another way, so a half-finished proposal queue is
moot. Verified end to end on run12 f100 (3 proposals): decline -> flip ->
accept, then dismiss-all, then a manual box, then advance; screen contents
checked at every step (`proposals=1 gt=0` under review, `proposals=0 gt=2`
after).

270 tests pass.

## Policy round 1: multi-box detection input, nothing else - 2026-08-23

User's sequencing: change **only** what the detector feeds the policy - all
candidate boxes instead of one fused pick - and hold everything else
(target shift, loss, normalization, facing-rate) for later modules, each
assessed the same way: offline against the clean baseline, then live.

Clarification that made this runnable today: the **cache already held every
box** (all YOLO candidates above a 0.10 floor). What was single-box was the
*policy input* - `fuse_detection` collapsing to top-1. So the change is
`topk 0 -> 3` on the existing `mvp` cache, which keeps it directly
comparable to `policy_*_h8_clean.pt` and needs no re-caching.

Also: `--model frame` is pixels-only, so multi-box cannot affect it. Only
vector and hybrid are in this experiment.

**Confound caught before it mattered:** the first run used `--stride 2`
(6552 chunks) against the baseline's `stride 1` (13104). Half the training
data would have been read as a multi-box effect. Re-run matched.

### The aggregate says it is worse. The aggregate is wrong.

    holdout run22, 2137 chunks
    candidate boxes/frame:  0 -> 36.7%   1 -> 44.0%   >=2 -> 19.2%

    ALL FRAMES                   rmse     yaw    pitch  amp_yaw
      clean (topk=0)            0.8161  0.9790  0.6111    0.68
      topk3                     0.8259  0.9958  0.6103    0.70     +1.2% worse

    multi-box frames (n=411)     rmse     yaw    pitch  amp_yaw
      clean (topk=0)            0.6231  0.7354  0.4853    0.84
      topk3                     0.6153  0.7491  0.4426    0.76     -1.3% BETTER
                                                                 pitch -8.8%

    single-box frames (n=941)
      clean (topk=0)            0.7942  0.9023  0.6688
      topk3                     0.8108  0.9282  0.6732             +2.1% worse

    no-detection frames (n=785)
      clean (topk=0)            0.9239  1.1619  0.5977
      topk3                     0.9331  1.1717  0.6069             +1.0% worse

**Multi-box input helps exactly where it can act and hurts where it
cannot.** Only 19.2% of frames carry more than one candidate; on those the
extra slots are signal, and on the other 80.8% they are twelve mostly-zero
columns that dilute. Averaged together the localised gain vanishes and the
dilution wins, so the aggregate reads as a 1.2% regression.

This is the **third** time an aggregate has hidden a mechanism in this
project (YOLO's per-frame table vs live sustain; the shift-1 persistence
artifact; now this). `scripts/compare_policies.py` exists so the slice is
computed by default from here on - the aggregate alone would have rejected
a change that works.

**Honest limits.** Effect sizes are ~1% and the multi-box slice is n=411;
that is not significance, it is a direction. The pitch improvement (-8.8%)
is the largest single movement and the only one that would survive a
sceptical reading. Amplitude went the wrong way on the multi-box slice
(0.84 -> 0.76, i.e. more timid) while RMSE improved - the hedging tradeoff
visible in miniature, and a reminder that the loss fix is still the
outstanding item.

**Design follow-up this exposes:** empty top-k slots cost something. The
presence flags are there, but the network still has to learn to ignore
twelve columns on 81% of frames. Worth trying a compact encoding (box
count + only-occupied slots, or attention over a variable set) before
concluding top-k is the right shape.

### Hybrid multi-box: a large RMSE win bought with timidity

    ALL FRAMES                   rmse     yaw    pitch  amp_yaw
      hybrid clean (topk=0)     0.8451  1.0277  0.6100    0.41
      hybrid topk3              0.8284  1.0100  0.5935    0.30    -2.0%

    multi-box frames (n=411)
      hybrid clean (topk=0)     0.7931  1.0061  0.4959    0.49
      hybrid topk3              0.7103  0.8828  0.4793    0.34   -10.4%
                                                                yaw -12.3%
    single-box frames (n=941)
      hybrid clean (topk=0)     0.8688  1.0113  0.6977    0.41
      hybrid topk3              0.8488  0.9896  0.6795    0.32    -2.3%

    no-detection frames (n=785)
      hybrid clean (topk=0)     0.8425  1.0578  0.5484    0.37
      hybrid topk3              0.8604  1.0933  0.5341    0.26    +2.1%

The multi-box slice improves **10.4%** (yaw 12.3%) - an order of magnitude
larger than vector's 1.3%, and unlike vector the aggregate improves too.
The mechanism-shaped pattern holds: biggest gain where multiple candidates
exist, a loss where there is no detection at all.

**But amplitude collapsed everywhere: 0.41 -> 0.30 overall, 0.49 -> 0.34 on
the very slice that improved.** The model bought its RMSE by predicting
smaller motions. That is textbook MSE regression-to-the-mean, and it is
precisely the failure the user reported live ("new policy almost doesn't
control the yaw"). A 10% RMSE gain that arrives with a third less yaw
authority is very plausibly *worse* to fly.

The amplitude column exists for exactly this and earned its place on its
first real use. Without it this would have read as an unambiguous win.

### Vector vs hybrid, amplitude

    vector clean 0.68   vector topk3 0.70
    hybrid clean 0.41   hybrid topk3 0.30

The vector model retains roughly twice the yaw authority of the hybrid, and
multi-box left it slightly *better* (0.68 -> 0.70) rather than worse. That
matches the user's live verdict exactly - "vector is very precise and snappy,
yaw is addressed" against the frame/hybrid models being weak on yaw - and it
is the same 512-wide-branch-drowns-64-wide-branch problem from 2026-08-23,
now visible in a number rather than only in a live impression.

**Live candidate ordering for this round:** vector-topk3 first (real
mechanism gain, amplitude intact), hybrid-topk3 second and specifically
watching whether it feels more sluggish than its RMSE suggests. If it does,
that is a *confirmed* prediction from an offline metric rather than another
surprise - which would itself be the first time offline numbers anticipated
live behaviour in this project.

**Fourth instance of the metric trap, but the first one caught in advance.**
The previous three (YOLO per-frame vs live sustain, dirty-vs-optimal wash,
shift-1 persistence artifact) were all discovered after the fact.

### Discoverability fix: newly trained policies were invisible in the UI

User could not find the topk3 policies. Two causes, both worth recording:

1. They are in `data/models/mvp/`, which is **correct**: they consume mvp
   detector outputs (the cache they trained on), and `policy/live.py` loads
   `yolo_nano_full.pt` + `dino_mlp_full.pt` from mvp to match. Flying them
   under hybrid detectors would feed a different input distribution than
   they were trained on. Hybrid policies will appear in
   `data/models/hybrid/` once a hybrid cache exists.
2. `default_model("policy", ...)` used a **hardcoded candidate list**, which
   goes stale the moment a new experiment is trained - so two brand-new
   checkpoints resolved to neither.

Fixed by resolving policies via `MODEL_GLOBS` - newest `policy_*.pt` in the
stage wins - while detector kinds keep their ordered candidate lists, where
the preference is genuinely semantic (a two-class head beats a single-class
one regardless of mtime). New `tests/test_stages.py` pins both behaviours,
plus the no-cross-stage-fallback rule.

**Test-pollution bug found while adding those tests.** `active_stage(path=
STAGES_FILE)` binds its default at *definition* time, so monkeypatching
`stages.STAGES_FILE` does not reach it - the test wrote to the real
`data/stages.json` and flipped the active stage to `mvp`, which would have
silently reopened the user's labeling UI on the archived set. Restored to
`hybrid` and the test now passes `path` explicitly. Worth remembering: any
module constant used as a default argument cannot be monkeypatched.

## First TRUE two-class policy round - 2026-08-23

### Correction: the previous round was not what the user asked for

User asked for "multiple boxes" right after building two-class detectors;
that meant multi-**class**. I read it as multi-**candidate** (`topk`), said
so explicitly, and trained on the single-class mvp cache. Those checkpoints
are internally consistent and their slice/amplitude findings stand, but they
are not the experiment that was asked for. Should have flagged the ambiguity
instead of picking a reading and running with it.

Naming contributed: `policy_hybrid_*` means the hybrid *architecture*
(frame+vector), not the hybrid *stage*. New checkpoints use `_perclass` /
`_pooled` in `data/models/hybrid/` so the two senses stay apart.

### Built: cache v3 + per-class feature blocks

`scripts/hybrid/cache_detections.py` writes class on every YOLO box and two
head slots (`head_current`/`head_next`), plus a `head` alias so v2 readers
still load it. `FeatureConfig.per_class` gives each ring class its own
detection block with **independent** last-known position, age and velocity -
shared state would let a `next` sighting reset the `current` ring's age, so
the policy would think it still sees a ring it had lost (pinned by test).

### The 2x2 that separates detector from layout

    vector, clean, holdout run22, shift 1, topk 3     holdout rmse
      mvp cache (single-class detector), pooled          0.826
      hybrid cache (two-class detector), pooled          0.799   -3.3%
      hybrid cache (two-class detector), per-class       0.857   +7.3%

**The two-class detector helps; the per-class layout hurts.** Running the
pooled control on the new cache was what separated them - without it the
per-class run (0.857) would have read as "two-class detection made things
worse", which is the opposite of what happened.

Notable: the new detector improves policy inputs despite being trained on
~180 labels against mvp's 1389. Better class structure beat 8x the labels.

### Why per-class hurts, measured

Not empty-slot dilution - the `next` block is populated on **81.7%** of
frames. The problem is what populates it:

    head_current vs head_next, both firing (n=11077)
      median separation 0.324 uv
      within 0.10 uv (same point): 12.3%

    YOLO current+next both >= 0.25 conf: 442 frames
      55.2% are the SAME BOX (<0.10 uv apart)

So on the majority of frames where both YOLO classes fire, they are firing
on **one ring, labelled twice**. The `next` head - 56 positive patches, train
accuracy 1.000 by epoch 161, i.e. memorised rather than learned - fires on
82% of frames, largely spuriously. The per-class layout therefore hands the
policy 20 extra columns that are a noisy near-duplicate of the current
block, and paying 7.3% for that is unsurprising.

**This is a detector problem, not a layout problem.** The per-class input
shape is the right idea and should be re-tested once the `next` class has
enough labels to be a real detector - which is precisely what the ongoing
labelling batch is for. Retesting it before then would only re-measure the
noise.

## Labeler batch planning rebuilt - 2026-08-23

Four requests from real use, one of which exposed a bug I had introduced.

### Bug: every pick landed in the first 8% of every episode

`_draw_spread` built a per-episode queue spread across the whole run with
`sample_pool`, then consumed it with `pop(0)` - taking only the earliest
entries. Measured before the fix, across six episodes:

    run1  median 0.20 through the episode, max 0.20
    run10 median 0.03, max 0.07
    run16 median 0.04, max 0.06

The user reported it as "selects same starting region from each run", which
is exactly right. Every batch was re-serving the opening.

### Rebuilt as `plan_batch`

- **`spread_over_timeline`** splits each episode into 20 spans, counts
  existing labels per span, and serves the emptiest first. After: medians
  0.11-0.29, spanning the run instead of clustering at its start.
- **`allocate_by_coverage`** distributes a section's quota inversely to
  label *density* (`labels/frames`, Laplace-smoothed so a zero-label
  episode gets a large-but-finite weight). Density rather than count,
  because reaching the same coverage in a 4000-frame run takes more labels
  than in a 1600-frame one. Largest-remainder apportionment, so the parts
  sum exactly to the quota.

  Verified on the dirty section, n=200: run16 at 0.39% coverage got 25
  frames, run12 at 0.83% got 12 - a 2.1x ratio against a 2.1x coverage gap,
  which is the intended behaviour. (The user's "10% vs 1% -> 1 vs 10"
  example is the same rule at a 10x gap; current coverages only span 2x.)

- **`holdout_only`** targets the validation episodes instead of avoiding
  them. Previously impossible through the UI, which is why the val set has
  been 2 accidental frames all day and nothing has been measurable.
- **Editable section percentages**, normalized, so `0/50/50` gives a pure
  optimal+clean batch.
- **Episode exclusions persist** across screen rebuilds. `ViewerApp._swap`
  destroys the picker on every navigation, so exclusions were silently reset
  every time a batch was started and returned from.

Verified end to end on the live label set: timeline spread, allocation
ratio, validation-only draw (`{run20: 21, run4: 4, run22: 4}`, titled
"validation labeling"), custom mix, and persistent exclusion. 19 new tests.

## First real validation measurement - 2026-08-23

The user labelled **32 holdout frames** (run4 12, run22 11, run20 9 - 29
`current` boxes, 14 `next`, 3 negatives). That is the first genuine
validation set this project has had; every previous number in this stage
was computed against 2 accidental frames and explicitly marked unquotable.

### YOLO, three generations, same val set

                     ring_current                    ring_next
    labels      P      R   mAP50  mAP50-95      P      R   mAP50  mAP50-95
     41f     0.715  0.862  0.895   0.745     0.991  0.571  0.610   0.515
    113f     0.776  0.862  0.908   0.800     0.889  0.643  0.737   0.611
    213f     0.964  0.922  0.946   0.852     0.979  0.714  0.889   0.783

**Every metric improves monotonically with label count** - a clean data
scaling curve, and the first defensible result of the hybrid stage.

The largest single movement answers the user's own complaint. They reported
"current fires on next", which is a `ring_current` **precision** error, and
`ring_current` precision went **0.715 -> 0.964**. The reported symptom is the
measured fix.

Remaining weak spot: `ring_next` **recall 0.714** - roughly 29% of next rings
still missed - against precision 0.979. So the next-class detector is
conservative rather than confused: when it fires it is right, but it stays
quiet too often. That is a different failure from the one at 41 labels
(recall 0.571, precision 0.991) and it is improving in the right direction.

### DINO heads, same val set (score 0.96 / region 0.95 / size 0.995)

    head                        n_pos  recall  fp_rate  med_px
    current  41f                   29    0.86     0.67    29.4
    current 113f                   29    0.86     0.67    23.7
    current 213f                   29    0.86     0.67    18.2

    next     41f                   14    0.50     0.39   360.4
    next    113f                   14    0.79     0.78   360.4
    next    213f                   14    0.71     0.44    58.6

The `current` head's recall and false-positive rate are **identical across
all three generations** - only localisation improved (29.4 -> 18.2px median,
-38%). More data made it more accurate where it already fired, and did not
change what it fires on at all. That strongly suggests the operating
thresholds, not the training set, are what bound its recall; the 0.96/0.95
values were swept for the *mvp* single-class head and have never been
re-swept for these. Worth doing before adding more labels on its account.

The `next` head's 360px median error at 41f and 113f means it was localising
essentially at random when it fired - consistent with 23 and 56 positive
patches being memorised rather than learned. At 156 patches it finally
localises (58.6px) and its false-positive rate halves (0.78 -> 0.44), though
recall dipped 0.79 -> 0.71. Small numbers (n=14) so the dip is not
necessarily real.

### Caveat that still applies

32 val frames is enough to rank generations and to catch a 360px failure. It
is not enough for a confidence interval on any single number, and the val
set is drawn from three episodes, so it measures those courses rather than
the game. Both worth stating whenever these numbers are quoted.

## Live control UI modernized - 2026-08-23

### Functional blocker fixed first

`policy.live.build_feature_runtime` hardcoded **mvp** weights and a **single**
head. A two-class policy flown that way would have been fed single-class
detections - a different input distribution than it trained on, failing
confusingly rather than obviously.

Now `cache_detectors(stage, device)` resolves what the stage actually has:
one head per ring class where they exist (cache v3), the single `head` slot
otherwise, so one code path serves both generations. The stage comes from
the **checkpoint's own `meta["stage"]`**, not the UI - a policy is flown
against the detectors that produced its features, and `train_policy.py` now
records the stage for exactly that.

### UI changes

- **Stage selector** at the top, mirroring label_view. Sets the default
  folder for both detector panels and the policy weights, persists via
  `stages.active`, and reports what the stage holds
  (`2-class heads (current, next)`, or `single-class  [archived]`).
- **Policy is the default steering mode.** Pursuit stays selectable as the
  geometric baseline, but it is no longer what the tool opens on.
- **Only the arguments a mode uses are shown.** `k_p`/`k_lead` are hidden in
  policy mode, plan-tick in pursuit mode, and the two detector panels are
  hidden entirely under policy - a policy's detectors come from its stage,
  so those panels were misleading rather than merely unused. The two
  policy-only checkboxes hide with them.
- **Policy weights via file picker**, filtered to `policy_*.pt` and opening
  in the stage's model directory.
- **Record dir is generated on demand** (`gen` / `clear` buttons) instead of
  being re-derived on every keystroke by a `trace_add` on six variables. A
  path that rewrites itself while you are editing it is worse than one that
  fills in when asked.

Verified headless across mode switches: policy mode shows 4 rows and 4
checkboxes with detectors hidden; pursuit shows 4 rows, 2 checkboxes,
detectors visible; switching back restores exactly. Stage switch re-points
policy and detector defaults and updates the note.

**Bug found while building it:** the first `_show_steering_fields` asked each
widget `winfo_manager()` to decide between grid and pack - but a *hidden*
widget reports no manager, so on the second switch it picked the wrong
branch and raised `TclError: cannot use geometry manager "grid" ... pack is
already managing`. Grid rows and pack checkboxes are now tracked in separate
lists rather than inferred at hide-time.

Checkbox semantics left alone at the user's request - to be revisited.

### Model folders grouped by kind - 2026-08-23

`data/models/<stage>/{yolo,heads,policies}/`. The hybrid stage had reached
nine files of three kinds and gains three more per retrain.

**Two levels, not three.** A `policies/vector/` level was considered and
rejected: architecture is already in the filename *and* inside the
checkpoint (`load_policy` dispatches on `checkpoint["kind"]`), so it would
add nesting without information - and would separate the `_pooled` and
`_perclass` variants that exist to be compared against each other.

`stages.model_path()` routes by filename prefix (`policy_`/`yolo_`/`dino_`),
so **every existing call site kept working unchanged** - the migration
touched the two browse-dialog initial directories and the two training
scripts' output paths, nothing else. A file left at the old flat location
still wins, so a partly-migrated stage keeps resolving; `default_model`
globs both locations for the same reason.

`kind_dir(kind, stage)` is the new browse location, so the file pickers open
where the checkpoints actually are instead of a mixed folder.

Verified after the move: both UIs resolve heads, YOLO and policies in both
stages, and a stage switch re-points all of them. 307 tests.

### `skip class prompt`: defer both axes, never default them - 2026-08-23

First pass skipped only traversability; the user meant **both** - an accepted
YOLO proposal was still prompting for occlusion. Now the checkbox turns the
class prompt off entirely: a drawn box or accepted proposal saves
immediately, one keypress per proposal.

The design decision that matters: those boxes are recorded with **no**
occlusion and **no** traversability, not with defaults. `add_box` accepts
`occlusion=None` and omits the field. Writing `clear` for a box nobody
looked at would be a wrong label - it teaches something false and is
indistinguishable from a real answer later, which is the one failure mode a
missing value does not have.

Both axes gained an `unset` value in the review filter, and `label_stats`
reports the counts, so filling them in later is a filter query. Deferring is
only safe if the deferred boxes can be found again.

Also fixed while wiring it: a `next` box was matching the `unset`
traversability filter, since it has no axis B. It has none *by design*, so
it is not "unanswered" - traversability filters now only consider `current`
boxes.

**Cost, stated plainly:** the condition predictor stops gaining training
data while this is on. Correct trade while detector precision is the
bottleneck, but axis B is parked rather than progressing.

323 tests.

### Label audit + "unset" made the default - 2026-08-23

User: "don't invent any new labels, and clean data if they have been saved."

Audited both stages first rather than assuming a cleanup was needed:

    hybrid   236 current boxes   occlusion + traversability (all answered)
              94 next boxes      occlusion only (correct - no axis B)
              12 skipped
    mvp     1389 boxes           no class fields (v1, predate the axes)
    ISSUES: none

No invented values, no out-of-vocabulary occlusion/traversability, no `next`
box carrying traversability, no malformed boxes. **Nothing to clean** - said
plainly rather than manufacturing a fix.

Made the instruction structural anyway: `add_box`'s `occlusion` now defaults
to **None**, not `DEFAULT_OCCLUSION`. Previously a caller that omitted it got
a silent `clear` - a real-looking answer nobody gave. `DEFAULT_OCCLUSION`
survives only for the class prompt's `Enter` shortcut, which is a deliberate
keypress by the labeller.

That closes the only path by which an invented label could have appeared,
rather than relying on every future caller remembering to pass the argument.

## Condition predictor: class balance + other theories, under grouped CV - 2026-08-23

User asked to test a balanced class distribution and "any other theories
that might work". First problem: **the holdout carries 1 constrained box**,
so nothing about traversability is measurable there. Switched to **5-fold CV
grouped by EPISODE** on the training set - the project's own methodology
(frames within a run are near-duplicates, so a box-level split leaks the same
ring into both sides and inflates everything).

Single-run results looked promising and separated cleanly:

    baseline, interior only     AUC 0.81
    balanced, all features      AUC 0.80
    baseline, all features      AUC 0.71
    no patches                  AUC 0.55-0.70

Repeating each with **5 different fold assignments** killed most of that:

    configuration                 features        trav AUC (mean +- sd)
    baseline (mlp, pos_weight)    all                 0.66 +- 0.02
    baseline (mlp, pos_weight)    interior only       0.68 +- 0.03
    baseline (mlp, pos_weight)    no patches          0.66 +- 0.04
    balanced (undersample open)   all                 0.69 +- 0.02
    balanced (undersample open)   interior only       0.66 +- 0.06
    linear probe                  all                 0.67 +- 0.02
    linear probe                  no patches          0.58 +- 0.04

**Everything lands at 0.66-0.69.** The 0.81 was a fold assignment, not a
configuration - a reminder that with ~41 constrained boxes across 20
episodes, a single CV run has enough variance to invent a 0.1 AUC gap.

Findings that do survive:

- **Balancing barely matters.** `pos_weight` in the loss was already doing
  the job; explicitly undersampling the majority moved it 0.66 -> 0.69, well
  inside the spread. The class imbalance was not the bottleneck.
- **Linear is not worse than the MLP** (0.67 vs 0.66), which says capacity is
  not the bottleneck either.
- **Patch features carry real signal, but less than hoped.** Dropping them
  entirely only falls to 0.58-0.66 depending on the head - so box geometry
  and detector confidence alone get most of the way. That is a weak result
  for the DINOv2-embedding premise.
- **Interior-only vs interior+margin is indistinguishable** (0.68 vs 0.66,
  sd 0.02-0.03). My design argument that the margin was essential is
  unsupported at this data size - not refuted, just not visible.
- **GT boxes vs matched predictions was also a wash** (0.76/0.77 single-run),
  so the train/inference mismatch is not currently the limiting factor.

**Conclusion: ~0.68 AUC is not usable as a policy input** (the 0.7 bar in
`train_condition.py` exists for this). Nothing in the model or sampling is
the bottleneck - three independent knobs (balance, capacity, feature set)
all move it by less than the noise. It needs more constrained examples, and
with `skip class prompt` on it will not get them.

### Orphaned labels found while running this

The sweep crashed on `data/episodes/live_policy_hybrid_h8_clean_1` - a
live-control recording that was labelled and later deleted. **23 hybrid
labels (and 121 mvp ones) point at episodes that no longer exist.** Reading
one raises `FileNotFoundError` deep inside `read_episode`, so a single
orphan would have taken down the next detector training run.

`labels_io.trainable()` now drops them by default (`require_episode=True`)
and `orphans()` reports them, so `label_stats` prints:

    !! 23 labels point at MISSING episodes and are excluded:
       {'live_policy_hybrid_h8_clean_1': 11, ...}

Dropped, not deleted - each is real labelling work recoverable by restoring
the episode, and that is the user's call to make.

326 tests.

## Detector generation 4 (444 labels) - 2026-08-23

    labels   frames  boxes   current   next
     41f         41     56        40     16
    113f        113    135        99     36
    213f        213    262       189     73
    444f        444    567       402    165

### YOLO, same 32-frame val set throughout

                     ring_current                    ring_next
    labels      P      R   mAP50  mAP50-95      P      R   mAP50  mAP50-95
     41f     0.715  0.862  0.895   0.745     0.991  0.571  0.610   0.515
    113f     0.776  0.862  0.908   0.800     0.889  0.643  0.737   0.611
    213f     0.964  0.922  0.946   0.852     0.979  0.714  0.889   0.783
    444f     0.964  0.927  0.950   0.822     1.000  0.916  0.925   0.815

**`ring_next` recall 0.714 -> 0.916.** That was the standing weak spot - the
class was conservative, right when it fired but silent on ~29% of next
rings - and doubling its boxes (73 -> 165) largely closed it. Precision
reached 1.000 on this val set.

`ring_current` is essentially flat (P 0.964 both generations, R 0.922 ->
0.927); mAP50-95 dipped 0.852 -> 0.822, which at 29 val boxes is noise, not
a regression. The current class appears to have saturated what this val set
can resolve.

### DINO heads

    head                        n_pos  recall  fp_rate  med_px
    current  41f                   29    0.86     0.67    29.4
    current 113f                   29    0.86     0.67    23.7
    current 213f                   29    0.86     0.67    18.2
    current 444f                   29    0.93     0.33    17.0

    next     41f                   14    0.50     0.39   360.4
    next    113f                   14    0.79     0.78   360.4
    next    213f                   14    0.71     0.44    58.6
    next    444f                   14    0.86     0.56    70.5

**Correction to an earlier call.** After three generations of identical
recall (0.86) and false-positive rate (0.67) I concluded those were
*threshold*-bound rather than data-bound, and recommended re-sweeping the
operating point instead of labelling. Wrong: at 373 training boxes both
moved sharply - recall 0.86 -> 0.93 and **fp_rate 0.67 -> 0.33**. Halving
the false-positive rate is the more valuable half, since a head firing on a
ringless frame hands the policy a phantom target.

The mistake was reading three flat generations as a plateau when 41 -> 213
boxes was simply too narrow a range to move a decision boundary. "Flat
across generations" needs a wide range before it means anything.

The `next` head improved recall (0.71 -> 0.86) but its false-positive rate
rose (0.44 -> 0.56) and localisation slipped (58.6 -> 70.5px). At 14
positives the direction is not trustworthy, but it is now firing more often
*and* more often wrongly - the original complaint's shape. Still 281
positive patches at train accuracy 1.000, so it remains much the weaker head.

### Standing caveat

Training data has grown **14x** while val has stayed at **32 frames**. Every
number above rests on 29 `current` and 14 `next` boxes. The val set is now
the weakest link in every comparison here.

## Detector generation 5 (921 labels) - measured on a real val set - 2026-08-23

The user labelled **400 more training frames and 100 val frames**. Val went
32 -> 132 frames (116 `current`, 61 `next` boxes, up from 29/14), which is
the first holdout in this stage big enough to trust.

### Every YOLO generation, re-evaluated on that one val set

                        ring_current                      ring_next
    labels        P      R    mAP50  mAP50-95      P      R    mAP50  mAP50-95
     41f       0.769  0.891  0.906   0.736     1.000  0.456  0.599   0.430
    113f       0.833  0.922  0.931   0.810     0.935  0.574  0.715   0.524
    213f       0.913  0.948  0.964   0.834     1.000  0.671  0.786   0.601
    444f       0.973  0.937  0.975   0.878     0.991  0.738  0.858   0.706
    921f       0.983  0.983  0.984   0.877     0.981  0.869  0.907   0.744

Monotonic in every column but one, and re-measuring the *old* checkpoints
against the *new* val set is what makes the series comparable at all -
previously each generation was scored against whatever val existed at the
time.

**The "`ring_current` has saturated" call was wrong, and the small val set
caused it.** At 32 val frames the 213f and 444f models both read P 0.964 and
I concluded the class had plateaued, recommending a threshold re-sweep
rather than more labels. Re-measured: **0.913 -> 0.973 -> 0.983** precision,
**0.948 -> 0.937 -> 0.983** recall. It never plateaued; 29 val boxes could
not resolve the difference. Second time today a small-sample reading
produced a wrong recommendation (the other was the DINO head's "flat across
three generations").

**`ring_next` remains the lagging class**: recall 0.456 -> 0.869 is real
progress, and precision has held 0.93-1.00 throughout, but it is still ~11
points behind `current` on recall with roughly half the boxes (301 vs 713).
The limit now is **class imbalance, not total label count** - the lever is
labelling frames that contain next rings (`review labels` -> class `next`),
not more frames generally.

### Epoch budget: 200 was wasting most of every run

From `runs/detect/yolo_hybrid-6/results.csv` (789 images):

    90% of peak mAP50 by epoch   5
    95%                by epoch  11
    98%                by epoch  29
    99%                by epoch  43
    peak 0.9572        at epoch 136

Everything past epoch ~43 bought **1% of mAP50 for ~28 minutes** - inside
the val noise. The 200-epoch default dates from when the training set was 39
images. Now **100 epochs with `patience=20`**; patience matters more than the
cap, since ultralytics defaults it to 100 (i.e. never stop early on a
100-epoch run) and it has to be passed explicitly.

Stopped this run at epoch 137 and promoted `best.pt` (epoch 136), after
verifying the `_444f` archive was byte-identical to the file being replaced.

**Tooling note:** `pkill -f "hybrid/train_yolo.py"` matches its own command
line and kills the shell issuing it. Kill by PID from `pgrep` instead.

## 2026-08-24 — Frame coherence: the culling pass, and what mAP was hiding

The live complaint was *"YOLO often finds 2 current checkpoints, and really
they are current+next"*. `scripts/hybrid/measure_class_confusion.py` was
written to measure that directly rather than argue about it, because no
aggregate metric shows it: mAP scores boxes independently and pools over the
set, so it never asks whether **one frame's** class assignment is coherent.
The deployed detector posts `ring_current` precision **0.983** and calls the
next ring `current` on **45%** of both-ring frames.

### The four rules

`mountnav.perception.coherence` — pure, per-frame, no temporal state, so it
behaves identically offline, in the viewer, and live:

1. a `current` and a `next` overlapping at IoS 0.70 within 3x area are one
   ring named twice — keep the higher-confidence class;
2. a `next` contained in a `current` is dropped only below the size guard;
3. exactly one `current` survives, chosen by a selector;
4. the losers are **relabelled `next`**, not deleted.

### Both ablations came out one-sided

**Rule 4, delete vs relabel:** deleting takes `next-missed` from 21% to
**60%**. The losing `current` box is *sitting on the next ring*; deleting it
removes the only detection there. Relabelling turns a double-current frame
into the current+next frame it actually was. Settled.

**Rule 2's size guard:** inherited at 8x from `boxes.DEFAULT_MAX_AREA_RATIO`,
it cost a frame of `next-missed` and bought nothing measurable. Dropped to
**3x**, which made the whole pass a strict Pareto win. The 3-8x band was
already measured at 0.110 median separation — genuinely separate rings.

### `wrong-current`: the column that cannot be flattered

`next-as-current` asks whether the next ring is covered *only* by a `current`
box — which rule 4 satisfies trivially, by putting a `next` box there whether
or not the right ring was chosen. It reads as a bigger win than it is. Added
`wrong-current`: is the one box finally steered at on the true current ring?
On the holdout that is 45% -> 9% by the flattering metric but **38% -> 22%**
by the honest one. Same pattern as the four earlier aggregate-hides-the-
mechanism findings; the new metric is now printed by default.

### Selector: geometry wins, and confidence is worse than nothing

Over **all 356 labelled both-ring frames** (6x the holdout — the selectors are
post-hoc rules fit to nothing, so their *ranking* is measured fairly even on
frames the detectors trained on), `wrong-current`:

    model                      off   area   conf   head  head_margin  area_head_margin
    yolo_2class                28%    17%    30%    20%       18%           17%
    yolo_2class_e40            26%    23%    29%    26%       24%           23%
    yolo_2class_e40_weighted   17%    15%    19%    18%       17%           15%

- **`conf` is worse than no culling at all** on all three models. Detector
  confidence is anti-correlated with which ring to fly at — the same effect
  measured earlier as 0.87 conf on flight-blocking `solid` occlusion against
  0.74 on flight-easy `soft`.
- **`area` is the default**: the sequential-race prior (the checkpoint you
  are flying at is nearer, so larger), and free.
- **Head arbitration needed the second head.** The `current` head alone is
  *worse than geometry* (72/94/65 wrong picks vs 62/83/55) and its failures
  are a strict superset of `area`'s — it fixed nothing and broke two. A ring
  looks like a ring, so that head fires on both candidates and cannot
  separate them. Scoring `s_current / (s_current + s_next)` instead removes
  the regression entirely (63/85/59) and `area_head_margin` then ties `area`
  exactly. Kept as a selector — a tie is not equivalence, and it costs only a
  second MLP over a backbone pass the policy already pays for.

**Best configuration measured: `yolo_2class_e40_weighted` + `area`** —
double-current 0%, next-as-current 3%, wrong-current 15%, `next-missed`
unchanged. The e40 models were trained at 40 epochs specifically to test the
overfit theory, and they hold up here.

### Wiring

- **Policy input** (`features.candidate_boxes`, `coherence_select="area"` by
  default): runs *after* the confidence filter and *before* the class filter.
  Before, because it is cross-class by nature; after, because a box below the
  fusion threshold should not win an arbitration.
- **Live** inherits it through the same function — but the lazy-head
  optimisation in `policy/live.py` was deciding "is there a box of this
  class?" from the **raw** classes, which the pass now changes. It asks
  `candidate_boxes` instead. Left alone it would have skipped a head the
  features then needed, silently, on exactly the multi-ring frames all of
  this exists for.
- **Viewer** (`rich_detections.coherent_display`): display-time, like
  de-duplication, so raw and culled views of one frame toggle with no GPU
  work between them — a `cull` checkbox beside `dd`. Selected is hot-orange
  and outranks everything (a merged ring is usually *also* the selected one,
  so green would otherwise win on nearly every frame); convergences draw as
  one green box captioned with both confidences; suppressed currents stay on
  screen dimmed 50% toward the background rather than stippled, since
  `-outlinestipple` dashes a 1-2px line into invisibility.

**Policies are now stale in a second way** — they were already trained on the
444f cache, and the feature path's default has changed. Re-cache and retrain
before comparing anything to the older policy numbers.

## 2026-08-24 (addendum) — the record behind the coherence pass

Everything below happened in the same session as the entry above but was not
written down at the time: the overfit investigation that produced the e40
models, the dataset characterization the culling rules rest on, and the
methodological findings, which are the part that generalizes beyond this
project.

### The overfit investigation (where `_e40` and `_e40_weighted` came from)

The trigger was a live observation, not a metric: *"YOLO still has a lot of
issues with a ring being identified as current as well as next, even better,
it often finds 2 current checkpoints, often they are current+next in
reality."* Paired with the epoch-budget finding above (99% of peak mAP50 by
epoch 43, peak at 136), the theory was that the last ~90 epochs were not
buying accuracy but **memorising class assignment** — which mAP would not
show, because it scores boxes independently.

Two variants, both 40 epochs, both on the same 921-label generation:

- **`yolo_2class_e40`** — identical data, fewer epochs. The control.
- **`yolo_2class_e40_weighted`** — the same, with the training set reweighted
  toward the frames where the confusion happens. Composition before
  reweighting was **current-only 53.8%, current+next 36.6%, no-ring 8.6%,
  next-only 1.0%**, so the both-ring case the model keeps failing on is a
  minority of what it sees. Oversampled both-ring and no-ring frames, with
  single-current frames kept proportional (`--oversample-both`,
  `--oversample-next-only`, train split only — never the val split).

Measured with `measure_class_confusion.py`, **before any culling existed**:

    model                       double-current   next-as-current   next-missed
    yolo_2class (136 ep)          25/116 (22%)      26/58 (45%)    12/58 (21%)
    yolo_2class_e40               30/116 (26%)      12/58 (21%)    15/58 (26%)
    yolo_2class_e40_weighted      26/116 (22%)      18/58 (31%)    14/58 (24%)

**The overfit theory held.** Training less than a third as long more than
halved the class confusion (45% -> 21%). **Reweighting helped less than
simply training less** (31% vs 21%) — and cost `next-missed` to get there.
That ordering is worth keeping: the instinct was to fix a class-balance
problem with class balancing, and the cheaper intervention won.

Both were saved under specialised aliases rather than promoted, which is why
they were still on disk to be re-measured once the culling existed. Under
culling the ranking changes again — `e40_weighted` becomes the best model on
every column — so promoting either one on the day it was trained would have
been the wrong call. **Aliases are what made a later re-measurement possible.**

### Dataset characterization (1015 trainable frames, 23 episodes)

Label file is live — the user labels continuously, so these move. As of this
entry: 1082 records, of which 44 `skip`, 23 orphaned (episodes deleted),
**1015 trainable**.

    split      frames   cur only   cur+next   negative   next only   boxes cur/next
    ALL         1015      52.4%      37.4%       9.3%       0.9%       912 / 398
    train        883      53.7%      36.5%       8.8%       1.0%       796 / 337
    holdout      132      43.9%      43.9%      12.1%       0.0%       116 /  61

Three things this settles:

1. **Multi-ring is not an edge case — it is 37% of the data.** The whole
   single-target `Detector` framing (one `Perception`, one `target_uv`) is a
   simplification that does not hold on more than a third of frames. That is
   the structural argument for the two-class split and for everything above.
2. **The ground truth contains two `current` rings on 0 of 1015 frames.**
   Partly by construction (`add_box` replaces rather than stacks a
   `current`), but it means rule 3 is not a heuristic prior — it enforces a
   constraint the labelled data never violates, against a detector that
   violates it on **21% of single-current frames**. The gap between "the
   schema cannot express this" and "the model emits it constantly" is the
   whole opportunity.
3. **The holdout is harder than train on the axis being measured** — 43.9%
   both-ring vs 36.5%. The culling gains are not flattered by an easy split;
   if anything they are understated relative to the training distribution.

Standing imbalance: **912 `current` boxes against 398 `next`** (2.3:1). The
lever remains labelling frames that contain next rings, not more frames.

Condition axes are sparse by design (`skip class prompt`): 304 of 1310 boxes
carry an occlusion value (`soft` 102, `clear` 72, `solid` 65, `self` 54,
`ring` 11) and 217 of 912 `current` boxes carry a traversability (`open` 167,
`partial` 25, `blocked` 22, `unsure` 3). Small, and the reason the condition
predictor is parked at 0.68 AUC.

### Methodological findings

These are the transferable results — they are about how to measure, not about
this detector.

**1. Fifth instance of an aggregate hiding a mechanism.** The running tally,
now complete:

   1. YOLO's per-frame metric table vs live sustain failure;
   2. the shift-1 persistence artifact;
   3. topk3 — helps the 19% multi-box slice, dilutes the aggregate;
   4. per-class feature blocks — same shape;
   5. **mAP 0.983 `ring_current` precision coexisting with a 45% frame-level
      class error.**

Five for five, the aggregate pointed the wrong way or said nothing.
The pattern is specific enough to state as a rule: **whenever the metric
pools over a set and the decision consumes one element of that set, the
metric cannot see the selection.** mAP pools over boxes; the controller
steers at exactly one. No amount of mAP improvement constrains the thing that
actually matters, and five detector generations of rising precision
(0.769 -> 0.983) bought correspondingly little.

**2. Compare failure *sets*, not failure *counts*.** `area` picked the wrong
ring on 13 of 58 frames and the `current`-head selector on 15. A 13-vs-15
count difference reads as "roughly equivalent, maybe combinable". The set
comparison says something entirely different:

    both wrong        13
    only area wrong    0   <- the head would fix nothing
    only head wrong    2   <- the head would break two

A strict superset. Two methods with near-identical error *counts* can be
redundant or complementary, and the count cannot distinguish those. This is
cheap to compute and should be the default whenever two approaches are being
compared for possible combination — the counts alone would have justified
building an ensemble that could not work.

**3. An intervention can satisfy its own metric without doing its job.**
`next-as-current` asks whether the next ring is covered *only* by a box
labelled `current`. Rule 4 relabels a losing `current` as `next` — which puts
a `next` box on that ring whether or not the right ring was chosen, and so
satisfies the metric by construction. It read 45% -> 9%; the honest metric
read 38% -> 22%. **The metric was invalidated by the specific intervention it
was written to evaluate**, and only became visible because the numbers
disagreed with each other (13 wrong picks against 5 counted failures). Worth
generalising: any post-hoc relabelling step must be scored by a metric that
cannot be satisfied by relabelling.

**4. A tie on a small sample is not equivalence.** `area_head_margin` tied
`area` exactly on the 58-frame holdout, which is not evidence they are
interchangeable — 58 frames cannot resolve a difference of one or two. Widened
to all 356 labelled both-ring frames the tie held, which is much stronger
evidence, and only then was the selector default settled. The earlier
self-corrections in this project (the "recall is threshold-bound" call at 113
boxes; "`ring_current` has saturated") were the same error caught late.

**5. When evaluating on training frames is legitimate.** `--all-labels` scores
all 356 both-ring frames rather than the holdout's 58, most of which the
detectors trained on. That is normally invalid — and the absolute rates *are*
optimistic. But the coherence selectors are **post-hoc rules fit to nothing**:
no parameter of `area`, `conf`, or the head margin was estimated from any
frame. Their *relative ranking* is therefore measured fairly, and the 6x
sample makes it stable across all three models where the holdout could not
separate them. The distinction that makes this sound is between evaluating a
*fitted* artifact (needs a holdout) and evaluating a *fixed rule applied to*
a fitted artifact (needs only that the rule saw no data). Stated in the
script's own output so the caveat travels with the numbers.

### Measurement-design notes

**Patch pooling is top-quartile, not mean and not max.** Scoring "how
ring-like is this box" from a DINOv2 patch grid needs a pooling choice, and it
is not arbitrary: a ring is an *annulus*, so most patches inside its bounding
box are sky seen through the opening. A mean would fall as the box grows,
making the head score **a size prior in disguise** — precisely the thing head
arbitration exists to be independent of, and it would have pushed selection
toward the far ring, the exact error being culled. A max is one patch of
noise. A ring's stroke scales with the ring, so the annulus is a roughly
constant *fraction* of the bbox: pooling a fraction is the scale-invariant
choice.

The first test written for this was wrong in an instructive way — it held a
blob fixed and grew the box around it, which measures margin dilution rather
than scale invariance, and no real ring behaves that way. Rewritten to scale
blob and box together. **A test can encode a scenario the system will never
see and still look like it is testing the right property.**

**Thresholds that shape every number above**: detections at `conf >= 0.25`; a
prediction "covers" a labelled ring at `IoU >= 0.3` (`MATCH_IOU`). The IoU
floor is deliberately loose — the question is "did it find this ring at all",
not "how tight is the box", and a strict floor would score localisation error
as class confusion.

**Cost.** The head-margin selector needs both heads, but they are two small
MLPs over **one shared backbone forward** (~0.05 ms each against the
backbone's dominant cost), and the policy already pays for that pass. The
reason to prefer `area` is that it is free *and unbeaten*, not that the head
is expensive.

### Operational

**Promotion procedure.** `yolo_2class_e40_weighted.pt` -> `yolo_2class.pt`,
with the incumbent archived first as `yolo_2class_e136.pt` and **both copies
verified byte-identical with `cmp` before the overwrite**. This is the
procedure adopted after an `mv`-based archive silently did nothing earlier in
the project and destroyed the 113f-detector policies, including one that had
been flown and liked. Copy, verify, then overwrite — never move, never trust
the archive step succeeded.

**Discovered during promotion:** `yolo_2class.pt` was **21 MB** against ~5.5 MB
for every archived sibling. It was copied from `best.pt` while the run was
still going (that run was stopped at epoch 137), so it never got ultralytics'
end-of-training strip and still carried optimiser/EMA state. Functionally
identical for inference, but a 4x file-size discrepancy is the kind of thing
that reads as corruption later. Promoting a stripped checkpoint fixed it
incidentally.

**Now stale:** the policies were already trained on the 444f cache, and
`FeatureConfig.coherence_select` now defaults to `"area"`, so the feature path
itself changed. Both a re-cache and a retrain are needed before any comparison
to older policy numbers means anything.

### For the thesis: what here is actually novel

Stated honestly, because overclaiming is easy and this is checkable.

**Not novel in the abstract.** Enforcing structural constraints on a detector's
output is standard — NMS is exactly that, and structured prediction,
constrained decoding, and consistency post-processing are large existing
literatures. "At most one object of class X per frame" is an unremarkable
constraint to want.

**What the data here supports:**

- **A measured decoupling, on a real control task, between per-box detection
  metrics and decision-level correctness.** Five detector generations of
  monotone precision improvement (`ring_current` 0.769 -> 0.833 -> 0.913 ->
  0.973 -> 0.983) alongside a frame-level class error that mAP never
  expressed and that was found only by a live complaint. The specific
  co-occurrence — **0.983 precision, 45% wrong-ring selection** — is the
  headline, and it is reproducible from the scripts in this repo.
- **A decision-level metric (`wrong-current`) that per-box mAP cannot
  express**, plus the demonstration that a naive frame-level metric
  (`next-as-current`) is satisfiable by the very intervention it scores.
  The metric-design failure is arguably more transferable than the fix.
- **A negative result with an identified mechanism**: cross-model arbitration
  by a single expert head is *worse than a geometric prior* and its errors
  are a strict superset, because a detector trained to recognise a class
  fires on every instance of that class and therefore cannot rank two of
  them. The contrastive form `s_current / (s_current + s_next)` removes the
  regression entirely. "Use a second, opposing head rather than one expert
  head" is a concrete and generalisable design rule, and the superset
  analysis is what makes it a finding rather than an anecdote.
- **A dataset characterization** establishing that the multi-target case is
  37% of frames, i.e. that the single-target detector interface — which this
  project, and most detection-to-control pipelines, assume — is inadequate on
  more than a third of the data.

**Weakest points, to state before a reviewer does:** the holdout is 132 frames
from 3 episodes of one game; episode-grouped splits with 4 train episodes are
few; the culling rules' thresholds (IoS 0.70, 3x, IoU 0.3) are set from
measurement on this dataset and not validated elsewhere; and `area`'s success
depends on a sequential-race geometry (the next target is farther, therefore
smaller) that will not transfer to domains without it. The methodological
findings transfer; the specific selector does not.

## 2026-08-24 (evening) — Policy round: what moved, what didn't, and why the metric kept lying

Long session. The detector work above is done and promoted; everything below
is the decision half. **Read the "What this session actually established"
box at the end first** — several intermediate conclusions in this entry were
later corrected by better measurements, and the corrections are the findings.

### Promotion and re-cache

`yolo_2class_e40_weighted` -> `yolo_2class.pt`. Incumbent archived as
`yolo_2class_e136.pt` (copy + `cmp` verified before the overwrite; never
`mv`, after the earlier policy loss). Noted during promotion: the incumbent
was **21 MB against ~5.5 MB** for every sibling — it was copied from
`best.pt` while the run was still going, so it never got ultralytics'
end-of-training strip and carried optimiser/EMA state. Inference-identical,
but a 4x size discrepancy reads as corruption later.

Re-cached all five clean episodes: **15,367 frames at ~20.5 ms/frame** for
YOLO + both DINO heads. Old cache archived to `data/policy_cache/hybrid_e136/`
so the three superseded policies stay reproducible; those were archived
un-renamed, because renaming them into the new scheme would imply they are
comparable to what came after, and they are not.

**Naming, since the aliases had stopped carrying information.** Checkpoints
already store `feature_config`, episode split, stage and git sha in `meta`,
so the filename never needed to encode any of it. Now
`policy_<family>_<design>.pt` — family `vector|hybrid|frame`, design a
*named input design* rather than a config dump. And the rule that actually
fixes the sprawl: **`policies/` holds only checkpoints worth flying;
ablations and controls write to scratch.** Most of the clutter was
experiments filed as if they were deliverables.

### Coherence at the policy level: not shown to help

The culling clearly helps detection (entry above). Whether it helps the
*policy* is a separate claim, and it does not survive scrutiny:

    slice                     cull      no-cull
    all frames (2137)        0.7937     0.7935
    multi-box (898, 42%)     0.6606     0.6687     amp 0.47 vs 0.55
    single-box (967)         0.8380     0.8326
    no-detection (272)       1.0057     1.0028

It helps exactly where it acts and is neutral elsewhere, netting zero — the
sixth instance of the aggregate hiding the mechanism. **But the -1.2% on the
multi-box slice was bought, not earned**: amplitude there is 0.47 against
0.55, i.e. it lowered RMSE by predicting less, which this project already
named as the bad kind of improvement. At ~1% with four training episodes it
is inside the noise anyway. Verdict: culling stays on (it is right on
principle and free), but **it is not evidence of a policy-level win.**

### The amplitude collapse — and a correction

The policy had `amp_yaw 0.40`: predictions carrying 40% of the human's
variation, and losing outright to `repeat_prev`. First hypothesis was the
loss — MSE on an action chunk is mean-seeking, and ACT/ALOHA use L1 for
exactly that reason. The full grid says that was **wrong**:

    loss        epochs    rmse     amp_yaw
    mse              8   0.7937      0.40
    mse            100   0.8142      0.67
    mse            300   0.8922      0.77
    l1               8   0.8290       -
    l1             100   0.7905      0.51
    l1             300   0.8023      0.56
    smooth_l1        8   0.7932      0.35     <- WORSE than mse at 8
    smooth_l1      100   0.7899      0.59     <- best joint point
    smooth_l1      300   0.8360       -

**Amplitude is driven by epochs, not by the loss** — it climbs monotonically
under both. The hedging was **under-training**. At 8 epochs `smooth_l1` is
actually worse than MSE on amplitude. What the loss decides is how far you
can push epochs before RMSE degrades: MSE goes 0.794 -> 0.814 -> 0.892,
`smooth_l1` holds 0.793 -> 0.790. So `smooth_l1` is the one that survives
long enough to stop hedging, and `smooth_l1 @ 100` wins on both axes — but
for a different reason than first claimed.

Note MSE@300 has the *highest* amplitude (0.77) at the *worst* RMSE (0.892).
Amplitude alone is not the target; amplitude at good RMSE is.

Defaults now encode this: `--loss smooth_l1`, and `--epochs` resolves per
model (`vector: 100`, `frame/hybrid: 8`). **The frame/hybrid entry is
inherited, not measured** — flagged in the help text and at the resolution
site, because those fine-tune a pretrained ResNet18 and have their own curve
that nobody has run.

### `use_uv_rate`: the largest input win, and it was switched off

`FeatureConfig` had `use_uv_rate=False` and `history=1`, so the policy got
**no screen velocity and no temporal context at all** — only where the ring
is now and how stale that is. Two frames, one with the ring drifting fast
rightward and one with it stationary, were *identical* to it.

    uv_rate  history    rmse
    off            1   0.797
    off            3   0.789
    off            5   0.796
    on             1   0.771     <- best
    on             3   0.785
    on             5   0.797

Per slice (`off/h1` vs `on/h1` vs `on/h3`):

    all frames        0.7899 / 0.7750 / 0.7907    amp 0.59 / 0.63 / 0.66
    multi-box         0.6455 / 0.6251 / 0.6107    amp 0.65 / 0.67 / 0.71
    single-box        0.8376 / 0.8025 / 0.8220
    no-detection      1.0162 / 1.0675 / 1.1310    amp 0.34 / 0.43 / 0.50

**On no-detection frames RMSE gets worse while amplitude improves.** That is
not noise, it is the metric opposing the desired behaviour: `uv_rate` is the
only feature that says which way the ring was travelling, so it keeps the
policy steering through a dropout instead of freezing — and a human who has
lost the ring whips the camera unpredictably, so per-tick error rewards
freezing. Confirmed live: "it became more aggressive with yaw, quite better
generally". Default flipped to on.

**Flipping that default broke 8 layout tests that hardcoded column indices,
and one test passed that should not have** — it asserted `v[7] == 0.0` for
the `next` stream's fresh flag, but the block moved from column 5 to 8 and
`v[7]` became `rate_present`, coincidentally also 0.0. It was passing while
testing nothing. Rewritten to look columns up through a new public
`features.stream_columns(cfg)`. *A test that passes for the wrong reason is
worse than one that fails.*

### Architecture ablation: detections beat pixels

All at 8 epochs, `smooth_l1`, same cache and holdout:

    model                            rmse    yaw     pitch    amp_yaw
    vector (per-class detections)   0.790   0.970    0.554      0.59
    hybrid (pixels + detections)    0.845   1.026    0.612      0.22
    frame  (pixels only)            0.850   1.030    0.620       -
    repeat_prev                     0.678   0.831    0.476      ~1.0

The detection pipeline beats end-to-end pixels, and adding pixels *on top of*
detections makes it worse — the ablation that justifies the CV stack.

**But the mechanism is overfitting, not under-training.** Final `train_mse`
is **0.046** for frame and hybrid against the vector's ~0.52: they fit the
training targets ten times tighter and generalise worse. More epochs would
make them worse. `amp_yaw 0.22` is the offline signature of the live report
"almost doesn't work with yaw... way more timid".

Caveat that matters for tomorrow: **the hybrid in this table was trained
before the `uv_rate` default flipped** — 15-d input, no velocity. It has
none of this session's input improvements.

### Is it a data problem? Measured: weakly

Learning curve, holdout fixed at run22:

    train episodes   chunks    rmse
                 1     1449   0.846
                 2     2924   0.792
                 3     4274   0.783
                 4     6552   0.771

Per-episode gain: -0.054, -0.009, -0.012. At roughly **-0.01 per episode**,
doubling the data buys ~0.75 and reaching `repeat_prev` would need a dozen
more episodes on a curve that will flatten first. Data helps; it is not the
blocker.

**Covariate shift tested and rejected.** The classic BC failure predicts the
policy drifting into states no demonstration contains. Detection statistics
say it does not:

    episode                        no box   no current   2+ current   med area
    run22 (human holdout)           12.7%       14.6%        32.8%     0.0600
    live policy flight              13.0%       15.5%        29.4%     0.0698

Nearly identical. A coarse proxy — it says nothing about attitude or
position — but it is the cheap test and it came back negative.

### Live vs offline parity: correlated, not identical

The live run writes a `policy.jsonl` sidecar, so offline re-prediction can be
checked against what the policy actually did. On the 1475 ticks that
generated a fresh plan at step 0: **correlation 0.734, median |yaw diff|
4.4 deg/s, max 178**.

Hypothesis: coherence's ring selection is a *discrete* switch, so tiny
detector differences flip it and swing the action hard. **Tested and
rejected** — ambiguous frames (>=2 raw `current` candidates) diverge *less*
(median 4.08 vs 5.58) and are under-represented among divergences >20 deg/s
(29% of them, from 32.7% of frames). The divergence is broad-based; most
likely GPU inference nondeterminism, but that is not established. Treat the
offline preview as a close reconstruction, not a replay.

### Chunked execution was not chunking

From the live sidecar: 1894 ticks, **93.9% armed, 1560 new plans (82% of
ticks), `plan_step == 0` on 1593 (84%)**, commanded zero on 9.3%, yaw std
30.25 deg/s, mean inference latency **24.7 ms**.

Inference (24.7 ms) is *faster* than a control tick (~27 ms), so a fresh
8-step plan arrived almost every tick and `set_chunk` restarted the cursor at
0. Steps 1-7 were computed and discarded, every time. **The chunked path was
paying for a horizon of 8 and flying a horizon of 1** — single-step control
with extra latency. Not a bug; a consequence of making inference too fast for
its own mechanism.

Built `EnsembleExecutor` — ACT temporal ensembling, **opt-in**. Every plan
still alive contributes the motion it planned for this exact real interval,
averaged with exponential weights favouring the newest (`decay=0.3`). Nothing
is committed to and nothing flies blind: smoothness comes from successive
plans agreeing rather than from ignoring new observations, and the seven
discarded steps finally pay for themselves. Same interface as
`ChunkExecutor`, reusing the unit-tested `chunk_window_degrees`, with a test
pinning that **one live plan gives byte-identical output to the plain
executor**. Sidecar now logs `n_active_plans`; manifest logs
`temporal_ensemble`.

Live verdict: all combinations "snappy and very close to required
completion". Distance handling improved; **close range still lost to plain
vector** — consistent with the hedge, since at close range the ring's screen
position changes fastest and the older plans in the average are the most
stale. `ensemble_decay` is the knob and has not been swept.

### Selection oscillation — a real bug, found from a live report

Report: "can't decide when multiple rings on screen of same size and vertical
alignment". `area` selection is **ill-conditioned when two candidates have
equal area** — the winner is then decided by noise and can change every
frame, so the target teleports and the policy dithers.

Measured. "Contested" = top two `current` candidates within 25% area;
"jump" = selection moved >0.15 uv between consecutive frames:

    episode              selector   jumps overall   contested   jumps there
    run22                area           4.2%           27         25.9%
    run22                conf           6.6%           27          3.7%
    live policy flight   area           7.2%           29         31.0%
    live policy flight   conf           8.1%           29          6.9%

**~5x the baseline jump rate on contested frames.** `conf` ties less often
but flips more everywhere else, so swapping selectors moves the problem
rather than solving it. The tie-break has to come from *outside* the frame,
because within it there genuinely is no reason to prefer either ring.

Added optional **hysteresis** (`CoherenceConfig.stickiness`, default 0):

    stickiness   run22 contested   live contested   live overall
        0             25.9%            31.0%           7.2%
        0.15          14.8%            17.2%           7.0%
        0.25           3.7%            10.3%           6.8%
        0.5            0.0%             6.9%           6.5%

Monotone, and the overall jump rate drops too — not a trade. `explain()`
stays a **pure function**: `previous_uv` is an argument, and the caller that
already tracks per-class history (`_StreamState`) owns the state, so there is
one place it can drift. It anchors on the *current* stream's history even
while building the `next` block, or the two blocks would disagree about which
ring won. A test pins that hysteresis **yields to a clearly better
candidate**, so it cannot lock onto a wrong ring permanently.

Offline RMSE across stickiness 0/0.25/0.5/0.75: 0.771/0.776/0.776/0.776 —
flat, because contested frames are ~1.6% of an episode. **Offline evaluation
cannot settle this one.**

### Takeover recording (DAgger) — built

`LiveInputMonitor` tracked only the F3 armed toggle and RMB; it never read
`REL_X`/`REL_Y`. So while the human took over, the episode recorded
`dyaw=0, dpitch=0` — **the one moment worth learning from was the one moment
thrown away.** Now disarmed ticks record the human's raw counts tagged
`source="human"`, `state="TAKEOVER"`; armed ticks stay `source="policy"` in
deg/s. One episode, two sources, each self-describing, and `extract_chunks`
drops any chunk straddling the boundary.

**Units landmine found on the way.** `collect_samples` never passed
`require_source`, and targets are built as `dyaw * DEG_PER_COUNT` — it
assumes raw counts. A live recording stores deg/s in the same field, so the
same multiplication silently yields garbage targets. Nothing raises. It was
load-bearing on the section filter happening to exclude live episodes, which
takeover recordings would have walked straight past. Now `require_source`
defaults to `"human"`, and `--add-episodes` adds takeover recordings by name,
bypassing the section scheme they do not belong to.

Also: the live UI's record dir starts blank and blank means "don't record",
with no feedback — so the first live flight kept nothing. Both start paths
now log `NOT RECORDING ...` in red or `recording -> <dir>`. A training run
can be re-run; a live flight cannot.

### Offline preview was feeding policies the wrong cache

`load_cache` defaults to `DEFAULT_CACHE_DIR`, which resolves through
`DEFAULT_STAGE = "mvp"`. So previewing a hybrid policy in `label_view` fed it
`data/policy_cache/mvp/run22.jsonl` — a **v2 cache whose boxes carry no
class**. With `per_class` that zeroes the entire `next` block and no-ops the
coherence pass:

    cache                constant feature columns    mean output (yaw, pitch)
    mvp (the bug)                  6 / 15              (-104.9, +140.5) deg/s
    hybrid (fixed)                 1 / 15              (  -4.9,   -7.7) deg/s

The arrow sat frozen pointing down-left: a huge constant bias swamping its
~32 deg/s of variation, from half-dead input plus normalization stats
computed on a different cache. **Nothing raised.** `PolicyPipeline` now
resolves the cache from `policy.meta["stage"]` (which the *live* path already
did), plus an explicit guard that refuses a class-less cache for a
`per_class` config. The silent-degradation shape is the lesson, not the path.

### Viewer additions

- **`cull` checkbox** on each showcase row, and on label-assist proposals
  (default on there — an incoherent proposal costs a keypress to decline,
  every frame). Display-time, so raw and culled toggle with no GPU work.
- **Coherence roles rendered**: selected current in hot orange (outranks
  everything — a merged ring is usually *also* the selected one, so green
  would win on nearly every frame and hide the question the colour exists to
  answer); convergences as one green box captioned with both confidences;
  suppressed currents dimmed 50% toward the background rather than stippled,
  since `-outlinestipple` dashes a 1-2px line into invisibility.
- **Policy decision dots** — orange `current`, purple `next`, no captions.
  Read out of the base feature matrix via `stream_columns`, *not* re-queried
  from the cache, so a surprising dot is evidence about the policy's input
  rather than about a second code path. Stale streams still draw (flying on a
  second-old detection is the case worth seeing); never-seen streams do not
  (a dot at screen centre would read as "looking straight ahead").
- **Sticky form values** (`data/label_view_prefs.json`), written when a batch
  is actually started so a half-typed value never becomes tomorrow's default.
  `validation frames only` is **deliberately not remembered**: every other
  field is a preference, that one decides whether frames become training data
  or the measuring stick, and inheriting it silently is how a val set gets
  polluted — unrecoverably.

### What this session actually established

Ranked by how much they should be trusted.

1. **Per-tick RMSE is a poor proxy for course completion, and it misled us
   repeatedly.** Coherence looked like +1.2% that was hedging. `uv_rate`
   looked *worse* on exactly the slice where it fixed the reported problem.
   Stickiness is flat on RMSE while fixing a failure the user could see. The
   human's hands were the more reliable instrument every time. This is now
   five separate instances in one session.
2. **Amplitude ratio (pred std / target std) is the better scalar**, and it
   is driven by training duration. Any chunk-BC policy that hedges should be
   checked for under-training before the loss is blamed.
3. **`uv_rate` on, `smooth_l1`, 100 epochs** for the vector policy: 0.775,
   amp 0.63. Confirmed live.
4. **Detections beat pixels** (0.790 vs 0.850), and pixels+detections is
   worse than detections alone (0.845) — but that hybrid predates today's
   input work, so the ordering is provisional.
5. **Data quantity is a weak lever** (-0.01 rmse/episode at 4 episodes) and
   **covariate shift is not visibly present.** The remaining gap is not
   obviously either.

### Novelty notes for the thesis

Beyond the detection-side contributions recorded in the addendum above:

- **A negative result with a mechanism, on loss choice.** The literature
  reason for L1 over L2 in chunked BC is multimodality/mean-collapse. Here,
  measured across a full loss x epoch grid, **the loss did not set the
  amplitude — training duration did**, and the loss mattered only by
  determining how long training could continue before RMSE degraded. That is
  a more specific claim than "use L1", and it is falsifiable from the grid.
- **A metric that is provably satisfiable by the intervention it scores.**
  `next-as-current` is satisfied by rule 4's relabelling whether or not the
  right ring was chosen. Generalises to: any post-hoc relabelling step must
  be scored by a metric relabelling cannot satisfy.
- **A discrete-selection instability with a measured rate.** Culling makes
  ring choice a hard argmax; where the score is ill-conditioned (equal
  areas), selection oscillates at 26-31% per frame against a 4-7% baseline,
  and temporal hysteresis removes it without a metric cost. The interaction
  between a constraint-enforcement layer and controller stability is a
  concrete, reproducible finding.
- **An execution-model finding**: chunked BC silently degenerates to
  single-step when inference outpaces plan consumption. Measured at 84% of
  ticks executing step 0 only. Temporal ensembling is the fix that does not
  cost reactivity.
- **Compare failure SETS, not counts** (from the addendum) — and the same
  discipline applied again here to reject two hypotheses (ring-flip
  divergence, covariate shift) that a count-level view would have left open.

### Tomorrow: hybrid

The user's actual target is the **hybrid** model — pixels + detections —
because pixels are the only input that could answer "what to do when no ring
is visible", which is the failure all three variants share and which a vector
policy structurally cannot solve.

Known about it, all unaddressed:

1. It was trained **before the `uv_rate` default flipped** — 15-d input, no
   velocity, none of this session's input work.
2. It **overfits** (`train_mse` 0.046 vs vector's 0.52), so its 8-epoch
   budget is not under-training and more epochs is the wrong lever.
3. The backbone is **fine-tuned, not frozen** — inconsistent with this
   project's own perception stack, which freezes DINOv2 precisely because
   6552 samples cannot support that capacity.
4. `HybridPolicy.VEC_EMBED = 64` against the backbone's 512, so detections
   are 11% of the fused width — the user's "test what happens when weight of
   detection is heightened" is exactly this knob, and it is currently a class
   constant rather than a constructor parameter (it does not round-trip
   through `save_policy`/`load_policy`).

Planned order: retrain with current inputs first (free), then freeze the
backbone, then sweep `vec_embed`, then run its own epoch curve — measuring
`amp_yaw` at every step, not just RMSE.

---

## 2026-08-24 — the hybrid's pixel branch is a course-memory module

Yesterday's plan (previous entry) listed four things wrong with the hybrid and
an order to fix them in. Three of the four were addressed and **two of the
three hypotheses were falsified.** The fourth measurement found something
none of them predicted.

### Plumbing added first

- `HybridPolicy.vec_embed` is now a constructor parameter, and `img_embed`
  was added alongside it (a bottleneck on the backbone's 512-d output).
  Both round-trip through `save_policy`/`load_policy` as *architecture*, not
  `meta` — a checkpoint that lost them would rebuild the wrong widths and
  fail to load. Pre-2026-08-24 checkpoints default to `vec_embed=64,
  img_embed=0` and rebuild identically.
- `--freeze-backbone`, which also holds BatchNorm in `eval()`. Without that,
  `requires_grad=False` alone leaves the running statistics drifting on every
  forward pass, so a "frozen" backbone is still changing and the
  frozen-vs-fine-tuned comparison measures neither of the things it names.
- The optimizer now takes only `requires_grad` parameters, so weight decay
  cannot shrink frozen weights that receive no gradient.

### H1: the stale inputs were not the problem — falsified

Retrained with today's inputs (`uv_rate` on, 21-d, per-class, coherence
`area`), backbone unfrozen, 8 epochs, everything else matched:

    train_mse 0.0476    holdout rmse 0.813    (vector: 0.775)

`train_mse` is essentially unchanged from the pre-`uv_rate` build. The
missing velocity input was not what ailed the hybrid.

### H2: freezing the backbone does not stop the memorisation — falsified

Frozen trunk, 60 epochs, holdout every 10:

    epoch   train_mse   holdout rmse
       10     0.0967       0.829      <- best
       20     0.0684       0.830
       30     0.0548       0.841
       40     0.0470       0.891
       50     0.0413       0.882
       60     0.0357       0.896      <- what got saved

`train_mse` still falls to 0.0357, *below what the vector policy ever
reaches* (~0.098), and holdout degrades monotonically from epoch 10. At
epoch 60 it scores 0.896 against the zero-output baseline's 0.908.

**The memorising capacity is not the trunk.** A frozen ImageNet ResNet18's
512-d embedding is by itself expressive enough to fingerprint individual
frames across four episodes.

### The metric that actually tracks the live verdict

Three live tests were flown this session. Every one of them was predicted by
the **amplitude ratio** and none by RMSE:

    checkpoint                      rmse   amp_yaw  amp_pitch   live verdict
    policy_hybrid_perclass          0.845    0.22     0.27      "stagnant, yaw
                                                                 almost missing,
                                                                 impossible to score"
    policy_hybrid_perclass_uvrate   0.813    0.45     0.30      "snappier, reactive"
    policy_hybrid_perclass_frozen   0.899    0.63     0.46      "most aggressive
                                                                 yaw seen in a
                                                                 hybrid, most
                                                                 unstable"
    policy_vector_perclass          0.775    0.63     0.58      best flown

RMSE ranks these almost exactly backwards against flyability. The model with
the *worst* RMSE was the most usable hybrid. A 9% RMSE gap separated models
that were 3x apart in amplitude and categorically different to fly.

**This cost a wrong recommendation.** The frozen checkpoint was initially
withheld from live testing on the grounds that its RMSE was worst — a call
made immediately after writing the section above about RMSE misleading us.
It was the amplitude-matched model and should have been flown first.

### What the live reports said that aggregates could not

The user's reviews named two specific behaviours. Both were real, large, and
invisible in every aggregate:

**1. "Hesitant to lower yaw, eager to increase"** — a DC offset:

    policy_hybrid_perclass_frozen   pred mean yaw  +0.342   71.8% positive
    human (run22)                                  -0.022   31.9% positive
    policy_vector_perclass                         -0.026   48.5% positive

and it produces a left/right asymmetry, because the bias agrees with the
ring on one side and fights it on the other:

    ring LEFT    59.2% steering toward the ring
    ring RIGHT   95.4%

**2. "Wants altitude while the requirement is to lower it"** — pitch, split
by where the ring is:

    pitch direction, ring BELOW      ring ABOVE
      vector          82.3%            98.2%
      frozen          54.7%            94.6%
      uvrate          30.0%            84.8%

`_uvrate` climbs when it should descend on 7 frames out of 10. A coin flip
would beat it. Aggregate pitch RMSE hid this because ring-above frames
outnumber ring-below 558 to 243.

**Methodological note.** The first version of this measurement gated on
`|pred| > 0.05` as well as `|human| > 0.05`, which scores a timid policy on
far fewer frames than an aggressive one — a selection effect that flattered
exactly the models under suspicion. Re-run gated on the human only (n=624
for every policy), which is what the numbers above report.

### Root cause: pixels reintroduce the input the feature design excludes

The training episodes carry a directional prior the holdout does not:

    run21 train   mean yaw -0.034      run24 train  +0.217
    run23 train            +0.219      run25 train  +0.045
                    training weighted mean  +0.102
    run22 HOLDOUT          -0.022

The frozen hybrid predicts **+0.342** — it has not merely inherited that
prior, it has amplified it roughly 3x. The vector policy, trained on the
identical episodes, sits at -0.026 and matches the human. **The prior is not
forced by the data; it is what the pixel branch does with it.**

`policy/features.py` states the design rule explicitly: *"absolute
position/facing/race_time never enter (course-memorization poison)"*. **An
image of the course is an absolute position fix.** The pixel branch smuggles
back in precisely the class of input the vector feature design was built to
exclude, and the hybrid's failure is that same failure, re-entering through
the other input.

One mechanism accounts for every observation, including the favourable ones:

- **overfits with a frozen trunk** — it memorises course locations, not
  visual features;
- **biased yaw** — it recalls the dominant turn direction for wherever it
  believes it is;
- **degrades ring tracking monotonically with pixel influence** —

      vector     (no pixels)          92.6% steering toward the ring
      uvrate     (pixels, 8 epochs)   83.3%
      old hybrid (pixels, 8 epochs)   79.2%
      frozen     (pixels, 60 epochs)  75.5%
      human                           86.9%

  a dose-response across four independently trained models, with the
  detection-only policy tracking the ring *more literally than the human*
  (humans lead and cut corners);
- **"very good patterns at obstacles, avoids walls very aggressively and
  fast, probably when detection was lost"** (user, live) — the same memory
  being genuinely useful. It knows a wall is there;
- **best on no-detection frames** — rmse 0.891 vs the vector's 1.068, the
  one case where the hybrid wins.

So the pixel branch is not broken. It is a **course-memory module** being
asked to do ring-following, which it does badly, while the thing it is
actually good at — knowing the terrain when no gate is visible — is exactly
the project's outstanding failure case.

### Selection stability, promoted

Stickiness reached no promoted policy before today. Trained as additional
models (`policy_vector_perclass_sticky25`, `..._sticky50`), one knob from
the baseline. Holdout RMSE is unchanged (0.775 -> 0.776), which is the
expected and correct result — stickiness acts only on contested frames,
which the aggregate averages away:

    stickiness   jumps, all frames   jumps, CONTESTED frames
      0.0 (base)      3.1%                 24.1%   (32/133)
      0.25            2.8%                  0.8%   (1/133)
      0.50            2.7%                  0.8%   (1/133)

0.25 saturates the effect; 0.50 buys nothing further on contested frames and
only keeps suppressing *overall* jumps, which is the lock-on risk.

### Two infrastructure fixes

- **Cache provenance sidecars.** `scripts/hybrid/cache_detections.py` now
  writes `<episode>.meta.json` beside each cache with the detector names and
  content hashes. Previously the only evidence tying a cache to its weights
  was file mtime ordering — the exact "what was this trained on" question the
  stage layout exists to keep answerable. Existing caches were backfilled and
  are explicitly flagged `RECONSTRUCTED`, because that provenance was
  inferred, not recorded.
- **One shared DINOv2 trunk.** Every `TrainedHeadDetector` called
  `AutoModel.from_pretrained` itself, so a two-class live stack held two full
  ViT copies — `models/hybrid/README.md` had costed the second head as
  "nearly free" on the assumption of sharing. `dino_head.shared_backbone()`
  now caches one instance per (name, device, precision). This saves memory
  (44 MiB rather than ~88 for two heads), **not** compute: each `detect()`
  still runs its own forward, so the trunk is still evaluated twice per tick
  when both heads fire. Sharing the patch-grid computation is a separate,
  larger change.
- Removed a dead `DEFAULT_POLICY_WEIGHTS` constant pointing at the archived
  `mvp` stage.

### Decisions carried forward

1. **The image bottleneck (`img_embed`) is demoted, not deleted.** It limits
   how *much* the pixel branch can memorise but does not change *what* the
   signal is, so it should trade away the wall-avoidance behaviour along with
   the yaw bias. Implemented and tested; not swept.
2. **`vec_embed` widening is the wrong direction.** It adds capacity to a
   model that is already memorising, in pursuit of a balance that is better
   reached by removing capacity from the other branch.
3. **Detection-gated fusion is the indicated design**: the detection path
   steers whenever a ring is visible; the pixel path contributes only when
   detection is lost. This routes each branch to the case where it
   *measurably* wins rather than repairing a branch that is being asked for
   the wrong thing.
4. **Amplitude ratio is promoted to a first-class metric.** RMSE is retained
   for regression-testing but is no longer the number a promotion decision is
   made on. Every comparison reports `amp_yaw` alongside.
5. **Slice by geometry, not just by count.** The `ring BELOW` catastrophe
   (30% correct) was invisible until pitch was split by ring position. Both
   axes now get a direction-vs-ring-position slice.
6. **Execution-mode testing narrows to two modes.** No-chunk is the
   diagnostic (unsmoothed, exposes raw prediction quality — this is how the
   opposite-steering was caught); chunk+ensemble is the performance mode.
   Plain chunk landed mid-range on every axis in both live reviews and
   produced no unique observation. Note that ensembling averages over a
   systematic error here, so "ensemble is better" is not progress.

### Novelty notes for the thesis

- **A behaviour-cloning failure mode traced to an input-design violation.**
  The vector feature set deliberately excludes course-identifying inputs;
  adding a camera silently restores them. The claim is specific and
  measurable: pixel influence and ring-tracking fidelity are inversely
  related across four models (92.6% -> 75.5%), and the resulting policy bias
  is traceable to a directional prior in the training episodes (+0.102 mean
  yaw) that the policy amplifies (+0.342) and the detection-only policy does
  not (-0.026).
- **The same module is simultaneously the best and the worst input**,
  depending on detection availability — which argues for gated fusion as a
  principled architecture rather than an engineering compromise.
- **Per-tick RMSE is a poor proxy for controllability**, demonstrated by
  ranking three checkpoints backwards against live flyability, with the
  amplitude ratio ranking them correctly in all three cases.
- **Aggregate metrics hide sign errors under class imbalance.** A 70%-wrong
  pitch direction survived every aggregate because the failing geometry was
  a third of the frames.

## label_view: read-only review, episode filtering, redesigned timeline - 2026-08-24

### Read-only label review, separated from editing

The picker's "Review" button used to open `RandomBatchScreen` - the same
screen labeling uses - over a filtered match list, so a review pass could
relabel what it was checking. Split into a genuinely separate, minimal
`LabelReviewScreen` (image + saved boxes + telemetry/action panels,
space/-> to advance, no click handlers bound at all) and gave
`TimelineScreen` a `review_only` mode (relabel/trim keys never bound,
navigation restricted to labeled frames, Play/space auto-advances through
just that subset) toggled from a new picker checkbox.

**Bug found (reported live, "review button doesn't work" + a bare
`FileNotFoundError` printed to the terminal):** `label_filter.matching_frames`
read every matched episode's `manifest.json` unconditionally, including
episodes whose directory had since been deleted (live-control recordings,
mostly - `labels_io.orphans()`'s exact documented scenario). One orphaned
label crashed the whole review pass, uncaught, so the button did nothing
visible. Fixed by skipping orphaned labels the same way every training
consumer already does via `labels_io.trainable()`. Also found the underlying
class of bug had no guard at the actual click site (`_start_review` had no
try/except at all, only the live count label did) and closed that too.

### Episode-list filter panel, and a second crash from it

Added a collapsible filter panel (section from `course_plan.json`, labeled/
unlabeled presence) above the episode list, plus per-column auto-fit width
(no more hardcoded 20/30/22-char columns clipping long names). Random-batch
sampling and Review now both respect it - a hidden episode is excluded from
both, on top of whatever the per-row "include" checkboxes already excluded.

**Bug found (reported live, `KeyError` on `_checked[ep.path]`):** the filter
rewrite moved the "which episodes are included" bookkeeping inside the
now-filtered row-building loop, so a filtered-out episode never got a
checkbox variable at all - and `_review_matches`/`_start_random_batch` index
that dict by *every* discovered episode, not just the visible ones. Fixed by
upserting it for every discovered episode unconditionally, before filtering
decides what to actually display.

Every collapsible panel across the app (picker: batch/label-assist/review/
episode-filter; timeline: decision/comparisons/showcase) now shares one
`tk_utils.collapsible_panel` implementation instead of three copies, defaults
closed, and remembers its own open/closed state and field values across
sessions via `label_view_prefs.json`.

### Timeline redesigned: label-density + takeover strip

Replaced the bottom `ttk.Scale` scrubber with `viewer.timeline_bar.
TimelineBar` - same job (click/drag anywhere to jump, same size/position in
the bottom bar) plus two things a plain slider can't show: a background
strip colored by label status per pixel-column (green = has a box, dim =
labelled-empty/skipped, dark = never labelled), and a takeover marker strip
for live-control recordings. Rendered as one PIL image scaled to canvas
width (same technique `canvas.py` already uses for the main frame) rather
than one canvas item per frame, so a multi-thousand-frame episode redraws in
one pass; the playhead is a separate cheap-to-move line so scrubbing during
playback never touches the (more expensive) strip rebuild.

**Takeover detection, corrected against docs/TAKEOVER_DATA.md** (which
landed right after the first pass above): the first cut of `viewer.takeover.
takeover_frames()` used `ticks.jsonl`'s `action.state == "TAKEOVER"` - the
doc explicitly warns this is the *wrong* signal for a timeline band, since
it also lights up every disarmed stretch (idle-before-arming included),
which is not an intervention. The correct, narrower signal is the
`policy.jsonl` sidecar's own `takeover` field (the deliberate LMB grab,
identical to `ticks.jsonl`'s `action.mouse_left`) - written only for
policy-driven live-control sessions, 1:1 aligned with `ticks.jsonl` by
`frame_idx`. `takeover_frames()` now takes the episode dir, reads that
sidecar if present (empty set otherwise - human-demo/replay episodes have
no `policy.jsonl` at all), and skips malformed lines rather than raising.
Verified against the doc's own reference episode
(`live_policy_hybrid_gated_ts4_1`): 729/3918 frames, exact match.

Verified headless against real episode data: seek lands within 1 frame of
the clicked position, review-mode seek/play both stay confined to labeled
frames, resize doesn't crash, and 410/410 tests pass (5 new, covering
`takeover_frames()`'s sidecar parsing).

### Predicted-vs-recorded arrows, colored by takeover

Extended `load_policy_log` (same sidecar, now returning the full per-frame
row instead of just the takeover flag) and wired it into the "comparisons"
arrow overlay: the always-on "recorded" arrow turns white on a takeover
frame instead of its usual red (it's the human's grab there, not the
policy's output), and a new "predicted" arrow (blue, `policy.jsonl`'s
`predicted_deg_s`) is drawn alongside it whenever the episode has a sidecar
- labeled "predicted (not inserted)" during takeover specifically. Together
they give the full picture per docs/TAKEOVER_DATA.md's "comparing intent
against action" section: what the policy wanted, and separately, whether it
actually got inserted or the human's own input did instead.

Verified against `live_policy_hybrid_gated_ts4_1` frame 147 (takeover,
human momentarily still: recorded correctly reads (0, 0) while predicted
shows the policy's real, suppressed intent) and frame 149 (takeover, human
moving: recorded correctly reads a nonzero deg/s converted from raw mouse
counts). 411/411 tests pass.

---

## 2026-08-24 (evening) — the eval protocol, and why v1 was thrown away

Two eval flights were flown, then discarded as a comparison set. Recording
both the reason and the discarded data, because the mistake is the finding.

### Why an eval protocol exists at all

The first live comparison round (T1/T2, four flights) turned out to measure the
pilot as much as the policy. The intervention *strategy* varied between
flights - how long to steer during a recovery, whether to rescue a checkpoint,
whether to wait for the model to fail or reacquire immediately - so the
intervention rate was not a property of the model.

Measured noise, from splitting existing flights into halves:

    flight              whole   half1   half2  spread   quarter range
    hybrid_gated        21.9%   21.4%   22.4%   0.9pp   17.0 - 30.3
    hybrid_ts1          22.7%   20.1%   25.2%   5.1pp   15.3 - 30.7
    hybrid_ts2          24.7%   24.6%   24.8%   0.3pp   16.5 - 35.3
    vector_base         26.1%   22.7%   28.8%   6.1pp   13.4 - 42.8

**The noise inside one flight is as large as the difference between models.**
Half-to-half spread reaches 6.1pp; the entire between-model range is 4.2pp.
Per-flight SD is roughly 2-3pp, so resolving a 4pp difference needs ~4 flights
per model - and a smaller true difference is unreachable at any practical
number. An earlier "3 runs per model" figure in this log was a rule of thumb,
not a power calculation, and was wrong.

### v1: wait-and-see. Discarded after two flights.

v1 said: intervene only after 3s with no ring *and* no heading change, never
rescue a checkpoint, release as soon as any ring is on screen. The intent was
to keep the pilot's judgement out of the measurement.

It failed for two reasons, both visible in the first two flights:

1. **WoW races auto-fail on a checkpoint timer.** Letting a run die ends the
   experiment after a single event, which is the opposite of what the variance
   above demands. The protocol was optimising for exactly the wrong quantity.
2. **Late recoveries poison every gate that follows.** The pilot's own note on
   flight 1: *"ruined default route because had to recover in awkward spots"*.
   Gates missed after a bad recovery are the model failing in a state the
   *pilot* created, not on the course.

Flight 2 independently reported the same: *"failures from awkward positions
after recovery"*.

### v2: prompt recovery to a standard approach

- **Trigger**: the current ring leaves the screen, or collision is imminent.
  Both observable and fast; neither asks whether it is "flying badly".
- **Recover to the gate, not the line**: put the character on a normal
  approach to the current checkpoint, then release. The same target every
  time, however badly it erred.
- **Log the miss anyway.** Recovery keeps the race alive; it does not erase the
  failure. A model rescued five times scores `gates_missed: 5` even if the race
  completes. Decoupling "did it fail" from "did the race end" is what makes
  prompt rescuing safe.
- Metric is **interventions and misses per gate**, not time-to-failure - many
  events per race, so far lower variance.

What v2 gives up: it cannot measure how far a policy gets unattended, which is
the thing that actually matters. That is unmeasurable under a race timer, so it
gets its own check - one **unattended attempt** on the winning config, accepting
that the race dies. Rescued races give the ranking; the unattended attempt gives
the completion claim.

### Discarded flights, kept as data

    eval_v1_gated_d03    policy_hybrid_gated,  ensemble 0.3, 4689 frames
    eval_v1_vector_d03   policy_vector_v2,     ensemble 0.3

Both are renamed `eval_v1_*` and their reviews annotated. **The recordings are
fully valid** - arm-gated, aligned sidecars, takeover fields present - and are
good DAgger training data. Only their *intervention rates* are incomparable to
v2 flights.

Their subjective verdicts still stand and are worth keeping:

    eval_v1_gated_d03   close range worse; "big issues on the multiple
                        checkpoints ... not promising"
    eval_v1_vector_d03  close range better than reference; no-detection
                        "spun / lost control"; two_rings "hesitates briefly
                        then commits"; "can't handle no detections, tries to
                        do something but can't"

Both models failing the no-detection case is notable: the gated hybrid was
built specifically to fix it, and on this evidence has not.

### Review rubric

Free-text prose described different things every flight, so reviews could not
be lined up. Now a fixed set of independent dropdowns, each also free-text:

    gates_cleared / gates_missed / yaw_aggression / close_range /
    no_detection / two_rings / opposite_steering / unattended_finish / notes

`gates_cleared` and `gates_missed` are two fields because "gates passed" read
equally as "flown through" and "gone past" - a column meaning opposite things
on different flights is worse than no column. `two_rings` was added to score
routing decisiveness when two checkpoints are visible, which is the case the
coherence pass and the two-class split exist for and which no earlier axis
captured.

---

## 2026-08-24 (night) — DAgger weighting works, and reveals the real ceiling

Four variants trained from the best hybrid (`policy_hybrid_gated`: gated,
frozen trunk, per-class, coherence `area`, stickiness 0.25, smooth_l1, 20ep),
adding 2285 recovery chunks from ten takeover recordings at increasing weight.

### What weighting did

    ALL FRAMES                rmse   amp_yaw   amp_pitch
    policy_hybrid_gated      0.771     0.57      0.51
    policy_hybrid_dag_mix    0.774     0.60      0.54     (weight 1, 12.7% of data)
    policy_hybrid_dag_w3     0.799     0.70      0.68
    policy_hybrid_dag_w6     0.870     0.84      0.74
    policy_hybrid_dag_only   0.951     0.93      0.64     (recovery frames only)

    NO-DETECTION SLICE        rmse   amp_yaw
    policy_hybrid_gated      1.013     0.31
    policy_hybrid_dag_mix    1.024     0.37
    policy_hybrid_dag_w3     1.096     0.50
    policy_hybrid_dag_w6     1.138     0.66
    policy_hybrid_dag_only   1.447     1.13

Amplitude rises monotonically with recovery weight, exactly as intended - on
no-detection frames it goes 0.31 -> 1.13, i.e. from a third of human amplitude
to matching it. RMSE rises with it, which is what escaping mean-collapse must
look like: the hedging predictor is the RMSE-optimal one.

### But the added motion does not point the right way

Correlation with the human's action is scale-invariant, so it separates "more
aggressive and right" from "more aggressive and wrong":

    no-detection slice          r      sign%    amp
    policy_hybrid_gated       0.257    58.4%    0.41
    policy_hybrid_dag_mix     0.267    61.3%    0.48
    policy_hybrid_dag_w3      0.248    64.2%    0.61
    policy_hybrid_dag_w6      0.264    59.5%    0.83
    policy_hybrid_dag_only   -0.073    53.2%    1.29

**r is flat at ~0.25 regardless of weight**, while amplitude triples.
`dag_only` goes anti-correlated. The models get louder, not better informed.

### The pixel branch does not help where it was supposed to

    no-detection slice, correlation with the human
    policy_vector_v2   (no pixels at all)   0.332   <- best
    last-known ring u  (ONE scalar)         0.300
    policy_hybrid_gated (pixels gated ON)   0.257   <- worst

**The detection-only policy beats the gated hybrid on the exact slice gating
exists to fix**, and a single scalar - where the ring was last seen - beats the
whole pixel-equipped model.

**This corrects an entry earlier the same day.** The morning log recorded "the
hybrid beats the vector policy exactly where detections fail (rmse 0.891 vs
1.068) - the pixel branch is earning its place". That comparison was RMSE-based,
and RMSE favoured the hybrid *because it hedged harder*: lower amplitude gives
lower error on a high-variance slice. On a scale-invariant metric the ordering
reverses. The gating rationale was built on a metric artifact, by exactly the
mechanism this log had spent the day warning about.

### Temporal context does not raise the ceiling either

Vector policy, identical otherwise, feature `history` swept:

    history   ALL r   NODET r   NODET amp
          1   0.615    0.332      0.36
          2   0.614    0.256      0.42
          4   0.608    0.201      0.49
          8   0.593    0.294      0.61

Flat and non-monotonic. With n=272 the standard error on r is ~0.055, so the
whole column is one noisy line.

### The finding

**On no-detection frames the achievable correlation with current inputs is
~0.33, and essentially all of it is carried by one scalar: the ring's
last-known screen position.** Neither recovery data, nor loss weighting, nor
pixels, nor temporal history moves it. What to do when the ring is lost depends
on information the recorded features do not contain.

That reframes "the model drifts straight" from a training failure into an
observability limit. The policy is not under-trained; it is under-informed.

### Limitation of this measurement

The holdout is run22 - a clean race, where the 272 no-detection frames are the
human's own brief losses, not the deep-lost states a DAgger recording targets.
So this slice may understate what recovery data is worth in the states it was
collected for. The correlation result is solid about run22 and provisional
about live recovery; `dag_w3` is worth one flight on that basis.

### Bug fixed in passing

`--train-episodes` was applied *before* `--add-episodes`, so takeover
recordings - which belong to no section - were always rejected, making "train
on recovery frames only" impossible. Now applied after the union.

Also: the batch script reported `exit=0` for a run that exited 1, because
`echo "... exit=$?"` ran a `$(date)` substitution first and clobbered `$?`.
Every exit code in that batch's log was meaningless.

---

## 2026-08-24 (late) — first real no-ring behaviour, and the bias that shadows it

Three live flights of the DAgger-trained hybrids (`test2_dag_mix_d10`,
`test3_dag_mix_d10`, `test2_dag_w6_d10`), all at ensemble decay 1.0.

### These flights contain the states run22 does not

    flight               nodet%   >0.25s   >0.75s   max age
    run22 (holdout)        6.2%     0.0%     0.0%     0.21s
    test2_dag_mix_d10     21.6%    31.2%     2.6%     0.95s
    test3_dag_mix_d10     15.8%    25.6%     7.3%     1.80s
    test2_dag_w6_d10      16.9%    23.7%     0.3%     0.80s

**run22 has no frame where the ring is lost for more than 0.21s.** Its 6-21%
"no-detection" frames are detector flicker. Every offline conclusion about
no-ring behaviour drawn from it - including this log's own "ceiling r ~ 0.33" -
was measured on flicker and says nothing about genuine loss.

Live flights reach 0.8-1.8s. The evaluation set has to come from flights, not
from a clean race.

### What the models do while blind

Policy-driven frames only (takeover excluded), ring gone >= 3 ticks:

    flight              stretches  mean len  |pred| deg/s  committed  toward last_u
    test2_dag_mix_d10        75      10.6        48.2       33/75         7/33
    test3_dag_mix_d10        52       8.9        41.2       32/52        15/32
    test2_dag_w6_d10         52       7.8        80.3       26/52         7/26

"committed" = every sizeable command in the stretch shares one sign, i.e. it
holds a rotation rather than dithering.

Two real results:

1. **The amplitude gain is live.** `w6` averages 80.3 deg/s while blind against
   `mix`'s 41-48, and the baseline hybrid's typical ~18. The user's report -
   "some turns without visible rings are so snappy they are completed faster
   than I do it when I try hard" - is this number.
2. **Roughly half the blind stretches are committed rotations** (44-62%), which
   is the behaviour that was entirely absent before.

### The result that undercuts it

`toward last_u` - did the committed rotation turn toward where the ring was
last seen - is **21%, 47%, 27%**. At or below chance.

This is not independent of the bias below. The course turns left far more than
right (base chunks are 29% positive-yaw), so rings usually exit the left edge
and the correct recovery is usually leftward. A policy with a rightward DC
offset turns the wrong way *systematically*, and the flight with the least bias
(`test3_dag_mix`, mean +2.42) has by far the best direction score (47%) while
the most biased (`w6`, +12.12) has one of the worst (27%).

### The rightward bias, measured

    policy output, armed        mean yaw   frac >0
    test2_dag_mix_d10             -3.07     45.8%
    test3_dag_mix_d10             +2.42     49.6%
    test2_dag_w6_d10             +12.12     59.3%   <- the felt bias

    training data               mean yaw   frac >0
    base chunks                   +0.042    29.0%
    recovery chunks               +0.698    36.3%   <- 16x the base mean

The recovery demonstrations carry a rightward *magnitude* skew: most recovery
ticks are leftward (64%), but the rightward ones are much larger. Weighting
recovery 6x amplifies that skew 6x, which is exactly the ordering the three
flights show. **The bias scales with `--add-weight`.**

Consequence for data collection: recoveries must be deliberately balanced
left/right, or more DAgger data entrenches the defect rather than fixing it.

### Standing caveats

- **Single track.** The base data's own turn distribution (29% right) is baked
  in; more runs on the same course deepen a track-specific prior rather than
  teaching general recovery.
- **Confound between commitment and bias.** A DC offset also produces
  confident-looking sustained turns. Some of what reads as decisiveness may be
  the offset carrying the model round. Balanced recovery data separates them;
  nothing measured so far does.

### Crash fixed

`executor.chunk.tolist()` in the chunked recorder: `advance()` prunes any plan
whose cursor passes its span, and a horizon-8 plan spans 8*0.021 = 168ms, so a
single control tick longer than that expires the plan on the tick it was
created, leaving `executor.chunk` None. A frame hitch - a collision, a stall,
GPU contention - is exactly when that happens, so it fired in the interesting
moments. Now logs `new_chunk` directly, which cannot be None in that branch.

---

## 2026-08-24 (late) — takeover compaction, and a positional-extraction trap

A DAgger flight is ~4000 frames of which only the takeover stretches ever
become chunks (`extract_chunks` keeps `source="human"` only). At 6 MB/frame
that is ~25 GB on disk to yield a few hundred usable chunks, and every pass
over it - detection caching most of all, at ~21ms/frame - pays for the whole
recording.

`scripts/compact_takeover.py` keeps the takeover runs plus a margin:

    test3_dag_mix_d10   4158 -> 614 frames (14.8%)   26 GB -> 4 GB   6.8x
    test2_dag_mix_d10   4788 -> 996 frames (20.8%)   30 GB -> 6 GB
    all takeover eps                                 375 GB -> 163 GB  2.3x

**Verified equivalent, not assumed**: at `stride=1` the original and compacted
episodes yield 147 identical chunks each, and a kept frame is byte-identical
to its source.

### The trap it had to avoid

`extract_chunks` is **positional**: it slices `ticks[t : t+horizon]` and
assumes they are consecutive in time. That holds for a recording. It does not
hold after compaction, where surviving frames are adjacent by index and -
measured on the test episode - **up to 25.9 seconds apart by clock**. A chunk
spanning such a cut would describe a jump across the course as one 8-tick
action, silently, with no error anywhere.

`extract_chunks` now rejects any chunk whose internal tick gaps exceed
`max_gap_s` (default 0.5s). Measured on five uncompacted recordings it drops
**zero** chunks, so it is safe on by default and only ever fires on a cut.

The second trap is that `build_base_matrix` is sequential - last-known ring
position and `age_s` carry tick to tick - so frames immediately after a cut
would inherit state from a frame that is no longer adjacent. `--pad 32`
(~0.67s) keeps enough run-up for `age_s` to re-establish, and preserves the
approach that shows *why* the takeover happened.

### Why not record takeover-only from the start

Considered and rejected. Compaction after the fact keeps the padding and the
run-up, which a takeover-only recorder cannot, and it preserves what the policy
was doing *before* the grab - which is where several of this session's findings
came from (the `predicted_deg_s` vs `human_counts` comparison needs both).
Compaction gets the same space saving without foreclosing the analysis.

### Selector note

`--all-takeover` selects only episodes containing **both** `policy` and
`human` sourced frames. A pure human demonstration (run1-31) is entirely
human-sourced; every frame of it is training data and it must never be
compacted. The first version of the selector matched those too.

---

## 2026-08-24 (night) — UI investigation closed: it was never the code

`label_view` had become unusable: ~60s to a window, then a 100s+ black screen
on opening a timeline, unresponsive to Ctrl-C.

**Root cause: Xwayland degrades over a session, shared across every X client.**
After a session restart the same picker laid out in **112 ms** where it had
taken **27 860 ms** minutes earlier. 250x, no code change.

Proof the accumulator is the X server and not the app:

    six identical screen swaps in ONE process:   647 -> 1134 ms
    a FRESH process straight afterwards:         2036 ms, then 2421 ms

A brand-new process inherits the slowness. And during a 47s layout the process
used **0.08s of user CPU (0.2%)** with **142 major page faults** - neither
computing nor paging, just blocked on X.

Clearing it: restarting `label_view` does nothing; `pkill Xwayland` resets it
(GNOME respawns it, only X11 clients die) or re-login.

### Two real leaks found while chasing it, both fixed

- `PickerScreen` called `trace_add` on every `refresh()` for variables that
  persist across refreshes, so after N refreshes each checkbox var carried N
  identical callbacks and fired its handler N times per click.
- `destroy()` freed the frame but not the `tk.Variable`s behind it: ~88 leaked
  Tcl variables and ~51 commands per screen swap.

`tk_utils.release_variables()` unregisters traces and unsets the Tcl variables.
Verified flat at 47 vars / 166 commands across six swaps.

**The fix did not change the slowdown** - time still climbed 1499 -> 2999 ms
with the counts flat, and that is precisely what proved the accumulation was
elsewhere. A real bug, correctly fixed, that was not the bug being hunted.

### A rewrite was proposed and declined

The user proposed rewriting `label_view` wholesale. Declined on the evidence:
the cause is not in the code, so a rewrite would have shipped an identically
slow UI while putting hard-won label correctness (the gold/blue rim bug, trim
reindexing, prefs isolation) back on the table.

### Methodology failure worth recording

Four hypotheses were reported to the user with more confidence than the
measurements supported - data loading, widget count, `repaint_now`, swap - and
every one was wrong. The common error: comparing across runs in an environment
with 3-10x variance. The user was right to say "your tests don't work in real
life"; the synthetic tests constructed screens inside an already-warm process
and structurally could not reproduce either the startup cost or the hang.

Full record in `docs/UI_PERFORMANCE.md`.

---

## 2026-08-25 — input/knob round: what each knob is, and why it exists

`policy_hybrid_r40` became the mainline on evidence (see the terrain section
below). This entry records the reasoning behind every knob added afterwards, so
the next round does not re-derive it.

### What r40 actually sees

    21 numbers + one 144x256 RGB frame

     0-7   current ring: u_last, v_last, fresh, age_s, conf, du, dv, rate_present
     8-15  next ring:    the same eight
    16-20  telemetry:    glide_speed/100, is_gliding, is_flying, is_falling, telem_ok

    image -> FROZEN ImageNet ResNet18 -> 512
    vector -> Linear(21->64) -> ReLU  ->  64
    concat 576 -> Linear(576->256) -> Linear(256->16)   (8 steps x yaw,pitch)

Gate: column 2 (`current.fresh`). Image branch multiplied by zero when a ring
is visible, so pixels only speak when detection is lost.

**Only the head and vec_encoder train** - ~150k parameters against 11M frozen.
The objective is `smooth_l1` against recorded human actions. It contains **no
term for staying airborne, keeping speed, or passing a gate** - every quantity
that was shown today to predict flight quality is invisible to training. That
gap is why models are still selected by hand from live flights.

### Dead inputs (experiment 1) - measured, then confirmed harmless to remove

    is_flying   identical to is_gliding on 100.0% of frames
    telem_ok    constant (decoding never failed)
    is_falling  true on 0.57% of frames - KEPT: rare, but it is the terrain signal

`--lean-telemetry` drops the first two (21-d -> 19-d).

    r40_lean  rmse 1.684   amp 0.42/0.29
    r40_ctl   rmse 1.660   amp 0.43/0.29

Identical within noise on 553 chunks, which is the correct result: removing
inputs that carry no information should change nothing. Kept as a hygiene
option, not a win. `r40_ctl` reproduced the original r40 (1.660) exactly, so
the training path is deterministic and single-variable comparisons are
trustworthy.

**Correction recorded:** an earlier column-naming script *inferred* field names
rather than reading `features.py`, and reported `in_race` and `can_glide` as
inputs. Neither exists in the vector. The user reasoned from those wrong names.
The measurements were of the right columns; only the labels were invented.

### `gate_alpha` - why a hard gate is wrong

The gate was a hard zero: `img * (1 - fresh)`. **One false-positive detection
blanks the image branch entirely for that tick** - a discontinuity the model
cannot smooth over, occurring exactly during the multi-ring confusion the live
reviews keep naming.

`--gate-alpha` is the passthrough coefficient, in the user's convention:

    0.0  image fully off when a ring is detected   (the original hard gate)
    0.3  30% of the image survives
    1.0  no gating at all

Interacts with `vec_embed`: weak gating means the image branch contributes on
most frames rather than a fifth, which makes the 89/11 width imbalance matter
more. So `vec_embed` is swept at alpha=0 first, as a clean single variable.

### `vec_embed` - the 89/11 imbalance

The fusion is a concatenation, and the head cannot tell which side an input
came from:

    [ 512 image ][ 64 vector ] = 576   ->  89% of the head's input width is image

Raising `vec_embed` adds no information - the same 21 numbers go in - it gives
them comparable width so the head is not dominated by image dimensions purely
by count. Never tested under gating: the earlier bottleneck experiment predates
the gate, and that conclusion does not transfer.

### `facing_rate` - the missing feedback loop

The policy is **open-loop on its own actions**: it emits a yaw rate and never
learns whether the character turned. It cannot perceive hitting a wall, sliding,
or turn radius changing with speed - all states where commanded and actual yaw
diverge ("slided on walls, lost a lot of speed", user, eval_r40).

`facing[t] - facing[t-1]` closes that loop. **Absolute facing stays excluded** -
that is the course-memorisation poison this module's docstring bans - but the
DELTA is proprioception and is invariant to where you are on the course.

### Two rate bugs, found because the user asked for all rate combos to be checked

**New, introduced and fixed the same night.** Telemetry `facing` updates at
**~20Hz** while capture runs at **40-53Hz**, so **>54% of ticks carry an
unchanged value** (measured: identical to previous tick on 54-57% of frames).
The first implementation differenced every tick and emitted `rate=0,
present=1` on stale samples - asserting "the character did not turn" when the
truth was "no fresh reading", on more than half of all frames. Now it
recomputes only when `facing` moves and zero-order-holds between updates,
decaying to 0 after 0.25s of genuine stillness.

Sign verified against commanded yaw on real flights - a wrong sign here would
be worse than no feature at all:

    run21        corr(cmd_yaw, measured_rate) +0.687   sign-agreement 98.6%
    run25                                     +0.816                  99.3%
    dag_vakthros                              +0.634                  91.8%

**Pre-existing, diagnosed, NOT yet fixed.** `uv_rate` shares `rate_clip=5.0`
and saturates badly on the `next` stream:

    column    std    p99|x|   saturated%
    cur_du   1.540   5.000       6.70%
    cur_dv   1.630   5.000       7.52%
    nxt_du   2.703   5.000      23.53%
    nxt_dv   2.534   5.000      18.97%
    facing   0.283   0.992       0.00%

The cause is not fast motion. `uv_rate` is `(u - prev_u)/dt` between
consecutive *detections* with no bound on plausible displacement, so when the
detector flips between two different rings frame to frame, `u` jumps ~1.0 in a
tick and the "velocity" is meaningless. **For ~20% of frames those columns are
effectively three-valued.** The multi-ring instability, leaking into a feature
nobody was watching.

Proposed fix (not applied): reject the rate when displacement is implausible
for one tick - that is a target switch, not motion - rather than clipping it
into a saturated value.

### Deferred deliberately

**DINOv2 in place of ResNet18.** Argued for, then largely withdrawn under
challenge. The claim "costs nothing at inference" was **wrong**: DINOv2 runs
LAZILY (`live.py:154`), only when YOLO finds no box, ~20% of frames. It is also
not a drop-in - it yields a spatial patch grid where ResNet18 yields 512 pooled
numbers, so it needs a pooling design. And the evidence shows DINOv2 features
let a small head *localise rings*; that is not evidence they encode terrain or
ground proximity, which is what the image branch is actually needed for.

One narrow point survives: under gating, ResNet18's forward runs on **every**
frame and is multiplied by zero on ~80% of them. Free compute to reclaim,
independent of any swap.

### Chunked execution - an earlier claim corrected

Measured on the user's own flights (`plan_step` in the sidecar):

    plan_step reached: 0:85%  1:14%  2+:~1%
    new plan on 77-78% of ticks
    active plans (ensemble): mostly 4-8 alive at once

The *newest* plan is replaced before step 2 in 99% of ticks - but 4-8 plans are
alive simultaneously, so each tick blends step 0 of the newest with steps 1-5 of
older ones. The earlier "84% of the horizon is computed and thrown away" was
measured WITHOUT ensembling and no longer holds. **Horizon and ensemble window
are the same knob**: cutting horizon to 2 would cap the ensemble at 2 plans and
shorten smoothing to ~40ms, against measured ~80ms excursions.

---

## 2026-08-25 — terrain awareness: the failure no metric could see

The user asked for analysis across `is_gliding` and low glide speeds after
flying r40 and r60. It exposed a whole axis nothing in this project measures.

### Attribution matters, and the naive version says the opposite

First pass, counting flight losses wherever they occurred:

    eval_r40   policy 89.1% gliding, 6.1 lost/min  |  human 79.5%,  8.5/min
    eval_r60   policy 90.7% gliding, 5.6 lost/min  |  human 69.0%, 21.1/min

which reads as r60 being *better*. It is an artifact: the human grabs control
as things go wrong, so the loss lands in the human's segment. Attributing each
`is_gliding` True->False edge to whoever was flying **1 second before** it:

    flight                takeover   losses (policy)   slow-glide   speed p50
    r40 vakthros            10.7%     0.6/min             3.4%        59.5
    r60 vakthros            13.3%     1.4/min             7.2%        54.3
    r40 river_rapids        21.0%     6.1/min             4.4%        52.2
    r60 river_rapids        27.5%     7.2/min             6.3%        48.4

**r40 beats r60 on every metric, on both courses.** Two independent courses
agreeing is far stronger than the single-course read that preceded it. r60 is
also the only flight with human-CAUSED losses (3) - the user crashing while
trying to rescue it, which is what "almost no control" feels like from inside.

### The finding

**r60 wins every offline metric** (amplitude 0.55, sustain 4.1, the highest of
any model) **and loses every live one.** Amplitude has no terrain term, so past
r40 it buys ring-fixation by flying into the ground.

Course difficulty dwarfs model differences: vakthros_ascent costs 0.6-1.4
losses/min, river_rapids 6.1-7.2 - a **10x gap**. Any comparison must hold the
course fixed or the course swamps the model.

### Ability presses now recorded (they never were)

`Action.ability` was `"none"` on all 4515 ticks of every flight and
`keys_held` was always empty - the monitor watched only F3 and the mouse
buttons. Now tracks `1` / `2` / `3` / `space`.

Recorded as key-down EDGES, not holds: the user double-taps space for
altitude, so a held-state sample would score five taps as one press. The
policy never presses abilities, so **every press is a human intervention** -
a discrete deliberate act, and therefore a cleaner signal than takeover
percentage which depends on how long the mouse is held.

Two derived metrics: `abilities/min` (intervention rate) and **`abilities per
flight-loss`**. The user presses for three reasons - recover a lost line,
restart from the ground, catch a checkpoint fast. The first two follow a
flight loss, the third does not, so a high ratio means abilities are being
spent on something other than crashes, i.e. the model is slow through gates
rather than crashing. That separates the two failure modes the reviews
describe: r60's "lost flight insane amount of times" from r40's
"kissthewalls, lost a lot of speed".

Cannot be back-filled: the four existing flights show 0.0 because the presses
were never captured.

### Knob round results (2026-08-25 02:05)

All six share r40's recipe, one variable each, on the 553-chunk recovery
holdout (`dag_vakthros` + `dag_river_rapids`, two unseen courses):

    model                knob                      dim   rmse   amp_yaw
    policy_r40_ctl2      control                    21   1.665    0.44
    policy_r40_facing    + measured yaw rate        23   1.618    0.45   <- best
    policy_r40_vec512    vec_embed 512              21   1.637    0.49
    policy_r40_vec256    vec_embed 256              21   1.662    0.49
    policy_r40_a03       image passthrough 0.3      21   1.752    0.52
    policy_r40_a07       image passthrough 0.7      21   1.834    0.57

**`facing_rate` wins: -2.8% rmse at equal amplitude.** It is also the only knob
that added information rather than re-weighting existing inputs, which is the
reason it was promoted above the gate.

**`vec_embed` helps monotonically** (1.665 / 1.662 / 1.637 for 64/256/512) and
lifts amplitude 0.44 -> 0.49. Real but smaller, and vec256-vs-control (0.003)
is inside the noise floor of a 553-chunk holdout.

**Weakening the gate HURTS monotonically** (1.665 / 1.752 / 1.834 for alpha
0.0 / 0.3 / 0.7). Letting pixels speak while a ring is visible makes the model
worse - direct evidence FOR the hard gate, and consistent with the
course-memorisation finding: the image branch pulls steering away from the ring
it can actually see. The user's intuition here (a small passthrough would help
against false positives) is not supported; the false-positive cost is smaller
than the memorisation cost.

Amplitude again rises as rmse worsens (0.44 -> 0.57 across the alpha sweep) -
the decoupling seen all session, and the reason none of this is settled until
flown. `r60` won every offline metric and flew worst.

Untested: `facing_rate` and `vec_embed` together.

Saved: `docs/results/2026-08-25_knob_round.md`,
checkpoints in `data/models/hybrid/policies/session_2026-08-25/`.

### facing_rate is yaw-only — the user's "double-edged" note, confirmed

The user observed on returning from live tests that turn rate is a double-edged
metric because **it lets the model distinguish pitch from yaw movement**. The
split in the knob-round numbers confirms it exactly:

    model              rmse    rmse_yaw   rmse_pitch
    policy_r40_ctl2    1.665     1.849       1.458
    policy_r40_facing  1.618     1.761       1.462
    change            -2.8%     -4.8%       +0.3%  (noise)

**The entire gain is in yaw. Pitch is untouched.** That is not a coincidence:
`facing` is horizontal heading, so `facing_rate` measures yaw and nothing else.

### Why this matters more than a 2.8% number

Before this feature, the only motion signal was `uv_rate` - the ring's velocity
across the screen. That quantity **conflates several causes**: the character
yawing, the character pitching, and the character translating through space. A
ring drifting left could be any of them, and the policy had no way to separate
them.

`facing_rate` supplies one term of that decomposition. Given how much of the
screen motion is explained by measured yaw, the remainder is attributable to
pitch and translation. The policy can now, in principle, learn "the ring moved
left but I did not turn, so I am sliding" - which is precisely the wall-slide
state the reviews describe and which was previously unobservable.

### The other edge: there is no pitch counterpart, and cannot be

Checked the wire format (`addon/MountNavTelemetry/fields.lua`): the addon sends
`x`, `y` (horizontal map yards), `facing`, two speeds, charges, flags,
race_time, ring_index, game_time. **There is no altitude and no pitch field at
all.** `x`/`y` are ground-plane coordinates, not height.

So the feedback loop is closed on yaw and remains fully open on pitch. The
asymmetry is structural, not an oversight in the feature - and it predicts
exactly what the table shows.

Consequences to watch:

- A yaw-only feedback term may **bias the model toward yaw explanations** of
  screen motion, since that is the only channel it can verify.
- `amp_pitch` has been stuck near 0.29 across every variant this session while
  `amp_yaw` moves freely (0.44 - 0.57). Pitch being the un-instrumented axis is
  a candidate explanation that was not previously on the table.
- Pitch errors ("wants altitude while requirement is to lower it",
  2026-08-24; "major hitting ground moments", r60) are the failures that have
  proven hardest to shift all session.

**The obvious follow-up is an addon change, not a model change**: exposing
altitude would make `d(altitude)/dt` the direct pitch analogue of
`facing_rate`, closing the second half of the loop. That is one extra field in
`fields.lua` plus a regenerated `fields.py`, and it would also finally give the
terrain metrics a ground-proximity term - the thing every live review keeps
describing and no input can currently see.

### Live confirmation on wild_preserve_stalom (2026-08-25, end of session)

The user re-flew the knob-round models on `wild_preserve_stalom` (run22's
course) after testing on vakthros. Verdict: **"changes are drastic"** - every
effect seen on the harder vakthros course was reinforced, more strongly, on the
easier one.

Caveat to carry forward, since it cuts both ways: `wild_preserve_stalom` is the
most-represented course in the training set. run22's clean demo returned to
training when it was retired as holdout, and the course still supplies 20% of
the takeover pool after capping. So gains there are partly best-case /
memorised performance, and the vakthros + river_rapids results remain the
generalisation evidence. That the two agree in DIRECTION is the encouraging
part; the magnitudes on wild_preserve should not be quoted as generalisation.

---

## 2026-08-25 11:02 — combo round: the two winning knobs are additive, and act on different axes

Trained the combination the knob round left open (`--facing-rate` +
`--vec-embed`), plus a lean-telemetry variant, in one shell. Same recipe, same
holdout, identical chunk counts (27797 / 553) — directly comparable to the
knob-round table. Full numbers: `docs/results/2026-08-25_combo_round.md`.

    model                            dim   rmse    yaw    pitch  amp_yaw amp_pit
    policy_r40_ctl2       control     21   1.665  1.849  1.458    0.44    0.29
    policy_r40_facing     + yaw rate  23   1.618  1.761  1.462    0.45    0.29
    policy_r40_vec512     vec 512     21   1.637  1.817  1.435    0.49    0.35
    policy_r40_facing_vec512  both    23   1.589  1.732  1.431    0.50    0.35
    policy_r40_facing_vec256          23   1.590  1.725  1.444    0.54    0.33
    policy_r40_facing_vec512_lean     21   1.629  1.789  1.452    0.55    0.33

**The gains are additive to three decimals.** facing alone is -0.047, vec512
alone -0.028; the sum predicts 1.590 and the measured combination is 1.589.
Per-axis the same holds (predicted yaw 1.729 / measured 1.732, predicted pitch
1.439 / measured 1.431). That is the expected outcome for two knobs that
operate on different parts of the network — one adds a measured quantity to
the input, the other changes how much of the vector branch survives the concat
against the image branch's 512. They do not compete for the same capacity.

Practical consequence: **no joint grid is needed.** facing and vec_embed can be
tuned independently and their effects added.

**The axis split is clean, and it revises a standing theory.** `facing` is
horizontal heading, so `facing_rate` is a yaw measurement: -0.088 yaw,
+0.004 pitch (noise) — now confirmed in two independent rounds. `vec_embed` is
the mirror image and is the **only knob found so far that moves pitch**,
improving both its error (-0.023) and its amplitude (0.29 -> 0.35).

That 0.35 matters more than its size. `amp_pitch` had been pinned at 0.29
across every variant for an entire session, which was written up as evidence
that pitch cannot improve because the addon sends no altitude and pitch is
therefore un-instrumented. **That reading was too strong.** Missing altitude
was not the only constraint on pitch — a 64-wide vector branch against a
512-wide image branch was also one, and widening it released pitch amplitude
without adding any new telemetry at all. Exposing altitude in `fields.lua`
remains worth doing, but as an additional lever, not the sole one.

**vec256 vs vec512 is now a live question, not an offline one.** With facing
present they tie on rmse (1.590 / 1.589, inside the ~0.03 noise floor of a
553-chunk holdout) and separate only on amplitude: 0.54 vs 0.50 yaw. Amplitude
has tracked live verdicts better than rmse all session, so 256 is the snappier
candidate and 512 the steadier one. Both fly.

**`--lean-telemetry` hurts in combination**: 1.589 -> 1.629, worse on both
axes. Dropping `is_flying` (a 100% duplicate of `is_gliding`) and `telem_ok`
(constant) should have been free and was not. Either the duplication check
misses something those columns carry, or removing two columns perturbs input
normalisation enough to matter at this holdout size — not distinguished, and
not worth distinguishing while it is the round's loser.

**Measured GPU contention, for scheduling.** Training holds 75-83% GPU
utilisation and ~700 MiB (2974 -> 3649 of 8192). VRAM is not the binding
constraint for running a live session alongside it; compute is. Recording in
parallel is free (capture + CPU + disk), but a *scored* flight during training
would run the loop on roughly a fifth of the card, and tick-rate jitter is
half of what "snappy" vs "timid" is judging. Scored flights wait for the shell.

Wall time 291 / 300 / 322 s per model.

---

## 2026-08-25 11:15 — live flights on wild_preserve: amplitude ranked backwards, RMSE held

Three knob-round models flown back to back on `wild_preserve_stalom`
(chunked + ensemble, decay 1.0, latency-compensate off). Human review in each
episode's `review.txt`; objective metrics from the new `scripts/score_eval.py`.
Full write-up: `docs/results/2026-08-25_wild_preserve_flights.md`.

    model              rmse   amp_yaw  race_s  tko%  yawrev/s  |yaw|  commit  slow%  abil
    policy_r40_facing  1.618   0.45     68.1   3.4     1.73    39.95   23.1   12.2   1x2
    policy_r40_vec512  1.637   0.49     86.8  14.6     3.62    43.43   12.0   11.9   1x2 3x1
    policy_r40_a03     1.752   0.52     75.7   9.8     3.87    47.88   12.4   16.5   1x5 3x1

`facing` was called "best yet, precise and fast", "closest to the unattended
ever", opposite steering *none*. `vec512`: "not stable, fixation worse,
snappiness worse", "oscillates between them". `a03`: "very unstable, sometimes
starts to spin off even on clear rings", opposite steering *frequent*.

**The headline is a correction to our own working assumption.** After `r60`
won every offline metric and flew worst, amplitude was promoted as the metric
that tracks live verdicts better than RMSE. This batch reverses that:

    offline rmse   1.618 < 1.637 < 1.752    matches live quality order
    offline amp    0.45  < 0.49  < 0.52     exactly opposite to live quality
    live |yaw|     39.95 < 43.43 < 47.88    exactly opposite, same ordering as amp

So amplitude is not a live-quality predictor; on this batch it is an
anti-predictor, and it reproduces itself live (mean |yaw| lands in the same
order), which rules out "the offline holdout was unrepresentative" as the
explanation. The mechanism is now clear and was always latent in the
definition: **amplitude cannot separate commitment from oscillation.** Both
raise command magnitude; only one keeps its sign.

**New metric that does separate them.** `yawrev/s` = sign changes of the
commanded yaw rate outside a 2 deg/s deadband. It reproduces the human's
`opposite_steering` field verbatim (1.73 = none, 3.62 = occasional, 3.87 =
frequent). Derived from it, `commit` = mean |yaw| / reversal rate — degrees of
commanded rate per change of mind. `facing` commits nearly twice as far as
either other model (23.1 vs 12.0 / 12.4), which is what "precise and fast" and
"very snappy" mean at the same time and what amplitude cannot express.

vec512 and a03 have near-identical commitment but fail differently: a03 swings
harder (highest |yaw|, worst slow-glide 16.5%, 5 speed-boost rescues vs
facing's 2), vec512 takes longer to settle (slowest race by 27%, highest
takeover at 14.6%). The ability counter is doing its intended job as an
intervention signal on its first real outing.

Flight losses were **zero in all three** — wild_preserve does not punish
altitude loss the way vakthros does, so that metric carries no signal here.

**Consequence for the combo round.** The combos were shown additive in offline
RMSE this morning, but vec512 alone flies *worse* than the human's memory of
the control while scoring better than it offline. Offline additivity therefore
does not license expecting the combination to fly better — vec_embed's live
contribution is instability, and it may dilute the one property that makes
facing good. It specifically invalidates this morning's suggestion that
`facing_vec256` is promising because its amplitude is 0.54: that is the highest
amplitude in the set, and amplitude just ranked backwards. Its flight is now a
test of the prediction that it oscillates, not a bet on it winning.

**Two things this batch confirmed are not machine-measurable**, both closed
rather than queued. Gate progress: no addon API exposes it, the
`C_UIWidgetManager` lead did not pan out, and PROJECT.md V9 had already
recorded this - flagging it as an actionable TODO was an error on my part for
not reading V9 first. The `ring_index` field stays in the strip layout at a
constant 0 only because removing it would change the wire format and
invalidate every recorded episode. Detection state: the live chunked loop
feeds detections straight into the policy feature builder and never constructs
a `Perception`, so there is nothing to record; detection behaviour can only be
recovered by replaying stored frames through a detector. Gate counts and
`no_detection` therefore come from the human `review.txt`, which is what
`docs/RACE_CARD.md` already asks for.

Caveats: n=1 per model, one course, one session; race time is sensitive to
route choice and to when the human intervened; there is no same-course control
flight, so "worse than ctl" is against memory; and wild_preserve is the
memorised course, so absolute numbers are best-case.

Launched `--gate-alpha 0.1` and `0.2` (`policy_r40_a01`, `policy_r40_a02`) as
requested in the a03 review. The monotonic trend both offline (0.0/0.3/0.7 ->
1.665/1.752/1.834) and now live predicts they land between the hard gate and
a03, i.e. worse than the hard gate - but they are ~5 min each and the
prediction is worth falsifying rather than assuming.

---

## 2026-08-25 11:24 — low passthrough: the gate penalty is a step, not a slope

`policy_r40_a01` / `a02` (gate-alpha 0.1 / 0.2), requested in the
`eval_r40_a03_wild_preserve` review. Same recipe and holdout as the knob round.

    alpha   rmse     yaw     pitch   amp_yaw
    0.0    1.665    1.849    1.458    0.44     hard gate
    0.1    1.746    2.006    1.440    0.51
    0.2    1.747    2.020    1.423    0.53
    0.3    1.752      -        -      0.52
    0.7    1.834      -        -      0.57

I predicted these would land between the hard gate and 0.3 on a gradient.
They did not - they land essentially ON 0.3. Hard gate -> 10% passthrough
costs 0.081 rmse; 10% -> 30% costs a further 0.006. **Alpha 0.1 already incurs
93% of alpha 0.3's damage.**

So the knob-round reading of "monotonic degradation" was too weak. The real
shape is a **step at any nonzero alpha**, and that changes the interpretation
of why the hard gate wins. It is not that zero is the optimum of a smooth
trade-off between two useful signals. It is that admitting the pixel branch at
all, while a ring is visible, is nearly as damaging as admitting a lot of it -
which is what you would expect if that branch has memorised route appearance
and is actively pulling steering off the ring on screen. A small weight on a
systematically wrong signal is still a wrong signal, and this is now the
direct answer to the standing "why zero the image if current is fresh?"
question.

`amp_yaw` rises 0.44 -> 0.51 -> 0.53 as rmse worsens. Given the same morning's
finding that amplitude ranks backwards against live quality, that is a
prediction these fly like `a03` did, not a reason to try them. Neither is
recommended for flight time; the question they were built to answer is
answered.

---

## 2026-08-25 11:32 — combo flights: commitment has an optimum, and one run flew the wrong model

Two flights intended to test `facing + vec_embed` live. Full write-up:
`docs/results/2026-08-25_combo_flights.md`.

**Run integrity first.** `eval_r40_facing_vec512_wild_preserve` did not fly the
model its name claims - its manifest records `policy_weights:
policy_r40_vec512.pt` and `use_facing_rate: False`, i.e. plain vec512 at 21-d,
not the 23-d combo. `policy_r40_facing_vec512` is still untested. The vec256
run is genuine (`policy_r40_facing_vec256.pt`, `use_facing_rate: True`).

    run                        model loaded    race_s  tko%  yawrev/s  |yaw|  commit
    eval_r40_facing            facing            68.1   3.4    1.73   39.95   23.1
    evalrr40_facing_vec256     facing_vec256     43.7*  5.2    2.06   64.23   31.1
    eval_r40_facing_vec512     vec512 (MISLABEL) 99.7  11.2    3.77   46.09   12.2
    eval_r40_vec512            vec512            86.8  14.6    3.62   43.43   12.0
    (* did not finish - race time not comparable)

**The accident bought a reproducibility check**, which is worth more than the
flight it cost. vec512 flown twice, four minutes apart:

    commit    12.0 -> 12.2   (+2%)
    yawrev/s  3.62 -> 3.77   (+4%)
    |yaw|    43.43 -> 46.09  (+6%)
    race_s    86.8 -> 99.7   (+15%)
    tko%      14.6 -> 11.2   (-23%)

So `commit` and `yawrev/s` repeat to a few percent on the same model and
course, while race time and takeover share swing 15-23%. **The command-stream
metrics are the ones that survive n=1; race time and takeover are
corroboration only.** That is a direct correction to yesterday's write-up,
where race time and takeover carried most of the argument.

**`commit` has an optimum.** Collecting every flight:

    vec512 x2      12.0, 12.2   oscillates
    a03            12.4         oscillates, "spins off even on clear rings"
    facing         23.1         best - "precise and fast", "very snappy"
    facing_vec256  31.1         overspins - "commits to the full turns too much"

Not monotone-better: too low is oscillation, too high is overshoot.
`facing_vec256`'s mean |yaw| is 64.23 against facing's 39.95 (+61%) while its
reversal rate stays low at 2.06/s - so this is decidedly NOT the oscillation
failure mode. It commits cleanly to turns that are too large and cannot arrest
them. It also carries the highest median speed (63.9) and lowest slow-glide
(5.8%) of any flight and still did not finish, which is a clean warning that
speed-based terrain metrics cannot rank models on their own.

**"Might the image passthrough leak here?" - no.** Both combo checkpoints have
`gate_alpha = 0.0`, `gate_col = 2`. And the mechanism rules itself out
regardless: the symptom is recovery behaviour on *clearly present*
checkpoints, and when a checkpoint is present `fresh = 1`, so the image branch
contributes exactly zero. The overspin on visible rings comes from the VECTOR
branch. Right symptom, wrong branch. The likelier story is that both knobs
push the same direction on turn magnitude - `facing_rate` raises commitment by
design, a wider `vec_embed` raises the detection branch's authority - and
offline they summed to a better RMSE while live they sum to a turn the
controller cannot stop.

**What this does and does not establish.** `facing_vec256` flies worse than
`facing` and worse than the standalone knobs, on every metric and by the
human's read. It does NOT establish that the combination family fails:
`facing_vec512` is untested and `vec256` has never been flown standalone, so
the 256 branch has no live control. `facing_vec512` is the milder fusion width
on amplitude (0.50 vs 0.54) and would be predicted to land between 23.1 and
31.1 on commitment - one falsifiable flight that decides whether `vec_embed`
is abandoned outright or merely capped.

---

## 2026-08-25 11:42 — facing_vec512 flown correctly: recovery quality and recovery triggering are separate faculties

`eval2_r40_facing_vec512_wild_preserve`, weights verified
(`policy_r40_facing_vec512.pt`, `use_facing_rate: True`). Human verdict: "this
might be the best live performance wide model ever."

    run              race_s  tko%  yawrev/s  |yaw|  commit  pitrev/s  slow%  abil
    facing            68.1    3.4    1.73    39.95   23.1     2.04    12.2   1x2
    facing_vec512     96.9    6.5    1.99    69.91   35.1     4.04    18.3   1x9 3x1
    facing_vec256     43.7*   5.2    2.06    64.23   31.1     4.15     5.8   1x1 3x1
    vec512            86.8   14.6    3.62    43.43   12.0     3.55    11.9   1x2 3x1
    a03               75.7    9.8    3.87    47.88   12.4     3.11    16.5   1x5 3x1

**Prediction falsified, informatively.** I predicted fv512 would land between
facing (23.1) and vec256 (31.1) on commitment because it is the milder fusion
width on amplitude. It came in at **35.1, above both** - amplitude predicts
commitment no better than it predicts quality. What held is that reversals
stayed LOW (1.99/s vs facing's 1.73): this is not oscillation, it is the far
end of a single clean commitment axis.

    oscillating <-- 12.0 12.2 12.4 ---- 23.1 ---- 31.1 35.1 --> overcommitted
                    v512  a03           facing         v256 fv512

**The important finding is in the note, not the table.** "Recovery when
completely mistaken is best ever, circles around till cp is found... Has
tendency to start recovery on present checkpoint - bad." Those are two
different faculties, and commitment helps one while hurting the other:

1. **Recovery quality** - what it does once genuinely lost. Best of any
   flight. A sustained sweep that holds direction until the checkpoint
   reappears is exactly what commit 35.1 buys.
2. **Recovery triggering** - deciding *whether* it is lost. The failure:
   entering that sweep with a checkpoint plainly visible.

The model is good at recovering and bad at knowing when to recover. That is a
**decision problem, not a steering problem**, and it is the first time the two
have separated cleanly enough to name. Every metric so far is a global average
over both regimes, which is why `commit 35.1` reads as "worse" while the human
reads the same flight as the best wide model yet. Cost of the false
recoveries: 18.3% slow-glide (worst of any run) and **nine** speed-boost
presses, the most in the set.

**Offline -> live confirmation on pitch.** The note credits recovery with
"addressing the pitch correctly", and `pitrev/s` is 4.04 here against facing's
2.04. The combo round measured `vec_embed` as the only knob that ever moved
pitch (amp_pitch 0.29 -> 0.35). That number is now visible behaviour - the
cleanest offline-to-live confirmation of the session, and further evidence
against the earlier "pitch is un-instrumented, nothing can move it" reading.

**On "here i want frame 0.1 to leak inside": the gate does not act where the
intuition points.** The stated trigger is the hardest *detection* spot. But
the gate is `img * (1 - (1-alpha)*fresh)`: when detection genuinely fails,
`fresh = 0` and the image branch is ALREADY fully on at any alpha. Raising
alpha to 0.1 changes nothing about the no-detection case. `gate_alpha` only
affects frames where a ring IS detected.

The intuition is still worth acting on, but under a sharper hypothesis: that
the detector emits a **false or badly-placed box** at that spot rather than
nothing. Then `fresh = 1`, vision is switched off, and the policy steers on a
bad detection - one mechanism explaining both the finish-checkpoint failure
and "starts recovery on present checkpoint". That revises this morning's
"a01 not recommended": offline RMSE cannot see this, because false-detection
moments are rare in the holdout and alpha 0.1's 0.081 rmse cost is an average.
If the mechanism is real, a01 trades average accuracy for robustness in
exactly the moments that end races.

**Cheaper check first:** replay these frames through the detector and split
`commit` by whether a detection was fresh. If the big turns land on
fresh-detection frames, the false-recovery problem is a detector problem, not
a policy problem. Needs the GPU, so it waits until live testing is done.

---

## 2026-08-25 12:05 — eval round closed: `commit` is largely a memorisation detector

Thirteen scored flights, four courses, full tables in
`docs/results/2026-08-25_eval_round.md`. The organising variable turned out
not to be the model but the **course**, measured as training episodes recorded
on it: wild_preserve 11, sundapple 2, vakthros 0, river_rapids 0.

**One unchanged checkpoint (`policy_r40_facing_vec512`) across five flights:**

    course          train eps  commit  yawrev/s  |yaw|  slow%  losses
    wild_preserve      11       35.1     1.99    69.91   18.3     1
    sundapple           2        9.1     3.30    30.09   31.9     5
    sundapple           2       13.7     2.58    35.39   22.8     7
    vakthros            0        8.5     3.98    33.89   34.5     1
    vakthros            0        7.9     3.39    26.69   25.5     2

Commit collapses 4x on identical weights. Averaged over all thirteen flights
by familiarity tier, every column is monotone:

    tier                          n  commit  yawrev/s  |yaw|  slow%  losses
    heavy  (wild_preserve, 11)    6   21.0    2.84    51.91   13.5    0.3
    thin   (sundapple, 2)         2   11.4    2.94    32.74   27.4    6.0
    unseen (vakthros/rr, 0)       5    6.2    4.17    25.32   25.9    2.6

**So `commit` is a property of the model-course PAIR, not of the model.** The
"optimum near 23" reading from wild_preserve is a within-course statement
only, and commit values must never be compared across courses. This
retroactively limits every ranking claim made earlier today - all of them were
wild_preserve, i.e. the course the model saw eleven times.

**The behavioural signature of unfamiliarity is dithering, not error.** Every
unseen run shows low |yaw|, high reversal rate, high slow-glide: the model
does not confidently do the wrong thing, it fails to commit at all. That is
exactly the human note on vakthros - "understeer in early parts of course (a
lot of takeovers to keep the line)", "slow to react", "indecisive on multiple
detection".

**The wild_preserve ranking does not transfer.** On vakthros (true holdout)
`facing_vec512` scores commit 7.9-8.5 against `r40`'s 5.6 and `r60`'s 4.7 -
better on commitment and reversals, but WORSE on slow-glide (25-35% vs 17.1%)
and taking more flight losses. Real improvement, far smaller than
wild_preserve suggested, and not free.

**Repeatability correction.** The earlier "commit repeats to 2%" was measured
only on wild_preserve. It holds on vakthros (8.5 vs 7.9, -7%) but sundapple
gave 9.1 vs 13.7 (+51%) on one checkpoint. Read it as "stable when behaviour
is stable" - though it still beats race time, which moved +49% on the vakthros
pair while commit moved 7%.

**Ability presses are the cheapest difficulty proxy** and scale cleanly:
2 (facing/wild_preserve) -> 10-11 (facing_vec512/wild_preserve) -> 22
(vakthros) -> 34 (sundapple).

**Two connections to the weight analysis** (`docs/VECTOR_BRANCH.md`, written
the same session): `vec_embed` 64 -> 512 raises the `next` ring's share of
vector-branch decision weight 22.8% -> 29.6%, and both vakthros notes name
multi-ring indecision. And the human's own hypothesis - "unstable behavior in
sections with a lot of big trees (maybe vector tradeoff?)" - has a concrete
mechanism: visual clutter producing a false or badly-placed detection sets
`cur.fresh = 1`, which CLOSES the gate and blanks the image branch, leaving
the policy steering on a bad box with vision off. Same mechanism already
proposed for the finish-checkpoint failure. Testable by replaying those frames
and splitting commit by fresh/not-fresh; needs GPU.

Standing gap: **`facing` - the single best flight of the project - has been
flown only on wild_preserve.** It has no evidence on any unseen course.

---

## 2026-08-25 13:30 — input-ablation + size round: a null result, and the null is the finding

Twelve models, four parallel shells by attack point, baseline `facing`.
Training set grew with the compacted eval flights (35,481 train / 846 holdout,
was 27,797 / 553); vakthros kept out of training. Full tables:
`docs/results/2026-08-25_ablation_round.md`.

**Total spread across all twelve configurations: 0.039 rmse (1.5%).** The knob
round spread 0.169. Deleting the entire eight-column `next` block - 22% of the
vector branch's measured decision weight - costs 0.023.

Suspecting the new holdout had stopped discriminating, I scored all twelve on
the OLD 553-chunk holdout too. **Spread 0.042 - the same compression.** It is
not the holdout. The two holdouts also broadly agree on ordering. The
established noise floor at 553 chunks is ~0.03, so the entire round fits
inside twice it: nothing is individually resolvable.

**The level change WAS the holdout.** 2x2:

                        old holdout   new holdout
    policy_r40_facing      1.618         2.727
    policy_fac_base        1.666         2.668
    repeat_prev            1.527         2.523

Same model +68% on the new holdout, and repeat_prev +65% with it. The new
holdout added two compacted vakthros takeover flights - almost pure human
corrective input during hard recovery. Each model wins on its own
distribution.

**Both user theories came back negative**, along with every other removal:
`no_curfresh` +0.033, `no_next_meta` +0.035, and every ablation >= control.
No input is poisoning the model. The ranking is nearly monotone in HOW MANY
columns were removed, which is the signature of a redundant input set rather
than of any specific harmful column.

**The size block did nothing.** scale -0.003, scale_cur +0.006, tau_only
+0.010; tau_only nominally best on the old holdout at 1.662. All inside noise.
Tau is invariant to visibility bias exactly as designed - there is a test
proving it to 1e-5 - and the policy still does not want it. Sound hypothesis,
declined by measurement.

**Warning sign: amplitude rose across the board.** `policy_r40_facing` is
ampY 0.45 on the old holdout; every model trained with the added eval data is
0.54-0.59 there while scoring slightly WORSE on rmse (1.662-1.704 vs 1.618).
Amplitude has been an anti-predictor of live quality twice this session. The
takeover data teaches large corrective movements, so more of it raising
amplitude is expected - and high amplitude has consistently meant oscillation
live. **These models may fly worse than `policy_r40_facing` despite similar
offline numbers.** Live question, not an offline one.

**What the round establishes.** The vector branch is the whole decision on
85.3% of ticks, yet removing a third of it costs ~1%. Both can only hold if a
few columns carry nearly all the usable signal - most likely `cur.u`/`cur.v`,
the two highest-weighted by a wide margin - and the rest is redundant
refinement. The decisive test is to drop everything except those two and see
whether it also lands near 1.70. If it does, the policy is "steer at the
current ring's screen position", every input beyond two numbers is decoration,
and effort should move off feature engineering onto architecture, horizon or
detector. It would also re-test `facing_rate`, whose top-weight ranking is in
tension with this null result.

**Regression found and fixed mid-round.** `vec_keep` was registered as a
PERSISTENT buffer, so it joined `state_dict` and every hybrid checkpoint saved
before this feature failed to load with `Missing key(s): vec_keep` - including
`policy_r40_facing` and `policy_hybrid_r40`, the two models live control
loads. Caught only because the 2x2 diagnostic came back with empty cells;
my result grep had hidden the traceback. Fixed by making the buffer
non-persistent and having `load_policy` strip a stray `vec_keep` so the twelve
checkpoints saved during the broken window load too. Regression test added -
same failure mode as the earlier norm_mean/norm_std incident, which is now
twice, so the lesson is that any new architecture field needs a
load-an-old-checkpoint test in the same commit.

Mechanics: OMP/MKL/OPENBLAS_NUM_THREADS=3, --num-workers 2, staggered starts
0/45/90/135s, shared mmapped frame cache (built for the ten new episodes
first, 60 GB -> 1.1 GB). Peak 3,584 MiB of 8,192, GPU at 100%, epochs 17s solo
to 49s under four-way contention. All twelve exited 0.

---

## 2026-08-25 14:15 — the uv-only test: facing_rate is worth more than the other nineteen columns combined

Follow-up to the null ablation round. Two runs: everything zeroed except
`cur.u`/`cur.v`, and the same plus `facing_rate`/`facing_present`. Both scored
on both holdouts.

    holdout        uv_only   uv_facing   fac_base (all 23 columns)
    new (846)       2.862      2.742        2.668
    old (553)       1.799      1.718        1.666

**The inputs are not decoration.** Dropping to two columns costs +0.194 on the
new holdout - five times the entire 0.039 spread of the twelve-model round,
and far outside the ~0.03 noise floor. So the round's null was never "inputs
do not matter".

**And the decomposition is the real finding:**

    new holdout:  u,v -> +facing_rate (2 cols)  = -0.120
                        +the other 19 cols      = -0.074
    old holdout:  u,v -> +facing_rate (2 cols)  = -0.081
                        +the other 19 cols      = -0.052

Two columns of measured yaw rate deliver ~61% of everything the full vector
contributes, and outweigh the entire detection-metadata and telemetry block
by a factor of 1.6 - reproduced independently on both holdouts.

**This resolves the tension flagged after the weight analysis.** `facing_rate`
was measured as the single highest-weighted input column (3.233 against
`cur.u`'s 2.671), which sat awkwardly beside a round in which no ablation
mattered. Both are true because **the ablation round never removed
`facing_rate`** - every one of the twelve models carried `--facing-rate`. The
round tested the detection columns, found them mutually redundant, and I
generalised that to "the inputs" when the one column that matters was held
fixed throughout. That was my error in framing the round, not a property of
the model.

Corrected reading of the whole input programme:

- `cur.u`, `cur.v` - the irreducible core.
- `facing_rate` - the single most valuable addition ever made to this feature
  set, worth more than everything else together. Proprioception, not
  perception: it is the only input that tells the policy whether the character
  actually turned.
- the other 19 columns - collectively worth 0.074/0.052, individually
  redundant to within 0.036. Not useless, but there is no single one worth
  targeting, and feature engineering on WHICH detection columns to include is
  a dead end.

**Missing cell:** dropping `facing_rate` alone from the full 23-column model.
That confirms the result from the other direction and is one ~7 minute run.
Not launched - the user is flying baselines and a background job already
degraded one flight today (p95 tick interval 82.7 ms against a normal 26.5 ms).

The eight-flight plan in `docs/results/FLIGHT_CHEATSHEET.md` is unaffected:
Q1 (does the added eval data help) and Q2 (is the `next` ring hurting) are
both still open and neither is answered by this.

---

## 2026-08-25 15:00 — ev2 flight round: both candidates rejected, and the ranking metrics failed

Eight flights, four courses, two questions, every manifest verified. Full
tables: `docs/results/2026-08-25_ev2_flights.md`.

**Q1 - the added eval data HURT.** Same session, same course,
`policy_fac_base` (trained with the ten compacted eval flights) vs
`policy_r40_facing` (without), on wild_preserve, which received six of them:

    model      race_s  tko%  yawrev  |yaw|  commit  slow%  loss  abil
    facing       67.0   8.5   2.28  34.87   15.3    6.3   1/0    3
    fac_base     86.8  21.1   2.17  36.00   16.6   18.0   4/0   18

Takeover 2.5x, losses 4x, abilities 6x, race +30%, slow-glide 3x. Human:
"ignores terrain almost completely, bolted in walls". Action: lower
`--add-weight`, or drop the eval takeover data - at weight 4 it is actively
harmful where it was added most.

**The metric failure matters more than the result.** `commit` and `yawrev`,
the two metrics this session settled on for ranking, MISSED IT ENTIRELY -
they rate the models equivalent and nominally favour `fac_base`. Because
**they are direction-blind**: they measure how hard and how consistently the
model steers, never whether it steers at the right thing. `fac_base` commits
just as hard, just as consistently, into walls. This is the amplitude failure
one level up - amplitude was magnitude alone, `commit` added sign-consistency,
neither sees correctness. Revised: rank on takeover/abilities/losses/slow-glide
(noisy at +-20%, but a 2.5x move is signal), use commit/yawrev to explain why.
Also measured: **`commit` does not repeat across sessions** - same model, same
course, 23.1/3.4% one session and 15.3/8.5% another. Only same-session pairs
are valid.

**Q2 - `no_next` is course-dependent, and the mechanism explains it.**

    course     eps  metrics                human
    sundapple   4   clearly better         "much better line"        agree
    river       0   mixed                  "hard to test"            ~
    vakthros    0   every metric better    "generally worse"         DISAGREE

The vakthros disagreement is the sharpest of the project. The user's own
observation resolves it: "opposite steering occurs sometimes where actually on
screen only next ring presents... might commit to next for short time, then
redirects to current."

**Dropping the `next` block does not remove next-ring information - it
reroutes it through the IMAGE branch.** With only a next ring on screen,
`cur.fresh = 0`, which OPENS the gate, so pixels drive. The model still reacts
to the next ring, through the memorising branch instead of the detection
vector. That predicts the snap-back behaviour exactly, and predicts the course
split: the image branch only helps where it has memorised the course
(sundapple 4 eps helps; vakthros/river 0 eps does not). **So `no_next` is not
a generalisable improvement and is rejected** - it trades detection-based
next-ring handling for memorisation-based handling.

**The familiarity cliff.** `policy_r40_facing` commit by course:
wild 23.1/15.3 (17 eps), sundapple 8.9 (4), vakthros 6.7 (0), river 8.0 (0).
**Four training episodes is indistinguishable from zero.** Whatever produces
course competence happens between 4 and 17 demonstrations - a cliff, not a
gradient - and it is corroborated by takeover (8.5% on wild against 17-31%
everywhere else). This is the strongest generalisation statement the project
has.

Net: `policy_r40_facing` survives as baseline, having won Q1 outright and
never been beaten on an unseen course. Both challengers rejected. Next:
retrain facing at `--add-weight` 1 and 2; leave the multi-ring problem to the
detector or the coherence pass, since the input side reroutes rather than
removes.

---

## 2026-08-25 16:30 — spatial failure map: the failures are the COURSE, not the model

New metric, `scripts/takeover_map.py`. Takeover ONSETS carry world
coordinates, so clustering them across flights separates "spot that defeats
every model" from "spot only this model fails at". Full write-up:
`docs/results/2026-08-25_takeover_map.md`.

**The radius had to be made adaptive, and nearly produced a wrong result.** A
fixed 100 yd radius gave 8 sensible clusters on vakthros (152 onsets over
1590x1155 yd) but collapsed **186 of 189 onsets into ONE cluster** on
wild_preserve (189 onsets over 1099x705 yd) - single-link chaining on a denser
course. Now `sqrt(extent_area / n_onsets)`, the mean inter-point spacing,
which reproduces the hand-tuned radius on both (110 / 64 yd). Any cross-course
conclusion at a fixed radius is unsafe.

**Headline: `own%` is ~0% almost everywhere.** On every course with 3+
flights, the share of a model's takeovers at spots no other model needed help
with is essentially zero - vakthros 0% for 7 of 8 models, wild 0% for 8 of 11,
river 0-6%, sundapple 0% for 4 of 5. On vakthros the top four clusters are hit
by 7-8 of the 8 models and absorb 125 of 152 onsets; on sundapple two clusters
absorb 75 of 91. **The same places defeat every generation from
`policy_hybrid_dag_mix` through `policy_fac_gateany`** - so most of what we
have been chasing with training changes is not reachable by training changes.

**`spots/flight` is the discriminator that survives.** `own%` is confounded by
flight count (frostland showed 29-30% own with 2 flights against vakthros's 0%
with 12); spots/flight is not.

    course        eps   facing   gateany
    wild_preserve  17     2.0    not flown
    sundapple       4     5.0      3.0
    frostland       -     4.0      4.0
    vakthros        0     5.5      4.0

`gateany`'s 4.0 on vakthros is the LOWEST of all eight models flown there
across twelve flights (facing 5.5, facing_vec512 5.0, r40 5.0, r60 6.0,
facbase 6.0, no_next 6.0, dag_mix 8.0).

**Failure concentration, with an ambiguity I am not resolving.** `gateany`
needs MORE takeovers in FEWER places (onsets/spots: vakthros 3.8 vs facing's
2.1, sundapple 5.7 vs 3.2, frostland 3.5 vs 2.5). Either the failures are
systematic and localised, hence addressable - or it simply needs more rescuing
and gets stuck repeatedly at the same place. The human verdicts favour the
first and are independent of these numbers, but the intervention count did go
up and that stays in the record.

**First concrete data-collection instruction the project has produced.** The
tool prints coordinates. vakthros: (-1992,-2712) 44 onsets/7 models,
(-1981,-3203) 38/8, (-3108,-3516) 26/8, (-2762,-2650) 17/7. sundapple:
(1861,80) 52/5, (1922,562) 23/5. DAgger collected standing at those points is
worth more than general flying, because that is where the shared failure mass
is.

Limits: onsets not frames (a 20 s rescue counts once, same as a tap); `own%`
not comparable across courses with different flight counts; single flights for
most model/course cells; and the clustering has no altitude or heading, so two
failures at the same x/y on different lines merge (no altitude field exists,
PROJECT.md V9).

---

## 2026-08-25 20:35 — shared patch grid, and consensus fusion (works, but rmse cannot see it)

Two detector-side changes, both from the user's direction that YOLO and DINO
should run in parallel with classes assigned by combination rather than by
fallback.

**1. Shared patch grid - pure throughput, no behaviour change.**
`TrainedHeadDetector.detect()` ran the DINOv2 forward ONCE PER HEAD on an
identical image; the trunk was already shared in memory (`shared_backbone`),
only the forward was duplicated. New `detect_shared()` extracts the grid once
and evaluates every head's MLP on it.

    two heads, separate grids   12.01 ms
    two heads, SHARED grid       5.83 ms    -47%, 0 mismatches over 60 frames

Wired into `cache_detections.py`. This is what makes always-on parallel
detection affordable: yolo + both heads goes 18.3 ms (55 Hz) -> 12.1 ms
(83 Hz), i.e. +4.4 ms over today's fallback path instead of +10.6 ms.

NOTE ON A BAD MEASUREMENT: my first benchmark reported YOLO at 56.8 ms/frame,
making "all three" look FASTER than YOLO alone. That was GPU clock ramp from
idle - YOLO ran first and paid it. With a global warmup YOLO is 6.3 ms. Any
GPU benchmark here needs the whole set warmed before the first timing, not
per-case warmup.

**2. Consensus fusion.** `fuse_detection` was YOLO-first-else-head. Two
measured reasons that is wrong: the head's confidence is capped at 0.599 by
construction (`sigmoid(10*(score-0.96))`, score in [0.96,1]) against YOLO's
median 0.895 - so the head loses every confidence comparison, which also
explains why `coherence_select="conf"` measured WORSE than off - and the head
is not a last resort: over run21-25 both fire on 56% of class-slots and the
head is the ONLY source on 25% (41% for `next`).

`fuse_consensus` treats them as two observers: agree (within `agree_uv=0.08`)
-> conf 1.0; class-correction when the YOLO box sits nearer the OTHER class's
head -> use this class's head; conflict -> keep YOLO, conf 0.3; single source
-> 0.7/0.6. Adds a per-stream `agree` flag, dim 23 -> 25. `agree_uv` from
measurement: same-class detections agree 79.6% at 0.08 while cross-class land
within it only 17.4%.

Source distribution: `current` agree 70.5% / head 8.8% / head_corrected 2.9% /
conflict 7.5%; `next` head 41.2% / agree 18.7% / head_corrected 6.8%. Target
moves vs fallback on 2.9% of `current` and 6.8% of `next` slots.

**Offline says nothing:**

    policy_fac_base (control)      2.668
    policy_fac_gateany             2.621   -0.047   still the only change clearing noise
    policy_fac_gateany_consensus   2.627   -0.041
    policy_fac_consensus           2.683   +0.015

**Ground truth says it works.** Measured against the 1181 labelled frames
(`ring_bboxes.json`), restricted to the 405 BOTH-RING frames where a wrong
pick is even possible:

    method       n   wrong current   on true current
    fallback    405    24   5.9%      363  89.6%
    consensus   405    16   4.0%      365  90.1%

**33% fewer wrong-ring picks**, with detection rate unchanged. So consensus
does precisely what it was designed to do, and rmse cannot resolve it: 1.9pp
on the 41% of frames that are both-ring is ~0.8pp overall, far under the
~0.03 noise floor. This is a case where the offline metric is blind by
construction rather than the change being ineffective - the same shape as
`no_next`, which scored 7th of 12 offline and then clearly won live.

**Caveat on the extrapolation.** Those labelled frames are the DETECTORS' own
training data (run1-25), so 5.9% wrong is optimistic. The coherence write-up
measured 22% wrong-current on its 132-frame holdout after coherence. If the
relative 33% reduction holds on unseen courses it would be worth ~7 points
there rather than ~2 - but that is an extrapolation, not a measurement, and
there is no labelled unseen data to check it against.

Verdict: `gate-any` remains the one change with an offline effect above noise.
Consensus is a small real improvement in ring selection that our offline
metric cannot confirm and that a single flight probably cannot either, given
takeover varied 1.7x on the same model/course/session.

---

## 2026-08-25 22:00 — perception_v2: a rebuilt detection stack (MAJOR)

The single largest architectural change since the policy was introduced.
Contract: `docs/PERCEPTION_V2.md`. This entry records why it exists, what it
found, and what it measures.

### Why a rewrite rather than another fix

**The selection algorithm did not live in `perception/`.** It lived in
`policy/features.py` - `candidate_boxes`, `enforce`, `dedupe_boxes`,
`fuse_detection`, `fuse_consensus`, `head_slot` - roughly 150 lines of
perception logic inside the feature builder, operating on cache-row dicts
rather than detector output. Three consequences we had been paying:

1. Live and offline reached the decision by DIFFERENT CODE. `policy/live.py`
   built detectors and called them; `features.py` re-derived the same
   decision from a cache row. Nothing guaranteed agreement.
2. The decision was never recorded (`perception=None` at `live.py:334`), so
   no flight could be re-examined at the perception level and every "why did
   it steer there" was answered by inference.
3. No single owner: `perception/fallback.py` implemented a YOLO-else-head
   precedence and `features.py` implemented the same precedence again.

### Four stages, four types, four inspection points

    Frame -> Observation -> Decision -> Detection

`Observation` is raw detector output: every box, plus the FULL patch score
grid per head. `Decision` carries every candidate considered, its score and
the rule that chose the winner. `Detection` is the only type `policy/` may
import. Stage 2->3 is a **pure function** - no model, no I/O, no device - so
any rule or threshold is re-runnable over recorded observations forever.

### What the raw capture found

**NMS was suppressing 85% of YOLO's output at the same confidence floor.**
At conf 0.10, iou 0.70 (v1's cache) the detector yielded 1.3 boxes/frame; at
conf 0.10, iou 1.00 it yields 8.8. Latency identical (11.4 vs 11.5 ms in a
tight loop) - the suppression bought nothing and cost the near/far ring pair
that the two-class split exists to provide.

**The v1 cache stored a MIX of stages** - YOLO boxes raw alongside the head's
already-localised `[u,v,conf,scale]` - so a cached row could only ever be
re-thresholded UPWARD. That is what made the low end of the DINO sweep
unreachable and forced a GPU recompute. v2 stores stage 2 for both detectors;
576 float32 per head per frame is ~2.3 KB, and 1158 labelled frames is 7.9 MB.

**`detect_shared`**: `TrainedHeadDetector.detect()` ran the DINOv2 forward
once PER HEAD on an identical image. One extraction for all heads:
**12.01 ms -> 5.83 ms, bit-identical over 60 frames**. Wired into caching.

### The finding that justified the rewrite

**The v1 algorithm silently depended on NMS.** Coherence rule 4 relabels every
losing `current` box as `next`. With NMS on that relabelled ~0.3 boxes/frame;
with NMS off it relabels **10.7 boxes/frame**, and the `next` stream then picks
from a pile of duplicates sitting on the CURRENT ring - 75.3% wrong-ring
against 13.1% on v1-equivalent input. A documented, measured rule whose
correctness rested on an unstated property of its input. That is the class of
coupling the rewrite exists to remove.

### The frozen failure metric

`perception_v2/metric.py`, scored on three DISJOINT frame sets, because
pooling them is what hid detector precision until today: 405 both-ring
(can it pick the right ring), 600 one-ring (does it invent the other), 153
empty (does it fire at all).

**No magic numbers in the metric.** "On the ring" means the point falls inside
the labelled bbox - the label carries the extent, so no distance tolerance had
to be invented. A tolerance constant there would silently set how good every
future rule looks.

### Detector complementarity, measured

    on `current`   DINO wrong-ring 0.5%   YOLO wrong-ring 8.4%
    on invention   YOLO 19-22%            DINO 60-67%
    P(dino|yolo)   94.3% current, 85.8% next
    P(yolo|dino)   83.8% current, 48.0% next

DINO is the ONLY source on 41% of `next` slots - it was never a fallback. And
at MATCHED operating points the two are on the same frontier; the earlier
"DINO lies 3x more" compared DINO at 0.96 against YOLO at 0.25.

### select.py

No pre-filtering: no de-dupe, no coherence pre-pass, no confidence gate before
scoring. A detector's class label is EVIDENCE, not a gate - every box is
scored as a candidate for both classes.

    score(box, cls) = evidence(cls) - evidence(other) + label_bonus

The difference form needs no weight to trade the two terms, and its sign
already answers "is this box more this-class than other-class".

**The admission rule was derived, not invented.** `score > 0` admitted almost
everything (91.5% of empty frames got a `current`). `scripts/perception/
derive.py` ranks every available statistic by AUC first: `score` - what the
rule was admitting on - is the WEAKEST at 0.752/0.805; absolute `mass` is best
at 0.848/0.792. No statistic exceeds 0.85, so no threshold separates cleanly
and every operating point is a trade.

### Where it stands against v1, like-for-like

Each rule on the input it was designed for, same metric, same 1158 frames:

    metric              v1 (NMS on)   v2 (p=0.98, floor 0.20/0.40)
    current  hit           89.1%            81.2%
             wrong ring     3.7%             0.2%
             miss           3.0%            18.3%
    next     hit           76.3%            61.7%
             wrong ring    13.1%             4.2%
             miss           4.0%            33.8%
    invents  current       66.7%            11.1%
             next          66.2%             6.4%
    empty    current       50.3%            19.0%
             next          54.2%             3.3%

**Everything that got worse is `miss`, and `hit` fell by exactly what `miss`
gained.** v2 is not picking worse rings - it declines to answer where v1
answered. It is 2-16x better at not lying and worse at answering. Which is
preferable is a FLIGHT question: a miss leaves `cur.fresh = 0`, which opens
the image gate, and that is the mechanism that made `no_next` fail on unseen
courses.

### Parameter coupling worth remembering

`patch_min_score` and `min_mass` are two thresholds on the SAME quantity.
Defaulting `p` to 0.98 without re-deriving the floors collapsed `current` hit
from 86.9% to 45.2%, because mass is then averaged over ~8 contributing cells
instead of 576. Re-derived, the floors moved 0.84/0.44 -> ~0.20/0.40.

### Performance

    observe + select   528 ms   (first frame, model warm-up)
                        21 ms   (steady state: yolo 11.6, dino 8.9)
    re-select only     0.1-0.9 ms

Re-select is the architecture paying off: stage 2 raw + stage 2->3 pure means
a decision knob re-weighs evidence that never has to be recomputed.

### A measurement error worth recording

I reported YOLO at 56.8 ms/frame, which made "all three detectors" look FASTER
than YOLO alone. That was GPU clock ramp - YOLO ran first and paid it. Real
figure 6.3 ms. **Any GPU benchmark here needs the whole set warmed before the
first timing, not per-case warmup.** A second attribution error followed: v2's
observer appeared to cost 36.7 ms in YOLO until it turned out to be per-box
GPU->CPU syncs (`res.boxes.xyxy[i]` indexes a device tensor). One transfer
then iterate: 36.7 -> 8.9 ms. Invisible at v1's 1.3 boxes/frame, 28 ms at 37.

### UI work supporting it (label_view)

`DecisionPipeline` renders the decision itself - every candidate for both
classes as boxes, winner in its class colour and rejected candidates dimmed,
plus a ring at the chosen box's radius. Per-class toggles for boxes / rings /
patches, per-class colour pickers, and two decision knobs (`y` yolo_min_conf,
`p` patch_min_score) that re-run selection at ~1 ms.

Three viewer bugs found while wiring it: `get_config()` had a SECOND kind
dispatch that raised on `v2` after the dropdown accepted it; the showcase
gate's rejection branch referenced an undefined `source` and raised NameError
instead of its message (pre-existing, unreachable until a fourth kind
existed); and the patch overlay was thresholded by `display_min_conf` rather
than `patch_min_score`, so the picture drawn to explain a decision was drawn
at a different cutoff from the one the rule used.

UI work stops here.

---

## 2026-08-26 00:53 — the full observation cache, and the admission floor is exonerated

Stage 2 re-cached over **every** episode, not just the 1158 labelled frames:
86 episodes, **181,613 frames, 51:54 wall, ~17 ms/frame, 1.2 GB**, NMS off
(`iou=1.0`), conf 0.10, full 18x32 grid per class. Exit 0, nothing skipped.

Then stage 2->4 in batch (`scripts/perception/emit.py`): `select()` + `emit()`
are pure functions over recorded evidence, so all 181,613 frames re-derive in
**130.8 s (0.72 ms/frame, 51 MB)** with no GPU. That is the payoff for storing
raw — any future rule is a two-minute re-derivation, not an hour of
re-observing.

**The variant directory name is derived from the parameters, not chosen**
(`emit.py::variant_name`), e.g.
`density_lb050_p098_pk050_cur020_nex040`. Same params -> same directory; any
param that changes the output -> a different one, asserted against collisions.
"Which detections was this policy trained on" is answerable from the path
alone — the same reasoning that gave `data/{labels,models}/<stage>/` its
layout after that question became unanswerable once already. `meta.json` at
the variant root carries the full `SelectParams` plus the YOLO/head md5s
copied from the observation set, and warns if the episodes were observed under
more than one configuration.

### A silent-corruption bug caught before it landed

`Observation.seq` is the CAPTURE COUNTER, not the frame index — run21's frame
25 is seq 33103. `scripts/perception/score.py::load_labelled` zipped the
sorted label list against observations **in file order**, which is correct
only while the cache holds exactly the labelled frames. On the full-episode
cache now being written it would have paired label 0 with frame 0 and
misaligned every label in the set, while still printing a healthy-looking
405 both-ring / 600 one-ring / 153 empty split. The frozen metric would have
been silently scoring the wrong frames.

Fixed to join on `seq` via the episode's own `ticks.jsonl`, and to DROP labels
the cache cannot serve rather than sliding them onto a neighbouring row. The
old labelled-frames-only cache was kept as `hybrid_labelled_only/` and used as
the regression gate: the key-join reproduces the positional join exactly where
the positional one was valid. Two tests pin it.

### Detection rates, and where v2 goes blind

    floor                    clean demos   dagger   policy flights    ALL
    current-ring detection rate
      mid  (0.20/0.40)          66.1%      57.3%       46.5%         56.7%
      lo   (0.05/0.17)          71.3%      63.1%       53.8%         62.9%
      none (0/0)                86.2%      80.3%       69.7%         78.4%
    gate-any OPEN (neither ring — pixels drive)
      mid                       28.3%      35.9%       47.2%         37.3%
      lo                        22.8%      29.1%       39.0%         30.5%
      none                       5.6%       9.5%       15.1%         10.1%

**v2 hands 43.3% of all frames to the image branch** under a current-only
gate, against v1's 7.4%. Per episode the gate-any open rate ranges 13% to
**85%**: the clean demonstrations detect well, and the eval flights — the
policy's own recoveries, the data most worth training on — are where v2 goes
blind.

### The floor is NOT mis-set for the eval distribution

The obvious hypothesis was that the admission floors, derived on labels drawn
entirely from clean `run1`-`run25` flights, simply do not transfer. **They do.**
Relative recovery when the floor is removed entirely:

    clean demos     28.3% -> 5.6%   blind, relative -80.3%
    dagger          35.9% -> 9.5%                  -73.7%
    policy flights  47.2% -> 15.1%                 -68.0%

If the floor were distribution-specific, policy flights would recover
disproportionately MORE. They recover slightly less, and the ~20pp clean->
policy gap is constant at every setting. **The evidence is genuinely weaker on
policy flights** — odd angles, rings behind terrain — and no threshold makes
that go away. That matches the user's own live note that passthrough helps at
"odd angles and rings invisible".

Scored against the frozen metric, `lo` is **strictly dominated**: identical
hit rates to `mid` (81.2% current, 61.7% next) with more empty-frame firing
(29.4% vs 19.0%). Discarded. The real choice is mid vs none:

    floor   gate-any open   fires on empty (cur/nxt)   wrong-ring (cur/nxt)
    mid         37.3%            19.0% / 3.3%             0.2% / 4.2%
    none        10.1%           42.5% / 47.1%             2.0% / 6.2%

**The gate sharpens this trade beyond what the metric shows.** A false
positive does not only feed a wrong position, it also CLOSES the image gate —
the policy steers at a phantom with pixels off. A miss does the reverse. Both
failure modes are amplified by the gate, in opposite directions, and the
frozen metric scores neither.

### Blind time is not blind events

    gate-any blind streaks     1-3f  4-10f  11-30f  >30f  median  max   % of blind TIME in >30f
      clean demos               63%   22%    12%     2%     2f   236f        20%
      policy flights            56%   21%    15%     7%     3f   192f        43%

Most blind EVENTS are 1-3 frame flickers. Most blind TIME is not: on policy
flights 7% of gaps run past 30 frames and hold **43% of all blind frames**, up
to **4 seconds** of continuous blackout. Gate flip rate confirms the shape —
clean 5.0/s, policy flights 2.0/s, i.e. fewer and longer outages, not more
chatter.

This splits the problem. The flickers are already absorbed by history stacking
and chunked actions. **The 4-second blackouts are the failure**, and they are
what the sliding gate and the labelling round below are both aimed at.

---
## 2026-08-26 01:30 — features_v2: the vector becomes data, and the gate learns to slide

v1's `features.py` built the vector **and made the perception decision** —
coherence, de-duplication, class arbitration and YOLO-else-head fusion all ran
inside `_detection_block`, so "what did the policy see" could only be
recovered by re-running the policy. perception_v2 moved all of that into
`select.py`. `src/mountnav/policy/features_v2.py` is what is left over:

    a decided detection + telemetry  ->  a flat float32 row

**No processing.** No fallback, no fusion, no de-duplication, no coherence, no
confidence comparison, no zero-order hold, no age, no clipping, no unit
scaling (v1's `glide_speed / 100.0` is deleted — z-scoring already does that).
Each of those is either a decision, which belongs upstream where it is
recorded, or a magic number, which belongs in a `Provenance` entry.

### The vector is a list of strings

A column is the PATH to the number it reads: `cur.uv.0` is
`classes[cls="current"].uv[0]`; `telem.glide_speed`; `nxt.present`. So adding,
removing or reordering inputs is editing a list — on a command line or in a
checkpoint's meta — and never editing the module. A new field in
`detections.jsonl` is readable the moment it is written, with no code change,
and there is a test asserting exactly that.

That is what v1 lacked: every input experiment there cost a `FeatureConfig`
flag, a `_detection_block_dim` branch, a `column_names` branch and a
`_continuous_mask` branch — four places that had to agree. `FeatureSpec`
round-trips through JSON, so a checkpoint records its input vector literally
rather than as a config that has to be replayed to be understood.

Rows are plain dicts straight from `json.loads` — no `Detection` import, no
schema version to keep in step. Telemetry reads identically as a dataclass or
a dict.

**Missing is 0.0, and `present` is how you tell.** Note what that means
downstream: `cur.uv.*` is z-scored, so a missing ring does not arrive as zero
— on `dag_archive_ambit` it arrives as `+0.139, +0.086`, i.e. "ring slightly
right of and below screen centre", against a ±1.29 spread of real positions.
The flag is exempt from normalization and is the only thing separating that
from a genuinely centred ring, so the network must learn a MULTIPLICATIVE
rule. `FeatureSpec.validate()` refuses to let a spec carry `uv` without its
flag. If the small vectors underperform, masking the position (`uv * present`)
is the first thing to try, not re-adding the hold.

### Arithmetic is opt-in and visible

Only `@`-prefixed columns compute anything, and **each owns its own state
object** — v1's single shared `_StreamState` per stream is what let a `next`
sighting touch the `current` ring's age. A test asserts no two derived columns
share an instance.

`@facing_rate` — measured yaw rate, deg/s, shortest signed arc, recomputed
only on a CHANGED reading. Telemetry runs ~20Hz against 40-53Hz capture:
measured on real episodes, only **46.4% / 53.8%** of ticks carry a new value,
so differencing every tick would inject "the character did not turn" into the
single most influential column on half of all frames. No clipping, and raw
deg/s rather than v1's `/180` — the divisor was a magic number doing nothing.

**Bug, caught by the first smoke test:** `dt = t - (self._last_t or t)`.
`_last_t` is legitimately `0.0` on the tick after an episode whose clock
starts at zero — every replay and every test — so `or` treated it as unset,
collapsed `dt` to 0, and reported "did not turn" for the whole run. `is None`,
plus a regression test.

`@facing_fresh` — replaced an earlier `@facing_present` that meant "telemetry
has ever produced a facing" and **measured constant 1.0 over a whole
episode**: a dead input of exactly the kind `is_flying` and `telem_ok` turned
out to be in v1. Its docstring claimed it separated held from measured; the
code did not. Now it marks the tick that carried a NEW reading (46-54%). The
cost of finding that out was one measurement, and it is the argument for
measuring every flag before shipping it.

`@facing_delta:<seconds>` — net signed heading change over a window. **Signed
sum, never absolute** (user): right 70 then left 80 is a net 10 left, not a
150-degree event, and correcting back is what the recovery frames this policy
fails on look like. Measured, the fraction of frames where signed and absolute
differ materially: 5% at 0.10s, 12-14% at 0.20s, 25-30% at 0.50s, 31-38% at
1.00s. And it is a sum of per-step arcs, not endpoint-minus-start: a
370-degree spin has an endpoint difference of +10 and a path sum of +370.

The window lives in the column NAME so it is swept from a spec. Correlation
with `@facing_rate` is 0.50/0.58/0.55/0.40 at 0.10/0.35/0.50/1.00s — never
redundant, which killed the prediction that a short window would just restate
the rate (telemetry is discrete at 20Hz, so a 0.10s window catches ~2 updates
and is dominated by sampling phase). 0.50 chosen: both "says more than the
rate does" and "does more cancellation work" rise monotonically with window
length, so there is no interior optimum and where to stop is a JUDGEMENT,
flagged as such in the source rather than dressed as derived.

### The passage block: age + size is a ring-transition detector

User's intuition: "if last current ring was 1 ms ago, and size was massive ->
means we passed it". This is NOT v1's `age`, which was a coasting mechanism
(hold the last position, age it). It holds no position. Age alone cannot say
"we flew through it" and size alone cannot either; together they separate
**flew through** from **lost track**, which is the timing signal `tau` was
built for and failed to deliver — and it needs one detection and a clock
rather than two clean consecutive size readings.

Measured before spending a training run on it, on loss events (present ->
absent), split at the median last-size:

    after a current ring is lost      next ring is SMALLER   median size ratio
      it was BIG when it vanished        58% / 56%              0.96 / 0.92
      it was SMALL when it vanished      15% / 26%              1.07 / 1.08

Reproduced on two episodes. A big ring vanishing is followed by a smaller one
— a farther gate becoming current. A small one vanishing is followed by
same-or-bigger — the same ring re-acquired. 2-4x separation on the binary,
though the median ratio moves only ~11%, and "next detection is smaller" is
itself a proxy for passage rather than ground truth.

`@cur.seen` is not decoration: `@cur.age` reads 0.0 both when the ring is
present and before the first detection of a race, and the flag is what
separates the start line from perfect tracking.

**`@cur.log_age` instead of a cap.** Raw age has a heavy tail — p50 0.00s, p90
0.54-2.65s, but p99 5.2-9.8s and max 13.7s — which hands the column's z-scored
scale to rare long absences and crushes the near-zero range the passage
signal lives in. `log1p` fixes it with NO parameter, unlike v1's unmeasured
2.0s clamp, and unlike a clamp it does not make every absence past the cap
identical (0.05s -> 0.049, 5s -> 1.79, 13.7s -> 2.69, monotone throughout).

### The sliding gate, and it needs no model code

`HybridPolicy.forward` computes `img * (1 - (1 - alpha) * present)` where
`present` is `max()` over the columns `gate_cols` names. **Nothing in that
expression requires `present` to be 0 or 1.** So `@<cls>.recency:<tau>` =
`exp(-age/tau)` turns the hard switch into a ramp with no change to the model
at all — the user's suggestion, and it was already available.

One prerequisite: the column is marked never-z-scored, because the gate reads
it raw and needs [0, 1]. The same reason the `fresh` flags carry norm (0, 1)
by construction.

Measured over all 86 episodes at `alpha=0.1`:

    policy flights      mean mult  pixels FREE(>0.9)  pixels OFF(<0.2)  big jumps/s  median step
      hard (binary)        0.56        51.3%              48.7%            5.05         0.900
      sliding tau=0.15     0.43        23.5%              49.5%            1.11         0.050
      sliding tau=0.30     0.37        14.5%              54.2%            0.79         0.038
      sliding tau=0.60     0.31         8.7%              59.2%            0.54         0.024

**The hard gate makes a 0.9-magnitude swing five times a second** — every
transition is a full swing; that is the discontinuity, quantified. And it
hands pixels FULL control on 51.3% of policy-flight frames where sliding at
tau=0.30 does so on 14.5%, while the fully-gated frames barely move (48.7% ->
54.2%). It is not "less pixels everywhere": it converts flicker-driven full
openings into partial ones and reserves full pixel control for genuine
sustained blackouts.

tau=0.30 is justified by the gap histogram above, not picked: at ~45Hz a
3-frame flicker (56-63% of all gaps) reaches recency 0.80 -> multiplier 0.28,
barely open; a 30-frame blackout reaches 0.11 -> 0.90, essentially free. It
separates the two populations the measurement already showed are distinct.
This also reframes `gate_alpha`: it stops being "how much image leaks" and
becomes the FLOOR, with recency setting the ramp.

### Specs

    MINIMAL       11   two ring positions + flags, 3 telemetry, rate + delta
    WITH_PASSAGE  14   + @cur.log_age, @cur.last_size, @cur.seen
    LIKE_V1       15   + confidence and extent per class (a matched control:
                       same SHAPE as v1's 23-d vector, explicitly not the same
                       numbers — `confidence` under v2 is the decision's own
                       margin, not a detector's)

Three constants that would normally hide in a feature builder are gone or
addressable: the age cap became `log1p` (no constant), the facing window is in
a column name, the `/100` speed scaling is deleted.

---
## 2026-08-26 02:05 — the 2x2x3 round: the sliding gate is the result

`scripts/train_policy_v2.py` + `src/mountnav/policy/training_v2.py`. A separate
script from `train_policy.py` on purpose: that one carries ~20 `FeatureConfig`
flags because in v1 the vector was defined by which perception behaviours were
switched on (`--consensus`, `--dedupe-ios`, `--coherence-select`). None of
those exist now, so the surface collapses to three ideas — `--spec/--columns`
(what the vector is), `--gate/--gate-alpha` (how pixels are gated),
`--detections` (which decision set). Episode selection, chunk extraction,
DAgger weighting and holdout scoring are IMPORTED from `train_policy.py`, not
copied — notably `collect_samples`, whose `require_source="human"` units guard
silently trains on nonsense if lost.

**Gate columns are resolved BY NAME.** v1 computed `gate_col = stream_offset +
2` — "the third column of a stream block is `fresh`" — which only held because
every v1 vector had the same block layout. Against a free-form column list
that arithmetic is meaningless, and a stale offset would gate the image branch
on, say, a ring's v-coordinate: no error, no wrong shape, no symptom until a
flight. Two hard guards, both verified firing: the column must exist in the
spec, and it must be exempt from z-scoring. Plus a post-normalization
assertion on the built matrix, so it checks rather than trusts.

Data pinned to the previous generation's exact 39 episodes (35,481 train /
846 holdout chunks, `--add-weight 4`, wild_preserve capped at 20%), holdout
unchanged — so `policy_fac_gateany` at 2.621 stays a valid free reference. The
newer flights were deliberately NOT folded in; that would have broken exactly
that comparability.

14 runs, four staggered shells, ~6.5 min each, all exit 0.

### The gate axis: 6 of 6

Same vector, same detections, only `gate_cols` differing:

    like1 mid  +0.078      like1 none  +0.019
    min   mid  +0.053      min   none  +0.024
    pass  mid  +0.060      pass  none  +0.027   (sliding better, all six)

Mean **+0.044**, above the ~0.03 noise floor. For scale: the entire 12-model
v1 ablation round spread 0.039 in total, and `gate-any` — the only v1 input
change ever to clear noise — was worth 0.047. 6/6 consistency is stronger
evidence than any single delta.

**The effect is 2.8x larger on `mid` (+0.064) than on `none` (+0.023)**, which
is the mechanism confirming itself: `mid` leaves 37.3% of frames gate-open,
`none` 10.1%. Fewer gaps, less for a gap-handling gate to do.

### The detection axis interacts with it

    any gate:   none better by +0.061, +0.060, +0.000
    sliding:    none better by +0.002, +0.031, and -0.033

With the binary gate, dropping the floor clearly helps; with sliding the
advantage collapses or reverses. **`mid` + sliding ~= `none` + binary.** The
sliding gate substitutes for the looser detector — which matters, because
`none` fires on 42-47% of genuinely empty frames and `mid` does not. Same rmse
on the precise detector is the better place to be.

### The vector axis: null, as predicted beforehand

Spread 0.023-0.044 per cell, at or under the noise floor. `WITH_PASSAGE` wins
both `mid` cells, `MINIMAL` both `none` cells — consistent but small. The
expectation was set before the round: gate and detections have large
mechanical effects and should resolve, the vector probably will not, and if it
ties again that is a result meaning "adopt the smallest". The age/size passage
block is not yet earning its place offline.

### The alpha probe, and why not to believe it

`alpha=0.0` beat `0.1` by +0.030 (mid) and +0.007 (none). This is PRECISELY
the measurement that has ranked backwards three times — offline previously
said 0.0 was better by +0.081, and the live verdict was the opposite. Offline
scores frames where the ring is visible; passthrough's value is where it is
not. Recorded, not believed.

    best v2   v2_pass_slide_a00_mid   2.580
    v1 best   policy_fac_gateany      2.621
    control   policy_fac_base         2.668
    repeat_prev                       2.523

Only **3 of 14** clear the v1 baseline. v2 is not a free win; it is a win
conditional on the sliding gate.

---

## 2026-08-26 02:15 — labelling the failure distribution

Every label to date came from `run1`-`run25`, clean human demonstrations —
which, given the detection-rate table above, means **the label distribution IS
the detector training distribution, and the frozen metric cannot see the
failure mode at all.** Every admission threshold measured this week was
computed on frames drawn from the easy distribution.

`scripts/perception/label_targets.py` samples the failures instead of the
timeline: `blackout` (inside >30-frame blind runs), `marginal` (the no-floor
variant fires and the operating point does not — the evidence the threshold is
actually deciding between), `flicker` (4-30 frame gaps, for contrast). Frames
are spread >=25 apart, because at 45Hz ten consecutive frames are
near-duplicates and labelling them inflates the count without adding
information. 63 unlabelled episodes x 30 frames = 1844 targets.

Only 356 sustained blackout RUNS exist across all 53 policy/dagger episodes,
so this is closer to a census of the failure mode than a sample of it.

**The two features do not compose naively, and the fix is the interesting
part.** All 427 frames of the first combined list offered ZERO suggestions —
necessarily, since the list is defined as the frames where the operating point
declined. Pointing the suggestion source at the NO-FLOOR variant gives
blackout 59.2% / marginal 100% / flicker 63.6% coverage, and those proposals
are hypotheses to adjudicate rather than answers: that detector fires on
42-47% of genuinely empty frames. "Is there really a ring there" is exactly
the judgement that produces the missing label.

`label_view` gained cached-v2 suggestions on the existing proposal queue
(`a` accept / `f` flip class keeping the box / `d` decline / `x` dismiss all
/ `v` accept all), one suggestion at a time, with a manual LMB/RMB draw
implicitly declining the pending proposal only AFTER the draw lands.
`--frames LIST.json` drives a targeted session and never constructs a
detector, which is what makes it safe to label while training holds the GPU.

Two bugs found by running it for real: `show_frame_list` never passed
`ask_classes`, so the class prompt opened despite the user's pref and
swallowed every subsequent keystroke (making `v` look dead); and
`labels_io.add_box` kept `current` unique but APPENDED `next`, so re-drawing
stacked duplicates. One box per class now, re-draw is a correction.

**Measured on the real targets, and it settles a design question:** 2043
proposals over 1844 frames, confidence median **0.050**, max 0.381, 83% below
0.10. A confidence floor is therefore useless — anything removing junk removes
nearly everything, and filtering on that number would just re-impose the
operating point deliberately turned off. But **355 proposals (17%) are boxes
larger than the entire screen**, which cannot be rings under any reading. Drop
implausible GEOMETRY, not low confidence. (223 more run off the frame edge and
are probably real rings partly off-screen, so clamping is likely right where
dropping is wrong.) Neither implemented yet.

---
## 2026-08-26 02:30 — the live path catches up with perception_v2

14 v2 policies were trained overnight and **none of them could be flown**.
`policy/live.py:139` did `FeatureConfig.from_dict(policy.meta["feature_config"])`
and a v2 checkpoint has no `feature_config` at all, so every one of them died
with a `KeyError` before the first frame. Three more blockers were sitting
behind it, each of which would have looked like a different failure.

### 1. Dispatch, from the checkpoint

`policy/live_v2.perception_generation(meta)` reads `perception: "v2"` /
`feature_spec` vs `feature_config`. Not a UI flag: the two vectors are
different lengths AND different semantics, and picking the wrong one either
crashes or, worse, does not. v1 keeps its path byte for byte —
`policy_r40_facing` and `policy_fac_gateany` are asserted to still load, the
same pair `vec_keep` broke on 2026-08-25.

### 2. One feature implementation, again

`FeatureRuntimeV2` drives `features_v2.FeatureBuilder` — the same object
training constructs per episode. The bridge is `detection_row()`, which is
`dataclasses.asdict` over the frozen stage-4 `Detection`, so it cannot drift
from what `record.write_detections` serialises. Pinned by a test that writes a
real `detections.jsonl`, reads it back, and asserts the live runtime
reproduces `build_matrix` row for row over a sequence with detection gaps and
a turning character — i.e. with every stateful column (`@cur.log_age`,
`@cur.last_size`, `@*.recency`, `@facing_rate`, `@facing_delta`) actually
moving. History stacking is checked against `stack_history` including its
clamp at the episode start.

### 3. The sensor is the checkpoint's

The variant name is DERIVED from `SelectParams` (`emit.py::variant_name`), so
`meta["detections"]` identifies one exact rule — but not reversibly, and
`SelectParams()`'s own defaults are **not** what `emit.py` ran (`label_bonus`
0.0 vs 0.05, no admission floors). Flying on defaults would be a different
sensor under the same name, and the floors are the parameter measured to
collapse `current` hit 86.9% -> 45.2% at `p=0.98`. So the params are read
verbatim from `data/detections/<stage>/<variant>/meta.json`, the capture
`PerceptionConfig` comes from the recorded `observe_config`, and a missing
`meta.json` is an error rather than a fallback.

The detector WEIGHTS are resolved by the name the observation lineage
recorded, not by `default_model()`, and md5-checked against it. Currently
green: `yolo_2class.pt` 2628146a…, `dino_head_{current,next}.pt`
e122e013…/084d9fd7… all match the lineage of both variants in use. A drift is
logged as `SENSOR MISMATCH` and written into the episode manifest rather than
refused — it is recoverable information, and refusing to fly on a path with
no offline equivalent is the worse failure.

### 4. Gate columns re-resolved BY NAME

`training_v2.gate_columns` documents the hazard; the checkpoint stores
INDICES, which are meaningless against any other column list. Re-resolved at
load and compared against the stored `gate_cols` — **a mismatch raises**,
because a stale index gates the image branch on a ring's v-coordinate with no
error and no wrong shape. A third, independent guard checks the checkpoint's
own `norm_mean`/`norm_std` are (0, 1) on those columns, since the gate reads
them raw out of the normalized tensor.

### Two things that were quietly broken beyond the KeyError

**No v2 checkpoint could even be NAMED.** `stages._PREFIX_KIND` knew
`policy_`/`yolo_`/`dino_`, so `model_from_ref("v2_pass_slide_mid")` resolved to
`data/models/hybrid/v2_pass_slide_mid.pt` — the stage root, which does not
exist — and the UI answered "policy weights not found" for all 14. Browsing to
one did not help either: the file dialog filtered on `policy_*.pt`, and
`_policy_name()` collapses the browsed path back to the stem anyway.
`model_path` now looks for the file WHERE IT IS, one level down in each kind
directory, rather than gaining a fourth prefix that goes stale next round;
`default_model("policy")` globs `*.pt` inside `policies/` for the same reason
the topk3 pair once went invisible. The flat root keeps the prefix, where a
bare `*.pt` would answer with a detector.

**The manifest asserted a sensor nobody had checked.** `ui.py` wrote
`feature_detectors = "yolo_nano_full+dino_mlp_full"` as a literal on every
recorded policy flight — two mvp-stage checkpoints, long after the hybrid
stage replaced them. Replaced by the runtime's real provenance block
(variant, SelectParams, observe config, weight paths, mismatches).

### The decision is recorded now

`perception_v2/record.py` names the gap: the v1 live loop wrote
`perception=None`, "so no flight could ever be re-read at the perception level
and every 'why did it steer there' was answered by inference". With a real
`Perceiver` running live there is finally something to record, so each
`policy.jsonl` row carries the frame's `Detection` in `detections.jsonl`
shape. In chunked mode it travels WITH the plan (`detection` + `detection_seq`
on new-plan rows only) because inference runs on its own thread and the
decision belongs to the frame that thread saw, not to the control tick that
adopted the plan. This is stage 4 only — `docs/PERCEPTION_V2.md` asks for
Observation + Decision, which needs a grids sidecar and its own lifecycle;
`Perceiver.last_observation`/`.last_decision` are retained, so that half is
still available to build.

### Verified

`.venv/bin/python -m pytest` 546 passed (was 509 at the start of the day).
Live cannot be tested — the game is not running — so the whole chain was run
once on CPU with synthetic frames instead: real YOLO + both DINO heads through
the `Perceiver`, the recorded `SelectParams`, the shared `FeatureBuilder`, the
checkpoint's normalization, into `v2_pass_slide_mid`. 131 ms/frame on CPU
(277 ms first frame, warm-up), 16-d vector, gate columns in [0, 1], (1, 8, 2)
chunk out. What that does NOT establish: tick rate on GPU, whether the policy
steers sensibly, or the pitch sign.

### Known, not fixed

- **Single-step mode now pays the full observer inline.** `run_policy_control`
  is synchronous, and v2 always runs YOLO (NMS off, ~37 boxes) plus BOTH heads
  where v1 skipped a head on hit ticks. Measured 21 ms steady-state on GPU for
  observe+select alone (2026-08-25). Chunked mode hides it on the inference
  thread; single-step will not.
- **The feature builder is not reset when the loop arms.** Training's episode
  starts at the first recorded frame, which for an eval run IS the arm; live,
  the builder has been running since Start, so `@cur.seen` / `@cur.log_age` /
  `@facing_delta` carry pre-arm state into the first second or two of a
  flight. `FeatureRuntimeV2.reset()` exists and nothing calls it. Fixing it
  changes v1 behaviour too, and the v1 baselines are what everything is
  compared against, so it is left alone pending a decision.
- **`viewer/detector_config.py`'s v2 admission floors are the pre-derivation
  ones** (0.84/0.44, against the 0.20/0.40 that `p=0.98` requires — the exact
  pairing measured to collapse `current` hit to 45.2%). Untouched: a labelling
  session is live against that file.
- **`scripts/compare_policies.py` and `viewer/comparison.py` still do
  `FeatureConfig.from_dict(meta["feature_config"])`** and will `KeyError` on a
  v2 checkpoint. Offline paths, out of scope here.
- **`scripts/live_control.py` has no policy mode at all** — it never did; the
  policy path is UI-only. Not added: it would be a second, untestable copy of
  `_on_start_policy`.

---

## 2026-08-26 03:00 — ev4 vakthros: oscillation halved, and the lowest takeover ever recorded there

First flights of the v2 generation. Three models, one flight each, same
session, same course. All three verified against `policy_weights` in the
manifest, and `feature_provenance` now records the perception generation — so
a v1 checkpoint being flown on v1 detection is confirmed rather than assumed
(the user had assumed v2 detection was being used for the old policy; it is
not, v1 checkpoints take the v1 path by design).

    episode                    race_s  tko%  yawrev/s  |yaw|  commit  pitrev/s  slow%  medspd  loss
    ev4_base_vakthros           105.0   7.6     1.68   23.18   13.8     1.46    28.6    47.8    2
    ev4_slide_a00_vakthros      116.2  12.9     1.20   24.18   20.1     1.07    19.8    51.8    2
    ev4_slide_a01_vakthros      112.4   6.3     1.21   33.97   28.0     1.28    30.1    47.1    1

`base` = `policy_fac_gateany_a01` (v1), `a00` = `v2_pass_slide_a00_mid`,
`a01` = `v2_pass_slide_mid`.

### The cross-section is the finding, not the three-way

Every vakthros flight ever recorded, by the metric that tracks "smoother":

    generation                        yawrev/s    tko%      commit
    ev2 / ev3  (binary gate, a=0)     2.35-3.28   12-27    6.0-10.6
    ev4_base   (binary gate, a=0.1)      1.68      7.6       13.8
    ev4 slides (sliding gate, v2)     1.20/1.21  12.9/6.3  20.1/28.0

**CORRECTED 03:40 — the cross-generation half of this was confounded.**
The first reading here was "passthrough took yawrev 3.28 -> 1.68 and the
sliding gate took it 1.68 -> 1.20, two interventions composing". The
`ensemble_decay` ALSO changed between generations: every ev2/ev3 flight ran
`decay=1.0`, every ev4 flight `decay=0.3`. Weights are `exp(-decay * i)` over
plan age, so 0.3 averages over ~8 plans where 1.0 is dominated by the newest —
0.3 smooths substantially more. The 3.28 -> 1.68 step cannot be attributed to
passthrough; it carries a simultaneous executor change.

What survives, because `decay=0.3` is constant across every ev4 flight:
**within ev4, v2 + sliding gate is 1.20/1.21/1.24 against the v1 baseline's
1.68** — a ~28% reduction with the executor held fixed. That comparison is
clean and it is the one the round was designed to make.

The lesson is the one this log keeps relearning: a cross-generation
comparison is only as good as the settings nobody thought to check. See the
03:20 entry — the executor turns out to dominate this metric outright.

**`ev4_slide_a01` at 6.3% takeover is the lowest of any vakthros flight ever**
(prior best 12.1%), with one flight loss. `ev4_base` 7.6% is second. The whole
ev4 generation is slower (105-116s vs 82-104s) and far more autonomous, which
is the right trade when takeover is the outcome being ranked on.

`commit` rose from 6.0-10.6 across ev2/ev3 to 13.8-28.0 — but that is a
model x course property and direction-blind, so it describes HOW they flew,
not that they flew better.

### Live notes, and the pitch pattern they point at

a00: "much smoother... impressive recoveries", "signs of trying to not touch
the ground on low speed", "made very impressive recovery on start (very bad
detection there, proven from labeling session)", "tried to gather altitude on
hardest mid part **bolting into ceiling**". a01: "smoother than
policy_fac_gateany_a01 but more aggressive than a00", "**tends to look at
sky**", best start section seen.

Both pitch complaints come from `mid` models, and the offline table splits
cleanly on it:

    mid  detections   amp_pit  0.27 - 0.31
    none detections   amp_pit  0.17 - 0.22

Coherent mechanism: `mid` leaves the gate open on 37.3% of frames against
`none`'s 10.1%, so pixels drive far more — and the image branch is the one
measured to recall the course rather than read the ring. Prediction to test:
a `none` model should sky-gaze less. `v2_pass_slide_a00_none` (amp_pit 0.170,
lowest of all 14) differs from the flown a00 in the detection set ALONE, so it
is a single-variable test.

The other candidate is `v2_min_slide_none` (2.620, 3rd offline), which attacks
the start blackout the user observed and then confirmed during labelling:
`none` detects `current` on 78.4% of frames against `mid`'s 56.7%, so it has
something to steer by exactly where a00 had to recover blind. It also tests
whether the 11-column vector loses anything.

Not yet answered: whether 6.3% is real or a good run. One sample.

---

## 2026-08-26 03:20 — the executor dominates the metric everyone was reading

`ev4_minnone_vakthros` was flown **single-step, no temporal ensemble**, and
`ev4_minnone_vakthros2` flew the SAME checkpoint (`v2_min_slide_none`) chunked
with the ensemble, same course, same session. Nothing else differs. It is the
cleanest measurement of the night and it reframes the previous entry:

    v2_min_slide_none      race_s  tko%  yawrev/s  |yaw|  commit  pitrev/s  slow%  medspd  loss    hz
      single-step, no ens   106.1  12.3    2.80    30.05   10.7     2.92    28.7    50.1     5    32.5
      chunked + ensemble    105.7  15.8    1.02    22.18   21.7     1.27     8.2    57.8     2    45.6

**The executor is worth 2.80 -> 1.02 on yaw reversals** — larger than every
model-side effect measured this week put together. Also 2.92 -> 1.27 pitch
reversals, slow-glide 28.7% -> 8.2%, median speed 50.1 -> 57.8, losses 5 -> 2.

Two consequences:

1. **`yawrev/s` is mostly an executor metric, not a policy metric.** Every
   comparison that used it to rank models across generations was reading the
   executor. The within-ev4 comparison (all `decay=0.3`) still stands, but the
   absolute level is set by the ensemble, not the gate.
2. **The tick-rate warning was right and is now quantified.** 32.5 Hz against
   45.6 Hz for the identical model. v2 runs YOLO with NMS off plus BOTH heads
   every tick where v1 skipped a head on hit ticks; chunked mode hides that on
   the inference thread, single-step pays it inline. Single-step is not a
   viable execution mode for v2 perception.

Takeover went the OTHER way (12.3% single-step vs 15.8% chunked), which is
inside the 1.7x session noise and should not be read as the ensemble hurting.

---

## 2026-08-26 03:30 — the `none` detection set is worse live, and the pitch hypothesis fails

Seven ev4 vakthros flights, all chunked + ensemble `decay=0.3` except where
noted, ranked by takeover:

    episode                    policy                  tko%  loss  yawrev/s  pitrev/s  medspd
    ev4_slide_a01_vakthros     v2_pass_slide_mid         6.3   1      1.21     1.28     47.1
    ev4_base_vakthros          policy_fac_gateany_a01    7.6   2      1.68     1.46     47.8
    ev4_slide_a01_vakthros2    v2_pass_slide_mid        11.6   3      1.24     1.16     48.2
    ev4_minnone_vakthros       v2_min_slide_none        12.3   5      2.80     2.92     50.1  (single-step)
    ev4_slide_a00_vakthros     v2_pass_slide_a00_mid    12.9   2      1.20     1.07     51.8
    ev4_minnone_vakthros2      v2_min_slide_none        15.8   2      1.02     1.27     57.8
    ev4_a00none_vakthros       v2_pass_slide_a00_none   21.0   4      1.10     1.02     54.8

**The `none` detection set is worse live.** Both `none` models sit at the
bottom on takeover (15.8%, 21.0%), and `a00none` is the worst flight of the
set with 4 flight losses. Offline they were competitive (2.620 and 2.636
against the best 2.580). The mechanism is the one the metric already showed
and could not weigh: `none` fires on **42-47% of genuinely empty frames**, and
under a gate a false positive is doubly bad — it feeds a wrong position AND
closes the image gate, so the policy steers at a phantom with pixels off.

This is the mid-vs-none question settled in the direction the frozen metric
could not resolve, and it settles it for the reason predicted on 2026-08-26
00:53 rather than a new one.

**The pitch hypothesis fails.** The prediction (2026-08-26 03:00) was that
`none` models would sky-gaze less, from an offline split of `amp_pit` 0.27-0.31
on `mid` against 0.17-0.22 on `none`. `ev4_minnone_vakthros` "bolted into the
sky 2 times while trying to recover" and `ev4_slide_a01_vakthros2` "bolted to
ceiling" at the same hard mid point. Sky-bolting is not a `mid`-detection
artefact. It is a real behaviour of this generation and needs its own
investigation — noting there is still no altitude telemetry, so pitch remains
fully open-loop (PROJECT.md §7 V9).

**The 6.3% was a good run.** The a01 repeat came back 11.6% with 3 losses;
mean over two flights ~9.0%, against the v1 baseline's single 7.6%. Nothing in
this set separates `v2_pass_slide_mid` from `policy_fac_gateany_a01` on
outcomes. The user's own note on the repeat: "felt worse than first run... i
let her fail and fail completely" — and, separately, "seems terrain aware".

### What this round actually establishes

- **Sliding gate: keep.** Within-ev4, executor held fixed, it is the one
  model-side change with a consistent effect (1.68 -> ~1.2 yawrev), and it won
  6/6 offline pairs.
- **`none` detections: rejected.** Worse live on the metric that matters,
  for a predicted reason.
- **Vector: still unresolved and still not worth resolving offline.** MINIMAL
  (`minnone2`) posted the best speed and slow-glide of the night; it was also
  on the rejected detection set, so it needs a `mid` flight before anything
  can be said.
- **Single-step: not viable for v2.** 32.5 Hz.

The obvious next flight is `v2_min_slide_mid` — MINIMAL vector on the detection
set that works — which is the one cell the round never flew.

---

## 2026-08-26 03:45 — live-control UI robustness, from an evening of real use

The v2 policies flew. Three reports came back from actually using the UI for
hours, and the third one is a state-machine bug rather than a papercut.

### 1. The form remembers what was last used

`mountnav.actuation.prefs`, deliberately the same shape as
`mountnav.viewer.prefs` (which does this for the labeller):
`data/live_control_prefs.json`, flat, best-effort, incapable of stopping the
app from opening. Written when a session STARTS - so what comes back is what
was actually flown, not what was typed and abandoned - and again on close.

Persisted: backend, steering mode, `plan_tick_s`, `k_p`, `k_lead`, pitch
sign, ensemble decay/max, all five checkboxes, and the policy name. The
policy is validated on restore: one that no longer resolves is dropped, so a
renamed checkpoint gives an empty field rather than a name that reads as a
choice and then fails at Start.

**Not persisted, and this is the load-bearing part.** The RECORDING NAME. It
is generated FROM the policy name, so a remembered one plus a changed policy
names an episode `live_policy_A_1` and fills it with a flight of policy B -
the one field where a stale value writes a lie to disk instead of costing a
retype. Blank also makes the UI shout "NOT RECORDING", so forgetting is
visible; the reverse is not. Also excluded: the stage (already persisted in
`data/stages.json`, where it is project structure - two copies could only
disagree) and the detector panels (pursuit-only, re-pointed from the stage on
every change, and owned by `viewer/` which is off-limits this round).

Because `dry run` now persists, both start paths print `[DRY RUN - nothing is
injected]` in the start line. A checkbox left on last night must not be able
to make tonight's flight quietly inject nothing.

### 2. Paste over a selection

Reported as "previous text remains undeleted but selected". Reproduced on
this Tk (9.0.2) and pinned by a test that runs the STOCK binding: `"old text"`
selected, clipboard `"new"`, result `"old textnew"`. Tk's X11 `<<Paste>>`
class binding inserts at the cursor and leaves the selection alone; Windows
and macOS delete it first.

`mountnav.actuation.tk_fields.bind_text_editing` applies paste-replaces-
selection, Ctrl+A and Ctrl+U to every text-bearing widget in the app - the
main form's fields, the review dialog's notes `Text`, and each review axis's
editable `Combobox`. One helper, because a fix applied to whichever field was
noticed leaves the others behaving differently from each other.

**The test found a real bug in the fix.** Deleting a selection does not move
the insert cursor, and Ctrl+A leaves it at the end - so pasting over a
partial selection put the new text at the end of the line
(`"keep DROP keep"` -> `"keep  keepNEW"`). It happens to look right when the
selection was dragged with the mouse, which is exactly the kind of bug that
survives a manual check. The cursor is now moved to the selection start
before inserting.

### 3. The wedge: "can't start again / disconnect"

Three independent ways to reach it, all now closed. The rule adopted: between
"Start pressed" and "session over" the UI thread must hear exactly one
ending, whatever happens.

**(a) A worker thread that dies before reporting.** Each worker guarded only
the part expected to fail - `build_detector` / `load_policy` - and everything
after the `except` ran bare. `UInputActuator(COUNTS_PER_DEGREE)` sat in that
gap on BOTH start paths and raises on a `/dev/uinput` permission problem: the
thread died with its traceback going to a stderr the UI never shows, nothing
was queued, and `_session_thread` stayed set forever. That single stale
handle disabled Start AND made Disconnect refuse ("stop the current session
first") for the rest of the process's life - the exact pair of symptoms
reported. `_start_session_thread` now wraps the whole worker body and queues
`session_ended` from a `finally`, catching `BaseException` rather than
`Exception`.

**(b) A UI-thread callback that dies between disabling Start and launching
the worker.** `_on_start` disables Start and then saves prefs, formats a log
line and reads widget state before the thread exists. An exception there left
Start disabled with no thread to reap. Every button and combobox callback now
goes through `_safely`, which logs and unsticks the form - but only when
nothing is actually running, so a failed `gen` click cannot re-enable Start
mid-flight.

**(c) The poll loop killing itself.** `_poll` re-armed its `after` outside the
`try`, so one exception in `_handle` - a review dialog that threw, an
unreadable `flight_reviews.md` - meant it was never scheduled again and NO
worker message was processed for the rest of the session. Re-arm moved to a
`finally`, each handler guarded individually.

Two backstops behind those. `_session_alive()` clears a dead thread handle
instead of believing it, so Disconnect can never be refused by a corpse; and
`_reap_dead_session()`, run each poll, restores the UI if the thread is gone
without reporting (two consecutive polls, so the normal
queue-then-exit ordering is never mistaken for a lost message) or if the form
is locked with no thread at all.

Also fixed while mapping the paths: `_review_dialog` released its modal grab
only on the success path, so an exception between `grab_set()` and
`wait_window` returning would have left every click on the main window
swallowed - indistinguishable from the session wedge; `_on_disconnect` ran
two bare `close()` calls before its button updates, so a grabber that threw
left the monitor open and the buttons untouched; `_on_close` could leave a
window that would not close; a half-built connection (grabber made, monitor
failed) leaked its portal session, which is what "capture STALLED" looks like
two retries later.

**The v2 load-time guards stay hard errors** - missing
`data/detections/<variant>/meta.json`, gate columns disagreeing, normalization
on a gate column - and each is now asserted to leave Start pressable. They
also report their exception CLASS, since "no meta.json" and "gate columns
disagree" want different fixes.

### Windows and tests

The suite gets run while the user is screen-recording a flight, and building
the app flashed a window: `_autosize` calls `update_idletasks`, which maps it.
`LiveControlApp` now builds withdrawn and `run()` deiconifies. Belt and
braces, `MOUNTNAV_NO_GUI_TESTS=1` skips every display-touching test:

    MOUNTNAV_NO_GUI_TESTS=1 .venv/bin/python -m pytest    # safe mid-recording

### Verified

604 tests (was 560). The session state machine is tested against the REAL
methods bound to a duck-typed stub - no display, no window - because the bug
is about which transition happens on which message, and that is pure logic on
two attributes. Text-field behaviour needs Tk and gets a withdrawn root.
Neither the real `data/stages.json` nor a real prefs file is touched: building
the app calls `set_active_stage`, which REWRITES `data/stages.json`, and the
user labels against it - same isolation lesson as the picker's prefs.

Not verified, and not verifiable here: that any of this behaves correctly
against a live portal session and a real `/dev/uinput`.

---

## 2026-08-26 04:10 — nine vakthros flights: v2 is SMOOTHER, not better

The two paired models, mean of two flights each, everything else held (chunked,
ensemble `decay=0.3`, same course, same session):

    model                              tko%          loss     yawrev/s      commit
    policy_fac_gateany_a01 (v1)   7.6, 10.0 -> 8.8   2, 4      1.68, 1.66    13.8, 14.3
    v2_pass_slide_mid             6.3, 11.6 -> 9.0   1, 3      1.21, 1.24    28.0, 20.5

**Tied on the metric that matters.** 8.8% against 9.0% takeover is not a
difference; flight losses (3.0 vs 2.0 mean) are inside the same noise. The
first reading of this round — "6.3% is the lowest vakthros takeover ever" —
was a good run, and so was the v1 baseline's 7.6%. Both pairs span ~5pp, which
is the 1.7x session variance this log has recorded twice before.

**What IS reproducible is oscillation.** yawrev 1.67 (v1) vs 1.23 (v2+sliding),
consistent across both flights of both models — a 26% reduction, executor held
fixed. And `commit` roughly doubles, 14.1 -> 24.3.

So after nine flights the honest statement is: **perception_v2 plus the sliding
gate flies noticeably smoother and more committed, and does not yet fly
better.** That is a real result and a limited one, and it should not be
written up as a win on autonomy.

### The full set, by takeover

    episode                    policy                  tko%  loss  yawrev  commit  medspd
    ev4_slide_a01_vakthros     v2_pass_slide_mid         6.3   1/0   1.21   28.0    47.1
    ev4_base_vakthros          policy_fac_gateany_a01    7.6   2/0   1.68   13.8    47.8
    ev4_base_vakthros2         policy_fac_gateany_a01   10.0   4/0   1.66   14.3    54.1
    ev4_slide_a01_vakthros2    v2_pass_slide_mid        11.6   3/1   1.24   20.5    48.2
    ev4_minnone_vakthros       v2_min_slide_none        12.3   5/0   2.80   10.7    50.1  (single-step)
    ev4_slide_a00_vakthros     v2_pass_slide_a00_mid    12.9   2/0   1.20   20.1    51.8
    ev4_minmid_vakthros        v2_min_slide_mid         13.7   2/1   0.88   30.6    51.8
    ev4_minnone_vakthros2      v2_min_slide_none        15.8   2/0   1.02   21.7    57.8
    ev4_a00none_vakthros       v2_pass_slide_a00_none   21.0   4/0   1.10   17.4    54.8

### The vector question is still open, and MINIMAL is interesting

`v2_min_slide_mid` posted **the lowest yaw-reversal rate of any flight ever
recorded on this course (0.88)** and the highest `commit` (30.6), on the
working detection set — while taking over more (13.7%, n=1, just outside the
a01 pair's 6.3-11.6 range).

Two behavioural notes worth keeping. The user reports it "actively avoiding
hard terrain ceiling" at the hard mid section — where `pass_slide_a00_mid` and
`pass_slide_mid` both *bolted into the ceiling*. MINIMAL is exactly the spec
WITHOUT the passage block (`@cur.log_age`, `@cur.last_size`, `@cur.seen`).
That is one flight and a subjective read, so it is a hypothesis, not a finding:
**the passage block may be what drives the sky-bolting.** `@cur.last_size` is
an apparent-size signal and pitch is fully open-loop with no altitude
telemetry, so a size-driven climb is at least mechanically plausible.

Second: both `ev4_base_vakthros2` and `ev4_minmid_vakthros` attempted the
hardest mid section by turning RIGHT where the course goes left — base2
succeeded, minmid did not. Two different models, two different perception
generations, same wrong-direction recovery in the same place. That is another
instance of `own%` ~ 0: the failure belongs to the course.

### Standing after this round

- **Sliding gate: adopted.** 6/6 offline, and the one reproducible live effect.
- **`none` detections: rejected.** Bottom two on takeover, for the predicted
  reason (fires on 42-47% of empty frames; under a gate a false positive both
  feeds a wrong position and closes the image gate).
- **Single-step: not viable for v2.** 32.5 Hz vs 45.6.
- **Vector: unresolved.** MINIMAL needs a second flight before its
  smoothness/takeover trade means anything.
- **v2 vs v1: tied on outcomes.** The gains are smoothness and commitment.

The headroom is not in this matrix. `own%` ~ 0 has now been re-confirmed twice
tonight from two directions — the same places defeat every model, and the
detection blackouts are concentrated in exactly the flights that fail. The
labelling round (1844 targets over 63 previously-unlabelled episodes) is the
work that attacks that, and it is the thing to finish next.

---

## 2026-08-26 04:40 — the failure map after a full perception replacement: 3 spots, 66% of all takeovers

Clustered every takeover onset across 14 vakthros flights spanning both
perception generations — v1 (`facing`, `fac_base`, `no_next`, `gateany`,
`gateany_a01`) and v2 (`pass_slide_mid`, `pass_slide_a00_mid`,
`min_slide_mid`, `min_slide_none`, `pass_slide_a00_none`). 151 onsets,
adaptive radius 107 yd, **7 spots**.

    spot  onsets  models          centre         status
       0      35      10   (-1808, -2891)   defeats all 3 best models
       3      33      10   (-2651, -2663)   defeats all 3 best models
       1      32      10   (-3087, -3518)   defeats all 3 best models
       4      22       9   (-2088, -2680)   v2 fails, policy_fac_gateany_a01 CLEARS
       2      14       8   (-3110, -3026)   pass_slide + v1_a01 fail, min_slide clears
       5      12       6   (-2156, -3381)   cleared by all 3 best
       6       3       1   (-2956, -2812)   cleared by all 3 best

### 1. Replacing the whole perception stack created no new failures

**`own%` = 0 for every v2 model.** Not one produced a takeover at a location
no other model needed help with. Three spots are hit by **ten different
models** across two perception generations, three feature vectors, two gate
designs and two admission thresholds. Whatever those places are, they are not
a perception problem in any sense this project's architecture can address.

### 2. Three coordinates carry two thirds of the remaining takeover budget

Spots 0, 3 and 1 total **100 of 151 onsets (66%)** and defeat every model ever
flown here. This sharpens the standing `own%` ~ 0 finding from "the failures
belong to the course" into three specific coordinates. DAgger belongs at
these, not at the six-spot list `NEXT.md` has been carrying:

    (-1808, -2891)   35 onsets, 10 models
    (-2651, -2663)   33 onsets, 10 models
    (-3087, -3518)   32 onsets, 10 models

### 3. The "tied on takeover" result hides real structure

Aggregate takeover said v1 `gateany_a01` (8.8%) and v2 `pass_slide_mid` (9.0%)
are indistinguishable. Spatially they are not the same model:

- **Spot 4 (22 onsets) is a v2 REGRESSION.** Both v2 `pass` models fail there;
  `gateany_a01` clears it across both of its flights. This is the one place v2
  is measurably worse, and it is worth understanding before v2 is adopted.
- **Spot 2 (14 onsets) is cleared by `min_slide_mid`** where both
  `pass_slide_mid` and `gateany_a01` fail. MINIMAL is exactly the spec WITHOUT
  the passage block, which is the same direction as the (also n=1) live note
  that `min_slide_mid` "actively avoided the terrain ceiling" where the `pass`
  models bolted into it. Two weak signals pointing the same way.

**Caveat, and it is a real one:** per-flight onset counts are 7-10 spread over
4-6 spots, so a single flight NOT hitting a given spot is easily chance.
Spot 4 is the stronger of the two claims (`pass_slide_mid` hits it across 2
flights / 14 onsets, `gateany_a01` misses it across 2 flights / 15 onsets).
Spot 2 rests on one `min_slide_mid` flight and should be treated as a
hypothesis to test, not a result.

### What this changes

The aggregate metrics were pointing at "v2 is smoother but no better".
Spatially the picture is sharper: **v2 solved nothing new, regressed at one
spot, and the vector choice may matter at another** — while two thirds of the
problem sits at three coordinates that nothing has ever touched.

Priority order follows directly:

1. **DAgger at the three core coordinates.** 66% of the takeover budget, and
   provably not reachable by any model change tried so far.
2. **Labelling** (1844 targets ready) — the detection blackouts concentrate in
   exactly the flights that fail, and the frozen metric currently cannot see
   the failure distribution at all.
3. Understand the spot-4 v2 regression before adopting v2 wholesale.
4. A second `min_slide_mid` flight, to see whether spot 2 and the ceiling
   avoidance are real or a one-flight coincidence.

---

## 2026-08-26 04:15 — the flown configuration is now impossible to lose

Written in response to the ev4 confound (03:00) and the executor measurement
(03:20), not to a feature request. The failure was not that `ensemble_decay`
changed; it was that it changed with **no trace anywhere anyone was looking**,
and the setting that drifted turned out to dominate the metric the entire
comparison rested on. Three places had to agree and none of them did.

### One list defines what changes behaviour

`mountnav.actuation.flight_config.FIELDS`. The pre-flight summary, the
changed-since-last-flight diff and the episode manifest are all derived from
it, so a setting cannot be in the log and missing from the record (which is
what made the confound take hours instead of minutes), and a setting added to
the app but not to `FIELDS` disappears from all three at once - a failure loud
enough to notice. Tk-free and app-free: it takes a dict and returns strings,
so what a flight WAS is testable without flying one.

### The block

Logged once per flight, from the worker for a policy (half of it is only
knowable once the checkpoint is open) and at Start for pursuit:

    ======== FLIGHT CONFIG ========
      policy                v2_pass_slide_mid
      kind                  hybrid
      horizon               8
      perception            v2
      detections            density_lb050_p098_pk050_cur020_nex040
      gate                  sliding
      gate alpha            0.1
      gate tau              0.3
      SENSOR DRIFT          none
      execution             chunked
      ensemble              on
      ensemble decay        0.3
      ensemble max plans    8
      latency compensate    off
      plan tick s           0.021
      pitch sign            1.0
      counts per degree     7.98
      capture backend       portal
      arm key               KEY_F3
      record from arm       on
      recording             data/episodes/ev5_1
      INJECTION             REAL
    ===============================

Fixed marker lines, because the point is that a flight's settings are
recoverable from a transcript with `grep -A` and nothing else. `dry_run` is
inverted into `INJECTION: REAL / NONE (DRY RUN)` deliberately - "dry_run:
False" is a double negative in the one place where misreading it costs an
evening.

### The diff that would have caught it

    changed since the last flight (! = executor/form setting, not from the checkpoint):
        policy                policy_fac_gateany_a01 -> v2_pass_slide_mid
        perception            v1 -> v2
      ! ensemble decay        1.0 -> 0.3

The previous flight's `snapshot()` rides in the prefs file. It reports EVERY
change, not only surprising ones: a changed policy legitimately drags
perception and gate with it, and seeing that whole expected set is what makes
an unexpected extra line stand out. `!` marks the settings that live in the
form rather than in the checkpoint - the ones that can drift without anyone
deciding anything, which is the entire category the ev4 failure came from.

### The executor is a first-class control now

`chunked` was the third of five checkboxes. It is now a named mode
(`chunked` / `single_step`) in its own titled section directly under the
policy, with the ensemble toggle, decay and max plans beside it, headed
"executor - dominates yaw smoothness; check before comparing runs".

**Defaults deliberately unchanged.** Single-step remains the default even
though it measured worse, because changing a default silently shifts every
habit built on it - which is the same class of problem as the drift. What
changed is that the selection is impossible to miss.

Warnings, loud and never blocking, each carrying its measurement:
single-step + v2 perception quotes 32.5 vs 45.6 Hz and 2.80 vs 1.02 yaw
reversals/s; chunked-without-ensemble names itself as the one cell of that
comparison never flown; sensor drift and dry run get their own.

### The always-visible banner, and dry run

A permanent line in the form, not only a log message at Start:

    about to fly:  v2_pass_slide_mid  |  chunked + ensemble(decay 0.3, max 8)  |  plan_tick 0.021

and when dry run is on it becomes the whole banner on a red field:

    DRY RUN - NOTHING WILL BE INJECTED   |   v2_min_slide_mid  |  single_step

Dry run now persists across restarts, which made it a new footgun: it can be
inherited from last night without a decision. A log line is not enough for
that; it has to be visible before anything is pressed.

### Manifest gaps found and closed

The manifest is the only durable record - every later conclusion is
re-derived from it. `verify_manifest` checks a built manifest against
`REQUIRED_POLICY_KEYS` and logs what is missing rather than refusing to fly.
Added:

- **`counts_per_degree`** - V7's measured 0.1253 deg/count converts every
  command into real mouse motion, so a flight flown after an in-game
  sensitivity change is not comparable to one before it. Nothing recorded it.
- **`pitch_sign` on the PURSUIT path** - it was passed to `run_live_control`
  and never written down, so a flight flown with the sign flipped was
  indistinguishable afterwards.
- **`toggle_key`, `record_on_arm`, `recording`, `steering`, `policy`** - what
  an episode CONTAINS is shaped by the arm key and the arm-gated recording
  rule as much as by the model.
- **`perception` for v1 flights.** `PolicyFeatureRuntime` now carries a
  provenance block of its own (`{"perception": "v1", stage, feature_config}`),
  so both generations are symmetric. Previously only v2 recorded what sensor
  it was - and "was the old policy flown on v1 or v2 detection" had already
  been answered by assumption once (03:00).
- **`gate` / `gate_alpha` / `gate_tau` / `stage`** in the v2 provenance, and
  the comparison-relevant fields lifted to the TOP of the manifest as well as
  nested: "which gate did that flight use" should not require knowing which
  dict to open.

### Verified

657 tests (was 604); 603 pass with `MOUNTNAV_NO_GUI_TESTS=1`. The whole
config layer is GUI-free and tested directly, including the ev4 scenario as a
named case: same policy, one silently different executor setting, and the
diff must be exactly one marked line. A drift guard asserts `_save_prefs` and
`prefs.FORM_KEYS` write the same set - it fired while being written, which is
how `chunked` (read-only legacy) and `last_flight` (written by the start
path) got separated into their own groups instead of a comment.

Not verified: the GUI half. No virtual display is available here and the user
is flying, so the eight widget tests are written but unrun - they are behind
`MOUNTNAV_NO_GUI_TESTS` like the rest.

---

## 2026-08-26 04:20 — was perception_v2 worth it? A split verdict, and the analysis that settles the forward half

### Are the core failure spots perception failures?

Detection state in the ~1 s before each takeover onset, against a 51.2%
baseline over the same flights (6 of 8 ev4 flights recorded perception):

    spot  kind        onsets  detection before takeover
    A     CORE (35)       3        56.3%   ABOVE baseline
    B     CORE (33)       9        40.2%
    C     CORE (32)       4        10.6%   severe blackout
    D     model-dep       6        19.6%
    E     model-dep       5        14.7%

**The core is not one problem.** Spot A — the largest cluster on the course —
has BETTER than average detection when the policy fails there. The ring is
visible and the policy flies into trouble anyway; no labelling round and no
detector will touch it. Spot C is the opposite: a 10.6% blackout against a
51.2% baseline, squarely a perception failure. Spot B sits between.

Both *model-dependent* spots (D, E) are blackouts, which is consistent — a
place where perception is unreliable is exactly where two models can diverge.

Caveat: 3-9 onsets per spot. Indicative, not established. Worth re-running
once more flights carry recorded perception.

**Consequence for priorities:** roughly a third of the irreducible core is
perception-limited, a third demonstrably is not, and a third is unclear. The
labelling round is worth doing and will not be sufficient. Spot A needs
something else — control, horizon, or course-specific demonstration.

### The verdict on v2

**As a performance change: not worth it, yet.** Takeover tied (8.8% v1 vs
9.0% v2 over two flights each), `own%` = 0 so no failure location was solved,
and one spot (D, 22 onsets) is a measurable REGRESSION where v1 `gateany_a01`
clears what both v2 `pass` models fail. The one reproducible gain is stability
— yaw reversals 1.67 -> 1.23, commit roughly doubled — which is real and does
not convert into autonomy.

**As instrumentation: worth it decisively, and this entry is the proof.** The
question above — "are the failures perception failures" — was *unanswerable*
under v1, which recorded `perception=None` live and cached a mixed-stage
detection row that could only be re-thresholded upward. Today it took one
script and no GPU. The same infrastructure answered, in minutes each: the
admission floor is not mis-set for the eval distribution; blind EVENTS are
flickers but blind TIME is blackouts; `none` detections invent on 42-47% of
empty frames; the gate opens on 43.3% of frames under v2 against v1's 7.4%.
None of those were reachable before.

It also surfaced defects that were silently wrong: NMS suppressing 85% of
boxes, v1's coherence rule depending on NMS without saying so, the
seq-vs-frame_idx join that would have mis-scored every label, and a manifest
asserting a sensor nobody had checked.

**The honest cost** is a day that could have gone to DAgger at the three core
coordinates, which tonight's map says holds 66% of the remaining takeover
budget. That trade looks worse in hindsight on outcomes and better on
knowledge: we now know WHERE the headroom is and, for a third of it, that
perception is not the lever.

**What would make v2 pay off**, in order: the labelling round (attacks spot C
and both model-dependent spots), understanding the spot-D regression before
adopting v2 wholesale, and a second `min_slide_mid` flight. None of those are
model-architecture work, which is itself the finding.

---

## 2026-08-26 04:39 — the detector pilot: labelling does not fix the blackouts, because the blackouts are mostly empty

(Timestamp note: entries earlier today were stamped from estimate rather than
the clock and drifted ahead of it — this pilot's own log gave the first hard
anchor at 04:25-04:39 and the surrounding entries were corrected to match.
Treat times before this point as approximate; the ORDER is right.)

Retrained YOLO + both heads on the enlarged label set (1505 records, up from
1181) to test the premise behind the labelling round before spending ten more
hours on it. **Total cost 12.5 minutes** (prepare 0:20, YOLO 40 epochs 11:08,
heads 1:06) — cheap enough that not testing the premise first was the mistake.

### Two setup traps, both of which would have wasted the run

1. **The stage holdout is `run20 run22 run4` — all CLEAN runs.** Every
   policy-flight label would have gone to train and the val split would have
   been 131 clean-run frames, i.e. train-on-test for the exact question.
   `--holdout` overrides added to `prepare_yolo_dataset.py` AND
   `train_dino_heads.py` (the heads silently used the stage holdout on the
   first attempt and had to be retrained; 66 s, so cheap to fix).
   `data/stages.json` stays the durable declaration.
2. **Weights must not overwrite the live ones.** The 14 v2 checkpoints carry
   md5s of their detector weights in provenance, so overwriting would
   invalidate all of them silently. Output went to `yolo_2class_lab2.pt` /
   `heads_lab2/`, and `scripts/perception/run.py` gained
   `--yolo-weights`/`--head-template` so a candidate can be observed
   side by side.

Holdout for the pilot: one policy flight per course plus a clean control —
`ev2_facing_vakthros ev2_nonext_sundapple ev2_facbase_wild run22`.

### The two measurements disagree, and the bigger one wins

**On 115 held-out LABELLED frames** (15 both-ring), current-ring hit went
**53.3% -> 73.3%** with no meaningful false-positive cost. Encouraging — but
that is 8 hits becoming 11 on fifteen frames, which is not evidence.

**On 4115 held-out frames of full policy flights**, detection rate:

    episode                 current old -> new      next old -> new
    ev2_facing_vakthros        38.6% -> 34.8%        14.9% -> 15.9%
    ev2_nonext_sundapple       42.4% -> 40.4%         8.5% ->  6.6%
    ev2_facbase_wild           35.6% -> 39.5%        15.4% -> 13.5%
    ALL                        38.9% -> 38.1%        13.0% -> 12.2%
    gate-any open              56.7% -> 57.6%

**Flat.** 324 new labels moved coverage on the failure distribution by
-0.8pp. At n=4115 that is a reliable null.

### Why — and this is the part that matters

The labels themselves say it. Cross-referencing every labelled target against
the category it was sampled from:

    category    n     what the human actually saw
    blackout    80    EMPTY 57 (71%)   has ring(s) 23 (29%)
    marginal    84    has ring(s) 44 (52%)   EMPTY 40 (48%)
    flicker     44    has ring(s) 29 (66%)   EMPTY 15 (34%)

**In sustained blackouts the human agreed there was nothing to see 71% of the
time.** The detector was RIGHT to decline. Blackouts are not a detector
failure; they are frames where no ring is visible — behind terrain, off
screen, or too far.

That also explains the flat coverage: most of what was added to the training
set says "do not fire", which is what the detector already did.

### Consequences

- **The premise behind the labelling round is substantially wrong.** "The
  detectors have never seen the conditions they fail in" assumed the
  conditions contain findable rings. In the largest category they mostly do
  not. Ceiling on better detection in blackouts is ~29% of 43% of blind time.
- **Flickers are the real misses** (66% contain rings) — but they are 1-3
  frames and already absorbed by history stacking and the chunked executor,
  so fixing them buys little.
- **Combined with 04:40**: spot A, the single largest failure cluster, has
  ABOVE-baseline detection when the policy fails there. Two independent lines
  now say **perception is a smaller share of the remaining problem than
  assumed**.
- **Do not spend the remaining ~10 hours of labelling on this hypothesis.**
  18% of the round answered the question the other 82% was meant to answer.

The `marginal` category is the one that still has a use: at 52% ring-present
it is a genuine coin flip, and it is the population an admission floor is
deciding over. That is ~370 frames, not 1516 — and even that is lower value
than DAgger now.

**Revised priority: DAgger at the three core coordinates**, which hold 66% of
takeovers, one of which is demonstrably not a perception problem at all.

---

## 2026-08-26 05:05 — the v1 generation retired

23 of 24 v1 policy checkpoints moved to
`data/models/hybrid/policies/retired_v1_generation/` (997 MB, moved not
deleted — a retired checkpoint is the only way to reproduce a flight recorded
against it). `README.md` in that directory carries the roster and flight
counts.

**Kept: `policy_fac_gateany_a01`.** 5 flights, and after nine v2 flights on
vakthros it is still TIED with the best v2 model on takeover (8.8% vs 9.0%,
two flights each). Nothing displaced it, so it stays the live baseline.

**17 of the 23 were never flown**, and for cause: 10 are the null ablation
round (12 models, 0.039 rmse total spread), 3 the next-attenuation variants,
2 gate-any variants worse than plain gate-any, 2 diagnostics. Six were flown:
`policy_r40_facing` (11), `policy_fac_gateany` (4), `policy_fac_no_next` (4),
`policy_fac_base` (2), `policy_hybrid_r40` (2).

### The bookkeeping detail that mattered

`tests/test_policy_live_v2.py` asserted `policy_r40_facing` and
`policy_fac_gateany` still load — a guard added because the `vec_keep`
persistent-buffer bug broke exactly those two on 2026-08-25. It is
`skipif`-guarded on the files existing, so retiring them would have made the
test **silently skip** rather than fail: the regression guard would have
disappeared without a single red test.

Repointed at `policy_fac_gateany_a01`, the surviving v1 checkpoint, and
verified it still RUNS rather than skips. A skipif that quietly stops running
is how the bug it guards against comes back.

608 passed / 54 skipped after the move.

---

## 2026-08-26 05:40 — wild_preserve: the passage block reproduces on takeover, and reveals its cost

Second course for the `pass` vs `min` pair — same detections (`mid`), same
gate (sliding, tau 0.30), same alpha (0.1), same executor (chunked, ensemble
decay 0.3). **Only the passage block differs.**

    episode                     tko%  yawrev  |yaw|  commit  pitrev  medspd  loss  race_s
    ev4_pass_wild                8.2   1.12   75.07   66.9    1.89   50.9    0/1   118.7
    ev4_min_wild                13.8   1.06   68.15   64.1    1.55   54.3    0/0   114.0
    a01_wild        (decay 1.0)  4.7   1.46   73.27   50.1    2.57   57.6    2/0    79.2
    a01_wild2       (decay 1.0)  6.2   1.79   79.27   44.3    2.41   55.9    0/0    36.0

### The passage block helps takeover, and it now reproduces

                    vakthros            wild
    WITH_PASSAGE    9.0% (n=2)          8.2%
    MINIMAL        13.7% (n=1)         13.8%

Two independent courses, near-identical numbers on both sides. The vakthros
result rested on a single `min` flight and could have been chance; it is not.
**The passage block is worth ~5pp of takeover**, which is larger than any
offline signal that predicted it (the offline gap was 0.041, barely above the
noise floor).

### And the cost is now visible

The user's notes name it precisely. `pass`: *"weaving before checkpoints
left-right-left-right but enters the cp, those weaves cause very weird unseen
trajectories often which carries high amount of recovery cause"*. `min`:
*"closer to good trajectory, less aggressive, **no weaving**"*.

That is the same shape as the vakthros ceiling-bolting, from a different
angle: the passage block makes the policy do something extra and geometric
near the gate. `@cur.last_size` is an apparent-size signal and the ring grows
fastest just before passage, so a size-driven manoeuvre right before the gate
is mechanically plausible. It costs trajectory quality and buys recovery.

`|yaw|` agrees: 75.07 (pass) vs 68.15 (min), with commit near-identical
(66.9 / 64.1) — bigger swings, same commitment.

### v1 still wins this course, and the confound is back

`policy_fac_gateany_a01` took 4.7% and 6.2% (mean **5.5%**) against `pass`'s
8.2%. Consistent with the standing pattern: **wild_preserve is the memorised
course** — heavily represented in training — and it is where v1 has always
looked best. gate-any lost here by +80% takeover while winning on vakthros.

**Do not read `yawrev` or `commit` across those rows:** the a01 wild flights
ran `ensemble_decay 1.0`, the ev4 pair `0.3`. Takeover, losses and race time
are comparable; the smoothness columns are not. This is the second time that
setting has confounded a comparison in one night.

Two things that ARE comparable and favour v2: **zero flight losses** for both
v2 models (0/1 and 0/0) against a01's 2 on its first wild run — and race
time going the other way, 114-118 s against 36-79 s. The v2 models are much
slower and much more likely to finish.

### The user's live call

*"advocate for lowering constant passthrough below 0.1 range"* — the first
time the live verdict on alpha has pointed the SAME way as offline, which has
preferred 0.0 throughout (+0.030 for `a00` on mid). `v2_pass_slide_a00_mid`
already exists and has flown once on vakthros (12.9%, n=1); a value strictly
between 0 and 0.1 would need a new run (~6 min).

Also worth recording: *"very good rotation agreement - commits to either right
or left, but almost always **prefers to recover via right turn**"* — and
`min` independently *"prefers right as well"*. Two different vectors, the same
directional bias. Two vakthros flights also attempted the hard mid section by
turning right where the course goes left. A systematic right-turn recovery
preference across models and courses is not a per-model quirk; it is either in
the demonstration data or in the pursuit geometry, and it has not been
investigated.

---

## 2026-08-26 06:00 — the "prefers right" recovery bias: it is the course, and losing detection amplifies it

The user reported both wild models *"prefer to recover via right turn"*, and
two vakthros flights attacked the hard mid section by turning right where the
course goes left. Investigated whether this is a model property, a
demonstration-data property, or something else.

### It is not the demonstrations

Human yaw over all 11 clean training runs, in-race, nonzero commands:

    52.8% right, right/left mass ratio 1.19,  n=18,777

A mild right lean — but it swings 41.4% to 66.5% BETWEEN episodes, which is
course geometry, not a hand preference.

### It is not a global policy property either

Policy-commanded yaw, armed and not taken over:

    episode                    n     %right  R/L mass   %R|DET  %R|NO DET
    ev4_pass_wild            4903     62.4%    3.06      54.2%    66.8%
    ev4_min_wild             4372     53.5%    2.16      39.9%    60.4%
    ev4_slide_a01_vakthros   4472     40.4%    0.30      46.0%    33.8%
    ev4_slide_a01_vakthros2  4610     46.0%    0.66      48.0%    44.3%
    ev4_slide_a00_vakthros   4310     44.4%    0.70      48.0%    41.1%
    ev4_minmid_vakthros      4032     55.1%    1.18      52.2%    57.3%
    ALL                     34900     49.7%    1.35

**Pooled, the policy is balanced (49.7%).** Split by course it is not: both
wild models lean RIGHT (62.4%, 53.5%), and three of four vakthros flights lean
LEFT (40.4%, 46.0%, 44.4%). The user observed this on wild and was right about
wild; it is not a property the models carry between courses.

### The finding: losing detection AMPLIFIES the course's directional prior

Comparing frames with a `current` detection against frames without:

    wild   pass   54.2% -> 66.8%   (+12.6 toward the course's direction)
    wild   min    39.9% -> 60.4%   (+20.5)
    vakth  a01    46.0% -> 33.8%   (-12.2)
    vakth  a01_2  48.0% -> 44.3%   ( -3.7)
    vakth  a00    48.0% -> 41.1%   ( -6.9)
    vakth  minmid 52.2% -> 57.3%   ( +5.1)   the one exception

Five of six shift AWAY from balanced when detection is lost, in whichever
direction that course habitually turns. With a ring visible the policy is
near 50/50; blind, it commits to the course's habit.

**This is course memorisation, observed directly in the steering.** It is the
same mechanism the gate was built around — measured 2026-08-24, pixel
influence and ring-tracking fidelity are inversely related (92.6% -> 75.5%
steering toward the ring as pixel influence rises), because an image of the
course is an absolute position fix. When the gate opens the image branch
drives, and the image branch does not know where the ring is; it knows what
this part of this course usually looks like and which way one usually turns
there.

So "recovers to the right" is not a quirk to fix. It is what recovering
*without perception* looks like, and it is the clearest live evidence yet for
why the gate exists at all.

### Caveats

- The two `ev4_base_*` (v1) flights are excluded from the DET/NO-DET split:
  v1 recorded no perception in the sidecar until the live path was rebuilt
  later that night, so every one of their frames would have counted as
  "no detection" and poisoned the comparison. Their pooled numbers (47.9%,
  46.7%) are still valid.
- `minmid` on vakthros is the exception and it is unexplained. It is also the
  model whose single flight keeps standing apart (best-ever yaw reversals,
  cleared a spot the others fail, avoided the ceiling).
- Per-flight n is ~4000 commands, so the per-episode numbers are solid; the
  DET/NO-DET split within a flight is thinner but the effect sizes are large.

### What follows

The actionable reading is NOT "fix the right turn". It is that **recovery
quality is bounded by how long the gate stays open**, because while it is open
the policy is steering from course memory rather than from the ring. That
argues for the sliding gate (already adopted), against `none` detections
(already rejected), and it puts a ceiling on what any recovery-focused
training change can achieve while blind frames remain at 37-43%.

---

## 2026-08-26 06:30 — alpha=0.0 on wild: passthrough buys recovery ONSET, and pays for it with course memory

`ev4_a00_wild` (`v2_pass_slide_a00_mid`) against `ev4_pass_wild`
(`v2_pass_slide_mid`). Identical in every respect except the passthrough
floor: same vector, same `mid` detections, same sliding gate tau 0.30, same
executor.

    episode          tko%  |yaw|  commit  pitrev  slow%  medspd  loss  race_s
    ev4_pass_wild     8.2  75.07   66.9    1.89   15.8   50.9    0/1   118.7
    ev4_a00_wild     13.0  57.40   52.6    1.64   27.8   53.2    0/0   106.7
    ev4_min_wild     13.8  68.15   64.1    1.55   15.7   54.3    0/0   114.0

### The weave hypothesis: half right, which is the informative answer

The user predicted passthrough was "accountable for the weaving for a bit".
Measured by their own observation: *"weaving is lower and not
right-left-right-left-right but right-left when ring close to centre"*.
**Reduced, not removed** — so BOTH the passthrough floor and the passage block
contribute, and the user's "for a bit" was the correct hedge.

`|yaw|` agrees: 75.07 -> 57.40 (-24%), commit 66.9 -> 52.6.

### The two things alpha actually controls

**1. The course-memory direction pull, and alpha nearly IS it.**

    with ring -> blind          shift
    pass (a=0.1)  54.2% -> 66.8%   +12.6%
    a00  (a=0.0)  48.2% -> 51.7%    +3.5%
    min  (a=0.1)  39.9% -> 60.4%   +20.5%

Removing the floor removes the directional amplification almost entirely.
This closes the 06:00 investigation: the "prefers right when blind" behaviour
is the pixel branch steering from course memory, and near a checkpoint —
where recency ~ 1 — the floor IS the entire pixel contribution.

**2. Recovery ONSET.** Mean `|commanded yaw|` in frames after detection loss:

    frame            1     2     3     5     8    12    20
    pass (a=0.1)  45.1  44.7  43.8  42.4  42.5  43.1  45.5   (623 losses)
    a00  (a=0.0)  32.5  31.3  30.9  30.7  32.7  35.6  40.1   (584 losses)
    min  (a=0.1)  45.0  45.1  44.3  43.7  44.5  44.5  46.2   (644 losses)

**alpha=0.0 responds 28% weaker at the instant of loss** and takes ~20 frames
(~0.45 s) to climb toward the others. That is the "recovery start hesitancy"
the user praised `pass` for lacking, now quantified — `pass` is flat from
frame 1.

### Verdict: keep alpha = 0.1

The weave and the directional pull are real costs, and they are what buys the
immediate recovery response. That response is worth 4.8pp of takeover and
half the slow-glide (15.8% vs 27.8%). **Offline preferred 0.0 for the fourth
time and was wrong for the fourth time**, for the same structural reason:
rmse scores frames where the ring is visible and this entire effect lives in
frames where it is not.

### Felt aggression and commanded aggression point opposite ways

The user called `a00`'s recoveries *"the most aggressive ever"* and
*"violent"*, but every command statistic says the opposite: `|yaw|` 57.4 vs
75.1, `pitrev` 1.64 vs 1.89, weaker onset. Reconciliation: it starts
recovering later, so it recovers from worse positions, and the resulting
trajectories ("bolts into walls and sky") read as violent while the commands
are smaller. Worth recording because it is a case where the subjective read
and the metric genuinely disagree and BOTH are correct about different things
— trajectory violence is not command amplitude.

`a00` was also *"least self-sufficient and worst tested across 3 on wild"*,
which the takeover column agrees with.

---

## 2026-08-26 17:00 — gen2 on vakthros: predictions registered before the flight, two held and one was backwards

First flights of the folded-DAgger generation. `g2_pass_slide` (tau 0.30,
alpha 0.1) and `g2_pass_tau10_a00` (tau 0.10, alpha 0.0) — same vector, same
detections, same 51,880 training chunks including 83 takeover episodes. Only
the gate profile differs. Predictions were written down BEFORE the flights at
the user's request, so the live read judges them rather than the reverse.

    episode              tko%  yawrev  |yaw|  commit  pitrev  loss  race_s   hz
    g2_pass_vakthros     12.0   0.74   22.39   30.2    1.05   1/0   111.3   45.8
    g2_tau10_vakthros    15.5   0.87   25.24   29.1    1.10   5/1   113.1   45.9
    ev4_slide_a01         6.3   1.21   33.97   28.0    1.28   0/0   102.5   42.3
    ev4_base              7.6   1.68   23.18   13.8    1.46   1/0    84.1   41.5

### Prediction 2 — HELD, and it was the central mechanical claim

`tau10_a00` responds HARDER at the instant of detection loss: **27.1 deg/s at
frame 1 against `pass_slide`'s 21.0**, flat thereafter. Removing the alpha
floor did not cost recovery onset, because tau=0.10 delivers more pixel at the
moment of loss (multiplier 0.20 vs 0.16). Trading alpha for tau works.

### Prediction 3 — WRONG, and the error is worth keeping

Predicted `tau10_a00` would show MORE course-memory directional pull, since it
reaches 0.63 pixels by 0.1s where `pass_slide` is at 0.36. Measured:

    model            %R|detected   %R|blind    shift
    g2_pass_slide       52.9%       43.7%      -9.2%   (vakthros habit: left)
    g2_tau10_a00        52.8%       53.8%      +1.1%

**The constant floor, not the ramp, is what drags steering toward course
memory.** The floor applies on EVERY frame including the 50%+ where the ring
is visible; the ramp only acts during genuine blindness, which is rarer and
shorter. I had the exposure backwards — reasoning from peak multiplier instead
of from time-integrated exposure.

### Predictions 1 and 4 — both resolved by the user, both NEGATIVE

*"no weave and sky bolting witnessed"* in either model. So:

- The pre-checkpoint weave seen on `ev4_pass_wild` is **gone in both**, and
  both still carry the passage block. It was therefore neither the passage
  block alone nor alpha alone — the folded DAgger data removed it. 83 takeover
  episodes in training is the only other thing that changed.
- Sky-bolting likewise gone from both. Same conclusion.

That retires the `@cur.last_size`-drives-sky-bolting hypothesis (2026-08-26
04:10) as unsupported: the passage block is still present and the behaviour is
not.

### Yaw reversals: best ever recorded on this course

`g2_pass_slide` at **0.74**, beating `min_slide_mid`'s 0.88 and far below every
ev4 flight (1.21-1.68) on identical executor settings. Both gen2 models sit
below everything prior. The DAgger fold bought stability.

### But takeover got WORSE, and one result inverts a standing assumption

12.0% and 15.5% against ev4's 6.3-11.6%, and `tau10_a00` took 5 flight losses.
Single flights vary 1.7x here so this is not conclusive, and the ev4 vakthros
rows are compacted (their loss/slow%/medspd columns cover kept frames only) —
takeover% and yawrev are comparable, losses are not.

The user's read: both *"feel slower"*, and `g2_pass_slide` flew many unrecorded
courses *"in 15-30% takeover manner, slow but kinda reliable"*.

**The inversion:** the model WITH the course-memory bias (`pass_slide`, -9.2%)
outperformed the one without it (`tau10_a00`, +1.1%) on both takeover and
losses. That bias has been treated as pure harm since 2026-08-26 06:00 — it is
the image branch steering from memorised course habit rather than from the
ring. On this evidence a little of it helps. n=1 per model, so it is a
hypothesis, but it argues for alpha > 0 rather than alpha = 0.

### Next: alpha 0.05 with a fast ramp

User's proposal, and it follows directly: *"small impact of frame on detection
and faster switch to the frames when no detection"*. Note the terminology trap
— HIGHER tau is SLOWER (`exp(-age/tau)`), so "faster switch" needs LOWER tau.

    config           present    f1    0.05s   0.1s   0.2s
    a=0.05 tau=0.10    0.05    0.24    0.42   0.65   0.87
    a=0.05 tau=0.05    0.05    0.39    0.65   0.87   0.98
    a=0.10 tau=0.30    0.10    0.16    0.24   0.36   0.54   (g2_pass_slide)
    a=0.00 tau=0.10    0.00    0.20    0.39   0.63   0.86   (g2_tau10_a00)

`g2_a005_tau10` and `g2_a005_tau05` training now.

---

## 2026-08-26 18:00 — the alpha 0.05 pair: the user's config wins, and my mechanism model is refuted

Four gen2 models now flown on vakthros, identical except for the gate profile.
Predictions were registered before the flights.

    episode                 a    tau   tko%  yawrev  |yaw|  commit  loss  onset f1  shift
    g2_pass_vakthros      0.10  0.30   12.0   0.74   22.39   30.2   1/0    21.0     -9.2%
    g2_tau10_vakthros     0.00  0.10   15.5   0.87   25.24   29.1   5/1    27.1     +1.1%
    g2_a005t10_vakthros   0.05  0.10   12.6   0.93   23.40   25.2   0/0    19.9    +10.1%
    g2_a005t05_vakthros   0.05  0.05   13.0   1.16   26.87   23.1   2/0    24.0     +7.7%

### The result: the user's config is the best of the set

`g2_a005_tau10` — **zero flight losses**, 12.6% takeover, and the user's read:
*"one of the best flights yet, consistent, not too much aggression, correct
behaviour around corners, if i pressed speed more times would have not caused
several takeovers"*. It is the only gen2 model with no losses at all.

The proposal was theirs: small constant pixel impact plus fast handover. It
works. **My reasoning about WHY it should work was wrong in almost every
particular.**

### Score: 2 of 6 predictions held

**HELD — 4.** `a005_tau10` takeover between 12.0% and 15.5%, closer to 12:
measured 12.6%. This was the test of "a little course-memory bias helps", and
it survives.

**HELD — 5.** `a005_tau05` twitchier and losing more: yawrev **1.16**, highest
of the four, and 2 losses against `a005_tau10`'s 0. The mechanical argument
was that 56-63% of detection gaps are 1-3 frames and tau=0.05 reaches 87%
pixels by 0.1s, so it hands over during flickers that do not warrant it. That
is what the gate exists to avoid, and it showed.

**FAILED — 2 and 3, and they falsify the model behind them.** I predicted
recovery onset tracks the frame-1 pixel multiplier. It does not:

    model            f1 multiplier   onset (deg/s at f1)
    g2_pass          0.16             21.0
    g2_tau10         0.20             27.1
    g2_a005t10       0.24             19.9
    g2_a005t05       0.39             24.0
    correlation r = +0.15

**Essentially no relationship.** The multiplier spans 2.4x and onset spans
1.4x with no ordering. The apparent link came from two points on wild
(`pass` 45.1 vs `a00` 32.5) and did not survive four points. Predicted
`a005_tau10` >= 27 and it was the LOWEST at 19.9; predicted `a005_tau05` > 30
and it was 24.0.

**FAILED — 1, with the sign wrong.** Predicted `a005_tau10`'s directional
pull at -3% to -6% (leftward, vakthros's habit, roughly half of alpha=0.1's
-9.2%). Measured **+10.1%**, the opposite direction.

And the metric itself is confounded: `shift` is (blind - detected), and
`a005t10`'s DETECTED baseline is 43.5% where the other three sit at 47.9-52.9%.
It steers left more when it can see, which is not a gate effect at all. The
blind-side numbers cluster by tau instead — 43.7% at tau=0.30 versus
53.6-55.6% at tau<=0.10 — so whatever this is, alpha is not driving it.

**FAILED — 6.** Predicted yawrev stays in 0.7-0.9 for both; measured 0.93 and
1.16.

### What this costs and what it is worth

Four predictions built on one mechanical story — "pixel multiplier at the
moment of loss drives recovery onset" — and the story is refuted. It was
inferred from two flights and generalised without checking, which is the same
error as the `ensemble_decay` confound and the `@cur.last_size` sky-bolting
hypothesis, both retired earlier today.

What survives is narrower and better supported: **alpha > 0 helps** (the two
best flights of the generation both have it; the alpha=0 model took 5 losses),
and **tau below ~0.10 over-reacts to flickers** (yawrev 1.16, 2 losses). The
operating point between those, `alpha=0.05 tau=0.10`, is the best model this
project has produced on flight losses.

Registering predictions before flying is what made this legible. Without it
the failures would have been quietly reinterpreted as successes.

---

## 2026-08-26 19:00 — wild reverses the vakthros ranking, and the missing axis is speed

Three gen2 models on wild, same executor, same data, differing only in the
gate profile.

    episode              tko%  yawrev  |yaw|  commit  pitrev  loss  race_s
    g2_pass_wild          6.3   0.73   35.34   48.4    1.09   1/0   103.0
    g2_a005t05_wild       7.0   0.89   39.66   44.6    1.02   0/0   118.1
    g2_a005t10_wild      13.9   0.79   30.14   38.1    1.20   2/0    99.8
    ev4_pass_wild         8.2   1.12   75.07   66.9    1.89   0/0   118.1
    ev4_min_wild         13.8   1.06   68.15   64.1    1.55   0/0   112.9

### The ranking inverted

    model              vakthros   wild    mean
    g2_pass_slide        12.0%    6.3%    9.2%
    g2_a005_tau05        13.0%    7.0%   10.0%
    g2_a005_tau10        12.6%   13.9%   13.3%

`g2_a005_tau10` was the best model on vakthros (0 losses, *"one of the best
flights yet"*) and is the worst on wild (*"bad run, recovery started bit too
late, felt lost in recovery"*). The 2026-08-26 18:00 conclusion that the
user's alpha=0.05 config won was drawn on n=1 and does not survive a second
course. On two courses the ORIGINAL alpha=0.1 tau=0.30 leads.

Caveat that cuts both ways: n=2 per model, and `pass_slide` alone spans
12.0-6.3, which covers most of the range separating the three. Nothing here
is resolved; what is established is that one course does not rank these.

### What IS consistent

yaw reversals **0.73-0.89** across all three against ev4's 1.06-1.12, and
`|yaw|` **30-40** against ev4's 68-75. The gen2 models command far smaller and
far less reversing yaw regardless of gate settings. That is the DAgger fold,
and it is the only robust effect across both courses.

### The missing axis: the policy cannot control speed

Two independent user observations now:

- vakthros, `a005_tau10`: *"if i pressed speed more times would have not cause
  several takeovers"*
- wild, `a005_tau10`: *"non existence of speed control in model start to hurt
  badly now i think"*

Structurally true: the policy emits `horizon x (dyaw, dpitch)` and nothing
else. Ability presses and speed management are the HUMAN's on every flight
including the scored ones — `score_eval` reports ability counts precisely
because they are not the model's.

The consequence is a measurement problem as much as a capability one: as
steering improves, the share of failures attributable to the one axis the
policy does not control rises, and takeover% charges those to the model.
Some of the 6-14% spread between these flights may be speed management, not
gate settings.

This is a scope question, not a knob. Extending the action space to include
the speed ability changes what the policy is, and it is a bigger lever than
alpha or tau — both of which have now produced a ranking that reverses
between courses.

### Also recorded

`g2_a005t05_wild`: *"sometimes recoveries performed opposite the optimal way
never seen here (probably because data is larger now)"* — consistent with the
folded DAgger data teaching recovery styles from other courses. Worth watching
whether it generalises or merely transfers the wrong habit.

---

## 2026-08-26 19:40 — latency_compensate: rejected, and the timing analysis that preceded it

The user asked whether `target_shift` was already in the live path. It is
NOT — it is a chunk-extraction parameter (`target = actions at t+shift ..
t+shift+horizon-1`), so it models the HUMAN's reaction lag embedded in the
demonstrations. The live analogue is `latency_compensate`, which seeds the
executor's initial cursor with the measured inference latency, and it was
`False` in every flight to date. I had conflated the two and was about to run
the wrong experiment.

### The arithmetic, before the flight

    training tick period   19.85 ms   <- chunk steps are this far apart
    plan_tick_s (config)   21.00 ms   <- rate the chunk is PLAYED at
    live tick period       24.21 ms
    inference latency      27.25 ms   = 1.13 live ticks

    plan step 0 = the human's action at t+1, intended at T + 19.8 ms
    injected at                                          T + 27.3 ms
    net                                                      +7.4 ms  (+0.31 ticks late)

`target_shift=1` already builds in one tick of lead and inference eats 1.13,
so the residual is 0.3 ticks. `latency_compensate` removes the WHOLE latency
including the tick `target_shift` accounted for:

    with compensation:  -19.8 ms  (0.82 ticks EARLY)

i.e. it converts a small lateness into a larger earliness — a double count.
Predicted: worse.

### The flight

Same checkpoint (`g2_pass_slide`), same course, only the flag differs.

    flight                            tko%  yawrev  |yaw|  commit  loss  race_s  abilities
    g2_pass_wild                       6.3   0.73   35.34   48.4   1/0   103.0   1x16 space
    g2_pass_wild_latency_compensate    9.1   0.89   22.25   25.1   0/0    87.0   1x3

User: *"felt delayed, not better, mid to last quarter part felt good"*.

**Direction confirmed, mechanism NOT.** I guessed it would feel early and that
skipping the plan's opening would cost amplitude. The plans are only mildly
front-loaded (mean |yaw| per step 0.890 -> 0.697 across 8 steps), so skipping
1.3 steps costs ~3%, not the 37% drop observed. The compensated flight's plans
are smaller throughout (0.657 vs 0.890 at step 0) — that is downstream of a
different trajectory, not the cause. Why it felt delayed is unexplained.

**Confound worth recording:** ability presses were **16 vs 3**. The human
pressed speed five times more often in the control. Since speed is the one
axis the policy does not control (2026-08-26 19:00), that is a large
uncontrolled variable between exactly these two runs, and race time went
103 -> 87s WITH fewer presses, so the flights differed in character beyond the
flag. n=1 each.

**Verdict: leave `latency_compensate` off.** The arithmetic says it double
counts; the flight agrees it is not better. Not a strong result, but the
cheapest possible one and it points the same way twice.

### The better experiment, still unrun

`plan_tick_s` is a hardcoded 21 ms while the chunk's steps are **19.85 ms**
apart in the training data — every plan is played back at **0.945x, 5.5%
fast**, on every flight this project has recorded. And the live tick is
24.2 ms, so three clocks that ought to agree do not. Setting `plan_tick_s` to
the measured training period is a live-only change, needs no retraining, and
corrects a systematic time-base error rather than adding a second one.

---

## 2026-08-26 22:45 — the split-glide generation: passthrough settled, and the best wild flight yet

`@glide_rate` was one signed column and it was wrong twice. This entry records
both failures and the fix, because the sequence is the useful part.

### Failure 1: the normalization crushed it

Fitted on the real training set, the raw rate gives mean -73.9 / std 470.8 —
the booster tail drags both outside the bulk. Everything the column existed
for then collapsed into 0.04 sigma, and the ORDERING inverted: a hard wall
impact read z -0.03 while steady speed read +0.16, so an impact was *closer
to zero* than not decelerating. The user diagnosed the symptom before it was
measured: *"hesitant to full rotation when need to change direction... feels
like speed affects the decision there worth checking whether it's normalized
correctly"*.

`signed log1p` fixed the ordering (impacts negative, 2.36 sigma of range) —
and that surfaced the second failure.

### Failure 2: the booster is not a magnitude

With the ordering right, the booster reached **+4.34 sigma**, the largest
input in the vector, and propagated to the output. Measured, commanded |yaw|
in the 5 ticks after a speed spike, as a ratio to that flight's baseline:

    signed rate   g2_pass_glide2_wild2      3.09x
                  g2_a005t10_glide2_wild    4.54x
    no column     g2_pass_wild              0.66x

The user saw it live: *"speed ramps cause amplitude jumps on mouse movements,
but not always in correct directions"*.

### The user's domain correction, which changed the design

*"boost signal can't be traced only from keypresses, there are boosters on the
maps which sometimes are on trajectory directly"*. Measured over the clean
set, of 759 boost events (rate > +14/s, transitions masked):

    with an ability press within +/-1s   430  (56.7%)   median  687.7/s
    no press — a map booster             329  (43.3%)   median   20.0/s

**43% are environmental.** A keypress-derived feature would have missed all of
them, so deriving the flag from the RATE is the correct construction, not a
workaround. Without that correction the wrong thing would have been built.

### And the ground hypothesis, also the user's

*"source of ramp i am pretty sure caused by on ground true"*. Measured:

    glide-state TRANSITION ticks   n=65      median |rate|  754.7   max 4830
    steady-glide ticks             n=80,881  median |rate|    5.8   max 3748

0.1% of ticks, a median rate 130x the steady median, holding 10 of the 20
largest spikes in the dataset. When glide state changes, `glide_speed` jumps
between 0 and its real value — the field becoming meaningful, not the
character accelerating. **Masked, not compressed**: compression makes a false
reading smaller, it does not make it true.

### The split

    @glide_decel   log1p(max(0, -rate)), positive, deceleration only
    @boost         a FLAG at the measured p99 (+14/s)
    transitions    masked in both

### Result: the artifact is gone and the column is kept

    |yaw| after a speed spike / baseline
      g3_pass_split_wild      0.72   split
      g3_nopass_split_wild    0.59   split
      g2_pass_wild            0.66   no glide column
      g2_pass_glide2_wild2    3.09   signed rate

The split models sit AT the no-column baseline. User: *"boost pickups don't
make that big of deal, way smaller spikes that didn't hurt at all, felt
smooth"*.

### Passthrough is settled

    g3_pass_split    alpha 0.10    5.5% takeover, 0 losses, 87.0s
    g3_nopass_split  alpha 0.00   14.9% takeover, 1 loss,  97.9s

Identical 18-column vectors, identical ramp, only alpha differs. **2.7x on
takeover.** Every earlier alpha test was confounded — by a broken column, by a
single course, or by the ensemble_decay drift. This one is clean. Passthrough
is real.

The trade appears again in `slow%`: 31.5 vs 12.1. Lower alpha flies faster and
stalls less and needs 2.7x more help. That pattern now holds on wild, river
(19.5 vs 46.9) and azure (12.6 vs 18.1): **alpha buys autonomy at the cost of
pace**, and takeover% only measures the first half.

### g3_pass_split is the best wild flight of the generation

5.5% with **zero flight losses**, 16s faster than the previous best. The v1
baseline `policy_fac_gateany_a01` took 4.7% and 6.2% here, with 2 losses on
one. First gen2/gen3 model to reach v1's level on this course.

### Both models failed at the same place

`g3_pass`: *"last quick turn which requires no detect sharp right turn"*.
`g3_nopass`: *"exactly same hit a wall last turn"*. Two alphas, one failure —
`own%` ~ 0 again. And `g3_pass`'s other failure was *"not enough glide speed
caused understeer"*: the fourth independent report tonight that the policy can
SEE speed and cannot ACT on it.

### Also measured: azure_span_stalom is near-unseen and generalises

`azure_span_stalom` has ONE episode in training (`run12`) against wild's 26
and vakthros's 22. `g2_pass_glide2` took **12.4%** there — the same as
vakthros (22 episodes) and better than wild (26). The strongest evidence yet
that the folded DAgger data taught something transferable rather than course
memorisation.

Four-course standing for that pair, alpha 0.1 vs 0.05:

    vakthros  12.0 / 12.6      wild   13.65 / 13.7
    azure     12.4 / 20.6      river  29.7  / 35.5

alpha 0.1 leads or ties everywhere. The "ranking reverses between courses"
reading taken after wild alone was noise.

---

## 2026-08-26 23:05 — the artifact trees, retired: 19 policies, 7 YOLOs, 10 heads

A records pass, not a research one. Today produced three policy generations
and a detector pilot, and the trees had drifted to the point where
`policies/` held 28 checkpoints, `heads/` held 11 `.pt` files, and the
rejected `lab2` detector sat at the top of the viewer's newest-first
dropdown. Nothing was deleted: **every retired checkpoint is still the only
way to reproduce a flight recorded against it, and every episode manifest
names one.**

### Policies — 28 -> 10 active

`g3_pass_split` is the model of record and everything is measured against it:
5.5% takeover with ZERO flight losses on wild_preserve, 87.0 s, the best
flight of the generation.

**`retired_v2_prefold/` — 14 checkpoints, 10 flights, 607 MB.** The whole
`v2_*` round of 01:45-02:05. They are the same vectors trained on less data:
35,481 chunks against an 846-chunk holdout, where the gen2 retrain of the
identical `feature_spec`, gate, detections and horizon reached 51,880 /
4,044. The fold is the one effect that reproduced on both flown courses:

    generation      yaw reversals/s      commanded |yaw|
    v2 (retired)       1.06 - 1.68           68 - 75
    g2 (folded)        0.73 - 0.93           30 - 40

Their holdout RMSE (2.58-2.71) is NOT comparable to gen2's (1.58-1.61) —
different holdout, different chunk count. The README says so, because that
pair of columns in one table is a mistake waiting to happen.

**`retired_glide_rate_raw/` — 2 checkpoints, 3 flights, 87 MB.**
`g2_pass_glide` and `g2_a005t10_glide`, the raw signed `@glide_rate` before
the log1p rebuild — the column whose ordering inverted (impact z -0.03,
steady speed +0.16). Their `_glide2` successors are **kept**: broken column
or not, they carry the four-course alpha 0.1 vs 0.05 standing and the azure
generalisation result.

**`retired_gen2_gate_arms/` — 3 checkpoints, 3 flights, 130 MB.**
`g2_a005_tau05` (highest yawrev of the four-way matrix at 1.16, 2 losses —
tau below 0.10 hands over during 1-3 frame flickers), `g2_pass_tau10_a00`
(15.5%, 5 flight losses, and the passthrough question it probed has since
been settled cleanly at 5.5% vs 14.9% on identical vectors), and
`g2_pass_h2`, never flown.

**Kept, and why each:** `g3_pass_split` (record), `g3_nopass_split` (the
alpha=0.00 half of that measurement), `g3_a005_split` and `g3_pass_split_h4`
(trained 22:26 and 22:47, unflown, the frontier), `g2_pass_slide` (the
no-glide-column control the 0.66x amplitude baseline comes from),
`g2_pass_glide2` + `g2_a005t10_glide2` (the four-course standing),
`g2_a005_tau10` (0 losses on vakthros; its split successor has not flown
yet), `g2_pass_h4` (the only live evidence on an axis being re-tested right
now), `policy_fac_gateany_a01` (v1 baseline).

**Nothing flown is hard to reproduce.** Every retired checkpoint carries its
own `feature_spec`, `train_episodes`, `holdout_episodes`, normalization,
seed and `git_sha` (all of today's are `ecdfaa2a`), and the detection set
they were built from is intact and md5-checked. The one standing caveat, now
written into the README: a checkpoint records a column's *name*, not its
implementation — if `@glide_rate` is ever deleted from `features_v2.py`,
those two become unreproducible without checking out the SHA.

### The skipif hazard, hit exactly where it was predicted

`tests/test_policy_live_v2.py` pinned its two real-checkpoint guards to
`v2_pass_slide_mid` and is `skipif`-guarded on the file existing. Retiring
that round would have made both tests **silently skip** — the regression
guard gone without a red test, which is the same trap this file recorded on
2026-08-26 05:05 when the v1 generation went.

Repointed at `g3_pass_split` and verified they RUN: **22 passed, 0 skipped**
in that file. The v1 guard on `policy_fac_gateany_a01` is untouched and also
runs. That guard exists because the `vec_keep` persistent-buffer bug broke
exactly these paths on 2026-08-25.

### YOLO — 9 -> 1 active

`yolo/` now holds one file. `yolo_2class.pt` (md5 `2628146a`) does not move:
it is named in the `lineage` of all three emitted detection sets and the live
path re-hashes it, so relocating it throws SENSOR MISMATCH on every flight.

**`retired_lab2_pilot/` — `yolo_2class_lab2.pt`.** The enlarged-label pilot
(1505 records, up from 1181), measured flat over 4115 held-out frames:
current 38.9% -> 38.1%, next 13.0% -> 12.2%. Never used to emit a detection
set, never flown. Retiring it also removes a real hazard: `discover_yolo`
lists newest-first and `lab2` was the newest, so a rejected pilot sat one
click from the operating point in the labeler's detector dropdown.
(`default_yolo_ref` never selected it — it pins `yolo_2class.pt`
deliberately — so nothing was actually mis-run.)

**`retired_pre_e40_generations/` — 7 checkpoints, 52 MB.** The 41/113/213/444
label ladder plus `e40`, `e136` and `e40_weighted`. Two of them
(`_444f`, `_e136`) were each in turn the promoted `yolo_2class.pt`, and
`_e136` is the sensor behind `data/policy_cache/hybrid_e136/` and therefore
behind `policies/archive_e136_cache/` — deleting either would orphan a
reproducible flight.

One identity worth writing down rather than rediscovering:
**`yolo_2class_e40_weighted.pt` is byte-identical to `yolo_2class.pt`** —
same md5, same run name `yolo_e40_weighted`, same date. It is the safety copy
from the copy-verify-overwrite promotion procedure, and it now lives in the
retired directory with that equality recorded.

### DINO heads — 11 -> 3 active

`heads/` keeps `dino_head_current.pt` / `dino_head_next.pt` (lineage md5s
`e122e013` / `084d9fd7`) and `condition.pt` — which is not a ring head at
all but the condition predictor, sole instance of its kind, and the literal
default output path of `scripts/hybrid/train_condition.py`.

**`heads/retired_label_generations/` — 8 files (4 pairs), 800 KB.** The same
41/113/213/444 ladder, retired on the generation-4 table where the last
generation won on every axis for `current` (recall 0.86 -> 0.93, fp_rate
0.67 -> 0.33, median 18.2 -> 17.0 px) and rescued `next` from not localising
at all (recall 0.50 -> 0.86, median error down from 360 px).

**`heads/retired_lab2_pilot/` — was `data/models/hybrid/heads_lab2/`.** The
head half of the flat pilot. It moved *inside* `heads/` on purpose:
`discover_head_sets` globs `data/models/<stage>/heads*`, so as a sibling
directory it was a selectable head set in the detector panel. That module
exists precisely to put the pilot and the operating point on the same frame
— the comparison was made, it came back flat, so the entry is retired rather
than left in the dropdown. `heads/` now offers exactly one set.

### `model_registry.py` was blind to everything it was built for

The registry derives its table from each checkpoint's own `meta`, which is
the right design and is why it did not have to be hand-corrected here. But
`describe()` only ever read `feature_config` — the v1 field. Every v2, gen2
and gen3 checkpoint has `feature_spec` instead, so **all 24 of them printed
as `baseline`**: the one table whose job is to distinguish checkpoints could
not distinguish any of the current ones.

Added a `gen` column (decided the same way the live path decides it,
`feature_spec` -> v2, `feature_config` -> v1) and a v2 branch in `describe`
reporting column count, gate profile, tau, alpha, horizon and which of
`@glide_rate` / `@glide_decel` / `@boost` the vector carries. The active
table now reads as ten distinguishable rows.

### Drift found and deliberately not fixed

- **`session_2026-08-25/` is entirely duplicated.** All 8 of its checkpoints
  are byte-identical (md5-verified) to copies in `retired_v1_generation/`,
  `retired_vec_embed/`, `retired_ctl_lean/` and `stash_passthrough/` — ~360
  MB, and `model_registry.py --archived` prints those models twice. Which
  copy is "the" copy is a call for whoever owns that history; deleting one
  silently is not a bookkeeping pass's business.
- **Five archive directories carry no README** (`retired_vec_embed`,
  `retired_ctl_lean`, `retired_dag_weighting`, `retired_recovery_mix`,
  `stash_passthrough`). Reconstructing their reasons was out of scope and
  guessing at them is worse than the gap. Recorded in the new
  `policies/README.md` index instead.
- **`data/models/hybrid/heads_g2/` is empty**, created today at 14:16.
  Nothing reads it. Left alone.
- **`data/detections/hybrid_lab2/` (1.1 MB) outlives its weights.** It is the
  pilot's emitted detection set and its `lineage` names all three retired
  lab2 checkpoints. No policy was trained on it — it is the raw evidence
  behind the -0.8pp table — so it stays, with the pointer recorded in
  `yolo/retired_lab2_pilot/README.md`.
- **The h2/h4 horizon sweep was never written up.** Both models were trained
  19:23-19:27 and `g2_pass_h4` was flown, with a review; there is no devlog
  entry. The `g3_pass_split_h4` run at 22:47 re-tests the axis with the split
  columns, so this is a live question with no logged baseline.
- **`data/course_plan.json` is still 20 episodes short** and every flight
  session adds more. Not touched here, but noted because it is one
  incomplete row away from `load_plan()` raising for ALL rows —
  `recorder.plan.PlanEntry` requires `course`, `mount` and `run_hint`.
- `data/models/hybrid/README.md` was rewritten. It still opened with
  "active, empty until the new labels exist" and quoted a 2-frame val split,
  in a directory holding 4 GB.

727 passed / 105 skipped, unchanged.

## 2026-08-27 00:12 — the rule-based speed controller: design, ruleset, and the actuation that was missing

The agent could steer but could not press a key. `UInputActuator.send()`
ignored `Action.ability` entirely and the device declared no keyboard
capabilities, so in every flight ever recorded, **100% of ability presses were
human**. This closes that, and adds a deterministic rule to decide the presses.

Flown once with no policy on 2026-08-27: clean. The policy flights are
carded in `docs/SPEED_RULE_CHEATSHEET.md` and not yet flown.

### Why a rule and not a learned policy

The demonstrations disagree with themselves about ability use, and in a way
that inverts the usual reading. Over 31 clean runs: **0–7 presses per race in
`run21`–`run31`, but 19–39 in `run1`–`run9`.** The same course.

The user's domain correction is what settled it: **low press count is BEST
flying.** A pilot who knows the line does not need boosts. 2–10 presses is a
good pilot not chasing pace; 40–60 is someone who does not know the route. So
the mean (10.4 surges/race) is not a target — fitting it would be fitting the
pilots who were lost. Behaviour cloning has no way to know which half of its
demonstrations to imitate, and the label that separates them ("this pilot knew
the route") is not in the data.

I got this backwards first and proposed `T ≈ 50` as a slow threshold, reading
low press counts as under-use. The user's 35 was right.

### Why it does not read detections

At the user's instruction, and the reason is sharp: *"i dont want to include
detection here yet, i think it might be hidden poison"*. Coupling the
controller to perception makes every misfire ambiguous between "wrong rule" and
"bad detection". It is purely proprioceptive — telemetry only — so a misfire is
always the rule's fault. Given that detection blackouts run up to 4 seconds on
policy flights, a detection-gated speed rule would have inherited the exact
failure distribution it is supposed to rescue.

### The ruleset, as specified by the user

    rule       emits     fires/race   when
    GROUNDED   ascent       0.84      on the ground >=0.5s
    SLOW       surge        1.00      speed <35, airborne, re-armed above 45
    FALLING    surge        0.58      is_falling
    IMPACT     suppresses     —       >=50 speed lost within 0.5s

**2.42 presses/race** over the 31 clean runs against a human mean of 15.3 —
inside the user's 2–10 "good pilot" band, at its floor.

Only `ascent` and `surge` are ever emitted. **No path produces `whirl` or
`brake`**; they were not among the four behaviours, which means the rule
declines to model 401 of the 473 human presses. That is the point.

Each threshold was sized against the data rather than picked:

- **35 for SLOW.** The comfort band is 45–50 and the flick zone starts at 60.
  The human presses at a median speed of 56.2 — but that statistic comes from
  the mixed pilot population above, so it is not a target either. 35 is a
  *rescue* threshold: it fires only when speed has genuinely collapsed.
- **45 to re-arm.** Hysteresis, so hovering at the threshold cannot chatter.
- **0.5s ground hold.** 46 ground episodes, median 0.54s, 54% exceed the hold —
  which is what separates "landed" from "clipped a ridge".
- **50 in 0.5s for IMPACT.** Ordinary glide decay is ~2/s; this is two orders
  above it. Only 0.393% of ticks qualify (median drop 82) — rare and clean.

**The speed-delta gate does not belong on SLOW.** Of ticks below 35, **91% are
already calm** (drop <10 over 0.5s). Being slow and being in a crash are
near-disjoint, so the filter would remove 9% and earns its place in IMPACT
instead.

**IMPACT suppresses rather than triggers**, which is the user's own domain
input: hitting terrain is momentum-based, the loss spreads over several ticks,
and boosting INTO a wall you are still scraping wastes a charge and pushes you
further in.

### Four bugs, three of them mine and one of them the same bug twice

**1. Falsy zero, for the third time in this codebase.** `s.ground_since or t`
— a legitimate `ground_since` of `0.0` is falsy, so the timer re-stamped every
tick and could never mature. Identical in shape to `FacingRate._last_t or t`
from the features_v2 work, which cost an afternoon. Now `is None`, with a
comment naming both.

**2. The ground timer sat below the impact check, which returns early.** A
landing *begins* with a >=50 drop — that is what hitting the ground is — so
`ground_since` was never stamped while the drop was inside its window, and the
hold counted from the wrong instant. My own comment on the line claimed "the
ground timer runs regardless"; the code order contradicted it.

**3. SLOW fired on the ground at speed 0.** Surge pushes you along the floor
and spends a charge for nothing; the state wants altitude. Gated to airborne.

**4. The ground cooldown bypass.** `settled` short-circuited the whole
`if not settled:` block. Skipping the impact hold was intended and load-bearing
— landing latches an impact, and its 1.0s hold outlasts the median 0.54s ground
episode, which is why ascent fired **twice in 31 races** before the bypass and
33 after. But it skipped the *cooldown* too, and since `_fire` clears
`ground_since` the re-arm gap collapsed to `ground_hold_s`: **10 presses in 6s
at a 0.55s cadence** while permanently grounded, enough to spend a race's whole
charge budget on one bad landing.

I called that pathological. The dry run said otherwise — ascent went 33 -> 26,
so **7 of those repeats were in real flights**, not just the synthetic case.

The fix is scoped rather than blanket: a new `last_ground_press_t`, so a
grounded ascent is rate-limited against the previous *grounded* press only. A
blanket cooldown would have re-broken what the bypass fixed, since a landing
normally follows a FALLING surge and that surge's timer would block the ascent
the landing needs.

Swept it rather than picking:

    ground_cd  ascent  surge  total/race
          0.5      33     48        2.61
          1.0      27     50        2.48
          1.5      26     49        2.42
          2.0      25     50        2.42
          3.0      25     50        2.42

**It plateaus at 1.0.** Six of the eight suppressed presses fall within one
second of each other — chatter, not deliberate re-presses. The choice is
insensitive anywhere >=1.0; kept at 1.5.

### The actuation layer

- **A second uinput device** (`mountnav-live-keys`, EV_KEY only). Not folded
  into the mouse: that capability set is load-bearing and was arrived at the
  hard way (2026-08-21, a device offering only EV_REL fails udev's
  `ID_INPUT_MOUSE` classification and every event silently goes nowhere), and
  adding KEY_1..KEY_4 risks re-classifying it.
- **Key codes are inverted from `recorder.input_capture.ABILITY_KEYS`**, never
  written out again. That is what guarantees the key injected for "surge" is
  the key recorded as "surge".
- **Deferred release, not a blocking hold.** A 40ms sleep would stall the loop
  ~2 ticks at exactly the moment the rule fires — a fall or a landing, when
  steering matters most. `service()` runs every tick. 40ms because a down/up
  inside one tick can be missed entirely by a game polling at 60Hz. A stuck key
  is not reachable: `close()` releases, and the kernel destroys the device on
  process exit.
- **`AbilityKeyer`** holds the scheduling with no device attached, so all of it
  is testable without `/dev/uinput` — the same split `_rate_to_counts` uses.

### `abilities=False`, and a hitch that may or may not be mine

The user reported the game "freezing a lil bit" when steering. My change made
`send()` honour `action.ability` where it previously ignored it, so the first
suspect was key injection during steering — **ruled out**: `live_session`,
`policy.live`, `policy.live_chunked` and `replay_driver` all hardcode
`ability="none"`, and the `rec_action` variants only reach a recorded Tick,
never `actuator.send`.

The remaining candidate is that a virtual **keyboard** hotplugging makes the
game re-enumerate input — a one-time hitch at Start. Unconfirmed, and I cannot
reproduce it from here. But the device was pure overhead on paths that provably
never press, so it is now conditional: `abilities=False` at all three steering
sites and the CLI, `True` only for the speed rule. A press on an ability-less
actuator **raises**, because silently-absent ability behaviour is
indistinguishable from a rule that never fired.

### Wiring into the policy loop

`run_chunked_policy_control` takes `speed_controller=None`. Consulted **only**
while armed and not taken over — a decision during a takeover would burn the
cooldown and stamp `last_press_t` for a press that never went out, and the
human's own presses are what gets recorded in that window. Resets on the arm
edge, since its timers are `perf_counter`-keyed and the disarmed gap is
invisible to them.

The ability rides on `Action` rather than through a second press path, so
`actuator.send` injects it and the same value lands in the recorded tick.
Two provenance decisions, both because `ensemble_decay` silently differing
between generations already invalidated one cross-generation comparison:

- **`manifest.json` carries `speed_rule: true|false`.** "Did this flight have a
  second actor pressing abilities" is not answerable after the fact from
  anything else.
- **In a recording the rule's presses are `source="policy"`, the human's are
  `source="human"`.** Until today abilities were human-only, so `source` was
  never load-bearing for them.

Single-step execution with the checkbox on logs a warning and runs *without*
the rule, rather than silently ignoring it — only the chunked runner takes a
controller.

### What is not verified

**Every number above was measured on runs recorded before the 2026-08-26
telemetry sign fix, where negative stall speeds were clamped to 0.** FALLING
and SLOW read exactly that part of the range, and the bias has a direction: a
fall to −20 read as 0, so a drop from 45 measured as 45 rather than 65.
**The 50-point impact detector is under-triggering on that data**, which makes
"don't shoot into the wall" the least-validated of the four rules. The first
post-fix recording settles it.

The policy flights are also the first time the rule and a policy share a mount.
Neither reads the other, but a press changes speed, which changes what the
policy sees on the next tick. Nothing offline predicts that.

### Also

`docs/FLIGHT_CARD_FORMAT.md` fixes the shape of every future flight card, at
the user's spec: a table (policy | record name | what to look for) and
**expected results written before flying**, with actuals added afterwards and
predictions never edited to match. Referenced from CLAUDE.md.

### The bug that cost a flight session, and the guard for it

The manifest flag broke every policy flight. In `_on_start_policy`'s worker:

    self._q.put(("flight_config", dict(manifest_extra)))   # read
    ...
    manifest_extra = dict(manifest_extra)                  # my rebind

Assigning to a closed-over name ANYWHERE in a function makes it local for the
WHOLE function, so the earlier read hit an unassigned local and the session
died with `UnboundLocalError` before the loop started — twice, on two different
checkpoints, while the user was trying to fly. Fixed by binding a new name
(`flight_extra`) instead of rebinding.

**The suite did not catch it and structurally could not**: the UI's worker
bodies are never executed by a test, only read as source (see
`test_the_policy_manifest_satisfies_its_own_audit`, which regexes the source
for manifest keys). 885 passing tests and this shipped anyway.

Rather than add a linter dependency mid-session, `tests/test_no_read_before_assign.py`
is a 90-line AST check over all of `src/mountnav`: for each function's own body
(nested defs, lambdas and comprehensions are separate scopes and skipped), flag
any name whose first `Load` is lexically before its first `Store`. Two
self-tests keep it honest — one asserts it catches this exact bug, one asserts
it does not flag `find(i)` rebinding its own parameter, which an early version
did by descending into nested scopes. Zero findings on the current tree.

885 passed, up from 741. New: `test_speed_control.py` (13),
`test_uinput_actuator.py` (14), `test_speed_session.py` (14),
`test_no_read_before_assign.py` (3), and 5 in `test_policy_chunked.py` covering
the disarmed gate, the takeover gate, injection, the no-controller default, and
a recording round-trip that reads the manifest flag and the source split back
off disk.

## 2026-08-27 01:00 — the two best-looking rows in the table are both failures

Six policy flights on wild between 00:26 and 00:52, four configurations, and
the round's result is a warning about its own instrument. Ranked by
`score_eval.py`, the two strongest rows are `g3_pass_split_h4_wild2` (78.5s,
3.3% takeover, zero losses) and `g3_h4_rearm_wild` (1.8% takeover, the lowest
ever recorded on this project). **Neither finished the race.** The reviews say
so and nothing in the table does.

    episode                    config              race_s  tko%  yawrev/s  |yaw|  commit  slow%  medspd  loss P/H
    g3_pass_split_wild         h8, rule off          87.0   5.5      0.78  24.81    31.7   31.5    49.6      0/0
    g3speed_pass_split_wild    h8, rule (pre-fix)   103.7   5.9      0.72  30.23    41.8   18.1    53.1      3/0
    g3_pass_split_h4_wild      h4, rule (pre-fix)   132.9  11.4      0.75  18.53    24.6   40.3    43.6      5/0
    g3_pass_split_h4_wild2     h4, rule (pre-fix)    78.5   3.3      0.66  24.06    36.3   45.7    42.7      0/0
    g3_h4_rearm_wild           h4, rule (fixed)      92.0   1.8      0.76  28.98    37.9   21.6    51.5      0/0
    g3speed_wild2              h8, rule (fixed)     106.8   5.7      0.75  20.80    27.7   34.6    44.8      2/0
    g3_a005_wild               a=0.05 t=0.10, rule  104.0   7.2      0.75  23.93    32.0   39.4    45.6      1/0

The notes are the evidence. The table is the cross-check, and this round it
cross-checks backwards on two of seven rows.

### race_s measures the recording, not the race

`g3_pass_split_h4_wild2` beats the 87.0s record on every column it shares with
it — 8.5s faster, 2.2pp less takeover, the lowest yaw reversal rate of the
round (0.66/s) — and the review reads *"seems like steering stopped working
midway here as well didn't finish"*. It is 78.5s because the operator stopped
recording when the flight was over, not because it crossed a line.

Worse, the two numbers are not even the same measurement. That episode's first
recorded tick carries `race_time` **6.64**, so the recording begins six and a
half seconds into the race; the baseline's begins at 0.45. **The shortest race
time in the round is the most truncated row in it**, cut at both ends.

There is no automated way out of this. `telem.ring_index` is present in every
tick and is **0 in every tick of all eight wild episodes** — it never
increments, so gate progress is exactly as unmeasurable as `PROJECT.md` §7 V9
says it is. Whether a flight finished is knowable only from `review.txt`, which
is the argument for the notes being primary stated as a property of the file
format rather than as a preference.

### 1.8% takeover is a measurement of the operator

`g3_h4_rearm_wild` posts the lowest takeover this project has ever recorded and
failed the hard middle section. The review explains it outright: *"didnt
intervene, resulted in failing in the middle hard part, because understeered on
cp after terrain part and completely bad recovery there."*

**Takeover% is a joint measurement of the policy and the operator's
intervention policy, and it is only comparable across flights where the
operator intervened consistently.** A flight nobody rescues scores near-zero
and crashes. This is not a subtlety to note in passing — takeover% has been the
headline number on every flight card in this project, and a deliberate
no-intervention run drives it to 1.8% while producing one of the round's worse
outcomes. Every future comparison needs the review to confirm the operator was
flying the same way, and a flight flown hands-off should be scored on its
review alone.

The same review's second line is the one that actually ranks the flight:
*"This run recovery was bit better, but majorly worse then best seen."*

### The SLOW re-arm fix: shipped, and not demonstrated

`SLOW` is edge-triggered and re-armed only above 45. `g3_pass_split_h4`'s
median speed was 43.6, so on `g3_pass_split_h4_wild` it fired once and stayed
off. Replaying `SpeedController` over that flight's own recorded telemetry:
**46.0s airborne below 35 with the rescue rule un-armed, out of a 133.0s race
— 34.6%.** The rule that exists to rescue a slow flight was switched off for a
third of the slowest flight of the round.

(The figure recorded at the time — in `speed_control.py`'s comment,
`live_chunked.py`'s docstring and both flight cards — was *41.2%*. The
46.0s reproduces exactly; the percentage does not, under any denominator —
in-race 133.0s gives 34.6%, airborne 128.8s gives 35.7%, tick fraction gives
33.4%. The same computation reproduces the other row of that table exactly
(8.2s / 7.9% on `g3speed_pass_split_wild`), so 41.2% is arithmetic, not a
different definition. The seconds are the load-bearing half and they stand.)

`slow_rearm_s` (default 8.0) adds a second path back to armed: speed ≥45 **or**
8s since firing. It went in between 00:33 and 00:45.

**What the fix is not: demonstrated.** The honest reading of the pair is that
nothing was shown.

    flight                  rule         surges fired
    g3_pass_split_h4_wild   pre-fix      7
    g3_h4_rearm_wild        fixed        6

The fixed flight fired **fewer** rescues than the broken one, so "more rescues
fired" is not the mechanism by which it went 132.9s -> 92.0s. The offline sweep
predicted 13 surges for the fixed rule on the stuck flight's telemetry; the
live flight that followed gave 6, because the fixed flight was not stuck in the
first place — it spent 1.3s un-armed and below 35 against the broken flight's
46.0s. The rule had almost nothing to rescue. With n=1 per side and session
variance at 1.7× on this project, the improvement is not separable from
flight-to-flight variance, and the review's *"majorly worse then best seen"*
says the flight was not good regardless.

The fix is correct — a rescue rule that can permanently disable itself is a
bug whether or not it cost this particular flight — but it is filed as a bug
fix, not as a result.

### The h8 pair points the other way

The same rule on the unchanged h8 config, where the fix is a no-op on paper:

    flight                      surges   slow%   medspd   race_s
    g3speed_pass_split_wild        7      18.1     53.1    103.7
    g3speed_wild2                 12      34.6     44.8    106.8

**Nearly twice the rescues, and the speed came out worse on both axes.**
`slow%` almost doubled and median speed fell 8.3 below the comfort band. More
surges is not more speed; on this pair it tracks a flight that was already
struggling, which is what a rescue rule firing more should look like — but it
means press count cannot be read as evidence the rule is working.

### "Falling" is not `is_falling`

That flight's review reads: *"speed rules are either bugged, because was
falling right in front of cp for long time with no glide speed, or dont
understand that its falling."*

Checked directly. Over the whole 106.8s race, `telem.is_falling` was true for
**0.7s**. The FALLING rule had essentially nothing to fire on, and the replay
confirms it fired twice. What the operator saw as falling, the telemetry
recorded as gliding slowly: 27.8s airborne below 35, which is `SLOW`'s
territory, and `SLOW` fired 11 times into it with 19.7s spent in `cooldown`.

So the report is right about the effect and the diagnosis has to move: the gap
is not a missing FALLING trigger, it is that a 1.5s cooldown on a rule firing
into a 27.8s slow stretch cannot hold speed up. Nothing here justifies widening
`is_falling`'s definition, which was the obvious first response.

### The charge budget bound for the first time

`g3_a005_wild` fired 12 surges and **ran the charge bar to zero — 8.7s at 0.000
charges**, with `min_charges` blocking the rule for 6.0s of it. Previous
flights never came close: 4.25, 4.125, 5.0, 5.0 minimum charges, and
`no charges` never once appeared in a replayed reason list.

`docs/RERUN_CARD.md` carded exactly this as the thing to watch — *"if a good
flight comes back with 15+ presses, `slow_rearm_s=8.0` is too aggressive and
that is the finding"*. The threshold was set at the wrong number: **at 12
presses the budget is already empty.** And it happened on the flight the
operator singled out as the new baseline, so the aggressive setting and the
best-reviewed flight are the same flight — which is the reason to re-tune
rather than revert. The operator's own note says the same: *"speed rules should
be retested and readjusted."*

### tau vs alpha: the one genuinely new signal, and it is confounded

The only unflown-configuration result of the round. `g3_a005_wild`'s review:
*"much better recoveries compared to bigger tau, much more reactive to
appearing ring. mine intuition for new baseline."*

`g3_a005_split` and `g3_pass_split` are as close to a controlled pair as this
project builds: same 18 columns, `history` 1, horizon 8, seed 0, stride 2, the
same 51,880 train chunks against the same 4,044 holdout chunks, the same
`density_lb050_p098_pk050_cur020_nex040` detection set, 8 epochs, same
`git_sha`, trained ten minutes apart. **Two knobs differ and they are coupled:**

    checkpoint       gate_alpha   gate_tau   gate columns
    g3_pass_split       0.10        0.30     @cur.recency:0.30, @nxt.recency:0.30
    g3_a005_split       0.05        0.10     @cur.recency:0.10, @nxt.recency:0.10

tau is not a live knob here — it is baked into the column *names*, so changing
it changes the vector the policy was trained on. The review credits tau; the
flight cannot separate tau from alpha. **Stated as a hypothesis, not a
result**: a shorter tau decays `@cur.recency` faster, so the sliding gate hands
pixels back to the policy sooner during a detection blackout, and "more
reactive to an appearing ring" is what that would look like from the cockpit.
Splitting it needs a third checkpoint holding alpha at 0.10 with tau at 0.10.

The offline metric has no opinion at all. Holdout RMSE is **1.5933 vs 1.5905**
— 0.2% apart, on identical holdout chunks, which is the cleanest possible
demonstration that the number the training script prints cannot rank these two
configurations. The reviews rank them without hesitation.

### The replay recovers what the manifest does not record

`manifest.json` carries `speed_rule: true|false` and **not `slow_rearm_s`**, so
the pre-fix and post-fix flights of this round are distinguishable only by
their timestamps relative to a code change. Same shape as the `ensemble_decay`
confound this project already paid for once.

It is recoverable this time, by accident rather than by design: the rule is
deterministic in recorded telemetry, so replaying `SpeedController` at each
setting and matching press counts identifies which was live.

    flight                      live            replay rearm=None   replay rearm=8.0
    g3speed_pass_split_wild     7 surge/2 asc   7 surge/3 asc       7 surge/3 asc
    g3_pass_split_h4_wild       7 surge/3 asc   7 surge/5 asc       13 surge/5 asc
    g3_pass_split_h4_wild2      2 surge         2 surge             6 surge
    g3_h4_rearm_wild            6 surge         6 surge             6 surge
    g3speed_wild2               12 surge/1 asc  10 surge/1 asc      13 surge/1 asc
    g3_a005_wild                12 surge/1 asc  10 surge/1 asc      12 surge/1 asc

Every pre-fix flight matches the `None` column on surges exactly and every
post-fix flight matches the 8.0 column within one. (Ascent counts run high in
replay because it does not model takeover, during which the live rule is
paused; `g3_pass_split_h4_wild` spent 11.4% of itself in takeover, which is
exactly the two missing ascents.) That the replay reproduces live firing this
closely is itself worth having — it means the offline sweep is a faithful
predictor of *how often* the rule fires, and remains silent, as designed, on
whether firing helps.

This works only because the config in question is a pure function of recorded
telemetry. It will not work for the next knob. `slow_rearm_s` belongs in the
manifest.

### The baseline is still n=1

`g3_pass_split` rule-off has flown **once**, at 87.0s / 5.5% / zero losses, and
that single flight is the denominator of every claim in this generation. It was
carded as flight 1 twice — `g3_pass_split_wild2` on `docs/WILD_FLIGHT_CARD.md`
and `g3_base_wild2` on `docs/RERUN_CARD.md`, both marked "fly this first,
worth more than the others combined" — and skipped both times in favour of the
new configurations. Neither episode directory exists.

Six flights were spent this round comparing against a number that has never
been repeated. The round produced one genuinely new signal (the alpha/tau pair,
confounded) and two rows that rank a DNF as the best flight of the day.

### Standing items from this round

- **`slow_rearm_s` is not in the manifest.** Flights are separable by timestamp
  only, and the next tuning pass makes that worse.
- **`41.2%` is still wrong in the code.** Corrected in both flight cards;
  `speed_control.py`'s `SLOW_REARM_S` comment and `live_chunked.py`'s
  `speed_status` docstring still carry it. Correct value 34.6%; the 46.0s is
  right, and nothing the comment concludes changes.
- **Takeover% needs an intervention-consistency caveat** wherever it is
  reported, and a hands-off flight needs marking as such in `review.txt`.
- **The charge budget is now a live constraint**, not a theoretical one. The
  rule needs a re-tune that accounts for 6 charges over ~100s, and `min_charges`
  at 1.0 blocking for 6.0s means the tuning target is press *spacing*, not
  press count.
- **The alpha/tau split needs a third checkpoint** (alpha 0.10, tau 0.10) before
  the review's tau attribution can be believed.
- **`g3_pass_split` rule-off still needs its second flight.** Third time carded.

## 2026-08-27 — the speed-test mode records

`run_speed_test` had no `record_dir` and no `EpisodeWriter`: the human flew,
the rule pressed, and nothing was kept. That blocked the next milestone —
fresh clean human runs flown *with* the rule active, to train the next policy
generation on — because those flights produced nothing reusable.

It now writes the same episode format every other recording path writes
(`frames.bin` / `ticks.jsonl` / `manifest.json`), with the same contract as
`run_chunked_policy_control`: lazy writer on the first recorded tick,
`record_on_arm` recording only while armed and ending the session on the F3
disarm, manifest returned at close. The UI's speed-test button reads the same
record field (and the same 'gen' button) as every other session, and its
`review.txt` prompt now fires like a real flight's.

What a recorded tick contains, which is the part that matters for training:
the human is the pilot, so `Action.dyaw`/`dpitch` are their raw
`sample_motion()` counts and `Action.source` says who pressed the ability —
`"human"` for the pilot's own press, `"speed_rule"` for the controller's.
Both actors are real here and, unlike the policy loop, they are not mutually
exclusive, so a tick where both press gives the rule the tick and carries the
human's press to the next one (~20ms of skew) rather than dropping it.

### `slow_rearm_s` is in the manifest now

Closes the standing item from the round above, where flights either side of a
threshold change were separable only by file timestamp and were recovered
only because that particular knob happens to be a pure function of recorded
telemetry. Both paths — the speed-test session and a policy flight with the
rule attached — now write `speed_config`, the whole `SpeedControlConfig` via
`dataclasses.asdict`, so the next knob cannot go missing the way this one did.

**Not verified in flight.** Written and tested offline only (round-trip
through `read_episode`, both press sources, arm gating, manifest contents);
nobody has flown it.

## 2026-08-27 — the dataset audit: `optimal` is the worst flying in the set

This started as a hunch with nothing behind it — *"i feel corruption error in
current dataset"* — and there is one. It is **semantic, not structural**:
nothing is malformed, nothing fails to load, no action is NaN. The pools are
mislabelled and the training filter never applied to most of the set.

Read the way this project reads results: the human `review.txt` notes are the
primary evidence and the numeric table is the cross-check, which is
`score_eval.py`'s own stated contract and the owner's standing instruction.
The audit's numbers exist to confirm or contradict what the notes already say.

### The section labels are inverted

The operator's own standard for reading a run: 2-10 ability presses is a good
pilot, 40-60 is someone who does not know the route. Counted over every
demonstration episode — a press being a transition out of `ability="none"`:

    section   episodes   presses/race   worst run
    optimal   run1-run5      30.4       run5 = 48
    dirty     run6-run20     17.2       run9  = 45
    clean     run21-run31     4.3       run30 =  9

**The section named `optimal` is the worst flying in the dataset**, by the
operator's own metric, and it is the section whose name says "imitate this".
`clean` is the only pool that lands inside the good-pilot band, and every run
in it does. `dirty`, the pool named as the bad one, flies twice as well as
`optimal`.

(Two bookkeeping notes: `dirty` is 13 episodes, not 15 — `run14` has neither a
plan row nor a directory, and `run15` is tagged `manual`, its own one-episode
section. `optimal` is 5 rows, of which 4 are in training; the fifth is `run5`,
and where it ended up is the next section but one.)

### 40.5% of the training set is data the rules say to exclude

Chunk composition of `g4_a010_t10` / `g3_pass_split` / `g3_a005_split` — all
three share one training set, 51,880 chunks over 93 episodes, computed by
resolving each episode against `course_plan.json`:

    clean     14566  28.1%      eval      14233  27.4%
    dirty     14503  28.0%      dagger     1597   3.1%
    optimal    4108   7.9%      manual     1250   2.4%
    control    1130   2.2%      takeover    493   1.0%

The rule for policy training is **clean and takeover only**. `eval`, `dagger`
and `takeover` are all human-correction data and all defensible under any
reading of "takeover" — `collect_samples` filters `require_source="human"`, so
what survives from a policy flight is exactly the frames the human took the
stick on. That leaves `dirty + optimal + manual + control` = **20,991 chunks,
40.5% of the training set**, as data that has no business being there. A
quarter of it is the worst flying in the set, and 7.9% of it is the worst of
the worst.

The checkpoint meta records `sections: ['clean']`. That field is the flag, not
the outcome, and reading it is how the set stayed unexamined this long.

### The mechanism: `--add-episodes` has no section filter

`--sections clean` filters `discover_episodes`, which globs `run*` and consults
the section map. The add-list appends straight past it:

    for name in args.add_episodes or []:
        p = args.episodes_root / name
        if not (p / "manifest.json").exists():
            raise SystemExit(f"--add-episodes: no episode at {p}")
        if p not in episodes:
            episodes.append(p)      # no section check

Existence is checked; section is not. And the `--holdout` loop immediately
below it appends by the same rule.

The arithmetic closes exactly. 98 episodes went in (93 train + 5 holdout). Of
those, **11 could have come through `--sections clean`** — `run21`-`run31`,
the only episodes that both match the `run*` glob and carry section `clean`.
The other 87 arrived through the two unfiltered doors: 83 in the recipe's
`--add-episodes` list, 4 more pulled in by `--holdout`. The `ev*`/`dag*`/
`eval*` names cannot reach `discover_episodes` at all — they do not match its
glob — so every one of them was always going to come through the add-list. The
`run1`-`run20` block, `run15` and `run_control` were *printed as skipped* by
the section filter and then re-appended by the next loop.

`--sections clean` created the impression that the set was clean. It only ever
governed one ninth of it.

### g4 inherited it, so the alpha/tau square is unresolved

The g4 recipe was built by reading `g3_pass_split`'s meta and passing its
episode list wholesale, deliberately, so the two generations would differ only
in perception. That worked: the episode lists are byte-identical, both 93
episodes, both 51,880 chunks, the same 5 holdout episodes, the same 4,044
holdout chunks. It also faithfully reproduced the contamination.

So `g4_a010_t10` carries the same 40.5%, and the alpha/tau comparison reported
earlier this session as a clean offline null — 1.5913 / 1.5933 / 1.5905 holdout
RMSE across the three, 0.2% apart — was measured on contaminated data on both
sides. **The alpha/tau square is recorded as unresolved, not settled.** Its
numbers are not wrong; they are unreadable, because 40% of the target
distribution being imitated is flying nobody wants imitated.

### The holdout is contaminated too

    run25, dag_frostland_flyover, ev3_facing_frostland,
    ev3_getany_frostland, run5

`run5` is the 48-press episode — the single worst-flown run in the entire
dataset — and it is in the holdout, which is the one place a bad episode
directly rewrites the score rather than merely diluting the training signal.
It got there through `--holdout`, the second unfiltered door.

Every offline `rmse`, `rmse_yaw`, `amp_yaw` and `commit` number quoted this
session was scored partly against data now classified unusable. That includes
every ranking the offline metric has produced this generation — which, to be
fair to it, it was already failing to produce; this is a second independent
reason not to believe it.

### A bad lookup, nearly reported as a catastrophe

An earlier pass of this audit reported **"93 of 93 training episodes are absent
from `course_plan.json`"** — which, if true, would have meant no episode in the
training set had a known course, section, or kind, and that every section
number in this entry was uncomputable. It was a bad lookup. The plan keys on
`run_hint`; the audit joined on a `name` field that does not exist in
`PlanEntry` and never has, so every lookup missed.

Corrected count: **0 of 98 absent.** Re-verified by joining on `run_hint`; the
only episode in the training list without a directory on disk is `run_control`
(see below), and it has a plan row.

Logged because it was one relay away from being reported to the operator as a
data catastrophe, in a session whose whole subject is a data problem — which is
exactly the state in which a false alarm is most likely to be believed.

### Structural health: fine, with one real defect

No NaN actions. No dead-stick runs. No frame/tick count mismatches. Telemetry
decodes across all 93. Whatever is wrong with this dataset, the recorder is not
it.

One episode has a real defect, and it is smaller than first reported.
`evalrr40_facing_vec256_wild_preserve`: 158 ticks, of which **11 carry
`seq = -1`**. The "10 duplicate seq values" and the "11 seq regressions" from
the first pass are not two problems — they are the same 11 sentinel ticks
counted two ways (10 repeats of one value; 11 non-increasing steps). One
defect, one cause: `seq` went unset. At 158 ticks the episode cannot contribute
more than ~75 chunks at horizon 8 / stride 2, and contributes 40. It is noise.

Across the 93 training episodes, 11 others have exactly one `seq` regression
each and no negative values — an off-by-one at a boundary, not a corruption.
`run5` in the holdout makes 12 over the audited 98.

**The sentinel is not historical.** Scanning every episode on disk rather than
only the audited ones, `g3_h4_rearm_wild` — the `slow_rearm_s` fix flight from
last night, written by today's code — has **9 ticks with `seq = -1`** out of
3,759. Every other episode with negative `seq` is the one above. Since `seq` is
the join key that survives compaction and is the only reason 1,387 labels were
recoverable in August, a recorder that emits `-1` under some condition is worth
finding before the next compaction pass, not after.

### `data/course_plan_gen5.json`

Written: **78 rows** — 60 `eval`, 11 `clean`, 6 `dagger`, 1 `takeover` —
dropping the 20 contaminated rows (13 `dirty`, 5 `optimal`, 1 `manual`, 1
`control`; 19 of them in the training set, plus `run5` in the holdout). Every
kept row has a directory on disk and carries the fields `load_plan()` reads.
It is a candidate plan, not the live one: nothing has been retrained against
it yet.

### Disk, and why the existing compaction tool cannot help

    /home                            100% full, 6.5 GiB free
    data/episodes                    1,537.7 GiB

    NOT-IN-PLAN   727.9 GiB   30 dirs     dagger      42.8 GiB    6
    eval          276.6 GiB   60 dirs     manual      15.3 GiB    1
    dirty         199.4 GiB   13 dirs     takeover     8.8 GiB    1
    clean         195.3 GiB   11 dirs
    optimal        71.6 GiB    5 dirs

The 30 not-in-plan directories are the recent flights, and at 728 GiB they are
half the disk. `optimal` + `dirty` — the 18 episodes just classified unusable —
are 271 GiB, and the obvious move is to compact them.

**It does not work with the existing tool.** Dry run over all 18:
`2348 -> 2348 frames (100.0%), 1 segments`, every one, freeing nothing. The
cause is in `compact_takeover.py` by design: it keeps contiguous runs of
`source="human"` ticks, and in a *human demonstration* every tick is
`source="human"`, so the whole episode is one run. Its own `--all-takeover`
selector even refuses these episodes explicitly, requiring `{"human",
"policy"} <= srcs`, with the comment that a pure demonstration *"must not be
touched — every frame of it is training data"*. That comment was correct when
it was written and is now false for these 18.

What is wanted is a keep-only-labelled-frames mode. The tool's label handling
is *additive protection* — labelled frames are added to the takeover spans, so
they can only ever grow the kept set. Census over the 18: **2,327 labelled
frames of 47,114 = 4.94%**, so a labels-only mode with a small pad frees on the
order of 95% of 271 GiB. A separate agent is building it.

### The labels-only mode has to read both label stores

Found while doing that census, and it is a trap with a body count already.
The 2,327 labelled frames are a **union of two stores**:

    data/labels/hybrid/ring_bboxes.json    945 frames in these 18 episodes
    data/labels/mvp/ring_bboxes.json     1,382 frames NOT in the hybrid store

`compact_takeover.py --labels` defaults to the hybrid store alone. Run
labels-only compaction on `optimal`/`dirty` with that default and it protects
945 frames and discards **1,382 hand-made labels** — 59% of the labels in the
episodes being compacted — because the mvp pipeline's labels live in the mvp
stage's store and these are mvp-era episodes.

This is the renumbering trap live again in a new form. Compaction renumbers
frames; labels key on `frame_idx`; a pass on 2026-08-26 destroyed 118 labels
and moved 196 more, and 1,387 of 1,505 were recovered only because a label also
carries `seq`. The fix that came out of that incident protects the labels the
tool is *told about*. Pointing it at one store when two exist reproduces the
incident exactly, with the recovery path intact but the same cleanup bill.

### The dataset strategy that came out of it

Two training arms, as specified: **(1) new data only**, no old takeover data at
all; **(2) the g4 dataset augmented with all the new data**.

Recording plan: **3 courses — wild, river, vakthros — 3 flights each, two
`clean-optimal` and one `clean-bad`.** The bad run deliberately fails each
checkpoint the way the policy is expected to fail it, then recovers, so the
correction is demonstrated at the place the policy actually needs it. All nine
flown with the speed rule active, so the demonstrations match the regime the
policy flies in. LMB held marks the recovery frames.

`clean-optimal` and `clean-bad` already exist in
`mountnav.recorder.plan.SECTIONS` and `--sections` selects on them with no code
change. One naming constraint that follows from the mechanism above:
`discover_episodes` globs `run*`, so a new recording named anything else can
only enter training through the unfiltered `--add-episodes` door. Name them
`run32`+ and the filter is real for the first time.

**Assessment on arm 2, for the record.** As stated it keeps the contaminated
40.5% at full weight and adds the new data on top. If arm 1 wins, the result is
uninterpretable: it will not be separable whether augmenting with old data is
wrong, or whether *that particular* old data is poisoned. A **third arm —
`--sections clean` alone, i.e. the g4 set with `run1`-`run20`, `run15` and
`run_control` dropped, plus the new data** — separates those two hypotheses at
no extra cost beyond one training run, because the chunks already exist and
nothing needs re-detecting. Recommended, not decided.

### Standing items from this audit

- **`--add-episodes` and `--holdout` do not consult the section map.** The fix
  is either a section check at append time or a printed composition summary
  before training starts; the second is cheaper and catches every future
  variant of this.
- **Training meta should record the section composition of the resolved
  episode list**, not just the `--sections` flag. `sections: ['clean']` on a
  set that is 40.5% not-clean is the field that hid this.
- **The alpha/tau square is unresolved**, and stays unresolved until it is
  re-run on a plan that means what it says.
- **`run5` must leave the holdout.** A 48-press episode cannot be the thing
  models are scored against.
- **`seq = -1` is still being emitted** by the current recorder — 9 ticks in
  last night's `g3_h4_rearm_wild`. Find it before the next compaction pass
  depends on `seq` again.
- **Labels-only compaction must union both label stores.** Default
  `--labels` covers 41% of the labels in the episodes it would compact.
- **`run_control` is in g4's training list and in `course_plan.json` (2,814
  frames, 1,130 chunks) but has no directory on disk** as of this scan, and
  the episode total is ~16 GiB below the figure measured at the start of the
  audit. Consistent with the compaction pass running concurrently; re-check
  when it finishes rather than treating it as a finding.

## 2026-08-27 — Labels-only compaction: 18 retired demonstrations, 257.6 GiB freed

Disk was at 100% (6.5 GiB free of 2.6 TiB). The 18 contaminated human
demonstrations (`run1`-`run5` = `optimal`, `run6`-`run13`/`run16`-`run20` =
`dirty`; 30.4 and 17.2 ability-presses per race against 4.3 for the clean runs)
were retired from policy training and kept **only for their labels**.

`compact_takeover.py` could not do it, and the reason is structural rather than
a bug: it keeps takeover runs, derived from `source="human"` ticks, and in a
human demonstration *every* tick is `source="human"`. All 18 reported
`2348 -> 2348 frames (100.0%), 1 segments`. Its label handling is *additive
protection* — takeover runs **plus** labelled frames — so no combination of
existing flags keeps only the labels.

**New `--mode labels-only`.** Keeps the labelled frames and nothing else, with
`--label-pad` defaulting to **0** in that mode. The justification for 0 is that
the padding in takeover mode exists for *chunks* — feature state, `age_s`
re-establishment, `max_gap_s` — and a retired episode yields no chunks. It is a
bag of labelled stills now.

| | frames | kept | on disk |
|---|---|---|---|
| 18 episodes | 47,114 | **2,327 (4.94%)** | 270.97 GiB -> **13.38 GiB** |

**257.59 GiB freed**, measured with `du -sb` before and after. Wall time 60 s —
the memmap only pages in the frames that are kept, so the pass reads ~14 GB,
not 291. Free space 6.5 GiB -> 196 GiB.

### The renumbering trap, closed at both ends

Compaction renumbers frames and a label keys on `frame_idx`, which is how
2026-08-26 destroyed 118 labels. Two live hazards were caught before the
destructive pass, both flagged by the concurrent audit and both verified here
rather than taken on trust:

**The label census is a union of stores.** `run1`-`run20` are MVP-era
recordings, so 1,361 of their 2,327 labelled frames live in
`mvp/ring_bboxes.json` and only 945 in the hybrid store that `--labels`
defaulted to. Running the old default would have discarded 1,382 labels — the
2026-08-26 incident at twelve times the scale. `--labels` is now repeatable and
defaults to **all three** stores (`hybrid/ring_bboxes`, `mvp/ring_bboxes`,
`mvp/ring_labels`), unioned per episode.

**`seq = -1` is not a join key.** The decoder's "unknown" sentinel repeats
within an episode (11 ticks in `evalrr40_facing_vec256_wild_preserve`, 9 in
`g3_h4_rearm_wild`), so joining on it would let those frames collide and take
each other's labels. Rule chosen: **refuse, never guess.** `seq_index` skips
`-1` entirely, a label row carrying it is reported as unjoinable and aborts the
run. Audited: **no label row in any store carries `seq = -1` or a null `seq`**,
and none of the 18 episodes had a single `seq = -1` tick — the hazard was real
but unrealized.

After compaction all three stores were remapped on `seq` and verified
independently of the tool that wrote them:

| store | rows before | rows after | rows on the 18 | seq/frame_idx mismatches |
|---|---|---|---|---|
| `hybrid/ring_bboxes.json` | 1,387 | 1,387 | 945 | 0 |
| `mvp/ring_bboxes.json` | 1,582 | 1,582 | 1,361 | 0 |
| `mvp/ring_labels.json` | 50 | 50 | 50 | 0 |

The `(episode, seq)` identity set is byte-identical before and after, and for
every one of the 18, unique labelled seqs == `manifest.n_frames` — every
surviving frame is a labelled frame and every label found its frame.
`--remap-only` re-runs the join and is a no-op (0 moved, 2,356 already correct),
which is also the repair path for an interrupted run.

Safety, given the disk state: one episode at a time, output verified
(`manifest.n_frames`, `frames.bin` byte size, tick count, every labelled seq
present) **before** the original becomes unreachable, and the in-place commit is
two atomic renames through `<name>_old` rather than a write over the original,
so an interruption leaves the episode either fully compacted or untouched.

### The 5 uncompacted takeover-class evals: nothing to do

Investigated before applying anything, as the 100%/1-segment reports demanded.

**4 of the 5 were already compacted.** `eval_r40_riverrapids`,
`eval_r40_vakthros`, `eval_r60_riverrapids`, `eval_r60_vakthros` all carry
`compacted_from`/`compacted_segments`/`compacted_pad: 10` in their manifests and
have the `policy_full.jsonl` + `review.txt` pair that only a compaction pass
writes. They report 100% because they have already been reduced to their
takeover runs; re-running is a genuine no-op. Only the `compacted` flag in
`course_plan.json` was stale — and `n_frames` with it (4352/4515/4540/4422
against manifests of 1115/641/1507/780). Both corrected.

**`eval_dag_mix_d10_1` reporting `310 -> 0` is correct, not a detection bug.**
It is a **6.9-second** flight, 310 ticks, `source="policy"` and
`state="POLICY_CHUNKED"` on every one — no human intervention at all, so there
is no takeover run to keep. `plan.py` already records that compaction is *lossy*
for `kind: eval` because it discards the pixels of policy-driven frames; here
that would be 100% of them. The tool's `not segs` guard returns before writing,
so it was already safe, and it stays uncompacted at 1.9 GiB.

### `run_control`

**It had no directory on disk before this session's compaction started** — the
plan row pointed at nothing. That was not this pass: it was verified absent
before the job launched, and the pass freed 257.6 GiB, not 16. The ~16 GiB gap
the audit measured is therefore still unexplained by anything here.

The `course_plan.json` row is now deleted (98 -> 97 rows). Not deleted, and
flagged for a decision rather than destroyed unasked, because none of it is
regenerable once the episode is gone (~333 MB, and disk is no longer the
constraint):

- `data/frame_cache/144x256/run_control.{npy,json}` (311 MB) — the only
  surviving pixels of `run_control`, at 144x256.
- 2 label rows in the frozen `mvp/ring_bboxes.json`, and the matching
  `data/yolo/{images,labels}/train/run_control_{22,188}.*`. Left in place:
  deleting rows from the mvp store changes a set kept to reproduce published
  numbers.
- `policy_cache`, `observations`, 3 `detections` variants, `targets`.

### Derived caches after a renumbering, checked

The same trap one level out. `detections.jsonl` and `observations.jsonl` are
**keyed on `seq`** and so survive compaction intact — `read_detection_rows`
documents exactly why. The two positional ones both self-invalidate:
`load_frame_cache` compares `meta.n_frames` to `manifest.n_frames` and returns
`None`, and `build_base_matrix` raises on `len(ticks) != len(cache_rows)`. So
the 18 stale `frame_cache`/`policy_cache` entries are inert rather than
misleading. `frame_cache` is left in place as the last 144x256 record of the
discarded frames.

Suite: **953 passed**, up from 941 — 12 new tests covering labels-only
segmentation, the `seq` remap (a label follows its frame; the row count cannot
change; idempotency; a dropped labelled frame is reported, never re-pointed),
the `-1` sentinel, the store union, and one end-to-end compaction that asserts
each label still lands on the pixel data it was drawn on.

**Closes the standing items** "labels-only compaction must union both label
stores" and "`run_control` … re-check when it finishes". `seq = -1` is still
being emitted by the recorder — now defused at the compaction end, but not
fixed at the source.

## 2026-08-27 — the gen5 rebuild: nine runs in ninety minutes, and an offline ranking that reproduced itself

The audit above ended with a dataset that could not be trusted and a strategy
for replacing it. This is the replacement, built between ~02:00 and ~03:40:
**nine fresh human runs, three courses, a rebuilt caching path, a holdout that
does not leak, a guard that cannot be bypassed, and three policies** — all
under a `*_gen5` alias so nothing collides with what it supersedes.

Everything below is re-derived from the artifacts on disk rather than from the
session's own printouts, and where the two disagree the disk wins; those
disagreements are called out in place.

### The dataset

3 courses x 3 runs (2 `clean-optimal`, 1 `clean-bad`), speed rule active on
all nine, LMB held to mark recovery frames on the bad runs.

    episode          ticks   Hz    rule presses          LMB held         chunks
    g5_wild_opt1      1888  43.7   ascent1               0                  934
    g5_wild_opt2      1819  40.4   ascent1               10 (1 hold)        901
    g5_wild_bad1      2918  40.9   ascent2 surge6         1449 (26 holds)  1419
    g5_river_opt1     2441  43.4   ascent1 surge1        0                 1207
    g5_river_opt2     2221  43.8   ascent1 surge1        0                 1099
    g5_river_bad1     4104  44.9   ascent7 surge8 whirl4  2150 (20 holds)  1968
    g5_vak_opt1       3057  45.7   ascent1 surge2        0                 1516
    g5_vak_opt2       3019  45.2   ascent1 surge2        0                 1496
    g5_vak_bad1       4116  46.0   ascent2 surge8         1411 (12 holds)  2009

**25,583 frames.** Every episode: `frames.bin` byte size == `n_frames` x
frame_shape, ticks == `n_frames` == `manifest.n_frames`, `decode_failures: 0`,
`dropped_tick_fraction: 0.0`, `speed_config` present, `in_race` true on the
first tick and false on the last with exactly one transition. Every ability
press in the set came from `source="speed_rule"`; **the humans pressed nothing
themselves on any of the nine**, which is the cleanest possible reading of the
2-10 presses/race standard the audit used — the rule is the only actor.

Two bookkeeping gaps, neither harmful: the `course_plan_gen5.json` rows for
the nine still carry `n_frames: 0`, and **no `review.txt` exists for any of
them** (see the last standing item).

### The `clean-bad` design worked live, and it is bigger than the flight card says

`TAKEOVER` state on 1449/2918 (wild), 1411/4116 (vak) and **2150/4104
(river)** ticks, in 26 / 12 / 20 discrete holds, longest 4.1 s / 4.3 s /
**7.6 s**, with RMB at 99.9-100% throughout — so the holds are deliberate
recovery marking and not camera panning, which is the mechanism's whole
premise and had **zero live verification before tonight**.

`docs/G5_FLIGHT_CARD.md` states 2,860 marked recovery ticks. That is wild plus
vakthros; the true figure over the three bad runs is **5,010** (5,020 counting
a stray 10-tick, 0.25 s hold in `g5_wild_opt2`, the one accidental tap in the
optimal pool). River is the largest single contributor and was left out.
The card's prediction section is not edited; the correction is recorded here.

### Detection: better on wild and river, worse on vakthros

Current/next present-rate over the emitted variant
`density_lb050_p098_pk050_cur020_nex040`, whose `cur020/nex040` floors are the
same "mid" floors that produced the 66.1% clean-demo baseline on 2026-08-26,
so the comparison is like-for-like:

    course        frames   current   next
    wild            6625     70.6%   34.0%
    river           8766     72.1%   28.2%
    vakthros       10192     60.8%   23.3%
    wild+river     15391     71.4%   30.7%
    ALL NINE       25583     67.2%   27.8%

**The 71.4% / 30.7% headline is wild+river only** — 15,391 of 25,583 frames,
measured before vakthros was emitted. Over the whole set it is **67.2% /
27.8%**, barely above the 66.1% it is being compared to, and **vakthros reads
*below* the old baseline** at 60.8%, with `g5_vak_opt2` the worst episode in
the set at 50.4% current. So "the fresh recordings read better than the data
the detector was tuned on" is true of two courses and false of the third, and
the third is the one contributing the most frames. Any blackout prediction
made from 71.4% is a wild/river prediction.

#### Correction (2026-08-27, post-flight): the baseline above is the wrong set, and gen5 is WORSE, not "barely above"

The paragraph above is **not edited** — the rule is that the log records what
was claimed as well as what is true. But the comparison it makes is wrong on
the baseline side, and the conclusion flips.

**66.1% was measured over ALL human runs, `run1`–`run31`.** That set no longer
exists as a training input: the audit retained only the `clean` section,
`run21`–`run31`. Comparing gen5 against a baseline that includes 19 episodes
the project *threw away* measures nothing anyone can act on. Re-derived from
`data/detections/hybrid/density_lb050_p098_pk050_cur020_nex040/`, same variant,
same `cur020/nex040` floors:

    set                                    eps   frames   current    next
    all human runs (run1-run31, no run14)   30    83732     66.7%   21.5%   <- what 66.1% was
    RETAINED clean (run21-run31)            11    33960     68.4%   21.4%   <- the baseline that matters
    gen5, all nine (data/detections_gen5)    9    25583     67.2%   27.8%

(The original 66.1% re-derives to **66.7%**; the 0.6pp gap is unexplained and
the old number is not reproducible from what is on disk. It does not change
anything below — both figures are for a set that is no longer the baseline.)

**Against the data actually still in the training set, gen5 is 1.2pp WORSE on
current-ring detection** — 67.2% against 68.4% — not better and not at parity.
So the framing above ("barely above", and "the fresh recordings read better
than the data the detector was tuned on" being *true of two courses*) is
**unsupported**: wild (70.6%) and river (72.1%) clear the retained baseline by
2–4pp, vakthros (60.8%, and 50.4% on `g5_vak_opt2`) misses it by 7.6pp, and
the weighted result is a net regression because vakthros carries 40% of the
frames. Any claim that gen5 footage is *sharper to the detector* should be
struck; the honest one is that it is **cleaner in provenance and slightly
harder to see**.

The one real gain is `next`: **27.8% against 21.4%**, +6.4pp, and that holds
against either baseline. It is the second ring that improved, not the first.

`n_sentinel_seq: 0` on all nine — the `seq = -1` emission that has been a
standing item since the audit **did not recur in this generation**. It is not
fixed at the source; it simply did not fire.

### Three models, one gate apart, and the ordering that reproduced itself

11,023 train / 1,430 holdout chunks each, identical but for the gate:

    model         alpha  tau     rmse  amp_yaw  cmp_yaw
    g5_pass        0.10  0.30  0.7303   0.4396    6.245
    g5_a005        0.05  0.10  0.7322   0.4450    6.283
    g5_a010t10     0.10  0.10  0.7319   0.4474    6.272
    repeat_prev                0.6741   0.9771    5.763
    zero                       0.8529   0.0000    7.991

**All three within 0.26% on rmse — offline cannot separate them, exactly as on
the contaminated set** (which spread 0.18%). And `amp_yaw` orders them
**identically to the contaminated round**: a010t10 (0.4474 / 0.3487) > a005
(0.4450 / 0.3364) > pass (0.4396 / 0.3306). The contamination did not change
the offline ranking.

That is the finding worth stating plainly. This same ordering was measured
before, acted on, and **ranked backwards live**: `g4_a010_t10` had the best
offline `amp_yaw` of the three and the worst flight — 121.6 s and **8.5%
takeover** (449 of 5,278 armed ticks in `g4_t10_wild/policy_full.jsonl`)
against the 105.3 s / 5.8% rule-on baseline in `docs/G4_TEST_CARD.md`. Clean
data reproduces the ordering without redeeming it, so **the offline metric
cannot be used to pick between these three**; the round is settled by flying,
and the bet is registered in `docs/G5_FLIGHT_CARD.md`.

`amp_yaw` ~0.44 here against ~0.33 on the old generation is **not** an
improvement claim: the holdouts differ (segment vs episode) over different
data. `repeat_prev` still beats every trained model on rmse (0.6741) and still
does so by predicting the previous action, which is why rmse was never the
metric.

### Contiguous-segment holdout, with a purge

The first instinct was a random-frame holdout. It leaks badly here: at
`horizon=8, stride=2` consecutive chunks share 6 of their 8 ticks, so a random
holdout chunk has near-twins in training and the score measures memorisation.

Built instead: a **contiguous middle slice per `clean-optimal` episode**, purge
width `horizon + target_shift` = **9 ticks** derived from `extract_chunks`'s
own footprint rather than assumed, disjointness tested on chunk *footprints*
rather than start indices. 16 chunks purged per eligible episode, 96 total;
`clean-bad` episodes are ineligible and contribute wholly to training. The
checkpoint records the span, the purge and the per-episode split
(`segment_spans`, `segment_achieved: True`).

**All three courses are now both trained on and scored** — six holdout
segments, 187-303 chunks each. The old holdout measured one course.

`fit_normalization` was fitting statistics over the held-out span; it now
takes `exclude` and drops each episode's holdout span before fitting.

### The composition guard: one door, checked last

`scripts/gen5/train_policy_gen5.py` + `src/mountnav/policy/training_gen5.py`.
All three doors (`discover`, `--add-episodes`, `--holdout`) assemble a union
and **the section check runs last over that union**, so no door can bypass it
and a fourth door is covered by construction. `select_episodes` is the only
producer of `EpisodeRef`, and everything downstream takes `EpisodeRef` rather
than `Path`, so an unvalidated path cannot reach chunk extraction through a
helper somebody adds later. A missing plan raises rather than defaulting every
episode to section `unknown`.

Verified by running it, not by reading it:

    --holdout run5              -> exit 1, "REFUSING TO TRAIN"
    --add-episodes g3speed_wild2 -> exit 1

One wrinkle worth knowing: `run5` is refused as section **`unknown`**, not as
`optimal` — its plan row was dropped from `course_plan_gen5.json`, so the
refusal is correct but the printed reason is "no row", not "wrong section".
Both refusals are right; only one of them names the real problem.

The checkpoint now carries `train_composition` / `holdout_composition` /
`train_episodes` / `holdout_episodes` with the door each episode came through
— which closes the audit's "training meta should record the resolved
composition, not the flag" item.

### Caching: incremental, course-batched, and why the frame cache could not be reused

`scripts/gen5/observe_gen5.py` / `emit_gen5.py` / `gen5_common.py` — resumable,
one course batch at a time, raw stage-2 store kept so any future threshold is
re-derivable without a GPU. Observation directory timestamps corroborate the
throughput: 14-16 ms/frame across the three batches (vak_bad1 4,116 frames in
60 s = 14.6 ms; river_bad1 4,104 in 57 s = 13.9 ms), against ~17 ms/frame on
the 2026-08-26 full-cache pass. The gain is a background prefetch thread
overlapping the 6 MB memmap reads with GPU work (`--prefetch 0` to disable).

**The 144x256 frame cache cannot be reused for perception**, and this is worth
writing down because the temptation is obvious: it is 144x256 because that is
the *policy's* input. YOLO runs at imgsz 640 and DINOv2 extracts patches at
252x448, so feeding upscaled frames would change every box and every patch
score in the store. The *technique* transferred; the file did not. The
docstring of `observe_gen5.py` now says so.

Frame cache for the nine: **147.1 GiB of raw frames -> 2.63 GiB**, 55.8x,
which is exactly the pixel ratio (1072x1920 / 144x256) and not a compression
claim.

### Bugs worth recording

**A recording landed under the wrong identity.** Fill-next-from-plan offered
`g5_wild_opt2`; the operator wanted `g5_wild_bad1`, changed section and mount
but not `out`; **22 GiB recorded into a directory whose manifest disagreed with
its name**, and the plan row silently rewritten to match. Root cause: Fill only
ever offered the *first* unrecorded row, so reaching any other planned run
required hand-editing the form, which is exactly the edit that desynchronises
`out`. Three fixes, all in `mountnav.recorder`:

- `reconcile_form_with_plan` — the typed fields win. If they uniquely identify
  one other planned, unrecorded run, `out` is re-pointed at it and says so; if
  they match nothing, several things, or something already recorded, it
  **refuses**, naming every disagreeing field and what each side holds. Never a
  guess.
- `_add_to_plan_if_new` no longer rewrites an existing row.
- `unrecorded_entries` returns the whole pending list, so Fill **cycles** and
  shows its position ("2/7"); filling a form creates no directory, so the head
  alone was the same row forever.

All nine manifests now agree with their plan rows on course, mount and section.

**A third variant of the same class**: one run recorded into
`data/episodes/run32` — the default next-run-number — because `out` was never
pointed at the plan's `run_hint`. Recovered by rename; the manifest identity
was already correct, so nothing was lost. No `run32` remains on disk.

**`seq` wraps at 65535.** `g5_vak_bad1` contains a clean `65533 -> 0` descent
and **so does `g5_river_opt2`** (the brief for this entry named only one); both
are fully unique — 4,116 and 2,221 distinct seqs. Four of the 30 flights
compacted tonight also wrap (`g2_a005t10_glide2_wild`, `g2_pass_h4_wild`,
`g2_tau10_vakthros`, `g3_a005_wild2`), not six. **Anything that assumes `seq`
is globally monotonic within an episode is wrong**: it is an equality key, not
an ordering.

**The stride-2 chunk-count equality check is not a valid compaction
invariant.** `extract_chunks` steps a positional grid, so renumbering shifts
parity and counts drift +/-1-4 in either direction with nothing lost. The
correct form is a stride-1 chunk identity keyed on `seq`, comparing target and
`prev_action` bytes.

### Disk and suite

Two compaction passes ran tonight, 48 episodes between them:

    30 planless policy flights, takeover mode   727.9 -> 191.0 GiB   3.81x
    18 retired demonstrations, labels-only      270.9 ->  13.4 GiB   4.94% kept
                                                        794.5 GiB freed

The takeover figure is re-derived here (`du -sb` over the 30 directories that
carry `compacted_mode: takeover` with tonight's mtime, against the audit's
727.9 GiB census); the labels-only figure is the one measured in the entry
above. `data/episodes` now stands at **890.3 GiB** and `/home` at 481 GiB free
— the nine new recordings put 147.1 GiB back on disk immediately, which is
most of the difference between the freed total and the space actually gained.

Suite **953 -> 1057 passing** (941 at the start of the session, 953 after the
compaction entry above). Runtime fell from ~130 s to **47 s measured here** —
the cost was two `update_idletasks()` calls in Tk fixtures, not stale tests,
and **nothing was retired**.

### Standing items

- **No `review.txt` was written for any of the nine recordings.** This
  project's stated method reads the operator's notes as primary evidence and
  the numbers as cross-check; for the dataset the next generation is built on,
  the primary evidence does not exist. The prompt was wired into the
  speed-test session on 2026-08-27 (entry above) and did not produce files
  here. Worth a retrospective note per run while the flights are still
  remembered, and worth finding out why the prompt did not fire.
- **Vakthros detection is below the old baseline** (60.8% current, and 50.4%
  on `g5_vak_opt2`). Three of the nine episodes and 40% of the frames are the
  weakest perception in the set, and vakthros chunks are 4,387 of 11,023
  training chunks — 39.8%. If gen5 flies badly, this is a candidate cause that has
  nothing to do with the gate.
- **`n_frames: 0` on all nine `course_plan_gen5.json` rows.** Cosmetic now,
  the kind of thing that becomes a bad join later.
- **`seq = -1` is still unfixed at the recorder**, merely absent from this
  generation.
- **The offline metric still cannot rank these models**, and has now been
  wrong once in a way clean data did not repair. Until a flight says
  otherwise, `amp_yaw` is a description, not a ranking.

---

## 2026-08-27 — the gen5 flights: the deliberate-failure runs cost commitment, and removing them cost recovery

Five flights on wild between 03:47 and 04:04, all chunked, `ensemble_decay`
0.3, speed rule on. The round was meant to settle the τ bet registered in
`docs/G5_FLIGHT_CARD.md`. It settled that, and then a control flight nobody had
planned settled something larger: **the `clean-bad` runs are half the training
set and the wrong half of them is teaching the policy not to commit.**

### The round

    flight                    policy          race_s   tko%  yawrev/s  |yaw|  commit  slow%  medspd  loss P/H
    g5f_pass_wild             g5_pass          133.6   10.5     0.85   18.89    22.2   25.7    48.0    2/0
    g5f_t10_wild              g5_a010t10        19.8†  29.3     0.71   17.05    23.9   32.2    51.0    1/0
    g5f_t10_wild2             g5_a010t10        95.7   12.7     1.03   17.22    16.7    6.3    52.1    0/1
    g5f_a005_wild             g5_a005           91.7   34.2     0.84   14.17    16.9   21.7    60.6    0/3
    g5_optonly_wild           g5_optonly        64.7   17.9     0.64   21.18    33.2    4.2    63.3    0/0
    -- reference, pre-compaction figures from the 01:00 entry --
    g3speed_pass_split_wild   g3_pass_split    103.7    5.9     0.72   30.23    41.8   18.1    53.1    3/0
    g3speed_wild2             g3_pass_split    106.8    5.7     0.75   20.80    27.7   34.6    44.8    2/0

† DNF. The review says so outright: *"need rerun, failed badly, tried to avoid
ground, hit a waterfall"*. Its 23.9 commit is not a flight result and is
excluded from every mean below.

**The gen3 rows must be taken from the 01:00 entry, not re-measured.** Both
episodes were compacted later that night, and running `score_eval.py` on them
now prints 81.4 s / 60.8 s, `slow%` 38.7 / 39.5, `medspd` 59.4 / 40.8 and
losses 1/0 and 0/1 — **every telemetry column is a compaction artifact**, and
the race clock is the worst of them: compaction keeps takeover runs, so the
first kept tick of `g3speed_pass_split_wild` already reads `race_time` 22.9.
The 81.4 s is the span between surviving endpoints of a 103.7 s race.

The command-stream columns are the exception and this round demonstrates why
`policy_full.jsonl` exists: `yawrev/s`, `|yaw|` and `commit` re-measure today
as 0.72 / 30.23 / 41.8 and 0.75 / 20.80 / 27.7 — **identical to the
pre-compaction figures, to the last digit**. The preservation works; the
warning `score_eval.py` prints names only `slow%`, `medspd` and losses, and it
should name `race_s` too.

**Whether any of the other four finished is not recorded anywhere.**
Not because a signal came back empty — because there is no signal. Two of the
three places one might look are dead by construction, and citing their zeroes
as if they were measurements (as an earlier draft of this entry did) dresses an
absence up as evidence:

- **`telem.ring_index` is a placeholder the addon never populates.** It holds a
  slot in the strip layout and always decodes 0. It is not "0 on these
  flights"; it is 0 everywhere, always, and reading it is reading nothing.
  Already stated in the 2026-08-26 entry and PROJECT.md §7 V9 — restated here
  only because it was briefly mistaken for a finding.
- **The review template's structured fields are vestigial.** `gates_cleared`,
  `gates_missed`, `yaw_aggression`, `close_range` and the rest are half-dead:
  **only the free-text note is written and only the free text is used.** Their
  blankness across all six reviews carries no information either.

So
`g5_optonly_wild`'s 64.7 s — 40 s under the 105 s wild baseline, with zero
flight losses and 17.9% of the stick in the operator's hands — is exactly the
shape of the row the 01:00 entry warns about, and nothing on disk can say
whether it is the fastest wild race on record or a truncated one. Its
rate metrics (`commit`, `yawrev/s`, `|yaw|`) are unaffected either way, and
they are the ones this entry rests on.

### The verdict arrived before the numbers, and the numbers matched it

Written into `review.txt` before any of the above was computed:

> *"gen3 was times better in general performace. gen5 has great tendancies
> behaviurs and lacks execution and commitment of them."*

That maps onto one column. `commit` — mean |yaw| per change of mind — is
**34.8 for gen3 and 18.6 for the three finished bad-data gen5 flights, a 46%
drop**; `|yaw|` falls 25.5 → 16.8. (Counting the DNF's 23.9 gives 19.9 and a
43% drop; the DNF is not a flight, so 46% is the figure.) Two of the three
per-flight reviews say the same thing in words without having seen a column:
*"good recovery tendency, yet doesn't commit enough"* and *"good tendancies in
behaviour with not enough of commitment"*.

The caveat on the baseline: gen3's 34.8 is two flights of **one** model whose
own commit spread is 41.8 vs 27.7 — a 34% gap flight to flight. The gen5 drop
is larger than that spread on all three flights, which is why it survives, but
the comparison is a two-sample mean and should be written as one.

### The cause: 6,128 frames of deliberately flying wrong with the ring in view

`clean-bad` is **5,396 of `g5_pass`'s 11,023 training chunks — 49%**. Split by
the LMB takeover mark, from the tick files:

    bad run          ticks   TAKEOVER (LMB)   VISIBLE (no LMB)
    g5_wild_bad1      2918        1449             1469
    g5_river_bad1     4104        2150             1954
    g5_vak_bad1       4116        1411             2705
    TOTAL            11138        5010             6128

**6,128 ticks — 55% of the bad runs, 24% of every frame in the dataset — carry
state `VISIBLE`.** That is the operator flying deliberately wrong with the ring
on screen, and behaviour cloning cannot know those frames are ironic: in the
same visual state the six optimal runs say "turn toward the ring" and these say
"don't". Averaged over a training set where they are a quarter of the frames,
that is a hedge, and a hedged yaw command is exactly what a 46% commit drop
looks like from the cockpit.

The operator reached this independently and put a number on the confidence:
*"i think self recorded failed runs were bad idea, it's against design as well,
not 100% on it, but probably 70%"*.

**"Against design" is literally true, and the mechanism is worth writing down.**
`docs/DAGGER_PROTOCOL.md` already says the filter is `require_source="human"`,
and that a takeover recording therefore "contributes **only** its takeover
stretches". That holds because in a *policy-flown* recording the entry frames
belong to the policy — `source="policy"` — and are dropped for free. The
`clean-bad` runs broke the coincidence: they are human-flown end to end
(`source="human"` on 2,910 / 4,085 / 4,106 ticks, the remainder `speed_rule`),
so the source filter passes the entry frames straight through. The protocol's
guarantee was never a takeover filter; it was a source filter that happened to
coincide with one, and `clean-bad` is the first dataset where it does not.

### The control, and the tradeoff it exposed

`g5_optonly`: identical in every respect to `g5_pass` — α=0.10, τ=0.30, same
18-column vector, same detection set, same segment holdout of 1,430 chunks —
differing only in `--sections clean-optimal`, so 5,627 training chunks instead
of 11,023. Trained 04:00:26, flown 04:04:02, four minutes after `g5_a005`
turned in the worst flight of the round.

- **`commit` 18.6 → 33.2**, essentially gen3's 34.8, from deleting data.
- Lowest `yawrev/s` of any flight in the round (0.64), lowest `slow%` (4.2),
  highest `medspd` (63.3), and the only zero-loss row — against gen3's real 3
  and 2 policy losses.
- **And takeover rose to 17.9%**, three times gen3's 5.8%. The review:
  *"better than other gen5, worse than gen3, pretty sure recovery can't happen
  here"* — with no bad-run data at all, there is nothing to learn correction
  from.

So one experiment separates two failure modes that were confounded all night:

1. the bad runs' **`VISIBLE` frames destroy commitment**;
2. removing the bad runs entirely destroys **recovery**.

Note the symmetry with the failure mode `DAGGER_PROTOCOL.md` already names.
Its "distribution collapse" is recovery-only training producing a model that
has forgotten how to race. `g5_optonly` is the mirror: optimal-only training
producing a model that races and cannot recover. Both halves of that document's
warning have now been observed, one per side.

### The fix that is not built

Keep the 5,010 `TAKEOVER` ticks, drop the 6,128 `VISIBLE` ones. The marking
already exists per tick — `Action.mouse_left`, `state="TAKEOVER"`, written by
`policy/live_chunked.py` — and `extract_chunks` has **no filter for it**;
`training_gen5.py` selects at episode granularity through `--sections` and
nothing finer. So the operation is a per-tick mask the pipeline cannot
currently express.

This is the DAgger discipline as designed: **corrective actions from
off-distribution states, never footage of reaching them.** It was flagged when
the strategy was written and implemented only on the half where the source
filter did it for free. Deliberately parked tonight rather than rushed — it is
the standing next step, and the round's real result is that it now has a
measurement behind it instead of a design argument.

### Offline ranked backwards twice more in one round

The pre-flight offline ordering was `a010t10 0.4474 > a005 0.4450 > pass
0.4396` on `amp_yaw`, and the card bet against it in writing.

**The bet held.** `g5_pass` 10.5% takeover / commit 22.2 against `g5_a010t10`
12.7% / 16.7. And `a005`, mid-ranked offline, produced the worst flight of the
round — 34.2% takeover, three policy-attributed flight losses, review in full:
*"bad, evidance for the aug"*.

Then the control made it sharper. `g5_optonly` scores **rmse 0.7497 and
`amp_yaw` 0.4374 — worse than `g5_pass` on both**, on the identical holdout,
and it beat `g5_pass` on every command-stream column by margins nothing offline
predicted. The offline numbers separating these four models span 2.7% on rmse
and 2.3% on `amp_yaw`, and they point the wrong way.

The running count in this log stood at **three** on 2026-08-26 02:05 and
**four** after `g4_a010_t10`. This round adds two: `g5_pass` over `g5_a010t10`,
and `g5_optonly` over `g5_pass`. **Six.** Stated as a standing conclusion:
`amp_yaw` and holdout `rmse` cannot rank gate configurations, and now cannot
rank dataset compositions either. They describe a checkpoint; they do not order
checkpoints for this task.

The card's own escape clause fired too, and it deserves credit for being
pre-registered: *"worse than 125 s or above 12% probably means 9 runs is not
enough data, not that the gate choice is wrong."* `g5f_pass_wild` came in at
133.6 s and `g5f_t10_wild2` at 12.7% — both land in that clause. Data volume
remains an unseparated confound on every gen5 row, and `g5_optonly` at 5,627
chunks beating `g5_pass` at 11,023 is evidence that *more* is not the axis.

### The stage-resolution bug that blocked the first flight

`stages.py` carried `DEFAULT_STAGE = "mvp"` — a module constant, frozen
generations ago, described in its own comment as "the newest stage that
actually has trained artifacts" — while `data/stages.json` had declared
`hybrid` active and `mvp` archived. Every `... or DEFAULT_STAGE` call site was
reaching into the archived tree, and the gen5 checkpoints carried no `stage`
key of their own, so the first flight attempt sent a freshly trained policy
looking for its detection set at `data/detections/mvp/<variant>/meta.json`,
which does not exist.

Fixed at both ends:

- The constant is now `FALLBACK_STAGE`, used **only** when `stages.json` cannot
  answer, and `default_stage()` is a function that reads the file **per call**.
  A constant — or a `stage: str = default_stage()` default argument — binds at
  import, so the answer would depend on import order and go stale the moment
  the UI calls `set_active_stage`. Both forms are now regression-tested.
- The gen5 trainer records provenance from the detection set's own meta rather
  than inferring it: `g5_optonly.pt` carries `stage`, `stage_source`
  (`.../meta.json: lineage.weights_stage`), `det_root` and
  `detections_select_params`. The three checkpoints trained before the fix have
  `stage` backfilled and `.bak-stage` copies beside them that show the key
  absent — the difference is visible on disk rather than asserted.

One provenance gap from the 01:00 entry closed on the way past: every gen5
flight manifest now carries the full `speed_config` block, where the two gen3
flights carry only `speed_rule: true` and are distinguishable pre-/post-fix
solely by timestamp.

Suite **1057 → 1070 passing**, 48 s, re-run here rather than taken on trust.

### Standing items

- **Build the per-tick recovery filter.** Keep `TAKEOVER`, drop `VISIBLE`, then
  retrain `g5_pass`'s configuration on 5,627 optimal + 5,010 recovery chunks
  and fly it against `g5_optonly`. That is the one experiment that tests both
  halves of tonight's split at once, and the prediction to register before it:
  commit near `g5_optonly`'s 33, takeover back under gen3's 6%.
- **Vakthros is the worst course on every axis at once** and they compound: 40%
  of the frames, detection below the old baseline (see the entry above), *and*
  the worst entry-frame ratio of the three bad runs — 2,705 of 4,116, **66%**,
  against wild's 50%. If the per-tick filter is built, vakthros loses the most
  data of any course to it.
- **Still no `review.txt` for any of the nine recordings**, only for the
  flights. Unchanged from the entry above; the round that consumed that dataset
  has now come and gone without it.
- `race_s` belongs in `score_eval.py`'s compaction warning. It is currently
  omitted, and it is the column most distorted.

---

## 2026-08-27 — the showcase flights: recovery is real, and it does not finish a course

Nine flights on **vakthros** between 22:19 and 22:50, plus a tenth on wild at
22:55 that arrived while this entry was being written and is recorded at the
end. **These were footage flights for DEMO 2, not a designed experiment** —
`docs/SHOWCASE_EVAL_CARD.md` says so in its first line ("Optimised for how it
looks"), the operator marked two of them "candidate" and "candidate 2", and
six of the nine are repeat takes of one model. Nine flights of `g5_bigdata`
and `g5_gen3clean` is a shoot, not a round. It produced a result anyway.

**It is the first time any g3/g4/g5 policy has flown vakthros.** Verified from
telemetry rather than from names: every prior g3/g4/g5 flight starts inside
wild at roughly (+910…+1555, +650…+1080); all nine of these start at
(-2253…-2266, -2719…-2724). Only the gen2 and v1/v2 generations had ever been
flown there. Every course-level comparison below therefore crosses a
model-generation boundary or a course boundary, never neither.

**Both flown models were trained for the parked arm-2 objective** — new cleans
+ old cleans + takeover, `docs/ARM2_PLAN.md` — and were flown here
opportunistically because footage was being shot and they had never been in
the air. The result arrived sideways; that is how it should be written down.

### The nine flights

None of these episodes is compacted, so every column is sound — including
`race_s` and the loss counts, which are the two that compaction destroys.

    episode                  race_s  tko%  yawrev/s  |yaw|  commit  slow%  medspd  loss P/H
    eval_show_g3pass_vak      121.5  15.6    0.79    18.41   23.3   36.9   44.6    3/2
    eval_show_g5g3c_vak       119.6   5.8    0.95    28.17   29.6   12.4   51.6    2/1
    eval_show_g5g3c_vak2      131.8  10.0    0.90    22.62   25.3   20.1   47.7    0/0
    eval_show_g5big_vak       106.2   9.6    0.72    20.12   28.1   18.1   52.8    8/0
    eval_show_g5big_vak2      141.6   8.9    0.69    24.29   35.3   31.6   44.9   12/1
    eval_show_g5big_vak3       60.5  11.9    1.06    22.76   21.5   16.5   47.9    2/0
    eval_show_g5big_vak4       79.6   6.5    0.95    30.70   32.2   28.6   45.2    8/0
    eval_show_g5big_vak5       25.6   3.4    1.56    39.14   25.1   44.1   42.5    1/0
    eval_show_g5big_vak6       78.1   9.3    0.93    19.59   21.0   34.5   46.5    5/0

Re-measured with `score_eval.py` for this entry; the table matches the brief it
was written from to the last digit.

`g5_bigdata`, 6 flights: takeover mean **8.27%** (3.4–11.9), commit mean 27.2,
**36 policy-attributed losses, mean 6.0 per flight**.
`g5_gen3clean`, 2 flights: takeover mean **7.90%**, commit mean 27.5, **2**
policy losses.

### The operator's notes are the finding

Verbatim from `review.txt`, and they are the evidence this entry rests on:

- `eval_show_g5big_vak4`: *"actually best self recovering model ever"*
- `eval_show_g5big_vak6`: *"its insanely good in recoveries, which make it put
  itself in very ankward unseen previously trajectories, dnf"*
- `eval_show_g5big_vak5`: *"dnf all times but super good recoveries on start"*
- `eval_show_g5big_vak3`: *"dnf"*
- `eval_show_g5g3c_vak2`: *"candidate"* · `eval_show_g5big_vak2`: *"candidate 2"*

**Two of the nine have no review at all** — `eval_show_g5big_vak` and
`eval_show_g5g3c_vak` have no `review.txt` and no entry in
`docs/flight_reviews.md` — and `eval_show_g3pass_vak`'s review exists with an
**empty** free-text note. So the primary evidence covers six of nine flights,
and the baseline flight is one of the three it does not cover. The structured
review fields (`gates_cleared`, `yaw_aggression`, …) are blank on all of them,
as they have been on every review; they remain vestigial.

### Low takeover and high losses are the same fact

The two columns look contradictory — the operator's hands were on the stick
less than on almost anything ever flown on this course, while the aircraft hit
the ground more often than on anything ever flown anywhere — and the operator's
notes say why. **The losses are not crashes that end a run. They are falls the
model climbs out of by itself.** Takeover is low *because* the losses are high:
there was nothing for the human to fix.

`eval_show_g5big_vak5` is the sharpest single row in the project's history:
**3.4% takeover — the lowest ever recorded on vakthros**, across the 34
episodes on disk that carry a policy log for that course — on a run the
operator describes as *"dnf all times"*. Seven of the ten lowest-takeover
vakthros flights on record were flown tonight.

**And the failure mode is the recovery capability itself.** `vak6`'s note is
the mechanism in one sentence: recovering brilliantly puts the aircraft into
trajectories no demonstration ever covered, and from there it cannot complete a
course. Recovery without route knowledge manufactures its own
off-distribution states.

#### The loss comparison in the brief is wrong, and the honest version is smaller

The brief for this entry claimed "a prior project maximum of **5** losses in
any single flight". Re-measured over all **102** prior policy flights on disk:

    max policy-attributed losses, any prior flight    6   g2_pass_glide2_river  (compacted)
    max total losses (P+H), any prior flight         10   g2_pass_glide2_river, eval_r60_riverrapids
    max policy losses, any UNCOMPACTED prior flight   2   g5f_pass_wild

The 5 appears to be an old reading of the single-`loss` column from the
2026-08-26 03:20 entry (`ev4_minnone_vakthros`, which scores 2/3 = 5 today).

**And the comparison set is nearly worthless for this column.** 96 of the 102
prior flights are compacted, and `loss_policy`/`loss_human` are both in
`score_eval.py`'s `TELEMETRY_KEYS`. Compaction keeps the *takeover* runs plus
padding — which is precisely the complement of where a policy-attributed loss
can occur, since `loss_policy` requires that the human had *not* held the stick
for `ATTRIB_S` before the transition. **Every compacted flight's policy-loss
count is a floor**, and a low one.

So the defensible statements are: `eval_show_g5big_vak2`'s **12** policy losses
is double the highest number ever printed for any flight (6), and six times the
highest on any episode where the number is trustworthy (2). The 36-across-six
figure is real; "against a prior maximum of 5" is not, and the prior maxima are
not measured on comparable ground.

### It closes the `clean-bad` experiment from the other side — but not as cleanly as expected

The entry above established the two poles of the dataset question: the
`clean-bad` runs' `VISIBLE` frames destroy commitment (`g5_pass`, commit 22.2),
and deleting them destroys recovery (`g5_optonly`, commit 33.2 and takeover
17.9%). `g5_bigdata` was expected to be the far end of the recovery axis.

Composition, verified from the checkpoint's own `train_composition`:

    g5_bigdata      45,149 train chunks          g5_gen3clean    30,583
      clean          16,833  (37.3%)  11 eps       clean          13,290  (43.5%)  11 eps
      clean-optimal   5,627  (12.5%)   6 eps       dagger          2,176   (7.1%)   6 eps
      clean-bad       5,396  (12.0%)   3 eps       eval           14,624  (47.8%)  60 eps
      dagger          2,176   (4.8%)   6 eps       takeover          493   (1.6%)   1 ep
      eval           14,624  (32.4%)  60 eps
      takeover          493   (1.1%)   1 ep

Both figures match the brief. But the simplest reading of the mechanism does
not survive the table:

- **`g5_gen3clean` carries a *larger* share of corrective data than
  `g5_bigdata`** — `dagger`+`eval`+`takeover` is 17,293 chunks, **56.5%** of its
  training set against **38.3%** of `g5_bigdata`'s — and it is the *same*
  17,293 chunks, identical episode for episode. It produced 2 policy losses in
  2 flights against `g5_bigdata`'s 36 in 6.
- So "more takeover corpus ⇒ more self-recovery ⇒ more losses" is not what
  separates these two models. What separates them is the **11,023 gen5 chunks**
  `g5_bigdata` has and `g5_gen3clean` does not: `clean-optimal` + `clean-bad`,
  recorded on these three courses, **including 4,387 chunks of vakthros itself**
  and the 5,396 `clean-bad` chunks the entry above blames for lost commitment.
- Which also means `g5_bigdata` is **not** the clean opposite of `g5_optonly`.
  It contains the full `clean-bad` corpus. Yet its commit mean on vakthros
  (27.2) is *above* the baseline's on the same course (23.3), so the
  commitment penalty measured on wild does not reproduce here — on a sample of
  six flights of one model against one flight of another, on a course where
  commit runs lower for everything.

**What this round establishes is that the recovery behaviour exists and is
visible to the operator. Which ingredient produces it is not established**, and
the two-model comparison points away from the corpus share being the answer.
That is a call for the driver conversation, not for this entry.

One bookkeeping note: `ARM2_PLAN.md` recommended an equal-thirds mix of 33,069
chunks. Neither flown model used it — both have `mix: null` and took the
natural composition (45,149 and 30,583).

### A fourth instance of a metric measuring something other than the model

Takeover% measured the operator again. **3.4% on a DNF**: the number said "the
human barely touched it" and meant "the human had nothing to fix, because the
model kept saving itself off-route".

This is the same shape as three findings already in this log, though the log
tallies them under two separate running counts rather than one:

1. **Per-frame detection metrics** — YOLO wins every per-frame table and fails
   live on temporal sustain (2026-08-25/26; `MEMORY.md` Phase 3 status).
   Sharpened on 2026-08-26 into "mAP 0.983 `ring_current` precision coexisting
   with a 45% frame-level class error", the fifth of the *aggregate-hides-a-
   mechanism* tally.
2. **The executor, not the policy** — `yawrev/s` moved 2.80 → 1.02 on the
   *identical checkpoint* by switching from single-step to chunked+ensemble
   (2026-08-26 03:20). Every cross-generation ranking that used it was reading
   the executor.
3. **Offline policy ranking** — `amp_yaw`/holdout `rmse` have ordered models
   backwards live **six** times (running count, entry above).

The fourth is the sharpest of them, because the number is not merely
uninformative: it is the **best ever recorded on this course**, on a flight
that did not finish.

### The offline metric pointed at `g5_bigdata`, and this time it did not point backwards

`g5_bigdata` was the only model of the round to improve **both** rmse (0.7270)
and `amp_yaw` (0.4783) against `g5_pass` (0.7303 / 0.4396) on the identical
1,430-chunk `clean-optimal` holdout — verified from both checkpoints'
`holdout_metrics`. It did produce the most distinctive live behaviour of the
round.

**Do not overclaim this and do not increment the tally.** It still did not
complete courses; "best recovery" is an operator judgement over six flights of
one model; and the thing offline predicted (lower error) is not the thing that
showed up live (self-recovery). What can be said is narrow and worth saying:
**the "offline ranked backwards" count stays at six.** This round did not add
to it, which is the first time a round has not.

`g5_gen3clean`'s offline numbers (rmse 0.8094, `amp_yaw` 0.5778) are scored on
a **different holdout** — 3,367 `clean` chunks from `run21`–`run31`, not the
1,430 `clean-optimal` gen5 chunks — and are not comparable to any other row.

### `g3_pass_split` does not transfer to vakthros

**15.6% takeover**, higher than every other flight of the nine — the next
worst is 11.9 — with `slow%` 36.9 and `medspd` 44.6, second-worst on both
behind `eval_show_g5big_vak5`'s 44.1 / 42.5. Its commit drops to 23.3 from
41.8 / 27.7 on wild.

It lands **inside the card's registered 10–20% prediction**, so the prediction
held — but at the top of the band, and worse than all four gen2 vakthros
flights (12.0, 12.6, 13.0, 15.5) the band was derived from. The current
baseline posts the highest takeover of the round on the harder course.

### The tenth flight: the same model on wild, with the opposite note

Recorded at **22:55:17**, after the brief for this entry was written, and
included because it bears directly on the finding:

    eval_show_g5big_wild   92.2   4.6   0.54   30.45   56.2   17.9   49.7   1/0

Review, verbatim: *"bad, hesitant to recover, not good on performance and
fixation, dnf"*.

Two things about this row. **`commit` 56.2 is the highest ever recorded for any
g3/g4/g5 policy**, 34% above `g3_pass_split`'s best-ever 41.8, with 4.6%
takeover and one loss — every column says this was the best flight the
generation has produced. The operator says it was bad and did not finish. That
is the *fifth* instance of the pattern above, arriving five minutes after the
fourth.

And its note contradicts the round's headline on a different course: *hesitant*
to recover, where six vakthros flights of the same checkpoint read as
insanely good at it. Whether "best self-recovering model ever" is a property of
`g5_bigdata` or of `g5_bigdata` **on vakthros** — the one course in its training
set that `g5_gen3clean` lacks — is open, and this single wild flight is the
only evidence either way.

### Where this round's data does not reach

- **Whether these flights hit vakthros's known failure clusters is not
  established.** `docs/SHOWCASE_EVAL_CARD.md` quotes four clusters absorbing
  **125 of 152** onsets for 7 of 8 models (devlog 2026-08-25); the later
  14-flight re-measure (2026-08-26 04:40) found **three** spots absorbing 100
  of 151 onsets across 10 models, at different centres. Both are in the log and
  they are different measurements, not one number quoted twice.
  `scripts/takeover_map.py` would answer whether tonight's onsets fall in the
  same places and **has not been run on these episodes**.
- **Whether any flight finished is still not machine-measurable**
  (`PROJECT.md` §7 V9). Four of the nine are known DNFs only because the
  operator wrote "dnf"; for the other five, including both "candidate" takes,
  nothing on disk can say.
- **The card planned six flights and three of them never happened**:
  `g5_optonly`, `g5_pass` and `g3_a005_split` have no vakthros episode. The
  card's prediction table is left unedited; the "Actual results" section
  records what was actually flown.

### Standing items

- **Run `takeover_map.py` over the nine.** It is the one measurement that can
  turn "it recovers a lot" into "it recovers *here*", and it is the only tool
  that distinguishes a model failure from the course.
- **`loss_policy` on a compacted episode is a floor, and nothing says so.**
  `score_eval.py`'s compaction footnote names `race_s`, `slow%`, `medspd` and
  the loss columns as affected, but the *direction* for losses is systematic —
  compaction deletes exactly the policy-flown stretches where they are defined.
  Worth stating in the docstring; worth not comparing loss counts across the
  compaction boundary at all.
- **Two of nine flights have no review.** Same standing item as the last two
  entries, now inside a round whose entire result is the reviews.
- **The dataset question is open in a new place.** `g5_gen3clean` has more
  corrective data by share and none of the loss behaviour; the gen5 recordings
  are what separates the two models. Testing that costs one training run.

## 2026-08-28 — The clustering method was chaining, and the real map: 13 spots, 0 owned by a single model

`scripts/takeover_map.py`'s single-link clustering had never been plotted.
Plotted for the first time today, its largest vakthros "cluster" was 150
onsets smeared over ~900 yd of the northern arc, centred at `(-1949,-2908)` —
a point in open air *inside* the route loop that no flight ever passed
through. **Every 2-D cluster figure this project has produced before today is
a chaining artifact and must not be quoted going forward** — that includes the
two figures below, which were the standing citations for "vakthros own% ≈ 0":

- 2026-08-25 (this log): "four clusters absorb 125 of 152 onsets, 7 of 8
  models"
- 2026-08-26 04:40 (this log): "three spots, 100 of 151 onsets, 10 models"

Both numbers are real reads of a broken method, not errors of arithmetic.

### Cause, and why it took this long to notice

`_cluster`'s radius is adaptive: `sqrt(extent_area / n_onsets)`, the mean
inter-point spacing of a uniform scatter over the course. It was calibrated by
hand at n=152 (110 yd) on 2026-08-25 and never revisited. At today's n=330 it
works out to **76 yd** — verified by running `--method singlelink` directly —
while onset density along the route has roughly doubled since then, so
neighbours link transitively into a snake instead of staying local. The
script's own docstring warned single-link "chains" from day one; nobody had
rendered the output as a picture to check.

### The fix: Gaussian mean-shift, landed as the default

Replaced with a hand-rolled mean-shift (`_mean_shift` in
`scripts/takeover_map.py`) — neither `sklearn` nor `scipy` is installed in the
venv, confirmed (`ModuleNotFoundError` for both), so this is plain numpy.
Every point climbs the density surface to a local maximum; converged modes are
merged if they land within bandwidth/4 of each other. Linkage is to a mode,
never through a neighbour, so it cannot chain the way single-link did.

Landed as the script's **default** (`--method meanshift --bandwidth 55`, 55
yd). `--method singlelink` is retained solely to reproduce the old numbers,
with its own docstring now stating plainly that any figure it produces is an
artifact, not a new claim.

Test suite after the change: **1108 passed, 0 failed, 31.7 s**
(`.venv/bin/python -m pytest -q`).

### The real measurement, pooled over every vakthros policy flight

**33 flights, 21 models, 330 takeover onsets** — five generations (v1
`policy_*`, v2, g2, g3, g5) across four architectures. Reproduced directly
with `.venv/bin/python -u scripts/takeover_map.py --all` (course #6, extent
1621×1163 yd, matches `docs/VAKTHROS_FAILURE_MAP.md` to the onset).

**13 clusters** (≥5 onsets) hold **325 of 330 onsets (98.5%)**:

| # | onsets | models | centre (x=N, y=W) |
|---|---|---|---|
| 0 | 48 | 19 | (-2097, -2693) |
| 1 | 47 | 20 | (-2726, -2661) |
| 2 | 36 | 18 | (-3125, -3580) |
| 3 | 35 | 16 | (-1792, -2742) |
| 4 | 28 | 13 | (-1772, -2986) |
| 5 | 25 | 14 | (-3039, -3384) |
| 6 | 25 | 16 | (-3122, -3049) |
| 7 | 22 | 12 | (-1948, -3158) |
| 8 | 18 | 12 | (-2350, -2673) |
| 9 | 15 | 8 | (-2166, -3399) |
| 10 | 11 | 7 | (-2980, -2822) |
| 11 | 8 | 5 | (-2294, -3571) |
| 12 | 7 | 5 | (-2498, -3709) |

r68 (radius holding 68% of a cluster's onsets) runs 40–105 yd across these 13;
that column is emitted by the renderer and was not independently recomputed
here. **0 of 13 are single-model clusters** — minimum 5 models, median 13, max
20, of 21. The chained 150-onset blob resolves into four genuine spots (#0,
#3, #4, #7 — 133 onsets between them) along the northern arc.

Bandwidth is a resolution knob, not a fitted parameter — spot-checked at both
ends: 40 yd gives **15** clusters, 120 yd gives **6** (both reproduced
directly; 55/70/85/100 taken from the script's own docstring, not
independently re-run this round). The shared-ness conclusion is unchanged at
every setting checked.

**The finding got stronger, not weaker.** The chained version made
shared-ness trivially true by making clusters enormous; these are 40–105 yd
spots and still nobody owns one.

### A limit that does not survive pooling all 21 models

Re-run on just the 8 showcase flights (3 models: `g3_pass_split`, `g5_bigdata`
×5, `g5_gen3clean` ×2) with the default settings — reproduced directly —
own% is **not** zero there: `g5_bigdata` owns 5 onsets at `(-1794,-2989)` and
3 at `(-3188,-3116)`; `g3_pass_split` owns 2 at `(-2773,-3716)`;
`g5_gen3clean` owns 2 at `(-2989,-2860)`. Not a contradiction — at 55 yd
resolution a spot needs a *second* model to have flown and failed there to
count as shared, and three models is not twenty-one. The ≈0 claim rests on the
21-model pool specifically.

Also still true, restated because this entry's headline number sits right
next to it: onsets/flight is protocol-confounded the same way takeover% is —
median takeover% 48.0 free-intervention vs 12.8 under the "arm, then do not
touch" protocol frozen at `docs/EVAL_PROTOCOL.md:22`. Co-location across
models is immune to this; the rate is not.

### Compaction has destroyed most of the position data behind this map, and it is not recoverable

Re-derived directly from disk, not taken from a prior brief:

- **25 of the 33 vakthros flights are compacted; 8 are not** (the 8 `eval_show_*`
  showcase flights).
- Across the 25 compacted flights: **86,871 `policy_full.jsonl` rows,
  22,872 of them still resolve to a position in the (compacted) `ticks.jsonl` —
  73.7% destroyed.**
- **Per-flight range is wider than expected: 22.7%–90.6% destroyed**, not a
  tight band. `ev3_facing_vakthros` (many short takeover segments, wide pad)
  sits at 23%; `ev4_slide_a01_vakthros` sits at 91%. This is a genuine spread,
  not noise.
- **Not recoverable from any source checked.** `policy_full.jsonl` survives
  compaction complete (e.g. `ev4_a00none_vakthros`: 4,521 rows against 1,209
  kept ticks) but carries no position — its keys are all policy-side
  (`predicted_deg_s`, `human_counts`, `commanded_deg_s`, `takeover`, `seq`,
  `frame_idx`, `orig_frame_idx`, …). Telemetry travels inside the frame
  pixels, and `frames.bin` was compacted in lockstep with `ticks.jsonl`.
- Consequence for any position-based figure: the 330 takeover onsets are
  complete for all 33 flights (compaction preserves takeover runs), but the
  gray policy-flying trace is truncated for the 25 compacted ones. Gray
  understates unaided flight; it never overstates it.
- Hole count and max-seq-gap: a same-methodology count found 239 seq-gaps
  >30 across the 25 compacted flights, close to but not identical to a figure
  quoted for this round (240) — plausibly a rounding or off-by-one in whichever
  count is being compared, not chased further. The max-gap-per-episode figure
  could **not** be reliably reproduced here: seq wraps at 65536
  (`fields.lua`), and two different reasonable ways of measuring it here gave
  inconsistent results (a naive numeric sort produces spurious huge gaps at
  the wrap point; a modular file-order diff still produced an implausible
  57,931-tick "gap" on an *uncompacted* flight, which should not be possible if
  compaction is the only source of gaps). The renderer that produced the
  quoted 2607/13 figures is not in the repo to compare against. Flagged as
  unverified rather than asserted.

### A rendering bug, same class as the clustering one

The first version of the map drew long straight lines across the interior of
the loop. Cause: polylines were broken at compaction holes, but the last point
before the hole was still carried into the new segment, bridging it — drawing
a path that was never flown. Fixed so carry-over happens only across a
takeover state change (so red and gray still meet at the boundary). Same
shape of bug as the clustering one: a plausible-looking line standing in for
data that was not actually there.

### Coordinate system, documented for the first time

Confirmed directly in the addon source. `strip.lua:160–162`:

```
-- NB: UnitPosition returns posY, posX, posZ, instanceID — in that order.
-- z is not read: always 0 in the open world (PROJECT.md §3.1, lost data).
local py, px = UnitPosition("player")
```

So `telem.x`/`telem.y` are continent-space yards from `UnitPosition("player")`,
**not** the 0–100 in-game map coordinates, and **+x = north, +y = west** — on
a north-up map the horizontal axis is **−y** and the vertical axis is **+x**.
Plotting x horizontally rotates and mirrors the course. `fields.lua:27–28`
confirmed: both `x` and `y` are 24 bits, scale 0.01, offset −83886.08. `z` is
never recorded, so all clustering above is ground-plane — Vakthros is an
ascent, and two failures at the same x/y but different altitude merge into one
point.

Map anchor for the overlay: race start at world **(−2257.4, −2721.9)**,
measured across the 8 showcase flights (sd 3.0 / 1.1 yd), corresponding to
in-game map coordinate 71.3, 24.7. Scale **7.0 yd/px is provisional** — fitted
by eye, not derived; one anchor fixes position only. A second in-game
coordinate offset in both axes would pin the scale and confirm the map's
pixels are square in world terms.

### Deliverables

- `docs/METRICS.md` (370 lines, confirmed) — consolidated record of every
  metric the project uses: the offline holdout family, the live
  `score_eval.py` suite, the compaction trap, the takeover-disagreement
  family, spatial clustering, what is not measurable, and a metric→decision
  ledger.
- `docs/VAKTHROS_FAILURE_MAP.md` (121 lines, confirmed) — statistics for the
  figure, **emitted by the renderer itself** so the document and the picture
  cannot drift apart. That pattern exists specifically because the earlier
  cluster numbers *did* drift and stood uncorrected for three days.
- `docs/figures/`: `vakthros_map_clean.png` (2000×2329, confirmed, undecorated,
  axes fill the frame), `vakthros_map_colorbar.png` and
  `vakthros_map_legend.png` (both transparent RGBA, confirmed), plus
  `vakthros_map_{all,uncompacted,interp}.png`, `vakthros_clusters.png`,
  `vakthros_zoom_variants.png`, `vakthros_scale_candidates.png`,
  `vakthros_scale_zoom.png`.
- Figure semantics: red = operator takeover (341 runs, all 33 flights,
  complete), gray = policy flying (598 runs, truncated for the 25 compacted
  flights), green dashed = human clean-optimal reference (`g5_vak_opt1`/
  `opt2`), circles = mean-shift clusters coloured by how many of the 21 models
  needed help there, label `48·19m` = 48 onsets from 19 models.
- **The renderer itself is still in a scratchpad directory and has not been
  landed as a script.** Standing item.

### Stale figures still on record — do not quote

Grepped `docs/` for the pre-fix numbers. Every hit:

- `docs/devlog.md:7562` (2026-08-25 entry) — "152 onsets" as the original
  n for the fixed-100-yd-radius test; historical description of that day's
  measurement, already correctly attributed to that date, not an active claim.
- `docs/devlog.md:7571–7573` (2026-08-25 entry) — "vakthros 0% for 7 of 8
  models... absorb 125 of 152 onsets" — **stale, chaining artifact.**
- `docs/devlog.md:8830–8837` (2026-08-26 04:40 entry) — "100 of 151 onsets
  (66%)... 10 models" and the three named coordinates — **stale, chaining
  artifact.**
- `docs/devlog.md:11764–11770` (2026-08-27 entry) — already correctly frames
  both prior numbers as two separate historical measurements, not
  double-counted; no correction needed there beyond this entry's note that
  both are now known to be chaining artifacts.
- `docs/HANDOVER_BRIDGE.md:1123–1126` — "vakthros 0% for 7 of 8 models... 125
  of 152 onsets" — **stale, chaining artifact.**
- `docs/SHOWCASE_EVAL_CARD.md:50–52` — "Four clusters absorb 125 of 152
  intervention onsets... Same four for 7 of 8 models" plus four named
  coordinates — **stale, chaining artifact.**
- `docs/results/2026-08-25_takeover_map.md:14,30,35–36` — the original
  write-up of the fixed-radius/single-link results, including the 125/152
  figure — **stale, chaining artifact**, dated correctly but not flagged as
  superseded.
- A defense-slide reference to "125 зі 152" / "7 з 8" was named in the brief
  for this entry but was **not found in the repo tree** — grepped for the
  Ukrainian text and for slide/presentation files under `docs/`; it is not a
  file this session has access to, so it could not be checked or corrected
  here.

None of the files above were edited as part of this entry — they are listed
so the driver conversation can decide what, if anything, gets corrected in
them.

## 2026-08-28 — takeover% computed from a compacted file (14x error), and the defense-slide measurements

### The bug: `takeover%` was computed from a compacted file

Compaction rewrites `policy.jsonl`, keeping takeover runs plus pad and
discarding the rest. The numerator of `takeover%` (takeover ticks) survives
that; the denominator ("all armed ticks") does not — so any rate with that
denominator is inflated on a compacted episode by roughly the compaction
factor.

Re-derived directly on `g3_h4_rearm_wild`, both files read in full:

- `policy.jsonl`: 69 takeover ticks / 261 armed ticks = **26.44%**.
- `policy_full.jsonl` (survives compaction intact): the same 69 takeover
  ticks / **3,759** armed ticks = **1.84%**.
- **14.4x error.** Manifest confirms `compacted_from: g3_h4_rearm_wild`,
  `compacted_pad: 32`.

`policy_full.jsonl` is the only correct source for any rate whose denominator
is "all armed ticks." Re-derived directly, matching `score_eval.py`'s own
load order (`policy_full.jsonl` when present, `policy.jsonl` otherwise): of
the **110** flights with >=500 armed ticks, **94** are compacted — exact
match to the figure carried into this entry. Every archive-wide takeover
ranking built from `policy.jsonl` alone is therefore wrong.

The takeover-disagreement family (`docs/METRICS.md` §5) is **not** affected —
it is conditioned on takeover ticks, which compaction preserves regardless of
what happens to the denominator.

`docs/METRICS.md` §3 already carries this as a "DESTROYED" bullet with the
same two numbers (26.44% / 1.84%, the 94-of-110 count); confirmed present and
consistent with what is re-derived here, not re-edited.

A corrected takeover ranking with the fixed denominator was produced while
chasing this bug down. It is bookkeeping, not a result, and is deliberately
not recorded here as one.

### Defense-slide measurements — vakthros, one session, explicit DNFs removed

All eight 2026-08-27 showcase vakthros flights are **uncompacted** (checked:
no `compacted_from` key in any of the eight manifests), so the full
`score_eval.py` metric set is valid for them with no compaction caveat.

Completion is not recorded structurally — `telem.ring_index` is a placeholder
literal 0, and the review template's structured fields are vestigial; only
the free-text note is used. Two of the eight carry an explicit `dnf` in
`review.txt`: `eval_show_g5big_vak3` ("dnf") and `eval_show_g5big_vak6` ("its
insanely good in recoveries, which make it put itself in very ankward unseen
previously trajectories, dnf") — both `g5_bigdata`. Both were excluded from
the comparison below. `eval_show_g5big_vak` and `eval_show_g5g3c_vak` have
**no `review.txt` at all** (confirmed: neither file exists), so completion is
unknown for them and they were **retained** — this is "explicitly-marked
DNFs excluded," not "all DNFs excluded." Worth holding next to this: an
earlier measurement (`docs/METRICS.md` §6, 25 discordant same-policy pairs)
found completion carries no statistical information (p = 0.56–0.74), so the
exclusion here is presentational, not statistical.

Re-run directly with `scripts/score_eval.py` on all eight episodes:

    episode                 race_s tko%  yawrev/s |yaw| commit pitrev/s slow% medspd loss P/H
    eval_show_g3pass_vak    121.5  15.6    0.79   18.41  23.3    0.84   36.9  44.6   3/2
    eval_show_g5big_vak     106.2   9.6    0.72   20.12  28.1    1.02   18.1  52.8   8/0
    eval_show_g5big_vak2    141.6   8.9    0.69   24.29  35.3    1.06   31.6  44.9  12/1
    eval_show_g5big_vak3     60.5  11.9    1.06   22.76  21.5    1.27   16.5  47.9   2/0  (dnf, excluded)
    eval_show_g5big_vak4     79.6   6.5    0.95   30.70  32.2    1.36   28.6  45.2   8/0
    eval_show_g5big_vak6     78.1   9.3    0.93   19.59  21.0    1.10   34.5  46.5   5/0  (dnf, excluded)
    eval_show_g5g3c_vak     119.6   5.8    0.95   28.17  29.6    1.13   12.4  51.6   2/1
    eval_show_g5g3c_vak2    131.8  10.0    0.90   22.62  25.3    1.12   20.1  47.7   0/0

And the takeover-disagreement table (`tko_s`, `humY`, `p/hY` per flight),
same run:

    episode                 tko_s  tko%  humY   p/hY
    eval_show_g3pass_vak     19.3  15.6  2077   0.33
    eval_show_g5big_vak      10.5   9.6  1570   0.29
    eval_show_g5big_vak2     13.5   8.9  1593   0.39
    eval_show_g5big_vak4      5.2   6.5   273   0.48
    eval_show_g5g3c_vak       7.2   5.8  1303   0.46
    eval_show_g5g3c_vak2     13.4  10.0  2045   0.39

Aggregated over the six retained flights — `takeover%` and `p/hY` as the
mean across a model's flights, "operator effort" as `sum(humY) /
sum(takeover_s)` (degrees of yaw the operator inserted per second of
takeover, weighted by how much takeover each flight actually had):

| model | flights | takeover% | takeover s/flight | operator effort | p/h yaw |
|---|---|---|---|---|---|
| g3_pass_split | 1 | 15.6% | 19.3 | 108 deg/s | 0.33 |
| g5_bigdata | 3 | 8.3% | 9.7 | 118 deg/s | 0.39 |
| g5_gen3clean | 2 | 7.9% | 10.3 | 163 deg/s | 0.43 |

All five columns reproduced exactly from the per-flight numbers above.

**Finding 1.** `takeover%` cannot separate the two gen5 models (8.3% vs
7.9% — within noise for n=3 vs n=2). Operator effort separates them by 38%
(118 vs 163 deg/s). One metric calls the two models equivalent; the other
says they fail in different shapes — `g5_gen3clean`'s takeovers are shorter
and get corrected harder.

**Finding 2.** All three models under-commit at the moments the operator
intervened: p/h 0.33–0.43, i.e. the policy was pushing a third to under half
of the operator's amplitude. Consistent across g3 and both gen5 variants —
a property of the approach, not of one model, and the same standing finding
`docs/METRICS.md` §5 already carries ("p/h is under 1.0 everywhere").

**Finding 3 (offered, not slide material).** Flight losses per minute, same
DNF exclusion, `loss_policy` summed over a model's flights divided by
`race_time_s` summed (in minutes): **g3_pass_split 1.5, g5_bigdata 5.1,
g5_gen3clean 0.5** — reproduced exactly from the `loss P/H` and `race_s`
columns above. A tenfold gap between two models of the same generation, on
an axis `takeover%` cannot see at all. No causal explanation is offered for
the gap; it is recorded as a number, not a diagnosis.

**Offline metrics are not comparable across these three models — a stronger
statement than "non-predictive."** Read directly from each checkpoint's own
`meta["holdout_metrics"]`:

| model | holdout | n holdout chunks | rmse (policy) |
|---|---|---|---|
| g3_pass_split | frostland courses + run5 + run25 | 4,044 | 1.5933 |
| g5_bigdata | six gen5 clean-optimal runs (river/vak/wild x2) | 1,430 | 0.7270 |
| g5_gen3clean | run21–run31 (11 clean episodes, 11 different courses) | 3,367 | 0.8094 |

Every value here is read straight off the `.pt` checkpoints in
`data/models/hybrid/policies/`, exact to the last digit stored. The three
holdouts share no episodes and are built by three different mechanisms
(fixed episode list / clean-optimal segment split / clean-run split), so the
rmse values measure three different populations. For these three models,
offline comparison is **unavailable**, not merely historically unreliable.

Also worth recording: all three checkpoints list 21–24 vakthros episodes
among their `train_episodes` (`ev*_vakthros`, `dag_vakthros`, `eval*_vakthros`
etc. appear in all three lists), so vakthros is in-distribution for every one
of them — this comparison is not a held-out-course result.

### Architecture-slide measurements (secondary)

Also produced this session, re-derived directly against the checkpoints and
source rather than transcribed:

- **Feature vector**: all three current checkpoints (`g3_pass_split`,
  `g5_bigdata`, `g5_gen3clean`) carry an **identical 18-column spec**,
  `history=1`, `horizon=8`, `stride=2`, `target_shift=1` — confirmed by
  reading `meta["feature_spec"]` off each `.pt` file directly. By family:
  Геометрія (`cur.uv.0/1`, `cur.present`, `nxt.uv.0/1`, `nxt.present`) 6,
  Швидкість (`telem.glide_speed`, `telem.is_gliding`, `telem.is_falling`,
  `@glide_decel`, `@boost`) 5, Пам'ять (`@cur.log_age`, `@cur.last_size`,
  `@cur.seen`) 3, Траєкторія (`@facing_rate`, `@facing_delta:0.50`) 2,
  Гейт (`@cur.recency:0.30`, `@nxt.recency:0.30`) 2 — 6+5+3+2+2 = 18,
  confirmed.
- **Architecture, read from `g5_bigdata`'s weight tensors directly**:
  `vec_encoder.0.weight` (64, 18), `head.0.weight` (256, 576),
  `head.2.weight` (16, 256) — exact match. `img_embed=0` (`Identity`, so the
  image branch enters the fusion at the full backbone width 512), `vec_embed
  =64` — an 8:1 imbalance at the fusion point (576 = 512 + 64), which is
  what the recency gate exists to correct. Trainable parameters (`head` +
  `vec_encoder` + `img_encoder`) sum to exactly **153,040**; the frozen
  `backbone.*` tensors sum to **11,186,132** — the trained head is **1.37%**
  of the frozen trunk by parameter count. (The brief's "11.7M" for the
  backbone is the standard published ResNet18 total, which includes the
  1000-way `fc` layer this checkpoint replaces with `Identity`; the frozen
  submodule actually stored here is 11.19M. Same conclusion either way —
  the head is on the order of 1.3–1.4% of the trunk — flagged only because
  the two figures are not literally the same tensor count.)
- **`freeze_backbone` does two things, both confirmed in
  `src/mountnav/policy/model.py`**: `requires_grad = False` on every
  backbone parameter, plus a `train()` override that forces
  `self.backbone.eval()` whenever `freeze_backbone` is set — because
  `requires_grad = False` alone stops gradients but not BatchNorm's running
  statistics, which keep drifting toward the training set on every forward
  pass without the `eval()` override.
- **`model.py`'s own docstring is stale.** It says the image branch
  "receives gradient only from no-detection frames (~13% of the set)" —
  confirmed as the exact text still in the file, written against the v1
  detector. Re-derived on `g5_bigdata`'s own training set (see below): with
  perception_v2 the gate-open fraction is ~38–39%, not 13% — roughly 3x.
  Recorded here as stale; not edited, per instruction.
- **The telemetry strip is cropped before recording, confirmed at the
  recording call site**: `src/mountnav/recorder/session.py:242` reads
  `cropped = image[F.BLOCK_PX:]` (`BLOCK_PX = 8`, `src/mountnav/fields.py`),
  the same crop used at every live/replay read site. The policy never sees
  the encoded pixel strip.

**Gate duty cycle, train vs. live — live confirmed closely, train only
partially reproduced.** Replicated the live side directly from the six
`eval_show_g5big_*` episodes' `policy.jsonl` (`g5_bigdata`'s own flights:
`vak`, `vak2`, `vak3`, `vak4`, `vak6`, `wild`), taking `m = 1 - (1 - alpha) *
max(cur.recency, nxt.recency)` at every tick carrying a logged detection
(`alpha=0.10`, `tau=0.30`, matching `HybridPolicy.forward` and
`Recency.read()` in `src/mountnav/policy/features_v2.py` exactly):

| | n | mean m | frac m>alpha | mean m (open) | frac m>=0.9 |
|---|---|---|---|---|---|
| LIVE, re-derived | 19,410 | 0.345 | 42.3% | 0.681 | 15.4% |
| LIVE, as briefed | 19,410 | 0.346 | 42.3% | 0.682 | 15.4% |

`n` matches exactly (19,410 of 24,592 total armed ticks carry a logged
detection — 78.9%, inside the briefed 77–79% range); every other figure
agrees to the third significant digit. Confirmed.

The train side does **not** reproduce to the same precision. Rebuilt
directly using the project's own training code
(`episode_matrix`/`FeatureSpec` from `src/mountnav/policy/training_gen5.py`
and `features_v2.py`) over `g5_bigdata`'s own 87 `train_episodes` and its own
`det_dir` (`data/detections_arm2/density_lb050_p098_pk050_cur020_nex040`),
restricted to in-race ticks:

| | n | mean m | frac m>alpha | mean m (open) | frac m>=0.9 |
|---|---|---|---|---|---|
| TRAIN, re-derived | 115,359 | 0.287 | 38.5% | 0.586 | 10.0% |
| TRAIN, as briefed | 163,645 | 0.285 | 39.1% | 0.574 | 8.7% |

Same direction and the same rough magnitude on every percentage (within
1–2 points relative), but the frame count is **42% lower** than briefed and
was not reconciled — one train episode named in the checkpoint
(`eval_dag_mix_d10_1`) no longer exists on disk (it is one of the four short
episodes deleted 2026-08-28 per `docs/METRICS.md` §6) and was skipped here,
but that alone accounts for only a few hundred ticks, nowhere near the
~48,000-frame gap. Whatever produced 163,645 either used a different frame
accounting (not "in-race ticks over the checkpoint's own `train_episodes`
through its own feature builder") or a different/larger set of episodes or
detections than reproduced here. **Flagged as a real disagreement, not
silently resolved**: the qualitative claim — the gate opens WIDER live than
in training, not more OFTEN — holds under both versions (mean-when-open
0.681 vs 0.586–0.574; frac>alpha is nearly flat, 42% vs 38–39%), but the
exact train-side figures in the brief could not be confirmed here.

## 2026-09-05 — The retirement: 138 episodes and 107 checkpoints deleted, 1,364 labelled frames lifted out first, and three different totals for the same bytes

The maintenance round CLAUDE.md had blocked until the demo and the development
round closed. The documentation half landed in `1a37135`..`c60da4e`; this is
the data and code half. It is the largest destructive round the project has
had, and most of what it destroyed cannot be re-measured, so this entry
separates hard — what is still on disk and was re-derived here — from what is
now only a claim in a document.

### The extraction gate, which had to happen first

1,364 labelled frames lifted out of 34 episodes into a flat memmap before those
episodes were deleted. **This was the only irreversible-if-skipped step in the
round**: those frames were the entire detector training set and lived inside
episodes that were about to go.

Re-derived directly, all four counts agreeing independently:

- `data/vision/manifest.json` — `n_frames` **1364**, `frame_shape`
  `[1072, 1920, 3]`, `uint8`, **34** `source_episodes`.
- `index.jsonl` — **1364** lines, **34** distinct episodes.
- `frames.bin` — 8,422,318,080 bytes ÷ (1072·1920·3) = **1364.0** rows exactly,
  no remainder and no unused tail.
- `data/labels/hybrid/ring_bboxes.json` — **1387** records over **37**
  episodes. 1387 − 1364 = **23**; 37 − 34 = **3**.

Those 23 are the orphans, and they are the point of the whole exercise. They
belong to `live_policy_hybrid_h8_clean_1`, `live_policy_hybrid_h8_perclass_1`
and `live_yolo_2class_dino_head_current_1` — three episodes deleted at some
earlier, unrecorded point *without* their labels. Confirmed here by set
difference against the store's source list, not taken from the brief. They are
unrecoverable, and they are a working example of the failure this extraction
was built to prevent.

The extractor's safety property, read out of the code rather than the brief
(`scripts/extract_vision_store.py`, 224 lines):

```
got = seqs[fi]
if got == -1:
    skipped_sentinel += 1
    ...  continue
if got != rec.get("seq"):
    _log(f"ABORT: {name}[{fi}] seq mismatch — label says ...")
    return 2
```

Compaction reindexes frames and labels together, so a drifted `frame_idx` would
have copied the **wrong pixels** into a store whose sources were then deleted —
silently, and undetectably afterwards. Every frame is checked against
`Tick.seq` before the copy, and a mismatch aborts the entire run rather than
skipping the row. `seq == -1`, the documented failed-decode sentinel, can never
*confirm* a match, so such frames are skipped and counted rather than trusted.
Neither path fired: **0 rows in `index.jsonl` carry `seq == -1`**, and 0 rows
are missing, since row count equals label count minus exactly the 23 known
orphans.

Verification is reported as having run three times, byte-for-byte against the
originals while both still existed — 1,364 rows, 0 pixel / 0 seq / 0 box
mismatches. **That could not be re-derived here and never can be again**: no
run log was kept in the repo, and `scripts/verify_vision_store.py` compares
against `data/episodes/`, where 0 of the 34 source episodes now survive. The
script's own docstring states the same thing prospectively. What *is* checkable
now — row/line/byte/label arithmetic, sentinel count, provenance keys
(`row`, `episode`, `frame_idx`, `seq`, `section`, `course`, `mount`, `fov`,
`boxes`) — all agrees.

**A limit the brief did not state**: of the 1,364 rows, **1,102 carry at least
one box and 262 carry none**. The store is 19% negative frames. Anything that
quotes "1,364 labelled frames" as a positive-example count is wrong by that
margin.

Size: **8.42 GB / 7.84 GiB**. The brief's "7.84 GB" is the GiB figure; the
value is right, the unit is not. `data/vision/` is now gitignored with a
comment saying so, and it is the only copy — unlike every other `data/` tree it
is **not regenerable**.

### Episodes: 151 → 13 on disk, but three different figures for what that freed

Confirmed directly: `data/episodes/` holds **13** episodes — 7 `dag_*` and 6
`g5_*_opt*`, totalling **144.7 GB / 134.7 GiB**. The dagger seven were kept on
a decision the owner deliberately left open.

The per-bucket table (eval 60 / 497.9 GB, policy flights 36 / 344.3,
labelled-extracted 34 / 163.6, clean 6 / 107.8, other 2 / 21.2) **cannot be
re-derived — the episodes are gone.** Its arithmetic is internally consistent
(60+36+34+6+2 = 138; the sizes sum to 1,134.8 ≈ 1,135 GB), and the
labelled-extracted count of 34 matches the vision store's source list exactly.
Beyond that the byte figures rest on one `du` pass that left no artifact.

What *is* still checkable is `docs/deprecated/inventory/episodes_2026-08-27.json`,
a census taken nine days before the deletion. Its byte semantics were validated
here against the seven surviving dagger episodes — **ratio 1.000 on all seven**,
so it records exact full-directory sizes and can be trusted for what it covers.
It holds **128** episodes, of which **121 are now gone, totalling 1,613.0 GB at
that date**. It also contains exactly **60** episodes of `kind: eval`, matching
the brief's eval count.

So the round has produced **three totals for the same deletion**:

| source | figure | covers |
|---|---:|---|
| `episodes_2026-08-27.json`, re-derived here | **1,613.0 GB** | 121 of the 138, sizes as of 2026-08-27 |
| `scripts/verify_vision_store.py` docstring (2026-09-02) | **~971 GB** | "episodes to be deleted" |
| the brief, and `docs/deprecated/models/RETIRED_POLICIES.md` | **1,135 GB** | all 138 |

Compaction between 08-27 and 09-05 shrinks episodes and explains the
*direction* of the 1,613 → 1,135 gap, but not its size, and it cannot explain
the eval bucket at all: the same 60 eval episodes measure **296.9 GB** in the
08-27 census against the brief's **497.9 GB**, and compaction can only make
that number smaller. **Those two cannot both describe the same 60 episodes.**
Recorded as an unresolved disagreement, not silently averaged.

Free space, measured now rather than quoted: `df -B1 /home` reports
**1,192,772,120,576 bytes free — 1,111 GiB / 1.19 TB**, on a 2.6 TiB
filesystem at 58% used. The "166 GB" starting figure is not re-derivable. Nor
does the arithmetic close: 166 + 1,135 freed − 7.84 written back ≈ 1,293,
against 1,111 GiB measured, leaving roughly 180 GiB unaccounted for. `/home`
holds more than this project, so `df` was never a clean measure of what the
round freed — the two quantities were never the same thing, which is the
brief's own correction, and it does not fully reconcile even after it.

**What the disk figure was for is unaffected by any of this.** The gen6/atlas
collection plan needs 500 GB–1 TB and had 173 GB. There is now 1.11 TiB. The
constraint is gone by any of the three accountings.

### Policy checkpoints: 110 → 3

Kept: `g3_pass_split`, `g5_bigdata`, `g5_gen3clean` — confirmed present, 45.4 MB
each. `data/models/` now holds **31 files, 194 MiB**, of which **25 `.pt`** —
9 YOLO, 13 DINO heads, 3 policies, matching the "kept live" claim exactly.

`docs/deprecated/models/RETIRED_POLICIES.md` (**579 lines**, confirmed) was
written *before* the deletion and its removal table sums correctly:
**107 checkpoints**, 13 subdirectories (3+6+14+5+4+3+2+2+23+14+5+8+4 = 93) plus
**14 at top level**, sizes summing to 4,163 MB = **4.07 GiB**, i.e. the quoted
4.06 GB.

Two corrections to how that set is described. The brief calls them "13
`retired_*`/`archive_*` subdirectories" — **11 are; `session_2026-08-25/` and
`stash_passthrough/` are neither.** And the document is said to carry "the nine
retired-directory READMEs verbatim": parsed directly, it has 13 directory
sections of which 5 are marked `*(no README)*`, so **8**, not nine. The same
"nine" appears in `docs/deprecated/README.md`, which is a live document; it is
flagged here and was not edited.

`data/models/hybrid/README.md` states the project's own rule that retirement
here is *"a move and never a delete"*. The owner overrode it. The trade is
recorded in the retirement document itself rather than left implicit, which is
the right shape for a broken convention.

Three orphaned `.pt.bak-stage` files (130 MB) were missed by the first pass's
`*.pt` glob and removed afterwards — backups of checkpoints deleted in the same
pass, which left in place would have made the record false. Confirmed only
negatively: no `.bak-stage` file exists anywhere under `data/models/` now.

**The three operating-point files were re-verified here independently**, and
this one *is* fully re-derivable. Their md5s are recorded in the lineage of
every emitted detection set, and drift throws `SENSOR MISMATCH`
(`src/mountnav/policy/live_v2.py:365,382`). Hashing the files now and comparing
against all six `data/detections*/**/meta.json`:

    yolo_2class.pt         2628146a…  MATCH in 5 of 6 stores
    dino_head_current.pt   e122e013…  MATCH in 5 of 6 stores
    dino_head_next.pt      084d9fd7…  MATCH in 5 of 6 stores

The sixth, `data/detections/hybrid_lab2/`, records the lab2-pilot weights
(`yolo_2class_lab2.pt` and two differently-hashed heads) — a different detector
generation that still lives in `retired_lab2_pilot/`, not drift.

### The `mvp` stage: deleted, and the reasoning is the record

`data/models/mvp/` no longer exists. Its inventory
(`docs/deprecated/models/RETIRED_MVP_STAGE.md`, 127 lines) lists **13 files**
whose byte column sums to 301,451,285 bytes = **287.5 MiB**, confirming the
"288 MB" figure as MiB.

`data/models/` at **4.4 GB → 194 MiB** reconstructs exactly: 194 (now) + 288
(mvp) + 3,872 (policies, 4.06 GB) + 130 (`.bak-stage`) MiB = **4.38 GiB**. The
brief's earlier "4.4 GB → 288 MB" was a `du` read taken mid-deletion; its own
correction is right and is what is recorded here.

The reasoning matters more than the bytes. `stages.json` and the stage README
both said mvp was kept frozen **so its numbers stayed reproducible**. The same
round deleted `run1`-`run20`, every episode it was trained and scored on.
Artifacts that cannot reach their own inputs reproduce nothing; they only look
like they can. The stage stays **declared** in `stages.json` — retitled,
re-described, `holdout` emptied from `["run5","run10","run15","run20"]` to `[]`
— so `mountnav.stages` still names it and old references resolve to something
honest instead of a `KeyError`. Verified in the diff.

`data/labels/mvp/ring_bboxes.json` survives (434 KB) alongside
`data/policy_cache/mvp/` (2.5 MB), kept as human labelling work and unusable
because every episode they point at is gone.

**One surviving claim about that file is wrong, and it is wrong in three
places.** Parsed directly: **1,582 records, 1,389 with at least one box** (193
with none) — both figures confirmed. But it is described as `run1`-`run20`
only. It covers **25 distinct episodes**: 19 `run*` (run1–run20, with **run14
absent**) plus `live1`, `live2`, `live3`, `live_dino_linear`,
`live_yolo_nano_full_dino_linear_full_1` and `run_control` — **123 records
outside the `runN` set**. The claim originates in `data/labels/mvp/README.md`
and has been carried into `RETIRED_MVP_STAGE.md`. Flagged, not edited. It
changes nothing operationally — the file is orphaned either way — but it is
exactly the kind of inherited sentence this round exists to stop repeating.

### Codebase

Scripts **52 → 43** `.py` under `scripts/`, not the 54 → 43 in the brief: the
tracked count is 52 at HEAD and was 52 at all five recent commits
(`7889850`, `1a37135`, `d33e665`, `3bf58f2`, `c60da4e`), verified with
`git ls-tree`. Eleven `.py` removed, two added (`extract_vision_store.py`,
`verify_vision_store.py`): 52 − 11 + 2 = 43. Tests **69 → 68**, confirmed.

`git diff --cached --stat` gives the exact removal: **13 files, 2,557
deletions** — the brief's "~2,600" rounded up. Per file:
`compact_takeover.py` 672, `test_compact_takeover.py` 274, `mvp/train_dino_head.py`
270, `hybrid/sweep_fusion_thresholds.py` 201, `sweep_ensemble_decay.py` 193,
`mvp/train_yolo.py` 164, `compare_policies.py` 146, `sync_plan.py` 146,
`mvp/sweep_dino_thresholds.py` 127, `export_video.py` 126,
`mvp/prepare_yolo_dataset.py` 116, `mvp/fit_dino_centroids.py` 94,
`mvp/README.md` 28.

All three policy trainers were **kept** on the owner's call, the latest wanted
as reference for building the next one. Five stale reproducibility claims were
repaired in `CLAUDE.md`, `PROJECT.md` (×2), `scripts/hybrid/README.md` and
`src/mountnav/perception/head_training.py` — all five diffs read directly, all
five turning "is frozen so its numbers stay reproducible" into past tense with
the date and the reason attached.

### The audit method was wrong, and that is the transferable part

The script audit searched for **full paths** (`scripts/observe_gen5.py`) to find
references. Tests import these as bare modules after a `sys.path` insert
(`import observe_gen5`), often indented inside a function body — so any script
imported that way read as **"0 test references"** and looked dead.

`scripts/gen5/observe_gen5.py` was deleted on that basis and restored. Verified
here by AST-parsing `tests/test_gen5_pipeline.py` and checking which test
functions contain the name: **3 tests**, named
`test_observe_status_runs_without_loading_any_model`,
`test_observe_skips_everything_already_done_without_loading_a_model` and
`test_store_refuses_a_second_detector_generation`. The third exercises
`check_store_identity` (`observe_gen5.py:116`, called at `:345`), the guard
against mixing detector generations inside one observation store — the thing
that would have gone unprotected. `git diff HEAD` on the file is empty, so the
restoration is byte-exact.

`compact_takeover.py` had the identical flaw: its 17 tests were found only
*after* deletion. Its retirement was already approved on other grounds, so it
stayed deleted.

**The next audit of this kind must search for bare-module imports, indented or
not, not just full paths.** One script was nearly lost to a grep pattern.

### The test failure, and why the fix went in the precondition

`tests/test_policy_features.py::test_vector_meta_carries_normalization` shells
out to `train_policy.py --holdout run22`. `run22` was among the 138 deleted, and
`--holdout` validates against `data/episodes/`, so the subprocess failed at
argument parsing. `commit-preparer` refused to stage a failing tree and left
the call to the driver — correct behaviour.

The fix extends the **precondition** (skip when the holdout episode is absent,
decided before the subprocess) rather than loosening the assertion. Read
directly from the diff: a `Path("data/episodes/run22").is_dir()` check next to
the existing cache check, plus a docstring note. This matters because the
test's own docstring records that it *used* to skip on any non-zero exit — so
`train_policy.py` failing for any reason, including the one the test exists to
catch, read as "no cache" and went green. Loosening it would have restored
exactly that bug.

Suite re-run here: **1089 passed, 2 skipped in 22.96 s** (24.31 s wall,
`.venv/bin/python -m pytest -q`). The arithmetic against the previous 1108
holds: 1108 − 17 (retired with `compact_takeover`; the 17 `def test_` in the
deleted file counted from `git show HEAD:tests/test_compact_takeover.py`) − 2
(now skipped) = **1089**.

### Also in this round

The **`atlas` stage** is declared in `stages.json` — `status: active`, `holdout`
deliberately empty, and **not** the resolution target: `"active"` remains
`"hybrid"`, because there is no cross-stage fallback and flipping to a stage
with no trained artifacts breaks model resolution in every UI. Named for the
ring maps that would make completion measurable at all; `Telemetry.ring_index`
is a literal 0 on every frame ever recorded. All of this confirmed in the
`data/stages.json` diff.

`.claude/hooks/guard_bg_task.py` was flagging Python format specs
(`{'eps':>5}`) inside heredocs as shell redirects — an inline script is exactly
what a data sweep looks like, so the guard was blocking the thing it exists to
encourage. Now strips heredoc bodies before matching, and the redirect pattern
was tightened to require whitespace or an explicit fd while still allowing
`2>&1`. Exercised here against an independently written 10-case set (heredoc
with a format spec, heredoc containing `>>`, real `>`/`>>`/`2>` redirects,
`2>&1`, trailing `&`, a heredoc *followed* by a real redirect, and a plain
pipe): **10/10**. That is this session's case set, not the round's — the "10/10"
in the brief could not be re-derived, as no test for the hook exists under
`tests/`.

### What this round cannot answer

Stated plainly, because the round's whole subject is destroyed evidence:

- **Every episode byte figure is unverifiable**, and three mutually
  inconsistent totals exist (971 / 1,135 / 1,613 GB). The bucket table, the
  free-disk delta and the per-bucket sizes rest on `du` passes that left no
  artifact.
- **The byte-for-byte verification of `data/vision/` can never be repeated.**
  0 of its 34 source episodes survive. Its internal consistency is checkable
  forever; its faithfulness to the originals is now permanently a matter of
  trust in one unlogged run.
- **The 107 deleted checkpoints cannot be reloaded**, so nothing in
  `RETIRED_POLICIES.md` can be re-derived from the artifacts it describes —
  only from the `meta`-derived registry table captured before deletion.
- **`data/vision/` has no second copy.** 7.84 GiB, gitignored, not regenerable,
  and the sole surviving form of the detector training set.

## 2026-09-08 — The recorder freeze: `game_time` is the only usable anchor, and `seq` wraps in 9 minutes, not 18

The format the next generation records in, decided **before** the first section
is recorded rather than discovered after it. Committed as `9ec74ee`
(`data/stages.json`, `docs/README.md`, `docs/RECORDER_FREEZE.md` — 201 lines,
documentation and the stage flip only, no recorder code). The course-routes
feature below is still uncommitted.

Every figure here was re-derived from the 13 surviving episodes and the source,
not taken from the brief. Three disagreed; they are marked where they fall.

### The join anchor: `game_time`, never `seq`, never row position

Measured over all 13 episodes in `data/episodes/`, **23,425 ticks** — count
confirmed by reading every `ticks.jsonl` line:

| | `seq` | `race_time` | `game_time` |
|---|---|---|---|
| width | 16 bit | 16 bit | 32 bit |
| resolution | per game frame | 10 ms (`scale = 0.01`) | 1 ms (`scale = 0.001`) |
| duplicates | 0 | **32, in 10 of 13 episodes** | 0 |
| strictly monotonic | 12 of 13 | within a race only | **13 of 13** |

Widths and scales read straight out of `addon/MountNavTelemetry/fields.lua`
lines 26/43/45 — the single source of truth the strip layout is generated
from. Duplicate and monotonicity columns re-derived over the full tick set.

**Correction 1 — `seq` wraps in ~9 minutes, not ~18.** The brief, the commit
message and `docs/RECORDER_FREEZE.md` §1 all say 16 bits is "~18 minutes of
play, not 24", reasoning from 60 fps. `seq` increments once per `OnUpdate`, and
the game does not run at 60. Measured directly as `(seq[last] - seq[0]) /
(game_time[last] - game_time[0])` on each of the 12 monotonic episodes: **109.1
to 119.1 seq/s**, giving a wrap period of **9.2 to 10.0 minutes**. The briefed
figure is roughly 2x too generous. The decision it drove is unchanged and the
correction only strengthens it — but the number is wrong in a document the
commit message calls "the contract", and it was not edited here.

**The non-monotonic episode is a literal wrap, and it was caught inside 51
seconds of recording.** `g5_river_opt2` has exactly **one** decreasing step in
2,221 ticks: `65533 -> 0` at row 288. Not a glitch, not a dropped decode — the
16-bit counter rolling over mid-episode, in a 50.8 s clip, because the game
session had already been running ~9 minutes. This is the concrete failure the
anchor decision avoids, and it is present in the surviving data rather than
hypothetical.

**Correction 2 — `race_time` duplicates.** The brief says "4 in one episode".
Counting values that repeat *within a single race* (splitting each episode at
every `race_time` reset, ignoring the out-of-race zeros): **32 duplicates
across 10 of the 13 episodes**, worst `dag_flowing_forest` with 7. The briefed
4 is what `g5_wild_opt2` alone shows. Every duplicate is a consecutive pair —
two ticks landing inside the same 10 ms bucket, which is exactly what a 16-bit
`scale = 0.01` field must do at a 40+ Hz capture rate.

`race_time` also returns **literal 0** for every frame outside a race, and
resets on every race start — read directly from `strip.lua:122-131`
(`ReadRaceTime`: `if not inRace then raceStartTime = nil; return 0 end`). It is
a within-race stopwatch, not a clock.

`game_time`'s **minimum observed positive gap is 8 ms**, identical across all
13 episodes. The capture ceiling is **45.7 Hz** — confirmed as the highest
per-episode rate in the set (`g5_vak_opt1`, 3,057 ticks over 66.8 s = 45.74
Hz); the six continuous `g5_*` episodes run 40.4–45.7 Hz. So ~20x headroom
before two frames could share a millisecond. Only monotonicity is relied on;
nothing converts `game_time` to wall clock.

`seq` is demoted to a diagnostic. **97.67%** of consecutive tick pairs show a
`seq` gap greater than 1 (22,866 of 23,412) — the game renders faster than we
capture, so gaps measure capture health rather than data loss. `seq == -1`
remains the failed-decode sentinel; **0 ticks in the 13 episodes carry it**.

**Frames bind to ticks through an explicit `row -> game_time` index.** A stored
frame carries no identity of its own: `src/mountnav/recorder/session.py:242`
writes `cropped = image[F.BLOCK_PX:]` with `BLOCK_PX = 8`
(`src/mountnav/fields.py:33`), cutting the 8 telemetry rows before the frame
reaches disk. Confirmed at the call site. This is the direct fix for the
failure recorded on 2026-08-28: compaction rewrote both files, the 1:1
correspondence silently stopped holding, and `takeover_pct` was computed
against a denominator that no longer described the flight — 26.44% against a
true 1.84%, a 14.4x error.

### The other freeze decisions

- **Takeover episodes store frames only for takeover spans**, full tick stream
  alongside, sparseness declared in the manifest rather than inferable from
  file lengths. **This is a contract, not code** — `9ec74ee` touched no file
  under `src/mountnav/recorder/`, and nothing there reads or writes a sparse
  flag today.
- **Raw frames this round.** Re-derived exactly: 25 sections x the measured
  mean of **2,407.5 frames** (the six continuous `g5_*` episodes: 2441, 2221,
  3057, 3019, 1888, 1819) x 1072x1920x3 bytes = 371.6 GB = **346.0 GiB**.
  Against **1,192,413,736,960 bytes free** on `/home` — 1.11 TiB / 1.19 TB
  (`df -B1`, measured now; the brief's "1.1 TB" is the TiB figure, right value,
  wrong unit). The reason for deferring encoding is not disk: the detector is
  threshold-based, so a confidence crossing the threshold *deletes* a detection
  rather than degrading it, which sets `cur.fresh` to 0 and swings the image
  gate from x0.10 to x1.00 for that tick. Validating that needs a detector
  worth keeping and data representative of what is flown; neither exists yet.
- **960 px archive tier parked.** All three consumer resolutions confirmed in
  source: `scripts/hybrid/train_yolo.py:72` `--imgsz` default **960**;
  `src/mountnav/perception/dino_head.py:46` `DEFAULT_GRID_TARGET = (252, 448)`;
  `src/mountnav/policy/dataset.py:29` `DEFAULT_INPUT_HW = (144, 256)`. 960 is
  the largest resolution any machine consumer reads, so anything above it
  serves human labelling only — and whether 960 suffices to label a distant
  ring is a judgement about the operator's eyes, not a measurement.
- **Raw frames are a staging tier**, deletable once labels are extracted *and
  verified*, detections cached, frame cache built. The derivative tiers are
  ~56x smaller (110,592 vs 6,174,720 bytes per frame — 55.8x, confirmed).
- **No altitude.** `UnitPosition` returns `posY, posX, posZ, instanceID`; the
  addon reads only the first two (`strip.lua:160-162`, where the comment
  states `posZ` "is not read: always 0 in the open world"). The brief cites
  line 161; the comment is at 160 and the call at 162. There is no `z` in the
  field table or the schema, so route maps are **2D**. Estimation was
  considered and rejected — no ground truth to validate against.

### Stage flip: `atlas` active, `hybrid` archived

Confirmed in `data/stages.json` and its diff: `"active"` moved `hybrid` ->
`atlas`; `hybrid.status` moved `active` -> `archived`.

hybrid's artifacts stay on disk and were counted here: **9 YOLO `.pt`, 13 DINO
head `.pt`, 3 policies** (25 total, matching the 2026-09-05 census exactly).
They are the only baselines a first atlas result can be measured against, and
they load by explicit path only — there is deliberately no cross-stage
fallback.

hybrid's declared holdout was `["run20", "run4", "run22"]`, all three deleted
in the 2026-09-05 retirement (none is present in `data/episodes/`), and has
been emptied rather than left pointing at nothing.

`data/models/atlas/` exists and is **empty**, so with `atlas` active every
stage default now resolves to a path that does not exist. That is by design and
does not crash: `default_model` "falls back to a plausible name when nothing
exists, so the UI shows something readable and reports a missing file only when
it is actually used" (`src/mountnav/stages.py:290-298`). `atlas.holdout` is
deliberately empty — the intended unit is held-out **courses**, which the field
cannot express.

### Course routes — the feature

`Telemetry.ring_index` is a literal 0 on every frame ever recorded, so course
progress is unmeasurable. The fix: mark by hand in the viewer the frame where
the player passes each ring; telemetry at that frame gives the position, frame
order gives the order.

Landed, line counts confirmed with `wc -l`: `src/mountnav/viewer/
course_routes.py` **275**, `scripts/ring_map_stats.py` **109**,
`tests/test_viewer_course_routes.py` **373** with **24** `def test_`, plus
`timeline_screen.py` +220, `tk_utils.py` +35, `trim.py` +28, `timeline_bar.py`
+27 (`git diff --stat`: 4 files, 302 insertions, 8 deletions).

Storage `data/courses_routes/<course>/<episode>.json`, `SCHEMA = 1`, top-level
and deliberately **not** stage-scoped — a route describes the world, and the
world does not change when a label generation does. `game_time` is the
authority and `frame_idx` an explicit hint; `_ordered()` re-derives ring index
`i` from `game_time` order on every write. `trim.py` **refuses** to trim an
episode carrying route marks rather than remapping them, on the stated ground
that deciding which marks survive a trim is a decision about the course map,
not a mechanical fixup.

**Scope limit, re-derived from the manifests.** The 13 surviving episodes span
**8 distinct courses** (via `data/course_plan_gen5.json`, which covers all 13).
Only **3** are mappable: `river_rapids`, `vakthros_ascent`,
`wild_preserve_stalom`, from the six continuous `g5_*_opt*` episodes. The seven
`dag_*` all carry `compacted_from` and have inter-tick `game_time` gaps up to
**18.72 s** (`dag_archive_ambit`; the other six 8.34–15.24 s), against a
maximum of **0.14–0.19 s** on the `g5_*` six. The frame where a ring was passed
is frequently simply absent. Route files can only come from continuous optimal
recordings, which means the recording round decides the measurable course set.

**Nothing has been marked yet.** `data/courses_routes/` does not exist;
`scripts/ring_map_stats.py` prints `no course routes under
data/courses_routes`. The apparatus is in place, the data is not.

### A real bug, fixed on the way

`n`, `u` and `c` are bound on the Tk **toplevel** (`timeline_screen.py:573-575`),
and Tk propagates key events upward from the focused widget. **Typing any of
them into a side-panel entry field wrote label records** — `n` an explicit "no
ring visible" negative, `u` an undo/clear, `c` a trim mark. Shipped behaviour
until today.

**Correction 3 — five handlers are guarded, not four.** AST-resolved from the
guard call sites: `_on_key_trim` (1440), `_on_key_mark_ring` (1524),
`_on_key_unmark_ring` (1548), `_on_key_none` (2107), `_on_key_clear` (2119).
Three (`n`, `u`, `c`) were live bugs; `r`/`R` are new and were guarded on
arrival. The guard is `tk_utils.text_input_focused`, matching
`winfo_class()` against `TEXT_INPUT_CLASSES` and tolerant of a focus query
raising during teardown. The test asserts real `tk`/`ttk` widget class strings
are members of that set, so a typo in the frozenset cannot silently disable the
guard.

### Suite

**1113 passed, 2 skipped in 22.30 s** (`.venv/bin/python -m pytest -q`,
measured here). Baseline at `9ec74ee` was 1089 passed / 2 skipped, matching the
2026-09-05 entry; +24 is exactly the new test file, and no existing test was
modified (`git status` shows no tracked test file changed). The two skips are
unchanged and both structural: `run22` retired 2026-09-05, and v1 baseline
checkpoints absent.

### Four claims withdrawn, and the method error behind three of them

Recorded because the *method* error is the transferable part. All four
re-derived here on `g5_vak_opt1` (3,057 ticks, one episode — this is a
single-episode measurement and is not claimed to be more):

| claim as made | measured | verdict |
|---|---|---|
| position is ~20 Hz stale | `x` changes on **97.4%**, `y` on **91.7%** of consecutive tick pairs | withdrawn — generalised from a comment about `facing` |
| `ground_speed` is a dead field | **0 changes in 3,057 ticks**, and the recording is **98.7% gliding** | withdrawn — 0 is correct while gliding |
| `facing` updates at ~16 Hz | **41.1%** of its 1,075 change events are on consecutive frames; the inter-change gap histogram peaks at **1 frame** (441 of 1,074) | withdrawn — a rate cap would show a hard floor at 2–3 frames; there is none |
| the labelled set lacks no-ring and occluded cases | **262** explicit negatives of 1,364 rows; graded occlusion `soft` 102, `clear` 70, `solid` 65, `self` 54, `ring` 11 | withdrawn — all figures exact from `data/vision/index.jsonl` |

The caveat that survives on the fourth: **1,229 of 1,531 boxes carry
`occlusion: None`**, so the axis is graded on **19.7%** of boxes, not all of
them.

The first three share one mistake: **measuring how often a value changes and
reading that as how often it updates.** That only holds for a quantity that is
always changing. Position qualifies; heading and ground speed do not.

A fifth correction is procedural rather than numeric. The implementation agent
was told to resolve courses through `data/course_plan.json`;
`src/mountnav/recorder/plan.py:44` sets `DEFAULT_PLAN_PATH = REPO_ROOT /
"data" / "course_plan_gen5.json"`. The agent checked rather than trusting the
brief. Both files exist and both cover all 13 surviving episodes (106 and 87
entries respectively), so nothing broke — the habit is what mattered.

### What this round did not establish

- **`docs/RECORDER_FREEZE.md` §5 introduces a fourth figure for the same
  deletion**: "the reason 1.27 TB accumulated". The 2026-09-05 entry already
  records three mutually inconsistent totals for the retired episodes — 971 /
  1,135 / 1,613 GB. 1,270 GB is a fourth, and like the others it rests on a
  `du` pass that left no artifact. Flagged, not edited, not reconciled.
- **§2 and §3 of the freeze are specifications, not implementations.** No
  recorder writes a `row -> game_time` index or a sparseness flag today.
  Whether the format survives contact with the recorder is untested.
- **The 25-section / 346 GiB projection assumes the surviving mean.** 2,407.5
  frames is the mean of six clean-optimal `g5_*` episodes, all 43–67 s. A
  takeover section or a longer course moves it, and nothing here bounds by how
  much.
- **The capture ceiling of 45.7 Hz is the best rate observed**, not a measured
  limit of the portal path. It is the maximum over 13 episodes recorded on one
  machine with one backend; no capture-rate experiment was run.

## 2026-09-09 [00:39] — Recorder and trainer disagreed about `clean-optimal`, mode became a first-class field, and the first g6 recordings landed: five complete, not three, with `seq` wrapping again in two of them

Follows the 2026-09-08 recorder freeze (`9ec74ee`) and the course-route feature
(`162a743`). This round made `record_ui` able to produce atlas-round episodes,
and the first ones landed. **The round is not finished: recording was still
running while this was written.** Every count below carries the wall-clock time
it was taken, because three of them moved during the writing.

Working tree state: 13 files modified, **1,215 insertions / 180 deletions**
(`git diff --stat`), plus `data/course_plan_atlas.json` untracked. Nothing
committed yet.

### The conflict that blocked recording — confirmed at `HEAD`, exactly as briefed

Two `SECTIONS` tuples disagreed. Read out of `HEAD` rather than the brief:

- `src/mountnav/recorder/plan.py:75` — `("clean-optimal", "clean-bad", "clean",
  "dirty", "optimal", "dagger", "eval")`
- `scripts/gen5/gen5_common.py:68` — `("clean", "dagger", "eval", "takeover")`,
  with `raise SystemExit(f"unknown section(s) {bad}")` at line 144.

**`clean-optimal` — the section the entire atlas round is built on — was
offered by the recorder and rejected by the trainer.** A full dataset could
have been recorded and then been untrainable. Nothing on the recording path
consulted the trainer's tuple, so the failure would have surfaced only at
training time, after the disk was spent.

Now one definition, imported by both: `SECTIONS_ATLAS = ("clean-optimal",
"dagger", "eval")` for what the UI offers, `SECTIONS_KNOWN = SECTIONS_ATLAS +
SECTIONS_HISTORICAL` for what a validator accepts. `gen5_common.SECTIONS is
SECTIONS_KNOWN` — identity, asserted at `tests/test_recorder_plan.py:213`.
gen5's accepted set was deliberately **widened, not narrowed**; it is the only
guarded trainer, and narrowing it is how an old plan stops loading.

**Correction 1 — `SECTIONS_HISTORICAL` has six members, not the five the brief
implies, and one of them is new to both original tuples.** It is `("clean",
"clean-bad", "takeover", "dirty", "optimal", "manual")`. `manual` appeared in
neither the recorder's nor the trainer's old list; it was added here from the
episode record. So the union is not simply "the two old tuples merged" — it is
that plus one section the code newly declares legitimate.

### Mode became a first-class field

`MODES = ("default", "advanced", "reverse", "challenge", "reverse_challenge")`,
confirmed at `plan.py:130`, ordered as the in-game menu lists them.

This is not a label. **Different modes can have different checkpoint sets** —
advanced and challenge add checkpoints — so a course does not have one route,
it has one per mode. Consequences, all verified in source:

- `PlanEntry.mode` (default `"default"`), written to the manifest. Present and
  correct in all five finished g6 manifests. `session.py:150-158` logs the
  *absence* of a mode out loud rather than stamping `default`, on the stated
  ground that a silently-defaulted reverse flight lands in the default mode's
  ring map.
- The route store is re-keyed `data/courses_routes/<course>/<mode>/<episode>.json`.
  Verified by calling `course_routes.route_path` on all 19 episodes on disk —
  every one resolves to the three-level layout, e.g.
  `data/courses_routes/azure_span_sprint/reverse/g6_azure_reverse_opt1.json`.
  Free to change because **`data/courses_routes/` still does not exist**: no
  route file has ever been written, and no ring has yet been marked. The
  apparatus is in place, the data is not — unchanged from 2026-09-08.
- `scripts/ring_map_stats.py` compares sources only within a mode, and pairs
  ring `i` against `N-1-i` across `default`/`reverse`. Opportunistic, and the
  code says so: on a count mismatch it prints `COUNT MISMATCH` and **skips the
  pairing entirely** rather than truncating to the shorter list, because the
  owner's caveat is that reverse "might not be 1 to 1 on all courses". The
  script is now **196 lines** (109 on 2026-09-08); `course_routes.py` is **339**
  (was 275).

### Naming

`{generation}_{course-first-word}_{mode}_{section-abbrev}{n}`, e.g.
`g6_vakthros_default_opt1`. `RUN_GENERATION = "g6"` is a single constant
(`plan.py:145`).

Round-trip re-derived by calling the functions: `g6_vakthros_default_opt1`,
`g6_azure_reverse_opt1` and `g6_wild_reverse_challenge_opt2` all parse back to
themselves; `run21`, `g5_wild_opt2` and `g3_h4_rearm_wild` all return `None`
rather than mis-parsing. `reverse_challenge` contains the field separator, so
`_MODE_ALT` is built **from `MODES`, longest alternative first** — a bare
`[a-z]+` group stops at `reverse` and a naive alternation matches `reverse`
before `reverse_challenge`.

Course-first-word uniqueness re-derived from the plan files, not taken from the
docstring: `data/course_plan_gen5.json` holds **87 entries over 15 distinct
courses with 0 first-word collisions**, and the atlas plan's **9 courses** also
collide 0 times. The key is safe over the set actually being flown.

**Correction 2 — the collision the brief flags is one of six, not one.** Over
the full historical `data/course_plan.json` (**106 entries, 26 courses**),
`course_key_collisions` returns:

| key | courses |
|---|---|
| `azure` | `azure_span_sprint`, `azure_span_stalom` |
| `caverns` | `caverns_criss_cross`, `caverns_criss_cross_advanced` |
| `frostland` | `frostland_flyover`, `frostland_flyover_advanced` |
| `sundapple` | `sundapple_copse_circuit`, `sundapple_copse_circuit_advanced` |
| `wild` | `wild_preserve_stalom`, `wild_preserve_stalom_advanced` |
| `wingrest` | `wingrest_roundabout`, `wingrest_roundabout_advanced` |

Only `azure` is a genuine two-course clash. The other five are a base course
against its `*_advanced` variant — which under the vocabulary introduced *this
round* is a **mode**, not a course. Two of the five (`frostland`, `wild`) are
courses the atlas round is already flying. Recorded as an observation about the
historical plan; no change made, and no claim here about what the right
representation is.

### The atlas plan, and the regression it fixed — but not by the mechanism the brief describes

`data/course_plan_atlas.json` is the new `DEFAULT_PLAN_PATH` (`plan.py:58`).
`training_gen5.py:83` and `gen5_common.py:56` still point at
`course_plan_gen5.json`, deliberately. `course_plan_gen5.json` is still sitting
at its original path — "becomes archive" is a status recorded in docstrings,
not a file that moved.

Pointing the default at an empty file did break ring marking, and seeding it
fixed that. Re-derived at 00:37, over the 19 episodes then on disk:

| plan | sources | unidentifiable |
|---|---|---|
| empty, centroid pass skipped | `none` x19 | 19 |
| empty, **real centroid pass** | `centroid` x19 | **0** |
| seeded atlas plan | `plan` x19 | 0 |

**Correction 3, and it matters more than the others: the brief's account of the
failure is wrong, and the real failure is worse.** The brief says the episodes
"resolved to course `?` with `source=none`, and `course_routes.route_path`
refuses to write for an unidentifiable course". That reproduces only if the
centroid pass is skipped. `TimelineScreen._resolve_course` does **not** skip it
— it falls back to `group_courses(centroids(...))`, and that code is byte-identical
between `HEAD` and the working tree, so it was live during the regression too.
Running it: 19 centroids computed, **9 clusters**, and every episode resolves
`source=centroid` with a cluster name derived from an *episode directory*
(`dag_river_rapids`, `g5_wild_opt1`, `g6_azure_default_opt1`), because
`derived_name` with an empty plan falls back to the cluster's own name.

`route_path` only refuses `NO_SOURCE` (`course_routes.py:85`). Called with a
centroid-sourced id it returns
`data/courses_routes/dag_river_rapids/default/g5_river_opt1.json` — it writes.
So the empty plan's real failure mode was **silent miskeying into
episode-named course directories**, not a refusal. The guard added the round
before did not cover it. The `~` prefix on `CourseId.display` is the only
signal, and it is cosmetic.

This is reported, not acted on. Nothing was changed, and the seeded plan makes
it unreachable today.

The seeding itself is confirmed: the atlas plan carries the 13 surviving
episodes' rows from the gen5 plan with `mode: "default"` on every one (all
predate the mode field and were flown default), and 13/13 → now 19/19 resolve
`source=plan`, 0 unidentifiable.

### First g6 recordings

**Correction 4 — five episodes are complete, not three. A sixth was being
recorded while this was written.** The brief's table omits
`g6_archive_reverse_opt1` and `g6_iskaara_default_opt1` entirely. This is the
"whole episode missing from a count" failure again, and the reason it happened
is visible in the numbers: the atlas plan read **18 rows at 00:35 and 19 rows
at 00:38**, and `g6_iskaara_reverse_opt1` appeared on disk between two of my own
measurements. The brief was a snapshot of a live process.

Measured at 00:36 (the three briefed rows first, then the two it omitted):

| episode | course | mode | ticks | duration | rate | frames.bin | GiB |
|---|---|---|---:|---:|---:|---:|---:|
| `g6_frostland_reverse_opt1` | frostland_flyover | reverse | 5042 | 117.8 s | 42.80 Hz | 31,132,938,240 | 28.99 |
| `g6_azure_default_opt1` | azure_span_sprint | default | 2963 | 70.7 s | 41.88 Hz | 18,295,695,360 | 17.04 |
| `g6_azure_reverse_opt1` | azure_span_sprint | reverse | 4092 | 97.9 s | 41.79 Hz | 25,266,954,240 | 23.53 |
| **`g6_archive_reverse_opt1`** | archive_ambit | reverse | **5345** | 123.3 s | 43.36 Hz | 33,003,878,400 | **30.74** |
| **`g6_iskaara_default_opt1`** | iskaara_tour | default | **3739** | 87.2 s | 42.88 Hz | 23,087,278,080 | **21.50** |
| `g6_iskaara_reverse_opt1` | iskaara_tour | reverse | *in progress at 00:38 — no manifest* | | | | |

The briefed tick counts and sizes for the three it did list are all correct
(29.0 / 17.0 / 23.5 GiB against 28.99 / 17.04 / 23.53 measured). The integrity
claims hold on **all five**, not just three:

- **100.00% telemetry decode** on every tick of every episode; `decode_failures`
  0 and `dropped_tick_fraction` 0.0 in all five manifests.
- **0 ticks with `seq == -1`** anywhere.
- `game_time` **strictly monotonic with 0 duplicates** in all five.
- `frames.bin` size is an exact multiple of 1072x1920x3 with **rows == n_frames
  == tick count** in all five. No remainder, no unused tail.
- All five recorded at `git_sha` `162a7435`, `addon_version` 0.1.0, resolution
  1920x1072, backend portal, `in_race_gate` true, `speed_rule` true.

**Correction 5 — `seq` is not monotonic in two of the five, and the brief does
not mention it.** `g6_azure_default_opt1` runs 64106 → … → 6751 and
`g6_iskaara_default_opt1` runs 62261 → … → 6792: both crossed the 16-bit
counter mid-recording. This is the wrap the 2026-09-08 entry measured on
`g5_river_opt2` and used to demote `seq` to a diagnostic, reproduced in **2 of
5 brand-new 70–124 s recordings**. The decision it justified is unaffected —
`game_time` is the anchor and is clean — but it is worth stating that the wrap
is common, not a curiosity: at the measured 109–119 seq/s it recurs roughly
every 9–10 minutes of game session, so a recording run of any length will keep
hitting it.

**Correction 6 — the inter-tick gap bound is 0.177 s, not 0.5 s.** The brief's
"no gap over 0.5 s" is true but three times looser than the data. Worst
`game_time` gap across all five is 0.177 s (`g6_frostland_reverse_opt1`); worst
`t_tick` gap is 0.167 s. Per-episode maxima: 0.137 / 0.140 / 0.143 / 0.177 /
0.162 s.

The addon's own `addon_seq_gaps` bookkeeping records **5,219–9,109 missed game
frames per episode** across 2,918–5,293 gap runs. That is the game rendering
faster than the portal capture, already established on 2026-09-08 as measuring
capture health rather than data loss; it is recorded here because it is the
first time it has been read off fresh atlas-format recordings.

**Correction 7 — disk.** `df -B1 /home` reports **1,065,402,728,448 bytes free
= 992.2 GiB / 1.065 TB** at 00:38, against the brief's "1.1 TB". The brief's
figure was right when it was written (the two later episodes cost ~52 GiB) and
is falling in real time as recording continues.

### Suite

**1142 passed, 2 skipped in 29.14 s** (`.venv/bin/python -m pytest -q`,
measured here, exit 0). The +29 against the 2026-09-08 baseline of 1113 is
re-derived independently: the three modified test files went 20 + 21 + 24 = 65
at `HEAD` to 31 + 30 + 33 = 94 now, and `git status` shows no new test file. The
two skips are the same structural pair as before.

### Three bugs made during the mode rename, all caught by the suite

The mode vocabulary was first implemented from a guess (`default, reversed,
medium, hard`); the owner supplied the real in-game names and the rename went
across the tree. Three faults were introduced doing it. The first two are
verifiable in the current tree; the third is verifiable only in its fixed form.

1. **A blanket `\breversed\b -> reverse` rewrote Python's builtin**, turning
   `enumerate(reversed(positions))` into `enumerate(reverse(positions))`. The
   site is `tests/test_viewer_course_routes.py:482` and it is correct now; it is
   also the **only** occurrence of `reversed(` anywhere in `src/`, `scripts/` or
   `tests/`, so a single careless substitution was enough to break it.
2. **String literals like `"g6_wild_reversed_opt1"` were not renamed, because
   `\b` does not fire next to `_`** — underscore is a word character, so there
   is no boundary there to match. **This is the same defect as the
   `\b--dry-run\b` bug fixed in `.claude/hooks/guard_git_add.py` on
   2026-09-02, made a second time.** That file still carries the note at lines
   17–22 explaining precisely this, directly above the `(?<![\w-])--dry-run\b`
   that replaced it. The lesson was written down and then not applied.
3. A test asserted `MODES[:2]` positionally; reordering `MODES` to match the
   in-game menu broke it. It now asserts `{"default", "reverse"} <= set(MODES)`
   (`test_recorder_plan.py:384`) — membership, which is what it meant.

### Open, flagged and not acted on

- **`RUN_GENERATION`'s own docstring says the token is not decided.** It reads
  "**FLAGGED, not decided** … `g6` is a placeholder pending the driver
  conversation's confirmation **before the first recording**". Six recordings
  named `g6_*` now exist. The constant is still a single edit, and every name
  parses, so a rename is mechanical — but the condition the docstring set was
  passed rather than met.
- **Mode coverage is uneven.** Of the four courses recorded, `azure_span_sprint`
  and `iskaara_tour` have both `default` and `reverse`; `frostland_flyover` and
  `archive_ambit` have `reverse` only. A mode without its pair cannot use the
  `i` ↔ `N-1-i` cross-check at all.
- **`kind` is absent from all five g6 manifests** and the corresponding plan
  rows carry `unknown` by dataclass default (the `g5_*`/`dag_*` rows carry
  `human`/`dagger`). Nothing reads it for atlas yet.
- **`azure_span_sprint` is not in the 15-course gen5 set** the first-word key
  was verified against; it collides with the archived `azure_span_stalom`, and
  five further `*_advanced` collisions exist as tabulated above. No collision
  exists among the 9 courses in the atlas plan today.
- **The empty-plan silent-miskeying path described above.** Unreachable while
  the plan is seeded; the guard does not cover it.
- No trainer reads the atlas plan.

### What this round did not establish

- **No route has been marked and no ring map exists.** `data/courses_routes/`
  is absent; every route-path figure above is a resolution, not a file. The
  mode-keyed layout is therefore untested against real marking, and the
  `default`/`reverse` pairing has never been run on data.
- **The recording set is incomplete and was moving during measurement.** Five
  episodes over four courses in two modes, one operator, one session, one
  machine. Nothing here is a sample of anything.
- **The manifest-vs-plan `mode` agreement is only checkable because both were
  written by the same UI in the same act.** There is no independent record of
  which mode was actually clicked in-game, and by the round's own argument
  there cannot be one.
- **Whether `reverse` shares checkpoint locations with `default`** is assumed
  by nothing and tested by nothing; the code is written to report a mismatch
  rather than survive one, and that path has never executed.

## 2026-09-10 [00:13] — The atlas recording set closed at 38 episodes / 124,313 ticks / 19 courses both ways, with 0 decode failures and 0 `game_time` faults — and `seq` wrapped in 5 of them, which the freeze had already ruled out of the join

Continues the 2026-09-09 [00:39] entry, which was written mid-recording and
said so. Recording has stopped; every number below was re-derived from disk
between 00:09 and 00:13 by running the three audit scripts written this round
(`scripts/dev/audit_episodes.py`, `audit_directions.py`,
`audit_truth_sources.py`), not read out of the brief. Where a figure could not
be re-derived it is marked as such rather than repeated.

### The recording set

`audit_episodes.py` over `data/episodes`, prefix `g6_`:

**38 episodes, 124,313 ticks, 19 courses, every course with both a `default`
and a `reverse` clean-optimal.** Shortest `g6_wildStalom_default_opt1` at 1,819
ticks, longest `g6_archive_reverse_opt1` at 5,345. The audit's closing line is
`no conflicts: every episode agrees with its plan row and its manifest` — name
parses back, name ↔ plan row ↔ manifest agree, no orphan rows either way, no
numbering holes, no unresolved key collisions.

Integrity across all 38, one pass over every `ticks.jsonl`:

| check | result |
|---|---|
| telemetry decode failures | **0** |
| `game_time` going backwards | **0** |
| duplicate `game_time` | **0** (would have been reported as a conflict; none was) |
| `frames.bin` size vs `n_frames` × frame shape | exact in all 38 |
| `seq` wraps mid-recording | **5 of 38** |

The five that wrapped: `g6_azureSprint_default_opt1`,
`g6_azureStalom_reverse_opt1`, `g6_iskaara_default_opt1`,
`g6_river_default_opt1`, `g6_river_reverse_opt1`. Every brief figure in this
section reproduced exactly, names included.

That is the freeze's join-anchor decision (`docs/RECORDER_FREEZE.md` §1) tested
against a full set rather than against the two episodes it was derived from:
had `seq` been the key, 5 of 38 episodes would be corrupt, and the corruption
would have been silent because a wrapped counter still joins — onto the wrong
rows.

**Correction 1 — the plan holds 20 courses, not 19.** 48 rows over 20 distinct
courses; 19 of them have the `default`/`reverse` clean-optimal pair. The 20th
is `flowing_forest_flight`, whose only row is `dag_flowing_forest`
(`section: dagger`, `n_frames: 2234`). The episode count of 19 courses is right;
the plan's is not the same number.

### Course-key collisions: the documented risk fired, and the fix is in code

`course_key` carried the collision in its own docstring
(`azure_span_sprint` / `azure_span_stalom`) and shipped anyway; the UI warned
and did not resolve, so the operator typed camelCase by hand mid-recording and
the name did not parse back. Re-derived from `HEAD` now, over the 20 atlas
courses:

- `course_key_collisions` returns exactly two bare-key clashes over the atlas
  plan: `azure` → {`azure_span_sprint`, `azure_span_stalom`} and `wild` →
  {`wild_preserve_circuit`, `wild_preserve_stalom`}.
- `course_key(c, among=courses)` resolves both from the first word the rivals
  do *not* share: `azureSprint`/`azureStalom`, `wildCircuit`/`wildStalom`.
  Non-colliding courses are untouched (`ravine_river_run` → `ravine`).
- `_RUN_NAME_RE`'s course group is `[a-zA-Z0-9-]+` (`plan.py:181`), and
  `RunName.__str__` formats the fields directly rather than re-keying — the
  re-key lowercased the disambiguator away and broke round-trip identity.
  `parse_run_hint("g6_azureStalom_reverse_opt1")` now round-trips to itself,
  and so does the hyphenated `g6_ravine-river-rum_default_opt1`.
- The narrower miss in the same round is visible in the code as a comment and
  in behaviour: hyphens are **not** folded in `normalize_name` (folding them
  broke `clean-optimal`, since sections run through the same function);
  splitting on either separator lives in `_words` (`re.split(r"[_-]", ...)`).
  `normalize_name("clean-optimal")` returns `clean-optimal`.
- `tests/test_recorder_plan.py:473`
  `test_atlas_plan_names_agree_with_their_rows_and_manifests` exists and
  passes. `tests/test_recorder_plan.py` + `tests/test_viewer_course_routes.py`:
  **72 passed in 3.46 s**, exit 0.

**Not re-derivable: "7 of 21 g6 rows disagreed with their own names."**
`data/course_plan_atlas.json` was untracked until `f7fb7ef`, which is the
commit that already contains the renames, so git holds no pre-rename state and
the disk holds only the corrected names. The claim is consistent with what the
test and the audit check for, and with the docstrings written this round, but
the count of 7 could not be measured from anything on disk today.

### Direction established from path order, and one brief number is wrong by a factor

`audit_directions.py` over 48 episodes with positions. The method is the second
one: endpoint comparison assumed a point-to-point course and every course here
is a loop, so every pair tripped the loop guard. Replacement is arc-length
resampling to 400 points, nearest-neighbour matching of B onto A, circular
unwrapping of the matched index steps, mean sign in [-1, 1], with a 120 yd
median-overlap gate applied first.

**Correction 2 — there are 19 g6 `default`/`reverse` pairs, not 33.** The audit
makes **39 comparisons** in total (28 OPPOSITE, 11 SAME); 19 of them are
g6-vs-g6, one per course, and the other 20 involve `dag_*` or `g5_*` episodes.
33 is not the count of anything the audit produced.

The verdicts hold regardless:

- **All 19 g6 `default`/`reverse` pairs are genuinely opposite.** Scores
  |0.92|–|1.00|, overlaps 3–11 yd, zero inconclusive.
- Across all 39 comparisons: scores |0.89|–|1.00|, overlaps 3–29 yd, **zero
  inconclusive and zero disagreements with a label anyone typed.** Those two
  extremes are both `dag_*` comparisons (`dag_emerald_gardens` at +0.89,
  `dag_frostland_flyover` vs the reverse at 29 yd), so the range the brief
  quotes is the all-pairs range, not the g6 one.
- The three `g5_*` duplicates are SAME direction as the g6 default they were
  paired against: `g5_river_opt1` +1.00, `g5_vak_opt1` +1.00, `g5_wild_opt1`
  +0.98. True duplicates, not one of each mislabelled.

Confounds worth stating: `mode` is typed before the flight and nothing verifies
it, which is why this method exists; but the method only establishes *relative*
direction between two paths. Nothing in the data says which of the two the
game calls `default` — that still rests on the operator's label for one member
of each pair. And `dag_*` sections were compared whole, not trimmed to the
race, so their overlaps (8–29 yd) are looser than the g6 pairs' by construction.

**Not re-derivable: "five courses had a `reverse` recording and no `default`."**
All 19 now have both; the deficit the audit was written for no longer exists on
disk.

### The three promoted g5 clean-optimals — and the selection rule did not do what it says

`g5_river_opt2` → `g6_river_default_opt1`, `g5_vak_opt2` →
`g6_vakthros_default_opt1`, `g5_wild_opt2` → `g6_wildStalom_default_opt1`, each
manifest now carrying `mode: default` and full-resolution `frame_shape
[1072, 1920, 3]`. Confirmed by reading the three manifests. `archive_ambit` and
`frostland_flyover` had only `dag_` runs in the default direction — the
direction audit scores `dag_archive_ambit` +1.00 and `dag_frostland_flyover`
+0.94 against their g6 defaults — and were re-flown rather than reused.

**Correction 3, and it is the one that matters: "the faster run of each pair was
kept (fewer frames at a fixed 45.7 Hz)" is wrong in both halves.** The capture
rate is not fixed. 45.7 Hz is the portal *ceiling* (`RECORDER_FREEZE.md:65`);
measured over these six episodes it ranges 40.40–45.73 Hz. So frame count is
not a duration proxy, and using it picked wrong. Measured from `game_time`
span and from the game's own `race_time`:

| course | kept | ticks | race_time | archived | ticks | race_time | kept is |
|---|---|---:|---:|---|---:|---:|---|
| river_rapids | `g6_river_default_opt1` | 2221 | **50.5 s** | `g5_river_opt1` | 2441 | 56.0 s | 5.5 s faster |
| vakthros_ascent | `g6_vakthros_default_opt1` | 3019 | **66.6 s** | `g5_vak_opt1` | 3057 | 66.6 s | a tie |
| wild_preserve_stalom | `g6_wildStalom_default_opt1` | 1819 | **44.9 s** | `g5_wild_opt1` | 1888 | 43.0 s | **1.9 s slower** |

`wild_preserve_stalom`'s kept run has 69 fewer frames and is 1.9 s slower,
because it was captured at 40.40 Hz against the other's 43.69 Hz. Reported, not
acted on: which duplicate belongs in the training set is the owner's call, and
nothing was renamed or moved on the strength of this.

### The half-resolution archive

Three unchosen duplicates copied to `data/archive/` at 960x536 by
`scripts/dev/downscale_episode.py`. 960 because it is the largest resolution
any machine consumer reads — `train_yolo.py --imgsz` defaults to 960
(`scripts/hybrid/train_yolo.py:72`), DINO 252x448, the policy 144x256
(`RECORDER_FREEZE.md:136`).

**Correction 4 — 42.48 GiB → 10.62 GiB, not 10.7 GiB, and 4.0x is exact for the
frames only.** Measured with `du -sb`: 45,611,184,546 → 11,406,324,342 bytes,
a **3.999x** whole-directory ratio. `frames.bin` alone is exactly 4.000x in all
three (15,072,491,520 → 3,768,122,880 and so on, to the byte), which is what an
exact 2x halving in both axes gives; the directory ratio falls short of 4
because `ticks.jsonl` and the policy files are copied unchanged.

Re-verified here: all three `ticks.jsonl` are **md5-identical** between source
and archive (`76c3cf52…`, `fff6daad…`, `4936b101…`). The frame verification —
24 sampled frames per episode re-derived with `INTER_AREA` and compared, 0
mismatched — could **not** be re-derived without re-reading 42 GiB; what is
verifiable is the mechanism: `--verify` defaults to 24
(`downscale_episode.py:142`), the comparison is `np.array_equal` against a
freshly-resized source frame, and a mismatch returns exit 1. The originals are
still in `data/episodes/` — nothing was deleted.

### The instruction-layer restructure

`CLAUDE.md` **513 → 64 lines**, confirmed against git: `8e38367:CLAUDE.md` is
513, `f7fb7ef:CLAUDE.md` is 64.

**Correction 5 — resident instruction totals 212 lines, not ~207.** `wc -l` of
what actually loads every session: CLAUDE.md 64 + `scope.md` 19 +
`collaboration.md` 59 + `execution.md` 32 + the `@`-imported
`docs/ACTIVE_STAGE.md` 38. The three path-scoped files (`python.md` 38,
`docs.md` 29, `recorder.md` 31, each with `paths:` frontmatter) are not in that
total and load only when a matching file is opened.

The design constraint recorded this round — a prohibition can never be
path-scoped, because a `paths:` rule fires when a matching file is *read*, one
step too late to have prevented the read — is a property of the mechanism, not
a measurement, and is left as stated.

`scripts/dev/audit_truth_sources.py` run now: **13 findings across 2
documents**, matching the brief. Broken down, and the real ones are exactly the
ones claimed:

- `PROJECT.md` L7, L525, L1054 — three stale markers declaring Phase 13 / gen5
  the current phase.
- `PROJECT.md` L504, L965, L1138, L1253, L1257 — five citations of `review.txt`,
  which resolves to nothing in the tree.
- Four other dangling paths in `PROJECT.md` (`addon/fields.lua`,
  `scripts/view.py`, `data/labels/ring_bboxes.json`,
  `data/labels/ring_labels.json`) and one prose match in `docs/README.md` L4.

**Not re-derivable: "230 findings on the first run."** The script has been
corrected twice since; only the current 13 can be measured.

### Open, flagged, not acted on

- `flowing_forest_flight` has a `dag_` run and no g6 clean-optimal in either
  mode. Whether it belongs in the 19-course set is the owner's call.
- `PROJECT.md` still declares Phase 13 / gen5 current, in three places.
- No trainer reads the atlas plan: `training_gen5.py:83` still resolves
  `DEFAULT_PLAN_PATH` to `data/course_plan_gen5.json`.
- The route-store centroid gap from the last entry is unchanged:
  `route_path` only refuses `NO_SOURCE`, so with no plan entry it accepts a
  course name derived from an episode name and silently miskeys.
  `data/courses_routes/` still contains nothing but its `README.md` — no ring
  has been marked.
- The `wild_preserve_stalom` duplicate selection above.

### What this round did not establish

- **No ring map exists.** 38 clean recordings, zero marked routes; the
  `default`/`reverse` pairing check has still never run on data.
- **One operator, one machine, one session set.** Every integrity figure here
  describes this apparatus, not recording in general.
- **Direction is relative, never absolute.** The audit proves the two members
  of a pair run opposite ways; which one the game calls `default` is still an
  unverified human label on one member of each pair.
- **Nothing has been trained on any of it.** 124,313 ticks is a dataset size,
  not a result.

## 2026-09-10 [17:06] — The atlas trainer would have trained on the held-out course, with a non-baseline architecture, and called it gen5; all fixed, the join moved to `game_time` with 124,313 of 124,313 ticks unchanged, and the first atlas policy `g6_baseline` scores holdout RMSE 0.726 against repeat-previous's 0.688

Follows the 2026-09-10 [00:13] entry, which closed the recording set with
"nothing has been trained on any of it". This round took the path from those
38 episodes to a checkpoint, and found five faults on the way, each of which
would have trained without an error. Every number below was re-derived between
16:59 and 17:06 from the code, the caches and the checkpoints, or read off the
run logs where only a log holds it; where the brief and the measurement
disagree, the measured figure is used and the disagreement is said.

Working tree: **23 files modified, 652 insertions / 114 deletions**
(`git diff --stat`), nothing committed; `HEAD` is still `c5814ac`. That matters
for provenance: `g6_baseline.pt` records `git_sha: c5814acc…`, but it was
trained from the uncommitted tree, and the two changes that shaped it (the
`LIVE_BASELINE` default and the `game_time` join) exist in no commit yet.

### Owner decisions taken this round

- **Holdout = the course `wild_preserve_stalom`, both modes** —
  `g6_wildStalom_default_opt1` and `g6_wildStalom_reverse_opt1`, in
  `data/stages.json` `atlas.holdout` (confirmed there). Chosen knowing that
  `wild_preserve_circuit`, a training course, flies the same terrain.
- **Raw frames are retained, not deleted.** Overrules `RECORDER_FREEZE.md` §5's
  staging-tier rule; the freeze and `.claude/rules/recorder.md` now say so.
  Compression is considered only after labelling at 960 px has been tested.
- **Speed does not decide between duplicate flights.** The kept
  `wild_preserve_stalom` default stays, although the archived one is 1.9 s
  faster by `race_time` (measured in the previous entry).

**Correction 1 — the terrain-overlap distances.** Episode centroids
(`viewer.courses.episode_centroid`, default stride 10) put Circuit **123.6 yd**
from Stalom in `default` and **151.9 yd** in `reverse`, and the two course means
**137.8 yd** apart. The brief's 124 yd is the default-mode pair only. Its second
half — "every other course 3,176–4,724 yd away" — **does not reproduce under any
definition tried**: the next-nearest course to Stalom is
`sundapple_copse_circuit` at 921–929 yd (per-mode) / 925 yd (course mean), and
the farthest is `archive_ambit` at 5,943–5,991 yd. That range is quoted
verbatim in the `stages.json` description. Two confounds on every such figure:
the telemetry carries `x`/`y` and **no map identifier**, so a distance between
courses on different game maps is not a physical distance; and Stalom–Circuit is
not the only close pair — `flashfrost_flyover` and `ruby_lifeshrine_loop`, both
training courses, sit 224.6 yd apart.

### Five faults, each of which would have trained silently

**1. The held-out course was in the training set.** Reproduced by calling
`select_episodes(sections=("clean-optimal",), holdout=<the two Stalom episodes>)`
against `HEAD:data/course_plan_atlas.json` and against the working copy:

| plan | train | holdout | non-g6 in TRAIN | `course_overlap` |
|---|---:|---:|---|---|
| `HEAD` (48 rows) | **39** | 2 | `g5_river_opt1`, `g5_vak_opt1`, `g5_wild_opt1` | `('wild_preserve_stalom',)` |
| fixed (45 rows) | **36** | 2 | none | `()` |

The three archived g5 duplicates kept `clean-optimal` plan rows; the plan row is
the only thing that makes an episode trainable, so all three walked in.
`g5_wild_opt1` is a Stalom flight. The selector *reported* the overlap and
returned the selection anyway — a report is not a refusal. Fix: the three rows
dropped (clean-optimal rows 41 → 38). The guard is
`tests/test_recorder_plan.py:516`
`test_atlas_training_selection_is_exactly_the_g6_set`, which reads the real plan
and skips when there is none; its failing half was not run against the `HEAD`
file, but the table above is the same computation and yields three non-g6 names.

**2. Every atlas artifact claimed to be gen5.** Confirmed in the diff:
`observe_gen5`, `emit_gen5` and `train_policy_gen5` each wrote a literal
`"gen5"`. Now `plan.generation_of(name)`, which returns the leading `g\d+`
token or `"unknown"`. On disk: the detection variant's `meta.json` says
`episode_generations: ["g6"]`, every observation meta carries
`episode_generation` plus a separate `detector_stage: "hybrid"`, and the
checkpoint says `generation: "g6"`. Nothing routes on the field — confirmed:
`live_v2.perception_generation` decides on `perception` / `feature_spec`, and no
other reader of a checkpoint's `generation` exists in `src/` or `scripts/`.

**3. The trainer's defaults were not the baseline architecture.** At `HEAD`,
`--spec WITH_PASSAGE` (14 columns) and `--gate any`. All three surviving
policies carry 18 columns and `gate: sliding` in their meta. Added
`features_v2.LIVE_BASELINE = WITH_PASSAGE + ("@cur.recency:0.30",
"@nxt.recency:0.30", "@glide_decel", "@boost")`, now the default, with
`--gate sliding`. Verified by loading all four checkpoints: `feature_spec.columns
== list(LIVE_BASELINE)` is **True for `g3_pass_split`, `g5_bigdata`,
`g5_gen3clean` and `g6_baseline`**, and `gate_cols` is `[14, 15]` in all four —
the two recency columns, which is why their position in the tuple matters.

**Correction 2 — "of 17 hyperparameters compared, only these two differed".**
The comparison log compared 17 and flagged **three**; the third, `history`
(default 1, baseline `None`), is an artefact of where it is stored — the
baselines keep it inside `feature_spec`, where it is 1 in all four checkpoints.
So two real differences, as briefed, but not what the tool printed. Independently,
loading the four checkpoints: every architecture key (`kind`, `horizon`,
`hidden`, `input_hw`, `input_dim`, `vec_embed`, `img_embed`, `gate_col`,
`gate_cols`, `gate_alpha`, `freeze_backbone`, `vec_drop`, `vec_scale`) and every
optimisation key (`epochs` 8, `lr` 3e-4, `weight_decay` 1e-4, `batch_size` 64,
`loss` smooth_l1, `seed` 0, `stride` 2, `target_shift` 1, `gate_tau` 0.3,
`detections` variant) is identical. The meta differences are `purge_ticks` (null
for `g6_baseline`, 9 for the g5 pair — they used a segment holdout, where purging
applies; an episode holdout has nothing to purge) and a set of keys
`g3_pass_split` predates.

**4. The policy trainer ignored `stages.json`'s holdout** while the detector
trainers read it. `resolve_holdout` now falls back to the active stage's holdout
when neither `--holdout` nor `--holdout-fraction` is given; an explicit empty
`--holdout` still means "none by episode". Seen working in the run log (`holdout
from data/stages.json (stage 'atlas'): [...]`). A missing name refuses with
`--{door}: no episode at {p}` (`training_gen5.py:200`). **The `stages.json`
description written this same round still says "the POLICY trainer does not,
and must be given --holdout explicitly"** — stale on arrival; not edited here.

**5. The route-store centroid miskey** — the path the last two entries reported
and left open. `course_routes.course_name` now raises for any `CourseId` whose
source is not `PLAN`. This **reverses a documented choice**: at `HEAD` the test
`test_a_derived_course_name_is_writable` carried the docstring "A
centroid-derived name is a guess, but it is a NAME"; it is replaced by
`test_a_centroid_derived_course_name_is_refused` and a test of the exact
episode-named shape. `TimelineScreen._load_route_marks` had to widen in the same
change (`!= PLAN` rather than `== NO_SOURCE`) because it runs on open and the new
refusal would otherwise crash the viewer on any unplanned episode; there is a
test for that too.

### The join moved from `seq` to `game_time`

Detection rows now carry `game_time`; the trainer keys it in integer
milliseconds (`game_time_key`), raises on a duplicate, and falls back to `seq`
only for a set with no `game_time`. Re-derived over all 38 episodes by aligning
each tick both ways against the current detection set:

- `game_time` present on every row in **38 of 38** detection files.
- **124,313 of 124,313 ticks receive the identical row object under both joins;
  0 ticks unmatched.** The five `seq`-wrapping episodes join identically because
  none is long enough for the counter to repeat a value — wrap there made `seq`
  non-monotonic, not ambiguous.
- Independent confirmation from the logs: the one-epoch smoke run (16:49, before
  the re-emit at 16:53, so on the older `seq`-keyed detections) and the full run
  (16:57) both print **epoch-1 `train_loss=0.1436`** at seed 0. Both emits
  report the same detection rates to the frame.

The migration covers the gen5 training path only. `training_v2.py` (the older
trainer) and `viewer/suggestions.py` still join through
`features_v2.read_detection_rows` / `align_to_ticks`, keyed on `seq`.

### Found, measured, not fixed

**The freeze's §2 (`frames_index`) and §3 (sparse takeover storage) were never
implemented.** `frames_index` appears in `src/`/`scripts/`/`tests/` only in
`emit_gen5.py`'s docstring and refusal message and in one test; no writer
exists, and none of the 48 episode directories has one. Harmless so far: **38 of
38 atlas episodes are dense** (`n_frames == len(ticks)`, re-checked), and
`EpisodeWriter.write` writes one frame per tick. `emit_gen5.row_game_times`
refuses a non-dense episode rather than guess. The freeze now carries a dated
implementation-status table.

**`@facing_rate` holds the last turn rate across an unchanged heading.** Its
design assumed ~20 Hz telemetry. Re-measured on the same **124,161 in-race
ticks** (of 124,313; 152 are out of race), with the column's own code:

- **40.5%** of the 39,780 intervals between successive in-race heading changes
  are one tick long (26.7% two ticks). A 20 Hz cap at 40+ Hz capture would make that ~0%.
  Reproduces the brief's 40%.
- Equal-heading runs of ≥ 10 ticks: **35.3%** of in-race ticks (43,889) counting
  every tick of the run, or **31.8%** (39,497) counting only ticks that repeat
  the previous heading. The brief's figure is the first definition.
- **Correction 3 — the held-turn figure is 23.5%, not 39.6%.** Ticks where the
  heading equals the previous tick's *and* `|@facing_rate| > 10 deg/s`:
  **29,209 of 124,161 in-race ticks = 23.5%** (34.6% of the 84,305 in-race ticks
  whose heading is unchanged). Using `game_time` instead of `t_tick` as the
  clock gives 23.3%. No definition tried reproduces 39.6%: thresholds of
  1–10 deg/s over in-race ticks give 55.6%–23.5%, and over unchanged ticks
  81.9%–34.6%. The phenomenon is real and large; the number is not the one
  briefed. **39.6% is already written into `features_v2.FacingRate`'s docstring
  and `PROJECT.md`'s Phase 14 section.** Neither was edited here.
- Kept as-is deliberately: every surviving checkpoint was trained on and flies
  with this behaviour, so changing it in place would silently change their live
  inputs. Four docstrings were rewritten to say so.
- `@glide_decel` shares the premise, not the problem: **84.0%** of the 85,318
  intervals between in-race speed changes are one tick, and the smallest non-zero step is
  **0.05**, the field's resolution (`fields.py`: `glide_speed` scale 0.05).

Separately, the rewritten `FacingRate` docstring says heading "resolves to 0.001
deg". The field table says `facing` is 16-bit with scale 0.0054931640625 —
**360/65536 ≈ 0.0055 deg**. 0.001 is `game_time`'s scale.

**`@facing_rate` spikes.** Minimum over all 38: **−2,793.3 deg/s**
(`g6_emerald_reverse_opt1`, 2 ticks from the end). Over the 36 training episodes
(**119,178 ticks**), **10** exceed 500 deg/s. **9** are in the last 0–2 ticks of
an episode with `in_race = False`, and `require_in_race` keeps them out of every
chunk. **The 10th is not**: `g6_azureSprint_default_opt1` tick 1026, in race,
1,936 ticks from the end, −545 deg/s. The brief does not mention it; one tick in
119,178, reported for completeness.

**Correction 4 — "only 144 out-of-race ticks exist"** holds for the 36 training
episodes; across all 38 it is 152. The 144 still reach normalisation, because
`fit_normalization` fits on whole episode matrices: `@facing_rate`'s std is
**1.044x** what it is over in-race ticks alone, every other normalised column
0.999–1.004x. (`is_gliding` and `is_falling` move 1.026x / 1.016x, but they are
binary and carry `norm_std` 1.0 — not normalised.)

### Caches built

| cache | measured |
|---|---|
| observations, hybrid detectors, all 38 | 124,313 frames = every tick once, 0 sentinel `seq`, 1,647.5 s = **27.5 min**, **13.25 ms/frame** (run log); `data/observations_atlas/` **850,334,020 B** |
| frame cache 144x256, all 38 | 767,597,967,360 B of raw `frames.bin` read → **13,748,035,634 B**, 55.8x (log prints 56x). An additional copy; raw untouched |
| detections, variant `density_lb050_p098_pk050_cur020_nex040` | the baselines' exact variant (all four checkpoints' meta); `current` on **90,024 / 124,313 = 72.4%**, `next` on **25,679 = 20.7%** |

**Correction 5 — the observation store is 850.3 MB (810.9 MiB), not 812 MB.**
`du -sb` and the per-episode sum from the run log (850.4 MB) agree with each
other and with neither unit reading of the brief's figure.

### The first atlas policy: `data/models/atlas/policies/g6_baseline.pt`

Read from the checkpoint meta, loss curve from the run log (the checkpoint does
not store per-epoch loss; the only record is the log):

- **Train: 36 episodes over 18 courses, 58,534 chunks** (119,178 ticks).
  **Holdout: 2 episodes, 2,529 chunks** (901 + 1,628; 1,819 + 3,316 ticks).
  `course_overlap_train_holdout: []`. Every door `discover`, the two holdout
  episodes `discover+holdout`.
- 8 epochs, 186 s wall. `train_loss` 0.1436 → 0.1304 → 0.1258 → 0.1228 → 0.1203
  → 0.1185 → 0.1166 → **0.1150**.
- Architecture and optimisation identical to the three hybrid survivors (see
  fault 3); detectors are the hybrid stage's (`stage: "hybrid"`), atlas has none.

Holdout, degrees:

| predictor | rmse | yaw | pitch | cmp_yaw | cmp_pitch | amp_yaw | amp_pit |
|---|---:|---:|---:|---:|---:|---:|---:|
| **policy** | **0.726** | 0.809 | 0.632 | 5.312 | 4.198 | 0.62 | 0.38 |
| repeat_prev | 0.688 | 0.801 | 0.552 | 5.203 | 3.395 | 0.99 | 0.88 |
| zero | 0.903 | 1.100 | 0.649 | 7.964 | 4.358 | 0.00 | 0.00 |
| train_mean | 0.903 | 1.100 | 0.649 | 7.964 | 4.358 | 0.00 | 0.00 |

As measurements: the policy's error is below `zero` / `train_mean` on every
error column, and **above `repeat_prev` on every error column** — rmse by 0.038,
pitch by 0.080, yaw by 0.008, both compound columns too. Its output std is 0.62
(yaw) / 0.38 (pitch) of the human target's (`amp_*` in `policy/eval.py:39`). The
one-epoch smoke run scored 0.749 on the same holdout. No conclusion is drawn
here; two facts qualify every number in the table:

- **It cannot be ranked against the hybrid baselines on this holdout.** Read from
  their meta: `g5_bigdata` lists **29** `wild_preserve_stalom` training
  episodes, `g5_gen3clean` **26**. `g5_bigdata`'s include `g5_wild_opt2` — the
  flight now named `g6_wildStalom_default_opt1` — whose non-held-out segments it
  trained on, so it has seen most of one atlas holdout episode itself, not just
  the course. `g3_pass_split`'s `train_episodes` is 93 bare names with no course
  field; 15 of them contain `wild`, and **none of those 15 exists on disk**, so
  its exposure cannot be verified.
- **Offline RMSE's relation to live flight quality is itself open** in this
  project. This checkpoint has not been flown.

Sample size: one course, two episodes, 2,529 chunks, one seed, one training run.

### Also this round

- `scripts/dev/audit_truth_sources.py`, run now: **0 findings across 27 live
  documents; 3 numbered phase markers, all naming Phase 14.** The 13 findings of
  the [00:13] entry went as follows: 3 stale markers resolved by editing
  `PROJECT.md` (it gained a Phase 14 section); `addon/fields.lua` fixed by
  correcting the path; 8 (`review.txt` ×5, `scripts/view.py`, two old label
  paths) **suppressed by a 4-entry allowlist**, each with a reason; the
  `docs/README.md` L4 match suppressed by the new rule that an unnumbered marker
  carries no claim. The check now fires only on **disagreement**, and its
  docstring states the limit: **it cannot see markers that are consistently
  stale** — all three said Phase 13 on 2026-09-09 and would have passed.
- Suite: **1168 passed, 2 skipped in 22.97 s**, exit 0, run here. Matches the
  brief; +26 on the 1142 of 2026-09-09.

### Open, flagged, not acted on

- The `stages.json` atlas description quotes "3,176–4,724 yd", which does not
  reproduce, and says the policy trainer ignores the holdout, which is no longer
  true.
- `features_v2.FacingRate`'s docstring and `PROJECT.md` Phase 14 carry 39.6%;
  measured 23.5%. The docstring's "0.001 deg" heading resolution is 0.0055.
- `g6_baseline` was trained from uncommitted code; its `git_sha` names a commit
  that does not contain the defaults it used.
- The `seq` join survives in `training_v2.py` and `viewer/suggestions.py`.
- Freeze §2/§3 unbuilt — belongs before any sparse or DAgger recording.
- One in-race `@facing_rate` spike (−545 deg/s) reaches training.
- No ring map yet; `data/courses_routes/` still holds only its README.

### What this round did not establish

- **Whether `g6_baseline` flies.** Offline numbers only.
- **Whether it is better or worse than anything that has flown.** No baseline has
  a clean score on this holdout, and building one is not something this entry
  decides.
- **Anything about generalisation to unseen terrain.** The held-out course
  shares terrain with a training course, and distances between courses carry no
  map identity.
- **Variance.** One seed, one run; the 0.023 gap between the smoke run's and the
  full run's policy RMSE is the only spread measured, and it is across epochs,
  not seeds.

## 2026-09-10 [17:38] — Addendum to [17:06]: `g6_baseline` retrained from the clean commit `4671d15` is bit-identical to the dirty-tree one (126 of 126 state-dict tensors, max difference 0), and the atlas caches moved to `data/{observations,detections}/atlas/`, the only place the labeller looks

A correction to the [17:06] entry, which is out of date in three places: the
cache paths it names, the provenance of `g6_baseline`, and the `seq` reader it
listed as open. Everything below was re-derived between 17:30 and 17:38 from the
code at `HEAD` (`4671d15`, tree clean), the two checkpoints, the detection cache
and the run logs. Where the brief and the data differ, the data is used and the
difference is stated.

### The caches moved

[17:06] names `data/observations_atlas/` (850,334,020 B) and a detection variant
under `data/detections_atlas/`. Neither directory exists any more. They are now
`data/observations/atlas/` and `data/detections/atlas/`, with 38 episode
directories each. The `_atlas` siblings copied the gen5 pattern
(`observations_gen5/`), but `viewer.suggestions` resolves
`data/detections/<stage>/`, so the labeller could not see any atlas detection and
would have shown no suggestions on every atlas frame. The variant was re-emitted
into the new root: its `meta.json` has `written_at 2026-09-10 17:12:34`,
`obs_root data/observations/atlas`, and 124,313 rows over the 38 files.
`SuggestionSource.for_stage("atlas")` is `available`, opens
`density_lb050_p098_pk050_cur020_nex040`, and serves `g6_river_default_opt1`
frame 1200 one `current` suggestion at confidence **0.949**. No reference to either
old path survives outside this devlog (searched `src/`, `scripts/`, `tests/`,
`docs/`, `PROJECT.md`, `data/stages.json`, `.claude/`). The gen5 scripts' default
roots are still `data/observations_gen5` / `data/detections_gen5`
(`gen5_common.py:62-63`). The atlas roots are passed explicitly, as
`docs/TRIVIA.md` now says.

### `features_v2.read_detection_rows` hardened, not migrated

It used to build `{seq: row}` naively. Every `seq = -1` row collapsed onto key -1
and was handed to every sentinel tick, and a repeated `seq` let the later row win
without a sound. Now sentinels are dropped and a repeated real `seq` raises
`ValueError`. It is the labeller's reader, and also the reader of `training_v2.py`
(the older trainer). The brief named only the labeller. The gen5 trainer has its
own `training_gen5.read_detection_rows`, keyed on `game_time`, and does not import
this one. The catch in `SuggestionSource._rows_for` (`except (OSError, ValueError)`)
already existed (2026-08-27). A raise shows an empty list with the note
`v2 cache unreadable: …`.

Over today's 38 atlas detection files: **0 sentinel rows, 0 episodes with a
repeated `seq`, 0 rows without `game_time`**, and the hardened reader raises on
none of them. So nothing changes on atlas data. The [17:06] open item still stands
in narrower form: `viewer/suggestions.py` and `training_v2.py` still join on `seq`.
They are guarded now, not moved to `game_time`.

### Provenance: `+dirty`, and the retrain

`recorder.session.git_sha()` now appends `+dirty` when
`git status --porcelain --untracked-files=no` is non-empty. It fixes the defect
[17:06] found in its own verification: the first `g6_baseline` recorded
`c5814acc…`, a commit that contains neither the trainer defaults nor the
`game_time` join it was trained with. The same function stamps every recorder,
actuation and live-control manifest as well as all three trainers. Nothing in
`src/`/`scripts/`/`tests/` parses the field back, and `RECORDER_FREEZE.md` does
not mention it.

`4671d15` was committed at 17:29:24. The retrained
`data/models/atlas/policies/g6_baseline.pt` records `trained_at 17:32:47`,
`git_sha 4671d1536b93…` with no suffix (so the tracked tree was clean at training
time), and `det_dir data/detections/atlas/density_lb050_p098_pk050_cur020_nex040`,
which exists. It was compared against the first checkpoint, which is still on disk
where it was set aside (`trained_at 16:57:16`):

- **126 of 126 state-dict entries identical under `torch.equal`**: 106
  floating-point tensors, max abs difference **0.0** (the brief's "106 of 106"),
  plus 20 BatchNorm `num_batches_tracked` counters, 11,339,172 elements in all.
  Every architecture key is identical.
- The meta differs in exactly five keys: `det_dir`, `det_root`, `stage_source`
  (the path move), `git_sha` and `trained_at`. `holdout_metrics` is identical, so
  the [17:06] table stands unchanged: policy rmse 0.726, repeat_prev 0.688, zero
  0.903, amp_yaw 0.62, amp_pit 0.38.
- The loss curves come from the two run logs, since the checkpoint does not store
  them. They are identical at every epoch, 0.1436 → 0.1150. Wall time was 186.0 s
  and 185.7 s.

What this measures: two seed-0 runs on this machine gave the same weights, so the
path move and the other code changes between 16:57 and 17:32 did not change the
model. **It does not test the `seq` → `game_time` join, which the brief credits
it with.** Per the [17:06] timeline, the first run (16:57) came after the 16:53
re-emit that put `game_time` on every row, and the trainer joins on `game_time`
whenever it is present. So both runs used `game_time`. Neither log prints the join
key. The evidence that the join changed nothing is still what [17:06] gave:
124,313 of 124,313 ticks got the same row, and the smoke run on `seq`-keyed
detections had the same epoch-1 loss. The reader hardening could not have shown up
here either, because the gen5 trainer does not call that reader. Determinism rests
on n = 2 runs.

### Corrections to [17:06]'s open items

The corrections were made before `4671d15` and are in it. The `FacingRate`
docstring now carries 23.5% (with 39.6% named as a wrong first estimate) and
0.0055 deg. `PROJECT.md` Phase 14 carries 23.5%, 138 yd (Circuit) and 925 yd
(next-nearest). The `stages.json` atlas description carries 138 / 925 yd, and it
now says both the detector and policy trainers default to its holdout.
"3,176–4,724 yd" is gone.

### The suite, and the runs that died

The suite was re-run here: **1171 passed, 2 skipped in 22.06 s**, exit 0.

Three earlier full-suite outputs end in `[killed]` at 61–67% (17:14:40, 17:15:16,
17:17:20). A fourth killed output, at 17:16:14 after 40 tests, does not record
what it ran. The logs do not record why they were killed, and the system journal
for that window was not readable from here, so **"killed for low memory" could not
be confirmed**. A per-test RSS monitor (a pytest hook) then ran the full suite at
1171 passed, 2 skipped. It printed exactly one line: 1,597 MB after a +706 MB step
at `test_training_gen5.py::test_end_to_end_training_records_its_own_composition`.
That test alone peaks at 1,616,540 KB MAXRSS. The hook prints only on a step over
150 MB or on RSS over 4,000 MB, so it shows that the suite never passed 4 GB and
took one large step. It does not give an exact peak, and a slow climb under 4 GB
would not have printed. The two hypotheses the brief records as wrong along the
way, page cache and accumulation across tests, could not be re-derived. The
monitor's output agrees with the second being wrong. The outside source of the
pressure was not attributed.

## 2026-09-11 [01:13] — `g6_baseline`'s first two flights on the Stalom holdout: takeover 14.8% / 12.6%, 0 policy losses, and no recovery once off the line; mode-exclusive models trained (holdout RMSE 0.738 / 0.747 against 0.726) and flown, not scored; the label view names courses from the plan alone

Follows the [17:38] addendum. Re-derived up to 01:13 from the code
(`HEAD` `4671d15`, with 18 tracked files modified and nothing committed), the
checkpoints, the episode manifests, the trainer's run log and
`scripts/score_eval.py`, re-run here. Where the brief and the data differ, the
data is used and the difference is stated.

### `g6_baseline` flown: `g6_wildStalom_default_eval1`, `_eval2`

`score_eval.py`, re-run. Both episodes are uncompacted and have no
`policy_full.jsonl`, so `policy.jsonl` is the right source for takeover here.
Both manifests name `g6_baseline.pt` and the hybrid detectors `yolo_2class.pt` +
`dino_head_{current,next}.pt`. Their md5s match the detection cache's lineage,
so the detectors in flight are the ones the policy trained on.

| flight | race_s | tko% | commit | loss P/H | yawrev/s | slow% | hz |
|---|---:|---:|---:|---:|---:|---:|---:|
| eval1 | 73.5 | 14.8 | 26.3 | 0/1 | 0.75 | 3.1 | 44.2 |
| eval2 | 89.1 | 12.6 | 29.4 | 0/1 | 0.65 | 11.8 | 44.6 |

All match the brief. Card expectations (`docs/FLIGHT_CARDS.md`): takeover
12–25% **held**; policy losses 0–3 **held**; commit ≥ 28 **wrong on eval1**;
no unattended finish **held**. The finish result comes from the card. Gates are
not machine-measurable, and the review's `unattended_finish` field is blank.
Owner's notes (`docs/flight_reviews.md`, 20:17 and 20:21): very reactive on
rings, good in tight sectors, good current→next transitions, commits to the
correct ring, good detection. **No recovery**: once off, it flies straight.
Some checkpoints "felt like course memory", on both flights, and the owner asked
for a leak check.

Leak check:

- **Policy:** 0 `wild_preserve_stalom` episodes among its 36 training episodes
  (checkpoint meta). "0 Stalom" is loose wording: `g6_azureStalom_{default,reverse}_opt1`,
  a different course, are in it.
- **Detectors:** `data/vision/index.jsonl` has **64** rows with course
  `wild_preserve_stalom` (`ev2_facbase_wild` 22, `ev2_facing_wild` 17, `run22`
  25), and 35 of the 64 carry boxes. **The brief omits another 35 rows under
  `wild_preserve_stalom_advanced`** (`run2`), so the store holds 99 frames from
  this course in some mode. The store is a copy made 2026-09-02/05 of labels
  lifted before the episodes were retired, and the detector weights date from
  2026-08-23/24. So which of those rows the weights actually saw **could not be
  re-derived**. Also, 23 orphan labels on three retired live-policy episodes
  record no course.
- **Terrain:** `wild_preserve_circuit`, a training course, is 138 yd away
  (course means, [17:06]).

The first flight was recorded as `g6_wildStalom_default_eval`, with no number,
and renamed. `actuation/ui.py:_record_dir_for` passes the name through without
validating it.

Limits: two flights, one course, default mode only, one seed. Takeover% measures
the operator's choice to intervene. "Course memory" is an impression and was not
tested.

### Mode-exclusive models

`train_policy_gen5 --modes` filters the **training set only**
(`training_gen5.select_episodes`, after the section guard). The holdout stays
both Stalom episodes. Both checkpoints record `modes`; `g6_baseline` predates
the key.

| model | train eps | chunks | final train loss | holdout rmse | yaw | pitch | amp_yaw |
|---|---:|---:|---:|---:|---:|---:|---:|
| `g6_baseline` | 36 (18 def + 18 rev) | 58,534 | 0.1150 | 0.726 | 0.809 | 0.632 | 0.62 |
| `g6_default_only` | 18, all `default` | 25,970 | 0.1410 | 0.738 | 0.823 | 0.642 | 0.60 |
| `g6_reverse_only` | 18, all `reverse` | 32,564 | 0.0900 | 0.747 | 0.842 | 0.637 | 0.53 |
| `repeat_prev` | — | — | — | 0.688 | 0.801 | 0.552 | 0.99 |

All match the brief. 25,970 + 32,564 = 58,534, exactly the baseline's training
set. The final losses come from the run log (21:05–21:09). They are over
different training sets, so they are not comparable with each other. Both
checkpoints record `git_sha 4671d15…+dirty`: `--modes` is in no commit yet.

Flights `g6_wildStalom_default_eval3`..`6` (22:13–22:27) are on disk, and their
manifests name default_only, reverse_only, default_only, reverse_only, **flown
interleaved in that order**. **Not scored.** Correcting the brief's "not yet
reviewed": **the owner's notes for all four are already in
`docs/flight_reviews.md`**. They are not summarised here, and the card has no
Results block for them.

### The label view names courses from the plan alone

Reproduced over the 54 episode directories: the old resolver
(`resolve_courses` + `group_courses(centroids)`), run against the `HEAD` plan,
files **7** Stalom episodes, `g5_wild_opt1` and `eval1`..`6`, under
`wild_preserve_circuit` by centroid. `resolve_from_plan` on the current plan
puts all 7 on `wild_preserve_stalom` from their plan rows. The picker and
timeline now call only `resolve_from_plan`. An eval flight with no plan row is
read off its atlas name (`EVAL_NAME`); anything else is `?`.

Training was not affected. `select_episodes` takes course and section from plan
rows only (`course_of` reads `plan[name]["course"]`), and nothing imports the
clustering.

Plan: 45 → **54** rows. The 9 new ones are the six eval flights (`eval`, mount
blank) and `g5_{river,vak,wild}_opt1` under the new section `archived`
(`plan.SECTIONS_ARCHIVE`, added to `SECTIONS_KNOWN`, never requested). Section
counts: clean-optimal 38, dagger 6, eval 6, archived 3, takeover 1. The atlas
selection re-run against the current plan gives **36 train / 2 holdout, 0
non-g6, 0 course overlap**, and 18 / 2 under `--modes default` and under
`--modes reverse`. `archived` and `eval` both land in the skipped list.

### Also this round

- **Live UI review window is notes-only.** `REVIEW_FIELDS` is now an empty
  tuple, with the eight axes commented out, not deleted. Verified in code only,
  not live. All six reviews above predate the change and still carry the eight
  empty rubric lines.
- **Claude Code rules.** `.claude/rules/collaboration.md` gains *Answering*
  (direct answer first, work sized to the ask, no new development during
  evaluation) and *Reporting after a multi-step round* (what was wrong / done /
  now). The flight-card skill appends to the one file `docs/FLIGHT_CARDS.md`
  (`paths.json` key `flight_cards`, replacing `flight_card_dir`). It keeps a
  table with one expectation line per flight, fills Results only from
  handed-over metrics, flies each model's flights back to back, and uses bare
  model names with the stage in the heading. **Both existing cards predate
  these rules**: they name `atlas/policies/…` paths, and the mode card
  interleaves models.
- **`PROJECT.md` "Later"** adds the owner's note: a next YOLO/DINO generation
  should sample labels for in-game location coverage, not only bad detections.
- **Suite: 1175 passed, 2 skipped in 22.39 s**, exit 0, run here. That matches
  the brief and is +4 on [17:38]'s 1171.

### Open, flagged, not acted on

- The detector-exposure count: the 35 `wild_preserve_stalom_advanced` frames,
  and a store that post-dates the weights.
- `docs/README.md` says `flight_reviews.md` holds 90 reviews; it holds 96.
- `g6_default_only` / `g6_reverse_only` were trained from uncommitted code.
- eval3..6 are unscored, and the mode card has no Results block.

### What this round did not establish

- Whether `g6_baseline` generalises. The held-out course shares terrain with a
  training course, and the detectors may have seen up to 99 of its frames.
- Any live ranking of the three atlas models. The mode models' flights are
  unscored, and the order was interleaved.
- Whether offline RMSE predicts any of it.

## 2026-09-15 [21:55] — The first ring map: 35 of 65 takeover onsets fall at six rings where all three atlas models fail, 42 of 65 begin with the target ring already behind the aircraft, and per-ring offline error does not locate them (|ρ| ≤ 0.28); the mode models, now scored, rank opposite to the owner on commit, and takeover% cannot separate baseline from reverse-only

Follows [01:13]. Everything here was re-derived between 21:30 and 21:55 at
`HEAD` `55383ad`. Neither `scripts/ring_eval.py` nor the route file is tracked
yet. `docs/METRICS.md` §12/§12.1 and the mode card's Results in
`docs/FLIGHT_CARDS.md` are uncommitted edits. Four runs were made:
`ring_eval.py` over `g6_wildStalom_default_eval1`..`6` (measures 1–8); the same
with `--offline` on the three checkpoints; `score_eval.py` on the six flights;
and a scratch re-derivation of measure 6's classifier, for closest-approach
timing and binomial tests. The runs read `ticks.jsonl`, `policy.jsonl` and
`manifest.json` of the six flights and of `g6_wildStalom_default_opt1`, plus
opt1's 144×256 frame cache for the offline pass. **`frames.bin` was never
opened.** Where the brief or §12.1 disagrees with the output, the output is
used and the disagreement is stated.

### Apparatus

- **Route**: `data/courses_routes/wild_preserve_stalom/default/g6_wildStalom_default_opt1.json`,
  25 rings, marked `2026-09-15T19:30:35` on opt1. Positions are 2D.
- **Sanity gate**: the DP alignment passes opt1's 25 rings in order at
  the exact recorded `game_time`s (max |dt| 0.000 s, max 0.00 yd). The greedy
  cross-check passes 25/25 at every radius from 10 to 60 yd.
- **Flights**: all six are uncompacted and none has a `policy_full.jsonl`, so
  the `policy.jsonl` compaction trap does not apply. The script drops
  `seq == -1` ticks before any join, and binds the sidecar one-to-one by
  `t_capture == t_tick`.
- **Passage**: 3,259 / 3,986 / 3,206 / 3,191 / 3,099 / 3,738 in-race ticks.
  Every flight passes every ring within 15.5 yd (median 2.7–4.7 yd, 0 over
  25 yd), because every flight was rescued. Against the greedy method at
  R ≥ 20 yd, 0–3 onsets per flight change ring (eval4: 3 at R = 30–60).

### The mode models, scored (`score_eval.py`, re-run; card figures match)

| flight | model | race_s | tko% | commit | \|yaw\| | slow% | loss P/H |
|---|---|---:|---:|---:|---:|---:|---:|
| eval3 | `g6_default_only` | 78.3 | 11.9 | 28.3 | 18.56 | 9.1 | 0/0 |
| eval5 | `g6_default_only` | 73.3 | 8.8 | 30.7 | 18.92 | 9.0 | 0/0 |
| eval4 | `g6_reverse_only` | 75.5 | 12.2 | 31.0 | 18.50 | 4.0 | 0/0 |
| eval6 | `g6_reverse_only` | 90.6 | 15.6 | 25.9 | 15.15 | 26.1 | 0/0 |

Means over two flights each. `g6_baseline` is eval1/eval2 from [01:13],
re-run here unchanged. The in-race column is `ring_eval`'s takeover restricted
to in-race ticks. `score_eval` also takes in the 7–63 sidecar rows per flight
that fall outside the race.

| model | tko% | in-race tko% | commit | onsets |
|---|---:|---:|---:|---:|
| `g6_baseline` | 13.70 | 13.75 | 27.85 | 24 |
| `g6_default_only` | 10.35 | 10.55 | 29.50 | 20 |
| `g6_reverse_only` | 13.90 | 13.50 | 28.45 | 21 |

The owner's ranking (card review) is combined > reverse-only > default-only.
- **Commit is the exact reverse of that order**: default > reverse > baseline.
- **Takeover% is not the exact reverse.** Default-only has the lowest takeover
  and is the owner's last. Baseline and reverse-only are 0.2 pp apart, and the
  in-race restriction swaps them, so on takeover they are a tie, not an order.
  The brief's "the opposite of takeover%" holds only at the default-only end.
- **n = 2 cannot order the three.** On commit, each model's spread between its
  two flights (3.1 / 2.4 / 5.1) is larger than every gap between model means
  (≤ 1.65). On takeover, the spreads (2.2 / 3.1 / 3.4 pp) are close to
  default-only's gap to the other two (3.35 / 3.55 pp), and far above the
  0.2 pp between baseline and reverse-only.
- The flights were flown interleaved.

### What the ring map measures

1. **Six rings take most of the failures, for all three models.** Rings 3, 4,
   6, 10, 23 and 24 each have an onset in 5 or 6 of the 6 flights, from all
   three models: 35 of 65 onsets.
   - By number of models failing there: 8 rings get onsets from all three
     (those six plus 13 and 19), 5 from two models, 5 from one.
   - `own%` by ring is 8% / 15% / 5% (baseline 2/24, default-only 3/20,
     reverse-only 1/21). By `takeover_map` cluster (55 yd, 8 clusters, each
     shared by all three models) it is 0% for all three.
   - Rings 0, 1, 2, 7, 18, 20 and 22 had no onset. Segment 18 still carries
     takeover time over from 17 (19% baseline, 15% reverse-only).
   - **Correction to §12.1, which calls rings 3, 4 and 6 "the sharpest turns
     (+66°, −69°, +61°)".** Those are the route's turns into them, but they are
     not the sharpest. Segments 7 (+97°, 0 onsets), 9 (−95°, 3 flights), 23
     (+81°) and 24 (+72°) turn harder.
   - The human's own per-ring yaw magnitude does not rank-correlate with live
     onsets either (ρ +0.10 to +0.26, p ≥ 0.21). This is the offline pass's
     `zero rmse` term.
   - **What makes these six rings hard is not established.** A 2D turn angle
     does not explain it.
2. **42 of 65 onsets have the target ring behind the aircraft (|bearing|
   > 90°).** The categories, assigned by the first rule that holds: behind-far
   36, ahead-undetected 11, behind-near 6, unclassified 5, speed-loss 4,
   wrong-side 3, glide-loss 0. "Behind" onsets per model: baseline 13/24,
   default-only 14/20, reverse-only 15/21.
   - **Correction to §12.1's "closest approach 76–142 yd".** Behind-far closest
     approaches span **57–142 yd**, median 94.5, and 33 of 36 lie in 76–142.
     The other three are 57, 60 and 70.
   - **"Typically at the previous ring's pass" holds in distance, not in
     time.** In 33 of 36 the aircraft never got closer to the target than 80%
     of the ring-to-ring gap. The closest approach is within 0.25 s of the
     previous ring's pass in only 13 of 36, and at most 1.38 s after it.
   - **The brief's "not lost detection" is more than the data shows.** The
     classifier tests "behind" before "undetected", so the 42 : 11 split
     reflects the rule order and does not exclude lost detection. Of the 42,
     21 had the current ring detected in ≥ 50% of the 1 s before closest
     approach, and 21 had less. The script's own caveat applies: near the
     previous pass, `current` may still be the previous ring.
3. **Held segments follow the human line.** The median per-segment mean
   deviation is 3.3 / 3.6 / 3.4 yd (28 / 31 / 29 held segments), against
   38.4 / 33.0 / 32.1 yd on segments that contain takeover ticks. Those
   segments include the operator's own flying, so the second figure is not a
   policy deviation.
   - Held segments are slower than the reference: summed-time ratio 1.129 /
     1.228 / 1.267, median per segment +16.1 / +22.9 / +22.1%, slower in
     23/28, 26/31 and 25/29 segments.
   - Held segments are the ones the policy flew without help, which selects
     the easier ones.
4. **Right-turn bias after a stable detection loss is not reproduced.** A
   stable loss is ≥ 0.25 s present, then ≥ 0.25 s absent. Right/left by
   window-mean commanded yaw: baseline 11/12, default-only 14/10,
   reverse-only 15/13 (binomial p 1.0 / 0.54 / 0.85). eval6 is 6/7. The prior
   (all held ticks outside the deadband) is 49–51% right.
   - **Two things the brief omits.** In those same stable windows, the mean
     commanded yaw is +7.8 deg/s (default-only) and +13.7 deg/s (reverse-only),
     against −1.6 for the baseline.
   - Over **all** loss events, flicker included, **eval6 turns right 50/27**
     (65%; binomial p 0.012, uncorrected, and the events are not
     independent). The other five flights are 35/35, 46/52, 37/36, 49/53 and
     31/37.
   - So the owner's eval6 impression has a counterpart in that flight's
     unfiltered events, and none in its stable ones.
5. **Per-ring offline error does not locate live failures.** The offline pass
   uses opt1, which is in all three checkpoints' holdout: 901 chunks rebuilt
   for each (matching the meta), detections 1,819/1,819.
   - Spearman over 25 rings, 18 tests (3 models × {rmse_yaw, rmse/zero, zero
     rmse} × {own onsets, all-six onsets}): **|ρ| ≤ 0.28, p ≥ 0.173.**
   - This is a low-power null. Per-ring onset counts are 0–3 per model with
     many ties, so it means no relation was detectable at this size, not that
     none exists.
   - Whole-run yaw rmse is 0.982 / 0.972 / 1.049 deg per tick (zero predictor
     1.296). These units differ from the trainer's holdout RMSE in [01:13]; do
     not put the two side by side.
6. **Hand-back to the next onset.** Same-ring re-takeovers within 2 s:
   reverse-only 3, baseline 2, default-only 0. Median time to the next onset
   is 4.6 / 5.8 / 6.7 s. That is too few to test the owner's "two takeovers
   per recovery" note on reverse-only.

**Limits, all of the above**:
- n = 2 flights per model, on one course and one mode.
- The holdout shares terrain with a training course, and the detectors may
  have seen up to 99 of its frames ([01:13]).
- Passage is a 2D closest approach and never confirmed in 3D.
- Progress is rescued progress.
- Every threshold (40 yd near/far, 25 speed-loss, 0.25 s stable) is the
  script's own, and no sensitivity sweep was run beyond the passage radii.
- The owner's "course memory" impression is not measurable from this data.

### Plan, not a result: the owner's DAgger recording strategy

About to start. There are two kinds of run:
- **Correction runs**: early intervention, steering toward the best line.
- **Failure runs**: late intervention, after the failure. The operator takes
  over again after recapturing a missed checkpoint.

Storage: the takeover frames plus the full JSONs. Nothing has been recorded
under it yet.

Two facts bear on it:
- `ring_eval.py` refuses any episode whose manifest carries `compacted_from`,
  and no writer of that key exists in `src/` or `scripts/` today (grep).
- `docs/DAGGER_PROTOCOL.md` does not describe the correction/failure split.

### Where the brief and the documents disagreed with the data

- §12.1 "rings 3, 4, 6 are the sharpest turns": they are not. Four segments
  turn harder, one of them with 0 onsets.
- §12.1 "closest approach 76–142 yd": the range is 57–142 yd, with 33 of 36 in
  76–142.
- §12.1 "typically at the previous ring's pass": that holds in distance (33 of
  36), but only 13 of 36 are within 0.25 s of it in time.
- Brief: "not lost detection". The rule order does not support this, and
  21 of 42 "behind" onsets had < 50% current-ring detection before closest
  approach.
- Brief: owner's ranking "the opposite of takeover%". It is the exact opposite
  of commit, not of takeover, where baseline and reverse-only tie.
- Brief: "10.4%" for default-only. The exact mean is 10.35. The other means
  match, to rounding.

### Open, flagged, not acted on

- §12.1 carries the three wrong statements above. It is uncommitted and was
  not edited from here.
- Whether the DAgger episodes will be stored in a form `ring_eval.py` can
  index.
- eval6's unfiltered right-turn excess (p 0.012) against its stable-event
  null. Which of the two event definitions answers the owner's question is not
  decided here.

## 2026-09-16 [13:51] — The DAgger set is 12 episodes over 6 courses, not 4, and every one carries its own plan row; the arming carry-over cost `g6_ruby_default_dag2` 461 pre-race ticks with the policy steering on **442** of them (not 389); pruning kept 8,919 of 31,019 frames (28.75%), 191.5 GB -> 55.1 GB

Follows [21:55]. Everything here was re-derived between 13:20 and 13:51 at
`HEAD` `3f1f91c` with a dirty tree — `in_race.py`, `prune_takeover_frames.py`,
`SESSION_HANDOVER.md` and the UI/prefs changes are all uncommitted. Sources
read: `data/course_plan_atlas.json`, and each DAgger episode's
`manifest.json`, `ticks.jsonl`, `policy.jsonl` and `frames_index.json`.
**`frames.bin` was never opened** (only its byte length). The recording
session was still running while this was written, so every count below is a
snapshot at 13:51, not a closed set.

### Apparatus

- **The design** (owner): each course flown twice with `g6_baseline` — a
  **correction** run (early intervention, fighting for the best line) and a
  **failure** run (late intervention after the policy fails, recover, then
  intervene again right after a missed checkpoint is recaptured). Registered
  as `section: dagger` with `regime: correction|failure`.
- **Spans** are maximal runs of `takeover == true` in `policy.jsonl`. Duration
  is last minus first `t_capture` of the span. Takeover ticks are bound to
  telemetry one-to-one by `t_capture == t_tick`; no episode has a
  `policy_full.jsonl` and none is compacted, so the `takeover_pct` trap does
  not apply here. `seq` is never joined on.
- **Chunk count** is `extract_chunks`' own footprint applied to the spans:
  horizon 8 + `target_shift` 1 = 9 consecutive ticks per sample, all of source
  `human`, so a span of L ticks yields `max(0, L-8)`. This is an upper bound —
  it ignores `require_rmb` and `max_gap_s`, which only ever remove samples.

### The set on disk at 13:51

**12 g6 DAgger episodes, 6 courses, both regimes each** — wild_preserve_circuit,
ruby_lifeshrine_loop, flashfrost_flyover, wingrest_roundabout, uktulut_coaster,
emberflow_flight. A 13th, `g6_apex_default_dag1`, appeared mid-measurement and
has no manifest yet. All 12 have a plan row in `data/course_plan_atlas.json`
with `regime` and `policy: g6_baseline` intact.

| episode | regime | ticks | tko ticks | tko% | spans | median span s | chunks |
|---|---|---:|---:|---:|---:|---:|---:|
| `g6_wildCircuit_default_dag1` | correction | 2,482 | 489 | 19.70 | 16 | 0.53 | 361 |
| `g6_wildCircuit_default_dag2` | failure | 4,427 | 948 | 21.41 | 16 | 1.06 | 820 |
| `g6_ruby_default_dag1` | correction | 3,025 | 510 | 16.86 | 21 | 0.44 | 342 |
| `g6_ruby_default_dag2` | failure | 4,504 | 870 | 19.32 | 18 | 1.00 | 734 |
| `g6_flashfrost_default_dag1` | correction | 3,313 | 727 | 21.94 | 23 | 0.56 | 543 |
| `g6_flashfrost_default_dag2` | failure | 5,078 | 914 | 18.00 | 10 | 1.51 | 834 |
| `g6_wingrest_default_dag1` | correction | 3,156 | 530 | 16.79 | 23 | 0.38 | 346 |
| `g6_wingrest_default_dag2` | failure | 5,034 | 1,060 | 21.06 | 18 | 1.07 | 916 |
| `g6_uktulut_default_dag1` | correction | 2,389 | 402 | 16.83 | 17 | 0.50 | 266 |
| `g6_uktulut_default_dag2` | failure | 4,251 | 796 | 18.73 | 19 | 0.90 | 644 |
| `g6_emberflow_default_dag1` | correction | 2,860 | 308 | 10.77 | 12 | 0.52 | 212 |
| `g6_emberflow_default_dag2` | failure | 3,879 | 563 | 14.51 | 13 | 0.74 | 459 |

**All 12: `seq == -1` count 0, `telem is None` count 0, `game_time` monotonic,
`frame_idx` dense `0..n-1`, and `len(ticks) == len(policy rows)`.** Takeover
share is 10.8–21.9%, and the failure run is the longer of the pair on every
course — which is what the design predicts, not a measurement of anything.

- The two wildCircuit runs, the ones reviewed before the rest were flown:
  **16 spans each, median 0.53 s and 1.06 s, shortest 0.30 s**, every span
  ≥ 15 ticks, so all of them clear the 9-tick footprint — **361 and 820**
  usable chunks.
- **That last claim does not generalise.** `g6_ruby_default_dag2` has 2 spans
  under 9 ticks (shortest 4 ticks, 0.07 s), which yield nothing. It is the
  only episode where it happens.

### The arming carry-over, measured

The UI builds one `LiveInputMonitor` when it connects and reuses it for every
flight, so `armed` survived the end of a race: the next Start had the policy
steering with no key pressed. `LiveInputMonitor.disarm()` now exists and all
three live loops call it before their first tick.

- **`g6_ruby_default_dag1` is clean**: 4 out-of-race ticks (the debounce
  tail), 0 out-of-race takeover ticks.
- **`g6_ruby_default_dag2` is the one it caught**: **461 pre-race ticks**
  before the first `in_race == True`, all of them with `armed: true`. Of those,
  **442 have `action.source == "policy"` with a non-zero command**, and 418
  carried a non-zero injected mouse delta. 19 are takeover. Out-of-race
  takeover ticks: **19**. In-race takeover ticks: **851** (= 870 − 19).
- **Training data is unaffected.** `extract_chunks`' `require_in_race=True` —
  the default, and what `g6_baseline` was trained with — drops the observation
  tick whenever `telem is None or not telem.in_race`, before any chunk is
  built. The 851 in-race takeover ticks are what survives.
- **The gate's own trace is visible in the manifests.** The 8 episodes with
  `in_race_gate: true` each have exactly **4** trailing out-of-race ticks. The
  two wildCircuit runs have **no `in_race_gate` key at all** — they predate the
  gate reaching the live loop — and carry **66 and 94** trailing out-of-race
  ticks.

Code as it stands: `IN_RACE_STOP_TICKS = 5`; `InRaceGate.update` returns only
`RUN`/`STOP`, never arms; `in_race is None` (failed checksum) moves no edge;
`in_race_seen` latches so the stop edge cannot fire before a race is seen.
8 tests in `tests/test_in_race_gate.py`, 10 in
`tests/test_prune_takeover_frames.py`, all passing.

### Pruning, `scripts/prune_takeover_frames.py`

Run on 8 of the 12 episodes (uktulut and emberflow are not pruned yet).

- **8,919 kept of 31,019 original frames — 28.75%.**
- **Volume: 191.5 GB -> 55.1 GB** decimal, i.e. 178.4 GiB -> 51.3 GiB. Frame
  size is a constant 6,174,720 bytes across all 8, so the original size is
  exact, not estimated. Note the script's own log divides by 2^30 and prints
  the result as "GB"; the two conventions differ by 7%.
- **Three of the eight needed the padding merge**, not two: flashfrost dag1
  23 spans -> 22 ranges, ruby dag2 18 -> 17, wildCircuit dag1 16 -> 15. The
  other five are one range per span.
- **Integrity, re-derived**: for all 8, `len(frames_index.frame_idx) == kept`,
  `frames.bin` size `== kept × 6,174,720` exactly, every `frames_index`
  `game_time` equals that of its `frame_idx`'s tick in `ticks.jsonl`, indices
  sorted ascending, no duplicate `game_time`.
- **The byte-for-byte verify's "0 mismatches" cannot be re-derived** — the
  originals are gone and the manifest does not record a mismatch count. The
  integrity checks above are what is still checkable.
- The manifest key is `frames_pruned` (`original`, `kept`, `pad: 10`, `spans`,
  `ranges`, `at`), **not** `compacted_from`; `ticks.jsonl` and `policy.jsonl`
  are untouched, so the full path stays scorable. **`n_frames` is rewritten to
  the kept count**, so for a pruned episode it no longer equals the tick count
  — deliberate, and the reason `frames_index.json` exists, but any consumer
  that assumed row N is tick N must go through the index now.

### Also verified

- **Suite: 1,198 passed, 2 skipped** in 56.6 s.
- `actuation/ui.py` carries the five-field plan row (course / mount / mode /
  section / regime), persisted through `actuation/prefs.py`; the name comes
  from `plan.next_run_hint`, which takes the max `n` over both plan rows and
  episode directories; the row is appended as raw JSON because `plan.save_plan`
  rebuilds from `PlanEntry` and would drop `regime` and `policy`.
- `docs/SESSION_HANDOVER.md` exists. `EVAL_PROTOCOL.md`, `PERCEPTION_V2.md` and
  `VECTOR_BRANCH.md` are back on disk and no longer show as deleted.
  **Five live documents cite them**, not four: `docs/README.md`,
  `PROJECT.md`, `docs/METRICS.md`, `docs/LIVE_CONTROL_UI.md`,
  `docs/DAGGER_PROTOCOL.md`.
- `docs/flight_reviews.md` gained one review block, for
  `g6_wildCircuit_default_dag1`, with an empty `notes` field.

### Limits

- Nothing here is a result about the policy. These are recording-integrity and
  storage numbers on a session that was still running.
- Chunk counts are an upper bound (no `require_rmb`, no `max_gap_s`), and no
  trainer has been run over this data.
- The pre-race steering count depends on what "steering" means; two defensible
  definitions (442 / 418) are given and both are stated.
- `g6_emberflow_default_dag2` was still being written when the batch started
  and was re-measured separately at 13:50; `g6_apex_default_dag1` did not exist
  when the measurement started and is unmeasured.

### Where the brief disagreed with the data

- Brief: "four courses done, a fifth recording." On disk: **six courses, 12
  episodes**, all with plan rows, and a seventh course started.
- Brief: "`g6_ruby_default_dag1` was recorded and then removed at the owner's
  request, with its plan row." It **is on disk** (ticks 12:54, pruned 13:05)
  **with its plan row**. Either it was re-flown or the removal did not stick.
- Brief: pre-race "the policy actually steering on 389 of them". **442** ticks
  have a policy-authored non-zero command; 418 injected a non-zero delta.
  Five definitions were tried and **none produced 389**.
- Brief: wildCircuit median spans 0.54 s / 1.07 s. Last-minus-first gives
  **0.53 / 1.06**; the end-exclusive definition gives 0.55 / 1.08. Neither is
  0.54 / 1.07.
- Brief: "two of the eight episodes needed that merge." **Three** did.
- Brief: "~183 GB -> 55 GB". **191.5 GB -> 55.1 GB** decimal, or 178.4 GiB ->
  51.3 GiB. 55 GB is right in decimal; 183 is neither convention.
- Brief: "free space 381 -> 404 GB". **Not re-derivable.** Free space now reads
  363.6 GB, after four more unpruned episodes (82.6 GB) landed.
- Brief: "the truth-source audit went 7 findings -> 0". **Not re-derivable** —
  there is no audit script in `scripts/` or `.claude/`. The three documents
  being present and cited is all that could be checked.
- Brief: "every span clears the 9-tick chunk footprint". True of the two
  wildCircuit runs; **false for `g6_ruby_default_dag2`** (2 spans of 4–8 ticks).
- Brief: four live documents cited the restored docs. **Five** do.
- Confirmed exactly as briefed: 16 spans each on the wildCircuit pair,
  shortest 0.30 s, 361 and 820 chunks, ruby dag1's 4 / 0, ruby dag2's 461 /
  19 / 851, 8,919 of 31,019 (28.75% against the brief's 28.8%), and
  1,198 passed / 2 skipped.

### Open, flagged, not acted on

- `manifest.n_frames` now means "kept frames" on a pruned episode and no longer
  matches the tick count. Whether any current consumer reads it positionally
  was not audited.
- The two wildCircuit runs were flown without the in-race gate and carry 66 and
  94 out-of-race ticks each. Whether that disqualifies them from the DAgger
  training set is not decided here — `require_in_race` would drop those ticks
  anyway, but the two episodes differ from the other ten in provenance.
- `docs/DAGGER_PROTOCOL.md` still does not describe the correction/failure
  split ([21:55] flagged this; it is unchanged).
- `g6_emberflow_default_dag2` had no `manifest.json` at 13:45 and had one by
  13:50, so that was just the write finishing. Whether an *interrupted*
  recording can leave one permanently missing was not investigated.

## 2026-09-16 [19:40] — Pruned DAgger episodes would have trained on the wrong frames, because nothing on the training path read `frames_index.json`; fixed at the read layer, the first clean+DAgger policies trained (holdout RMSE 0.739 and 0.766 against 0.726), and `g6_clean_retrain` reproduces `g6_baseline` bit-for-bit

Follows [13:51]. Everything here was re-derived between 19:33 and 19:40 at
`HEAD` `3f1f91c` with a dirty tree. None of the changes below are committed,
and `tests/test_sparse_frames.py` and `tests/test_training_sparse.py` are
untracked. Sources: the four checkpoints' `meta`, the driver's own background
logs for observe / emit / cache / train / suite, and a scratch re-derivation
over `data/course_plan_atlas.json`, `data/stages.json` and every g6 episode's
`manifest.json`, `ticks.jsonl` and `frames_index.json`, plus the observation
and detection stores and the 144×256 frame cache. The scratch pass ran
`read_episode`, which memmaps `frames.bin` but never reads a pixel. **No
`frames.bin` content was opened.** Where the brief disagrees with the data,
the data is used and the disagreement is stated.

### The bug, before any training (pivot)

[13:51] flagged that `manifest.n_frames` is the kept count on a pruned
episode, and nobody had audited positional consumers. The audit found four,
and all of them index frames by tick as if row N were tick N:
- `scripts/cache_detections.py:99`: `frames[i]`.
- `policy/frame_cache.py`: builds row-sequentially.
- `policy/dataset.py:80`: `frames[s.frame_idx]`.
- `scripts/gen5/observe_gen5.py`: iterated `range(n)`.

On a pruned episode each would have paired ticks with the wrong images, with
no error, and then raised `IndexError` once the tick passed the kept count.
None of them ran on a pruned episode before the fix.

### The fix, as the code stands (read, not run, except where stated)

- **`recorder/writer.py` binds at the read layer.** For a pruned episode,
  `read_episode` returns `SparseFrames`, which is tick-addressed: int index,
  `len`, `shape`, `dtype`. A slice raises `TypeError`, and a tick without a
  stored frame raises `FrameNotStored`, a `KeyError` subclass. Dense episodes
  still get the raw memmap, unchanged.
  - `frame_binding` binds each row by `game_time` (exact float equality) and
    cross-checks the index's own `frame_idx`.
  - It raises on any of these: index length ≠ `n_frames`; a row with no
    `game_time`; a `game_time` matching no tick, or matching more than one; a
    `frame_idx` disagreement; rows out of order; `frames_pruned` without an
    index; an index without `frames_pruned`.
  - `bind_frames`, `stored_ticks` and `has_frame` are the helpers.
  - `cache_detections.py` and `dataset.py` are **unchanged**. They are fixed
    through `read_episode`: on a pruned episode, `cache_detections` now raises
    `FrameNotStored` rather than mismatching.
- **`frame_cache.py`**: `build` reads `.store` row for row, and
  `load_frame_cache` applies the same binding to the cache.
- **`chunks.extract_chunks(frames=...)`** skips any observation tick without
  a stored frame. Targets are still read from ticks, and every tick is there.
  `training_gen5.collect_samples` passes `frames` in and keeps an `observed`
  mask per pruned episode.
- **`observe_gen5.observe_episode`** iterates `stored_ticks`.
- **Detection memory across pruned gaps.** `exact_state_mask` /
  `restrict_to_exact_state` keep a pruned-episode chunk only if every
  detection-memory column matches what a dense recording would give:
  - `@cur.log_age`: the class was detected in the current stored run, up to
    and including t.
  - `@cur.last_size`: a detection **with positive extent** fell in that run.
    The brief said only "seen within the run"; the code is stricter.
  - `@cur.seen`: the class was detected at any earlier stored tick.
  - `@cur/@nxt.recency:0.30`: detected within the run, or the run has lasted
    ≥ ln(100)·τ = 1.382 s.
  - The feature-history window must be fully stored. That is a no-op here,
    since `history` is 1.
  - Telemetry columns are not judged, since ticks are complete. An unknown
    detection-derived column raises instead of passing unexamined.
- **`fit_normalization(observed=...)`** fits pruned episodes over their stored
  ticks only.
- **`train_policy_gen5.py`**:
  - A selected episode that fails to load is now a `SystemExit`; it was a
    warning.
  - The trainer prints the filter table.
  - Checkpoint meta gains `exact_state_filter` (per episode: before, after,
    observed ticks, ticks) and `normalization_ticks`.
- **Tests**: `test_sparse_frames.py` 27 and `test_training_sparse.py` 16, by
  `--collect-only`. The two files were re-run here: **43 passed**.
  - The full suite, **1,308 passed, 3 skipped**, comes from the driver's log
    at 19:14. That is after the last source edit (19:12:35). It was not
    re-run here, because the suite contains Tk tests.
  - Total collected is 1,311 = 1,308 + 3.
- **`docs/RECORDER_FREEZE.md`** status rows §2 and §3 are rewritten
  (uncommitted): §2 "implemented on the read side", §3 "after the fact only".

### Data prepared

- **36 g6 DAgger episodes, 18 courses, 18 correction + 18 failure, all
  pruned.** Frames kept: **43,375 of 147,274 (29.45%)**, from each manifest's
  `frames_pruned`. `original` equals the tick count on all 36.
- **`read_episode` over all 80 g6 episodes**: 44 dense (38 `opt1` + 6
  `eval`), 36 `SparseFrames`, 0 failures.
- **Observations** (`data/observations/atlas`): 36 episodes, 43,375 frames in
  524.4 s, 12.09 ms/frame, 0 sentinel `seq` (log). Re-derived: for each of
  the 36, the store's `index.json` `frame_idx` and `game_time` lists equal
  the episode's `frames_index.json` exactly, and `n_rows` equals kept.
  **0 problems.**
- **Detections**, variant `density_lb050_p098_pk050_cur020_nex040`, the one
  `g6_baseline` used:
  - Emit log: 74 planned, 38 already done, 36 emitted.
  - Re-derived from the 36 `detections.jsonl`: **current 17,657 / 43,375
    (40.7%), next 5,938 / 43,375 (13.7%).**
  - Variant `meta.json`: 74 episodes, `observation_sets: 1`,
    `weights_stage: hybrid`.
  - Every detection row joins by `game_time` to exactly one tick. That tick
    has a stored frame and equals the row's `frame_idx`, and no row has
    `seq == -1`. The joined ticks equal the stored ticks exactly. **0
    problems.**
- **Frame cache 144×256**: for all 36, `load_frame_cache` returns
  `SparseFrames`, the store has exactly the kept rows, and its tick binding is
  identical to the episode's. **The brief's "108 frames byte-compared to a
  fresh INTER_AREA resize, 0 differ" could not be re-derived here** without
  reading `frames.bin` pixels, which this pass did not do.
- **Not selected**: the `dag_*` legacy rows (compacted, older generation).
  There are **7** such plan rows, each with an episode directory: 6 in section
  `dagger` and `dag_archive_ambit` in section `takeover`. The brief said 6.
  Selection was `--sections clean-optimal --add-episodes <36 g6 dagger>`.
  Meta shows `requested_sections: ["clean-optimal"]`, and every DAgger episode
  is marked door `add-episodes`.

### Holdout and leakage

- **Holdout**: `data/stages.json` atlas, `g6_wildStalom_default_opt1` (901
  chunks) and `g6_wildStalom_reverse_opt1` (1,628), **2,529 chunks**,
  identical across all four checkpoints.
- **Independent selection check** (plan + `stages.json` + episode dirs, not
  the trainer's code):
  - Plan rows in section `clean-optimal` with a `g6_` dir: 38. Minus the 2
    holdout that leaves 36, and adding the 36 DAgger episodes makes 72.
  - Both DAgger checkpoints' `train_episodes` equal that 72-set exactly, and
    `g6_clean_retrain` equals the 36-set. The diff is empty in all three cases.
- **Holdout course** `wild_preserve_stalom` rows in the plan:
  - the 2 holdout `opt1`;
  - `g6_wildStalom_default_eval1`–`6`, section `eval`, not selected;
  - `g5_wild_opt1`, section `archived`, not selected.
- **0 training episodes on the holdout course** in all four checkpoints
  (`g6_baseline` included), and `course_overlap_train_holdout` is `[]`.

### Models (`data/models/atlas/policies/`)

**Recipe**, identical across the three and to `g6_baseline`, read from meta:
- `LIVE_BASELINE` (18 columns, history 1);
- sliding gate α 0.1 on `@cur/@nxt.recency:0.30`;
- `vec_embed` 64, frozen backbone;
- horizon 8, stride 2, `target_shift` 1, `max_gap_s` 0.5;
- smooth_l1, lr 3e-4, wd 1e-4, batch 64, 8 epochs, seed 0;
- `require_source: human`, `require_in_race: true`.

- **`g6_clean_dag`**:
  - Clean-optimal 36 episodes, 58,534 chunks, plus DAgger 36 episodes,
    **6,315** chunks = **64,849**, of which DAgger is **9.74%**.
  - The exact-state filter kept **6,315 of 11,714 (53.9%)**. Per episode that
    ranges from 30.5% (`g6_sundapple_default_dag2`, 142/466) to 77.8%
    (`g6_wildCircuit_default_dag1`, 140/180).
  - By regime: correction 2,458 / 4,199 (58.5%), failure 3,857 / 7,515
    (51.3%).
  - Trained 19:20:58–19:24:40 (3 m 42 s).
- **`g6_clean_dag_w30`**:
  - Same data, `--mix clean-optimal:0.7,dagger:0.3 --mix-mode oversample`,
    `mix_achieved: true`. DAgger is oversampled 6,315 -> 25,086 (×3.97),
    giving **83,620** chunks at exactly 30.00% DAgger.
  - Trained 19:24:40–19:29:09 (4 m 29 s).
- **`g6_clean_retrain`**: clean-optimal only, on today's code, trained
  19:29:09–19:32:15.
  - **Bit-identical to `g6_baseline`**: 126 / 126 state-dict tensors equal
    (`torch.equal`, max |diff| 0.0), and `norm_mean` / `norm_std` identical.
  - The train-episode list is identical in order, and so is every other
    top-level checkpoint field. Meta differs only in `trained_at`, `git_sha`
    and the three new keys (`modes`, `exact_state_filter: []`,
    `normalization_ticks`).
  - What this measures: the sparse-path changes leave dense-only training
    unchanged.
- **Normalization moved with the DAgger ticks** (`norm_mean` / `norm_std` are
  identical in `g6_clean_dag` and `_w30`):
  - `@facing_rate`: mean −0.05 -> −1.61, std 50.7 -> 77.6.
  - `@facing_delta:0.50`: std 15.8 -> 26.3.
  - `@cur.log_age`: mean 0.061 -> 0.163, std 0.160 -> 0.424.
  - Recorded, not interpreted.

**Holdout metrics** (checkpoint meta; the training log prints the same):

| predictor | rmse | yaw | pitch | cmp_yaw | cmp_pitch | amp_yaw | amp_pit |
|---|---:|---:|---:|---:|---:|---:|---:|
| `g6_clean_retrain` (= `g6_baseline`) | 0.726 | 0.809 | 0.632 | 5.312 | 4.198 | 0.62 | 0.38 |
| `g6_clean_dag` | 0.739 | 0.830 | 0.635 | 5.512 | 4.223 | 0.62 | 0.44 |
| `g6_clean_dag_w30` | 0.766 | 0.851 | 0.669 | 5.685 | 4.542 | 0.70 | 0.64 |
| repeat_prev | 0.688 | 0.801 | 0.552 | 5.203 | 3.395 | 0.99 | 0.88 |
| zero | 0.903 | 1.100 | 0.649 | 7.964 | 4.358 | 0 | 0 |

**Final-epoch train loss** (training log only; not stored in meta):
`g6_clean_dag` 0.1887, `g6_clean_dag_w30` 0.2847, `g6_clean_retrain` 0.1150.
These are losses over three different training distributions and are not
comparable with each other.

### Limits

- **The holdout holds only clean-optimal demonstrations, no recoveries.** It
  cannot measure what DAgger data is for. These offline numbers are not
  evidence for or against the DAgger models' recovery behaviour. Live flights
  are the test, and none has been flown.
- One seed per model, one holdout course (sharing terrain with the training
  course `wild_preserve_circuit`), 2,529 chunks.
- The exact-state filter's recency threshold (1% residual) is the code's own
  choice, and no sensitivity sweep was run on it.
- All 36 DAgger episodes were flown with `g6_baseline`. Their takeover spans
  reflect that policy's failures, not the new models'.
- The 108-frame cache byte-compare was not re-derived.

### Where the brief disagreed with the data

- **Legacy `dag_*` plan rows: 7, not 6.** Six are section `dagger`, and
  `dag_archive_ambit` is section `takeover`. All 7 are on disk and none was
  selected.
- `@cur.last_size`'s exactness rule is "a sighting with positive extent in
  the stored run", stricter than the brief's "seen within the run".
- Brief omitted: `exact_state_mask` also requires the whole feature-history
  window to be stored (a no-op at history 1), and it raises on an unclassified
  detection column.
- The 108-frame byte-compare could not be re-derived under this pass's
  no-pixels constraint.
- Everything else matched as briefed: 43,375 / 147,274; 44 + 36 / 0;
  524.4 s / 12.09 ms; 74 / 38 / 36; 17,657 (40.7%) / 5,938 (13.7%); 0 join
  problems; 2,529 holdout chunks; 58,534 + 6,315 = 64,849 (9.7%); 6,315 /
  11,714 (53.9%); 83,620; 3 m 42 s and 4 m 29 s; every table cell; the three
  train losses; 126 tensors at max |diff| 0.0; 1,308 / 3; 27 and 16.

### Open, flagged, not acted on

- `docs/ACTIVE_STAGE.md`'s **Frozen** paragraph still says §2 `frames_index`
  and §3 sparse storage are "not built — every episode is dense". As of today
  36 atlas episodes are sparse, and `RECORDER_FREEZE.md` says so. It was not
  edited from here.
- The six `g6_wildStalom_default_eval*` manifests carry no `course` key. The
  holdout-course check above found them through their plan rows, not through
  their manifests.

## 2026-09-16 [20:45] — The first clean+DAgger flights on the Stalom holdout: takeover 11.7/9.0% (`g6_clean_dag`) and 7.0/7.1% (`g6_clean_dag_w30`) against 14.8/12.6%, but under a later-rescue regime that roughly doubled race time, with 1–3 policy-attributed losses per flight against 0, and policy-held segments 1.42× and 1.98× the reference against 1.13×

Follows [19:40]. Everything here was re-derived between 20:40 and 20:45 at
`HEAD` `3f1f91c` with a dirty tree, by re-running both scorers over
`g6_wildStalom_default_eval1`..`10`:
`scripts/score_eval.py` and `scripts/ring_eval.py --route
data/courses_routes/wild_preserve_stalom/default/g6_wildStalom_default_opt1.json`.
Sources read: the four new flights' `manifest.json`, `ticks.jsonl`,
`policy.jsonl` and `review.txt`, and `ring_eval.py`'s onset filters.
**`frames.bin` was never opened.** Where the brief disagrees with the data,
the data is used and the disagreement is stated.

### Apparatus

- **Flights**: eval7 and eval8 flew `g6_clean_dag`, eval9 and eval10 flew
  `g6_clean_dag_w30`. Every manifest's `policy` and `policy_weights` fields
  name that model. Holdout course `wild_preserve_stalom`, default mode.
  - **Flown 20:23–20:39**, back to back: eval7's `ticks.jsonl` was created at
    20:23:04 and closed at 20:25:26, and eval10's closed at 20:39:01. (The
    card and brief say 20:25; that is when eval7 ended.)
  - All four have `in_race_gate: true`, `decode_failures: 0`, 0 `seq == -1`
    ticks, 0 ticks without telemetry, and `len(ticks) == len(policy rows) ==
    n_frames` (6,019 / 4,391 / 5,654 / 5,623).
  - None has `frames_pruned`, `compacted_from` or `policy_full.jsonl`, so the
    `takeover_pct` compaction trap does not apply.
  - None has a plan row, and the manifests carry no `course` key; the course
    field was left blank on purpose. Only eval1–6 are in
    `data/course_plan_atlas.json`.
- **Comparison flights** were re-scored in the same run: eval1/2 are
  `g6_baseline`, eval3/5 are `g6_default_only`, and eval4/6 are
  `g6_reverse_only`. Only the baseline is quoted below.
- **Sanity gate PASS**: the DP alignment puts opt1's 25 rings in order at
  exact `game_time` (max |dt| 0.000 s). The greedy cross-check gets 25/25 at
  every radius from 10 to 60 yd.
- **Passage**: every one of the ten flights passes all 25 rings. The largest
  closest approach over all ten is 15.5 yd (eval1, ring 17), and the largest
  among eval7–10 is 15.2 yd (eval7, ring 6).

### `score_eval.py`

| flight | model | race_s | tko% | yawrev/s | \|yaw\| | commit | slow% | loss P/H |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval1 | `g6_baseline` | 73.5 | 14.8 | 0.75 | 19.81 | 26.3 | 3.1 | 0/1 |
| eval2 | `g6_baseline` | 89.1 | 12.6 | 0.65 | 19.08 | 29.4 | 11.8 | 0/1 |
| eval7 | `g6_clean_dag` | 142.2 | 11.7 | 0.64 | 17.73 | 27.8 | 14.2 | 2/0 |
| eval8 | `g6_clean_dag` | 99.5 | 9.0 | 0.86 | 19.75 | 22.9 | 8.3 | 1/1 |
| eval9 | `g6_clean_dag_w30` | 132.6 | 7.0 | 1.43 | 27.01 | 18.9 | 26.3 | 3/0 |
| eval10 | `g6_clean_dag_w30` | 130.7 | 7.1 | 1.05 | 31.23 | 29.9 | 17.5 | 3/0 |

Takeover disagreement (takeover ticks only):

| flight | tko_s | sgnY% | p/hY | divY %/s |
|---|---:|---:|---:|---:|
| eval1 | 11.0 | 25.2 | 0.16 | −201.0 |
| eval2 | 11.3 | 11.2 | 0.19 | −165.2 |
| eval7 | 16.9 | 15.8 | 0.35 | −122.9 |
| eval8 | 9.0 | 12.5 | 0.17 | −181.3 |
| eval9 | 9.4 | 17.8 | 0.33 | −99.1 |
| eval10 | 9.4 | 21.6 | 0.28 | −105.8 |

- **Takeover seconds per onset** (score_eval `tko_s` ÷ ring_eval measure-1
  onsets): eval7 16.9/15 = **1.13**, eval8 9.0/8 = **1.13**, eval9 9.4/13 =
  **0.72**, eval10 9.4/6 = **1.57**; baseline 11.0/12 = **0.92** and
  11.3/12 = **0.94**.
  - This ratio mixes two scripts. `tko_s` is over the whole recording, while
    onsets are in-race only.
  - eval10's 6 onsets include the one after the last ring (see below).
- **Policy-attributed losses** went from **0 on every one of eval1–6** to
  **2, 1, 3, 3** on eval7–10. Attribution is score_eval's rule: a
  `is_gliding` true→false transition is charged to whoever held the stick
  `ATTRIB_S` = 1.0 s before it.

### `ring_eval.py`, per model (two flights pooled)

| measure | `g6_baseline` | `g6_clean_dag` | `g6_clean_dag_w30` |
|---|---:|---:|---:|
| 1 onsets (per flight) | 24 (12, 12) | 23 (15, 8) | **19** (13, 6) |
| 6 glide / speed / behind-near / behind-far / ahead-undet / wrong-side / unclassified | 0/2/1/12/4/2/3 | 1/1/2/17/2/0/0 | 2/1/3/7/3/0/2 (of 18) |
| 4 held-segment time ratio vs reference (n seg) | 1.129 (28) | 1.415 (30) | 1.978 (37) |
| 4 clean-entry ratio (n seg) | 1.156 (15) | 1.535 (20) | 2.206 (27) |
| 5 held-segment median of mean distance, yd | 3.3 | 4.0 | 6.0 |
| 7 stable dropout events: n, R%ev, base R% | 24, 48, 49 | 28, 41, 32 | 25, 68, 43 |
| 7 all dropout events: n, R%ev, mean yaw | 177, 48, −3.9 | 210, 30, −13.6 | 324, 43, −4.7 |
| 8 hand-backs / followed by an onset | 24 / 22 | 23 / 21 | 18 / 17 |
| 8 hand-back → next onset, median s | 4.6 | 6.7 | 8.1 |
| 8 next onset at the same ring | 3 | 4 | 6 |

- **`w30` has 19 onsets; 18 is the classified subset.** eval10's sixth onset
  is at ring index 25, after the last ring. Measure 1 counts it, and so do
  measure 2 (79% of the post-ring-24 time held by the operator) and measure 3.
  Measure 6 skips it on purpose: `pre_onset` does `if k >= K: continue`,
  because there is no target ring to classify it against. Measure 6's "all"
  row therefore reads 106 against measure 2's sum of 107. That onset also has
  no hand-back in race, so measure 8 counts 18 hand-backs. **19 is the onset
  count; 18 is the number of onsets that have a category.**
- **`g6_clean_dag`'s dropout-yaw prior is itself left-leaning.** Its base R%
  (all policy-held ticks beyond the deadband) is 32, against 49 for the
  baseline. Its all-events R%ev of 30 sits at that prior. The stable-event
  R%ev of 41 is above it, on n = 28.
- **eval9 alone has 5 onsets at ring 24**, the approach to the last ring.

### Owner's live reviews (`review.txt`, quoted)

- **eval7**: "recovery is genuinely bad, hesitant to start move camera,
  doesn't recover in correct direction, doesn't recover by itself too much";
  "when ring on screen not bad as always"; "Some good patterns like gather
  altitude, move camera down when looking at sky were noticed."
- **eval8**: "genuinely not bad first quarter, misses middle low altitude+hard
  terrain part. okayish 3rd quarter"; "Recovery behavior worked correctly
  several times(at start)"; "when hitting walls it starts rotates enough to
  start moving again, but stops rotation and starts flying forward near wall
  without rotating enough close to finish line".
- **eval9**: "aggresive recovery, starts with a lag then is very aggresive, and
  changes direction"; "Sometimes still continues to fly forward when losing
  ring"; "Almost solved very hard middle part"; "speed policy bugged on last
  quarter, rotated fully after hitting a wall"; "Genuinely very promising
  behavior".
- **eval10**: "best ever patterns of recovery behavior. solved the middle part
  going off the route completely, didn't hit a last wall"; "Very good
  behaviour on ring present, best seen recovery behavior off holdout course".

The flight card's pre-flight expectations and their outcomes are recorded in
`docs/FLIGHT_CARDS.md` under "2026-09-16 — G6 clean+DAgger". Three outcomes
there turn on numbers above: shorter takeovers for `g6_clean_dag` **wrong**
(1.13 s/onset against 0.92/0.94); its commit 26–30 held on eval7 and was wrong
on eval8; and `w30`'s |yaw| above `g6_clean_dag`'s **held**.

### Limits

- **The intervention regime changed between sessions.** eval7–10 race times
  are 99.5–142.2 s, against 73.3–90.6 s on eval1–6, because the operator let
  these flights go far off the route before rescuing.
  - score_eval's own docstring says takeover% "measures the operator's
    decision to intervene, not the model". So takeover%, onset counts, and
    everything downstream of when a takeover starts or ends (measures 1, 2,
    6, 8, and seconds per onset) are **not comparable** across the two
    sessions.
  - The same goes for which segments count as policy-held (measures 4 and 5):
    under later rescue, held segments can include more off-route flying. That was not measured separately.
- **Two flights per model, one seed, one course and mode.** Session variance
  here has been measured at 1.7× (`docs/FLIGHT_CARD_FORMAT.md`). Within-model
  spread is already visible: `g6_clean_dag` race time 142.2 against 99.5,
  onsets 15 against 8.
- **The loss attribution is a 1.0 s window rule.** It is not a verified cause.
  A later rescue also leaves the policy holding the stick in more states where a
  loss can happen, which confounds the 0 → 1–3 change.
- Measure 6's categories are first-match heuristic rules (2D only, no altitude). A
  "speed-loss" is a possible impact that cannot be confirmed.
- The holdout shares terrain with training course `wild_preserve_circuit`.
- Not measured: whether the policy recovered unaided in any given episode.
  That is visible only in the reviews. Neither script separates "went off
  route and came back without a takeover" from "never left".

### Where the brief disagreed with the data

- Every number in the brief matched a re-run output exactly: both score_eval
  tables, all ring_eval measures quoted, the 15.5 yd maximum, and the five
  seconds-per-onset ratios.
- **Onsets for `w30`**: the brief asked for a reconciliation between 19 and
  18. Both are the script's output. 19 is the onset count, and 18 excludes
  eval10's after-last-ring onset, which measure 6 cannot classify. The flight
  card's ring_eval table prints **18** in its "onsets" column.
- **Flight window**: brief and card say 20:25–20:39. The files show
  **20:23–20:39**; 20:25:26 is when eval7 closed.

### Open, flagged, not acted on

- `docs/FLIGHT_CARDS.md`'s ring_eval table gives `g6_clean_dag_w30` **18**
  onsets where measures 1–3 count 19. It was not edited from here.
- The card's review summary renders eval10's "best seen recovery behavior off
  holdout course" as "the best recovery ever seen on the holdout". The
  owner's phrase is ambiguous: it could mean off the route on the holdout, or
  away from the holdout course. The quote above is verbatim, and the card was
  not edited.
- eval9's review reports "speed policy bugged on last quarter". Whether the
  speed rule misfired was not investigated. eval9 has the highest slow% of
  the ten flights (26.3, against eval6's 26.1), plus 5 onsets at
  ring 24.

## 2026-09-16 [20:52] — Four clean+DAgger flights on the training course Emberflow Flight: takeover 9.7/6.3% (`g6_clean_dag`) and 5.1/4.9% (`g6_clean_dag_w30`), 1–3 policy-attributed losses per flight, and no ring route, so no per-ring measure exists

Follows [20:45]. Everything here was re-derived at 20:51 at `HEAD` `3f1f91c`
with a dirty tree, by re-running
`scripts/score_eval.py g6_emberflow_default_eval13 g6_emberflow_default_eval14 g6_emberflow_default_eval11 g6_emberflow_default_eval12`.
Sources read: the four flights' `manifest.json`, `ticks.jsonl`, `policy.jsonl`
and `review.txt`, and the `meta` of both checkpoints.
**`frames.bin` was never opened.**

### Apparatus

- **Flights**: eval11 and eval12 flew `g6_clean_dag_w30`, and eval13 and
  eval14 flew `g6_clean_dag`. Every manifest's `policy` and `policy_weights`
  name that model. Course `emberflow_flight`, default mode.
  - **Flown 20:41–20:50**, in the order 11, 12, 13, 14. That is from the
    `ticks.jsonl` birth and modification times: eval11 was created 20:41:17,
    and eval14 closed 20:50:09.
  - All four have `in_race_gate: true`, `decode_failures: 0`, 0 `seq == -1`
    ticks, and `len(ticks) == len(policy rows) == n_frames` (eval11–14:
    3,651 / 4,349 / 3,843 / 3,885).
  - None has `frames_pruned`, `compacted_from` or `policy_full.jsonl`, so the
    `takeover_pct` compaction trap does not apply.
  - None has a plan row, and their manifests carry `course: null` and
    `mode: null`. The course comes from the episode name and the driver's
    brief.
- **This is a training course, not a generalisation test.** Both checkpoints'
  `train_episodes` hold four Emberflow episodes:
  - `g6_emberflow_default_opt1` and `g6_emberflow_reverse_opt1`
    (clean-optimal): 1,282 and 1,468 chunks in both models.
  - `g6_emberflow_default_dag1` and `dag2` (DAgger). Per `exact_state_filter`,
    the filter kept **42 of 106** and **108 of 230** chunks. `g6_clean_dag`
    trains on 42 and 108. `g6_clean_dag_w30` records **166 and 426** after its
    oversampling.
  - Both DAgger episodes were flown with `g6_baseline` ([19:40]).
  - The holdout generalisation flights are eval7–10 on `wild_preserve_stalom`
    ([20:45]).

### `score_eval.py`

| flight | model | race_s | tko% | yawrev/s | \|yaw\| | commit | slow% | loss P/H |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval13 | `g6_clean_dag` | 88.3 | 9.7 | 0.78 | 14.13 | 18.1 | 17.1 | 3/1 |
| eval14 | `g6_clean_dag` | 89.7 | 6.3 | 0.73 | 15.92 | 21.7 | 30.8 | 2/0 |
| eval11 | `g6_clean_dag_w30` | 83.5 | 5.1 | 0.95 | 20.68 | 21.7 | 18.7 | 1/0 |
| eval12 | `g6_clean_dag_w30` | 100.4 | 4.9 | 1.21 | 23.49 | 19.4 | 28.4 | 2/0 |

Takeover disagreement (takeover ticks only):

| flight | tko_s | sgnY% | p/hY | divY %/s |
|---|---:|---:|---:|---:|
| eval13 | 8.5 | 26.7 | 0.26 | −176.5 |
| eval14 | 5.8 | 20.2 | 0.43 | −96.1 |
| eval11 | 4.6 | 25.0 | 0.30 | −125.4 |
| eval12 | 5.1 | 27.4 | 0.29 | −182.3 |

- **eval11 is THIN** (4.6 s of takeover, under 5 s). The script reports its
  disagreement row as not rankable.
- Loss attribution is score_eval's 1.0 s window rule, as in [20:45], and is
  not a verified cause.

### Owner's live reviews (`review.txt`, quoted)

- **eval11**: no `review.txt`.
- **eval12**: "recovered on last seconds, signaling that has very low
  knowledge on how to recover in this location"; "genuinely very good".
- **eval13**: "biased toward turning right on lost cp."; "close to none
  recovery"; "hesitant to act on detection loss"; "genuinely bad".
- **eval14**: "same issues as first flight".

### Not measured

- **No ring route is marked for `emberflow_flight`.**
  `data/courses_routes/` holds only `wild_preserve_stalom`, so
  `scripts/ring_eval.py` cannot run. There are no onsets per ring, no onset
  categories, no held-segment time or distance ratios, no hand-back measures,
  and no detection-dropout yaw direction.
- **The owner's "biased toward turning right" on `g6_clean_dag` is therefore
  not machine-checked here.** On the holdout, ring_eval measured the same model
  **left**-leaning: all-events R%ev 30 against a base R% of 32 ([20:45]).
  - The two observations come from different courses.
  - Without an Emberflow route, they neither contradict nor confirm each
    other.

### Limits

- Two flights per model, one seed, one course, one mode. eval11 is THIN.
- A training course: both models saw clean demonstrations and DAgger
  corrections from this course.
- The intervention regime on these flights was not recorded separately.
  Takeover% measures the operator's decision to intervene (score_eval's
  docstring). These numbers are not placed beside the holdout's for that
  reason, as well as the course difference.

### Where the brief disagreed with the data

- **None.** Every score_eval number in the brief matched the re-run exactly,
  and so did the 42/106 and 108/230 filter counts and all quoted reviews.
- The brief did not give the flight window; 20:41–20:50 is from file times.
- The brief did not give `w30`'s oversampled Emberflow DAgger chunks
  (166 / 426); they are from its meta.

## 2026-09-16 [21:05] — `g6_clean_dag_w50` trained at the owner's request: holdout RMSE 0.816, and every holdout error and amplitude column rises monotonically with DAgger share (0 / 9.7 / 30 / 50%); not yet flown

Follows [20:52]. The owner asked for a 50% DAgger mix to compare against the
current cycle, after judging `g6_clean_dag_w30` the best-feeling model so far:
"dag w30 is best model we currently have in roster across all generations".
Everything below was read at 21:05 from the `meta` of the five checkpoints
in `data/models/atlas/policies/`, and from `scripts/gen5/train_policy_gen5.py`
and `src/mountnav/policy/training_gen5.py`. **`frames.bin` was never opened.**

### Apparatus

- **Command**: the same as `g6_clean_dag_w30`'s, except
  `--mix clean-optimal:0.5,dagger:0.5 --mix-mode oversample`. In the meta, only
  `mix`, `mix_delivered`, `train_composition`, `n_train_chunks`,
  `train_episodes` (per-episode chunk counts), `holdout_metrics` and
  `trained_at` differ from w30's. Seed 0, 8 epochs, git `3f1f91c+dirty`.
- **Training set**: the same 72 episodes as w30, in the same order. That is 36
  clean-optimal episodes plus **36 DAgger episodes over 18 courses** (two
  per course). The holdout is `g6_wildStalom_default_opt1` and
  `reverse_opt1` (2,529 chunks), and no training episode is on
  `wild_preserve_stalom`.
- **Mix**: `mix_achieved: true`. Clean-optimal is 58,534 chunks and DAgger is
  58,534, for 117,068 in all. The DAgger chunks are the exact-state filter's
  6,315 unique chunks (from 11,714 before the filter), repeated **×9.27**.
  w30 repeated the same 6,315 to 25,086 (**×3.97**).
- **Normalization is identical to w30** (`norm_mean` and `norm_std` are equal
  element for element). The code explains why. `fit_normalization` runs over
  `raw_mats`, which holds one matrix per *unique* episode (deduplicated in
  `uniq`) and is limited to the training paths. For pruned episodes it also
  keeps only observed ticks. The resampled `train_samples` from `apply_mix`
  never reach it. The mix changes how often chunks are drawn, not the
  z-scoring.
- **Training**: the checkpoint's `trained_at` and file mtime are 21:04:30. The
  brief gives a 20:57:20 start, about 48 s per epoch, and train loss
  0.5205 → 0.3287 with the last epoch at 0.3415 → 0.3287 (still falling).
  **These could not be re-derived**: the meta stores no loss history, and no
  training log exists on disk.

### Holdout, the DAgger-share series (same recipe, seed 0, 2,529 chunks)

| model | DAgger share | rmse | yaw | pitch | cmp_yaw | cmp_pitch | amp_yaw | amp_pitch |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `g6_clean_retrain` (= `g6_baseline`) | 0% | 0.726 | 0.809 | 0.632 | 5.312 | 4.198 | 0.62 | 0.38 |
| `g6_clean_dag` | 9.7% | 0.739 | 0.830 | 0.635 | 5.512 | 4.223 | 0.62 | 0.44 |
| `g6_clean_dag_w30` | 30% | 0.766 | 0.851 | 0.669 | 5.685 | 4.542 | 0.70 | 0.64 |
| `g6_clean_dag_w50` | 50% | 0.816 | 0.912 | 0.707 | 6.172 | 4.844 | 0.83 | 0.76 |
| repeat_prev | — | 0.688 | 0.801 | 0.552 | 5.203 | 3.395 | 0.99 | 0.88 |
| zero | — | 0.903 | 1.100 | 0.649 | 7.964 | 4.358 | 0 | 0 |

- **The shares come from the chunk counts**: 6,315 / 64,849 = 9.7%,
  25,086 / 83,620 = 30.0%, and 58,534 / 117,068 = 50.0%.
- **All seven columns rise monotonically with DAgger share**, errors and
  amplitudes alike. At 4 decimals, amp_yaw goes 0.6193 → 0.6243 →
  0.6965 → 0.8300.
- **Pitch error on w30 and w50 is above the zero predictor.** Per-step
  pitch is 0.669 and 0.707 against 0.649, and compound pitch is 4.542 and
  4.844 against 4.358. On `g6_clean_dag` and the baseline, pitch is below
  zero on both measures. Overall rmse and every yaw column stay below zero
  for all four models.

### Limits

- **The holdout contains no recoveries.** It is two clean-optimal episodes, so
  it cannot score the recovery behaviour DAgger data is meant to teach.
- **The offline column has not matched the live ranking.** In the live
  flights so far, w30 had the worst holdout numbers of any flown model, and
  it was the owner's preferred model. Those flights have their own confounds:
  two flights per model, and a changed intervention regime ([20:45], [20:52]).
- One seed per model, and no variance across seeds was measured.
- w50 draws each unique DAgger chunk about 9.3 times per epoch. Whether it
  overfits those chunks was not measured, and the held-out set contains no
  DAgger-type states.
- **Not yet flown.**

### Where the brief disagreed with the data

- **w30's oversampling factor**: the brief says "~3.1x". The meta gives
  6,315 → 25,086, which is **×3.97**, and [19:40] already records ×3.97.
- Every holdout number in the brief matched the meta to 3 decimals (2 for
  amplitudes). So did the chunk counts, the 72 episodes, the holdout
  names and the identical normalization.
- The brief does not state the size of the DAgger set. The meta has 36
  DAgger episodes on 18 courses. [13:51]'s count of 12 on 6 courses predates
  the later recordings.
- Training start time, epoch durations and the loss curve could not be
  re-derived; see Apparatus.

## 2026-09-16 [23:58] — Five DAgger-mix flights: `g6_clean_dag_w30` twice on Vakthros (takeover 11.8/7.0%), `g6_clean_dag_w50` twice on the Stalom holdout (4.8/8.5%, all 25 rings passed, held-segment ratio 1.612, 3–4 policy-attributed losses per flight) and once on Uktulut (9.1%); eval17 logged at 35.5 Hz because of 55 stalls of 236–488 ms

Follows [21:05]. Written 2026-09-17 00:01; dated by the flights' tick files.
Everything below was re-derived at `HEAD` `3f1f91c` with a dirty tree, by
re-running `scripts/score_eval.py` over wildStalom eval1–10, 17, 18,
emberflow eval11–14, vakthros eval15, 16 and uktulut eval19, and
`scripts/ring_eval.py --route
data/courses_routes/wild_preserve_stalom/default/g6_wildStalom_default_opt1.json`
over wildStalom eval1–10, 17, 18. Sources read: the five new flights'
`manifest.json`, `ticks.jsonl`, `policy.jsonl` and `review.txt`.
**`frames.bin` was never opened.**

### Apparatus

- **Flights** (manifest `policy` and `policy_weights` name the model in
  every case; `course` and `mode` are null, no plan rows; all default mode):
  - `g6_vakthros_default_eval15`, `eval16` — `g6_clean_dag_w30`, training
    course. Ticks 21:23:58–21:26:08 and 21:27:05–21:29:09.
  - `g6_wildStalom_default_eval17`, `eval18` — `g6_clean_dag_w50`, holdout.
    Ticks 23:32:20–23:34:07 and 23:53:04–23:54:59.
  - `g6_uktulut_default_eval19` — `g6_clean_dag_w50`, training course, flown
    outside the flight card. Ticks 23:56:12–23:57:44.
- **Deleted flights**: a first eval18 and a first eval19 were deleted by the
  owner ("something bugged again", per the brief). They are gone and nothing
  about them was measured; the eval18 and eval19 above are the re-flown ones.
- **Integrity**: all five have `in_race_gate: true`, `decode_failures: 0`,
  0 `seq == -1` ticks, 0 ticks without telemetry, no `policy_full.jsonl`, no
  `compacted_from`, and `len(ticks) == len(policy rows)` (5,469 / 5,330 /
  3,801 / 4,955 / 4,031).
- **Pruning**: eval15–17 carry `frames_pruned` with pad 30 (kept 1,393 of
  5,469, 967 of 5,330, 669 of 3,801); eval18 and eval19 are dense. The
  manifests' note says only `frames.bin` was pruned, so the ticks and
  policy rows the scorers read are whole and the `takeover_pct` compaction
  trap does not apply. **All g6 eval flights eval1–17 are now pruned at
  pad 30: 16,292 of 72,730 frames kept** (summed from the manifests; pruned
  23:38–23:44, after [20:45] and [20:52] recorded eval1–14 as unpruned).
- **ring_eval sanity gate PASS** (DP: 25/25 in order, max |dt| 0.000 s;
  greedy 25/25 at every radius 10–60 yd). eval17 **starts in takeover**, so
  its first takeover run has no onset.

### `score_eval.py`

| flight | model | course | race_s | tko% | yawrev/s | \|yaw\| | commit | slow% | loss P/H | hz |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| eval15 | `g6_clean_dag_w30` | vakthros | 128.9 | 11.8 | 0.96 | 17.50 | 18.2 | 29.4 | 3/0 | 42.3 |
| eval16 | `g6_clean_dag_w30` | vakthros | 124.0 | 7.0 | 1.09 | 26.88 | 24.6 | 18.9 | 3/0 | 42.9 |
| eval17 | `g6_clean_dag_w50` | wildStalom | 106.7 | 4.8 | 1.29 | 43.76 | 34.0 | 19.3 | 4/0 | **35.5** |
| eval18 | `g6_clean_dag_w50` | wildStalom | 114.9 | 8.5 | 1.37 | 26.93 | 19.6 | 38.3 | 3/0 | 43.0 |
| eval19 | `g6_clean_dag_w50` | uktulut | 92.0 | 9.1 | 1.51 | 28.06 | 18.6 | 16.1 | 2/1 | 43.8 |

Takeover disagreement (takeover ticks only):

| flight | tko_s | sgnY% | p/hY | divY %/s |
|---|---:|---:|---:|---:|
| eval15 | 15.5 | 10.4 | 0.46 | −122.5 |
| eval16 | 8.8 | 8.2 | 0.43 | −155.1 |
| eval17 | 5.5 | 23.2 | 0.16 | −99.0 |
| eval18 | 10.0 | 17.5 | 0.30 | −116.7 |
| eval19 | 8.4 | 21.7 | 0.41 | −114.7 |

- None is THIN (eval17's 5.5 s is the smallest, above the 5 s line).
- The re-run of eval1–14 in the same invocation reproduced [20:45] and
  [20:52] exactly.
- **Takeover seconds per onset** (score_eval `tko_s` ÷ ring_eval onsets, the
  same mixed-script ratio as [20:45]): eval17 5.5/9 = **0.61**, eval18
  10.0/8 = **1.25**.
- Losses are score_eval's 1.0 s attribution window, not a verified cause.

### eval17's capture rate

eval17 logged 3,801 armed policy rows over 107.1 s (35.5 Hz); every other g6
eval flight (eval1–16, eval18, eval19) is 40.9–44.6 Hz. From the `t_capture`
gaps of its policy rows:

- **Median gap 23.6 ms**, the same as the others (22.4–24.5 ms), and p90
  27.4 ms.
- **55 gaps exceed 10× the median** (236–488 ms, median 412 ms), summing to
  **21.9 s**, max 488 ms. No other g6 eval flight has more than one such
  gap (eval4: one, 0.25 s); eval18 has none.
- They start 11.7 s into the recording and recur to the end, denser in the
  second half (per 10 s bins: 0, 7, 1, 2, 2, 5, 7, 6, 9, 10, 6).
  48 of the 55 begin on a policy-held row.
- Across those gaps `seq` advances a median 46 (range 1–54), against a
  median step of 3 elsewhere.
- score_eval's `tko%` is a row share. Weighted by the gap that follows each
  row, eval17's takeover share is **6.14%** (row share 4.84%); eval18's is
  8.67% (row share 8.50%).
- The cause was not investigated.

### `ring_eval.py`, holdout (`g6_clean_dag_w50` = eval17 + eval18)

| measure | `g6_baseline` | `g6_clean_dag_w30` | `g6_clean_dag_w50` |
|---|---:|---:|---:|
| rings passed / max closest approach, yd | 25, 25 / 15.5 | 25, 25 / 12.3 | 25, 25 / **23.3** (eval17, ring 6) |
| 1 onsets (per flight) | 24 (12, 12) | 19 (13, 6) | 17 (9, 8) |
| 6 glide / speed / behind-near / behind-far / ahead-undet / wrong-side / unclassified | 0/2/1/12/4/2/3 | 2/1/3/7/3/0/2 | 1/1/2/6/**7**/0/0 |
| 4 held-segment time ratio (n seg) | 1.129 (28) | 1.978 (37) | 1.612 (36) |
| 4 clean-entry ratio (n seg) | 1.156 (15) | 2.206 (27) | 1.736 (26) |
| 5 held-segment median of mean distance, yd | 3.3 | 6.0 | 4.9 |
| 7 stable dropout events: n, R%ev, base R% | 24, 48, 49 | 25, 68, 43 | 28, **26**, 34 |
| 7 all dropout events: n, R%ev, mean yaw | 177, 48, −3.9 | 324, 43, −4.7 | 224, 36, **−24.2** |
| 8 hand-backs / followed by an onset | 24 / 22 | 18 / 17 | 18 / 16 |
| 8 hand-back → next onset, median s | 4.6 | 8.1 | 9.2 |
| 8 next onset at the same ring | 3 | 6 | 5 |

- **23.3 yd is the widest closest approach of all twelve holdout flights.**
  At that ring the greedy cross-check passes only 7 rings at 10, 15 and
  20 yd on eval17; from 30 yd up it passes 25.
- **Stable dropout events lean left**: 20 of 28 turn left (7 right, 1
  straight); eval18 alone is 11 left of 12 (1 right). Stable mean yaw
  −33.8 deg/s. The model's prior (base R%) is 34.
- 7 of `w50`'s 17 onsets are ahead-undetected: 5 on eval17, 2 on eval18.
- Its onsets fall at rings 6, 6, 10, 10, 16, 18, 18, 24, 24 (eval17) and
  6, 10, 10, 12, 16, 22, 23, 24 (eval18); ring 22 is owned by `w50` alone
  among the six models.

### Owner's live reviews (`review.txt`, quoted)

- **eval15**: "felt bad, maybe bad run seed."; "tried to recover, but very
  hard spots to actually succeed in it."; "need retry".
- **eval16**: "okay this felt much better"; "1 big issue that is noticable
  here, has known hardship with intentianolly losing a lot of altitude,
  aligns for rotation, but doesn't aling altitude enough."; "bad detection at
  the start causes misbehaving i guess - similar to old models"; "not bad at
  avoiding obstacles at hard mid, very reactive, not bad, not best run
  though, but at the top of what ive witnessed".
- **eval17**: "very aggresive on the recoveries. made some really good ones.
  Probably best ever seen recovery."; "generally felt not bad".
- **eval18**: "it's very aggresive therefore sometimes very good on
  recoveries, but it's very unstable because of that".
- **eval19**: "it's very unstablee, doesn't remember the course very good,
  only sometimes very aggresive turns related to course."; "genuinely bad".

### Limits

- **Two holdout flights for `w50`**, one seed, one course and mode; session
  variance has been measured at 1.7× (`docs/FLIGHT_CARD_FORMAT.md`).
- **eval17 was logged at a lower capture rate**, with 21.9 s of its 107.1 s
  inside 55 stalls. Every row-counted measure on it (tko%, reversal rates,
  |yaw|, commit, slow%, dropout events, onset timing) rests on uneven row
  spacing.
- **eval19 is a single flight on a training course**, flown outside the card.
  eval15/16 are on a training course too. Neither is a generalisation test,
  and neither course has a ring route, so no per-ring measure exists for
  them.
- **The deleted first eval18 and eval19 are gone and unmeasured.**
- **Takeover% measures the operator's decision to intervene**, not the model
  (score_eval's docstring); so does everything downstream of when a takeover
  starts or ends (onsets, categories, hand-back gaps, which segments count as
  held). The intervention regime on these flights was not recorded.
- Measure 6 categories are first-match 2D heuristics; a speed-loss is a
  possible impact that cannot be confirmed.
- The holdout shares terrain with training course `wild_preserve_circuit`.

### Where the brief disagreed with the data

- **None of the numbers.** Every score_eval value (both tables, all five
  flights, including hz) and every ring_eval value quoted — gate, 25 rings,
  23.3 yd, 17 onsets (9, 8), categories 1/1/2/6/7/0/0, ratios 1.612 / 1.978 /
  1.129, distances 4.9 / 6.0 / 3.3, hand-back medians 9.2 / 8.1 / 4.6, stable
  R%ev 26 with 20 of 28 left and eval18 11 of 12 left, all-events R%ev 36,
  mean yaw −24.2, base R% 34 — matched the re-run exactly. The 16,292 of
  72,730 pruning total matched the manifests.
- The brief gave no tick-gap figures, flight windows, clean-entry ratio,
  hand-back counts or per-flight onset rings; those are from the re-run and
  the files.

## 2026-09-17 [14:15] — eval17's 55 stalls recur every 21.7 written frames (= 128 MiB), the same rhythm clean flights show at 80–89 ms, and the likeliest cause is the control loop's synchronous frame write on a nearly full btrfs; the owner names `g6_clean_dag_w30` the best model so far, and V13–V19 are recorded as open questions

Follows [23:58]. Written 14:15, re-derived between 13:55 and 14:15 at `HEAD`
`3f1f91c` with a dirty tree. Sources: `src/mountnav/policy/live_chunked.py`,
`src/mountnav/recorder/writer.py`, `src/mountnav/viewer/timeline_screen.py`,
`PROJECT.md` §7; `policy.jsonl`, `ticks.jsonl` and `manifest.json` of the g6
eval flights; `findmnt` / `df` on the data volume now; and a
`scripts/score_eval.py` re-run over eval10 and eval12. **`frames.bin` was
never opened** (only file sizes). Nothing here was run under Tk.

### Owner decision: `w30` is the reference

Owner, verbatim: *"i think dag w30 is best model we currently have in roster
across all generations, even keeping in mind that previous gens had memory of
holdout, this still remains best ever feeling for me."* [21:05] quoted the
first clause; this is the whole sentence.

The driver's analysis agreed that `g6_clean_dag_w30` is the current reference,
with caveats. Each one was checked against the earlier entries:
- **Takeover% is not comparable across sessions.** eval7–10 were flown under
  the later-rescue regime ([20:45]). `w30` scored 7.0/7.1% on 2 holdout
  flights.
- **Costs against `g6_baseline`** ([20:45], unchanged): held-segment time
  ratio 1.978 against 1.129, held-segment distance 6.0 against 3.3 yd, and
  yawrev/s 1.05–1.43 against 0.65–0.75.
- **Cross-generation context**, cited in one line each and not re-measured,
  per scope:
  - `g5_bigdata`: takeover mean 8.27% over 6 flights ([2026-08-27] "the
    showcase flights"). It lists 29 `wild_preserve_stalom` training
    episodes ([2026-09-10 17:06]).
  - `g5_gen3clean`: 7.90% over 2 flights, with 26 such episodes (same
    entries).
  - `g3_pass_split`: 5.9 / 5.7% (`g3speed_pass_split_wild`, `g3speed_wild2`,
    the pre-compaction figures), and its exposure cannot be verified.
  - `w30`: 7.0 / 7.1% with 0 holdout-course episodes.
  - **These are not the same course.** The 8.27% and 7.90% flights are named
    `eval_show_g5big_vak*` and `eval_show_g5g3c_vak*`, i.e. Vakthros, not
    the Stalom holdout. The g3 flights are named `_wild`, and the devlog
    lines found do not say which Wild Preserve course that is. Different
    courses, sessions and intervention regimes: context, not a ranking.

### The driver's lineup read after eval15–19 (the driver's view, recorded as such)

- `w30` stays the reference.
- `g6_clean_dag_w50` is unproven: one clean holdout flight (eval18, reviewed
  "very unstable"), eval17 compromised by stalls (below), and Uktulut eval19
  reviewed "genuinely bad".
- `g6_clean_dag` is superseded.
- `g6_baseline` is kept as the reference point.
- The mode models (`g6_default_only`, `g6_reverse_only`) answered their
  question.

### eval17's stalls: what the code does

- **The frame write is inline in the control loop.**
  `live_chunked.py:615` calls `writer.write(cropped, rec_tick)`, followed by a
  `sidecar.write` and `sidecar.flush()` of the policy row.
- `EpisodeWriter.write` (`writer.py`) does one synchronous
  `self._frames_f.write(...tobytes())` of 6,174,720 bytes per frame (6.17 MB,
  5.89 MiB), then `ticks.jsonl` write + `flush()`.
- **Only inference has its own thread**: `infer_thread` at
  `live_chunked.py:375`.
- `stage_latency_ms` records `policy` latency and injected deltas
  (`live_chunked.py:568–571`). **It does not record writer time**, so stall
  attribution below is by timing pattern, not by a direct measurement.

### eval17's stalls: what the timestamps show

From `t_capture` gaps in `policy.jsonl`. It is dense on all three flights
(`frame_idx` equals the row index), so row index equals frames written.
`ticks.jsonl` `t_tick` gives identical gaps.

| flight | model | median gap ms | p99.9 ms | max ms | gaps > 10× median | gaps > 60 ms |
|---|---|---:|---:|---:|---:|---:|
| eval17 | `w50` | 23.6 | **461** | **488** | 55 | 63 |
| eval18 | `w50` | 23.8 | **80** | 231 | 0 | 22 |
| eval10 | `w30` | 23.9 | **89** | 226 | 0 | 28 |

- **p99.9 depends on the percentile convention.** 80 / 89 / 461 is numpy's
  `higher` (and `inverted_cdf`). Default linear interpolation gives
  **77 / 87 / 461**.
- **Periodicity in bytes written.** Scanning periods 5–60 frames for the
  largest circular concentration of stall row indices, the top peak is the
  same in all three:
  - with gaps > 60 ms: eval17 21.70 (R = 0.43), eval18 21.72 (R = 0.76),
    eval10 21.73 (R = 0.80);
  - with eval17's 55 gaps > 10× median: 21.72 (R = 0.45).
  - 128 MiB ÷ 6,174,720 B = 21.74 frames.
  - On eval17 the peak is weaker and less separated: the second peak is 6.96
    frames at R = 0.38.
- **Stall size is constant and frequency grows.** On eval17's 55 stalls, the
  first ten average 355 ms and so do the last ten. Stalls per time-quarter of
  the recording: **7 / 6 / 18 / 24** (per row-quarter 7 / 4 / 16 / 28).
  That fits a filling disk. It does not prove one.
- **Inference is not the difference.** Median `latency_ms` over all rows:
  eval17 **28.4**, eval18 27.9, eval10 28.0.

### Filesystem and timing

- `/home` (which holds `data/`) is **btrfs, `compress=zstd:1`**, per `findmnt`
  now. Free space now is 196 G (`df -h`, 93% used).
- **Free space during eval17 was never measured.** The owner saw 4.2 GiB free
  after deleting the first eval18. Anything about eval17's own free space is a
  reconstruction.
- **Concurrent prune is ruled out by the manifests**: eval17's `ticks.jsonl`
  closed 23:34:07. The 17 eval `frames_pruned.at` span **23:38:43–23:44:57**,
  all after that.
- **Stated by the driver's investigation, not re-derived here**: no training
  or observe job was running; GC, CPU, the in-race gate and decode are ruled
  out; the kernel journal is clean; `dmesg` needs root.
- **Most likely cause (the investigation's reading, not verified):** the
  synchronous frame write blocking on a nearly full btrfs. The deleted first
  eval18 and an eval19 may have hit the same thing. They are gone, so that
  cannot be checked.
- **Options recorded, none implemented:**
  - keep ≥ ~50 GB free before recording;
  - a free-space guard at arm, plus free space written to the manifest;
  - a background writer thread with a bounded queue, which would also remove
    the everyday 40–90 ms hiccups seen on eval10/eval18;
  - per-tick writer time in `stage_latency_ms`.

### Housekeeping, verified on disk

- **Correction to [20:45] and [20:52]** (dated note, 2026-09-17): they
  describe eval1–10 and eval11–14 as having no `frames_pruned`, which was true
  when written. All 17 of eval1–17 are now pruned at **pad 30**: `at`
  23:38:43–23:44:57 on 2026-09-16, **16,292 of 72,730 frames kept**, every one
  with `frames_index.json`, and `original` equal to the tick count.
  - [23:58] already records the total and the timing.
  - The `ticks.jsonl` and `policy.jsonl` those entries scored are untouched.
  - The `score_eval.py` re-run on pruned eval10 and eval12 reproduces
    [20:45] / [20:52] exactly: race_s 130.7 / 100.4, tko% 7.1 / 4.9, yawrev/s
    1.05 / 1.21, |yaw| 31.23 / 23.49, commit 29.9 / 19.4, slow% 17.5 / 28.4,
    loss 3/0 and 2/0, tko_s 9.4 / 5.1, sgnY% 21.6 / 27.4, p/hY 0.28 / 0.29,
    divY −105.8 / −182.3.
- **eval18 and eval19 (the re-flown ones) are dense**: no `frames_pruned`, no
  index, 4,955 and 4,031 frames. The first eval18 and an eval19 were deleted
  by the owner ([23:58]).
- **Known issue, not fixed, deferred until after the evaluation round**: the
  label view's timeline reads `self.frames[idx]` for the tick being rendered
  (`timeline_screen.py:1990`, `_render`). `self.frames` comes from
  `read_episode` (line 201), which returns `SparseFrames` on a pruned episode.
  So scrubbing to a tick without a stored frame raises `FrameNotStored`.
  - That affects **53 pruned g6 episodes: 36 DAgger + 17 eval** (counted from
    manifests).
  - The file has no `has_frame` / `stored_ticks` / `FrameNotStored` handling.
    Line 811 also indexes `self.frames[idx]`, and other readers were not
    audited.
- **Deferred owner request**: the live-control plan course field should
  default to blank for eval flights, since evals must not be registered in the
  plan. Not implemented. Not checked in code here.

### Open questions recorded in `PROJECT.md` §7 (read there; one line each)

- **V13** (owner): does a direction-balanced (50/50 left/right, up/down)
  training set remove the per-model turn bias?
- **V14** (owner): retrain `w30`'s recipe with holdout-eval takeover chunks,
  per error cluster vs all clusters at once. It exposes the holdout and needs
  its own control.
- **V15** (driver): a second DAgger round flown by `w30`, pruned at pad 30
  rather than 10, against reweighting the first round.
- **V16** (driver): how much of the failure is detection. The plan is a
  ~300-frame off-route label test set and a YOLO 50/75/100% learning curve,
  with low-confidence predictions stated.
- **V17** (driver): a held last-seen screen-position column for the recovery
  direction, A/B on `w30`.
- **V18** (driver): temporal context: `--history 4`, a recurrent layer, or
  fine-tuning the last ResNet block.
- **V19**: verify pitch's counts-per-degree and sign before altitude work.
  From 30% DAgger share up, holdout pitch error exceeds the zero predictor.

### Limits

- The stall cause is inferred from timing pattern plus code structure. There
  is no writer-time instrumentation and no free-space record for eval17, and
  the kernel log could not be read without root.
- Periodicity rests on 55–63 stalls on eval17 and 22–28 hiccups on each clean
  flight; the concentration on eval17 is moderate (R ≈ 0.45).
- `w30`'s standing rests on 2 holdout flights under a changed intervention
  regime, and on the owner's judgement, quoted above.

### Where the brief disagreed with the data

- **Cross-generation takeover figures are not holdout flights.** The brief
  sets g5_bigdata 8.27% and g5_gen3clean 7.90% beside `w30`'s holdout
  7.0/7.1%. The source entry's flights are Vakthros (`*_vak*`). The g3
  `_wild` course could not be confirmed. g5_gen3clean's 7.90% is over **2**
  flights (the brief gives no count).
- **p99.9 80 / 89 ms** holds only under numpy's `higher` convention. Linear
  gives 77 / 87. 461 and the maxima 231 / 226 / 488 match under both.
- **Inference p50 "matches eval18"**: 28.4 against 27.9 ms, close but not
  equal.
- Matched exactly: 6.17 MB per frame, line numbers 375 / 615 / 1990, period
  21.7 = 128 MiB in all three flights, 355 / 355 ms, quarters 7/6/18/24, prune
  window 23:38:43–23:44:57 after 23:34:07, btrfs `compress=zstd:1`, 16,292 of
  72,730, eval10/eval12 reproduction, 36 + 17 pruned, V13–V19 content.
- Not re-derivable here: free space at eval17 (never measured), the owner's
  4.2 GiB reading, the absence of training/observe jobs, the GC/CPU/gate
  eliminations, the journal check, and the fate of the two deleted flights.

### Flagged, not acted on

- The cross-generation line mixes courses (see above). Whether it still
  supports the "best across all generations" framing is the driver's call.
- `timeline_screen.py` has at least one further unguarded `self.frames[idx]`
  (line 811) beyond the one in the brief.

## 2026-09-18 [00:25] — The 7 pre-g6 `dag_*` episodes retired (51.64 GiB of frames deleted) — but they were **not** unobserved: 13,839 hybrid-stage observation and detection rows exist for them, written before compaction; eval flights are now refused by the course plan (90 → 84 rows), a 50 GiB free-space floor guards both recording start paths, and the eval set's 19 flights are pruned and detected (17,921 frames, current 35.8% / next 15.9%)

Follows [2026-09-17 14:15]. Written 00:25 at `HEAD` `ed41bde` with a dirty
tree (the round's code is uncommitted). Everything below was re-derived
between 00:05 and 00:25 from: the 7 `dag_*` and 19 `g6_*eval*` manifests,
`ticks.jsonl` and `policy_full.jsonl`; `data/observations/{hybrid,atlas}`
and `data/detections/{hybrid,atlas}`; `data/labels/hybrid/`;
`data/vision/index.jsonl`; the 7 atlas policy checkpoints' `meta`;
`data/course_plan_atlas.json` at `HEAD` and now; the working-tree diffs of
`plan.py`, `ui.py`, `gen5_common.py`, `audit_episodes.py`; and re-runs of
the full test suite, `audit_episodes.py` and `audit_truth_sources.py`.
**No `frames.bin` was opened** (file sizes only), and nothing here was run
under Tk.

### 1. Retirement of the 7 pre-g6 `dag_*` episodes (owner)

Owner: *"They weren't used at all, correct if not -- extract data, delete
frames, devlog retirement of it"*. What the "used at all" check actually
found, re-run here:

| check | result |
|---|---|
| in any atlas policy's `meta.train_episodes` / `holdout_episodes` | **0 of 7**, across all 7 checkpoints (n_train 36/72/72/72/36/18/18, n_holdout 2 each); no `dag_` substring anywhere in their `meta` |
| in `data/labels/hybrid/ring_bboxes.json` | **0 of 7**. That file is 1,387 records over 37 episodes |
| in `data/vision/` | **0 of 7**. That store is 1,364 frames over 34 episodes, lifted out before an earlier retirement |
| in `data/labels/hybrid/targets/` | **7 of 7**, `dag_*.json`, 30 frames each = 210 records. Unlabelled worklists: top-level `name`/`generated`/`criteria`/`frames`, and every frame record has exactly the keys `episode`, `frame_idx`, `why` — no box, no label |
| in `data/observations/atlas` / `data/detections/atlas` | **0 of 7** |
| **in `data/observations/hybrid` / `data/detections/hybrid`** | **7 of 7 — see below** |

So nothing had to be extracted into `data/vision/`, and the "never trained
on, no labels" part holds. **"Never observed" does not.**

**The frame deletion, as recorded on disk.** `frames.bin` gone from all 7;
`ticks.jsonl`, `policy.jsonl`, `policy_full.jsonl` and `manifest.json` kept;
each manifest carries `frames_deleted` {`at`, `original_n_frames`, `bytes`,
`why`}, stamped 2026-09-18T00:12:13–00:12:14.

| episode | frames deleted | bytes | ticks = policy | `policy_full` |
|---|---:|---:|---:|---:|
| `dag_archive_ambit` | 1,536 | 9,484,369,920 | 1,536 | 2,341 |
| `dag_emerald_gardens` | 870 | 5,372,006,400 | 870 | 1,464 |
| `dag_flowing_forest` | 1,508 | 9,311,477,760 | 1,508 | 2,234 |
| `dag_frostland_flyover` | 1,634 | 10,089,492,480 | 1,634 | 2,253 |
| `dag_iskaara_tour` | 1,440 | 8,891,596,800 | 1,440 | 2,399 |
| `dag_river_rapids` | 816 | 5,038,571,520 | 816 | 1,364 |
| `dag_vakthros` | 1,176 | 7,261,470,720 | 1,176 | 1,784 |
| **total** | **8,980** | **55,448,985,600** | **8,980** | **13,839** |

- 55,448,985,600 B = **51.64 GiB** (55.45 GB). Every row is
  `frames × 6,174,720 B` exactly, the same per-frame size as [14:15].
- All 7 carry `compacted_from` = themselves and `compacted_pad`; one
  (`dag_river_rapids`) also has `compacted_segments`. These are **compacted**
  episodes, so `policy.jsonl` is the rewritten file and `policy_full.jsonl`
  the original — the [2026-09-16 13:51] trap applies to them and not to the
  eval flights below, which are frame-pruned only.
- `read_episode(Path('data/episodes/dag_vakthros'))` now raises
  `FileNotFoundError: .../frames.bin`. Confirmed by running it.
- Their 7 plan rows remain in `data/course_plan_atlas.json` (6 `section:
  dagger`, 1 `takeover` for `dag_archive_ambit`), untouched by this round.

**The observations and detections that do exist.** All 7 have a full
hybrid-stage observation set (`grids.f32`, `grids.json`, `meta.json`,
`observations.jsonl`; 88 MB total) and a detections file under
`data/detections/hybrid/density_lb050_p098_pk050_cur020_nex040/`:

- **13,839 observation rows and 13,839 detection rows**, per episode
  2,341 / 1,464 / 2,234 / 2,253 / 2,399 / 1,364 / 1,784.
- Those counts equal each episode's **`policy_full.jsonl`** line count
  exactly, and exceed the surviving tick count (8,980 total). The perception
  pass therefore ran on the **pre-compaction** episode; the caches are 4,859
  rows wider than the ticks that survive, and were already stale before this
  round.
- The atlas stage has none of them, so nothing on the current generation's
  training path reads these files.
- `frames_deleted.why` in all 7 manifests says "Never trained on, never
  observed, and carried no labels". **The "never observed" clause disagrees
  with the two directories above.** Not edited — this entry records the
  measurement; the wording is the driver's call.

### 2. Eval flights out of the course plan (owner)

Owner: *"while eval flights are done they should not interfere in any way
with course plan. It's different responsibilities. Don't allow to insert into
course plan with '\*eval\*' in name"* and *"remove evals from atlas course
plan rows"*.

- `recorder/plan.py:297` `PLAN_EXCLUDED = ("eval",)`, with `plannable()`
  (substring, case-folded), `NotPlannable`, `refuse_unplannable()`, and
  `upsert_entry` calling the refusal before it touches the file.
- `actuation/ui.py:747` `_register_in_plan` returns early and logs
  "`… is an eval flight - not registered in the plan`".
- `data/course_plan_atlas.json`: **90 rows at `HEAD`, 84 now**. The 6 removed
  are exactly `g6_wildStalom_default_eval1..6`, all `section: eval`,
  `course: wild_preserve_stalom`. **0 rows now match `eval`.**
- `scripts/dev/audit_episodes.py` exempts a non-plannable name from the "no
  plan row" finding, adds the inverse finding ("eval flight registered in the
  plan - remove the row"), and drops `section == "eval"` from the run-number
  continuity check. Re-run: **exit 0, "no conflicts: every episode agrees with
  its plan row and its manifest"**.

### 3. Disk guard (owner: "guard refuse on low disk")

`src/mountnav/disk_guard.py`, new: `MIN_FREE_BYTES = 50 * 1024**3`,
`FLIGHT_BYTES = 25 * 1024**3`, `free_bytes()` walking up to the nearest
existing parent (the episode dir does not exist yet at the call), `check_free()`
returning `None` or the refusal string. Wired into **both** recording start
paths in `actuation/ui.py` (lines 984 and 1111), before the session thread,
logged as "REFUSING TO START - …".

This covers the case that cost eval17 and the two deleted flights — starting
a recording onto a nearly empty disk. **The live loop is unchanged**: the
synchronous `writer.write` in `live_chunked.py:615` still runs inline, so the
everyday 40–90 ms / 128 MiB hiccups of [14:15] are untouched.

### 4. The eval set pruned, observed and detected

Owner: *"compact them"*, *"run detections after compaction"*. Both flights
were **pruned** (`frames_pruned`, pad 30) — `ticks.jsonl` and `policy.jsonl`
untouched — not compacted in the `dag_*` sense:

| flight | kept | original | kept % | spans |
|---|---:|---:|---:|---:|
| `g6_uktulut_default_eval19` | 728 | 4,031 | 18.06 | 6 |
| `g6_wildStalom_default_eval18` | 901 | 4,955 | 18.18 | 8 |

- **All 19 g6 eval flights are now pruned at pad 30: 17,921 of 81,716 frames
  kept (21.93%)**, every one with `frames_index.json`, and
  **0 byte mismatches** — `frames.bin` size is `kept × 6,174,720` exactly on
  all 19.
- All 19 observed into `data/observations/atlas`: **17,921 frames**, one
  observation set (`yolo_2class.pt` md5 `2628146a…`, the same current/next
  DINO heads across all 19), written 00:14:41. **12.03 ms/frame**
  frames-weighted (per-episode range 11.49–13.50).
- Emitted into
  `data/detections/atlas/density_lb050_p098_pk050_cur020_nex040`, written
  00:18:38. Its `meta.episodes` now lists **93 episodes**, 19 of them eval;
  93 episode directories on disk, matching.

**Detection presence over the eval set**, re-derived by counting
`classes[].present` over all 19 `detections.jsonl`:

- **current 6,413 / 17,921 = 35.8%**
- **next 2,847 / 17,921 = 15.9%**

Per flight, current ranges 104/728 (`eval19`, 14.3%) to 725/1,393
(`eval15`, 52.0%).

**Join check.** Every detection row's `game_time` was looked up against the
same episode's `ticks.jsonl` `telem.game_time`: **17,921 of 17,921 matched
exactly one tick, 0 unmatched, 0 ambiguous, over 19 flights.** `seq == -1`
appears on **0** rows and was not used in the join.

To reach a flight with no plan row, `scripts/gen5/gen5_common.py::select_rows`
synthesises a `PlanRow` from `parse_run_hint(name)` — **only** for a name
explicitly passed in `--add-episodes` **and** failing `plannable()`, and only
if the name parses. Discovery by `--course`/`--section` still cannot reach an
eval flight, and a non-eval name absent from the plan is still refused. The
gen4 escape-hatch that let in 40.5% of a training set is not reopened.

### 5. Tests and audits, re-run here

- `tests/test_recording_guards.py` is new: 16 test functions, **23 tests
  collected** (parametrised) — the disk floor, the exact refusal text, both UI
  call sites, `plannable`/`upsert_entry`, "the real atlas plan has no eval
  rows", and the four selection cases.
- **Full suite: 1,331 passed, 3 skipped in 27.78 s, exit 0.**
- `scripts/dev/audit_episodes.py`: exit 0, no conflicts.
- `scripts/dev/audit_truth_sources.py`: **0 findings across 0 documents**,
  29 live documents, exit 0.
- `docs/SESSION_HANDOVER.md` updated in the same pass.

### 6. Owner rulings, quoted

- **`w50` gets no more flights**: *"W50 given very aggressive steering, bad
  passage, unstable, very snappy, don't have memory of train courses. We use
  it as experience moving forwards"*.
- **The live-control review-note suggestion is dropped as a task**: *"not a
  prioriry rn, everything fine there"*.
- **The label view** is *"currently bugged to hell on dag and compacted
  episodes"*; a fix is being designed, nothing implemented. The underlying
  defect is [14:15]'s unguarded `self.frames[idx]`, which now covers 36
  DAgger + 19 eval pruned episodes and, since today, 7 episodes with no
  `frames.bin` at all.

These three are quotes relayed through the brief. **They could not be
re-derived from any artifact** — no file on disk records them.

### Limits

- **Nothing here is a flight result.** No model was trained, flown or scored
  this round; no takeover%, RMSE or ring measure changed.
- **The retirement checks are absence checks against the stores that exist
  now.** They cannot show that the 7 episodes were never used by a
  since-deleted artifact or a pre-atlas policy; the atlas checkpoints are the
  only ones with episode lists that were read.
- **The pixels are gone and unrecoverable.** Anything those 8,980 frames
  could have answered — including re-observing them at a different detector
  stage — can no longer be asked. The 13,839 hybrid observation rows are what
  survives of them, and they are pre-compaction.
- **The disk guard was tested only against a monkeypatched `disk_usage`**, not
  against a real full disk, and not against a disk that fills *during* a
  recording — the failure mode it does not cover.
- **`12.03 ms/frame` is what the observer wrote into its own `meta.json`**;
  it is not an independent timing, and it excludes the emit pass.
- **35.8% / 15.9% detection presence is over pruned frames**, i.e. the pad-30
  neighbourhoods of takeover, not the whole flight. It is not comparable to a
  presence rate over a dense episode, and no such figure was computed here.
- No ground truth exists for these eval frames, so presence is the detector's
  own claim, not accuracy.

### Where the brief disagreed with the data

- **"no observations, no detections" for the `dag_*` episodes is wrong.** All
  7 have hybrid-stage observations and detections, **13,839 rows each side**,
  matching their `policy_full.jsonl` counts. The atlas stage has none, which
  is presumably what was checked. The manifests' `frames_deleted.why` repeats
  the claim as "never observed".
- **Observation speed `~11.6 ms/frame` → `12.03 ms/frame`** frames-weighted
  over the 19 `meta.json`. 11.49 is the fastest single episode; no episode is
  at 11.6 and the slowest is 13.50.
- **"Compaction" for eval18/19 → pruning.** On disk they carry
  `frames_pruned` (pad 30, ticks and policy rows untouched), not
  `compacted_from`/`compacted_pad` + `policy_full.jsonl`. The distinction is
  the one that decides whether the `takeover_pct` trap applies: it does not
  here, and it does on the `dag_*` episodes.
- **`51.6 GiB` → `51.64 GiB`** (55,448,985,600 B), from summing
  `frames_deleted.bytes`.
- **Target-file record keys**: `criteria` and `frames` are the file's
  top-level keys; each frame record has `episode`, `frame_idx`, `why`.
- Matched exactly: 0 of 7 in all 7 checkpoints; 1,387 ring_bbox records over
  37 episodes with no `dag_*`; 1,364 vision frames over 34 episodes; 30
  target frames each; `frames.bin` deleted from all 7 with `ticks`/`policy`/
  `manifest` kept; `FileNotFoundError` from `read_episode`; plan rows
  remaining at `dagger`/`takeover`; `PLAN_EXCLUDED`/`plannable`/
  `NotPlannable`/`refuse_unplannable` and their wiring; 90 → 84 rows with
  eval1–6 removed and 0 eval rows left; `MIN_FREE_BYTES` 50 GiB and
  `FLIGHT_BYTES` 25 GiB, both start paths; 728/4,031 = 18.1% and
  901/4,955 = 18.2%, pad 30, 0 byte mismatches; 17,921 frames; 6,413 (35.8%)
  and 2,847 (15.9%); 93 episodes; the join, 0 problems over 19 flights;
  `select_rows`' named-eval-only exception; 23 tests; 1,331 passed / 3
  skipped; `audit_truth_sources` 0 findings.

### Flagged, not acted on

- **The `frames_deleted.why` text says "never observed" and the disk says
  otherwise.** Whether to correct the 7 manifests, and what to do with the
  13,839 stale hybrid rows now that their frames are gone, is the driver's
  call. Not touched.
- **`audit_episodes.py`'s mode-coverage table still walks eval sections**:
  the run now prints `uktulut / vakthros / wildStalom  eval  default
  MISSING: reverse`. Eval flights are exempt from the plan-row and numbering
  checks but not from coverage, so the table asks for reverse-mode eval
  flights nobody plans to fly. Informational only; the audit still exits 0.
- **The 7 `dag_*` plan rows carry stale `n_frames`** — 2,341 / 1,464 / 2,234 /
  2,253 / 2,399 / 1,364 / 1,784, the pre-compaction counts, against manifest
  `n_frames` of 1,536 / 870 / 1,508 / 1,634 / 1,440 / 816 / 1,176. Pre-existing,
  not caused by this round, and not flagged by `audit_episodes.py`.
- **`disk_guard`'s refusal text says "GB" for values divided by 1024³**, i.e.
  it reports GiB labelled GB. Cosmetic; it makes the message read ~7% lower
  than a true GB figure.

## 2026-09-18 [01:03] — The label view never opened on 52 of the 55 pruned episodes: `TimelineScreen.__init__` rendered tick 0 and 52 of them store no frame there; opening on the first stored tick, a placeholder instead of a neighbour's pixels, and write guards on every create path — suite 1,354 passed / 3 skipped

Follows [2026-09-18 00:25]. Written 01:03 at `HEAD` `ed41bde` with a dirty
tree (this round's code is uncommitted, and so is the previous round's).
Everything below was re-derived between 00:55 and 01:03 from: the 103
`manifest.json` and 55 `frames_index.json` under `data/episodes/`; the
working-tree diffs of `timeline_screen.py`, `timeline_bar.py`,
`random_batch_screen.py`, `episodes.py`, `trim.py` and the three test files;
`scripts/prune_takeover_frames.py`; `data/course_plan_atlas.json`; the
directory listings of `data/observations/hybrid` and
`data/detections/hybrid`; and a full test-suite run. **No `frames.bin`
pixels were read** (existence and `frames_index.json` only), and nothing was
run under Tk beyond the headless suite.

Owner: the label view is *"currently bugged to hell on dag and compacted
episodes"*. A research pass produced the plan; it was implemented in one
round; the owner has since live-tested it — *"works good on compacted
episodes."* That live test is the owner's report, not a measurement here.

### 1. The shape of the problem, counted on disk

103 episode directories carry a manifest. Split by what is actually stored:

| | count |
|---|---:|
| **pruned** (`frames_index.json` present) | **55** |
| dense (`frames.bin`, no index) | **41** |
| no `frames.bin` at all (the 7 retired `dag_*` of [00:25]) | **7** |

Over the 55 pruned episodes:

- **61,296 stored frames against 228,990 ticks = 26.77%.** Per-episode kept
  fraction: **median 0.2821**, range 0.1088–0.4874.
- Stored frames sit in disjoint islands around the takeover spans:
  **median 16 islands**, range 4–28.
- **52 of the 55 have no frame at tick 0.**

That last row is the whole of the visible bug. `TimelineScreen.__init__` set
`self.idx = 0` and ended with a `_render`, so `self.frames[0]` raised
`FrameNotStored` **inside the constructor** — the screen did not open, on 52
of 55 pruned episodes. `SparseFrames` raising rather than serving a
neighbour is deliberate (`RECORDER_FREEZE` §2), and it is what made the
failure loud.

**The quieter half, which had not fired yet.** Every label in this screen is
keyed by **tick** and judged from **pixels**. Nothing was mis-bound only
because the frame lookup raised first; the obvious repair — "show the
nearest stored frame" — would have converted a crash into silent wrong
labels on ~73% of ticks. It was not taken: `_placeholder()` builds a flat
array at the episode's own `manifest["frame_shape"]`, and `_image_for()`
serves it whenever `has_frame()` is false. All 103 manifests carry
`frame_shape` and all 103 are `(1072, 1920, 3)`, so the hardcoded fallback
shape in `_placeholder()` is unreachable on today's data.

### 2. `n_frames` means two things, and three readers had the wrong one

`scripts/prune_takeover_frames.py:204` sets `man["n_frames"] = len(keep)`
and `:212` adds `man["n_ticks"] = len(ticks)`. **All 55 pruned manifests have
`n_frames != n_ticks`.** Downstream, three places read `n_frames` as ticks:

- `viewer/episodes.py` → `EpisodeInfo.n_frames`, which feeds the picker's
  `n_labeled/n_frames` coverage column (`picker.py:424`, `:465`) and the
  random-batch pool (`sampling.py:27`, `:307`). Now
  `int(manifest.get("n_ticks") or manifest["n_frames"])`, plus a new
  `EpisodeInfo.sparse`.
- `timeline_screen`'s "Edit plan" save wrote `self.manifest["n_frames"]`
  into `data/course_plan_atlas.json`, where the field has always meant
  ticks. Now `n_frames=self.n` (= `len(self.ticks)`) at both call sites.

**The correction makes the label pool bigger, not smaller**: across the 55
pruned episodes the candidate set goes from 61,296 to 228,990 ticks, of
which **167,694 (73.2%) have no stored frame**. That is why the random-batch
screen needed its own guards rather than just a corrected count.

Not fixed and pre-existing: the plan rows still hold stale counts for the 7
retired episodes — e.g. `dag_archive_ambit` has `n_frames: 2341` in the plan
against manifest `n_frames: 1536`. Same finding as [00:25]; untouched here.
The plan is 84 rows, unchanged by this round.

### 3. What was implemented, verified against the working tree

1. **Opening and rendering** (`timeline_screen.py`): `self._stored =
   stored_ticks(self.frames)`, `self.sparse =
   manifest.get("frames_pruned")`, `self.idx = self._stored[0]` when sparse.
   `_image_for()` / `_placeholder()` as above.
2. **Nothing launches work on a tick with no pixels**: early returns in
   `_request_detection`, `_chase_detection`, `_request_comparison` and
   `_request_rich`/`_launch_*`. The two comparison paths honour
   `getattr(pipeline, "needs_frame", True)`, so a feature-only pipeline
   still runs across a pruned episode. `_draw_pred` short-circuits with
   `canvas.set_pred(None)` — without it the stale-result fallback would have
   painted a ring measured on another tick over the placeholder, which is
   exactly the wrong-frame failure the placeholder exists to prevent.
3. **Write guards**: `_refuse_without_frame()` gates `_on_click`,
   `_on_key_none`, `_add_box`, `_on_key_mark_ring`. `_on_key_clear`
   (delete) is deliberately **ungated** — removing a wrong label must stay
   possible on any tick. Same shape in `random_batch_screen.py`
   (`_on_click`, `_save_box`, `_on_key_none`, `_request_assist`), and its
   `_render` shows "no frame stored for this tick (pruned episode) - press
   space to skip" instead of raising.
4. **Navigation**: one `_nav()` returns the tick subset — labeled frames in
   review mode, stored ticks on a pruned episode, `None` for dense — used by
   `step`, `_lead_target`, `_play_tick` and `_on_timeline_seek`. Arrows walk
   stored ticks; playback runs island to island and stops at the last stored
   tick; scrubbing snaps to the nearest stored tick; a new `step_raw` on
   `[` / `]` is the deliberate way onto a placeholder.
5. **`trim.py`** now refuses a pruned episode by name and says why
   (`frames_index.json`); it previously failed on the tick-count check with
   a misleading message.
6. **`timeline_bar.py`**: a third strip showing which ticks still have a
   frame, fed merged inclusive `(lo, hi)` ranges from `stored_ranges()`.
   Drawn only when ranges are passed, so a dense episode keeps its original
   two-strip layout and fractions. `_any_stored` is a `bisect_right` over
   ~16 ranges per output column because `_redraw_track` is already an
   O(width × frames) Python loop. The bar stays in **tick** space, not
   compressed to stored frames — the gaps are the measurement.

### 4. Tests

- `tests/test_labelview_sparse.py`, new: 20 test functions, **23 tests
  collected**.
- `tests/test_timeline_playback_lag.py`'s `_Stub` gained a real frame store
  (`SparseFrames` when `stored=` is passed, dense `ndarray` otherwise) and
  the sparse navigation state; `tests/test_viewer_course_routes.py`'s
  `SimpleNamespace` stand-in gained a dense frame store, because its key
  handlers now go through `_refuse_without_frame`.
- The three touched files collect **78 tests**.
- **Full suite: 1,354 passed, 3 skipped in 47.51 s, exit 0.** Run headless;
  `MOUNTNAV_TK_POPDOWN_TEST` was not set.

### 5. The orphaned hybrid caches of the 7 retired episodes, deleted (owner)

[00:25] flagged that the 7 retired `dag_*` episodes had hybrid-stage
observations and detections while their manifests said "never observed".
The owner ruled to delete the caches.

State now, re-derived: **0 `dag_*` entries in `data/observations/hybrid`
and 0 in each of the three `data/detections/hybrid/density_*` variants.**
The four unrelated `eval_dag_*` caches survive in all four places.
The 7 manifests' `frames_deleted.why` was rewritten and now states the
episodes were observed in the hybrid stage before compaction.

**Could not be re-derived**: the 100.2 MiB figure, and "7 episodes × 3
variants" — the bytes are gone, and [00:25] measured detections for these 7
in only one variant (`…cur020_nex040`), having counted rows there. What is
verifiable now is absence.

### Limits

- **No model, flight or metric changed this round.** No takeover%, RMSE or
  ring number in this entry.
- **"Works good on compacted episodes" is the owner's live report**, on an
  unrecorded number of episodes, with no artifact behind it. Nothing here
  re-derives it.
- **The repair was exercised only headlessly by me**, through the suite and
  through duck-typed stand-ins. I opened no Tk window.
- **The 7 frameless episodes are still unopenable in the label view**:
  `read_episode(Path('data/episodes/dag_vakthros'))` raises
  `FileNotFoundError: …/frames.bin`, before any of this code runs. This
  round fixes *pruned*, not *frameless*.
- **Nothing measured how many labels the placeholder path will actually
  block in use.** 73.2% of pruned-episode ticks have no frame, but which
  ticks an operator visits is not known.
- The island and kept-fraction statistics are over the 55 pruned episodes as
  a set; they mix the 36 DAgger and 19 eval flights, which were pruned at
  different times but the same pad 30.

### Where the brief disagreed with the data

- **"55 pruned vs 48 dense" → 55 pruned, 41 dense, 7 with no `frames.bin`.**
  The 48 folds in the 7 retired episodes, which have neither an index nor a
  frame file. The same 48 is written into a comment in `timeline_bar.py`
  ("the 48 episodes that have every frame"); left as found, flagged below.
- **"median kept fraction ~0.28" → 0.2821**, and the set total is 26.77%
  (61,296 / 228,990). **"median ~16 islands" → exactly 16.**
- Matched exactly: 52 of 55 with no frame at tick 0; `n_frames` rewritten to
  the kept count and `n_ticks` added by `prune_takeover_frames.py` (lines
  204 and 212), and `n_frames != n_ticks` on all 55; every code change in
  §3 as described, including the ungated `_on_key_clear` and the
  `needs_frame` check; 23 tests in the new file; 1,354 passed / 3 skipped.

### Flagged, not acted on

- **The 7 manifests' corrected `frames_deleted.why` now describes files that
  no longer exist**: it says the hybrid observations and detections "still
  hold rows … those caches are stale and orphaned", written before the same
  round deleted them. Present tense, now false. Not edited.
- **`random_batch_screen._request_assist`'s guard was inserted above the
  docstring**, so the string is now a bare expression and
  `RandomBatchScreen._request_assist.__doc__` is `None`. Confirmed by
  importing it. Behaviour unaffected.
- **`timeline_bar.py`'s "48 episodes that have every frame"** is the brief's
  count, not the disk's (41).

### Deliberately not done, at the owner's call

- **Whether the random-batch labeller should sample DAgger and eval
  flights** — a data-composition decision. Owner: *"not a priority"*. The
  pool change in §2 is a count correction only; it does not add or remove
  episodes.
- **Moving the frame write off the control loop.** Owner: *"keep as idea for
  later"*. The disk guard of [00:25] covers the disaster case only; the
  40–90 ms per-128 MiB hiccup of [2026-09-17 14:15] is still on every
  flight.

Both quotes are relayed through the brief and **could not be re-derived from
any artifact.**
