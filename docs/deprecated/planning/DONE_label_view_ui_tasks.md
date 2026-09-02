# label_view UI tasks — handoff notes

> **STATUS: COMPLETED 2026-08-23** (confirmed by the user; implemented in a
> parallel session — see `src/mountnav/viewer/comparison.py`, the
> `_comparisons` machinery in `timeline_screen.py`, and their tests).
> Kept for reference. Follow-up round: `DONE_label_view_detections_tasks.md` (same folder).

Written 2026-08-23 by a Claude session working on the policy stack, for a
fresh session to implement `scripts/label_view.py` UI changes. Read
`CLAUDE.md` and the tail of `docs/devlog.md` (2026-08-22/23 entries) first.
Run `.venv/bin/python -m pytest` before and after — 136/136 as of writing.

---

## Part 1 — Glossary of code added by the policy work (new since 2026-08-22)

The viewer predates all of this; these are the names the tasks below need.

### Package `src/mountnav/policy/`
| Name | What it is |
|---|---|
| `chunks.py :: extract_chunks, ChunkSample` | episode ticks -> (frame_idx, target chunk) samples; target = human actions at ticks t+1..t+H in **degrees** (counts x `DEG_PER_COUNT`) |
| `dataset.py :: preprocess_frame(image, input_hw)` | RGB uint8 -> normalized CHW float tensor (ImageNet stats); use for any policy forward |
| `model.py :: ChunkPolicy / VectorPolicy / HybridPolicy` | the three policy variants, `.kind` = `"frame"` / `"vector"` / `"hybrid"` |
| `model.py :: load_policy(path)` | loads ANY kind (dispatches on checkpoint `"kind"`; old checkpoints = frame). Returns eval()'d module with `.horizon`, `.meta` (provenance dict), and per-kind: `.input_hw` (frame/hybrid), `.input_dim` (vector/hybrid) |
| `features.py :: FeatureConfig` | which non-pixel inputs are on (topk, use_uv_rate, use_source, use_telemetry, history, yolo_conf). `FeatureConfig.from_dict(policy.meta["feature_config"])` reconstructs a checkpoint's exact config |
| `features.py :: build_base_matrix(ticks, cache_rows, cfg)` | (n_ticks, base_dim) feature matrix for a whole episode + continuous-column mask |
| `features.py :: stack_history(mat, frame_idx, history)` | one sample's flattened feature row |
| `features.py :: apply_normalization(mat, mean, std)` | mean/std come from `policy.meta["norm_mean"]/["norm_std"]` — MUST be applied, identically to training |
| `features.py :: fuse_detection(cache_row, yolo_conf)` | (uv, conf, source) or None — mirrors live FallbackDetector fusion |
| `training.py :: load_cache(episode_dir)` | reads `data/policy_cache/<ep>.jsonl` (see below); raises FileNotFoundError with instructions if missing |
| `live.py :: run_policy_control, DEFAULT_PLAN_TICK_S=0.021` | live loop (not viewer-relevant, but `plan_tick_s` is: one chunk step covers 0.021s) |

### Data on disk
- `data/models/policy_*.pt` — policy checkpoints: `policy_resnet18_h8_alldata.pt`
  (frame, rigged all-data — reference), `policy_resnet18_h8_optimal.pt` (frame,
  optimal runs), `policy_hybrid_h8_optimal.pt` (hybrid, may exist by the time
  you read this). Every checkpoint's `.meta` says what it was trained on.
- `data/policy_cache/<episode>.jsonl` — one line per frame:
  `{"frame_idx", "yolo": [[u,v,conf],...], "head": [u,v,conf]|null}` — cached
  detector outputs (all YOLO boxes above 0.10 + trained head every frame).
  Exists for run1-5. Regenerate/extend: `scripts/cache_detections.py <names>`.
- `data/episodes/<live-policy-session>/policy.jsonl` — sidecar written by live
  policy sessions: per tick `{"frame_idx", "t_capture", "latency_ms", "armed",
  "plan_tick_s", "chunk_deg": [[dyaw,dpitch]x horizon], "commanded_deg_s"}`.

### UNITS — the one thing that will silently produce wrong arrows
`Tick.action.dyaw/dpitch` means different things by episode type:
- **human recordings** (`action.source == "human"`, all `runN`): raw evdev
  counts accumulated in that tick. Degrees = counts x `DEG_PER_COUNT` (0.1253,
  import from `mountnav.actuation.uinput_actuator`).
- **live agent recordings** (`source == "cv_baseline"` or `"policy"`):
  commanded **deg/s** rates.
Policy outputs are **degrees per plan tick** (0.021 s). To compare on one
scale, convert everything to deg/s: human = counts x DEG_PER_COUNT / tick_dt
(tick_dt from consecutive `t_tick`), policy = chunk_step / plan_tick_s.

### Reference implementation for two-panel detector selection
`src/mountnav/actuation/ui.py` (LiveControlApp) already does main+fallback:
two `DetectorConfigPanel`s, second defaults to kind `"none"`; at build time
`if fallback_config["kind"] != "none": detector =
FallbackDetector(build_detector(config), build_detector(fallback_config))`.
Mirror exactly that.

---

## Part 2 — The tasks (user's words in quotes, then guidance)

### T1. "mirror logic on main/fallback model selection combos when viewing episode"
`TimelineScreen` (src/mountnav/viewer/timeline_screen.py) has ONE
`self.detector_panel = DetectorConfigPanel(detector_frame)` (line ~132) and
builds in `_apply_detector` (line ~227, background worker). Add a second
optional panel labeled "fallback" (default kind `none`), wrap with
`FallbackDetector` as in the reference above. Keep the existing
detection-cache epoch mechanism working: predictions are cached per
(rebuild epoch, frame_idx) — applying a new fallback selection must bump the
epoch exactly like changing the main panel does today.

### T2. "compare real movement vs predicted decisions, arrows over screen center, red=recorded green=predicted, multiple model setups simultaneously"
The existing single-arrow widget is `_draw_input_vector` (timeline_screen.py
~line 454) — small side canvas, arrow from `self._last_action`. The new
overlay goes on the MAIN frame canvas, anchored at screen center (the frame
canvas fit/scale/offset mapping lives in `src/mountnav/viewer/canvas.py`).

Concept: a list of configured **pipelines**, each producing a (dyaw, dpitch)
in deg/s for the current frame, each drawn as an arrow from screen center:
- **recorded** (always available): current tick's action, converted per the
  UNITS section. Color: red.
- **pursuit pipeline**: detector (main+fallback panel pair) ->
  `Perception` -> steer. Simplest correct-enough per-frame version: skip the
  stateful `Tracker`, build `NavTarget(uv=perception.target_uv, uv_rate=(0,0),
  range_proxy=..., confidence=..., age_ms=0)` and call
  `PurePursuit(k_p, k_lead).steer(target)` -> deg/s (None detection -> no
  arrow). Note in the UI that this is tracker-less (no extrapolation/lead
  from history) so nobody mistakes it for the exact live behavior.
- **policy pipeline**: `load_policy(path)`; if `.kind == "frame"`:
  `policy(preprocess_frame(image, policy.input_hw).unsqueeze(0))[0]` ->
  (horizon, 2) degrees/plan-tick; arrow = step 0 / `DEFAULT_PLAN_TICK_S`
  (optionally draw the whole chunk as a fading polyline — nice but not
  required). If kind is `vector`/`hybrid`: needs the detection cache — build
  features once per episode via `build_base_matrix(ticks, load_cache(ep),
  FeatureConfig.from_dict(policy.meta["feature_config"]))`, apply
  `apply_normalization` with meta's stats, `stack_history` at the current
  frame_idx; hybrid also takes the image. If the cache file is missing, show
  a status message telling the user to run `scripts/cache_detections.py
  <episode>` — do NOT run the GPU detectors inline per scrub frame.
- **multiple setups**: let the user add N pipelines (each = detector pair +
  decision maker choice pursuit/policy + weights path). Recorded stays red;
  predictions get distinct colors starting green (then e.g. cyan, yellow,
  magenta). Draw a small legend. Suggested minimal UI: an "add comparison"
  row that snapshots the current panel configs + a decision-maker dropdown,
  listed with a remove button each.
- Performance: run predictions on the existing background-worker +
  per-epoch-cache pattern (`_request_detection` / `_launch_detection` show
  the shape). Frame-policy forward is ~1ms GPU; detector ~5-15ms.

### T3. "text about frame id, seq should be moved from timeline space — it gets obstructed"
`self.pos_label` (timeline_screen.py ~line 165, packed in the `bottom` bar
next to the slider; text set in `_render`: `f"{idx+1}/{self.n} seq={tick.seq}"`).
Move it out of the bottom/slider row — e.g. to the top of the side panel near
`telem_label`, or a dedicated row above the slider. Keep the same content.

### T4. "all files page view should be sorted by name of episode"
`discover_episodes` (src/mountnav/viewer/episodes.py ~line 44) uses
`sorted(root.iterdir())` — plain lexicographic, so run10 sorts before run2.
Use a natural sort key (split name into text/number runs, e.g.
`re.split(r"(\d+)", name)` with ints for digit groups). This fixes ordering
everywhere `discover_episodes` is used (picker list included).

### T5+T6. "auto adjust window size based on contents" / "auto adjust element sizes to fit"
`src/mountnav/viewer/app.py` line ~36 hardcodes `self.root.geometry("1200x760")`.
Replace with content-driven sizing: after building a screen, call
`root.update_idletasks()` then size from `winfo_reqwidth/reqheight`, clamped
to `winfo_screenwidth/screenheight` minus a margin; allow user resize after.
For element scaling: the frame canvas already letterboxes via canvas.py's
fit logic — make sure it's packed `fill="both", expand=True` and that side
panels don't fix widths that overflow; check `RandomBatchScreen`
(random_batch_screen.py) and the picker too, since "auto fit" was asked
globally. Test with `root.update()` render (no screenshots possible on this
Wayland machine — see devlog 2026-08-21 note).

---

## Conventions reminders (from CLAUDE.md, enforced in review)
- `.venv/bin/python` for everything; tests must stay green (`pytest`).
- Screen coords normalized [-1,1] origin center; angles degrees; images RGB.
- Frozen dataclasses — never mutate a schema object.
- Viewer split: pure logic separated from Tk where practical (see existing
  `canvas.py` vs `timeline_screen.py`) — natural-sort key and pipeline
  prediction logic belong in importable, testable modules, not inline in Tk
  callbacks.
- Update `docs/devlog.md` with what was actually done + any real bugs found.
