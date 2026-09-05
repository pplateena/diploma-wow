# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

MountNav — a master's thesis project: vision-based AI navigation for a dynamic 3D
environment, evaluated on World of Warcraft skyriding races. A CV pipeline (frozen
ViT backbone + a trained detection head) locates the next checkpoint ring from raw
screen pixels; a deterministic pure-pursuit controller converts that into mouse
input to fly the course.

**Read `PROJECT.md` and the recent entries of `docs/devlog.md` before making
architectural changes or reporting on project status.** `PROJECT.md` is the living
source of truth for scope/architecture/current build phase (it explicitly says not
to build ahead of the current phase); `docs/devlog.md` is a chronological log of
real experiments, bugs, and their fixes with actual numbers. Both are kept
up to date as part of the normal workflow here — don't duplicate their content in
this file, and don't trust your own assumptions about "current best" thresholds,
detector choice, or datasets over what those two files say now.

## Commands

Everything runs through the project's own venv — use `.venv/bin/python`, not a bare
`python3` (GPU-enabled torch/ultralytics and the exact dependency set are only
installed there).

```bash
# install (editable) — after cloning or changing pyproject.toml deps
.venv/bin/pip install -e ".[dev]"

# full test suite (fast — synthetic/fake data only, no real model inference, no GPU)
.venv/bin/python -m pytest

# a single file / a single test
.venv/bin/python -m pytest tests/test_tracker.py
.venv/bin/python -m pytest tests/test_tracker.py::test_long_gap_progresses_lost_stalled_abort
```

Common scripts (all under `scripts/`, run with `.venv/bin/python`):
- `record.py` / `record_ui.py` — record a human-flown episode from the live game.
- `replay.py` — run the online loop (detector → tracker → pursuit) offline against a
  recorded episode; scores against the human's own recorded actions.
- `label_view.py` — merged labeler + episode viewer + live detector-config preview
  (Tk GUI). The primary tool for inspecting episodes and creating ground-truth labels.
- `live_control.py` / `live_control_ui.py` — live steering against the real game (CLI
  and a persistent-connection Tk UI respectively); see their own docstrings/`--help`
  for the full flag set (detector/weights selection, fallback detector, recording).
- `hybrid/` — the current two-class (`current`/`next`) perception pipeline:
  `train_dino_heads.py`, `prepare_yolo_dataset.py`, `train_yolo.py`. All
  `--stage`-aware; holdouts come from `data/stages.json`.
- `mvp/` — **retired 2026-09-05.** The frozen single-class pipeline that
  produced the devlog numbers up to 2026-08-23. It was kept so those numbers
  stayed reproducible; the 2026-09-05 retirement deleted `run1`-`run20`, the
  episodes every one of them was measured on, so nothing it contained could
  reproduce anything any more. The numbers remain in `docs/devlog.md`.
- `label_stats.py` — consistency review of a stage's label set.
- `gen_fields.py` — regenerate `src/mountnav/fields.py` after editing
  `addon/MountNavTelemetry/fields.lua` (the Lua field table is the single source of
  truth for the telemetry strip layout — never hand-edit `fields.py`).
- `scripts/diagnostics/` — one-off hardware/capture/input calibration tools, not part
  of routine development.

## Architecture

**The tick contract, shared by live and replay.** One loop body — capture → decode
telemetry → detect → track → steer → actuate — runs identically whether the frame
source is a live screen grab or a recorded episode, and whether the actuator is a
real mouse-input device or a no-op logger. `mountnav.loop.replay_driver.run_replay`
runs it deterministically over a recorded episode (offline scoring, hyperparameter
sweeps, no game needed); `mountnav.actuation.live_session.run_live_control` runs the
same shape live and is shared by both `live_control.py` (CLI) and `live_control_ui.py`
(persistent-connection Tk UI) so there is exactly one live-loop implementation.

**Everything online is built around a `Detector` protocol**
(`mountnav.perception.base.Detector`, one method: `detect(Frame) -> Perception`).
Multiple interchangeable implementations exist (`HsvRingDetector`, `DinoRingDetector`,
`TrainedHeadDetector`, `YoloRingDetector`, and `FallbackDetector` which composes two
others — try one, fall back to a second only if the first finds nothing). All of them
are constructed through one function, `mountnav.viewer.detector_config.build_detector`,
from a plain config dict — this is the single place that knows how to turn a
"kind" + weights path + thresholds into a real detector, reused by the offline
viewer, the live CLI, and the live UI so model selection is identical everywhere.

**Frozen dataclass schemas (`mountnav.schemas`) are the real contract.** `Frame`,
`Perception`, `NavTarget`, `Action`, `Tick`, `Telemetry` flow through every stage of
the pipeline unchanged; treat changing any of their fields as a breaking change to
the recorded-episode file format (see below), not a local edit. Screen coordinates
are always normalized to `[-1, 1]` with origin at screen center; timestamps are
`time.perf_counter()`; angles are degrees everywhere past the telemetry decoder.

**Episode recording format**: `mountnav.recorder.writer.EpisodeWriter`/`read_episode`
write/read one directory per episode — `frames.bin` (flat memmap-able frame array),
`ticks.jsonl` (one JSON `Tick` per line, durable across a crash), `manifest.json`
(run metadata, written at close). Every recording path (human demonstration,
offline replay, live control) writes this same format, so `label_view.py` can open
any of them interchangeably.

**Telemetry travels inside the video frame, not a side channel.** The WoW addon
(`addon/MountNavTelemetry/`) renders a pixel strip encoding player state at the top
of the screen; `mountnav.telemetry.decoder` decodes it back out of the captured
image. The strip's field layout is defined once in `fields.lua` and generated into
`src/mountnav/fields.py` (`scripts/gen_fields.py`) — never hand-edit the generated
file.

**Screen capture and input are Wayland/portal-based, not X.** This runs under GNOME
Wayland, which blocks the usual cross-platform approaches (`mss` alone, X keylogger
APIs) — capture goes through the XDG desktop portal (`mountnav.capture.portal_grab`,
picked via `mountnav.capture.factory.make_grabber`) and keyboard/mouse read+inject
goes through raw `evdev` device access (`mountnav.recorder.input_capture`,
`mountnav.actuation.uinput_actuator`, `mountnav.actuation.live_input`) rather than a
higher-level cross-platform library.

**Trained model checkpoints live in `data/models/<stage>/{yolo,heads,policies}/`** (gitignored, regenerable via
the training scripts above) — always check there for what's already trained before
assuming a path from an older experiment. `data/episodes/`, `data/labels/`,
`data/yolo/`, and `runs/` (Ultralytics training output) are likewise gitignored and
regenerable, not something to expect committed.

**Stages partition every artifact.** `data/{labels,models,policy_cache}/<stage>/`
holds one generation: the labels, the detectors/policies trained from them, and
the detector outputs those detectors cached. `mountnav.stages` is the only thing
that knows the layout — `default_model(kind, stage)` and `model_path(name, stage)`
resolve everything, so no call site hardcodes a path. There is deliberately **no
cross-stage fallback**: a silent one is how "which labels was this trained on"
became unanswerable in the first place. `data/stages.json` declares the stages,
their holdout episodes, and which one the UIs reopen on.

## Conventions

- Frozen (`frozen=True`) dataclasses for every schema type; never mutate one in
  place, construct a new one.
- Images are RGB `uint8` `(H, W, 3)` everywhere outside of OpenCV call boundaries
  (BGR exists only inside those calls; capture backends convert at the source).
- A module in the online loop degrades rather than raising on failure — e.g. a
  failed telemetry decode yields `telem=None`, not an exception.

## Background tasks

Anything long-running (training, caching, sweeps) MUST be observable by the
user in the Claude Code UI *without asking Claude*, and must keep announcing
that it is alive.

**Background is the default, not the exception.** If it *can* be backgrounded
and backgrounding does not hurt the process, background it. The main thread's
job is thinking about the numbers; every minute it spends blocked on a shell is
a minute of the scarce thing spent on the cheap thing. Specifically:

- **Test passes** — the full suite takes ~90s. Background it. Never sit in the
  foreground waiting on `pytest -q` and then narrate the count. Run targeted
  files in the foreground only when the answer gates the very next edit.
- **Data sweeps and data analysis** — threshold sweeps, dry runs over the
  episode set, label statistics, anything that reads `data/`. Always a bg task.
- **Devlog and docs management** — writing up a round, correcting counts,
  reshaping a card. Background it, or hand it to a subagent.
- **Anything that touches every episode or every checkpoint**, regardless of
  how fast a single one is.

Keep in the foreground only what the next decision genuinely blocks on: a
single targeted test after a single edit, a one-line `grep`, a syntax check.
When in doubt, background it — a bg task that finishes in four seconds costs
nothing, and a foreground one that takes four minutes costs the whole turn.

**Never batch background work behind a foreground command.** Launch the bg task
FIRST, then do the foreground thing while it runs. Two independent bg tasks go
out in the same response, not one after the other.

**Launch rules:**

- Use the Bash tool's own `run_in_background: true`. That is what makes a task
  appear in the UI's background-shell view.
- **Never redirect stdout/stderr to a file** (`> some.log 2>&1`). The harness
  shows what the command prints; redirecting it to a scratchpad makes the task
  invisible and forces the user to ask for progress.
- **Never put `&` inside a backgrounded command.** The launcher then exits
  immediately, the harness reports "completed" while the real work is still
  running, and the completion notification is a lie.
- Always run Python with `-u`. Piping (even through `grep`) makes Python
  block-buffer stdout, so a job can appear frozen for its whole duration.
- Never pipe through a filter that swallows progress lines. Print less, rather
  than printing lots and filtering it.

**Progress rules:**

- Emit a timestamped `START <name>` / `DONE <name> exit=<code>` line around
  every step, so the log reads as a sequence of steps rather than a wall.
- Emit a heartbeat line (`[HB <time>] IN PROGRESS - <n>m elapsed - step: <x>`)
  on a fixed interval, so silence always means "dead", never "busy". Kill the
  heartbeat with a `trap ... EXIT`.
- Record wall time per step (`/usr/bin/time -f`), since choosing what to run
  next depends on knowing what things cost.

**Reporting a backgrounded suite:** wait for the notification, then state the
real count. Never report a number you did not see, never predict one, and never
say "should pass" — a suite whose result has not arrived yet is a suite with no
result. If the user asks before it lands, say it is still running.

**How Claude responds to an in-progress task:** briefly and without analysis —
acknowledge it is running, say what is being waited on, and stop. Do not
speculate about results that do not exist yet, and do not re-derive the plan
on every ping. Analysis happens when the task *finishes*.

**Editing while a batch runs:** a queued step re-reads its script at launch, so
editing a file that later steps import will break them mid-batch (this has
happened: a syntax error killed three queued runs while the already-loaded
first run survived). Either finish the batch first, or verify with
`python -c "import ast; ast.parse(open(F).read())"` immediately after any edit
to a file a pending step will load.

## Scope: the current generation only

**Work with the current generation and the current baseline. Nothing else,
unless the user asks for it.**

Right now that means **gen3** (`g3_*`, 18-column split-glide vectors) with
**`g3_pass_split` as the baseline** — the user's call: *"i see g3_pass_split as
our current best model, and it should be baselined, and further tests should go
from it"*. Every new test starts from that model.

Older generations (v1 `policy_fac_gateany_*`, gen2 `g2_*`, ev4, everything in
`archive_*`/`retired_*`) are **history, not material**. Their numbers are in
`docs/devlog.md` if a question ever needs them. Do not:

- pull them into comparison tables "for context",
- re-fly, re-measure or re-derive them to enrich a report,
- widen a round to include them because the data happens to exist.

A finished number from a retired generation can be *cited* in one line when it
directly qualifies a current claim. That is different from investigating it.
**Investigate an old generation only on demand.**

Why this rule: the scarce thing here is attention on the current question (see
the subagent section below), and old artifacts are the easiest place to spend
it without producing anything. It also keeps comparisons honest — a table
mixing generations invites cross-generation claims that the executor and
feature differences do not support.

## Flight cards and cheatsheets

When the user asks for a **cheatsheet** or a **flight card**, the format is
fixed and lives in `docs/FLIGHT_CARD_FORMAT.md`. Read it before writing one.

The short version, which is not negotiable: a **table** (policy | record name |
what to look for), one row per flight, and **expected results written before
flying** immediately below it. Everything else — settings, glossaries, caveats —
goes after those two. After the flight, add *Actual results*; never edit the
predictions to match what happened.

## The main development driver conversation

**One conversation drives this project. Everything else executes.**

That conversation is the **main development driver**: it is where the research
happens and where every decision about project direction is taken — what the
next experiment is, which model becomes the baseline, what the numbers mean,
whether a result is real, what gets retired, what gets built next.

As of 2026-08-27 that is the session recorded at
`~/.claude/projects/-home-plat-fedora-Projects-git-cloned-diploma-wow/934135c9-beb3-4167-91bb-37c88d6811ff.jsonl`,
continuing `029405de-226f-4e31-97cc-68f8846b211f.jsonl`. A conversation ends
when its context fills; the successor inherits the role along with the summary.
**The role belongs to the thread the user is driving, not to a file** — if you
are reading this in a session where the user is doing the research with you,
you are it.

### What other conversations and agents may NOT do

No other conversation, and no subagent, carries a decision about project
direction. Specifically, they must not:

- choose or change the **baseline model**, the current generation, or which
  axis is being tested;
- decide what the **next experiment**, training round, or flight is;
- **retire** data, models, code or an approach, or declare one superseded;
- **interpret results** as settling a question — reporting measurements is
  their job, concluding from them is not;
- change **scope**, or start work the driver conversation did not ask for;
- edit `PROJECT.md`'s scope or phase plan on their own initiative.

An agent that finds something decision-shaped **reports it and stops.** Several
tonight did exactly that and were right to: one refused to compact five
episodes whose dry run it could not explain, one found the labels-only default
would destroy 59% of the labels, one found a holdout leak in its own first
test. Each surfaced the finding and left the call to the driver. That is the
behaviour to repeat.

### What they are for

Execution, verification, and reporting: implement a specified change, run a
measurement, audit a tree, write a devlog entry from supplied numbers, prepare
a commit. Bounded work with a defined deliverable.

**Their reports are claims, not results.** Verify before acting on them — agents
have reported passing suites while a real path was broken, and briefs handed to
them have contained wrong numbers that they then caught. Verification runs in
the driver conversation.

### Why

Project direction taken in scattered conversations is how a project ends up
with two disagreeing sources of truth, a baseline nobody can name, and a
training set 40.5% full of data the rules exclude — all of which happened here.
One thread holds the thesis, the standing constraints and the history of what
was already tried and rejected. A fresh conversation has the files but not that
context, and will confidently re-decide something already settled.

## One objective at a time

**The project runs one objective at a time. It does not run two.**

There is one user. Development and demo preparation cannot be driven in
parallel by one person, and attempting it produces two half-attended tracks
instead of one finished one.

Order as of 2026-08-27:

1. **Diploma preparation** — current, exclusive. The driver conversation works
   *complementary to* the handover agent: verifying its claims, holding the
   research context it lacks, answering its questions, and preparing whatever
   the showcase itself needs.
2. **Development** — parked. Do not train, fly, sweep or design experiments
   while objective 1 is open. Work already finished stays finished; nothing new
   starts.
3. **Maintenance** — blocked behind both, as described below.

Do not offer to "just quickly" run something from a parked objective. If a
development question comes up while preparing the diploma, note it and move on.

## Naming spawned agents

**Every spawned agent gets a distinct, descriptive name of its own.** Never a
name that could be mistaken for the driver conversation, and never a generic
one.

This is not cosmetic. On 2026-08-27 the driver session was renamed
`diploma-main-driver`, and agents spawned from it inherited that name with a
numeric suffix — so `ListAgents` showed `diploma-main-driver`,
`diploma-main-driver` and `diploma-main-driver (2)`, of which exactly one was
the driver and one was the handover agent. Telling them apart required reading
session refs. That friction compounds with every agent spawned.

Name for the job: `handover-defense-doc`, `compact-eval-episodes`,
`recorder-inrace-gating`. A reader scanning a list should know what each agent
is for without opening it. If the spawn mechanism defaults to inheriting the
parent's name, override it — do not accept the default.

## The handover agent — demo and defense preparation

**Purpose.** One agent, spawned from the driver conversation so it inherits the
full working tree and context, whose job is to produce a **handover document**
for the diploma defense: the state of the project, what was decided and why,
what was achieved, what failed and what that taught. The document is then read
by the user and by another LLM to build the defense narrative. The agent does
not build the narrative itself.

**Trigger: the user, explicitly. Never automatic, never inferred.** Not on a
milestone, not on a finished round, not because a demo seems close. It is
expected to run perhaps **two or three times in the project's entire life**, at
finalisation steps only.

**Shape of the run.** Gather first, then wait. The agent surveys the project
and reports what it found — it does **not** write the handover on the first
pass. The user then says what the showcase is meant to cover, and only then is
the document written to that shape. A handover written before knowing what is
being shown is a summary, which is not what this is for.

### Its sources are evidence, not truth

This is the part that matters most, and it is why this agent needs its own
rules rather than being a generic "summarise the project" task.

`docs/devlog.md`, the git history, `PROJECT.md` and the flight cards are
**datasources under suspicion**. They may:

- **overstate** — a result written up while excited about it;
- **oversimplify** — a clean narrative laid over a messy round;
- **overcomplicate** — detail that mattered for an afternoon presented as
  structural;
- **be wrong** — several entries were written from briefs containing errors
  that were only caught when an agent re-measured. Some corrections landed;
  others may not have.

So: **verify against the code and the data before repeating any claim.** A
number in the devlog is a lead, not a citation. Where a claim cannot be
re-derived, say that it could not be, rather than passing it through with the
authority of a document.

Prefer, in order: what the code does now > what the artifacts on disk measure >
what the documents say happened. Say plainly when those three disagree — that
disagreement is itself worth reporting.

### What the document must contain

- What the system **is** and what it actually does, current-tense.
- The decisions that shaped it, **with the evidence that drove each** and the
  alternatives rejected.
- Results, with their **limits stated** — sample sizes, confounds, what was
  never measured.
- The failures and what they established. A negative result honestly reported
  is defensible material; a paper over it is not.
- Nothing dressed up. The user has to defend every sentence in a viva.

## Maintenance rounds — blocked until the current objectives close

A **major retirement pass** over documentation, codebase and model storage is
planned, and is **deliberately blocked** until both of the following are done:

1. the demo/handover work is complete, and
2. the current development round is closed — gen5 tested at full data, and
   gen3 re-tested on the clean dataset.

The reason for the ordering: the retirement should start from the **best and
fullest ground the project ever stood on**, which is the state at the end of
the gen5 cycle. Retiring earlier throws away material the handover may need and
the current round may still use.

Scope when it runs: docs, code, and stored models — keeping what the current
generation stands on, retiring what it does not, and freeing headroom for what
comes next.

**After its first run, this becomes standing policy**: a maintenance round
follows every completed generation cycle, on the same terms — never mid-round,
always from the finished state.

## Devlog and git are agent work, and they have triggers

Both are **handed to a subagent**, never done on the main thread, and both fire
on events rather than when someone remembers.

### Devlog — trigger on pivots, decisions, and decision data

`docs/devlog.md` is the record. Address it **continuously**, via an agent, and
specifically whenever:

- **a pivot happens** — a change of approach, an abandoned direction, a
  reframing of what the round is testing;
- **a major decision is taken** — a baseline is chosen, an axis is dropped, a
  dataset is retired, a threshold is set;
- **decision data lands** — the statistics a decision was made on. Flight
  scores, holdout metrics, sweeps, audits, composition tables. The numbers go
  in *with* the decision they drove, not separately and not later.

The entry is written by an agent, from a brief that carries the real numbers.
**Give it the numbers and tell it to verify them** — a brief is a claim, not a
result, and agents have caught real errors in briefs more than once (a wrong
percentage, a table quoting compaction-distorted values, a whole episode
omitted from a count). Instruct it to say plainly where the data disagreed.

A devlog entry written days later from memory is worth a fraction of one
written while the numbers are on screen. That is the whole reason for the
trigger.

### Git — trigger on a completed implementation round

Committing is an agent's job too, and the trigger is **a round of work that has
been tested and shown to work** — not a time interval, not "when it feels like
enough".

The gen5 example is the shape: a change of that size in the codebase is enough
to call the agent, and the right moment is **after testing confirms it works,
with the analysis of the trained models as the trigger event**. The models
being measured is what marks the round finished; that is when the commit
happens.

Give the agent the same discipline every time:

- **Stage deliberately.** Never `git add -A` or `git add .` — this repo has
  had 1,600+ untracked files and 20 GB of derived data one careless command
  away from history. Extend `.gitignore` rather than silently skipping, and
  read `git diff --cached --stat` before proposing anything.
- **Do not push without the user's authorisation**, and do not commit without
  it either unless they have said to. Stage, write the message to a file, and
  report — the user reviews, then approves commit and push separately.
- **Verify the suite before committing** and report the measured count. Never
  commit a tree whose tests were not run.
- **Never add a `Co-Authored-By: Claude` trailer, and never a
  `Claude-Session:` line.** This is enforced, not remembered:
  `attribution` is set to empty in both `.claude/settings.json` and the
  user-level settings. If a future default reintroduces either trailer,
  the setting wins — leave it that way.
- The commit message says what actually changed and, after a gap, says plainly
  that maintenance lapsed rather than inventing a history that never existed.

## Subagents, and what the main conversation is for

Subagents exist so that implementation work happens **off** the main thread.
The main conversation's job is the research: what the training run is testing,
what the numbers mean, what the next experiment should be, and whether a
result is real. That attention is the scarce thing here, and it is what gets
lost when Claude follows an agent into its task.

**Give the task, then forget about it.** Write a brief complete enough that
the agent does not need a follow-up, hand it over, and go back to the analysis
that was in progress. Do not narrate what the agent is doing, do not
re-derive its plan, and do not start doing the same work in parallel — that is
the failure this rule exists to prevent, and it wastes the agent's round as
well as the main thread's.

**Do not let an agent's completion reorder priorities.** A finished agent is a
notification, not an interrupt. Review it when not mid-analysis, verify its
claims independently (run the tests, check the numbers it reports — agents
have reported passing suites while a real path was broken), relay what matters
to the user, and return to whatever the research thread was doing. An agent
finishing is never a reason to abandon a half-finished measurement.

**Keep the research goal in working memory across all of it.** The point of a
round is a question — "is the sliding gate better", "does the vector matter",
"is this offline number predictive". Delegation, flights, and UI repairs are
all in service of that question, and it is the main conversation's job to
still know what the question was when the results come back.

An agent's report is a claim, not a result. Verify before relaying, and say
plainly when the verification disagrees.
