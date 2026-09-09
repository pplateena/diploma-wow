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
| `train_policy.py` / `train_policy_v2.py` | chunked action policies |
| `label_stats.py` | consistency review of a stage's label set |
| `ring_map_stats.py` | report over `data/courses_routes/`, mode-aware |
| `extract_vision_store.py` / `verify_vision_store.py` | lift labelled frames out of episodes before retirement, and verify them byte-for-byte while both copies exist |
| `build_frame_cache.py` / `cache_detections.py` | the durable derivative tiers |
| `gen_fields.py` | regenerate `src/mountnav/fields.py` from `addon/MountNavTelemetry/fields.lua` |
| `dev/commit_context.py` | one-shot repository report for the commit agent |

Subdirectories:

- `hybrid/` — the two-class (`current`/`next`) perception pipeline:
  `train_dino_heads.py`, `prepare_yolo_dataset.py`, `train_yolo.py`,
  `sweep_condition.py`. All `--stage`-aware.
- `gen5/`, `perception/` — generation-specific tooling.
- `diagnostics/` — one-off hardware, capture and input calibration. Not part of
  routine development.
- `mvp/` — retired 2026-09-05 along with the episodes its numbers came from.
  Empty; the numbers survive in `docs/devlog.md`.

## Where artifacts live

```
data/episodes/                  recordings          gitignored
data/{labels,models,policy_cache}/<stage>/          gitignored
data/courses_routes/<course>/<mode>/<episode>.json  hand-marked ring maps
data/vision/                    labelled frames lifted out of episodes
data/stages.json                stage declarations; `active` names the current one
runs/                           Ultralytics training output   gitignored
```

## Environment

GNOME Wayland. Screen capture goes through the XDG desktop portal
(`mountnav.capture.portal_grab`), keyboard and mouse through raw `evdev`. The
usual cross-platform libraries (`mss` alone, X keylogger APIs) do not work here
— this is why, not a preference.
