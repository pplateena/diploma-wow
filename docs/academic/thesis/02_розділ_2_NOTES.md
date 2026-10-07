# Chapter 2 — notes: every number and claim, its source, its status

Compiled 2026-10-06 against `docs-infra` @ `1b03f81` (main `bde0ee5` merged;
the development tree `~/Projects/git-cloned/diploma-wow` is at `bde0ee5` too,
so code read here is the code there). Nothing under `data/episodes/*` was
opened in that first pass. **Verification pass 2026-10-07** (owner permission
of that date to read episode manifests and JSON/JSONL sidecars, never
`frames.bin`): every `[?]` re-derived where possible — results, method and the
old → new log in §7; rows below are updated in place where their status
changed. Checkpoints were read with `torch.load(..., weights_only=False)` from
`data/models/atlas/policies/*.pt`; detection rows from
`data/detections/atlas/density_lb050_p098_pk050_cur020_nex040/`.

Status legend: **verified** = checked against code or an artifact on disk
today; **[?]** = from a document, not re-checked (reason given);
**as recorded** = artifacts deleted, stated in the text as recorded at the time
(the form `sources.md` allows instead of `[?]`).

---

## 1. Formulas — how each was verified

| # | what | code | how verified |
|---|---|---|---|
| (2.1) | candidate score `S = E_c − E_c̄ + β·1[label]`, `E` = density of patch scores ≥ θ inside the box | `src/mountnav/perception_v2/select.py`: `_evidence`, `select` | read the code; parameters θ = 0.98, β (`label_bonus`) = 0.05, `mass = density`, `peak_frac` 0.5, `min_mass` cur 0.2 / next 0.4 read from `data/detections/atlas/density_…/meta.json` `select_params` and from the checkpoint meta `detections_select_params`. Head-peak candidate gets no label bonus (code: `score=float(mine - theirs)`). Admission: `score > 0` and `mass_cls ≥ floor`; argmax score |
| (2.2) | output = 8 × (Δyaw, Δpitch), degrees **per tick**, ticks t+1…t+8 | `model.py` `HybridPolicy.forward` returns `(B, horizon, 2)`; units from `policy/chunks.py` `ChunkSample.target` "(horizon, 2) … degrees per tick" | verified; `horizon` 8 in checkpoint top-level and meta |
| (2.3) | `@facing_rate` = shortest signed arc / dt between changed headings, held between changes | `policy/features_v2.py` `FacingRate.read` | verified line by line (`arc = (facing − last + 180) % 360 − 180`, `rate = arc / dt`, only on change) |
| (2.4) | recency `r = 1` if present; `0` if never seen; else `exp(−(t − t_last)/τ)` | `features_v2.py` `Recency.read` (class lines ~265–320) | verified. `t` is `t_tick` = `t_capture` (`perf_counter`, `capture/base.py`); `build_matrix` is fed `[t.t_tick for t in ticks]` (`training_gen5.episode_matrix`, line ~902). `Recency.continuous = False` → not z-scored; `norm_mean`/`norm_std` for columns 13–15 are 0/1 in the w30 meta (checked) |
| (2.5) | `g = max(r_cur, r_nxt)`, `m = 1 − (1 − α) g` | `model.py:216–223` `HybridPolicy.forward` | verified: `present = vectors[:, cols].max(dim=1)`, `img = img * (1.0 - (1.0 - self.gate_alpha) * present)`; read before `vec_keep` masking |
| (2.6) | fusion `z = [m·f_img ; ReLU(W_v x + b_v)]` ∈ R^576 | `model.py:150, 157–165, 224–225` | verified; state-dict shapes `vec_encoder.0.weight (64,18)`, `head.0.weight (256,576)` read from `g6_clean_dag_w30.pt`; `img_encoder = nn.Identity()` because `img_embed = 0` |
| (2.7) | head `W2 ReLU(W1 z + b1) + b2`, reshape 8×2 | `model.py:161–165, 226` | verified; `head.2.weight (16,256)`; printed `policy.head` = Linear(576,256) → ReLU → Linear(256,16) |
| (2.8) | temporal ensemble, `w_i = exp(−0.3 i)`, i = 0 newest, ≤ 8 plans, time-integrated windows | `policy/live_chunked.py` `EnsembleExecutor.__init__` (decay 0.3, max_plans 8), `.set_chunk` (`del self._plans[self.max_plans:]`), `.advance`, `chunk_window_degrees` | verified. Plan step `DEFAULT_PLAN_TICK_S = 0.021` (`policy/live.py:61`) → 8 × 0.021 = 0.168 s **by default; every g6 policy flight set `plan_tick_s = 0.0199` → 0.159 s** (manifests, 2026-10-07; text now says both). Output deg/s = degrees/dt. Ensemble is **opt-in**: `ensemble=False` default in `run_chunked_policy_control`, UI default off (`actuation/ui.py` `ensemble_var` default False, decay "0.3", max "8") |
| (2.9) | impact: `max(v over last 0.5 s) − v_t ≥ 50` | `actuation/speed_control.py` `_window_drop`, `decide` | verified (`IMPACT_LOSS 50.0`, `LOSS_WINDOW_S 0.5`) |
| (2.10) | chunk target = counts × 0.1253, ticks t+1…t+8 | `policy/chunks.py` `extract_chunks` | verified: `target_shift=1`, `stride=2`, `require_source="human"` on obs and all chunk ticks, `require_in_race`, `require_rmb` on chunk ticks, `max_gap_s=0.5`; `DEG_PER_COUNT = 0.1253` at `actuation/uinput_actuator.py:56`. Meta: `chunk_footprint_ticks 9` |
| (2.11) | Smooth L1 (Huber β=1), mean reduction | `scripts/gen5/train_policy_gen5.py` (`loss_fn = torch.nn.SmoothL1Loss()`, `loss = loss_fn(out, batch[-1])`) | verified; meta `loss: smooth_l1` on all 14 g6 checkpoints. Optional `smooth_weight * chunk_jerk(out)` (`policy/losses.py`); `smooth_weight` = 0.02 only on `g6_w30_smooth`, 0.0 or absent elsewhere (meta) |
| (2.12) | oversample: `T = max_s N_s/w_s`, `n_s = round(w_s T)`, repeat `pool * reps` + random remainder | `policy/training_gen5.py` `apply_mix` | verified; numbers reproduce: 58 534/0.7 = 83 620 → dagger 25 086; /0.6 = 97 557 → 39 023; /0.5 = 117 068 → 58 534 (meta `train_composition`) |
| (2.13) | RMSE over (N, H, 2); `amp_yaw = std(pred_yaw)/std(target_yaw)` | `policy/eval.py` `chunk_metrics` | verified |
| (2.14) | takeover share = mean of `takeover` over armed rows of `policy_full.jsonl` (fallback `policy.jsonl`) | `scripts/score_eval.py` `_load`, `score` (`takeover_pct = takeover_cmd.mean()*100`, `cmd = [d for d in sidecar if d.get("armed", True)]`) | verified; **row-weighted, not time-weighted** |
| (2.15) | yaw reversals/s: drop \|yaw\| < 2 °/s, count sign changes, divide by `t[-1] − t[0]`; commit = mean\|yaw\| / rev | `score_eval.py` `_reversals`, `score` (`YAW_DEADBAND = 2.0`) | verified. Note mean\|yaw\| is over all armed rows (incl. sub-deadband), reversal count only over super-deadband rows, duration over all rows |
| (2.16) | DP passage, strictly increasing ticks, min summed 2-D distance; approach index `searchsorted(passes, i, 'left')` | `scripts/ring_eval.py` `pass_dp`, `approach_index`, `gate`, `pass_greedy` (`CAPTURE_RADII` 10…60) | verified (code read; script **not run** — it reads episodes) |
| (2.17) | segment time `s_k = gt[p_k] − gt[p_{k−1}]`, `s_0 = race_time at p_0`; held ratio Σ flight / Σ ref over segments with no takeover tick | `ring_eval.py` `main` (lines ~1018–1034), `splits` | verified |
| (2.18) | per-segment mean distance to the reference polyline between ref passes k−1…k; median over segments, held vs takeover | `ring_eval.py` `_poly_dist`, `line_distance` | verified |
| (2.19) | share of control toward the ring (v1, offline) | **no script in the tree** | **[?]** (kept 2026-10-07; v1 checkpoints and the v1 holdout run are gone, text says «за записом … на той час») definition reconstructed from `docs/devlog.md:5940–5966` (gate on human \|yaw\| > 0.05 only, n = 624, "steering toward the ring"); sign conventions (+u right, +yaw right) from `ring_eval.py` docstring — the v1 computation itself cannot be re-run |

Onset categories in 2.6: `ring_eval.py` `pre_onset` — order glide-loss → speed-loss (`SPEED_LOSS 25`, 3 s) → behind (\|brg\| > 90, near if dCA < `CLOSE_YD 40`) → ahead-undetected (cur1 < 0.5) → wrong-side → unclassified. Verified. (`docs/METRICS.md` §12.1 lists the order without glide-loss — minor.)

## 2. Numbers and claims by section

### 2.1

| claim | source | status |
|---|---|---|
| capture via PipeWire / `xdg-desktop-portal`; X11 grab returns black frames on GNOME Wayland | `capture/base.py:5–8`, `capture/portal_grab.py:1–4` docstrings | verified (code docstring) |
| two threads, size-1 slot, latest plan wins; control thread at capture rate | `live_chunked.py` `run_chunked_policy_control` (`infer_loop`, `pending`, main loop) | verified |
| LMB = takeover: injection suspended, prediction continues, both recorded | `live_chunked.py` (`takeover = monitor.mouse_left`; `if not armed or takeover: dyaw, dpitch = 0`; `rec_action` human when `human_flying`) | verified |
| speed rule only consulted when armed and no takeover | `live_chunked.py` (`if speed_controller is not None and armed and not takeover`) | verified |
| `DEG_PER_COUNT` 0.1253 | `uinput_actuator.py:56` | verified |
| eight decisions D1–D8 and their rejected alternatives; "~10⁵ frames", "90 ms spike" | `PROJECT.md` §2.1 lines 104–180 | 2026-10-07: substance of all eight checked — D1 frozen ResNet18/DINOv2 + 124 313 clean frames; D2 threads; D3 learned steering + rule-based abilities; D4 tracker states; D5 actuator interface; D6 strip; D7 one `ticks.jsonl` row and one `policy.jsonl` row per tick on all 65 policy sessions; D8 `scripts/diagnostics/calibrate_input.py` (uinput) + `DEG_PER_COUNT`. **[?] kept, narrowed to the D2 "90 ms spike" rationale** — a design argument in the document, not a measurement in any artifact |
| D3 inversion: 19–39 vs 0–7 presses per race | `PROJECT.md` D3; `speed_control.py` docstring lines 7–12 ("Measured over 30 clean runs (2026-08-26): 0-7 presses per race in `run21`-`run31`, but 19-39 in `run1`-`run9`") | [?] kept, reworded «за вимірюванням на той час»: mvp runs deleted 2026-09-05. **Corrected "на тій самій трасі"** (from PROJECT.md "on the same course"): the code record compares run sets, and `data/course_plan.json` puts `run1`–`run9` and `run21`–`run31` on mostly different courses — contradiction 19 |
| tracker thresholds 0.3 s / 2 s / 10 s | `tracking/tracker.py` `Tracker.__init__` (`lost_after_ms 300`, `stalled_after_ms 2000`, `abort_after_ms 10000`) | verified; these are "Stage-0 placeholders" per its docstring |
| policy path bypasses tracker and pursuit | `PROJECT.md` §2 "Where the shipped agent departs"; `live_chunked.py` builds no `Tracker` | verified in code (no tracker in the chunked loop); `Tracker()` is instantiated in `actuation/ui.py:1048` (pursuit path) and `replay/scoring.py:167` |

### 2.2

| claim | source | status |
|---|---|---|
| 33 blocks 8×8, 264×8 px, MAGIC + CAL×16 + PAYLOAD×15 + CHECKSUM, 176 bits, 44 nibbles, 4 bits/channel | `src/mountnav/fields.py` (`BLOCK_PX 8`, `CAL_BLOCKS 16`, `PAYLOAD_BLOCKS 15`, `TOTAL_BLOCKS 33`, `PAYLOAD_BITS 176`, `PAYLOAD_NIBBLES 44`, `STRIP_WIDTH_PX 264`) | verified |
| checksum = Σ nibbles mod 4096; mismatch → no telemetry; `seq = −1` sentinel | `telemetry/decoder.py:155–160`; `recorder/writer.py:21` | verified |
| nearest-neighbour LUT from 16-level ramp | `decoder.py` `build_lut` | verified (function present; docstring) |
| strip cropped (top 8 rows) before writing; stored frame 1072 × 1920 | `recorder/session.py:263` `cropped = image[F.BLOCK_PX:]`; 1072 = 1080 − 8; frame size 1072 × 1920 × 3 = 6.17 MB from `PRACTICE_SOURCE` §5.4 | crop verified in code; 1072 × 1920 **verified 2026-10-07**: `frame_shape [1072, 1920, 3]` in all 103 g6 manifests, and `frames.bin` size = `n_frames` × 1072 × 1920 × 3 on all 103 |
| 11 fields with bits/scale/offset (Table 2.2) | `fields.py` `FIELDS` | verified; sum of bits = 176 |
| `ring_index` always 0 | addon `strip.lua:197` writes the constant `ring_index = 0` ("no addon API exposes checkpoint progress"); `ticks.jsonl` of all 114 episodes on disk | **verified 2026-10-07**: 0 on every one of 423 333 ticks (404 095 g6 + 19 238 pre-g6). Text reworded: the addon writes 0, rather than "the environment does not fill it" |
| `FIELDS_SHA` in manifest; `glide_speed` offset changed 0 → −20 | `fields.py:43–55` comment; `recorder/writer.py:61` | verified (code). The 3.14 % clamp figure was **removed from the text** (comment-only number) |
| action labels from `evdev` raw counts, converted ×0.1253 | `recorder/input_capture.py` (module named in `chunks.py` docstring), `chunks.py:108–110` | verified |
| `game_time` 32 bit, 1 ms → wraps after 2³² ms = 49.7 days; `seq` 16 bit wraps at 65 536 | `fields.py` scale 0.001, bits 32; `writer.py:46 SEQ_WRAP = 65536` | verified (arithmetic) |
| `race_time` resets every race | addon `strip.lua` `ReadRaceTime` (start time taken at the ongoing-aura rising edge; returns 0 the instant `in_race` goes false); `ticks.jsonl` | **verified 2026-10-07**: each of the 103 g6 sessions starts at `race_time` ≤ 2.96 s and drops to 0.0 exactly on the tick `in_race` goes false (101 sessions; eval19 and eval27 end still in race; `ruby_default_dag2` starts 461 ticks before the race at 0.0) |
| recorder format frozen 2026-09-08 | `docs/RECORDER_FREEZE.md:1–3`; git `9ec74ee` 2026-09-08 00:40 "Freeze the atlas episode format"; manifests | **verified 2026-10-07**: commit date; all 103 g6 manifests carry `fields_sha 2ab4bd9c968b` (added to the text) |
| detection join on `game_time` when every row has it, else `seq` | `training_gen5.py:765–867` (`by_game_time`, `game_time_key`) | verified |
| 38 clean-optimal sessions = 19 courses × {default, reverse} | detection-set meta `episodes` (38 `*_opt1`, 19 courses, 19/19 modes); `course_plan_atlas.json` (38 `clean-optimal` rows) | verified |
| 36 DAgger sessions on 18 courses; holdout course has none | detection-set meta (36 `*_dag*`, 18 courses, missing `wildStalom`); checkpoint meta `train_composition` dagger 36 episodes | verified |
| 29 eval flights | `data/episodes/g6_*_eval*` listing + manifests | **verified 2026-10-07**: 29 dirs (22 wildStalom, 4 Emberflow, 2 Vakthros, 1 Uktulut), all `kind live_policy`. (The detection set of 2026-09-18 lists 25 — eval26–29 flown later) |
| 22 distinct mounts in the 74 g6 plan rows | `data/course_plan_atlas.json` (rows with `run_hint` starting `g6_`) | verified. **Differs from the practice report's 26** — see contradictions |
| Table 2.3: 124 313 clean ticks | detection rows: 119 178 (36 train opt1) + 5 135 (2 holdout opt1) = 124 313, one row per tick | verified (corroborated through detection rows, not manifests) |
| Table 2.3: all other frames/ticks/operator ticks/flight times; 103 total; 43.7 Hz; 0 decode failures | manifests + `ticks.jsonl`, scan 2026-10-07 (§7.1) | **verified** — every cell reproduces exactly. **But the "frames" column is frames STORED after pruning, not recorded** (manifest `n_frames` = `frames_pruned.kept`; `frames.bin` size = `n_frames` × 1072 × 1920 × 3 on all 103). Text and column header corrected (§7.4) |
| pruning pads 10 (DAgger) / 30 (eval), ticks kept | manifests `frames_pruned.pad`; `scripts/prune_takeover_frames.py` (`--pad`, default 10) | **verified 2026-10-07**: pad 10 on all 36 DAgger, pad 30 on all 29 eval; `frames_pruned.original` = tick count on all 65 (ticks untouched); clean sessions unpruned |
| 25-ring route, default mode, marked on `g6_wildStalom_default_opt1`, with game_times | `data/courses_routes/wild_preserve_stalom/default/g6_wildStalom_default_opt1.json` (25 rings, `marked 2026-09-15`) | verified |
| holdout = 2 Stalom opt1 episodes; `course_overlap_train_holdout: []` | checkpoint meta `holdout_episodes`, `course_overlap_train_holdout` | verified for all 14 g6 checkpoints (holdout 2 529 chunks each) |
| holdout shares terrain with `wild_preserve_circuit` | `ticks.jsonl` x/y of the 2 Stalom opt1 vs the 2 Circuit opt1 sessions (§7.3) | **verified 2026-10-07**: 84.21 % of Stalom ticks < 200 yd from a Circuit tick, median 131 yd; min 0.41 yd default↔default, 0.00 yd reverse↔reverse. Numbers now in the text |
| detectors may have seen this course | `data/yolo/hybrid_weighted/images/train` file names; `data/course_plan.json` (run → course); weight mtimes; label-file order | **settled 2026-10-07** (§7.5): YOLO train contains 30 unique / 42 weighted frames of `run2` = `wild_preserve_stalom_advanced`; heads very likely too (no head manifest); `run22` (Stalom normal) is YOLO val only; ev2 flights post-date both detectors. Text rewritten |

### 2.3

| claim | source | status |
|---|---|---|
| `Detector` contract with HSV / DINO centroid / trained head / YOLO / Fallback implementations | `src/mountnav/perception/` (`baseline_cv.py`, `dino_head.py`, `trained_head.py`, `yolo_head.py`, `fallback.py`, `base.py`) | verified (files present) |
| four stages `Frame → Observation → Decision → Detection`, raw `Observation` | `perception_v2/` modules; `select.py` docstring "Pure — … re-run over recorded observations" | verified |
| operating point = `yolo_2class.pt` md5 2628146a… + `dino_head_current.pt` e122e013… + `dino_head_next.pt` 084d9fd7… | `data/detections/atlas/density_…/meta.json` `lineage`; `md5sum` of the files today | verified (all three match) |
| `yolo_2class.pt` = `best.pt` of `runs/detect/yolo_e40_weighted` | md5 of `weights/best.pt` = 2628146a… (last.pt differs) | verified |
| YOLO11n, 40 epochs, imgsz 960, batch 8, data `hybrid_weighted` | `runs/detect/yolo_e40_weighted/args.yaml` | verified |
| best epoch 23: mAP50 0.96116, mAP50-95 0.80751, P 0.96147, R 0.92424; last epoch 40: mAP50 0.93806, P 0.95115, R 0.89457 | `runs/detect/yolo_e40_weighted/results.csv` | verified. best.pt = epoch 23 because ultralytics fitness = 0.1·mAP50 + 0.9·mAP50-95 and epoch 23 also has the max mAP50-95 |
| DINOv2-small, heads MLP 384 → 64 → 1 | `dino_head.py:44 MODEL_NAME = "facebook/dinov2-small"`; head checkpoints `kind mlp, dim 384, hidden 64`, shapes (64,384),(1,64) | verified |
| patch grid 18 × 32 = 576 at 252 × 448 | `dino_head.py:46 DEFAULT_GRID_TARGET = (252, 448)`; 252/14 = 18, 448/14 = 32; `select.py` docstring "534 of 576 cells" | verified for the default; that the live/emit config uses the default was **not** traced through `perception_v2/observe.py` config — low risk |
| DINO rarely wrong-ring but invents more; YOLO misses part of next rings | `select.py` docstring; `docs/devlog.md:7766–7774` (2026-08-25) | **[?] kept, reworded** (§7.4): cannot be re-run — `scripts/perception/score.py` joins labels to observations through the episodes' `ticks.jsonl`, and every labelled episode (run*, ev2_*) is deleted. Text now gives the record's 0.5 % / 8.4 % and "DINO the only source on 41 % of next slots"; the "invents more" half was dropped — the same devlog entry says that comparison was at mismatched operating points and that at matched points the two are on one frontier. (The docstring's "YOLO misses 38 % of next" and the devlog's P(yolo|dino) next 48.0 % do not agree either.) |
| 1 241 labelled frames: 1 109 / 132; negatives 68 / 16; boxes 1 009 + 622 / 116 + 61 | counted in `data/yolo/hybrid_weighted/{images,labels}/{train,val}` | verified |
| validation split episode-disjoint: val = run4 (27) + run20 (79) + run22 (26) = 132, none in train | file-name prefixes in `data/yolo/hybrid_weighted/images/` | verified — **contradicts PRACTICE_SOURCE §6.1** (see §3) |
| negatives exist because blackout frames were mostly empty | `PRACTICE_SOURCE` §6.1/§6.3, devlog | **corrected 2026-10-07** — chronologically impossible: all 1 111 files of `data/yolo/hybrid_weighted/images` have mtime 2026-08-23 23:32, weights 2026-08-24 00:22, while the blackout-sampling work is devlog 2026-08-26 02:15. The 84 negatives are `boxes: []` ("no ring visible") frames of the two-class schema (`data/labels/hybrid/README.md`, devlog 2026-08-23). Text now says that |
| mAP50 measures per-frame presence, not temporal sustain or multi-ring disambiguation | definition of mAP (each image matched independently) | **corrected 2026-10-07**: half right. Temporal sustain — not measured, by definition. Multi-ring — with two classes mAP50 DOES score per frame whether the current/next class is on the right ring; what it does not see is whether the choice holds frame to frame. Text and conclusion 3 reworded |
| no unaided completion on detection alone | `policy.jsonl` of the 29 g6 eval flights | **replaced by a verified statement 2026-10-07**: with this detector in the loop no g6 eval flight was flown without takeover (min 184 takeover rows, eval17). The pre-g6 "detection alone" (pursuit) claim is not re-derivable and is no longer made |
| mAP definitions, COCO | standard; cited `[@lin2014]` | title-level citation |

### 2.4

| claim | source | status |
|---|---|---|
| 18 columns in this order | checkpoint meta `feature_spec.columns` (all 14 g6: 18 cols, history 1, except `g6_w30_lastuv` 20 cols, `g6_w30_hist4` history 4 → input_dim 72) | verified |
| equals `LIVE_BASELINE` | `features_v2.py` `MINIMAL + WITH_PASSAGE + LIVE_BASELINE` | verified |
| which columns are z-scored | `FeatureSpec.continuous_mask`, flags via `FLAG_LEAVES`/`is_*`, `Derived.continuous`; w30 `norm_mean/std` (0/1 at indices 2, 5, 7, 8, 13, 14, 15, 17) | verified |
| `@cur.log_age = log1p(age)`, `@cur.last_size = sqrt(w h)` held, `@cur.seen` monotone, `@facing_delta:0.50` signed path sum over 0.5 s, `@glide_decel = log1p(max(0, −rate))` with transition masking, `@boost` rate > 14 | `features_v2.py` `LogSinceSeen`, `LastSize`, `EverSeen`, `FacingDelta`, `GlideDecel`, `_GlideBase`, `Boost.THRESHOLD = 14.0` | verified |
| `FeatureBuilder` same path offline/live | `features_v2.py` `FeatureBuilder` docstring; `live_v2.py` uses `features_v2` | verified (docstring + import) |
| facing_rate held through straight segments, deliberately kept | `FacingRate` docstring | verified (code); the 23.5 % figure and the 61 % ablation figure were **removed** from the text |
| τ = 0.30 s is a time constant; e⁻¹ at 0.30 s; < 0.01 after τ·ln100 = 1.38 s | arithmetic; `training_gen5.py` `RECENCY_SETTLE_TAUS = log(100)` comment "At tau 0.30 that is 1.38 s" | verified |
| τ "NOT measured yet; nothing here justifies a particular value" | `Recency` docstring | verified (code) |
| `--tau` default 0.30, `--gate-alpha` default 0.1, `--gate sliding`, `--img-embed 0`, `--freeze-backbone` True | `train_policy_gen5.py` `build_parser` | verified |
| trainer refuses if a gate column leaves [0,1] | `train_policy_gen5.py` ("gate column … left [0,1] after normalization"); `training_v2.gate_columns` refuses z-scored gate columns | verified |
| ResNet18 ImageNet weights, frozen; input 144 × 256; ImageNet mean/std | `model.py:37–39, 166–168`; `dataset.py:29 DEFAULT_INPUT_HW`, `preprocess_frame` | verified |
| BN kept in eval while frozen | `model.py` `HybridPolicy.train` | verified |
| `img_embed = 0` → `nn.Identity`, full 512 | `model.py:157–160` | verified |
| all 14 g6 checkpoints: sliding, α 0.1, τ 0.3, cols [14,15], frozen | meta + top-level keys of every `.pt` | verified |
| 11 329 552 params, 153 040 trainable (backbone 11 176 512) | `load_policy(...).parameters()` | verified |
| Table 2.6 values of g and m | m = 1 − 0.9·exp(−Δτ/0.3): 0.10, 0.238, 0.355, 0.550 (at 0.208 s), 0.669, 0.878, 0.968, 0.991 | verified (computed) |
| half-range at τ ln2 = 0.21 s | arithmetic | verified |
| gate stats on g6 clean frames: 119 178 frames / 36 sessions; any 77.1 %, cur 72.5 %, next 20.7 %; mean m 0.181, median 0.10; m ≤ 0.15 77.7 %; m ≥ 0.5 8.9 %; m ≥ 0.9 1.6 %; holdout 5 135 frames, mean 0.178, m ≥ 0.5 8.5 % | computed today from detection rows (script below) | verified — **caveat**: over all detection rows of the opt1 sessions (incl. ~0.3 % pre-race rows), not over the chunk-observation ticks the trainer uses; clock = `t_capture` from the rows, which equals `t_tick` |
| image branch gets gradient mostly from lost-target frames | follows from (2.5) (multiplier scales forward and backward); `model.py` forward docstring states it | verified (mechanism); the docstring's "~13 %" was **not** used (it describes the old hard gate) |
| v1 dose-response 92.6 / 83.3 / 79.2 / 75.5 %, human 86.9 % | `docs/devlog.md:5997–6001` (entry 2026-08-24); v1 checkpoints absent from `data/models` (searched `*perclass*`: none) | **as recorded** — stated in text as "зафіксоване в журналі розробки від 24.08.2026 … як зафіксоване на той час" |
| "the image is an absolute position fix; the net recalls the course" | `docs/devlog.md:5975–5993` | interpretation, attributed; causal-confusion link cited at title level `[@dehaan2019]` |
| retracted 1.068 → 0.891 RMSE | `docs/devlog.md:6359` retraction | **not quoted**, per REVIEW §4 |
| no g6 checkpoint without image branch | listing of `data/models/atlas/policies/` (14 files, all `kind hybrid`) | verified |
| plan step 0.021 s; plan span 0.168 s | `policy/live.py:61` | verified |
| ensemble window "exceeds typical spurious deviation" | `actuation/ui.py:335–339` comment (≈80 ms, p90 175 ms) | the numbers were **removed** from the text; the qualitative statement rests on that comment — still unverified, unmarked in text (not in the 22). Window value corrected to 0.159 s as flown. **Flag for the owner** |
| speed rule: thresholds in Table 2.7 | `speed_control.py:62–146` constants and `SpeedControlConfig` | verified: `SLOW_SPEED 35`, `SLOW_CLEAR_SPEED 45`, `SLOW_REARM_S 8.0`, `FALL_SPEED 20`, `ESCALATE_AFTER 2`, `RECHARGE_BELOW 3.0`, `min_charges 2.0`, `IMPACT_LOSS 50`, `LOSS_WINDOW_S 0.5`, `GROUND_HOLD_S 0.5`, `IMPACT_HOLD_S 1.0`, `COOLDOWN_S 1.5`, `ground_cooldown_s 1.5` (13th) |
| behaviours and order of checks; GROUNDED bypasses impact hold + general cooldown, own ground cooldown; RECHARGE not gated on min_charges; escalation surge → whirl after 2 unrecovered; SLOW disarms and rearms at ≥ 45 or 8 s | `SpeedController.decide`, `_rescue_ability`, `_fire`, `_wants_recharge` | verified |
| abilities map: surge "1", ascent "2", whirl "3", brake "4" (recharge = vigor-regen key) | `actuation/live_input.py` `PRESS_ABILITY`; `speed_control.py:102` comment "vigor-regen key" | verified |
| 46.0 s / 41.2 % anecdote | `speed_control.py:65–72` comment | **removed** from the text (kept qualitative) |

### 2.5

| claim | source | status |
|---|---|---|
| normalisation stats fitted on training ticks, stored in meta | `features_v2.normalize_stats`, `training_gen5.fit_normalization`, meta `norm_mean/norm_std` | verified |
| Adam, lr 3e-4, wd 1e-4, 8 epochs, batch 64, seed 0, drop_last | `train_policy_gen5.py` (optimizer, DataLoader), meta | verified |
| OpenCV `INTER_AREA` resize | `dataset.py:35` | verified |
| training script = `scripts/gen5/train_policy_gen5.py` | inferred: meta has no script field; only this script writes `mix_mode` / `exact_state_filter` at commits 4671d15, 3f1f91c, 0163071, bde0ee5 (`git show <c>:<path> \| grep -c mix_mode` → 2 for gen5, 0 for `train_policy_v2.py`) | verified as inference; **note** `git_sha` in meta is `…+dirty` for 13 of 14 (only `g6_baseline` clean, 4671d15) |
| composition guard; refuses course overlap unless `--allow-holdout-course` | `train_policy_gen5.py:420–445`; docstring | verified |
| HG-DAgger correspondence | design reading; `[@kelly2019]` title-level | claim of correspondence, not of measured equivalence |
| DAgger recording protocol (intervene deliberately, manufacture loss states) | `docs/DAGGER_PROTOCOL.md` "Recording rules" (read 2026-10-07: "Intervene deliberately and often — far more than an eval run", "Manufacture ring-loss states on purpose"); `ticks.jsonl` | **verified 2026-10-07** as the protocol's content; adherence corroborated: operator ticks 29 172 / 147 274 = 19.8 % in DAgger vs 12 813 / 132 508 = 9.7 % in eval (added to text) |
| exact-state filter; recency settle 1.38 s | `training_gen5.py` `exact_state_mask`, `memory_requirements`, `RECENCY_SETTLE_TAUS` | verified |
| Table 2.8 chunk counts and factors | meta `train_composition`, `mix_delivered`, `n_train_chunks` | verified: 6 315 available; 25 086 / 6 315 = 3.97; 39 023 / 6 315 = 6.18; 58 534 / 6 315 = 9.27; 6 315 / 64 849 = 9.74 % |
| same holdout 2 529 chunks, same 36 clean sessions / 18 courses | meta | verified |
| `g6_clean_dag_w30` current reference | `docs/ACTIVE_STAGE.md` (owner, 2026-09-17) | document, stated without marker — owner decision, not a measurement |
| `g6_clean_retrain` same holdout metrics as `g6_baseline` | meta: rmse 0.7258 / rmse_yaw 0.8086 / amp_yaw 0.6193 for both | verified at the metric level; the "126/126 tensors identical" claim (PRACTICE_SOURCE §7.1) was **not** re-run and not stated |
| baselines zero / repeat_prev / train_mean | `policy/eval.py`; meta `holdout_metrics` | verified |

### 2.6

| claim | source | status |
|---|---|---|
| `ring_index` always 0; completion not recorded structurally | see 2.2 row | **verified 2026-10-07** (`ring_index`); completion-not-structural follows from the field list (Table 2.2) |
| takeover share is row-weighted | `score_eval.py` `score` | verified |
| eval17 time-weighted 6.14 % vs 4.8 % | `PRACTICE_SOURCE` §7.3 | **not used in text** (only the row-weighting fact) |
| amplitude/stability gameable, ratio not | `docs/METRICS.md` §2; `score_eval.py:346` | **corrected 2026-10-07**: the code itself returns `commit = inf` when the reversal rate is 0, so a one-sided stream with no reversals games the ratio to infinity. Text now says the ratio resists each one-sided strategy but is not manipulation-proof |
| sanity gate: reference must pass all 25 at exact game_times | `ring_eval.py` `gate`, `main` | verified (code) |
| g6 holdout: repeat_prev 0.6876; best policy 0.7258; zero 0.9028 | meta `holdout_metrics` (identical holdout for all 14) | verified; min policy rmse over 14 = 0.7258 > 0.6876 |
| RMSE series 0.7258, 0.7390, 0.7659, 0.7980, 0.8161; amp_yaw 0.619, 0.624, 0.697, 0.783, 0.830 | meta | verified |
| pitch RMSE w30–w50 0.6695–0.7067 vs zero 0.6490 | meta `rmse_pitch` | verified |
| takeover onsets 24 → 17 over the series | `scripts/ring_eval.py` run 2026-10-07 on all 22 Stalom eval flights (§7.6) | **re-derived and corrected**: 24 (eval1+2) → 23 (eval7+8) → 19 (eval9+10) → 17 (eval17+18) reproduces, but w40 never flew, the pairs come from three sessions with different rescue rules, and the 2026-09-18 same-protocol `w30` pair (eval20+21) gives **27**. Text now says the monotone series is not separated from operator protocol |
| 48.0 / 43.5 / 12.8 %, 3.8× (pre-g6, Aug 2026) | `docs/METRICS.md` §4(a); `docs/devlog.md:11896` | [?] kept, text now says «за записом на той час»: those flights are not in `data/episodes` (only `dag_*`, `g5_*`, `apex960` survive pre-g6) |
| g6 rescue regime roughly doubled race time between sessions | `ticks.jsonl` `race_time` at race end; `FLIGHT_CARDS.md` 2026-09-16 and 2026-09-18 cards | **corrected 2026-10-07**: eval1–6 73.7–91.2 s, eval7–10 100.1–142.8 s (mean ×1.57, not ×2); models differ between the sessions, and the same-protocol `w30` control eval20/21 flew 141.3 / 113.6 s, so the rise is not attributable to the rescue regime alone. Text gives the ranges and that caveat |
| 1.8 % best ever on a failed g3 flight (`g3_h4_rearm_wild`) | `docs/METRICS.md` §4(b) | [?] kept + «за записом на той час»: episode not on disk. Consistent with g6: the lowest g6 eval takeover is 4.78 % (eval28) |
| 26.44 % vs 1.84 %, 14× on the same flight | `docs/METRICS.md` §3; `docs/RECORDER_FREEZE.md` "Why a freeze" | [?] kept + «за записом на той час»: episode not on disk |
| `policy_full.jsonl` preferred source | `score_eval.py` `_load` | verified; **but no g6 session has a `policy_full.jsonl`** (only the 7 `dag_*` legacy dirs do) — g6 scores come from `policy.jsonl`, which is the full log (rows = ticks, no `compacted_from` in any g6 manifest). Text no longer says "only from `policy_full.jsonl`" (§7.4) |

### 2.7

Conclusions restate verified numbers only (0.9612; α 0.10, τ 0.30 s, 0.21 s,
1.38 s; mean multiplier 0.181 and 8.9 %; 0 / 9.74 / 30 / 40 / 50 %; 14 models
vs repeat_prev). Conclusion 2's dataset counts (38, 19, 36, 18, 25 rings) are
verified. 2026-10-07: conclusion 2 now says the holdout has no episode in the
*policies'* training sets (the YOLO train split has 30 frames of the same
course in advanced mode, §7.5); conclusion 3 says «сталості вибору серед
кількох воріт» instead of «розрізнення кількох воріт». No `[?]` in the conclusions.

## 3. Gate-statistics computation (reproducible)

Run from this tree with `.venv/bin/python -u` (read-only; touches only
`data/detections/atlas/density_lb050_p098_pk050_cur020_nex040/<ep>/detections.jsonl`):

```python
import json, math, glob, os, numpy as np
root = "data/detections/atlas/density_lb050_p098_pk050_cur020_nex040"
TAU, ALPHA = 0.30, 0.10
def stats(names):
    ms, n, pa = [], 0, 0
    for name in names:
        rows = sorted((json.loads(l) for l in open(f"{root}/{name}/detections.jsonl") if l.strip()),
                      key=lambda r: r["t_capture"])
        last = {"current": None, "next": None}
        for r in rows:
            if r["seq"] < 0: continue
            t = r["t_capture"]; pres = {c["cls"]: bool(c.get("present")) for c in r.get("classes") or []}
            rec = []
            for cls in ("current", "next"):
                if pres.get(cls): last[cls] = t; rec.append(1.0)
                elif last[cls] is None: rec.append(0.0)
                else: rec.append(math.exp(-max(t - last[cls], 0) / TAU))
            ms.append(1 - (1 - ALPHA) * max(rec)); n += 1; pa += any(pres.values())
    ms = np.array(ms); return n, pa / n, ms.mean(), np.median(ms), (ms <= .15).mean(), (ms >= .5).mean(), (ms >= .9).mean()
eps = sorted(os.path.basename(p) for p in glob.glob(f"{root}/g6_*_opt1"))
print(stats([e for e in eps if "wildStalom" not in e]), stats([e for e in eps if "wildStalom" in e]))
```

Output 2026-10-06: train (36 sessions) n = 119 178, any-present 0.7708,
cur 0.7251, next 0.2069, mean m 0.1813, median 0.10, m ≤ 0.15 0.7768,
m ≥ 0.5 0.0885, m ≥ 0.9 0.0163; holdout (2) n = 5 135, mean m 0.1784,
m ≥ 0.5 0.0845, m ≥ 0.9 0.0086.

## 4. Contradictions found (documents vs code/artifacts) — reported, not fixed

1. **`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md` §2.5, head width.**
   Says «576 → 256 → ReLU → 256 → `horizon × 2`». Code and checkpoint:
   Linear(576, 256) → ReLU → Linear(256, 16) — one hidden layer, no second
   256. (`04_звіт_v2.md` §3.4 has it right.)
2. **Same §2.5, units.** Says «передбачення мережі виражені у градусах за
   секунду», while the same section and the code say degrees **per tick**
   (`chunks.py` `ChunkSample.target`). Degrees per second exist only after the
   executor (`advance` returns degrees/dt) and in the sidecar
   (`predicted_deg_s`).
3. **`PRACTICE_SOURCE.md` §4.4(b)** — `img_embed = 0` as "pixel branch
   removed". Wrong; §3.6 of the same file is right (known; restated for
   completeness).
4. **`PRACTICE_SOURCE.md` §6.1** — «The split is by frame, not by episode, in
   `hybrid_weighted`». Wrong: the 132 validation frames come from `run4`,
   `run20`, `run22` only, and none of those runs has a training frame.
   `docs/METRICS.md` §9 ("episode-disjoint holdout, run20/run4/run22") is
   right. The `[?]` on that split can be dropped everywhere — the 0.9612 is
   an episode-disjoint number.
5. **`04_звіт_v2.md` §4.1 and `PRACTICE_SOURCE.md` §6.2** — «mAP50 = 0,9612,
   точність 0,951, повнота 0,895». The precision/recall are the **last
   epoch's** (40); the shipped weights are `best.pt` = epoch 23, whose P/R are
   0.961 / 0.924 and whose mAP50 is the 0.9612. Mixed-epoch reporting.
6. **`PRACTICE_SOURCE.md` §4.2 / devlog 2026-08-21** — "MlpHead tried, not
   adopted". True for the mvp single-class head, but the operating-point
   two-class heads `dino_head_current.pt` / `dino_head_next.pt` are `kind:
   mlp` (384 → 64 → 1), and `scripts/hybrid/train_dino_heads.py` defaults to
   `--kind mlp`. A reader of §4.2 would conclude the shipped heads are linear.
7. **`speed_control.py` module docstring and `PRACTICE_SOURCE.md` §3.8** —
   "Only `ascent` and `surge` are ever emitted: no path produces `whirl` or
   `brake`". False in the code (`_rescue_ability` → `whirl`; RECHARGE →
   `brake`). `docs/SPEED_RULE_CHEATSHEET.md` already says so. The docstring's
   2.42 presses/race and fires/race table predate escalation/recharge. Also:
   PROJECT.md D3 says "four-rule", the code has five behaviours; PRACTICE_SOURCE
   says "twelve thresholds", the config has thirteen (`ground_cooldown_s`).
8. **`docs/METRICS.md` §2** — `slow_glide_pct` "below 35 speed". Code:
   `score_eval.py` `SLOW_SPEED = 40.0`.
9. **`docs/FLIGHT_CARDS.md` 2026-09-10 leak check** — "hybrid detectors …
   trained on 64 labelled Stalom frames (`ev2_facbase_wild`, `ev2_facing_wild`,
   `run22`)". 22 + 17 + 25 = 64 matches the counts in
   `data/labels/hybrid/ring_bboxes.json`, but the YOLO operating point's
   training split (`data/yolo/hybrid_weighted/images/train`) contains no
   `ev2_*` frame and no `run22` frame (`run22` is in val). The DINO head files
   (mtime 2026-08-23 22:10) look older than the ev2 flights. So the leak claim
   is at least not established for YOLO; for the heads it needs the head
   training manifest. (Which course each `runN` is was not checked.)
   **Settled 2026-10-07 (§7.5):** the card names the wrong episodes. ev2_* were
   flown 2026-08-25, after both detectors (heads 08-23 22:10, YOLO 08-24
   00:22); `run22` is YOLO val. The real exposure is `run2` =
   `wild_preserve_stalom_advanced` (`data/course_plan.json`): 30 unique / 42
   weighted frames in the YOLO train split, and very likely in the heads'
   training (no head manifest; heads train on all labels minus run4/20/22, and
   `run2` labels sit early in `ring_bboxes.json`). `docs/devlog.md:13788`
   already notes the 35 `run2` rows; the flight card omits them.
10. **`model.py` `HybridPolicy.forward` docstring** — still describes the hard
    gate ("zeroed on frames that HAVE a current detection", "~13 % of the
    set") and still states the retracted 0.891 vs 1.068 as fact. For g6 the
    gate is sliding; the multiplier is ≥ 0.5 on 8.9 % of clean frames.
11. **`PROJECT.md` D2** — "Control loop at fixed 60 Hz". The chunked loop's
    control thread runs at capture rate; `DEFAULT_PLAN_TICK_S = 0.021` assumes
    ~47 fps; recorded rate is 43.7 Hz (verified 2026-10-07; 44.6 Hz on clean
    demonstrations). And the flights did not use 0.021 either: every g6
    policy flight set `plan_tick_s = 0.0199` — see contradiction 20.
12. **`telemetry/decoder.py` module docstring** — "[PAYLOAD x12]"; the layout
    is 15 payload blocks (`fields.py PAYLOAD_BLOCKS = 15`).
13. **Mount count.** `04_звіт_v2.md` §1.3/§3.2 and `PRACTICE_SOURCE.md` §5.1:
    26 mounts in the g6 recordings. 26 is over all 84 plan rows (incl. 6
    legacy `dag_*`, 3 archived, 1 takeover); the 74 g6 rows have 22; the 38
    clean-optimal rows have 17. Eval flights are not in the plan, so their
    mounts are unknown from here.
14. **Detection-set episode count vs eval count.** The g6 detection set lists
    25 eval episodes (written 2026-09-18 11:25); the practice report says 29.
    Not a contradiction (eval26–29 later) but chapter 3 must say which set
    each eval number comes from.
15. **`PLAN.md` 2.6** says "share of *time* under operator takeover"; the
    metric is tick(row)-weighted. Text follows the code.
16. **Chapter 1 draft (1.1)** indexes the plan from â_t (k = 0…H−1); the
    training targets are ticks t+1…t+8 (`target_shift = 1`). Chapter 2 says so
    explicitly; the chapter-1 author may want to align (1.1).

17. **Generation label of the dose-response (coordinator correction,
    verified).** The 92.6 → 83.3 → 79.2 → 75.5 % models (`policy_vector_perclass`,
    `policy_hybrid_perclass*`, trained 2026-08-24, devlog entry at line 5856)
    are generation **v1**: `docs/deprecated/models/RETIRED_POLICIES.md` lists
    `policy_*` as v1 and `g2_*` (from 2026-08-26) as gen2/v2; `PROJECT.md`
    ~line 954 says the same. `04_звіт_v2.md` §3.3 («покоління gen2, серпень»),
    `review/REVIEW_2026-09-24.md` §4 («покоління gen2»), the coordinator's
    original brief, and the chapter-1 draft (1.6, «на моделях покоління gen2»)
    all label it gen2. Chapter 2 now says **v1** throughout. The retracted
    1.068 / 0.891 comparison is the same v1 entry.

18. **`PRACTICE_SOURCE.md` §5.0, caution 1** — «`n_frames` is what was
    **recorded**, not what is still on disk». The reverse: the pruning script
    rewrites `n_frames` to the kept count (`n_frames` = `frames_pruned.kept`
    on all 65 pruned sessions; `frames.bin` size = `n_frames` × 6 174 720 B on
    all 103). Recorded frames = ticks (147 274 DAgger, 132 508 eval). The
    chapter had followed the practice source («це записана кількість») and is
    corrected. The table's numbers themselves were right.
19. **`PROJECT.md` D3** — "19–39 presses per race in the early runs against
    0–7 in the late ones **on the same course**". The code record
    (`speed_control.py` docstring) compares `run1`–`run9` with
    `run21`–`run31`, which `data/course_plan.json` puts on mostly different
    courses (and different sections: optimal/dirty vs clean). The chapter no
    longer says «на тій самій трасі».
20. **Plan step.** `policy/live.py` sets `DEFAULT_PLAN_TICK_S = 0.021`
    ("~21ms at the recorder's ~47fps"); every g6 policy session (65 of 65)
    flew `plan_tick_s = 0.0199`; the clean demonstrations the chunk steps were
    learned from were recorded at 44.6 Hz, i.e. ~0.0224 s per tick. So each
    planned step was executed in ~11 % less time than the tick it was
    learned on (commanded deg/s ~12 % above the demonstrated rate). Not
    stated in any document read. The chapter now gives 0.0199 / 0.159 s as
    flown; whether the mismatch matters is for chapter 3 / the owner.
21. **`04_звіт_v2.md` §5 limitation 1** — «мінімальна відстань між ними 0,4
    ярда». True for default ↔ default only (0.41 yd); reverse ↔ reverse is
    0.00 yd at the telemetry's 0.01 yd resolution (49 Stalom ticks within 1 yd
    of a Circuit tick). The 84.2 % reproduces exactly (both Stalom opt1 vs
    both Circuit opt1, all ticks).
22. **`FLIGHT_CARDS.md` 2026-09-16 / `PRACTICE_SOURCE.md` §7.2** — "race
    time roughly doubled" for eval7–10. Measured: 73.7–91.2 s → 100.1–142.8
    s, mean 80.8 → 127.0 s (×1.57). And the 2026-09-18 same-rule control
    (eval20/21, `w30`) flew 141.3 / 113.6 s — it did not return to 73–91 s,
    so the rise is not shown to be the rescue regime.
23. **`docs/METRICS.md` §2** — "amplitude and stability are each
    individually gameable, their ratio is not". `score_eval.py:346` returns
    `commit = inf` when the reversal rate is 0, i.e. a stream with no
    reversals maximises the ratio.
24. **`select.py` docstring vs `docs/devlog.md:7766–7774`** (same 2026-08-25
    measurement). Docstring: DINO "invents rings three times as often" and
    "YOLO misses 38 % of `next` rings that DINO finds". Devlog: invention
    YOLO 19–22 % vs DINO 60–67 % but "at MATCHED operating points the two are
    on the same frontier; the earlier 'DINO lies 3x more' compared DINO at
    0.96 against YOLO at 0.25"; P(yolo|dino) next = 48.0 % (YOLO misses 52 %,
    not 38 %). The chapter now uses only the wrong-ring figures and the
    devlog's 41 % "DINO the only source", under [?].
25. **`PRACTICE_SOURCE.md` §6.1 item 2 / `04_звіт_v2.md`** — the 6.1 %
    deliberate negatives "exist because of the blackout finding (§6.3)".
    Chronologically impossible for the operating-point set: its images are
    dated 2026-08-23 23:32 and `yolo_2class.pt` 2026-08-24 00:22; the
    blackout-targeted labelling is devlog 2026-08-26 02:15. The negatives are
    the two-class schema's explicit `boxes: []` frames (devlog 2026-08-23
    "Dataset assessment … two-class labelling").
26. **`docs/METRICS.md` / chapter 2 draft** — takeover share "only from
    `policy_full.jsonl`". No g6 session has that file; `score_eval.py` falls
    back to `policy.jsonl`, which on g6 is the full uncompacted log (rows =
    ticks on all 65 policy sessions, no `compacted_from` in any g6 manifest).
    Text reworded to «повний журнал команд».

Not contradictions but worth a line: the recency τ = 0.30 is documented in
code as **chosen, not measured** — neither the registration text nor the
practice report says so; the speed-rule docstring's own measured numbers
(2.42 presses/race etc.) were taken on mvp-era runs that no longer exist.

## 5. `[?]` left in the text, and why

**2026-10-07: 22 → 7.** Of the original 22: **7 resolved** (re-derived,
matched, marker removed), **8 corrected** (re-derived, differed, text changed
— old → new in §7.4), **7 left** (cannot be re-derived):

| left in | claim | why it stays |
|---|---|---|
| 2.1 | the D2 rationale "one 90 ms spike puts the agent into terrain" (marker now narrowed to it; the substance of D1–D8 is checked) | a design argument in `PROJECT.md`, not a measurement any artifact holds |
| 2.1 | D3: 19–39 vs 0–7 presses per race | mvp runs `run1`–`run31` deleted 2026-09-05; text says «за вимірюванням на той час» |
| 2.3 | DINO 0.5 % vs YOLO 8.4 % wrong-ring; DINO the only source on 41 % of next slots | labelled episodes (run*, ev2_*) deleted; `score.py` cannot join labels to observations without their `ticks.jsonl`; text says «за вимірюванням на той час» |
| 2.6 | (2.19) definition of the v1 toward-target share | v1 checkpoints and the v1 holdout run gone, no script; «за записом … на той час» |
| 2.6 | 48.0 / 43.5 → 12.8 %, 3.8× (pre-g6) | flights not on disk; «за записом на той час» |
| 2.6 | 1.8 % on `g3_h4_rearm_wild` | episode not on disk; «за записом на той час» |
| 2.6 | 26.44 % vs 1.84 %, 14× | same episode; «за записом на той час» |

The two unmarked document claims are now **verified**: pruning pads 10/30
(manifests `frames_pruned.pad`), `race_time` resets every race (`strip.lua`
`ReadRaceTime` + ticks). One qualitative claim remains unmarked on a code
comment only: the ensemble window "exceeds the typical duration of spurious
control deviations" (`actuation/ui.py:335–339`, ≈80 ms / p90 175 ms) — flag.

Placeholders: `[[ОЧІКУЄ: …]]` (gate ablation, 2.4) stays. `[[ВЛАСНИК: …]]`
(execution mode) **replaced** by the verified statement (§7.2).

## 6. Open questions for the owner

1. ~~Execution mode of the g6 eval flights~~ — **answered 2026-10-07 from the
   manifests and sidecars**: all 29 (and all 36 DAgger) chunked + ensemble,
   decay 0.3, ≤ 8 plans, plan step 0.0199 s (§7.2).
2. ~~Table 2.3~~ — **re-read 2026-10-07**; every cell reproduces; the frames
   column is "stored", not "recorded" (contradiction 18).
3. **Gate ablation** (no image branch; α sweep) for 3.5 — the `[[ОЧІКУЄ]]`
   in 2.4 depends on it.
4. **Training script provenance.** Confirm `scripts/gen5/train_policy_gen5.py`
   trained every g6 checkpoint; 13 of 14 were trained from a dirty working
   tree (`git_sha …+dirty`), so the committed code is not guaranteed to be
   byte-identical to what ran. (All 65 g6 policy sessions were also flown
   from dirty trees: `4671d15+dirty`, `3f1f91c+dirty`, `bde0ee5+dirty`.)
5. **Mounts: 22 or 26?** Decide which figure the intro / chapter 1 use; 22 is
   the g6 plan rows.
6. **The leak claim in `FLIGHT_CARDS.md`** (contradiction 9) — settled for
   YOLO (`run2`, Stalom advanced, 30 frames in train). For the DINO heads no
   training manifest exists; the text says "very likely". If the owner
   remembers when `run2` was labelled relative to 2026-08-23 22:10, that
   would close it.
7. **Length.** Running text is ≈ 5 500 words including the «де …» symbol
   paragraphs (≈ 4 300 without them), plus 9 tables, 19 formulas, 6 figures —
   likely 24–27 pages against the plan's 18–22 (template allows up to 25).
   The 2026-10-07 pass added ≈ 400 words (verification detail). Cheapest cuts
   if needed: Table 2.1 → 3.2 (architecture), Table 2.9 (it restates 2.6), the
   speed-rule detail → 3.2.
8. **v1 dose-response appears in 1.6, 2.4 and (planned) 3.5.** Keep it in
   all three, or cite it once and refer back?
9. **Plan step 0.0199 s vs ~0.0224 s demonstrated ticks** (contradiction 20)
   — intended? Chapter 3 should at least state it.
10. **Onsets 24 → 23 → 19 → 17** are three sessions with different rescue
    rules; the same-rule `w30` pair gives 27. Chapter 3.6 should not present
    the monotone series without that.

## 7. Verification pass 2026-10-07 — method, results, old → new

Everything read-only. Files read under `data/episodes/*/`: `manifest.json`,
`ticks.jsonl`, `policy.jsonl` / `policy_full.jsonl` (streamed line by line);
`frames.bin` was never opened (only `os.stat` sizes). Own scripts and outputs
in the session scratchpad `…/scratchpad/ch2v/` (`scan.py`, `racetime.py`,
`scan.json`, `xy.json`, `ring_eval_all22.txt`, `exec_table.md`,
`EXECUTOR_MODE.md`). One project script was run: `scripts/ring_eval.py`
(read code first: it writes only with `--dump-ticks`, never opens
`frames.bin` except under `--offline`, which was not passed; stdout captured
to the scratchpad).

### 7.1 Table 2.3, recomputed (scan of all 114 episode dirs)

Frames = manifest `n_frames`; ticks = `ticks.jsonl` lines; operator =
`action.source == "human"`; time = span of `telem.game_time`.

| set | sessions | n_frames | ticks | human | span | Hz | decode_failures |
|---|---|---|---|---|---|---|---|
| clean (`g6_*_opt1`) | 38 | 124 313 | 124 313 | 124 103 | 2 785.4 s = 46 m 25 s | 44.63 | 0 |
| DAgger (`g6_*_dag*`) | 36 | 43 375 | 147 274 | 29 172 | 3 342.3 s = 55 m 42 s | 44.06 | 0 |
| eval (`g6_*_eval*`) | 29 | 30 819 | 132 508 | 12 813 | 3 124.7 s = 52 m 05 s | 42.41 | 0 |
| **g6** | **103** | **198 507** | **404 095** | **166 088** | 9 252.4 s = 2 h 34 m 12 s | **43.67** | 0 |
| pre-g6 | 11 | 19 238 | 19 238 | 16 636 | 794.2 s | 24.2 | 0 |

Also: manifest `n_ticks` = ticks on every pruned session; no tick with
`seq < 0`; `game_time` monotone on all 114; `ring_index` = 0 on all 423 333
ticks; 402 866 of 404 095 g6 ticks in race. `frames_pruned`: DAgger
original 147 274 → kept 43 375 (pad 10, 36/36); eval 132 508 → 30 819
(pad 30, 29/29).

### 7.2 Execution mode, per eval flight

Source: manifest fields written by `actuation/ui.py` (`manifest_extra`,
~lines 1144–1149: ensemble fields are `None` when the ensemble is off) and
the per-row `n_active_plans` of `policy.jsonl`, logged as
`getattr(executor, "n_active", 1)` (`live_chunked.py:589`; `ChunkExecutor`
has no `n_active`, so a non-ensemble flight logs a constant 1). All 29: no
`policy_full.jsonl`; `policy.jsonl` rows = ticks.

| flight | policy | git_sha | execution | temporal_ensemble | decay | max_plans | plan_tick_s | latency_comp | n_active_plans min–max | ticks = policy rows |
|---|---|---|---|---|---|---|---|---|---|---|
| `g6_wildStalom_default_eval1` | `g6_baseline` | 4671d15 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3286 = 3286 |
| `g6_wildStalom_default_eval2` | `g6_baseline` | 4671d15 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3993 = 3993 |
| `g6_wildStalom_default_eval3` | `g6_default_only` | 4671d15 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3244 = 3244 |
| `g6_wildStalom_default_eval4` | `g6_reverse_only` | 4671d15 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3242 = 3242 |
| `g6_wildStalom_default_eval5` | `g6_default_only` | 4671d15 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3149 = 3149 |
| `g6_wildStalom_default_eval6` | `g6_reverse_only` | 4671d15 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3801 = 3801 |
| `g6_wildStalom_default_eval7` | `g6_clean_dag` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 6019 = 6019 |
| `g6_wildStalom_default_eval8` | `g6_clean_dag` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4391 = 4391 |
| `g6_wildStalom_default_eval9` | `g6_clean_dag_w30` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 1–7 | 5654 = 5654 |
| `g6_wildStalom_default_eval10` | `g6_clean_dag_w30` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5623 = 5623 |
| `g6_emberflow_default_eval11` | `g6_clean_dag_w30` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3651 = 3651 |
| `g6_emberflow_default_eval12` | `g6_clean_dag_w30` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4349 = 4349 |
| `g6_emberflow_default_eval13` | `g6_clean_dag` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3843 = 3843 |
| `g6_emberflow_default_eval14` | `g6_clean_dag` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3885 = 3885 |
| `g6_vakthros_default_eval15` | `g6_clean_dag_w30` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5469 = 5469 |
| `g6_vakthros_default_eval16` | `g6_clean_dag_w30` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5330 = 5330 |
| `g6_wildStalom_default_eval17` | `g6_clean_dag_w50` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 3801 = 3801 |
| `g6_wildStalom_default_eval18` | `g6_clean_dag_w50` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4955 = 4955 |
| `g6_uktulut_default_eval19` | `g6_clean_dag_w50` | 3f1f91c | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4031 = 4031 |
| `g6_wildStalom_default_eval20` | `g6_clean_dag_w30` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5978 = 5978 |
| `g6_wildStalom_default_eval21` | `g6_clean_dag_w30` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4808 = 4808 |
| `g6_wildStalom_default_eval22` | `g6_w30_hist4` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5732 = 5732 |
| `g6_wildStalom_default_eval23` | `g6_w30_hist4` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5548 = 5548 |
| `g6_wildStalom_default_eval24` | `g6_w30_lastuv` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4623 = 4623 |
| `g6_wildStalom_default_eval25` | `g6_w30_lastuv` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4081 = 4081 |
| `g6_wildStalom_default_eval26` | `g6_w30_balanced` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 4986 = 4986 |
| `g6_wildStalom_default_eval27` | `g6_w30_balanced` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 3–7 | 4676 = 4676 |
| `g6_wildStalom_default_eval28` | `g6_w30_stalomtko` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5064 = 5064 |
| `g6_wildStalom_default_eval29` | `g6_w30_stalomtko` | bde0ee5 | chunked | True | 0.3 | 8 | 0.0199 | False | 0–7 | 5296 = 5296 |

The 36 DAgger sessions are identical in every executor field (`g6_baseline`,
chunked, ensemble, 0.3, 8, 0.0199, `3f1f91c+dirty`; `n_active_plans` 0–7).
Highest `n_active_plans` ever logged is 7: at 0.159 s plan span a new plan
arriving every few tens of milliseconds (logged policy latency ≈ 30 ms)
leaves at most 7 alive, so `max_plans = 8` never bound.

### 7.3 Holdout ↔ training-course overlap (from `ticks.jsonl` x/y)

Nearest-neighbour distance from each Stalom tick to the Circuit ticks
(`torch.cdist`, yards):

| Stalom | Circuit | n | min | < 200 yd | < 100 yd | median |
|---|---|---|---|---|---|---|
| default+reverse opt1 | default+reverse opt1 | 5 135 | 0.00 | **84.21 %** | 40.8 % | 131.4 |
| default opt1 | default opt1 | 1 819 | **0.41** | — | — | — |
| reverse opt1 | reverse opt1 | 3 316 | 0.00 | — | — | — |
| default+reverse opt1 | opt1 + dag1 + dag2 | 5 135 | 0.00 | 86.08 % | 43.8 % | 123.1 |

In-race-only gives the same to 0.03 pp. So the practice report's 84.2 % is
both-vs-both clean, all ticks; its 0.4 yd is default ↔ default.

### 7.4 Old → new in the chapter text

| § | old | new | basis |
|---|---|---|---|
| 2.1 | «Формулювання … `PROJECT.md` §2.1 [?]; D2, D4, D5 і D6 … звірено з кодом» | substance of D1–D8 checked (each named), [?] narrowed to the D2 "90 ms" rationale | code + artifacts |
| 2.1 | «на тій самій трасі ранні заїзди … 19–39 …, пізні — 0–7 [?]» | «за вимірюванням на той час (30 чистих заїздів, 26.08.2026; сесії вилучено) ранні `run1`–`run9` … 19–39 …, пізні `run21`–`run31` — 0–7 [?]» | contradiction 19 |
| Табл. 2.2 | `ring_index`: «середовище не заповнює його, і поле завжди дорівнює 0 [?]» | addon writes the constant 0 (`strip.lua`); 0 on every tick of every session | strip.lua + ticks |
| 2.2 | freeze date «(`docs/RECORDER_FREEZE.md` [?])» | marker removed; + all 103 g6 sessions share one `FIELDS_SHA` | git 9ec74ee; manifests |
| Табл. 2.3 | column «кадрів» | «кадрів збережено» | contradiction 18 |
| 2.2 | «… від 27.09.2026 [?]. Кадри … — це записана кількість … 43,7 Гц [?] … в жодній сесії [?]» | how each column is computed; frames = stored after pruning, recorded = ticks (147 274 / 132 508); 43,7 Гц with per-set 44,6 / 44,1 / 42,4; 0 failures in all 114 | §7.1 |
| 2.2 | «траса ділить рельєф … [?], а детектори … могла бути записана на цій самій трасі [?]» | 84,2 % < 200 yd, median 131 yd, min 0,4 / 0,0 yd; YOLO train has 30 (42) `run2` = Stalom advanced frames; heads very likely; `run22` val only; ev2 too late | §7.3, §7.5 |
| 2.3 | «голови DINOv2 рідко обирають не ту …, але частіше вигадують неіснуючі, а YOLO пропускає частину наступних [?]» | «за вимірюванням на той час (25.08.2026, 405 кадрів …) 0,5 % проти 8,4 % …; для 41 % випадків наступної точки — єдине джерело [?]» | contradiction 24 |
| 2.3 | negatives «з'явилися після того, як виявилося … [?]» | negatives are the schema's explicit `boxes: []` "no ring visible" frames | contradiction 25 |
| 2.3 | «Ні утримання цілі в часі, ні розрізнення кількох воріт покадровий показник не вимірює [?]; автономного проходження … не досягнуто [?]» | per-frame by definition: no temporal sustain; multi-ring only within a frame via class; «жоден із 29 оцінювальних заїздів g6 не пройдено без втручання оператора (min 184 такти)» | definition; policy.jsonl |
| 3-й висновок | «… розрізнення кількох воріт» | «… сталості вибору серед кількох воріт» | same |
| 2-й висновок | «… жодного епізоду якої немає в навчальних вибірках» | «… в навчальних вибірках політик» | §7.5 |
| 2.4 | «$\Delta_p = 0{,}021$ с …, тож план охоплює 0,168 с» | default 0,021 s / 0,168 s; flown 0,0199 s / 0,159 s | manifests |
| 2.4 | «за межі 0,168 с» / «Вікно усереднення в 0,168 с» | «за межі … $H\Delta_p$» / «(0,159 с у заїздах g6)» | manifests |
| 2.4 | `[[ВЛАСНИК: … режим виконання …]]` | all 29 eval + 36 DAgger: chunked + ensemble, 0.3, 8, `latency_compensate = false`; `n_active_plans` 0–7 | §7.2 |
| 2.5 | «(`docs/DAGGER_PROTOCOL.md` [?])» | protocol section named; + 19,8 % vs 9,7 % operator ticks | protocol read; ticks |
| 2.6 | «`ring_index` завжди дорівнює нулю [?]» | «дорівнює нулю на всіх тактах усіх записаних сесій (табл. 2.2)» | ticks |
| 2.6 | «з повного журналу … `policy_full.jsonl`»; (2.14) «журналу `policy_full.jsonl`»; табл. 2.9 «лише з `policy_full.jsonl`» | `policy_full.jsonl` if present else `policy.jsonl`; g6 uses `policy.jsonl` (full) | contradiction 26 |
| 2.6 | «… а їхнє відношення ні [?]» | ratio resists each one-sided strategy, but `R = 0` gives `C = ∞` in `score_eval.py` | contradiction 23 |
| 2.6 | (2.19) «визначення наведено за журналом розробки [?]» | «… контрольні точки тих моделей вилучено … за записом у журналі розробки на той час [?]» | — |
| 2.6 | «з 24 до 17 [?], — тобто впорядкування … протилежне офлайновому» | 24, 23, 19, 17 on each model's first pair; w40 not flown; pairs from different sessions/rescue rules; same-rule w30 pair = 27; not separated from operator | §7.6 |
| 2.6 | «… у 3,8 раза [?]» | «за записом на той час …; більшість цих заїздів згодом ущільнено або вилучено [?]» | — |
| 2.6 | «різний режим порятунку … приблизно подвоїв тривалість заїзду [?]» | 73,7–91,2 s (eval1–6) → 100,1–142,8 s (eval7–10); models differ; same-rule w30 control 141,3 / 113,6 s; not separated | ticks race_time; contradiction 22 |
| 2.6 | «1,8 % … невдачею [?]»; «26,44 % … 14 разів [?]» | «за записом на той час …; сесію згодом вилучено [?]» | — |

### 7.5 Detector exposure to the holdout course (contradiction 9)

- `data/course_plan.json`: `run2` = `wild_preserve_stalom_advanced` (optimal),
  `run22` = `wild_preserve_stalom` (clean). No other `runN` is on Stalom.
- YOLO (`yolo_2class.pt` = `runs/detect/yolo_e40_weighted/weights/best.pt`,
  data `hybrid_weighted`): `images/train` has 42 `run2_*` files, 30 without
  a `_dup` suffix; `images/val` = run4 27 + run20 79 + run22 26. No `ev2_*`
  file anywhere. All dataset files dated 2026-08-23 23:32.
- DINO heads (`dino_head_current.pt` / `_next.pt`, md5 e122e013… /
  084d9fd7…, mtime 2026-08-23 22:10–22:11): checkpoint holds only
  `kind/dim/hidden/state_dict` — no training list.
  `scripts/hybrid/train_dino_heads.py` trains on all trainable labels minus
  the stage holdout, which on that date was run20/run4/run22
  (`data/labels/hybrid/README.md`; `stages.json` description). In
  `data/labels/hybrid/ring_bboxes.json` the `run2` records sit at list
  positions 23, 37, 140, 444–451, 844–863, 1146–1149 of 1 387; the file
  appears to be in labelling order. The 444-label heads were retired at
  21:39, so at least 3 `run2` records (positions 23, 37, 140) predate the
  22:10 heads for certain; if the 22:10 heads are the devlog's "Detector
  generation 5 (921 labels)", 31 do. Hence "very likely", not "verified".
- ev2 flights: devlog "2026-08-25 15:00 — ev2 flight round"; their labels
  are in the later lab2 pilot (devlog 2026-08-26). After both detectors.

### 7.6 `ring_eval.py` on the 22 Stalom eval flights (output `ring_eval_all22.txt`)

Sanity gate passed (reference 25/25 at exact game_times). Every flight
assigned all 25 rings (two flights have one far ring: eval26 r24 45 yd,
eval27 r24 29 yd — the practice source's "largest closest approach 23.3 yd"
held for its 12 flights only). Onsets per flight: eval1 12, eval2 12, eval3
12, eval4 9, eval5 8, eval6 12, eval7 15, eval8 8, eval9 13, eval10 6,
eval17 9, eval18 8, eval20 15, eval21 12, eval22 18, eval23 16, eval24 14,
eval25 12, eval26 15, eval27 19, eval28 5, eval29 12 (262 total). Per model:
`g6_baseline` 24, `g6_clean_dag` 23, `g6_clean_dag_w30` 46 (19 on eval9+10,
27 on eval20+21), `g6_clean_dag_w50` 17, `g6_default_only` 20,
`g6_reverse_only` 21, `g6_w30_hist4` 34, `g6_w30_lastuv` 26,
`g6_w30_balanced` 34, `g6_w30_stalomtko` 17. Held-segment time ratio vs
reference: baseline 1.129, clean_dag 1.415, w30 1.860 (four flights; the
practice source's 1.98 was eval9+10), w50 1.612.

Race time (last in-race `race_time`): eval1–6 74.79, 89.58, 78.69, 76.83,
73.68, 91.20; eval7–10 142.77, 100.14, 133.65, 131.44; eval17–18 107.82,
115.41; eval20–29 141.30, 113.55, 135.46, 132.46, 110.49, 96.90, 117.13,
(eval27 ends in race at 110.93), 120.68, 125.84 s.
