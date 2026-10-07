# МКР — пояснювальна записка: план

Drafted 2026-10-05 against `docs-infra` @ `1b03f81` (main `bde0ee5` merged).
**Status: proposal, awaiting the owner's agreement.** Nothing is written into
`МКР_записка.docx` until this plan is agreed.

Working language of this file is English; the thesis is Ukrainian, the
ABSTRACT page English. Section titles below are given in the form they will
take in the document.

## Files

| file | what |
|---|---|
| `../templates/Шаблон_магістерської_роботи_2026.dotm` | the department's original Word template, received 2026-10-05, read-only. Never edited |
| `МКР_записка.docx` | the working copy: the `.dotm` saved as a plain `.docx`, byte-for-byte the same parts with only the content type changed. The thesis is built into it |
| `PLAN.md` | this file |
| `REFERENCES_SOURCE.md` | the bibliography, every field checked, with the record it came from |

## What the template actually contains, and what it means for the build

- **Section order and page budget** (template, Таблиця 1.1): титульний 1,
  завдання 2, анотація 1, abstract 1, зміст 1–2, вступ 2–5, розділ 1 10–15,
  розділ 2 15–25, розділ 3 15–25, висновки 1–2, джерела 1–2 (**15–30
  посилань, за алфавітом, на кожне є посилання в тексті**), додатки 0–50;
  total 50–95 pages without the appendices.
- **The original `.dotm` carries everything the template asks for.** The
  nine named styles exist (`Header_Level_1/2/3`, `Main_Text`, `Marked_List`,
  `Numbered_List`, `Figure_Title`, `Table_Title`, `References`), built on
  `Normal`: Times New Roman 14 pt, line spacing 1,5, first-line indent
  1,27 cm, justified. Margins are 2,5 / 1,5 / 1,5 / 1,5 cm (left / right /
  top / bottom). The contents page is a real field, `TOC \h \z \t
  "Header_Level_1;1;Header_Level_2;2;Header_Level_3;3"`, and citations are
  `REF` cross-reference fields to the reference list, as the template asks.
  The template contains no macros.
- Section and subsection numbers are **typed into the heading text**
  («1.1. …»), not generated. Figures are «Рис. 1.1. …» in `Figure_Title`,
  tables «Таблиця 1.1. …» in `Table_Title`, formulas sit in a two-cell
  borderless table with «(2.1)» on the right.
- **The sample formula is an Equation Editor 3.0 OLE object.** Current Word
  cannot edit that format: it was removed in 2018 over a security
  vulnerability. Formulas will be native Word equations in the same two-cell
  layout.
- Yellow highlight marks the fields to fill on pages 1–3. The template says
  to remove the highlight once filled.
- **Build:** the text is written as Markdown under this folder. A build
  script puts it into the working copy using the template's own named styles,
  and Word refreshes the contents page on opening. The script is document
  tooling under `docs/academic/`, like `practice/deck_assets/md2docx.py`; it
  is not system code.

## Front matter

| page | content | source | open |
|---|---|---|---|
| Титульний аркуш | topic, group КНСШ-21, student, supervisor Гентош Л.І., head of department | `practice/01_титулка.docx` | head of department name and title (template has «В.о. завідувача кафедри СШІ Олег БАСИСТЮК», which may be generic) |
| Завдання (2 pp) | items 1–7 and the календарний план | `practice/02_завдання_v2.docx`, the seven tasks in `practice/review/REVIEW_2026-09-24.md` §2 | the university order number and date for the topic; submission date (template has 26.11.2026); вихідні дані; перелік графічного матеріалу; consultants |
| АНОТАЦІЯ | one page, Ukrainian: student, topic, object, subject, method, result, size (pages / figures / tables / references), keywords | written last | — |
| ABSTRACT | the same, English, one page (defence in Ukrainian) | written last | confirm the defence is in Ukrainian; if not, ABSTRACT becomes 10–15 pp |
| ЗМІСТ | generated | — | — |

## ВСТУП (3–4 pp)

The template requires these paragraphs in bold-lead form: актуальність,
мета, задачі, об'єкт, предмет, методи дослідження, наукова новизна, практична
цінність, особистий внесок, апробація результатів. Aim, object, subject,
novelty and practical value are the supervisor's wording of 2026-09-24,
used verbatim.

- **Актуальність.** Why navigation from the image alone, without access to
  the environment's internal state, matters, and why temporary loss of the
  checkpoint from view is the hard case. Grounded in the drone-racing and
  game-agent literature, not in the testbed.
- **Мета, задачі (7), об'єкт, предмет, новизна, практична цінність.**
  Verbatim from `practice/review/REVIEW_2026-09-24.md` §1–2. Certificate
  № 150811 of 10.09.2026.
- **Методи дослідження.** Imitation learning (behavioural cloning with
  iterative operator corrections), deep convolutional and self-supervised
  vision models, statistical analysis of live trials. One paragraph.
- **Особистий внесок, апробація.** One paragraph each.
  **Open:** any publication, conference abstract or talk to list under
  апробація. If there is none, the paragraph names the practice defence and
  the copyright registration.
- **Структура роботи.** Chapters, page/figure/table/reference counts.

## РОЗДІЛ 1. АНАЛІЗ МЕТОДІВ ВІЗУАЛЬНО КЕРОВАНОЇ НАВІГАЦІЇ АВТОНОМНИХ АГЕНТІВ (12–14 pp)

Task 1. Template type: аналітичний розділ.

**1.1. Задача візуально керованої навігації автономного агента в динамічному
середовищі.** Defines the task: pass an ordered sequence of checkpoints, with
the camera image as the main input and no access to the environment's state.
Says what makes the environment dynamic and what counts as an obstacle, and
introduces the testbed (a commercial 3D environment, flight mode) only as the
verification environment. *Source:* `practice/04_звіт_v2.md` §1.3–1.4,
`PRACTICE_SOURCE.md` §1. *Refs:* Hanover, Loquercio (DroNet), Muzychenko.

**1.2. Методи виявлення контрольних точок маршруту.** Gate detection as the
standard perception step in drone racing, single-stage detectors (YOLO) and
self-supervised visual features (ViT, DINOv2) as the two families this work
draws on. Ends with the evidence that pretrained encoders suit game imagery,
and with the detection metrics (mAP) used later. *Refs:* Redmon, Jocher,
Dosovitskiy, Oquab, Hanover, Loquercio 2020, Schäfer, Lin (COCO), Koval.

**1.3. Формування керувальних дій на основі навчання з демонстрацій.**
Behavioural cloning from ALVINN to end-to-end and conditional driving, and its
two known failure modes: covariate shift, handled by DAgger and its
human-gated variant, and causal confusion / copycat behaviour. Then predicting
action sequences instead of single actions (ACT, Diffusion Policy).
*Refs:* Pomerleau, Bain & Sammut, Bojarski, Codevilla ×2, Ross, Kelly,
de Haan, Zhao, Chi, Osa, Hussein, Kanervisto.

**1.4. Навчання з підкріпленням як альтернатива.** Why reinforcement learning
is not used. The commercial environment exposes no interface and runs only in
real time, which is the constraint Pearce & Zhu state for their own setting.
Swift and pixel-based Atari agents are given as the RL counterparts that rely
on a simulator or an emulator. *Refs:* Sutton & Barto, Mnih, Kaufmann 2023,
Pearce.

**1.5. Аналіз наявних аналогів.** The comparison table: Swift, CS:GO BC,
VPT, API bots, input macros and MountNav, rated on the input, independence
from an interface, learning from demonstration, real-time operation,
generalisation and cost. Strengths and weaknesses stated plainly, including
where MountNav is weaker (generalisation not demonstrated, data ~28× smaller
than CS:GO BC's and >10⁴× shorter than VPT's video, no unaided completion). *Source:* `04_звіт_v2.md`
§2.2–2.3, `PRACTICE_SOURCE.md` §10.2.

**1.6. Напрями удосконалення та постановка задачі дослідження.** From the
gaps in 1.2–1.5 derives the direction this work takes: let the contribution of
the image depend on whether the checkpoint is seen. Restates the problem
formally (inputs, outputs, the visibility condition) so that chapter 2 can
build the method on it.

**1.7. Висновки до розділу 1.**

## РОЗДІЛ 2. МЕТОД ВІЗУАЛЬНО КЕРОВАНОЇ НАВІГАЦІЇ З УРАХУВАННЯМ ВИДИМОСТІ КОНТРОЛЬНИХ ТОЧОК (18–22 pp)

Tasks 2, 3, 6. Template type: дослідницький розділ. This chapter carries the
formulas.

**2.1. Структура системи візуально керованої навігації.** The pipeline:
capture → telemetry decode → checkpoint detection → policy → executor →
actuation, with one architecture figure. The eight design decisions, each with
the alternative it rejected. *Source:* `PRACTICE_SOURCE.md` §3.2, §3.4, §3.5.

**2.2. Формування набору даних.** Telemetry without an interface (the pixel
strip, 11 fields), exact action labels from the operator's real input,
synchronisation on `game_time`, the frozen recorder format. The data itself:
clean demonstrations, operator corrections recorded as takeover spans, ring
maps in world coordinates, and the holdout course with its limitation.
*Source:* `PRACTICE_SOURCE.md` §3.3, §5; `04_звіт_v2.md` §3.2.

**2.3. Виявлення контрольних точок маршруту.** The two-class (current /
next) detector, the path from the hybrid DINOv2 head to YOLO11, the labelled
set and its metrics. Ends with what per-frame detection quality does *not*
predict about the flight, which motivates 2.6. *Source:* `PRACTICE_SOURCE.md`
§4.2, §6.

**2.4. Удосконалений метод формування послідовності керувальних дій.** The
core of the work. Inputs are the 18-element feature vector and the frozen
ResNet-18 image features, and the output is an 8-step chunk of camera-angle
increments. The sliding gate, `img · (1 − (1 − α) · present)` with α = 0,10,
lowers the image's contribution about tenfold while the checkpoint is
detected and releases it when the checkpoint is lost. Formulas for the fusion,
the gate, the temporal ensemble and the deterministic speed rule.
*Source:* `src/mountnav/policy/model.py` (verified 2026-10-05: `gate_alpha`
0.1, `gate_cols` [14, 15], `horizon` 8, `img_embed` 0 = raw 512-d ResNet-18
features, frozen backbone); `PRACTICE_SOURCE.md` §3.6–3.9.

**2.5. Навчання з демонстрацій і виправлень оператора.** The loss and the
training procedure, and aggregating the operator's corrections DAgger-style.
Oversampling corrections to a set share (natural 9,7 %, 30 %, 40 %, 50 %) is
the controlled variable for chapter 3. *Source:* `docs/devlog.md` 2026-09-16
entries, `scripts/train_policy*.py`.

**2.6. Показники оцінювання результатів навігації.** The metrics and why each
is there: share of time under operator takeover, deviation from the reference
trajectory, checkpoint passage on the 25-ring route, the held-segment ratio,
and the share of control toward the target. The methodological finding goes
here: offline RMSE rewards hedging, and under human-rescued evaluation the
obvious metric partly measures the operator. Task 6. *Source:*
`PRACTICE_SOURCE.md` §8, `04_звіт_v2.md` §3.6.

**2.7. Висновки до розділу 2.**

## РОЗДІЛ 3. ПРОГРАМНА РЕАЛІЗАЦІЯ ТА ЕКСПЕРИМЕНТАЛЬНЕ ДОСЛІДЖЕННЯ (18–22 pp)

Tasks 4, 5, 7. Template type: розділ апробацій та результатів (the template
opens it with «засоби реалізації» and «вимоги до ТЗ/ПЗ»).

**3.1. Засоби реалізації та вимоги до апаратного забезпечення.** Python,
PyTorch, torchvision, Hugging Face Transformers, Ultralytics, OpenCV, evdev,
the PipeWire capture path, and the single consumer GPU (RTX 3070, 8 GB). Size
of the codebase. *Source:* `PRACTICE_SOURCE.md` §3.1, imports in `src/`.

**3.2. Архітектура програмної системи.** The modules under `src/mountnav/`,
the recorder, the labelling and viewing tools, the live control loop and its
safety guards. Includes the class diagram the task sheet lists as graphic
material, and the copyright registration. Task 4.

**3.3. Часові характеристики програмної реалізації.** Loop rate (40–46 Hz),
the stall analysis, and what limits the rate. Task 7, part 1.
*Source:* `PRACTICE_SOURCE.md` §11.1 (`[?]` there, to verify),
`docs/devlog.md` 2026-09-17.

**3.4. Методика експериментального дослідження.** Courses, the holdout,
pre-registered flight cards with stated predictions and verdicts, same-session
control flights, and the rescue-regime confound that made them necessary.
*Source:* `PRACTICE_SOURCE.md` §8, §9.5, §11.2.

**3.5. Вплив поєднання візуальних ознак і телеметрії.** The dose-response
result: the share of control toward the target falls from 92,6 % to 75,5 % as
the image branch's influence grows (human 86,9 %), which justifies damping
the image while the target is visible. Also the share of takeovers that began
with the target visible. Task 5. **Open, see decision 3.**

**3.6. Вплив частки даних виправлень оператора.** Holdout error against
correction share (0 / 9,7 / 30 / 40 / 50 %) set beside the flight results.
The two orderings disagree, which is the evidence behind 2.6. Task 5.
*Source:* `docs/devlog.md` 2026-09-16 [21:05], 2026-09-18 entries; checkpoints
in `data/models/atlas/policies/`.

**3.7. Проходження маршруту та просторовий розподіл відмов.** The ring map:
263 takeover events in 22 flights form 8 clusters, four of them shared by all
ten models. How takeover onsets break down (ring behind / ahead but undetected
/ close miss), and the speed rule against the human pilot (2,42 against 15,3
presses per race). *Source:* `04_звіт_v2.md` §4.4–4.5, `PRACTICE_SOURCE.md`
§7.3, §11.3.

**3.8. Обмеження застосування.** Behaviour after the checkpoint is lost,
pitch that cannot be verified from the telemetry, a holdout that shares
terrain with a training course, and no unaided completion of the holdout.
Task 7, part 2. *Source:* `PRACTICE_SOURCE.md` §11.3, §11.5;
`04_звіт_v2.md` §1.6.

**3.9. Висновки до розділу 3.**

## ВИСНОВКИ (1–2 pp)

Seven numbered conclusions, one per task, each with its number. These extend
the five practice conclusions in `04_звіт_v2.md` §5.

## СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ

ДСТУ 8302:2015, alphabetical. **35 entries, every field checked on
2026-10-05** against Crossref, arXiv or the official proceedings. Each entry
is in `REFERENCES_SOURCE.md` with the record it was checked against. The
template asks for 15–30, so five should go or the excess should be agreed with
the supervisor. The weakest candidates are Bradski (OpenCV), Wolf
(Transformers), Kingma (Adam), Deng (ImageNet) and Bojarski.

Changes to the 10 entries in the practice report: VPT gains its DOI; Ross and
Schäfer gain official URLs; access dates move to 05.10.2026. Notes on four
entries:
- **Ultralytics:** «Версія 11.0.0» names the YOLO11 model family. The package
  that actually ran is `ultralytics` 8.4.126.
- **«de Haan»:** filed under D. Move it to H if the department files by the
  main surname.
- **Diffusion Policy:** the RSS 2023 version is cited. An extended IJRR 2025
  version also exists.
- **Bain & Sammut:** the year is 2000, not the 1999 often seen in citations.

The template requires a citation in the text for every entry, so each
section's *Refs* line above is that section's citation budget. **Reading the
works is still owed**: a checked citation does not establish what the thesis
says a work contains. At minimum read the five ★ works in
`practice/PRACTICE_SOURCE.md` §10.1 before chapter 1 makes claims about them.

## ДОДАТКИ

- **Додаток А.** Фрагменти вихідного тексту програми, drawn from
  `docs/registration/CODE_FRAGMENTS.md`.
- **Додаток Б.** Свідоцтво про реєстрацію авторського права № 150811.
- **Додаток В.** Ілюстративний матеріал до захисту (the slides).

## Figures (working list, ~20)

The pipeline architecture; the telemetry strip; detector examples (current /
next); the gate diagram; the policy architecture; the dose-response chart; the
correction-share chart; the Stalom ring map (`practice/deck_assets/stalom_map.png`);
the class diagram; the loop-timing plot; the takeover-onset breakdown.

## Decisions for the owner

1. **Chapter and section titles** as above, or keep the template's generic
   chapter names.
2. **Build approach:** Markdown source + build script into the template's own
   styles (recommended), or direct editing of the copy in Word.
3. **The image-branch number.** The aim and the novelty rest on combining
   image and telemetry by visibility. The only current support covers half the
   gate: damping the image when the target is seen. The 1,068 → 0,891 RMSE
   comparison was retracted by the project on the day it was measured, and it
   is v1 (2026-08-24; the practice documents call it gen2, wrongly). One g6 training run without the image branch, on the current recipe,
   would give chapter 3.5 its own current number. That run belongs on the
   development side. Run it, or write 3.5 with the limitation stated?
4. **Freeze point for numbers:** chapter 3 quotes results up to a named
   commit / date. Which one, and is another flight round planned before it?
5. **Administrative:** order number and date for the topic, submission date,
   head of department, consultants, апробація.
