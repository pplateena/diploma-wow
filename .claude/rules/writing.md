---
paths:
  - "docs/academic/**/*.md"
---
# Writing the deliverables

## Shared source material, separate outputs

The shape `docs/registration/` used for the copyright paperwork, and it worked:
a source file (`PROGRAM_DESCRIPTION_SOURCE.md`) held **more** material than any
one document needed, with `[?]` markers on anything unverified; the actual
deliverables were **cut down** from it.

Repeat that. Establish a fact once, in a source file; each deliverable draws
from it. When a number changes it changes in one place. Writing three documents
independently is how a claim in the demo ends up contradicting a number in the
report.

Write the source material **over-long on purpose.** Selecting and cutting is a
cheap operation; inventing under deadline is not.

## Ukrainian

The registration documents are in Ukrainian and are the working precedent for
terminology. Before coining a term, check whether
`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md` or `CODE_FRAGMENTS.md`
already settled it, and reuse their wording — established there, for example:

- «контрольна точка маршруту» for the checkpoint ring;
- «регулятор чистого переслідування» for pure pursuit;
- «кутові прирости камери» for the camera-angle deltas the policy emits;
- «апаратні події вводу» for the synthesised input events.

Conventions from that precedent that carry:

- typographic apostrophe in `комп'ютерної`, `пам'ять`, and elsewhere;
- decimal comma in Ukrainian prose (`6,17 МБ`), decimal point in code and in
  tables copied from output;
- keep the English identifier in backticks next to the Ukrainian term on first
  use (`planning/pursuit.py`, `g6_clean_dag_w30`) — a reviewer who reads the
  code should be able to find it.

Which deliverable is written in which language is the owner's call. Ask rather
than assume; do not translate an existing document without being asked.

## Naming and status

- One deliverable, one file. Source material is separate from the outputs cut
  from it, and is named so — `*_SOURCE.md`.
- Say at the top of a source file **when it was compiled and against which
  commit**, as the registration source does. A document whose vintage is
  unknown cannot be re-verified.
- Nothing here is listed in `docs/README.md` and nothing here belongs in
  `docs/devlog.md`. This folder is not part of the development loop.

## Quoting the system

- Quote code by path and function, never from memory. A fragment that has been
  paraphrased is not a fragment.
- Prefer a measured number over an adjective. "Fast" is not a claim; a time on
  a named course, with the generation and the flight it came from, is.
- Do not claim a measured advantage the artifacts do not support. The
  registration source is explicit about one such claim it refused to make
  (`docs/registration/PROGRAM_DESCRIPTION_SOURCE.md`); the same restraint
  applies to every deliverable here.
