# CLAUDE.md

MountNav — a master's thesis project: vision-based AI navigation for a dynamic
3D environment, evaluated on World of Warcraft skyriding races. A CV pipeline
locates the next checkpoint ring from raw screen pixels; a chunked action
policy converts that into mouse input to fly the course.

## Sources of truth

This file holds rules. It does not hold facts — facts go stale here silently,
because nothing re-reads them. **When a fact changes, update the source below
and leave this file alone.** If one of these disagrees with the code, the code
wins and the document is wrong.

| what | where |
|---|---|
| scope, architecture, phase plan, empirical questions | `PROJECT.md` |
| where we are right now, after a compaction | `docs/SESSION_HANDOVER.md` |
| what stage and generation are active *now* | `docs/ACTIVE_STAGE.md` |
| every live document, grouped, with what each covers | `docs/README.md` |
| what was tried, the numbers, what was decided | `docs/devlog.md` (append-only) |
| commands, scripts, where artifacts live | `docs/TRIVIA.md` |
| the frozen episode format | `docs/RECORDER_FREEZE.md` |

Read `PROJECT.md` and the recent devlog entries before making architectural
changes or reporting on project status. Do not trust your own assumptions about
"current best" thresholds, detector choice or datasets over what they say now.

## Standing constraints

- **Never `git add -A`, `git add .`, or `git add --all`.** This repo has had
  20 GB of derived data one careless command away from history. Extend
  `.gitignore` rather than silently skipping.
- **Do not push without the user's authorisation**, and do not commit without
  it either unless they have said to.
- **Never add a `Co-Authored-By: Claude` trailer or a `Claude-Session:` line.**
- **Do not open anything under `data/episodes/*` unprompted**, not even as a
  shortcut to answer something faster.
- **A short "remove X" means `rm -rf` immediately** — no assessment, no
  alternatives offered. Episode data only.
- **The `.docx` files at the repo root are the user's registration paperwork.**
  Do not stage them, do not open them.

## Triggers

Work that fires on an event, not when someone remembers. Each is an agent; the
agent definition carries the procedure.

| event | agent |
|---|---|
| a pivot, a decision, or decision data landing (flight scores, holdout metrics, sweeps, audits) | `devlog-writer` — give it the real numbers and tell it to verify them |
| a round of work tested and shown to work | `commit-preparer` |
| the user explicitly asks, at a finalisation step | `handover-writer` |
| the user asks for a cheatsheet or flight card | the `flight-card` skill |
| a completed generation cycle | a maintenance round — docs, code and stored models, from the finished state, never mid-round |

## Rules

`.claude/rules/` holds the rest, split by when it has to apply:

- `scope.md`, `collaboration.md`, `execution.md` — resident every session.
- `python.md`, `recorder.md`, `docs.md` — load when you open a matching file.

Keep this file under 200 lines. When it grows, the answer is a new rule file or
a better pointer, not another section here.
