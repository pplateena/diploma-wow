# Academic deliverables

Post-registration phase. Three deliverables that draw on the same underlying
material about the project:

- **demo3** — the next demonstration.
- **practice review** — the practice report.
- **diploma pages / abstracts** — the first written sections of the thesis
  itself.

They are separate documents with separate audiences and separate formats, but
the substance behind them is one body of facts: what the system does, how it is
built, what was measured, what it was evaluated on. Writing each from scratch
would mean three divergent accounts of the same project — which is how a claim
in the demo ends up contradicting a number in the report.

## How this folder is meant to work

**Shared source material, separate outputs.** Facts get established once, in a
source file here, and each deliverable draws from it. When a number changes it
changes in one place.

This is the shape `docs/registration/` used for the copyright paperwork:
`PROGRAM_DESCRIPTION_SOURCE.md` held more material than any one document
needed, with confidence markers on anything not verified against the code, and
the actual `.docx` were cut down from it. That worked; repeat it.

**Confidence markers carry over.** A number without a marker was checked
against the code or against artifacts on disk at the time of writing. **[?]**
means it came from a project document and was not re-verified — those must be
checked before anything goes to a reviewer.

## Relationship to the development side

This folder is for the written deliverables. It is not part of the development
loop:

- nothing here is listed in `docs/README.md`, and nothing here belongs in
  `docs/devlog.md`;
- work on these documents does not go through `devlog-writer` or
  `commit-preparer`;
- the development side reads the same code and data, but owes this folder
  nothing.

Facts flow one way: from the code, `PROJECT.md`, `docs/ACTIVE_STAGE.md` and the
devlog into this folder. Never the reverse — a document here is never the
source of truth for anything about the system.

## Contents

| folder | what |
|---|---|
| `templates/` | the empty 2026 blanks as received from the practice supervisor — the title page, the «Завдання та Результати» sheet and the defence presentation. Reference only; never edited |
| `thesis/` | **the МКР explanatory note.** `PLAN.md` is the agreed structure; `МКР_записка.docx` is the working copy of the 2026-10-05 template |
| `practice/` | **the practice deliverable.** `PRACTICE_SOURCE.md` is the fact base everything is cut from; `TERMINOLOGY.md` bridges the English working text to the Ukrainian documents; the numbered files are the deliverables themselves. Its `README.md` has the state of each one and what is waiting on the owner |

demo3 and the opening diploma sections have no folder yet. The practice
material is written so they can draw on the same source rather than restate
it — that is the whole point of the arrangement.
