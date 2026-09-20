# Practice report — source material

**Not a deliverable.** This is the shared fact base for the practice defence:
the presentation (`03_презентація.pptx`), the 10–15 page report, and later the
МКР explanatory note all get cut down from here. Deliberately longer than any
one of them needs.

**Compiled** 2026-09-20 against commit `bde0ee5` (branch `main` as checked out
on `docs-infra`).

**Language.** English working text. The submitted documents are Ukrainian; only
the thesis abstract is English. Ukrainian terminology follows
`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md` — established there:
«контрольна точка маршруту» (checkpoint ring), «регулятор чистого
переслідування» (pure pursuit), «кутові прирости камери» (camera-angle deltas),
«апаратні події вводу» (synthesised input events).

**Confidence markers.** No marker = checked against the code or against
artifacts on disk while writing this file. **`[?]`** = taken from a project
document (`PROJECT.md`, `docs/devlog.md`, `docs/METRICS.md`,
`docs/ACTIVE_STAGE.md`) and not re-verified. **Every `[?]` must be resolved
before a reviewer sees it.**

---

## 0. Administrative facts

| field | value |
|---|---|
| Student | Жарківський Віктор Сергійович, group КНСШ-21, курс 2 |
| Speciality | «Системи штучного інтелекту», освітній рівень магістр |
| Topic (UA) | «Візуально керована навігація автономного агента в динамічному середовищі з перешкодами» |
| Topic (EN) | Vision-Guided Navigation of an Autonomous Agent in a Dynamic Environment with Obstacles |
| МКР supervisor | Гентош Леся Ігорівна (position — **TO FILL**) |
| Practice supervisor | доцент кафедри СШІ Вовк Олена Богданівна |
| Practice base | кафедра систем штучного інтелекту, НУ «Львівська політехніка» |
| Practice period | 10.08.2026 — 26.09.2026 |
| Defence window | 29.09.2026 — 04.10.2026, from 18:00 |
| Working name of the system | MountNav |

---

## 1. The topic, and why it was chosen

**The task.** Fly an agent through an ordered sequence of checkpoint rings
using the rendered screen image as the primary input, and emit keyboard and
mouse commands that complete the course. No access to the environment's
internal state through a programming interface: the target is found in the
pixels, tracked over time, and turned into camera-angle deltas delivered as
hardware input events.

**Why this framing.** Three properties of the problem, and each one is a reason
the topic is worth a thesis rather than an implementation exercise:

1. **Vision is the only channel.** The agent is denied the ground truth that a
   simulator would normally hand it. This is the condition a real robot works
   under, and it is what makes the task a perception problem rather than a
   control problem with a solved front end.
2. **The environment is dynamic and adversarial to perception** — changing
   light, weather, terrain occlusion, and several candidate rings visible at
   once.
3. **The success criterion is external and objective** — course completion time,
   measured by the environment itself, not by a loss function the work chose.

**The verification stand** is skyriding races in World of Warcraft. The
environment was chosen because it supplies all three properties at once and
because it has no official API to the player's state, which forces the problem
to stay purely visual. The methods do not depend on it: this is visual waypoint
navigation, the same problem shape as gate navigation for UAVs and for mobile
robotics [?].

**Stand-specific constraints that shaped the engineering.** The client renders
on Linux/Wayland; GNOME 49 removed the Xorg session entirely, so the legacy X11
screen-grab path returns black frames and capture had to move to PipeWire via
`xdg-desktop-portal` [?]. Input is delivered through `evdev`/`uinput` as real
hardware events.

**Non-goals**, stated in `PROJECT.md` §1 and worth repeating in the report
because they bound what the defence should be asked about: no end-to-end
reinforcement learning, no adversarial-attack research, no multi-agent, no
combat.

---

## 2. Problem statement, in thesis terms

Drafts for the presentation's «Загальна інформація» slide. **These need the
supervisor's approval — they are proposals, not settled wording.**

- **Мета роботи (goal).** To build and experimentally verify a method of
  vision-guided navigation for an autonomous agent through an ordered sequence
  of checkpoints in a dynamic environment with obstacles, using only the
  rendered image and without access to the environment's internal state.
- **Об'єкт дослідження (object).** The process of autonomous navigation of an
  agent in a dynamic environment on the basis of visual information.
- **Предмет дослідження (subject).** Methods and means of target detection,
  temporal tracking and control-signal generation for an agent moving through a
  sequence of checkpoints, and the metrics by which such an agent is evaluated.
- **Практична цінність (practical value).** A complete, working pipeline —
  capture, perception, policy, actuation — that runs on one consumer GPU
  (RTX 3070, 8 GB) in real time at 40–46 Hz, plus a measurement apparatus that
  is reusable for any agent evaluated by human-rescued flight.
- **Наукова новизна (novelty).** See §8. The defensible novelty is **not** the
  architecture; it is the finding that the evaluation metrics normally used for
  this class of agent measure the operator and the course rather than the
  policy, and the construction of metrics that do not.

---

## 3. The system

Four stages, each with a frozen contract [?]:

```
screen frame ──▶ perception ──▶ Detection ──▶ policy ──▶ action chunk ──▶ actuation
   PipeWire       YOLO + DINOv2   ring uv,     chunked      yaw/pitch      evdev/uinput
   40–46 Hz       two heads       presence     BC policy    deltas         hardware events
```

- **Telemetry addon.** An in-game addon renders a pixel strip carrying the
  player's state (facing, position, glide speed, vigor charges, race flags) as
  a checksummed 4-bit-per-channel ramp, which the recorder decodes from the
  same frame it captured. This is how ground truth is obtained without an API.
  `game_time` (the client's own clock) is the join anchor between the frame
  stream and the telemetry stream; `seq` wraps in about 9 minutes and must never
  be used for the join [?].
- **Perception (`perception_v2`).** Two-class YOLO detector plus two heads over
  a frozen DINOv2 backbone; the contract is `Frame → Observation → Decision →
  Detection` [?]. Output per frame: the current ring's screen coordinates, the
  next ring's coordinates, and presence flags.
- **Policy.** A chunked behavioural-cloning policy: it consumes a feature vector
  (detection coordinates and presence, telemetry, and derived temporal features)
  and predicts a chunk of `horizon = 8` future camera-angle deltas at
  `stride = 2`. **Verified from the checkpoints:** `vec_embed = 64`,
  `img_embed = 0` — the policy does not consume image embeddings directly, only
  the detector's output and telemetry.
- **Actuation.** Camera-angle deltas converted to raw `evdev` counts at
  **0.1253°/count (7.98 counts/degree)** — measured directly against the
  addon's `facing` telemetry at two very different injection rates and confirmed
  rate-independent [?]. Speed and abilities are driven by a separate rule-based
  controller, not by the learned policy [?].

**An architectural claim that is not yet a measured result**, and the report
must say so: both the race mode and the point-to-point mode emit a common
`NavTarget`, so the planner is target-agnostic. That unification is built and
flyable on the pure-pursuit path, but the agent that actually flies is the
chunked policy, which never constructs a `NavTarget`. It stands as an
architectural claim only (`PROJECT.md` §1).

---

## 4. The path — what was built, in order

History is legitimate material here and the report is expected to show it. Six
generations of policy and three of perception [?]:

| phase | what | outcome |
|---|---|---|
| 0–2 | addon, decoder round-trip, recorder, replay harness | 0 checksum failures across every recording [?] |
| 3 | loop skeleton, classical-CV perception | ceiling reached; classical CV could not hold a ring [?] |
| 4 | auto-labelling from the CV detector | **superseded** — the CV detector was not good enough to label from [?] |
| 5 | learned perception: frozen DINOv2, trained head, then YOLO | met 2026-08-21 [?] |
| 6 | traversability head | **deliberately not built** [?] |
| 7 | live actuator | done 2026-08-21, brought forward at the owner's request [?] |
| 8 | chunked action policy | built 2026-08-22, flies [?] |
| 9 | two-class perception, stages, labelling scheme | done 2026-08-23 [?] |
| 10 | DAgger, eval protocol, policy generations | 2026-08-24 → 2026-08-26 [?] |
| 11 | `perception_v2` | done 2026-08-26 [?] |
| 12 | rule-based speed controller and ability actuation | done 2026-08-27 [?] |
| 13 | dataset rebuild, gen5 | superseded 2026-09-08 [?] |
| 14 | **atlas / g6** — frozen recorder, clean recording set, matched baseline | current |

**Failures worth reporting, because they are what the work learned from:**

- **Phase 4 was superseded.** Auto-labelling from a weak detector produced
  labels no better than the detector, so the dataset had to be hand-labelled [?].
- **Phase 6 was never built**, deliberately: the traversability head had no
  measurement that would have told anyone whether it helped [?].
- **The clustering method was wrong for weeks.** Single-link clustering of
  takeover coordinates chained: its largest "cluster" was 150 onsets smeared
  along ~900 yards, with a centroid sitting in open air inside the loop where no
  flight ever passed. **Every 2-D cluster figure produced before 2026-08-28 is a
  chaining artifact and must not be quoted.** Replaced with Gaussian mean-shift
  (bandwidth 55 yd), which resolves the blob into four genuine spots [?].
- **A metric was wrong by 14×, undetected.** `takeover_pct` read from
  `policy.jsonl` on a compacted episode: compaction rewrites that file keeping
  takeover runs plus padding, so the numerator survives and the denominator does
  not. Measured on `g3_h4_rearm_wild`: **26.44% against a true 1.84%** [?].
- **A trainer would have trained on the held-out course** and called it the
  previous generation; caught on 2026-09-10 before any result was drawn from it [?].

---

## 5. The data

**The atlas (g6) recording set** [?]: 38 episodes, 124,313 ticks, 19 courses in
both directions, 0 decode failures, 0 `game_time` faults.

**Verified from the `g6_baseline` checkpoint** (`trained_at 2026-09-10
17:32:47`, `git_sha 4671d15`):

- 36 training episodes, **58,534 training chunks**, 2,529 holdout chunks;
- holdout is by episode, on the course `wild_preserve_stalom` (both modes), with
  `course_overlap_train_holdout: []` — **no course appears in both splits**;
- `g6_clean_dag_w30` (`trained_at 2026-09-16 19:29:08`) trains on 72 episodes
  and **83,620 chunks** against the same 2,529-chunk holdout.

**The holdout is a leak guard, not an unseen-terrain test** — and the report
must say so. `wild_preserve_stalom` shares terrain with the training course
`wild_preserve_circuit` [?].

**Storage scale**, useful as a "what this cost" figure: one uncompressed frame
is 1072 × 1920 × 3 = **6.17 MB**, so the dataset grows fast; the DAgger pruning
pass kept 8,919 of 31,019 frames (28.75%) and took 191.5 GB down to 55.1 GB [?].

---

## 6. Results — perception

- **YOLO reaches mAP50 = 0.961** on an episode-disjoint holdout and *cannot
  pass a route on its own* [?]. This pair is the single most useful result in
  the whole project for the defence, and §8 explains why.
- **Nothing measures temporal sustain or multi-ring disambiguation** — the two
  things completing a race actually requires. The detector holdout measures
  per-frame localisation only [?].
- **Per-frame → task-completion correlation was never built.** It is the exact
  measurement the perception argument needs, and its absence is an honest gap to
  declare at the defence [?].
- Detection rate on clean flights versus policy flights differs by ~20 pp; that
  gap drove targeted labelling of 1,844 frames sampled from detection blackouts
  rather than along the timeline [?].

---

## 7. Results — policy

### 7.1 Offline (verified — read from the checkpoints on disk)

Holdout metrics, `meta["holdout_metrics"]["policy"]`, all at `horizon = 8`:

| policy | rmse | rmse_yaw | amp_yaw | train chunks |
|---|---|---|---|---|
| `g6_baseline` | 0.7258 | 0.8086 | 0.6193 | 58,534 |
| `g6_clean_retrain` | 0.7258 | 0.8086 | 0.6193 | — |
| `g6_default_only` | 0.7380 | 0.8228 | 0.6033 | — |
| `g6_clean_dag` | 0.7390 | 0.8300 | 0.6243 | — |
| `g6_reverse_only` | 0.7466 | 0.8420 | 0.5252 | — |
| `g6_w30_hist4` | 0.7282 | 0.8162 | 0.6934 | — |
| `g6_w30_lastuv` | 0.7575 | 0.8525 | 0.7150 | — |
| `g6_w30_smooth` | 0.7639 | 0.8503 | 0.7014 | — |
| **`g6_clean_dag_w30`** | 0.7659 | 0.8514 | 0.6965 | 83,620 |
| `g6_w30_balanced` | 0.7703 | 0.8619 | 0.7563 | — |
| `g6_w30_evaltko` | 0.7714 | 0.8505 | 0.7071 | — |
| `g6_w30_stalomtko` | 0.7945 | 0.9038 | 0.8359 | — |
| `g6_clean_dag_w40` | 0.7980 | 0.8930 | 0.7831 | — |
| `g6_clean_dag_w50` | 0.8161 | 0.9124 | 0.8300 | — |

**Two facts from this table that the defence should lead with, not hide:**

1. **The trivial predictor wins.** On the same holdout, `repeat_prev` (emit the
   previous action again) scores **rmse 0.6876** against the best policy's
   0.7258. `zero` scores 0.9028 and `train_mean` 0.9028. The policy beats the
   degenerate baselines and loses to the trivial temporal one.
2. **Every offline error column rises monotonically with DAgger share**
   (0 → 9.7% → 30% → 40% → 50%: 0.7258 → 0.7390 → 0.7659 → 0.7980 → 0.8161),
   and the live ordering is the opposite — see 7.2. `g6_clean_dag_w30` is the
   owner's current reference model *despite* being offline-worse than the
   baseline.
3. `g6_clean_retrain` reproduces `g6_baseline` **bit-for-bit** — 126 of 126
   state-dict tensors, maximum difference 0 [?]. Reproducibility is
   demonstrated, not asserted.

### 7.2 Live (from the flight record) [?]

On the `wild_preserve_stalom` holdout course, two flights per model:

| model | takeover % | notes |
|---|---|---|
| `g6_baseline` | 14.8 / 12.6 | 0 policy-attributed losses; no recovery once off the line |
| `g6_clean_dag` | 11.7 / 9.0 | 1–3 policy losses per flight |
| `g6_clean_dag_w30` | 7.0 / 7.1 | held segments 1.98× reference time |
| `g6_clean_dag_w50` | 4.8 / 8.5 | all 25 rings passed; held-segment ratio 1.612 |

**This table cannot be read as a ranking, and the report must say why in the
same breath**: the later flights were flown under a later-rescue regime that
roughly doubled race time, and §8 shows `takeover%` moves 3.8× with the
operator's instructions alone. On the training course Emberflow the same two
models read 9.7 / 6.3% and 5.1 / 4.9% [?].

### 7.3 The executor result [?]

Same checkpoint, same course, same session, single-step versus
chunked-plus-ensemble execution:

- yaw reversals per second **2.80 → 1.02**;
- race time **106.1 → 105.7 s** (unchanged);
- takeover **12.3% → 15.8%** (worse).

**The executor transformed every smoothness metric and changed no outcome.**
`docs/METRICS.md` explicitly instructs that this must not be written up as "the
executor helped". That instruction is followed here.

---

## 8. The methodological result — the strongest material

`docs/METRICS.md` opens by stating that **metric selection turned out to be the
project's main scientific result** [?]. The evidence, in the order it should be
presented:

**(a) The protocol confound.** The eval protocol was changed to instruct "arm,
then do not touch the mouse", and the metric moved with the instruction [?]:

| run type | n | takeover% median | sgnY% median |
|---|---|---|---|
| free intervention (DAgger) | 7 | 48.0 | 19.3 |
| pre-protocol eval | 23 | 43.5 | 18.8 |
| eval protocol | 82 | **12.8** | 19.7 |

A **3.8× shift produced by a change in operator instructions.** Variance
explained by run type: `takeover%` 0.51, `sgnY%` 0.01. Consequence: no
`takeover%` comparison spanning 2026-08-24 is valid unless protocol-matched.

**(b) The best score was a failure.** `g3_h4_rearm_wild` scored the best
takeover ever recorded (1.8%) and failed the course; the operator's own note
reads that they did not intervene and it failed at the hard section. A second
case, `eval_show_g5big_vak5`, scored 3.4% — the lowest ever on that course — and
did not finish [?].

**(c) Completion carries no information — measured.** Permutation test, 25
discordant same-policy pairs, 2,000 draws: a DNF and a finish **of the same
policy** differ no more than two finishes do (p = 0.57–0.74 across four
metrics). The evidence criterion is therefore **duration, not completion** [?].

**(d) Offline ranking does not transfer — six documented occasions**, and the
α/τ square was run twice, once on contaminated data and once on data rebuilt
clean; it reproduced the same offline ordering both times and the live ordering
disagreed both times. **Clean data reproduced the ranking without redeeming
it** [?]. The g6 DAgger-share result in 7.1 is the seventh occasion and the
cleanest one.

**(e) What was built instead.** The takeover-disagreement family, measured only
during operator-intervention ticks, where the policy's prediction continues
while injection is suspended — so the policy's intent and the operator's
correction are recorded simultaneously. Coverage is 100% of rows in all 116
sidecar episodes [?]. The strongest term is `p/hY` (the ratio of what the
policy wanted to what the operator delivered), validated by permutation test
(share by policy 0.52, p = 0.003; split-half r = 0.61) [?].

- **Standing finding: `p/h` is under 1.0 everywhere.** Every generation
  under-commits relative to the operator at exactly the moments the operator
  intervened [?].
- **`commit` = |yaw| ÷ yaw-reversals-per-second** is the project's own
  construction: amplitude and stability are each individually gameable, their
  ratio is not [?].
- **Honest limits, and they belong on the slide.** `sgnY%` has split-half
  r = −0.00 within a flight — **a single flight is not quotable as a model's
  value** [?].

**(f) Failures are the course's, not the model's.** Mean-shift clustering of 330
takeover onsets over 33 flights and 21 models gives 13 clusters at 40–105 yd
resolution. **Not one is a single-model cluster; the minimum is 5 of 21
models.** `own%` ≈ 0 [?]. Restated on the ring map: rings 3, 4, 6, 10, 23, 24
take takeovers in 5–6 of 6 flights, 8 rings are hit by all three models, `own%`
by ring is 5–15% and 0% by cluster [?].

**Consequence, and this is the project's most useful engineering conclusion:**
the headroom is not in the model matrix. The clustering produced *the first
concrete data-collection instruction the project has produced* — not "collect
more data" but these coordinates [?].

**(g) Turn sharpness does not predict failure** (ρ ≤ +0.26); the sharpest turn
on the route, 97°, is followed by a segment with no takeover at all [?].

**(h) Held segments are good.** On stretches the policy held unaided, it tracks
the human line to **3.3–3.6 yd mean deviation**, against 32–38 yd on segments
where the operator took over — while running 13–27% slower than the reference
line [?].

---

## 9. Three hypotheses — candidates

The presentation template requires exactly three, each confirmed or refuted
**with a number**. These are drafts; the owner must confirm which three were
actually declared at the earlier (проектно-технологічна) practice, because the
defence asks specifically about those.

**H1. A learned per-frame detector that scores well on a held-out set is
sufficient to navigate a route.**
*Refuted.* YOLO reaches **mAP50 = 0.961** on an episode-disjoint holdout and
cannot pass a route on its own [?]. Per-frame localisation and temporal
sustain are different problems, and only the first was being measured.

**H2. Offline holdout error ranks policies for live flight.**
*Refuted, repeatedly and on clean data.* Six documented occasions where the
ranking inverted [?], plus the g6 result verified here: offline error rises
monotonically with DAgger share (0.7258 → 0.8161), while the owner's live
reference model is `g6_clean_dag_w30`, which is offline-worse than both the
baseline and the natural-share model it is meant to improve on. The trivial `repeat_prev` predictor beats every trained policy offline
(0.6876 vs 0.7258) and cannot fly at all.

**H3. Remaining failures are a property of the model, so a better model fixes
them.**
*Refuted.* `own%` ≈ 0 across every generation: of 13 failure clusters at
40–105 yd resolution over 21 models, **not one is owned by a single model**,
and the same holds ring-indexed (5–15% by ring, 0% by cluster) [?]. Failures
are course-intrinsic; the actionable output is target coordinates for data
collection, not another architecture.

**A note on how to present three refuted hypotheses.** All three are negative
results, and that is a strength, not a weakness, provided they are framed as
what they are: each one is a measurement that redirected the work, and each has
a number attached. The alternative framing — H2 restated positively as "a
metric measured during operator intervention separates policies where
`takeover%` cannot" — is available if the supervisor prefers a confirmed
hypothesis among the three; the supporting number is the permutation validation
(share by policy 0.52, p = 0.003, split-half r = 0.61) against `sgnY%`'s
split-half r = −0.00 [?].

---

## 10. Analogues — **THE REAL GAP**

The presentation template requires two tables: «Огляд наукових робіт» (works
used, what was taken from each) and «Порівняння аналогів» (competing systems
against 5 characteristics including cost).

**The repository contains no bibliography.** Searched: `PROJECT.md`,
`docs/*.md`, `docs/registration/*`. There are component names (DINOv2, YOLO,
ACT-style chunked policies, DAgger, behavioural cloning) but no citations, no
reference list, and no comparison of competing systems.

This is the one part of the practice report that cannot be assembled from the
repository. It needs a literature pass. Candidate axes for the analogue
comparison, from the shape of the work:

| candidate class | examples to find | axis where MountNav differs |
|---|---|---|
| API-based game agents | bot frameworks reading game memory / API | MountNav is pixels-only, no API |
| End-to-end RL agents in games | Atari / VizDoom / MineRL lineage | MountNav is imitation, not RL; explicit non-goal |
| Visual UAV gate navigation | autonomous drone racing | same problem shape, real cameras, has ground truth |
| Imitation / chunked action policies | ACT, diffusion policies | the direct methodological ancestor |
| Commercial game automation | input-macro tools | no perception, no generalisation |

Characteristics for the comparison table: pixels-only input (yes/no), needs
environment API (yes/no), real-time on consumer hardware (yes/no), transfers
to an unseen course (yes/no), cost.

**Owner's decision needed:** do the literature search here, or supply the
reading list already gathered for the МКР.

---

## 11. Readiness — what the defence is actually assessing

The supervisor's letter requires the report to reflect **95–100% readiness** of
the МКР, and the presentation to give a completion percentage per chapter.

**The chapter structure of the МКР does not exist yet in any document in this
repository.** Slides 7, 10 and 14 (per-chapter results and percentage) cannot be
filled until it does. This is the second blocking gap, after §10.

What can be said about readiness on the engineering side:

- **Built and working:** capture, telemetry decode, recorder (frozen format),
  perception, chunked policy, actuation, speed controller, live control UI,
  evaluation apparatus, ring-map metrics.
- **Measured:** everything in §§6–8.
- **Deliberately not built:** traversability head; A→B point-to-point mode;
  ground-mount generalisation.
- **Known open:** per-frame → task-completion correlation (§6);
  `FallbackDetector`'s benefit over either detector alone — no ablation exists
  [?]; whether `p/hY` becomes a ranking metric and at what sample size [?].
- **The honest headline:** the system flies every course under bounded human
  rescue, and no model yet completes the holdout course unaided. The evidence
  criterion the project adopted is duration under rescue, not completion, and
  §8(c) is the measurement that justifies it.

---

## 12. Open — needs the owner

1. **Гентош Л.І.'s position** for the title slide.
2. **Which three hypotheses were declared at the проектно-технологічна
   практика.** The template asks about those specifically; §9 proposes three
   from the evidence, but if a different three were registered, those are what
   the defence will ask about.
3. **The МКР chapter structure** — needed for the per-chapter slides (§11).
4. **The literature** — §10, the only part that cannot come from the repository.
5. **Whether `wild_preserve_stalom` may be called a holdout at the defence**
   without the terrain-sharing caveat. Recommended: state the caveat; a reviewer
   who finds it unaided is worse than one who is told.
