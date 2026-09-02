# Defense material

Artifacts produced *for* a defense presentation, not for development. One
subfolder per defense. Frozen after the event: the speech, the questions, the
figures and the deck are the record of what was actually presented, so nothing
here gets retro-edited to match later understanding. Corrections belong in
`docs/devlog.md` and the live docs, not in here.

| Folder | Event | Date | Outcome |
|---|---|---|---|
| `mkr2/` | МКР2 — mid-term qualification | 2026-08-28 | Presented; passed |

## What does *not* live here

Research records that happen to have been written during defense prep stay in
`docs/` because they keep influencing development:

- `docs/METRICS.md` — the consolidated metric record, including the
  `takeover_pct` compaction bug (compaction rewrites `policy.jsonl`; a takeover
  rate read from it was wrong by 14x on `g3_h4_rearm_wild`). Any future takeover
  number must come from `policy_full.jsonl`. This is a live constraint.
- `docs/VAKTHROS_FAILURE_MAP.md` — the failure-cluster finding (13 clusters,
  325/330 onsets, 0 single-model). A property of the models, independent of the
  presentation that showed it.

## A note on paths

This material lived directly in `docs/` until 2026-09-01. Devlog entries written
before that date refer to the old locations (`docs/SPEECH_MKR2.md`,
`docs/figures/…`, `azure_span_full_map.png` at the repo root). Those references
were left as written — the devlog is a chronological record and rewriting past
entries to match a later layout would falsify it. Add the `docs/deprecated/defense/mkr2/`
prefix when following one.
