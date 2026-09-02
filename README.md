# MountNav

Vision-based navigation for a dynamic 3D world, evaluated on World of Warcraft
skyriding races. Screen pixels in, mouse and keyboard out: a detection stack
locates the next checkpoint ring, a behaviour-cloned **chunked action policy**
turns that into steering, and a rule-based controller manages the speed
abilities. Master's thesis project.

This file is a **map of the repo** — what is here, what is live, what is frozen.
It is deliberately not the record. Two files carry the substance:

- **`PROJECT.md`** — scope, architecture, the frozen schemas, the telemetry
  addon, the phase plan. Still authoritative for §3–§5; its §6 phase plan is
  partly overtaken by the policy work.
- **`docs/devlog.md`** — 11k lines, chronological, every experiment with real
  numbers and every bug with its cause. **Anything asking *why* is answered
  there and nowhere else.** Read the last few entries before trusting any
  threshold, model choice or dataset claim, including ones in this file.

## Running anything

Everything runs through the project venv (`.venv/bin/python`, never bare
`python3` — CUDA torch and the exact dependency set are only installed there),
from the repo root.

```bash
.venv/bin/pip install -e ".[dev]"     # after clone or a pyproject change
.venv/bin/python -m pytest -q         # ~40 s, no GPU, no game, synthetic data
```

## Entry points — what you actually run

| | |
|---|---|
| `scripts/record_ui.py` | Record human demonstrations (Tk, persistent grabber). The one to use; `record.py` is the same loop as a one-shot CLI. |
| `scripts/live_control_ui.py` | Fly against the live game — pick detector/policy, arm with F3. `live_control.py` is the same loop as a CLI. |
| `scripts/label_view.py` | The main offline tool: episode browser, scrubber, bbox labeler, live detector-config preview. |
| `scripts/replay.py` | Run the online loop offline against a recorded episode and score it against the human. |
| `scripts/score_eval.py` | Objective flight metrics (race time, yaw reversals) for a recorded eval flight. The human's `review.txt` is still the primary evidence. |
| `scripts/model_registry.py` | One derived table of every policy checkpoint — what it is, how it scored, how it flew. |
| `scripts/gen_fields.py` | Regenerate `src/mountnav/fields.py` after editing `addon/MountNavTelemetry/fields.lua`. Never hand-edit the generated file. |

## `src/mountnav/` — the library

| package | status | what it is |
|---|---|---|
| `schemas.py` | live | The contract. Frozen dataclasses (`Frame`, `Perception`, `NavTarget`, `Action`, `Tick`, `Telemetry`) that flow through every stage. Changing a field breaks the recorded-episode format. |
| `stages.py` | live | The only thing that knows the `data/<kind>/<stage>/` layout. No cross-stage fallback, deliberately. |
| `capture/` | live | Wayland/portal screen grab (`portal_grab.py`). `mss_grab.py` is X11-only and dead on this machine. |
| `telemetry/` | live | Decodes the addon's pixel strip back out of the captured frame. |
| `recorder/` | live | `writer.py` (episode format), `input_capture.py` (evdev), `plan.py` (the course plan), `session.py`/`ui.py`. |
| `perception_v2/` | **live** | The current detection stack: `observe` (GPU, keeps everything) → `select` (pure, decides) → `emit` (writes `detections.jsonl`). Raw stage-2 evidence is stored so thresholds stay re-derivable without a GPU. |
| `perception/` | mixed | The v1 detectors behind the `Detector` protocol — `dino_head`, `trained_head`, `yolo_head`, `fallback`, plus `baseline_cv` (HSV, deprioritised long ago). Still used by the offline viewer and `replay.py`; `perception_v2` is what the live path and the policies run on. |
| `policy/` | **live** | The thesis centrepiece. `chunks`/`dataset`/`model` (BC over action chunks), `features_v2.py` (a flat read of an already-decided detection — no processing), `training_gen5.py` (the guarded trainer), `live_chunked.py` (two-thread live execution). `features.py`/`training.py`/`live.py` are the v1 equivalents, kept for comparison. |
| `actuation/` | live | `uinput_actuator.py` (evdev injection — Wine/Proton, not SendInput), `live_session.py` (the one live loop), `speed_control.py`/`speed_session.py` (the rule-based speed controller), `ui.py` (the live-control UI). |
| `viewer/` | live | Everything behind `label_view.py`. `detector_config.build_detector` is the single place that turns a config dict into a detector — reused by the viewer, the live CLI and the live UI. |
| `loop/`, `replay/`, `tracking/`, `planning/` | live | The deterministic replay driver, episode reader + offline scoring, the `NavTarget` state machine, pure pursuit. |

## `scripts/` — organised by generation

| directory | status | |
|---|---|---|
| `gen5/` | **current** | The pipeline everything is trained with now: `observe_gen5` → `emit_gen5` → `train_policy_gen5`. The trainer has a composition guard no flag can bypass (see below). |
| `perception/` | current | perception_v2 driver + threshold derivation (`run`, `emit`, `score`, `derive`, `label_targets`). Stage-aware. |
| `hybrid/` | active | The two-class (`current`/`next`) detector training: `train_dino_heads`, `train_yolo`, `prepare_yolo_dataset`, `train_condition`. |
| `mvp/` | **frozen — do not modify** | The single-class pipeline that produced every devlog number up to 2026-08-23. Archived alongside `data/{labels,models}/mvp/`. Add features under `hybrid/`, never here. |
| `diagnostics/` | on demand | One-off capture/input/telemetry calibration. Not routine. |

Loose scripts in `scripts/` are utilities around those: `compact_takeover.py`
(shrink a recording to the frames that are still data — `--mode labels-only`
freed 257 GiB on 2026-08-27), `build_frame_cache.py`, `sync_plan.py`,
`label_stats.py`, `takeover_map.py`, `export_video.py`, sweeps.
**Superseded but kept:** `train_policy.py`/`train_policy_v2.py` (pre-gen5, no
composition guard), `cache_detections.py` (v1 mixed-stage cache),
`label_frames.py` and `view_episode.py` (both merged into `label_view.py`).

## `data/` — almost none of it is in git

Only three files here are tracked, and all three are hand-maintained
configuration rather than output:

- **`data/course_plan_gen5.json`** — the **live** plan. Read by the recorder
  (`recorder.plan.DEFAULT_PLAN_PATH`) and by the gen5 trainer. 78 rows: the
  2026-08-27 audit dropped 20 contaminated ones.
- **`data/course_plan.json`** — the **historical archive**. Still read by the
  viewer's episode registry; read by nothing that trains.
- **`data/stages.json`** — which stages exist, their holdouts, which one is
  active.

Everything else is gitignored and regenerable: `episodes/` (~890 GiB of
recordings), `labels/`, `models/`, `yolo/`, `observations*/`, `detections*/`,
`frame_cache/` (18 GiB), `policy_cache/`. A fresh clone has no data — the
scripts recreate the derived trees from episodes, and episodes come only from
flying.

**Stages partition artifacts.** `data/{labels,models,policy_cache}/<stage>/`
holds one generation: its labels, the detectors and policies trained from them,
and the outputs those detectors cached. `mvp` is archived, `hybrid` is active.
Note that **gen5 is a dataset generation, not a stage** — its policies
(`g5_*.pt`) live in the hybrid stage tree.

## `docs/`

`devlog.md` is the record; `PROJECT.md` (repo root) is the source of truth for
scope, architecture and current phase. `METRICS.md` is the consolidated metric
record and carries live constraints — read it before trusting any takeover
number. `FLIGHT_CARD_FORMAT.md` fixes the format for a flight card — a table of
flights plus predictions written *before* flying, never edited afterwards; the
cards themselves are `G5_FLIGHT_CARD.md`, `G4_TEST_CARD.md`, `WILD_FLIGHT_CARD.md`,
`RACE_CARD.md`, `RERUN_CARD.md`. `PERCEPTION_V2.md`, `LABELING.md`,
`EVAL_PROTOCOL.md`, `DAGGER_PROTOCOL.md`, `LIVE_CONTROL_UI.md` and the
`*_CHEATSHEET.md` files are working references. `VAKTHROS_FAILURE_MAP.md` holds
the failure-cluster finding.

`defense/` holds material produced for a defense presentation, frozen after the
event. `deprecated/` holds documents that stopped being true or stopped being
used — planning scaffolding, one-off session audits, the pre-gen3 per-round
`results/` write-ups, and generated inventory. Its README is a lifecycle index,
not a summary; nothing in there is current.

## Where things stand — 2026-08-27

- **The dataset was rebuilt.** An audit found 40.5% of the previous policy
  training set was data the project's own rules exclude — it entered through
  `--add-episodes`/`--holdout`, which bypassed the section filter — and that
  the section labels were inverted (the pool named `optimal` was the worst
  flying in the set). 19 old runs were retired from training; `run1`–`run20`
  survive only as labelled stills.
- **gen5 replaced it**: nine fresh runs, three courses, speed rule active, a
  contiguous-segment holdout that does not leak, and a trainer whose
  composition check runs last over the union of every door.
- **Three gen5 policies are trained and unflown** (`g5_pass`, `g5_a005`,
  `g5_a010t10`). Predictions are registered in `docs/G5_FLIGHT_CARD.md`.
- **The offline metric cannot rank them.** All three land within 0.26% on
  holdout RMSE, and the one time this ordering was acted on it ranked backwards
  live. Rounds are settled by flying.
- **Known open**: vakthros detection is below baseline (60.8% current); no
  `review.txt` exists for the nine gen5 recordings; and flight outcome is not
  recorded structurally anywhere (`ring_index` is a placeholder the addon
  writes as 0, and the review template's structured fields are vestigial —
  only the free-text note is written and used).
- **Not** an open issue: `seq = -1` is a deliberate, documented sentinel for a
  failed telemetry decode (PROJECT.md §4), not corruption. Recordings
  containing it are sound. It is never a join key — several ticks share the
  value — so joins must exclude it rather than guess.
