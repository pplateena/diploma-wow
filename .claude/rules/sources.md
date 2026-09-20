# How a fact gets established here

**A document is a claim until verified.** Four development documents were
checked on 2026-09-02 and one had six material errors, including one stated
emphatically and false. That is the base rate this tree writes against.

Prefer, in this order:

1. **what the code does now** — `src/`, `scripts/`;
2. **what the artifacts on disk measure** — `data/`, `runs/`;
3. **what a document says happened** — `PROJECT.md`, `docs/devlog.md`,
   `docs/ACTIVE_STAGE.md`.

Where the three disagree, say so plainly in the source material. That
disagreement is itself a finding, and it is better found here than by a
reviewer.

A number that came from (3) and was not re-checked against (1) or (2) carries
**`[?]`**. Nothing goes to a reviewer with a `[?]` still on it.

## History is the material

The development tree's `.claude/rules/scope.md` forbids pulling older
generations into comparisons: attention belongs on the current question, and a
table mixing generations invites claims the data does not support.

**That rule does not apply in this tree, and importing it would be wrong here.**
A thesis chapter, a practice report and a demonstration are *about* the path —
what was tried, what failed, what the failure taught, why the design is what it
is. `v1`, `gen2`, `ev4`, `mvp`, the `archive_*` and `retired_*` runs, the
retired detectors and the abandoned approaches are all legitimate material.
`docs/devlog.md` is the record of them and is the first place to look.

Two things still hold when writing about history:

- **Say which generation a number belongs to**, every time. An unattributed
  number in a comparison is how a retired result gets read as a current one.
- **A retired number is still a claim.** The same verification order applies;
  where the artifacts are gone — some are — the devlog entry is all there is,
  and the number carries `[?]` or an explicit "as recorded at the time".

## Facts flow one way

From the code and the development documents **into** this tree. Never the
reverse.

- Do not edit `PROJECT.md`, `docs/devlog.md`, `docs/ACTIVE_STAGE.md` or
  anything else outside `docs/academic/` from this tree. `docs/devlog.md` is
  append-only on the development side and is written there, by its own agent,
  on its own trigger.
- Do not cite a document in `docs/academic/` as the source for a system fact.
  If a fact only exists here, it has not been established yet.
- If something in this tree turns out to be **right** and the development
  document **wrong** — it happens, and it is worth catching — report it to the
  owner in one line. Do not fix it from here; the development tree owns those
  files, and a fix landing on this branch would have to cross a merge boundary
  that only goes the other way.
