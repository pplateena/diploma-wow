# Commit plan — catch-up snapshot after `ecdfaa2`

Written 2026-08-27. Everything is **staged but not committed** — the commit is
yours to authorise.

## To commit

```bash
git commit -F docs/COMMIT_PLAN.msg
```

## To push (after committing)

```bash
git push origin main
```

## The message

It lives in `docs/COMMIT_PLAN.msg` so `git commit -F` reads it verbatim. Edit
that file, not this one, if you want to change the wording. Reproduced here:

---

```
Catch-up snapshot: perception_v2, gen5 policy pipeline, speed rule

Git maintenance lapsed under deadline. Rather than invent a history that
never existed, this is one commit covering everything since ecdfaa2.

Perception
- src/mountnav/perception_v2/: observe -> select -> emit. The GPU pass keeps
  every box and the full patch grid; selection is a pure function over that.
  Storing stage 2 raw is what makes any threshold or rule re-derivable
  offline, without a GPU and without re-observing.
- scripts/perception/ drives it and derives its constants from labels.
  scripts/hybrid/ trains the two-class (current/next) YOLO and DINO heads.
- scripts/mvp/ is the frozen single-class pipeline, moved unmodified so the
  devlog numbers up to 2026-08-23 stay reproducible.

Policy
- src/mountnav/policy/: chunked action policy (behavioural cloning),
  features_v2 as a flat read of an already-decided detection, two-thread
  chunked live execution.
- scripts/gen5/: the current pipeline. train_policy_gen5 runs its composition
  check last, over the union of all three episode doors, so no flag can add
  an episode behind the filter's back.

Actuation
- Rule-based speed controller and its own isolated live session; the
  speed-test mode now records episodes in the standard format.
- live_control_ui.py: one persistent connection, detector and policy
  selection, flight config, prefs.

Dataset
- Audit found 40.5% of the g3/g4 training set was data the rules exclude,
  entering through --add-episodes and --holdout, and that the section labels
  were inverted: the pool named `optimal` was the worst flying in the set.
  19 runs retired from training. course_plan_gen5.json is the live plan;
  course_plan.json is the archive.
- compact_takeover.py --mode labels-only: 257.6 GiB freed, labels remapped on
  seq and verified against the frames they were drawn on.
- stages.py / stages.json: labels, models and caches partitioned per
  generation, with no cross-stage fallback.

Tooling
- label_view.py grew targeting, comparison, label review, variants, trim and
  prefs.
- Tests: 21 files at ecdfaa2 to 67, 1070 passing.

.gitignore extended to cover the derived data trees (frame_cache 18 GiB,
observations, detections), tool-written .bak files, per-machine UI prefs and
the scratch screenshots at the repo root. README rewritten as a map of the
repo rather than a one-line stub.
```

---

## What is staged

234 files, 3.6 MB, +61,909 / -554 lines.

| area | files |
|---|---|
| `tests/` | 54 |
| `src/mountnav/` | 79 (viewer 30, policy 14, actuation 12, perception_v2 10, perception 7, recorder 4, other 2) |
| `scripts/` | 51 (root 26, hybrid 9, mvp 6, perception 5, gen5 4, diagnostics 1) |
| `docs/` | 40 (root 25, results 11, labeling_examples 4) |
| `data/` | 3 (`course_plan.json`, `course_plan_gen5.json`, `stages.json`) |
| root | 4 (`README.md`, `PROJECT.md`, `CLAUDE.md`, `.gitignore`) |
| `addon/` | 2 |

The 5 `scripts/{ => mvp}/…` renames were already staged before this pass and
are left as they were.

Suite on the tree as staged: **1070 passed** in 36 s.

## What was deliberately left out

Added to `.gitignore` — all regenerable, none of it small:

| path | size | why |
|---|---|---|
| `data/frame_cache/` | 18 GiB | 144x256 policy-input caches; rebuilt by `build_frame_cache.py` |
| `data/observations/` | 1.3 GiB | perception_v2 raw stage-2 store |
| `data/observations_gen5/` | 170 MB | same, gen5 pass |
| `data/detections/` | 164 MB | emitted `detections.jsonl` per variant |
| `data/detections_gen5/` | 8 MB | same, gen5 pass |
| `*.bak`, `*.bak-*` | — | `course_plan.json.bak*`, `fields.lua.bak`, `ticks.jsonl.bak`, `*.pt.bak-stage`. Git is the history now. |
| `/img*.png` | 785 KB | scratch screenshots at the repo root, referenced by nothing |
| `data/live_control_prefs.json` | 1 KB | per-machine UI state, like `label_view_prefs.json` already was |

Left untracked and **not** ignored, pending your call:

- `docs/inventory/{episodes_2026-08-27.json,gen5_plan_rows.json}` (29 KB) —
  generated census output from the audit. Nothing references it. `git add
  docs/inventory` if you want it kept as evidence.

## The judgement calls

**`course_plan_gen5.json`, `course_plan.json`, `stages.json` are tracked.**
They mutate when you record (the recorder UI appends rows), so they will churn.
Tracked anyway: they are configuration, not output — the gen5 trainer refuses
to train on an episode with no plan row, so a checkout without them cannot run
the pipeline at all. And the audit's central finding was that "which episodes
were in which section when this model was trained" had become unanswerable.
Versioning the plan is the cheapest way that question stays answerable.

**One commit, not several.** A single catch-up snapshot is what a gap this size
honestly produces. The one seam worth considering — `.gitignore` hygiene
separately from the code — is not worth two commits: the ignore rules only
exist to make this commit possible, so they belong in it.
