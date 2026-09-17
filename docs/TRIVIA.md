# Trivia — commands, scripts, and where things run

Reference, not instruction. Nothing here is a rule; it is the stuff that used
to sit in `CLAUDE.md` costing context every session for the sake of answers
that `--help` already gives. **Every script has a docstring and `--help`; read
those rather than this file when the flags matter.**

## The venv

Everything runs through `.venv/bin/python`, never a bare `python3`. GPU torch,
ultralytics and the exact dependency set are installed only there.

```bash
.venv/bin/pip install -e ".[dev]"          # after cloning or changing deps
.venv/bin/python -m pytest                 # full suite, ~90s, no GPU, no real inference
.venv/bin/python -m pytest tests/test_tracker.py
.venv/bin/python -m pytest tests/test_tracker.py::test_long_gap_progresses_lost_stalled_abort
```

## Scripts

| script | what it does |
|---|---|
| `record.py` / `record_ui.py` | record a human-flown episode from the live game |
| `label_view.py` | merged labeler + episode viewer + live detector preview (Tk). The primary tool for inspecting episodes and creating ground truth |
| `replay.py` | the online loop offline against a recorded episode; scores against the human's own recorded actions |
| `live_control.py` / `live_control_ui.py` | live steering against the real game — CLI and persistent-connection Tk UI |
| `gen5/train_policy_gen5.py` | **the current policy trainer**, despite the name: perception_v2 plus a composition guard that section-checks every episode on the final union. Produced `g5_bigdata`, `g5_gen3clean` and every g6 policy. Its defaults ARE the baseline architecture (`LIVE_BASELINE`, sliding gate) and its holdout defaults to the active stage's. **Its plan and detection roots still default to gen5**: pass `--course-plan data/course_plan_atlas.json --det-root data/detections/atlas --detections density_lb050_p098_pk050_cur020_nex040`. DAgger runs go in with `--sections clean-optimal --add-episodes <g6 dagger runs>`; weighting with `--mix clean-optimal:0.7,dagger:0.3 --mix-mode oversample` |
| `gen5/observe_gen5.py` → `gen5/emit_gen5.py` | detector observations (GPU) → detections (CPU). Pass `--plan data/course_plan_atlas.json`, `--out-root data/observations/atlas` (observe) and `--obs-root data/observations/atlas --out-root data/detections/atlas` (emit) — the stage-partitioned roots the labeller also reads |
| `train_policy.py` / `train_policy_v2.py` | older trainers: v1 MVP, and the perception_v2 trainer that produced `g3_pass_split`. Superseded |
| `label_stats.py` | consistency review of a stage's label set |
| `ring_map_stats.py` | report over `data/courses_routes/`, mode-aware |
| `extract_vision_store.py` / `verify_vision_store.py` | lift labelled frames out of episodes before retirement, and verify them byte-for-byte while both copies exist |
| `build_frame_cache.py` / `cache_detections.py` | the durable derivative tiers |
| `prune_takeover_frames.py` | keep only the frames around takeover spans (`--pad`, default 10; eval flights use 30), byte-verified, sidecars untouched; needs free space equal to the kept size |
| `score_eval.py` | live-flight metrics from ticks + policy rows (takeover%, commit, yaw reversals, losses, takeover disagreement) |
| `ring_eval.py` | per-ring metrics against a hand-marked route (`--route data/courses_routes/...`) |
| `takeover_map.py` | spatial clustering of takeover onsets |
| `gen_fields.py` | regenerate `src/mountnav/fields.py` from `addon/MountNavTelemetry/fields.lua` |
| `dev/commit_context.py` | one-shot repository report for the commit agent |
| `dev/audit_episodes.py` | every episode against its plan row and manifest, plus integrity; exits nonzero on conflict |
| `dev/audit_directions.py` | whether two recordings of a course run the same way round, from path order rather than the `mode` label |
| `dev/audit_truth_sources.py` | every live document's paths and phase markers against the tree |
| `dev/downscale_episode.py` | half-resolution archive copy, verified by re-deriving sampled frames |

Subdirectories:

- `hybrid/` — the two-class (`current`/`next`) perception pipeline:
  `train_dino_heads.py`, `prepare_yolo_dataset.py`, `train_yolo.py`,
  `sweep_condition.py`. All `--stage`-aware.
- `gen5/`, `perception/` — generation-specific tooling.
- `diagnostics/` — one-off hardware, capture and input calibration. Not part of
  routine development.
- `mvp/` — retired 2026-09-05 along with the episodes its numbers came from, and
  deleted; the numbers survive in `docs/devlog.md`.

## Where artifacts live

```
data/episodes/                  recordings          gitignored
data/{labels,models,policy_cache}/<stage>/          gitignored
data/courses_routes/<course>/<mode>/<episode>.json  hand-marked ring maps (tracked in git)
data/{observations,detections}/<stage>/            detector caches, stage-partitioned   gitignored
data/archive/                   960 px copies of unchosen duplicates    gitignored
data/vision/                    labelled frames lifted out of episodes
data/stages.json                stage declarations; `active` names the current one
runs/                           Ultralytics training output   gitignored
```

## Environment

GNOME Wayland. Screen capture goes through the XDG desktop portal
(`mountnav.capture.portal_grab`), keyboard and mouse through raw `evdev`. The
usual cross-platform libraries (`mss` alone, X keylogger APIs) do not work here
— this is why, not a preference.
