# Chapter 3 — notes: every number, its source, its status

Compiled 2026-10-06 against `docs-infra` @ `1b03f81` (code = `main` @
`bde0ee5`; the development tree `~/Projects/git-cloned/diploma-wow` is also at
`bde0ee5` and has **no uncommitted code**, only uncommitted `docs/` —
`FLIGHT_CARDS.md`, `devlog.md`, `ACTIVE_STAGE.md`, `SESSION_HANDOVER.md`,
`flight_reviews.md`). Draft: `03_розділ_3.md`.

**Status vocabulary.** *verified* = checked by me in this pass against code,
checkpoint `meta`, or an artifact under `data/` (never `data/episodes/*`).
*practice-verified* = a number from the owner-approved `practice/04_звіт_v2.md`
that the brief said to keep as verified; I did not re-derive it (it needs
`data/episodes/*`). It is unmarked in the text on the brief's instruction —
**the owner should confirm that is acceptable**, or these become `[?]`.
*`[?]`* = from a development document only, not re-checked; marked in the text.

What I ran: `.venv/bin/python` to read the 14 checkpoints' `meta` and
`state_dict`; a 300-iteration forward-pass timing of `g6_clean_dag_w30` on
random input (GPU idle, game not running); a read of
`data/detections/atlas/density_lb050_p098_pk050_cur020_nex040/*/detections.jsonl`
(detector output cache, not episodes); `find`/`wc` over `src/`, `scripts/`,
`tests/`, `addon/`; `nvidia-smi`, `lscpu`, `free`; `.dist-info` listing.
Not run: the test suite, `score_eval.py`, `ring_eval.py`, the build script,
anything under Tk. Nothing under `data/episodes/` was opened.

**Second pass, 2026-10-07 — see "Verification pass 2026-10-07" at the end.**
With the owner's permission of 2026-10-07 the episode sidecars
(`manifest.json`, `ticks.jsonl`, `policy.jsonl`) of the g6 sessions were read
(never `frames.bin`). Every `[?]` and every practice-verified number the brief
listed was re-derived; where a row in the tables below says `[?]` or
practice-verified and the pass section lists it, **the pass section is the
current status**.

---

## 3.1 Засоби реалізації

| claim | source | status |
|---|---|---|
| Python 3.14.7 | `.venv/bin/python --version` | verified |
| torch 2.13.0, CUDA 13.0 build | `.venv/.../torch-2.13.0.dist-info`; `torch.version.cuda` = 13.0 | verified |
| torchvision 0.28.0, transformers 5.14.1, ultralytics 8.4.126, opencv-python-headless 5.0.0.93, evdev 1.9.3, mss 10.2.0, Pillow 12.3.0 | `.venv/lib/python3.14/site-packages/*.dist-info` | verified |
| NumPy 2.3.5, PyGObject 3.54.5 from system site-packages | `import numpy, gi` → `/usr/lib64/python3.14/...` | verified |
| venv uses `--system-site-packages` for PyGObject | `src/mountnav/capture/portal_grab.py:9-13` (docstring) | verified (code) |
| library roles (OpenCV resize to 144×256, colour conversion) | `policy/dataset.py:30-35` (`cv2.resize`, INTER_AREA), `viewer/rim_color.py:28`; transformers in `perception/dino_head.py`, `trained_head.py`; mss in `capture/mss_grab.py` | verified |
| ResNet-18 with ImageNet weights | `policy/model.py:147` `ResNet18_Weights.IMAGENET1K_V1` | verified |
| RTX 3070, 8192 MiB | `nvidia-smi` (driver now 580.178.04) | verified (today's machine) |
| Ryzen 5 8400F, 12 threads; 30 GiB RAM; Fedora 43; kernel 7.2.7 | `lscpu`, `free -g`, `/etc/fedora-release` | verified (today's machine; assumed same machine as flights — see open questions) |
| Wine/Proton | `actuation/uinput_actuator.py:5` docstring | verified (code docstring) |
| policy forward 1.24 ms GPU (p90 1.29, p99 1.42), 9.09 ms CPU | my benchmark, 2026-10-06, batch 1, random input, 30 warm-up + 300 timed | verified (measured) |
| frame 1072×1920×3 = 6,174,720 B | `fields.BLOCK_PX = 8` (`fields.py:33`), crop `image[F.BLOCK_PX:]` in `live_chunked.py`; arithmetic | verified |
| ~270 MB/s at 43.7 Hz | arithmetic 6.17 MB × 43.7 | verified (arithmetic; `disk_guard.py` docstring says ~260 MB/s at ~43 Hz) |
| 20–35 GB per race | `disk_guard.py:4-5` docstring | verified that the code says it; it is an estimate in a docstring |
| 50 GiB floor | `disk_guard.py:28` `MIN_FREE_BYTES = 50 * 1024 ** 3` | verified |
| code scale 110 / 28,352; 52 / 12,528; 77 / 20,314 (76 `test_*.py` + `conftest.py`); Lua 3 files / 453 + `.toc`; total 243 / 61,647 | `find … -name '*.py' | wc`, re-counted 2026-10-06 | verified. Identical to the 2026-09-20 count because the code has not changed since `bde0ee5`. PRACTICE_SOURCE §3.1 said "242 files" (76 test modules, Lua "4 files" incl. `.toc`); I count `conftest.py`, giving 243 |
| per-package lines (Table 3.3) | same count, per directory | verified |
| 0.72 test lines per source line | 20,314 / 28,352 | verified (arithmetic) |
| suite 1,376 passed / 3 skipped / 26.41 s on 2026-09-20 | `practice/04_звіт_v2.md` §3.4 | practice-verified (executed then; not re-run — brief forbids running tests). TRIVIA says the suite takes "~90 s"; not reconciled |

## 3.2 Архітектура

| claim | source | status |
|---|---|---|
| 12 subpackages | `ls src/mountnav/*/` | verified |
| frozen dataclasses for data | `schemas.py` (6 × `@dataclass(frozen=True)`), `perception_v2/types.py` | verified |
| interfaces `Grabber`, `Detector`, `Actuator` + implementations | `capture/base.py:17`, `perception/base.py:12`, `actuation/base.py:13`; `PortalGrabber`, `MssGrabber`, `YoloRingDetector`, `DinoRingDetector`, `FallbackDetector`, `PerceiverDetector`, `UInputActuator`, `NullActuator` | verified |
| "developed and evaluated with no input sent through Phase 5, one calibration exception" | `PROJECT.md:149-155` (D5), `:163` (D8) | `[?]` (document) |
| three main threads; one thread per input device in `LiveInputMonitor` | `portal_grab.py:71`, `live_chunked.py:375` (`infer_thread`), `live_input.py:116` | verified |
| appsink `max-buffers=1 drop=true sync=false` | `portal_grab.py:156` | verified |
| control loop steps (decode, publish, adopt plan, advance, actuate, speed rule, record) | `live_chunked.py` `run_chunked_policy_control`, ~l. 380–620 | verified |
| same `FeatureBuilder` class as training | `policy/live_v2.py` module docstring | verified (code) |
| starts disarmed; F3 arms | `live_chunked.py:401` `monitor.disarm()`; `live_input.py:74` `KEY_F3` | verified |
| LMB = takeover, injection suspended, prediction continues, both recorded | `live_chunked.py` (takeover block, `predicted_dyaw` kept, `dyaw = 0` on takeover) | verified |
| in-race gate: 5 consecutive decoded False; failed decode is not False | `in_race.py:30`, module docstring | verified |
| exhausted plan → zero | `live_chunked.py:23-25` docstring, `ChunkExecutor` | verified |
| 3 s capture-stall warning | `live_chunked.py:60` `_STALL_WARN_S = 3.0` | verified |
| speed rule only when armed and not takeover; reset on arm | `live_chunked.py` (`if speed_controller is not None and armed and not takeover`, `speed_controller.reset()`) | verified |
| Tracker states and 300 / 2000 / 10000 ms | `tracking/tracker.py:40-44` | verified |
| Tracker used by pursuit path and replay, not by the chunked policy | `Tracker(` occurs in `actuation/ui.py:1048` (pursuit path), `scripts/live_control.py:205`, `replay/scoring.py:167`, `scripts/replay.py:146`; absent from `live_chunked.py` | verified |
| recorder: raw frames, ticks, manifest, `FIELDS_SHA` | `recorder/writer.py`; `fields.py:54` | verified |
| replay harness deterministic, `perception_delay_ticks` | `loop/replay_driver.py` docstring and `run_replay` | verified |
| observe once on GPU, select re-run on CPU | `TRIVIA.md` scripts table; `perception_v2` docstrings | verified to the extent the code docstrings say so |
| trainer = `scripts/gen5/train_policy_gen5.py`; composition guard; `--allow-holdout-course` recorded | script docstring; `--allow-holdout-course` arg l. 289; `allow_holdout_course` in `g6_w30_stalomtko` meta | verified |
| Adam, Smooth L1 | `train_policy_gen5.py:612, 615`; meta `loss: smooth_l1` | verified |
| meta carries provenance and holdout metrics | checkpoint `meta` keys | verified |
| 11,329,552 params; 11,176,512 frozen; 153,040 trainable; 126 tensors; 45.4 MB | `state_dict` of `g6_clean_dag_w30.pt`; file size | verified |
| class list for the diagram | `grep '^class '` over the modules named | verified (names) |
| certificate № 150811, 10.09.2026 | `practice/review/REVIEW_2026-09-24.md:42`; `04_звіт_v2.md:106` | not checkable from code; a registration fact from the supervisor's document. Додаток Б should carry the scan |

## 3.3 Часові характеристики

| claim | source | status |
|---|---|---|
| 43.7 Hz over all 103 g6 sessions (404,095 ticks, 2 h 34 min) | `04_звіт_v2.md:211`; PRACTICE_SOURCE §5.0 (manifests + ticks scanned 2026-09-27 with the owner's permission) | practice-verified; internal arithmetic checked: 404,095 / 9,240 s = 43.73 |
| clean-optimal per-episode 40.4–49.8 Hz, median 43.5 Hz (38 sessions) | detections cache: rows per `game_time` span; rows = 124,313 = tick count, so dense | verified (new) |
| eval flights 40.9–44.6 Hz except eval17 | `docs/devlog.md:14949-14951` (2026-09-16 [23:58]) | `[?]` |
| median tick gap 22.4–24.5 ms | `docs/devlog.md:14953-14954` | `[?]` |
| inference-step median 27.9 / 28.4 / 28.0 ms (eval18 / eval17 / eval10) | `docs/devlog.md` 2026-09-17 [14:15], "Inference is not the difference" (~l. 15130) | `[?]` |
| `DEFAULT_PLAN_TICK_S = 0.021` | `policy/live.py:61` | verified |
| ensemble decay 0.3, max 8 plans | `live_chunked.py:155-156` defaults; `actuation/ui.py:341` default "0.3" | verified (defaults; the value actually flown is in each episode manifest, not checked) |
| ACT temporal ensembling | `zhao2023`, title-level contribution per README | citation only |
| capture ceiling ~48–53 fps, game 110+ fps, compositor-bound | `docs/devlog.md:143-166` and `:1223` (Phase 1) | `[?]`. Original text said "~48"; changed to "48–53" because the clean-optimal cache shows one session at 49.8 Hz |
| `seq` advances median 3 per tick | `docs/devlog.md:14961-14962` | `[?]` |
| plan every ~1.2 ticks | 28 ms / 24 ms | arithmetic on `[?]` inputs |
| single-step 32.5 Hz vs chunked 45.6 Hz (ev4, 2026-08-26) | `docs/devlog.md:8521-8522`; string in `actuation/flight_config.py:188-189` | `[?]` (the code only quotes it) |
| frame write inline at `live_chunked.py:615-617` (+ sidecar write + flush) | code | verified |
| everyday 40–90 ms hiccups at period 21.7 frames | devlog 2026-09-17 [14:15] table and periodicity section | `[?]` |
| 128 MiB / 6,174,720 B = 21.74 | arithmetic | verified |
| eval17: 35.5 Hz, median gap 23.6 ms, 55 stalls 236–488 ms, 21.9 s, no other g6 flight > 1 | `docs/FLIGHT_CARDS.md:190, 194-199`; devlog l. 14947-14963 | `[?]` |
| stalls 355 ms first/last ten; 7/6/18/24 per quarter | devlog 2026-09-17 [14:15] | `[?]` |
| btrfs 93 % used next day, free space at eval17 never measured | same entry, "Filesystem and timing" | `[?]` |
| cause = synchronous write on nearly full disk (inferred, not instrumented) | same entry; `disk_guard.py:7-12` docstring states it as the reason | `[?]` for the inference; the guard's existence verified |
| eval17 takeover 4.84 % row-share vs 6.14 % time-weighted | devlog l. 14963-14965 | `[?]` |
| background writer not implemented | code: write still inline at l. 615 | verified |

## 3.4 Методика

| claim | source | status |
|---|---|---|
| holdout = 2 episodes, 2,529 chunks | `data/stages.json` atlas `holdout`; `meta.n_holdout_chunks` = 2529 in all 14 | verified |
| no DAgger episode on the holdout course | `meta.train_episodes` courses; `course_plan_atlas.json` | verified via `course_overlap_train_holdout: []` in 13 of 14; `stalomtko` = `['wild_preserve_stalom']` |
| centroid 138 yd, next-nearest 925 yd | `data/stages.json` atlas `description` | verified (artifact) |
| min distance 0.4 yd, 84.2 % within 200 yd | `04_звіт_v2.md:176-177` (from episode telemetry) | practice-verified |
| detectors trained on 64 labelled Stalom frames | `docs/FLIGHT_CARDS.md:33-34` | `[?]` (checkable against `data/labels/` without episodes — not done) |
| offline metrics and reference predictors | checkpoint `meta.holdout_metrics` keys `policy`, `zero`, `repeat_prev`, `train_mean` | verified |
| 22 holdout eval flights, all default mode | eval1–10, 17, 18, 20–29 from `FLIGHT_CARDS.md` (committed + dev working copy); dev devlog 2026-09-18 [11:58] §4 "no reverse-mode eval exists" | count verified from the cards; "all default" `[?]`-grade (names all `_default_`) |
| rescue protocol | `docs/EVAL_PROTOCOL.md:39-55` | verified (document is the protocol itself) |
| score_eval / ring_eval methods, DP alignment, 2D closest approach, `ring_index` 0 | `scripts/score_eval.py` and `scripts/ring_eval.py` docstrings; `fields.py:29`; `EVAL_PROTOCOL.md` | verified (code) |
| 25 rings on the route | `data/courses_routes/.../g6_wildStalom_default_opt1.json` `rings` length | verified |
| flight-card rules | `docs/FLIGHT_CARD_FORMAT.md`, `FLIGHT_CARDS.md:3-4` | verified (documents are the rules) |
| **Table 3.5 tally** | counted by me from `docs/FLIGHT_CARDS.md` (this checkout, ll. 8–239) and the dev tree's uncommitted copy (its ll. 267–423) | verified against the documents, with the counting rule stated in the text. The two 18.09 rows carry `[?]` only because they are not committed |
| 62.1 % (18/29), 56.8 % (25/44) | arithmetic | verified |
| late-rescue regime eval7–10; race 73.5–89.1 → 99.5–142.2 s | `FLIGHT_CARDS.md:22-23, 108-111, 130-133` | `[?]` |
| 3.8× (48.0 / 43.5 → 12.8 %), 112 runs, pre-g6 | `docs/METRICS.md:118-133` | `[?]` (generation label added: pre-g6, around 2026-08-24) |
| same-session control rule (~2 s behind / wall) | `FLIGHT_CARDS.md:247-250` | verified (card text) |
| `w30` 19 onsets evening vs 27 morning; 7.0/7.1 % → 11.6/9.4 % | `FLIGHT_CARDS.md:124` (19); dev-tree `FLIGHT_CARDS.md` lever results (15/12 = 27) and dev devlog 2026-09-18 [11:25] §3 | 19 practice-verified (`04_звіт_v2.md:396`); 27 and the morning shares `[?]` |
| current-ring presence per detection 49.5–52.0 % evening vs 36.3–39.5 % morning (`w30`) | dev devlog 2026-09-18 [11:25] §4 table | `[?]` |
| Table 3.6 rows | `FLIGHT_CARDS.md` (committed) + dev-tree copy | `[?]` (title-level marker) |

## 3.5 Візуальні ознаки й телеметрія

| claim | source | status |
|---|---|---|
| 92.6 / 83.3 / 79.2 / 75.5 %, human 86.9 % | `docs/devlog.md:5997-6001` (2026-08-24 entry, l. 5856) | **not re-derivable**: the checkpoints were deleted 2026-09-05 (`docs/deprecated/models/RETIRED_POLICIES.md:3-4`, "cannot be reloaded") and holdout `run22` was deleted in the same retirement (`data/stages.json` hybrid stage description). Kept unmarked per the brief (practice-verified); the text says "as recorded at the time" |
| **generation = v1, not gen2** | `RETIRED_POLICIES.md:119-121, 148` list `policy_hybrid_perclass`, `_frozen`, `_uvrate`, `policy_vector_perclass` with generation `v1`; `PROJECT.md:950-956` defines gen2 as `g2_*` (from 2026-08-26) | verified against development records — **contradicts the practice documents** (see contradictions) |
| measure = share of frames where predicted yaw is toward the ring, human-gated, n = 624 | `docs/devlog.md:5963-5966` | `[?]` |
| mean yaw +0.342 / −0.022 / −0.026 | `docs/devlog.md:5940-5942`, `5977` | `[?]` |
| models differ in epochs, freezing, `uv_rate` | devlog 2026-08-24 H1/H2 sections (l. 5880-5905) and the table labels | verified against the devlog wording (it is the description of the models) |
| 150 classified onsets, 44.7 % target visible | `04_звіт_v2.md:363-366, 435-437` | practice-verified |
| retraction; correlations 0.332 / 0.300 / 0.257 | `docs/devlog.md:6352-6354`, `6359-6365` (entry 2026-08-24 (night), l. 6307); models `policy_vector_v2`, `policy_hybrid_gated` are v1 per `RETIRED_POLICIES.md:112, 156` | `[?]` |
| n = 272, SE ≈ 0.055; difference ≈ 1.4 SE | `docs/devlog.md:6378`; arithmetic 0.075 / 0.055 | `[?]` (the SE is the devlog's; "of one correlation" stated because the paired-difference SE was not computed) |
| no g6 model without image branch or without gate; all sliding, α 0.1, τ 0.3, gate cols 14/15 = `@cur.recency:0.30`, `@nxt.recency:0.30` | `meta` of all 14 checkpoints (`gate`, `gate_alpha`, `gate_tau`, `gate_cols`, `gate_col_names`) | verified |
| `g6_clean_retrain` reproduces `g6_baseline` | `meta.holdout_metrics` identical to every digit; devlog l. 13634 says 126/126 tensors max diff 0 | verified to the extent of identical metrics; bitwise claim `[?]`-grade but not used as a number |
| all g6 models seed 0 | `meta.seed` = 0 in all 14 | verified |
| new series design (Table 3.8) | the brief; `train_policy_gen5.py` args (`--gate`, `--gate-alpha`, `--seed`); `training_v2.GATES` has `"none"` | design only, no numbers. **Note:** `train_policy_gen5.py:601` always builds `HybridPolicy`, so "no image branch" needs a code path on the development side (a `VectorPolicy` path or an image-off flag); α = 1 is `--gate none` or `--gate-alpha 1.0`; α = 0 is `--gate-alpha 0` |
| 12–15 flights planned | the brief | stated as a plan |

## 3.6 Частка виправлень

| claim | source | status |
|---|---|---|
| 58,534 clean chunks / 36 episodes; 6,315 DAgger chunks / 36 episodes | `meta.train_composition`, `mix_delivered` | verified |
| natural share 9.74 % | 6,315 / 64,849 | verified |
| delivered 25,086 / 39,023 / 58,534; repeats 3.97 / 6.18 / 9.27 | `meta.mix_delivered`; arithmetic | verified |
| same epochs, seed, holdout | `meta` | verified |
| Table 3.10 every cell | `meta.holdout_metrics.policy` / `.repeat_prev` / `.zero` | verified (rounded to 4 d.p., amp to 3) |
| `g6_clean_dag_w30` 5.5 % worse than baseline | (0.7659 − 0.7258) / 0.7258 | verified |
| `w30` is the owner's reference | `docs/ACTIVE_STAGE.md` ("current reference (owner, 2026-09-17)") | verified (document is the decision) |
| ring measures 24/23/19/17; 4.6/6.7/8.1/9.2 s; 1.13/1.42/1.98/1.61×; 3.3 and 6.0 yd | `04_звіт_v2.md:392-406`; `FLIGHT_CARDS.md:120-124, 204-208` | practice-verified |
| held distance 4.0 yd (`clean_dag`), 4.9 yd (`w50`) | `FLIGHT_CARDS.md:123, 208` | `[?]` (not in the practice report) |
| `w40` not flown | `FLIGHT_CARDS.md:261-266` | verified |
| `hist4` 0.7282; flown 12.4/12.7 % vs control 11.6/9.4 % | meta (verified); shares from dev-tree card | rmse verified; shares `[?]` |
| `stalomtko` 0.7945 vs 0.7659; eval28 4.8 % lowest | meta (verified); dev devlog 2026-09-18 [11:58] §4 (4.779 % vs eval17 4.841 %) | rmse verified; 4.8 % `[?]` |

## 3.7 Проходження маршруту

| claim | source | status |
|---|---|---|
| DP assigns all 25 rings on all 22 flights | `FLIGHT_CARDS.md:116, 201-202`; dev devlog [11:25] §3, [11:58] §5 | `[?]` |
| largest closest approach 23.3 yd (eval17) on eval1–18 | `FLIGHT_CARDS.md:201-202` | `[?]` |
| `balanced` ring 24 at 45.5 / 29.0 yd; others ≤ 15.6 yd | dev devlog [11:58] §5 | `[?]` |
| 263 onsets, 22 flights, 10 models, 8 clusters, 261 covered, min 6/10, four 10-model clusters = 198 | `04_звіт_v2.md:410-417`; computed by `practice/deck_assets/stalom_map.py` (reads `data/episodes`), commit `223a528` | practice-verified |
| cluster sizes 78, 60, 37, 23 (10 models); 27, 16 (8); 11 (7); 9 (6) | read off `practice/deck_assets/stalom_map.png` labels; sum = 261, the four 10-model ones = 198 — consistent | verified against the figure |
| bandwidth 55 yd, Gaussian mean shift | `stalom_map.py:320` default `--bandwidth 55.0`; `04_звіт_v2.md:410-411` | verified (script default) |
| 10 models include `stalomtko` | the 22 flights are eval1–10, 17, 18, 20–29 | verified by enumeration |
| onset categories (264 onsets) | `04_звіт_v2.md:423-433` | practice-verified. 264 vs 263: the practice report uses both; I attribute 264 to `ring_eval.py` and 263 to the clustering — **this attribution is my inference** (see open questions) |
| 150 / 55.3 / 44.7 % | `04_звіт_v2.md:435-437` | practice-verified |
| Table 3.13 (lever round) | dev-tree `FLIGHT_CARDS.md` lever results; dev devlog [11:25] §2–3, [11:58] §4–5 | `[?]` (uncommitted documents) |
| `hist4` 13 of 34 ahead-undetected; least detection | dev-tree card / devlog [11:25] §3–4 | `[?]` |
| eval28 onsets at rings 12, 20, 24, 24, 24; ring 24 = 16 of 78 | dev devlog [11:58] §5 | `[?]` |
| speed rule: 5 behaviours, 12 thresholds, telemetry only | `actuation/speed_control.py:62-116` | verified |
| 11.87 / 6.34 / 5.53 presses over 38 g6 clean runs | `04_звіт_v2.md:450-452` | practice-verified (6.34 + 5.53 = 11.87) |
| 2.42 vs 15.3 over 31 clean runs, dry-run replay, 2026-08-27, pre-g6 | `docs/devlog.md:10102` (entry l. 10057); `scripts/dry_run_speed_control.py` docstring ("Replay recorded episodes through `SpeedController` without pressing anything") | `[?]`. Generation: the 31 runs are pre-g6 `run*` recordings; which generation exactly is not stated |

## 3.8 Обмеження

| claim | source | status |
|---|---|---|
| `w30` 68 % right, `w50` 26 %, eval18 11/12 left | `FLIGHT_CARDS.md:206-211` | `[?]` |
| "toward the true ring" 50 % (11 % / 77 %), 67 %, 48 %, baseline 30 % | dev devlog [11:25] §3 table, [11:58] §5 | `[?]` |
| `LastUV` holds forever, no passage notion | `policy/features_v2.py:375-` class and docstring; dev devlog [11:25] §6 | verified (code) |
| current presence 72.4 % (90,024 / 124,313) clean, 40.7 % (17,657 / 43,375) DAgger; neither ring 23.0 % / 52.4 % | detections cache, computed by me | verified (new; matches `docs/devlog.md:13543` and `:14377`) |
| ~13 % no-detection frames (gate-open) | `policy/model.py:213` docstring (an older-generation measurement); `training_v2.py:85-87` comment says sliding at τ 0.30 frees pixels on 14.5 % of policy-flight frames | `[?]` |
| live presence 29.5–52.9 % per detection | dev devlog [11:25] §4 | `[?]` |
| telemetry has no altitude / pitch | `src/mountnav/fields.py:20-30` | verified |
| pitch RMSE w30/w40/w50 0.6695/0.6901/0.7067 vs zero 0.6490; balanced 0.6663, smooth 0.6663, evaltko 0.6832, stalomtko 0.6676; hist4 0.6279; lastuv 0.6488; 0 / 9.7 % models 0.6322–0.6421 | `meta.holdout_metrics.*.rmse_pitch` | verified |
| 1.7× session variance | `docs/FLIGHT_CARD_FORMAT.md:34` | `[?]` (pre-g6 estimate; labelled so) |
| no unaided completion | `FLIGHT_CARDS.md` expectations "no unattended finish: held"; TERMINOLOGY rule | consistent with every card; stated as a limitation, not a measurement |

---

## `[[ОЧІКУЄ]]` placeholders and what fills each

1. **§3.5, Table 3.9 + paragraph** — `[[ОЧІКУЄ: результати серії g6 без гілки зображення / без гейта / друге зерно — таблиця 3.9 та висновок]]`.
   Filled by: for each new model (no image branch; α = 1; optional α = 0;
   `g6_clean_dag_w30` seed 1) and the reference `g6_clean_dag_w30` seed 0, on
   the 2,529-chunk holdout split into gate-present / gate-absent frames (the
   gate's own `present = max(@cur.recency, @nxt.recency)`): rmse, rmse_yaw,
   rmse_pitch, amp_yaw, Pearson r with the operator, and on present frames the
   share of yaw toward the ring. Table copied from output with decimal points.
2. **§3.5, conclusion paragraph** — `[[ОЧІКУЄ: висновок про внесок гілки зображення за втраченої видимості …]]`. Filled by: one paragraph stating measurement → what it shows → limit, using the seed-1 difference as the noise floor; plus the 12–15 flights if flown (same-session `w30` control, pre-registered card).
3. **§3.6** — `[[ОЧІКУЄ: рівень шуму між зернами для g6_clean_dag_w30 …]]`. Filled by: |rmse(seed 0) − rmse(seed 1)| and per-column differences; one sentence on whether 0.7258 → 0.7659 exceeds it.
4. **§3.8** — `[[ОЧІКУЄ: межа застосування для режиму втраченої видимості …]]`. Filled by: the gate-absent rows of Table 3.9 (image vs no-image), against the seed floor.
5. **§3.9 conclusion 4** — `[[ОЧІКУЄ: висновок щодо внеску гілки зображення …]]`. One sentence from item 2.
6. **§3.9 conclusion 5** — `[[ОЧІКУЄ: рівень шуму між зернами …]]`. One clause from item 3.

Figures to create (not placeholders of results, but missing files):
- Рис. 3.1 class diagram — create from the class list in §3.2.
- Рис. 3.2 tick-interval distribution eval17 / eval18 / eval10 — **done 2026-10-07**: `figures/fig_3_2_tick_intervals.png` (300 dpi, 16 cm), script `figures/fig_3_2_tick_intervals.py` (reads `t_capture` from `policy.jsonl`, writes only the PNG beside itself).
- Рис. 3.3–3.5 use existing PNGs in `practice/deck_assets/` (`dose.png`, `dagger.png`, `stalom_map.png`). `dose.png`'s x-axis says «лише телеметрія» for the vector-only model (which also uses detections) — consider relabelling to «лише вектор ознак» for consistency with Table 3.7.

## Contradictions found (reported, not fixed)

1. **Generation of the dose-response measurement.** `practice/04_звіт_v2.md:250`,
   `practice/review/REVIEW_2026-09-24.md` §4, `PRACTICE_SOURCE.md` and
   `thesis/PLAN.md` §3.5 / decision 3 call the 92.6 → 75.5 % models and the
   retracted 1.068 / 0.891 comparison **gen2**. The development records say
   **v1**: `docs/deprecated/models/RETIRED_POLICIES.md:112, 119-121, 148, 156`
   list `policy_hybrid_perclass*`, `policy_vector_perclass`,
   `policy_vector_v2`, `policy_hybrid_gated` with generation `v1`, and
   `PROJECT.md:950-956` defines gen2 as the `g2_*` models of 2026-08-26.
   The chapter says v1. The brief asked for "gen2"; **owner to confirm.**
2. **The retracted claim survives in code docstrings.** `policy/model.py`
   `HybridPolicy.forward` docstring ("best input when no ring is visible
   (rmse 0.891 vs … 1.068)") and the `--gate-detections` help in
   `scripts/train_policy.py:335` still state the comparison that
   `docs/devlog.md:6359` retracted. Development-side fix, one line each.
3. **Flight-card tally.** PRACTICE_SOURCE §9.5 counts 4 cards / 27 verdicts /
   17 held. Counting `docs/FLIGHT_CARDS.md` now with an explicit rule (one
   verdict per flight where the card splits by flight) gives 29 / 18 for the
   same four cards. The 2-verdict difference is a counting convention, not a
   changed record.
4. **Lever card date.** This checkout's `docs/FLIGHT_CARDS.md:243` heads the
   lever card `2026-09-19`; the flights were flown 2026-09-18 and the dev
   tree's uncommitted copy already says `2026-09-18`.
5. **Lever results exist only uncommitted.** eval20–29 results, the second
   lever card, and the devlog entries 2026-09-18 [11:25] and [11:58] are in the
   development tree's working copy, not in `main`. Everything from them is
   `[?]` until committed and merged into `docs-infra`.
6. **Capture ceiling.** Devlog Phase 1 (l. 143–166) says "no configuration
   recovered more than ~48 fps"; devlog l. 1223 says "~48–53 fps"; the
   detections cache shows one clean-optimal session at 49.8 Hz (frames per
   `game_time` span). The chapter uses 48–53.
7. **Turn-toward-ring share.** `features_v2.LastUV` docstring (code) says the
   g6 models turn toward the true ring on "56–69 %" of detection losses over
   123 takeovers; the dev devlog [11:25] gives 30 % (baseline) / 41 % (`w30`
   pooled) on "stable" losses. Different event definitions; the chapter uses
   the devlog's, marked `[?]`.
8. **Test-suite duration.** `docs/TRIVIA.md` says the full suite takes ~90 s;
   the 2026-09-20 run recorded 26.41 s.
9. **264 vs 263 onsets.** `04_звіт_v2.md` §4.4 uses 263 for clustering and 264
   for categories over the same 22 flights without saying why. Attributing the
   two to `stalom_map.py` and `ring_eval.py` is my inference.

## Open questions for the owner

1. Accept "practice-verified" numbers unmarked (43.7 Hz, 0.4 yd / 84.2 %,
   263 / 8 clusters, 264 categories, 150 / 44.7 %, 11.87 / 6.34 / 5.53, the
   24→17 ring measures, the v1 dose-response), or mark them `[?]` until
   re-derived?
2. *(Resolved 2026-10-07: permission given, pass done — see the end of this file.)* Permission to read `policy.jsonl` / `ticks.jsonl` of the 22 holdout evals
   (and eval17/18/10) would resolve most of the 44 `[?]` in §§3.3–3.8 by
   re-running `scripts/score_eval.py` and `scripts/ring_eval.py`, and would
   make Рис. 3.2 possible.
3. Commit the dev-tree `FLIGHT_CARDS.md` / `devlog.md` and merge `main` →
   `docs-infra`, so the lever round stops being `[?]`.
4. v1 or gen2 for the dose-response (contradiction 1).
5. Freeze point for chapter 3 numbers (PLAN decision 4): I used everything up
   to the 2026-09-18 lever round.
6. Was the hardware (CPU, RAM, driver) the same during the g6 flights as
   today? I report today's machine.
7. For the new series: the trainer builds `HybridPolicy` unconditionally, so
   the "no image branch" model needs a development-side change; name the
   checkpoints so §3.5 can cite them.

## Deviations from PLAN.md

- §3.5 written in part, as the brief instructed; Table 3.9 is a reserved title
  with an `[[ОЧІКУЄ]]` body.
- §3.5 labels the dose-response **v1**, not gen2 (contradiction 1).
- §3.7: PLAN says "the speed rule against the human pilot (2,42 against
  15,3)". The chapter leads with the g6 figure (11.87 = 6.34 operator + 5.53
  rule) and gives 2.42 / 15.3 attributed to the 2026-08-27 dry-run on pre-g6
  runs, marked `[?]`, and says the two are not comparable.
- §3.7 adds the 2026-09-18 lever round (Table 3.13), which PLAN did not list.
- §3.4 adds a flight-card tally (Table 3.5) and a session table (Table 3.6).
- PLAN's §3.7 phrase "close miss" category: the chapter uses the practice
  report's six categories (Table 3.12), where "ціль позаду, але поруч" is the
  close-miss row.
- Citations used: paszke2019, he2016, deng2009, wolf2020, oquab2024,
  jocher2024, bradski2000, ross2011, kelly2019, zhao2023, kingma2015,
  dehaan2019, codevilla2019 — all title-level.

---

## Verification pass 2026-10-07 (episode logs)

Against `docs-infra` working tree, code = `main` @ `bde0ee5`, data as on disk
2026-10-07. Owner's permission of 2026-10-07: sidecars of `data/episodes/*`
read-only, `frames.bin` never opened, nothing written under `data/`.

**What was run** (all read-only; outputs in the session scratchpad `ch3v/`):

- `scripts/score_eval.py` on eval1–29 (writes nothing; read first).
- `scripts/ring_eval.py --route data/courses_routes/wild_preserve_stalom/default/g6_wildStalom_default_opt1.json`
  (no `--dump-ticks`, no `--offline`, so it writes nothing) on: all 22 holdout
  flights; eval1, 2, 7, 8, 9, 10, 17, 18 (Table 3.11 set); eval20–29 (lever
  session); eval20 and eval21 alone (per-flight control turn shares).
  Sanity gate passed (25/25 rings on the reference run, exact game_times).
- `stalom_map.py`'s own `onsets_of` + `cluster_ms` imported as a module (its
  `main`, which writes the PNG, not called), bandwidth 55, `min_hits` 5.
- Own scripts: per-flight tick timing from `policy.jsonl` `t_capture`
  (median interval, Hz, intervals > 10× median, quarter split by time, period
  fit of long intervals against frame index), `latency_ms` medians, `seq`
  increments, `new_plan` share, `n_active_plans`, current-ring presence over
  rows carrying a `detection`; time-weighted takeover share; onset counts
  under four definitions; ability presses by `action.source` over the 38
  `g6_*_opt1` and 36 `g6_*_dag*` tick logs; route proximity Stalom↔Circuit
  from `telem.x/y`; gate-open share from the detection cache with the
  `HybridPolicy.forward` formula; YOLO checkpoint `train_args` and the
  `data/yolo/hybrid_weighted` label list.

### Every `[?]` of the 2026-10-06 draft (44)

| # | claim (draft) | re-derived | outcome |
|---|---|---|---|
| 1 | §3.2 no input sent through Phase 5, one calibration exception | development history; no artifact holds it | **kept `[?]`**, phrased «за записом у документації проєкту на той час (`PROJECT.md`, D5, D8)» |
| 2 | eval Hz 40.9–44.6 except one (text) | `score_eval.py`: eval3 40.9 … eval2 44.6; eval17 35.5; eval20–29 42.0–42.7 inside the range | resolved (scope written as eval1–29) |
| 3 | same, Table 3.4 | as 2 | resolved; source column now "eval1–16, 18–29" |
| 4 | median tick interval 22.4–24.5 ms | eval1 22.35 … eval6 24.53 for eval1–19; eval20–29 24.60–24.74 | **corrected → 22,4–24,7 мс** (eval1–29). The old range was the 10/16.09 sessions only |
| 5 | inference-step median 27.9–28.4 ms | median of `latency_ms` over ALL rows: eval18 27.88, eval10 27.96, eval17 28.42 (median over `new_plan` rows only: 27.66 / 27.78 / 28.29) | resolved; definition written into the table (all-rows median, i.e. the devlog's) |
| 6 | capture ceiling 48–53 fps, game >110 fps, compositor-bound | ceiling: Phase 1 debugging, no artifact. Game rate re-derived: `seq` per second of `game_time` over the race = 110.5–119.1 (eval1, 10, 17, 18, 28) | **kept `[?]`** on the ceiling (phrased «за записом на той час (етап 1)»); the game rate is now a separate measured sentence "110–119 кадрів за секунду" |
| 7 | `seq` +3 median per tick | median Δseq = 3.0 on every one of eval1–29 | resolved |
| 8 | single-thread 32.5 Hz vs 45.6 Hz, ev4 | ev4 artifacts gone | **kept `[?]`**, «за записом на той час» |
| 9 | everyday 40–90 ms hiccups every 21.7 frames | 40–90 ms intervals per flight: 17–81 on eval1–19 (ex. eval17); best-fit period of their frame indices 21.72–21.76 on eval1, 2, 6, 10, 18 (mean resultant length 0.60–0.81); **eval20–29 only 4–13 per flight** | resolved, with scope added (10 and 16.09 sessions) and the 18.09 exception stated |
| 10 | eval17 35.5 Hz, median 23.6, 55 stalls 236–488 ms, 21.9 s; no other g6 flight > 1 | exact: 3,801 rows, 35.49 Hz, 23.62 ms, threshold 10× = 236.2 ms, 55 intervals 236.2–488.2 ms, sum 21.87 s; every other eval ≤ 1 (eval4 one of 253.9 ms) | resolved; "stall" defined in the text (> 10 medians), "оцінювальний заїзд" |
| 11 | inference medians 28.4 / 27.9 / 28.0 | as 5 | resolved |
| 12 | stall mean 355 ms first/last ten; 7/6/18/24 per quarter; period 21.7 | first ten 354.9, last ten 355.2 (all 55: 397.6); quarters **by time** 7/6/18/24 (by tick index it would be 7/4/16/28); best-fit period 21.72 frames, 18 of 54 gaps within 0.9–1.1 period, 4 more within ±0.1 of a multiple | resolved; "чверть тривалості запису" and the period evidence written in |
| 13 | btrfs 93 % next day; free space not measured | 93 %: a past machine state, not re-derivable. "Not measured": eval17 manifest has no free-space field (verified) | **kept `[?]`** on 93 %, phrased «за записом на той час»; the "not measured" half unmarked |
| 14 | write time not instrumented | `live_chunked.py` row fields and `stage_latency_ms` (`policy`, `injected_dx/dy`) carry no write time | resolved |
| 15 | eval17 takeover 4.84 % rows vs 6.14 % time-weighted | rows 4.841 %; weighting each row by the interval to the next tick 6.134 %; (by the interval before: 5.105 %). 48 of the 55 stalls follow a policy-held row | **corrected 6,14 → 6,13 %**, weighting stated |
| 16 | detectors trained on 64 labelled Stalom frames | `yolo_2class.pt` `train_args.data` = `data/yolo/hybrid_weighted` (dir dated 23.08 23:32, weights 23:40): train split has **0** `wild_preserve_stalom` frames and 30 unique (42 with `_dup`) frames of `run2` = `wild_preserve_stalom_advanced`; val split has 26 `run22` frames. `ev2_facbase_wild` / `ev2_facing_wild` were flown 25.08, after both detectors. DINO heads (23.08 22:10) carry no data provenance; `train_dino_heads.py` excludes the stage holdout by default, and the `hybrid` stage's declared holdout was run20, run4, run22 (`data/stages.json`). The 64 = 25 + 22 + 17 matches `ring_bboxes.json.bak-20260827-021654` — a label-store count, not a training-set count | **corrected**: text now says what the YOLO set holds; **new `[?]`** on the DINO-heads clause (inferred from the script default). §3.8 "бачили кадри відкладеної траси" → "кадри цієї місцевості" |
| 17 | Table 3.5 lever card 1 tally 6/8/9/5/3/1 | recounted in the dev-tree working copy `FLIGHT_CARDS.md` (ll. 243–328): 8 pre-registered expectations; \|yaw\| split per flight → 9 verdicts; held 5, wrong 3, "not separable"/"wrong in feel" 1 | resolved (verified against the document; still uncommitted, as the text says) |
| 18 | Table 3.5 lever card 2 tally 4/5/6/2/3/1 | 5 pre-registered expectations (3 `balanced`, 2 `stalomtko`); "away from hotspots: wrong on both" → 2 verdicts; "wrong in part" → other. The results list a 6th, **post-hoc** expectation ("`w50`-style aggression: held") that is not in the pre-flight table — excluded, correctly | resolved |
| 19 | race time 73.5–89.1 → 99.5–142.2 s | eval1–6: 73.5, 89.1, 78.3, 75.5, 73.3, 90.6; eval7–10: 142.2, 99.5, 132.6, 130.7 | **corrected 73,5–89,1 → 73,3–90,6 с** (the old range was eval1–2 only, the sentence is about eval1–6); Table 3.6 row likewise |
| 20 | 3.8× (48.0 / 43.5 → 12.8 %), 112 runs | pre-g6 runs gone | **kept `[?]`**, «за записом на той час (`docs/METRICS.md`)», "самих заїздів уже немає" |
| 21 | w30 7.0/7.1 → 11.6/9.4 % | `score_eval.py` | resolved |
| 22 | current-ring presence per detection 49.5–52.0 % evening vs 36.3–39.5 % morning | eval9 51.96, eval10 49.51, eval20 39.49, eval21 36.31 (rows carrying a `detection`). Cross-check: forward-filled over all rows 49.8–51.6 vs 37.8–40.7 — the drop survives the cadence objection in the card's same-day correction | resolved; code versions in the sentence corrected to "3f1f91c / bde0ee5, both `+dirty`" |
| 23 | Table 3.6 (title marker) | race and takeover ranges (`score_eval.py`); session windows from `policy.jsonl` mtimes minus race time (eval7 ends 20:25, eval10 20:39, eval17 23:34, eval18 23:55, eval20 10:51, eval29 11:48) | resolved; eval1–6 race range corrected (see 19) |
| 24 | v1: n = 624 frames | v1 checkpoints and holdout deleted 2026-09-05 | **kept `[?]`**, «за записом на той час» |
| 25 | v1 mean yaw +0.342 / −0.022 / −0.026 | same | **kept `[?]`**, «за записом на той час» |
| 26 | v1 correlations 0.332 / 0.300 / 0.257 | same | **kept `[?]`**, «за записом на той час» |
| 27 | n = 272, SE ≈ 0.055 | n not re-derivable; SE checked as arithmetic: (1 − 0.3²)/√271 = 0.0553 | **kept `[?]`** (n), formula written in |
| 28 | `clean_dag` held distance 4.0 yd | `ring_eval.py` on the 8-flight set: 4.0 | resolved |
| 29 | `w50` held distance 4.9 yd | 4.9 | resolved |
| 30 | `hist4` 12.4/12.7 vs 11.6/9.4 | `score_eval.py` | resolved |
| 31 | eval28 4.8 % lowest on the course | 4.779 % vs eval17 4.841 % | resolved; both values written (they round to the same 4,8) |
| 32 | eval1–18 max closest approach 23.3 yd (eval17) | ring 6 of eval17, 23.3 yd; every other ≤ 15.5 | resolved |
| 33 | `balanced` ring 24 at 45.5 / 29.0; rest ≤ 15.6 | eval26 45.5, eval27 29.0; max elsewhere 15.6 (eval29 ring 6) | resolved |
| 34 | Table 3.13 | shares (`score_eval.py`); onsets 15+12, 18+16, 14+12, 15+19, 5+12; behind-far / ahead-undetected 17/4, 12/13, 13/10, 16/12, 4/7 (`ring_eval.py` on eval20–29) | resolved; sources in the title |
| 35 | `hist4` least current-ring detection in the session | eval22 30.8 %, eval23 29.5 % vs 36.3–43.3 % for the other eight | resolved; numbers written in |
| 36 | ring 24 = 16 of 78 onsets "of the session, all six flights" | 78 = onsets of eval20, 21, 26–29 (15+12+15+19+5+12), ring 24 = 1+3+4+3+3+2 = 16; the whole 18.09 session has 138 onsets | **corrected wording**: "16 із 78 початків шести заїздів другої пари важелів разом із контролем (eval20, eval21, eval26–29)". Added: eval20/eval21 are among `g6_w30_stalomtko`'s training episodes (dev-tree card, same-day correction) |
| 37 | 2.42 vs 15.3 presses, dry run 27.08 on 31 pre-g6 runs | runs gone | **kept `[?]`**, «за записом на той час», "яких уже немає" |
| 38 | `w30` 68 % right, `w50` 26 %, eval18 11 of 12 left | stable events, 8-flight run: `w30` (eval9–10) 15 R / 7 L = 68 %; `w50` 7/27 = 26 %; eval18 1 R / 11 L of 12 | resolved |
| 39 | toward-true-ring 50 % (11 / 77), 67, 48, baseline 30 | eval20–29 run: `w30` 50 %; eval20 alone 11 %, eval21 alone 77 %; `lastuv` 67; `balanced` 48; baseline 30 (8-flight run) | resolved; **"25–28 подій" → "24–28"** (baseline has 24 stable events; `w30` 25, `balanced` 26, `lastuv` 28) |
| 40 | gate fully open ~13 % of the training sample | a v1-era docstring (`policy/model.py`). Recomputed for `g6_clean_dag_w30`'s 72 training episodes from the detection cache, `@cur/@nxt.recency:0.30`, multiplier 1 − 0.9·max(recency): multiplier ≥ 0.9 on 6.3 % of frames (clean 1.6 %, DAgger 19.0 %); ≥ 0.97 on 4.8 %; never-seen (= 1) 2.7 % | **corrected ~13 % → 6,3 %**, definition (≥ 0,9, i.e. ≥ 0,66 s without detection) written in |
| 41 | live current-ring presence 29.5–52.9 % | 22 holdout flights: eval23 29.5 … eval5 64.2 (eval1–6 are 56.1–64.2); the old range is eval7–29 only | **corrected → 29,5–64,2 %**; the following sentence softened from "значно частіше, ніж у навчанні" to "частіше, ніж у чистих демонстраціях" (DAgger frames have 40.7 %) |
| 42 | 1.7× session variance | pre-g6 estimate in `FLIGHT_CARD_FORMAT.md` | **kept `[?]`**, «за записом на той час» |
| 43 | conclusion 2: 6.14 % → 4.84 % | as 15 | **corrected 6,14 → 6,13 %** |
| 44 | conclusion 3: 19 and 27 onsets | eval9+10 = 13+6, eval20+21 = 15+12 | resolved |

**Tally:** 44 → 32 removed (of which **10 corrected in value or wording**:
#4, 15, 19, 36, 39, 40, 41, 43, plus #31 and #12 given precision without a
change of value) and 12 left (`[?]` #1, 6, 8, 13, 20, 24, 25, 26, 27, 37, 42,
plus #16 rewritten with a new, narrower `[?]` on the DINO-heads clause).
Every kept marker now carries «за записом на той час» or equivalent and the
reason it cannot be re-derived (development history, or pre-g6 artifacts
deleted on 2026-09-05).

### Practice-report numbers the chapter used unmarked

| claim | re-derived | outcome |
|---|---|---|
| 43.7 Hz, 103 sessions, 404,095 ticks, 2 h 34 min | 103 `g6_*` dirs; 404,095 tick lines; Σ(t_last − t_first) = 9,252 s = 2 h 34 min; 43.68 Hz | verified |
| min distance 0.4 yd, 84.2 % within 200 yd | default↔default 0.41 yd; reverse↔reverse 0.00; default↔reverse 0.14; pooled share < 200 yd 84.2 %, median 131.2 yd | **wording corrected**: 0,4 ярда is the default-mode pair, reverse↔reverse 0,0; median 131 yd added (agrees with the ch2 pass) |
| 263 onsets / 8 clusters / 261 covered / min 6 of 10 / four 10-model clusters 78, 60, 37, 23 = 198; others 27, 16, 11, 9 at 8, 8, 7, 6 models | `stalom_map.py` functions: exactly these | verified |
| 24 / 23 / 19 / 17 onsets; 4.6 / 6.7 / 8.1 / 9.2 s; 1.13 / 1.42 / 1.98 / 1.61×; 3.3 / 4.0 / 6.0 / 4.9 yd | `ring_eval.py` on eval1, 2, 7, 8, 9, 10, 17, 18: 1.129, 1.415, 1.978, 1.612; 3.3, 4.0, 6.0, 4.9; 4.6, 6.7, 8.1, 9.2 | verified. NB: run over all 22 flights, `ring_eval.py` pools `w30` over eval9, 10, 20, 21 (1.860×, 6.1 yd, 5.1 s) — the table's numbers need the 8-flight run |
| 264-onset categories 48.5 / 8.3 / 26.1 / 10.2 / 1.9 / 4.9 % | `ring_eval.py` on the 22 flights: 262 in-race onsets, **261 categorised**: behind-far 128, behind-near 22, ahead-undetected 69, glide+speed loss 9+18 = 27, wrong-side 5, unclassified 10 → 49.0 / 8.4 / 26.4 / 10.3 / 1.9 / 3.8 % | **corrected** to the 261 categorised onsets (counts in the table). The practice percentages are the same five numerators over 264 with unclassified = 13, i.e. 3 non-categorisable onsets were added to "не класифіковано" (see 263 vs 264) |
| 150 onsets, 55.3 / 44.7 % | 150 = the two "behind" categories (128 + 22); split by `curCA` (current ring detected on ≥ 50 % of the 1 s up to closest approach): unseen 83 = 55.3 %, seen 67 = 44.7 % | numbers verified, **interpretation corrected**: the draft (and practice report §4.2, §4.4) read 44.7 % as "of all failures, at least 44.7 % happened with the target visible". It is 44.7 % **of the 150 "behind" onsets**. Over all 261: at least 82 (31.4 %) began with the target detected (67 + wrong-side 5 + unclassified 10), and detection is implicated in at most 152 (58.2 %) = ahead-undetected 69 + behind-unseen 83. Changed in §3.5, §3.7 and conclusion 4 |
| 11.87 / 6.34 / 5.53 presses per race, 38 clean g6 runs | 38 `g6_*_opt1`, all `speed_rule: true`; ticks with `action.ability ≠ none`: 210, all `source = speed_rule` (182 surge, 28 ascent) = **5.53 per race**; **0** with `source = human`; `keys_held` edges only `KEY_W`. (For comparison the 36 DAgger sessions: 333 operator presses = 9.25 per race, 0 rule.) | 5.53 verified; **6.34 and 11.87 not reproducible** from the tick logs — the text now says 5.53, all by the rule, no operator press recorded. Source of 6.34 unknown (only the practice report has it) |

**263 vs 264.** Onset = false→true transition of `takeover` between
consecutive `policy.jsonl` rows. Over the 22 holdout flights: all rows 263
(the clustering in `stalom_map.py` / `takeover_map.py`); armed rows 263 (no
row is unarmed); in-race armed rows 262 (`ring_eval.py`; the extra one is an
eval6 onset on a non-race tick); categorised 261 (eval10's last onset is
after ring 25 and has no target). eval17 additionally **starts** in takeover,
which no definition counts as an onset (`ring_eval.py` prints "starts in
takeover"). 263 + that run = 264, and 264 − 261 = 3 = exactly the surplus of
the practice report's "unclassified" (13 vs 10). The practice report therefore
most likely counted takeover runs (264) and put the three uncategorisable
ones under "не класифіковано" — an inference from the arithmetic, not from a
record of how it was computed.

### Execution mode (task 3)

The parallel agent's `ch2v/EXECUTOR_MODE.md` (2026-10-07) and my own read of
the manifests agree: all 29 g6 evaluation flights have `execution: chunked`,
`temporal_ensemble: true`, `ensemble_decay: 0.3`, `ensemble_max_plans: 8`,
`latency_compensate: false`, `plan_tick_s: 0.0199`; `n_active_plans` median 5
(eval1–19) or 6 (eval20–29), which only `EnsembleExecutor` produces. The
`[[ВЛАСНИК: …]]` placeholder in §3.3 is replaced by that statement. Table 3.4
corrected: plan step **19,9 мс** flown (code default 21 мс), plan span
**159 мс** (was 168), ensemble row says "увімкнене в усіх оцінювальних
заїздах g6". Also corrected in §3.3: "новий план … приблизно раз на 1,2 такту"
(arithmetic on 28 / 24 ms) → measured 1,1–1,4 ticks per new plan (rows ÷
`new_plan` rows, eval1–29).

Added to §3.3 on the coordinator's instruction (ch2 finding, re-derived
here): the plan step flown (19.9 ms) is shorter than the clean
demonstrations' mean tick interval — 22.4 ms (44.64 Hz) over the 38
`g6_*_opt1` detection-cache files by `t_capture` (124,313 rows) — so each
planned step ran ~11 % faster than the interval it was learned over. NB the
same 38 sessions give a per-session median of 43.5 Hz by `game_time` (Table
3.4) and a median per-session median interval of 24.3 ms: the mean, the
median and the time base differ; the 11 % uses the mean, which is what a
chunk step averages over. Also added: all 36 DAgger sessions were recorded
with the same ensemble settings (ch2 pass).

### Other changes made while verifying

- §3.3: "35,5 Гц проти 41–44 Гц" → "40,9–44,6 Гц" (the measured range).
- §3.3: game frame rate stated as measured (110–119 fps) instead of the
  Phase-1 "понад 110".
- §3.4 session comparison: code versions are `3f1f91c+dirty` / `bde0ee5+dirty`.
- §3.7: clustering method sources named (`onsets_of`, `cluster_ms`, `min_hits` 5);
  the 262 / 261 / 263 definitions written into the text.
- Рис. 3.2 created; `джерело:` set, permission note removed.

### New contradictions (reported, not fixed)

10. **Detector leak note.** `docs/FLIGHT_CARDS.md:33-34` ("trained on 64
    labelled Stalom frames") and devlog l. 13788 ("could not be re-derived"):
    the YOLO weights' own `train_args` point at `data/yolo/hybrid_weighted`,
    whose train split holds 0 frames of `wild_preserve_stalom` (30 of the
    `_advanced` variant) and whose val split holds 26 `run22` frames. The
    leak is the shared terrain and validation-based selection, not training
    on holdout frames. Development-side note.
11. **Practice report §4.2 / §4.4 "щонайменше 44,7 % подій за видимої цілі".**
    44.7 % is of the 150 "behind" onsets; over all onsets the floor is 31.4 %.
    Same misreading in `04_звіт_v2.md:363-366, 435-442`.
12. **Practice report §4.5 "11,87 = 6,34 + 5,53".** The tick logs of the 38
    clean runs hold no operator ability press; 5.53 is all of it.
13. **Practice report category table** uses 264 with 13 "unclassified"; the
    script categorises 261 with 10.
14. **`policy/model.py` docstring "~13 % of the set"** for the gate-open share
    is a v1 binary-gate figure; for g6's sliding gate it is 6.3 %
    (`training_v2.py:85-87` says 14.5 % of policy-flight frames for the
    2026-08-26 data). Development-side note, one line.
15. **Card same-day correction (dev tree `FLIGHT_CARDS.md` lever results)**
    says over all rows "the two sessions' ranges overlap": the all-rows
    shares are 41.3 / 38.0 % (eval9 / 10) vs 34.5 / 31.8 % (eval20 / 21) —
    they do not overlap for `w30`; forward-filled 49.8–51.6 vs 37.8–40.7 %.
16. **`stalomtko` is trained on its own control flights.** eval20/eval21
    (the same-session `w30` control) are among `g6_w30_stalomtko`'s training
    episodes (dev-tree card correction). Now stated in §3.7.

### Coordinator's chapter-2 findings (message of 2026-10-07) and how they landed

| ch2 finding | chapter 3 | agreement |
|---|---|---|
| 1. all 29 evals + 36 DAgger sessions with the ensemble | §3.3, Table 3.4 | agrees (my manifest read: same keys, same values for the 29 evals) |
| 2. plan step 0.0199 s, span 0.159 s; clean ~0.0224 s/tick → ~11 % faster | Table 3.4; sentence in §3.3 | agrees; 22.4 ms re-derived (mean); see note on mean vs median |
| 3. 84.2 % within 200 yd, median 131 yd, min 0.4 default↔default, 0.0 reverse↔reverse | §3.4 | agrees (0.41 / 0.00 / 84.2 % / 131.2 yd re-derived) |
| 4. YOLO train 30 frames (42 with dups) of run2; heads very likely too; run22 val only; ev2 after both | §3.4 | agrees after my recount (I first had 29 from a truncated listing; 30 unique) |
| 5. onsets 24/23/19/17 from three sessions; same-rule w30 re-fly 27 | already in §3.6 / §3.4 | agrees. **Race times disagree slightly**: ch2 73.7–91.2 → 100.1–142.8 s and control 141.3 / 113.6 s; `score_eval.py` (`race_time` last − first over in-race ticks) gives 73.3–90.6 → 99.5–142.2 s and 140.6 / 112.9 s. The ~0.5–0.7 s offset is the `race_time` already elapsed on the first recorded in-race tick (recording starts on arm). Chapter 3 keeps `score_eval.py`'s definition because it cites that script; chapter 2 should state its definition, or the two should be reconciled |
| 6. no g6 session has `policy_full.jsonl` | §3.4 text unchanged (it says ticks + policy log) | agrees (`score_eval.py` printed `src` = policy.jsonl for all) |
| 7. DAgger 147,274 recorded ticks vs 43,375 kept frames; eval 132,508 | §3.8: DAgger presence now says "among frames kept after pruning (147 274 recorded ticks, 43 375 kept)" | 147,274 / 43,375 re-derived from `n_ticks` / `n_frames`; eval total not used in ch3 |
