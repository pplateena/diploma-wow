---
paths:
  - "docs/**/*.md"
  - "PROJECT.md"
---
# Working in docs/

`docs/README.md` is the index and says which of the four groups a document
belongs to — spec, procedure, measurement, or the record. If a new file fits
none of them it is a working note, and working notes have a poor history here;
prefer a devlog entry.

**A document is a claim until verified against the code.** Four were checked on
2026-09-02 and one had six material errors, including one stated emphatically
and false. Prefer, in order: **what the code does now > what the artifacts on
disk measure > what a document says happened.** Say plainly where the three
disagree — that disagreement is itself the finding.

**`docs/devlog.md` is append-only.** Never retro-edit an entry; correct it with
a dated note in a new one. It refers to documents at their pre-2026-09-02 paths
on purpose — rewriting those would falsify the record.

**When a document moves, repair its references in the same pass.** A rename once
left 15 references across `src/` and `tests/` pointing at nothing for weeks,
because a dangling markdown link fails silently.

**`docs/ACTIVE_STAGE.md` is resident in every session** (imported by
`.claude/rules/scope.md`). Keep it to what changes at decision speed — no
episode counts, nothing that goes stale between two commits.
