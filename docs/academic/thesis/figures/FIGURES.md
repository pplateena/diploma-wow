# Figures for the thesis

Compiled 2026-10-07 on branch `docs-infra`. The figures and this file come from
`make_figures.py` in this folder: one function per figure. Run
`.venv/bin/python docs/academic/thesis/figures/make_figures.py [1_1 2_4 …]`
from the repository root. Each PNG is 16 cm wide at 300 dpi. Text is set in
Liberation Serif, which has the same metrics as Times New Roman, and code is
set in Liberation Mono. No text is smaller than 8.5 pt at print size. The only
accent colour is blue, and it marks the method's own part: the gate and the
policy.

The chapter files were not edited. Each placeholder `[[РИСУНОК: …; джерело: створити]]`
should be pointed at the PNG listed below.

## Produced

| caption | PNG | what it shows | verified against |
|---|---|---|---|
| Рис. 1.1. Модульний і наскрізний підходи до візуально керованої навігації. | `fig_1_1_modular_vs_end_to_end.png` | Three chains, aligned by column. Modular: зображення → сприйняття (виявлення воріт, оцінка стану) → планування → керування → дія, with Swift and Deep Drone Racing. MountNav: виявлення контрольних точок as a separate link, then one trained policy taking image features + detection + telemetry from the frame raster. End-to-end: зображення → нейромережева політика → дія, with ALVINN, Bojarski, DroNet, CS:GO, VPT. The policy box spans the columns it replaces. | The MountNav row matches `HybridPolicy.forward` (`src/mountnav/policy/model.py`): frozen image features + the vector branch, and the vector carries detection and telemetry columns (`LIVE_BASELINE`, `features_v2.py`). The literature rows follow the placeholder text and were not checked against the papers (see below). |
| Рис. 1.2. Схема постановки задачі дослідження. | `fig_1_2_problem_statement.png` | Frame Iₜ with the strip and two rings (current, next). Decoding the strip gives sₜ; the detector gives dₜ, vₜ. Iₜ, sₜ and dₜ go into π, which outputs an H = 8 plan (Δψ̂ₜ₊ₖ, Δθ̂ₜ₊ₖ), k = 1…H. Below: a time axis of vₜ with a vₜ = 0 gap («ціль за рельєфом»), marked as the problem condition and as the ticks criterion (1.2) averages over. | Notation follows formulas (1.1)–(1.2) in chapter 1. H = 8 is `horizon` in the checkpoint `data/models/atlas/policies/g6_clean_dag_w30.pt`. |
| Рис. 2.1. Структура онлайнового контуру системи MountNav. | `fig_2_1_online_pipeline.png` | Two thread bands. **Control thread:** `PortalGrabber` → `decode_strip` → latest-frame slot (Iₜ, sₜ) → `ChunkExecutor`/`EnsembleExecutor` → `UInputActuator` (evdev/uinput) → back to the environment. Alongside: sₜ → `SpeedController` → ability → actuator, and `LiveInputMonitor` (F3 arm, left button = takeover) gating command output. **Inference thread:** `perception_v2.Perceiver` (ring_current, ring_next) → `FeatureBuilder` (18 features) → `HybridPolicy` (accent) → plan slot of capacity 1 → executor. **Offline (dashed):** `EpisodeWriter` → recorded sessions (frames, ticks, `policy.jsonl`) → `run_replay`, `ViewerApp`. | `run_chunked_policy_control` (`policy/live_chunked.py`). Control loop: `grabber.grab()` → `decode_strip` → `InRaceGate` → `Frame` published to `latest_frame` → plan adopted from the `pending` slot → `executor.advance(dt)` → `monitor.armed` / `monitor.mouse_left` zero the command → `speed_controller.decide(t, telem)` puts the ability on the same `Action` → `actuator.send` → `EpisodeWriter.write` + `policy.jsonl`. `infer_loop` thread: latest frame → `_predict_chunk` → `feature_runtime.step(frame)`, which is `FeatureRuntimeV2` running `Perceiver.perceive` then `FeatureBuilder.step` (`policy/live_v2.py`) → policy → `pending` (newest overwrites). The UI wiring is in `actuation/ui.py` (around line 1253). `record_episode` uses `EpisodeWriter` (`recorder/session.py`); `run_replay` takes an `EpisodeReader` (`loop/replay_driver.py`). |
| Рис. 2.2. Розміщення піксельної смуги телеметрії в кадрі. | `fig_2_2_telemetry_strip.png` | The frame, with the strip in its top-left corner. The 33 blocks: MAGIC (15, 0, 15) in magenta, CAL × 16 as a grey ramp of levels 0…15, PAYLOAD × 15, CHECKSUM (Σ of nibbles mod 4096). One block enlarged to show R, G, B = 4 + 4 + 4 bits. The 15 payload blocks expanded into a register map: 11 fields with their bit counts and offsets (0…176), plus 4 zero-padding bits. | `src/mountnav/fields.py`: `FIELDS` order and widths, `BLOCK_PX=8`, `CAL_BLOCKS=16`, `PAYLOAD_BLOCKS=15`, `TOTAL_BLOCKS=33`, `PAYLOAD_BITS=176`, `MAGIC=(15,0,15)`, 264 × 8. `telemetry/decoder.py`: strip located at (0, 0), MSB-first nibble unpacking (`_unpack`), checksum = sum of payload nibbles mod 4096 over 3 nibbles. `addon/MountNavTelemetry/strip.lua`: grey CAL ramp `PaintBlock(2 + j, j, j, j)`, block colour = (n1, n2, n3)/15, last block padded with zero nibbles. The 8-row crop is `cropped = image[F.BLOCK_PX:]` in `live_chunked.py`. The 1072 × 1920 recorded size is taken from chapter 2. 1080 × 1920 is that plus the 8 cropped rows. |
| Рис. 2.4. Архітектура політики дій із ковзним гейтом злиття двох модальностей. | `fig_2_4_policy_architecture.png` | Image path: frame 1072 × 1920 → resize to 144 × 256 + ImageNet normalisation → frozen ResNet18 (11 176 512 params) → 512 → × mₜ → concat. Vector path: x̃ₜ (18) → Linear 18→64 + ReLU → concat (512 + 64 = 576). Gate path (accent): columns 14, 15 (`@cur.recency:0.30`, `@nxt.recency:0.30`) → gₜ = max(r^cur, r^nxt) → mₜ = 1 − 0,9·gₜ ∈ [0,10; 1]. Head: Linear 576→256 + ReLU → Linear 256→16 → Âₜ: 8 × (Δψ, Δθ). Legend: frozen vs trainable (153 040). | `HybridPolicy.__init__`/`forward` (`policy/model.py`): `img_encoder` is `nn.Identity` when `img_embed=0`; gate `img * (1 - (1 - gate_alpha) * max(vectors[:, gate_cols]))`, read before `vec_keep` masking; head sizes. `DEFAULT_INPUT_HW = (144, 256)` (`policy/dataset.py`). Checkpoint `g6_clean_dag_w30.pt`: `kind=hybrid`, `horizon=8`, `hidden=256`, `input_dim=18`, `vec_embed=64`, `img_embed=0`, `gate_alpha=0.1`, `gate_cols=[14, 15]`, `gate_col_names` as drawn, `gate=sliding`, `gate_tau=0.3`, `freeze_backbone=True`, `vec_drop=[]`, `vec_scale=[]`. Parameter split worked out by hand: 18·64+64 + 576·256+256 + 256·16+16 = 153 040, and ResNet18 without fc = 11 176 512. |
| Рис. 2.5. Залежність множника гілки зображення від часу від останнього виявлення. | `fig_2_5_gate_multiplier.png` | m(Δτ) = 1 − 0,9·exp(−Δτ/0,30) for Δτ from 0 to 1,5 s. Marked: α = 0,10; 0,21 s → 0,55 and 1,38 s → 0,99 (accent points); 0,05 s → 0,24 and 0,10 s → 0,36 (the flicker points used in the text after the figure). For comparison, a dashed binary gate with the same α. | `Recency.read` (`policy/features_v2.py`) combined with formula (2.5) and `HybridPolicy.forward`. The values in табл. 2.6 were recomputed and match. **Assumption:** the binary gate steps from α to 1 on the first frame without a detection, drawn at one tick = 1/43,7 s. The 43,7 Hz figure is marked `[?]` in chapter 2. The step's exact position has no effect on the comparison. |
| Рис. 3.1. Діаграма класів програмної системи MountNav. | `fig_3_1_class_diagram.png` (24 cm tall, a full page) | Packages: applications (`RecorderApp`, `ViewerApp`, `LiveControlApp`); `capture/` (`Grabber` ◁ `PortalGrabber`, `MssGrabber`); `actuation/` (`Actuator` ◁ `UInputActuator`, `NullActuator`); `perception/` (`Detector` ◁ `YoloRingDetector`, `DinoRingDetector`, **`TrainedHeadDetector`**, `FallbackDetector` (aggregates 2 `Detector`s), `PerceiverDetector` (adapter → `Perceiver`)); `perception_v2/` (`Perceiver` ◆ `Observer`, `SelectParams`; `Observer` uses `YoloRingDetector` and `TrainedHeadDetector`; `Observation` →select→ `Decision` →emit→ `Detection`); `policy/` (`FeatureBuilder` → `FeatureSpec`, ◆ * `Derived` ◁ `FacingRate`, `Recency`, `LastUV`; `torch.nn.Module` ◁ `HybridPolicy`, `VectorPolicy`, `ChunkPolicy`; `ChunkExecutor`, `EnsembleExecutor`); speed rule (`SpeedController` ◆ `SpeedControlConfig`, `SpeedControlState`); safety (`LiveInputMonitor`, `InRaceGate`, `Tracker`, `PurePursuit`); recording (`EpisodeWriter`, `EpisodeReader` ◇ 0..1 `SparseFrames`); `schemas.py` (`Tick` ◆ `Perception`, `NavTarget`, `Action`, `Telemetry`; `Frame` ◆ `Telemetry`). Notation legend at the bottom. | Every class in the section 3.2 list was found with `grep '^class'` over `src/mountnav/`. Interfaces are `typing.Protocol` (`capture/base.py`, `perception/base.py`, `actuation/base.py`), and their methods are drawn as declared. Implementations have no base class (structural typing), so the realisation arrows show protocol conformance; the `detect`/`grab`/`send…close` methods were checked on each implementation. `Derived` subclasses: `features_v2.py` lines 153, 284, 375. Model bases: `nn.Module` (`model.py`). Compositions: `Perceiver.__init__` builds `Observer` and holds `SelectParams` (`perception_v2/pipeline.py`); `build_perceiver` (`policy/live_v2.py`) passes `YoloRingDetector` + `TrainedHeadDetector` heads; `FallbackDetector(primary, secondary)`; `PerceiverDetector(perceiver)` (`perception_v2/compat.py`); `FeatureBuilder(spec)` holds `_derived` (`features_v2.py`); `SpeedController.__init__` holds `config`, `state`; `EpisodeReader` uses `read_episode`, which returns `SparseFrames` for pruned episodes (`recorder/writer.py`); dataclass fields in `schemas.py`. Packages: `InRaceGate` is in top-level `in_race.py`, `Tracker` in `tracking/`, `PurePursuit` in `planning/`. |

## Skipped or not drawn

| figure | reason |
|---|---|
| Рис. 3.2 (tick intervals, eval17/eval18/eval10) | Out of scope: another agent is making it. `fig_3_2_tick_intervals.png` already exists in this folder and was not touched. |
| Рис. 2.3 (detection examples) | Not a «створити» placeholder: its source is `runs/detect/yolo_e40_weighted/val_batch0_pred.jpg`. That file exists, as do `val_batch1_pred.jpg` and `val_batch2_pred.jpg` (dated 23.08). Another existing frame is `docs/labeling_examples/ex4_current_and_next.png`. No episode frames were opened. |
| Рис. 2.6, 3.3, 3.4, 3.5 | Not «створити»: the sources are existing files `docs/academic/practice/deck_assets/stalom_map_clean.png`, `dose.png`, `dagger.png` and `stalom_map.png`. All four exist. |

## Where the figure text and the code disagree

1. **Рис. 3.1, class list in 3.2.** The list leaves out `TrainedHeadDetector`
   (`perception/trained_head.py`). That is the class the g6 live path actually
   runs as the DINOv2 heads: `build_perceiver` builds
   `Perceiver(YoloRingDetector, {cls: TrainedHeadDetector})`.
   `DinoRingDetector` is not on that path. The diagram therefore adds
   `TrainedHeadDetector`. Two other implementations exist and are not drawn:
   `HsvRingDetector` (the HSV step named in 2.3) and `LoggingActuator` (a third
   `Actuator`, used by `LiveControlApp` for dry runs). On the live path
   `Perceiver` is used directly, not through `PerceiverDetector`;
   `PerceiverDetector` serves the viewer and the pursuit path
   (`viewer/detector_config.py`).
2. **Рис. 3.1.** The three interfaces are `typing.Protocol` classes, so no
   implementation inherits from them. "Реалізація" here means structural
   conformance. `Derived` is not a formal ABC: `read` raises
   `NotImplementedError`. It is labelled «абстрактний» in that sense.
3. **Рис. 2.1 / text 2.1.** The speed rule runs inside the **control** thread.
   It puts its ability on the same `Action` that `actuator.send` emits, rather
   than running as a separate parallel unit. Detection runs in the
   **inference** thread, inside `FeatureRuntimeV2.step`. Strip decoding runs
   in the control thread. The figure draws it this way. «Паралельно з
   політикою» in 2.1 is acceptable as logical parallelism, but it is not a
   separate thread.
4. **Рис. 2.4 placeholder.** It writes «8×(Δψ, Δϑ)», while formulas (1.1) and
   (2.2) use θ. The figure uses θ.
5. **Size notation** is mixed in chapter 2. Frames are height × width
   (1072 × 1920, 144 × 256) and the strip is width × height (264 × 8). The
   figures follow the text's own numbers so that figure and text agree. The
   convention should be unified in both at the same time.
6. **Рис. 1.1.** The placeholder cites "Hanover et al. (2024), fig. 3" for
   the decomposition. This was not checked against the paper; it is `[?]` per
   the README citation rule. The figure says only «декомпозиція за оглядом
   Hanover та ін. (2024)». Showing Swift under separate «планування → керування»
   blocks is a simplification: Swift's control is one RL-trained policy over a
   state estimate. That is widely known, but the paper has not been re-read
   here.
7. **Development side, report only, not fixed here.**
   - The docstring of `src/mountnav/telemetry/decoder.py` says
     `[PAYLOAD x12]`. The code, `fields.py` and `strip.lua` all use 15. The
     chapter's 15 is correct.
   - The `Recency` docstring in `features_v2.py` gives 0.35 at 0.10 s. The
     exact value is 0.355, which rounds to 0.36; табл. 2.6 is correct.
