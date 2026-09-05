# Deprecated

Documents that stopped being true, stopped being used, or were only ever
scaffolding for a decision that has since been taken. **Nothing here is
current.** Nothing here should be cited to justify a present-day choice.

This file is a **pointer and a lifecycle record** — what each document was,
when it was last touched, whether it was actually used, and when it stopped.
It deliberately does **not** summarise their contents. If you need what a
document *says*, open it; if you need what the project *concluded*, read
`docs/devlog.md`, which is the record.

Retired 2026-09-02, first pass of the maintenance round.

## A caveat on dates, stated once

**"Created" is not recoverable for most of these.** The repository's history
was flattened by a catch-up snapshot on 2026-08-27 that added nearly every
document in a single commit, so git reports 26 of 29 docs as "created
2026-08-27" regardless of when they were written. `docs/devlog.md` only begins
2026-08-24, while the oldest file here was last touched 2026-08-16.

So the columns below are what can actually be evidenced:

- **last touched** — filesystem mtime. A lower bound on when it was still
  being written, not a creation date.
- **used** — the date range of `docs/devlog.md` entries that mention the file
  by name. "never" means no devlog entry ever referenced it; that is evidence
  of low reach, not proof it went unread.

Where a claim could not be evidenced, it is left out rather than guessed.

---

## planning/ — scaffolding for decisions already taken

| file | last touched | used | what it was | why it stopped |
|---|---|---|---|---|
| `ideas.md` | 2026-08-16 | never | Unscoped idea backlog, self-described as "not scoped, not committed" | Oldest file in the project. Superseded by `PROJECT.md`'s phase plan, which is scoped and committed |
| `ROADMAP.md` | 2026-08-23 | never | Improvement roadmap and progress tracker | Superseded by `PROJECT.md`, which became the single source of truth for scope, architecture and build phase |
| `during_perceptionv2_redesign.md` | 2026-08-25 | never | Transient working note taken while the perception_v2 redesign was in flight | Named for its own window. The redesign landed; `docs/PERCEPTION_V2.md` is the durable record and is still cited by `src/mountnav/perception_v2/` |
| `ARM2_PLAN.md` | 2026-08-27 | 2026-08-27 | Cost/benefit plan for the "Arm 2" dataset option (new cleans + old cleans + takeover) | A planning document for one round's dataset decision. The decision was taken; the plan was not carried forward |
| `DONE_label_view_ui_tasks.md` | 2026-08-23 | never | Early task list for the label_view UI build | Finished task list from the early dev stage. Work landed; the list did not outlive it |
| `DONE_label_view_detections_tasks.md` | 2026-08-23 | never | Early task list for the label_view detections work | Same. Its filename had drifted from what the code cited (`docs/label_view_detections_tasks.md` vs the `DONE_` prefix on disk), leaving **15 dangling references** across `src/` and `tests/` — repaired to this location during retirement |

## sessions/ — one-off audits, valid only for the day they ran

| file | last touched | used | what it was | why it stopped |
|---|---|---|---|---|
| `LABELING_SESSION.md` | 2026-08-26 | never | Notes from a single labelling session | Session-scoped. The durable labelling contract is `docs/LABELING.md`, still cited by 8 source files |
| `TEST_AUDIT.md` | 2026-08-27 | never | Audit of the test suite, dated in its own title | A snapshot of a suite that has since changed — it audited a tree whose test count has since moved to 1108 |
| `UI_PERFORMANCE.md` | 2026-08-24 | 2026-08-24 | Investigation into label_view/live UI slowdown. Self-marked **RESOLVED 2026-08-24** | Root cause was environmental, not code: Xwayland realization cost degrades across a session, 250x with no code change. Closed. **Still cited by four live source files** — see below |

## defense/ — МКР2 presentation material, retired 2026-09-02

The mid-term qualification defense (presented 2026-08-28, passed) and everything
produced for it: speech script, anticipated Q&A, handover document, showcase
flight card, the figure-rendering tools, and the deck.

Retired as a whole once the event was over — it is a record of one
presentation, not a working reference. It stays frozen: defense material is
never retro-edited to match a later understanding.

**Its figures and `deck_final.pdf` are gitignored, not committed** — see
`figures/` below and the `.gitignore` note.

Per-file contents are indexed one level down, in `defense/mkr2/README.md`
(speech, Q&A, handover, showcase card, and the four recovered figure tools).

## cards/ — flight cards split from a document that outlived them

| file | last touched | used | what it was | why it stopped |
|---|---|---|---|---|
| `G4_TEST_CARD.md` | 2026-08-27 | 2026-08-27 | g4 + the rewritten speed rule | Round finished. Superseded by gen5; the speed rule it tested has since gained escalation, recharge and an absolute SLOW re-arm |
| `RERUN_CARD.md` | 2026-08-27 | 2026-08-27 | The 2026-08-27 rerun round, after the SLOW re-arm fix | Round finished |
| `WILD_FLIGHT_CARD.md` | 2026-08-27 | 2026-08-27 | Policy flights on the wild course | Round finished |
| `RACE_CARD.md` | 2026-08-25 | 2026-08-25 | 4-race eval batch, 2026-08-24 | Round finished. Still cited by `PROJECT.md` for *why* it asks for a race's gate count — the denominator problem outlived the card |
| `POLICY_CHEATSHEET.md` | 2026-08-24 | never | A model index, not a flight card — the format document said so itself | Indexed pre-gen5 policies. No devlog entry ever referenced it |
| `SPEED_RULE_FLIGHT_CARD_2026-08-27.md` | 2026-08-27 | 2026-08-27 | The flight-card half of `SPEED_RULE_CHEATSHEET.md` — three planned flights and their pre-flight predictions | Split out 2026-09-02 when that file became the speed-control mechanic spec. **Its Actual results were never filled in**, and predictions are never edited after the fact, so it is preserved verbatim. The mechanic has since gained escalation, recharge, and an absolute SLOW re-arm, so its predictions describe a rule that no longer exists in that form |

## results/ — per-round result records, 2026-08-24 to 2026-08-26

Eleven records from the v1/gen2-era rounds. Every one is superseded as *current
evidence* by later generations, and their findings were folded into
`docs/devlog.md` at the time.

| file | last touched | used |
|---|---|---|
| `2026-08-24_recovery_holdout_mixes.md` | 2026-08-24 | never |
| `2026-08-25_knob_round.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_wild_preserve_flights.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_combo_round.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_combo_flights.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_ablation_round.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_eval_round.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_ev2_flights.md` | 2026-08-25 | 2026-08-25 |
| `2026-08-25_takeover_map.md` | 2026-08-25 | 2026-08-25 .. 2026-08-28 |
| `FLIGHT_CHEATSHEET.md` | 2026-08-25 | 2026-08-25 |
| `NEXT.md` | 2026-08-26 | 2026-08-26 |

Two carry a warning worth keeping attached to them:

- **`NEXT.md` carried a stale holdout** that silently produced a 3×-smaller,
  non-comparable training set. It is retired partly *because* it was wrong and
  was still being read.
- **`2026-08-25_takeover_map.md`** is the only file here still referenced after
  its own round (devlog, 2026-08-28) — the takeover-map work continued, and its
  current form is `docs/VAKTHROS_FAILURE_MAP.md` and `scripts/takeover_map.py`.
  The clustering method used in this old version was later found to be
  **chaining**, so its clusters do not agree with the current ones.

## findings/ — results that stopped driving development

| file | last touched | used | what it was | why it stopped |
|---|---|---|---|---|
| `VAKTHROS_FAILURE_MAP.md` | 2026-09-01 | 2026-08-28 | The vakthros failure-cluster result — 13 clusters over 325/330 takeover onsets, **0 owned by a single model**, min 5 / median 13 of 21 models per cluster, stable across bandwidths 40–120 yd and replicated on three other courses | Presented at МКР2 and not carried into gen6 planning. **The finding still holds** — it is retired because it no longer drives a decision, not because it was superseded. Emitted by `../defense/mkr2/tools/render6.py` from the same computation as the figure, so document and picture cannot disagree. Cite it on demand; do not re-derive it casually, the clustering method matters (single-link chains, mean-shift does not) |

## models/ — the record of deleted checkpoints

Unlike everything else here, this documents artifacts that **no longer exist**
rather than documents that stopped being useful.

| file | covers | why it exists |
|---|---|---|
| `RETIRED_POLICIES.md` | 107 policy checkpoints, 4.06 GB, deleted 2026-09-05 | The checkpoints are gone; this is what remains of them |
| `RETIRED_MVP_STAGE.md` | the whole `mvp` stage — 13 files, 288 MB, deleted 2026-09-05 | Same. Includes the stage README verbatim, and why a stage kept *for reproducibility* was deleted once its episodes were |

It carries the `scripts/model_registry.py --archived --md` table taken
immediately before deletion — derived from each checkpoint's own `meta`, so it
could not drift — plus the eight `retired_*/` and `archive_*/` READMEs that
existed (5 of the 13 directories had none), verbatim,
which were the only account of what each group was and what it measured.

**It also records a convention this deletion broke.**
`data/models/hybrid/README.md` states that retiring a checkpoint here is *"a
move and never a delete"* — moving it into a `retired_*/` subdirectory drops it
from every dropdown while leaving it loadable by explicit path. Those thirteen
subdirectories were that mechanism working as designed, and were deleted anyway
on the owner's instruction, trading ~4 GB of lineage for a tree holding only
what the next generation stands on. A checkpoint named in that file **cannot be
reloaded**.

Kept live: `g3_pass_split`, `g5_bigdata`, `g5_gen3clean`, plus all 9 YOLO and
13 DINO weights. The three operating-point files were verified byte-identical
after the deletion — their md5s are recorded in the lineage of every emitted
detection set, and a change throws SENSOR MISMATCH on every flight.

## inventory/ — generated census output

| file | last touched | used | what it was |
|---|---|---|---|
| `episodes_2026-08-27.json` | 2026-08-27 | never | Machine-generated episode census from the 2026-08-27 data audit |
| `gen5_plan_rows.json` | 2026-08-27 | never | Generated row set for the gen5 plan |

Both are regenerable output, dated in their own filenames. They had been
pending a keep/discard decision since 2026-08-27 without one being taken.

## figures/ — exploration variants, МКР2 defense

Ten PNGs (~25 MB) produced while choosing how to render the vakthros failure
map for the МКР2 deck. **None of them were presented.** The four that were
remain in `docs/deprecated/defense/mkr2/figures/`.

**No longer regenerable.** `docs/deprecated/defense/mkr2/tools/` produced them
from `data/episodes/`, and the 2026-09-05 retirement deleted 138 of the 151
episodes — including every one those figures were drawn from. The tools still
parse; they have nothing left to read. Retired here rather than deleted, which
is now the only reason they exist at all.

---

## Four files here are still cited by live code, on purpose

Retired does not mean unreferenced. These citations were repaired to point
here rather than deleted, because they explain *why a piece of code is shaped
the way it is* — and that reason does not expire just because the
investigation closed:

- `sessions/UI_PERFORMANCE.md` ← `viewer/picker.py` (the runtime hint printed
  when layout exceeds 1 s), `viewer/tk_utils.py` (the measured per-row leak:
  ~88 variables and ~51 commands), `viewer/weights.py` (why checkpoint
  discovery is a directory listing rather than an md5 of each), and
  `tests/conftest.py` (why `MOUNTNAV_TIMING` is off for the whole suite —
  ~3.3 s per `PickerScreen` construct+destroy under XWayland).
- `planning/DONE_label_view_*.md` ← the detector and viewer modules that were
  built from those lists.

If you retire any of these further, repair the citation in the same pass. A
reference pointing at nothing is how the `DONE_` rename went unnoticed for
weeks.

## Old paths still appear in two places, deliberately

- **`docs/devlog.md`** refers to these files at their old `docs/` locations.
  The devlog is a chronological record; rewriting past entries to match a later
  layout would falsify it. Add the `docs/deprecated/<group>/` prefix when
  following a link.
- **`docs/deprecated/defense/mkr2/HANDOVER_BRIDGE.md`** likewise. Defense material is
  frozen after the event by policy.
