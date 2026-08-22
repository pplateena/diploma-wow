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
