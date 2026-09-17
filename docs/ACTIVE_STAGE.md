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

**Holdout** (owner, 2026-09-10): the course `wild_preserve_stalom`, both modes
— its two episodes in `data/stages.json`, which the detector and policy
trainers both default to; it shares terrain with the training course
`wild_preserve_circuit`, so it is not an unseen-terrain test.

**Policies**: `g6_baseline` (`data/models/atlas/policies/`) is the first atlas
policy — hybrid-stage detectors, the survivors' exact architecture and
hyperparameters, atlas data. It is **not yet comparable** to the hybrid
survivors — `g3_pass_split`, `g5_bigdata`, `g5_gen3clean` — on this holdout:
the two g5 policies trained on `wild_preserve_stalom`, and `g3_pass_split`'s
exposure cannot be verified. Those three load **by explicit path**; there is no
cross-stage fallback. `g6_clean_dag`, `g6_clean_dag_w30` and `g6_clean_dag_w50`
are the clean+DAgger atlas policies — the same recipe, DAgger at its natural
share (9.7%) and oversampled to 30% and 50%. **`g6_clean_dag_w30` is the current
reference** (owner, 2026-09-17). `g6_clean_retrain` reproduces `g6_baseline`
bit-for-bit on the current code; `g6_default_only` / `g6_reverse_only` are the
single-mode ablations. Atlas has no detector of its own.

**Frozen**: `docs/RECORDER_FREEZE.md` is binding. The join anchor is
`game_time`; never `seq`, never row position. DAgger episodes (±10 frames)
and eval flights (±30) are pruned after recording to their takeover spans and are
sparse: frames bind
to ticks through `frames_index.json`, and `read_episode` serves them by tick.
Recording itself is still dense. **Raw frames are
retained** (owner, 2026-09-10, overruling §5); compression waits on a test of
labelling at 960 px.

**Deliberately open**: frame encoding, revisited past 30–50 sections.

Everything before g6 — v1, gen2, ev4, mvp, `archive_*`, `retired_*` — is
history. Its numbers are in `docs/devlog.md`.
