# Chapter 1 — notes: every number and factual claim, its source, its status

Compiled 2026-10-06 against `docs-infra` @ `1b03f81` (working tree; the thesis
folder is untracked). Covers `01_розділ_1.md`. Running text ≈ 3,645 words
(headings, tables, figure placeholders, formula lines excluded), plus
2 tables (~355 words), 2 figure placeholders, 2 formulas.

**Status legend.**
- **verified (code)** — checked against `src/`/`scripts/` while writing.
- **verified (04)** — taken as written from `practice/04_звіт_v2.md`, the
  owner-approved report, whose numbers are marked verified there; not
  re-derived here (per the brief).
- **verified (PS)** — from `practice/PRACTICE_SOURCE.md` text that carries no
  `[?]` (verified there against artifacts on 2026-09-20/27).
- **from abstract, URL** — the abstract (arXiv API `export.arxiv.org/api/query`,
  Crossref `api.crossref.org/works/<doi>`, or the official proceedings /
  project page) was fetched on 2026-10-06 and the claim is supported by it.
- **from paper text, URL** — the paper's full text was fetched (arXiv PDF →
  `pdftotext`, or the open-access Nature HTML) and the passage located.
- **title-level** — the work's title-level, widely known contribution, allowed
  by `thesis/README.md` without reading.
- **analysis** — the chapter's own reasoning or a definition, no source needed.

No `[?]` remains in the chapter text. Everything that could not be confirmed
was dropped or reworded (list at the end).

## A. Claims about cited works

| § | claim in the text | key | source | status |
|---|---|---|---|---|
| 1.1 | drone racing = proxy for high-speed navigation; fly through a sequence of gates, avoid obstacles, onboard sensors, limited compute | hanover2024 | https://arxiv.org/abs/2301.01755 | from abstract |
| 1.1 | challenges span perception, planning, control, state estimation; real-time algorithms robust to motion blur | hanover2024 | same | from abstract |
| 1.1 | UAV navigation: MEMS inertial, satellite positioning, visual odometry; combined sensor use for accuracy and reliability | muzychenko2024 | https://api.crossref.org/works/10.23939/csn2024.02.159 (abstract in record) | from abstract |
| 1.1 | DroNet: data-driven alternative to map-localize-plan; per-image steering angle + collision probability; trained on data from cars and bicycles in city streets | loquercio2018 | https://rpg.ifi.uzh.ch/dronet.html (authors' project page; Crossref record has no abstract) | from abstract (project page) |
| 1.1, Рис. 1.1 | perception → planning → control decomposition; end-to-end architecture as a separate family | hanover2024 | https://arxiv.org/pdf/2301.01755v4, Sect. III ("navigation task is broken into three main components: Perception, Planning, and Control", Fig. 3) and Sect. IV "Architecture 7: End to End Learning" | from paper text |
| 1.2 | deep-learning gate detection is the de facto standard in all drone racing systems, always coupled with traditional VIO that explicitly estimates metric state | hanover2024 | same PDF, end of the learned-perception subsection ("deep learning methods for gate detection are the defacto standard in all drone racing systems. However, such gate detectors are always coupled with traditional visual-inertial odometry") | from paper text |
| 1.2 | Swift: CNN detects gate corners in onboard images; detections fused with VIO in a Kalman filter | kaufmann2023 | https://www.nature.com/articles/s41586-023-06419-4 (open access; Fig. 1 caption and Methods "Gate detection") | from paper text |
| 1.2 | Deep Drone Racing: CNN perception + planning/control; possibly moving gates; trained in simulation with domain randomization; robust to illumination and gate appearance; zero-shot sim-to-real on a physical quadrotor | loquercio2020 | https://arxiv.org/abs/1905.09727 | from abstract |
| 1.2 | YOLO: detection as regression to boxes and class probabilities; one network, one evaluation over the full image; base model 45 fps | redmon2016 | https://arxiv.org/abs/1506.02640 | from abstract |
| 1.2 | Koval: comparative analysis of CNN object-search algorithms, tested on VOC2012 and COCO; accuracy vs hyperparameters; localisation time vs architecture | koval2021 | https://api.crossref.org/works/10.23939/acps2021.02.128 (abstract in record) | from abstract |
| 1.2 | YOLO11 released by Ultralytics in September 2024 (27.09.2024); models pretrained on COCO | jocher2024 | https://raw.githubusercontent.com/ultralytics/ultralytics/main/docs/en/models/yolo11.md ("released by Ultralytics on September 27, 2024"; detection models "trained on COCO") | from official docs |
| 1.2 | COCO: 328k images, 2.5M labelled instances, 91 object types, everyday scenes | lin2014 | https://arxiv.org/abs/1405.0312 | from abstract |
| 1.2 | ViT: pure transformer on sequences of image patches, no CNN; strong classification after large-scale pretraining | dosovitskiy2021 | https://arxiv.org/abs/2010.11929 | from abstract |
| 1.2 | DINOv2: self-supervised all-purpose features that work across image distributions and tasks without finetuning; curated diverse data; 1B-param ViT distilled into smaller models | oquab2024 | https://arxiv.org/abs/2304.07193 | from abstract |
| 1.2 | Schäfer: pre-trained encoders vs end-to-end in Minecraft, CS:GO, Minecraft Dungeons; end-to-end effective with low-res and minutes of demos; DINOv2 etc. give significant improvement *depending on the game*; reduce training cost | schafer2025 | https://arxiv.org/abs/2312.02312 | from abstract |
| 1.3 | IL: mapping observations → actions from demonstrations, no explicit programming or task-specific reward; robotics and games the most popular domains | hussein2017 | https://api.crossref.org/works/10.1145/3054912 (abstract in record) | from abstract |
| 1.3 | Osa: introduction to IL — assumptions, approaches, algorithms; distinctions from supervised learning and RL | osa2018 | https://arxiv.org/abs/1811.06711 | from abstract |
| 1.3 | Bain & Sammut: logged data of skilled human operators → induction program → control strategy; early clones brittle and hard to understand | bain2000 | https://api.crossref.org/works/10.1093/oso/9780198538677.003.0006 (abstract in record) | from abstract |
| 1.3 | ALVINN: 3-layer back-propagation network; camera + laser range finder in, direction of travel out, road following; trained on simulated road images; tested on the CMU vehicle | pomerleau1988 | https://proceedings.neurips.cc/paper_files/paper/1988/hash/812b4ba287f5ee0bc9d43bbf5bbe87fb-Abstract.html | from abstract |
| 1.3 | "майже через три десятиліття" (1988 → 2016) | — | arithmetic | analysis |
| 1.3 | Bojarski: CNN from raw pixels of a single front camera to steering; roads with or without lane markings; contrasted with explicit decomposition (lane detection, path planning, control) | bojarski2016 | https://arxiv.org/abs/1604.07316 | from abstract |
| 1.3 | Codevilla 2018: an imitating policy cannot be told which turn to take; condition on high-level command | codevilla2018 | https://arxiv.org/abs/1710.02410 | from abstract |
| 1.3 | "the role of the command is played here by knowing which visible checkpoint is current" | — | — | analysis (an analogy, not a claim about the paper) |
| 1.3 | Kanervisto: BC on 12 games, 6 modern; screen image → keystrokes; no game modification; agents below human but learn basic dynamics and rules; data quality matters; state-action mismatch due to human reflexes | kanervisto2020 | https://arxiv.org/abs/2004.00981 | from abstract |
| 1.3 | Ross: sequential prediction violates i.i.d.; iterative algorithm; good performance under the distribution of observations the policy induces | ross2011 | https://arxiv.org/abs/1011.0686 | from abstract |
| 1.3 | DAgger mechanics (learner flies, expert labels visited states, labels aggregated) | ross2011 | — | title-level (README's own gloss) |
| 1.3 | DAgger requires the expert to label without being fully in control; lowers safety and label quality via perceived actuator lag | kelly2019 | https://arxiv.org/abs/1810.02890 | from abstract |
| 1.3 | HG-DAgger: the human decides when to take over; additionally learns a safety threshold for an uncertainty-based risk metric | kelly2019 | same; "human-gated" is the title | from abstract + title-level |
| 1.3 | causal confusion: BC models non-causal; damaging because of distributional shift; "causal misidentification" — more information can yield worse performance; remedy via targeted interventions (environment interaction or expert queries) | dehaan2019 | https://arxiv.org/abs/1905.11979 | from abstract |
| 1.3 | Codevilla 2019: confirms dataset bias and overfitting; new generalisation issues from dynamic objects and lack of a causal model | codevilla2019 | https://arxiv.org/abs/1904.08980 | from abstract |
| 1.3 | ACT: addresses compounding errors and non-stationary human demos; generative model over action sequences; 6 real-world tasks at 80–90 % success with 10 min of demonstrations | zhao2023 | https://arxiv.org/abs/2304.13705 | from abstract |
| 1.3 | ACT: overlapping plans combined by temporal ensembling | zhao2023 | — | title-level (README allows "temporal ensembling" for ACT) |
| 1.3 | Diffusion Policy: conditional denoising diffusion; handles multimodal action distributions; receding-horizon control; 12 tasks, average improvement 46.9 % | chi2023 | https://arxiv.org/abs/2303.04137 (abstract says "12 different tasks from 4 different robot manipulation benchmarks") | from abstract |
| 1.4 | RL: agent finds a policy maximising cumulative reward through interaction | sutton2018 | — | title-level |
| 1.4 | DQN: pixels + game score as inputs; 49 Atari 2600 games; level comparable to a professional human games tester | mnih2015 | https://www.nature.com/articles/nature14236 (abstract and first paragraphs on the page; Crossref record has no abstract) | from abstract |
| 1.4 | Swift beat human world champions in real head-to-head races | kaufmann2023 | https://api.crossref.org/works/10.1038/s41586-023-06419-4 (abstract) | from abstract |
| 1.4 | Swift: control policy trained in simulation with model-free on-policy deep RL; residual models of perception and dynamics identified from real-world data on the track | kaufmann2023 | Nature article, main text and Fig. 1 caption | from paper text |
| 1.4 | Swift reward = progress toward the next gate + a perception objective rewarding keeping the next gate in the camera's field of view, because seeing the gate improves pose estimation | kaufmann2023 | Nature article ("a perception objective that rewards keeping the next gate in the field of view of the camera. Seeing the next gate is rewarded because it increases the accuracy of pose estimation") | from paper text |
| 1.4 | Swift observation: robot-state estimate + relative pose of the next gate on the track layout (+ previous action); one track, 7 gates, 75 m lap | kaufmann2023 | Nature article, Methods "Observations, actions and rewards"; main text "seven square gates … forming a lap of 75 m in length" | from paper text |
| 1.4 | no API → train and run in real time → limits on-policy data → precludes many RL algorithms | pearce2022 | https://arxiv.org/abs/2104.04258 | from abstract |
| 1.5 | CS:GO agent plays from pixel input, no API, real time | pearce2022 | same | from abstract |
| 1.5 | 5.5 M frames (95 h) scraped from public servers + smaller clean expert datasets | pearce2022 | https://arxiv.org/pdf/2104.04258v2 p. 1 and §4 ("5.5 million frames or 95 hours"); dataset table: online 5,500,000, clean dust2 190,000 | from paper text — **see contradiction C1** |
| 1.5 | 16 fps on an average gaming GPU | pearce2022 | same PDF, §3 ("run at 16 frames-per-second on an average gaming GPU") | from paper text |
| 1.5, табл. 1.2 | "8 GPU for training, 1 GPU at test time" | pearce2022 | same PDF, introduction ("only modest compute resources (8×GPUs for training, 1×GPU at test time")) | from paper text |
| 1.5, табл. 1.2 | zero-shot / few-shot generalisation tested on three other maps (Inferno, Mirage, Nuke) | pearce2022 | same PDF, §6.5 | from paper text |
| 1.5 | VPT: IDM trained on a small labelled set labels online Minecraft video; BC on it; native interface, mouse and keyboard at 20 Hz | baker2022 | https://arxiv.org/abs/2206.11795 | from abstract |
| 1.5 | VPT ~70k h of clean video | baker2022 | https://arxiv.org/pdf/2206.11795v1 §4 ("∼270k hours … filtered down to … ∼70k hours") | from paper text |
| табл. 1.2 | VPT ~9 days on 720 V100 GPUs for the foundation model | baker2022 | same PDF §4 | from paper text |
| табл. 1.2 | VPT environment can run slower or faster than real time | baker2022 | same PDF, appendix on the environment ("This allows us to run the environment slower or faster than real time") | from paper text |
| табл. 1.2 | VPT evaluated in randomly generated Minecraft worlds | baker2022 | same PDF (related work: "randomly generated environments of Minecraft"; task spec "Starting from a new world") | from paper text |
| 1.5 | API/memory bots and input macros: what they are and their table cells | — | — | analysis (definition of the category; no source) |
| 1.5 | "у розглянутих аналогах такого механізму не виявлено" | — | based on the abstracts and the sections read above; CS:GO and VPT are single-modality pixel policies; Swift handles gate absence via VIO/Kalman filter and the FOV reward | analysis — deliberately worded as "not found", not "does not exist" |

## B. Numbers and facts about MountNav

| § | claim | gen | source | status |
|---|---|---|---|---|
| 1.1 | no access to environment state programmatically; telemetry from the frame raster; strip drawn by a Lua addon inside the environment | — | `TERMINOLOGY.md:100-103` (wording №3); `04_звіт_v2.md:220-223`; `src/mountnav/fields.py:1-4` (generated from `addon/MountNavTelemetry/fields.lua`) | verified (code) |
| 1.1 | 11 fields; list (seq, x, y, facing, glide_speed, ground_speed, charges, flags, race_time, ring_index, game_time) | — | `src/mountnav/fields.py:19-31` | verified (code) |
| 1.1, 1.6 | no altitude and no pitch in telemetry | — | `src/mountnav/fields.py:19-31` (no such field); `04_звіт_v2.md:116-119` | verified (code) |
| 1.1, 1.4 | `ring_index` always 0, so no progress measure | — | `04_звіт_v2.md:291-292`; `PRACTICE_SOURCE.md:206`; TERMINOLOGY №2 | verified (04) |
| 1.1 | "Телеметрія не може розсинхронізуватися з кадром…" | — | `TERMINOLOGY.md:79-80` (quoted verbatim, as instructed there) | verified (04/registration wording) |
| 1.1 | no checkpoint positions in the telemetry | — | `src/mountnav/fields.py:19-31` | verified (code) |
| 1.1 | `evdev`/`uinput` input | — | `04_звіт_v2.md:91-92` | verified (04) |
| 1.1 | 404 095 ticks, `facing` changes continuously | g6 | `04_звіт_v2.md:39-40`, `:209`; `PRACTICE_SOURCE.md:614` | verified (04) |
| 1.1 | 19 courses, varied zones and time of day | g6 | `04_звіт_v2.md:41-43`; `PRACTICE_SOURCE.md:646` (19 courses) | verified (04) |
| 1.1 | 26 distinct mounts, lower centre of the frame | g6 | `04_звіт_v2.md:44-46`; `PRACTICE_SOURCE.md:661-664` | verified (04) |
| 1.1 | speed from 0 to over 100 units | g6 | `04_звіт_v2.md:47-49` | verified (04) — not re-derived; field ranges in `fields.py` allow it (glide_speed max 184.75, ground_speed max 204.75) |
| 1.1 | obstacles (terrain, structures/vegetation, non-current checkpoints); two-class detection | — | `04_звіт_v2.md:51-61` | verified (04) |
| 1.1 | key subtask: occlusion, sharp camera turn, out of FOV | — | `04_звіт_v2.md:73-76` | verified (04) |
| 1.1 | testbed: WoW skyriding races; methods do not depend on it | — | `04_звіт_v2.md:78-87` | verified (04) |
| 1.2 | both detector families used: `facebook/dinov2-small` + trained head, and YOLO | hybrid stage | `src/mountnav/perception/dino_head.py:44` (`MODEL_NAME = "facebook/dinov2-small"`), `trained_head.py:134` (`TrainedHeadDetector`), `yolo_head.py:37` (`YoloRingDetector`) | verified (code) |
| 1.2 | mAP50 and mAP50-95 are the metrics reported later | — | `PRACTICE_SOURCE.md:746-755` (columns of `runs/detect/*/results.csv`) | verified (PS) |
| 1.6 | YOLO11n, two-class `hybrid` set, mAP50 = 0,9612 on the control set; no unaided completion | hybrid-stage detector (atlas/g6 has no detector of its own — `docs/ACTIVE_STAGE.md:31-41`) | `04_звіт_v2.md:328-331`; `PRACTICE_SOURCE.md:751` (`yolo_e40_weighted`) | verified (04) — see open question Q3 on the split |
| 1.5, 1.7 | 198 507 frames, 2 h 34 min, 103 runs | g6 | `04_звіт_v2.md:204-209`; `PRACTICE_SOURCE.md:614` | verified (04) |
| 1.5 | one consumer GPU, RTX 3070 8 GB | — | `04_звіт_v2.md:313-315` | verified (04) |
| 1.5 | holdout `wild_preserve_stalom` vs training `wild_preserve_circuit`: min distance 0,4 yd; 84,2 % of holdout points within 200 yd | g6 flights | `04_звіт_v2.md:173-178` | verified (04) |
| 1.5 | 22 of 29 eval flights on the holdout course | g6 | `PRACTICE_SOURCE.md:648` (§5.1, verified 2026-09-20) | verified (PS) |
| 1.5, 1.7 | ≈28× fewer frames than CS:GO (5 500 000 / 198 507 = 27,7) | g6 vs paper | computed | analysis — **replaces** the "два-три порядки" of `04_звіт_v2.md:179`, see C2 |
| 1.5 | >4 orders of magnitude shorter than VPT (70 000 h / 2,57 h ≈ 27 000×, log₁₀ ≈ 4,4) | g6 vs paper | computed | analysis — see C2 |
| 1.5 | no unaided completion; "MountNav літає під обмеженим наглядом оператора" | — | `04_звіт_v2.md:181-182`; `PRACTICE_SOURCE.md:1285-1295` | verified (04) |
| 1.5 | the supervisor's sentence on analogues | — | `review/REVIEW_2026-09-24.md` §3, row «Аналоги» | verbatim from the supervisor |
| 1.6, 1.7 | share of control toward the target 92,6 % → 83,3 → 79,2 → 75,5 % on four models; human 86,9 % | **gen2** | `04_звіт_v2.md:247-256`, `:344-354` | verified (04); labelled gen2 every time in the chapter |
| 1.6, 1.7 | of 150 takeover events where it is determinable, 44,7 % began with the target visible; all 22 eval flights on the holdout | g6 | `04_звіт_v2.md:363-366`, `:435-437` | verified (04) |
| 1.6 | the gen2 measurement covers only the target-visible regime | — | `04_звіт_v2.md:368-372`; `PLAN.md` decision 3 | verified (04) |
| 1.6 | holdout error and flight results order the models differently | g6 | `04_звіт_v2.md:381-402` | verified (04) |
| 1.6 | H = 8 | g6 | `04_звіт_v2.md:272`, `:274`; `PLAN.md` 2.4 (verified 2026-10-05 in `policy/model.py`) | verified (04) |
| 1.6 | (1.1)–(1.2) problem statement | — | formalisation of the supervisor's aim (`REVIEW_2026-09-24.md` §1) | analysis — see Q1 |

## C. Contradictions found between documents (not fixed — reported)

- **C1. CS:GO dataset size.** `04_звіт_v2.md:154` and `PRACTICE_SOURCE.md`
  say 5,5 млн кадрів. The arXiv **abstract** of Pearce & Zhu says
  "4 million frames"; the **paper body** (arXiv v2, p. 1 and §4, dataset table)
  says 5.5 million frames / 95 hours. The paper is internally inconsistent; the
  chapter uses 5,5 млн with the paper body as its source. Worth one check
  against the CoG published version.
- **C2. "Two to three orders of magnitude".** `04_звіт_v2.md:179` («менший
  на два-три порядки за VPT або за набір попереднього навчання CS:GO»),
  `PRACTICE_SOURCE.md:1176` and `PLAN.md:124` ("three orders of magnitude")
  are both wrong. Against CS:GO's 5.5 M frames the g6 set (198 507 frames) is
  ≈28× smaller (~1,4 orders); against VPT's ~70k h it is ≈27 000× (~4,4 orders).
  The chapter states the two ratios separately.
- **C3. Swift generalisation.** `PRACTICE_SOURCE.md:1167` rates Swift "+" on
  "generalises to an unseen course". The Nature paper evaluates one track
  (7 gates, 75 m lap), and the policy's observation includes the relative pose
  of the next gate on the known track layout; the system dynamics model is fit
  to that track. The chapter rates Swift "–".
- **C4. Swift and "visibility in control".** `04_звіт_v2.md:153` rates Swift
  "–" on «урахування видимості цілі у керуванні», and `:161-163` says no
  analogue changes the contribution of information sources by target
  visibility. Swift's reward explicitly keeps the next gate in the field of
  view, and its Kalman filter fuses gate detections with VIO — so in a broad
  sense Swift does account for visibility. The chapter narrows the row to
  «зміна внеску зображення **в навченій політиці** залежно від видимості цілі»
  and says how Swift handles it instead. **The novelty wording in ВСТУП and
  ВИСНОВКИ should carry the same narrowing**, or a reviewer who knows Swift
  will object.
- **C5. VPT and real time.** `04_звіт_v2.md:152` rates VPT "–" on real-time
  execution; `PRACTICE_SOURCE.md` explains it as "training scale". The agent
  acts at 20 Hz through the native interface; what the paper says is that its
  research environment can run slower or faster than real time. The chapter
  uses "±" with that explanation.
- **C6. Input macros and "works without an API".** `PRACTICE_SOURCE.md:1164`
  rates macros "−". An open-loop replay of recorded input needs no access to
  the environment's state; the chapter rates it "+", and rates its
  "learns from demonstration" as "±" (verbatim replay of one recording).
- **C7. "Не усуває більшості відмов".** `04_звіт_v2.md:365-366` concludes from
  44,7 % of events with the target visible that improving detection "does not
  remove the majority of failures". 44,7 % is not a majority; what follows is
  that it leaves at least 44,7 % untouched (as `04_звіт_v2.md:441-443` itself
  says further down). The chapter uses the second form.
- **C8. 263 vs 264 takeover events** inside `04_звіт_v2.md` (§4.4:
  clustering over 263, `:412`; onset breakdown over 264, `:424`). Not used in
  chapter 1; flag for chapter 3.
- **C9. Onset breakdown, two versions.** `PRACTICE_SOURCE.md` §11.3 (123
  onsets: 54 % / 19 % / 11 %) vs `04_звіт_v2.md` §4.4 (264 events: 48,5 % /
  26,1 % / …). Presumably an older and a newer analysis; not used in chapter 1;
  chapter 3 must say which.
- **C10. 43,7 Гц as a loop rate.** `04_звіт_v2.md:313-315` calls 43,7 Гц the
  end-to-end loop rate; `PRACTICE_SOURCE.md:617` defines it as the
  **recording** rate (ticks ÷ game time). Not used in chapter 1.
- **C11. `img_embed = 0`.** `PRACTICE_SOURCE.md:1141` reads it as "no image
  embedding"; `PLAN.md` 2.4 (verified in `policy/model.py`) reads it as raw
  512-d ResNet-18 features with no bottleneck. Not used in chapter 1;
  relevant to chapter 2.

## D. Deviations from PLAN.md

- **"Cost" row replaced by «обчислювальні ресурси».** PLAN 1.5 lists "cost";
  the supervisor asked on 2026-09-24 to drop «вартість» and use computational
  resources (`REVIEW_2026-09-24.md` §3). Followed the supervisor.
- **Generalisation row** reworded to «перевірка на маршрутах, відсутніх у
  навчанні» and filled only from the papers' own evaluations (C3).
- **"Copycat behaviour"** (PLAN 1.3) not used: no abstract read here supports
  the term; causal confusion is described from de Haan's abstract only.
- **"Three orders of magnitude"** (PLAN 1.5) not used — wrong (C2).
- **Ukrainian-language «шість ступенів вільності»** of `04_звіт_v2.md:37` dropped
  from property 1: the agent controls yaw and pitch, and the claim was not
  checkable from here.
- Capture path (PipeWire / `xdg-desktop-portal`) cut from 1.1 for length; it
  belongs to chapter 3.1.
- Two figures, two tables, two formulas — as the brief asked. Inline symbols
  are plain Unicode (Iₜ, sₜ, vₜ …) because the build markup has no inline
  formula construct; only the two display formulas use `$$ … $$`.
- Words: ≈3 645 against the 3 000–3 600 target (≈1 % over).

## E. Dropped or reworded because unverifiable

- DINOv2 "sanity check confirmed ring/non-ring separation" (`PRACTICE_SOURCE`
  §10.1, `[?]` there) — not used.
- Detector dates and the perception-ladder chronology (`[?]` in
  `PRACTICE_SOURCE` §4.2) — not used; chapter 1 only says both families were
  used, verified by the classes in `src/mountnav/perception/`.
- "YOLO11 is the version that ran" — not said; the package that ran is
  `ultralytics` 8.4.126 (`REFERENCES_SOURCE.md` A10). Chapter 1 names only the
  model family.
- ACT's CVAE/transformer internals — not used beyond the abstract.
- Swift "+" on generalisation — reversed (C3).

## F. Open questions for the owner

1. **Formula (1.2) and the aim.** The supervisor's aim is to reduce prediction
   error *under loss of visibility*. (1.2) formalises exactly that, but no
   current measurement splits holdout error by `v_t` (visible / not visible).
   Chapter 3 either needs that split (an offline computation on existing g6
   checkpoints, no flights) or (1.2) must be reworded to the overall error.
   This is the same gap as PLAN decision 3, from the other side.
2. **The novelty wording (C4).** Agree to narrow it, in ВСТУП and ВИСНОВКИ as in
   this chapter, to the contribution of the image *inside the learned policy*?
3. **The mAP50 = 0,9612 split.** `PRACTICE_SOURCE.md:759-763` says the number
   is confirmed but the split it was computed on still needs one check before
   it is called episode-disjoint. Chapter 1 says only «на контрольному
   наборі»; chapter 2.3 must settle it.
4. **Which detector g6 flies with.** ACTIVE_STAGE says g6 uses
   "hybrid-stage detectors"; chapter 1 attributes the 0,9612 detector to the
   hybrid stage only. Confirm it is the one used in the g6 eval flights.
5. **Pearce dataset size (C1)** — 5,5 млн (paper body) or 4 млн (abstract)?
   Check the CoG proceedings PDF if accessible.
6. **Figure 1.1** places the developed method between the modular and
   end-to-end families. Confirm that framing before it is drawn.
