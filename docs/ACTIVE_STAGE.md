# Active stage

<!-- Imported verbatim into .claude/rules/scope.md, so it is resident in every
     session. Keep it to what changes at DECISION speed, never at recording
     speed: no episode counts, no per-run numbers, nothing that goes stale
     between two commits. Written by the devlog agent on the same trigger as a
     devlog entry. -->

**Stage `atlas`, generation `g6`.** Active since 2026-09-08.

The round: a fresh clean-optimal recording set with hand-marked ring maps in
world coordinates, under a frozen recorder format. The apparatus stops being a
variable — experiments vary data and features only.

**Naming**: `{generation}_{course}_{mode}_{section}{n}`, e.g.
`g6_vakthros_default_opt1`. `{course}` is the course's first word, lowercase —
**except when two courses share it**, where a disambiguating word is appended
in camelCase: `azureSprint` and `azureStalom` for Azure Span Sprint and Azure
Span Stalom. camelCase and not another underscore, because `_` is the field
separator. `plan.course_key(course, among=...)` derives this; it needs the
course set to see the collision. Modes are the in-game names: `default`,
`advanced`, `reverse`, `challenge`, `reverse_challenge`. Registry is
`data/course_plan_atlas.json`.

**Baselines**: atlas has no trained detector or policy yet. The hybrid stage's
survivors — `g3_pass_split`, `g5_bigdata`, `g5_gen3clean` — are the only thing a
first atlas result can be measured against, and they load **by explicit path**;
there is no cross-stage fallback.

**Frozen**: `docs/RECORDER_FREEZE.md` is binding. The join anchor is
`game_time`; never `seq`, never row position.

**Deliberately open**: the holdout (the intended unit is held-out *courses*,
which `stages.json` cannot express); frame encoding, revisited past 30–50
sections.

Everything before g6 — v1, gen2, ev4, mvp, `archive_*`, `retired_*` — is
history. Its numbers are in `docs/devlog.md`.
