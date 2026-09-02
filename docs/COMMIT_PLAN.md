# Commit plan — save point before the maintenance/retirement pass

Written 2026-09-02 by `commit-ccinfra-savepoint`. Staged but not committed —
the commit is yours to authorise. (The previous version of this file described
the catch-up snapshot commit `7889850`, which already landed; that content is
gone, not merged, since there was nothing left to act on.)

## To commit

```bash
git commit -F docs/COMMIT_PLAN.msg
```

## To push (after committing)

```bash
git push origin main
```

The message lives in `docs/COMMIT_PLAN.msg` so `git commit -F` reads it
verbatim; edit that file, not this one, to change the wording.

## What is staged

35 files, 6,876 insertions / 359 deletions. Full breakdown in the message file
and in `git diff --cached --stat`.

| area | files |
|---|---|
| `.claude/` (CC infra: hooks, agents, skill, paths, settings, ledger) | 10 |
| root project docs (`CLAUDE.md`, `PROJECT.md`, `README.md`) | 3 |
| `docs/` devlog / flight-card / research records | 6 |
| `docs/defense/` (MKR2 text + tools, no figures/PDF) | 10 |
| code + tests (`scripts/`, `src/mountnav/viewer/`, `tests/`) | 5 |
| `.gitignore` | 1 |

Suite on the staged tree: **1108 passed** in 31.63 s.

## Left out, pending your call

See the tail of `docs/COMMIT_PLAN.msg` for the full reasoning. In short:

- `docs/defense/mkr2/figures/` (31 MB, 13 PNGs) + `deck_final.pdf` (3.4 MB) —
  only 4 figures (~6 MB) reached the deck; the rest are exploration variants,
  regenerable from `mkr2/tools/` only where the source episode still exists.
- `docs/inventory/*.json` (29 KB) — generated census output, cheap either way.

Neither is in `.gitignore`; both stay untracked until you decide.

## Also done, not part of the staged diff

`.gitignore` gained `data/detections_arm2/` (41 MB, 235 files, untracked) —
same derived/regenerable detection-cache shape as the existing
`data/detections/` and `data/detections_gen5/` entries, just not yet covered.
The data itself was never staged.
