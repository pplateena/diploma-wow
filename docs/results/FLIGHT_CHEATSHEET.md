# Flight cheatsheet — 2026-08-25

Four courses, **eight flights**, three of them beyond the `facing` baselines
you are already recording. (Q3 was dropped — answered offline, see below.)

## Policy / record name, per course

Fly the baseline FIRST on each course so the comparison is same-session.

    wild_preserve_stalom
      1  policy_r40_facing      ev2_facing_wild
      2  policy_fac_base        ev2_facbase_wild

    vakthros_ascent
      1  policy_r40_facing      ev2_facing_vakthros
      2  policy_fac_base        ev2_facbase_vakthros
      3  policy_fac_no_next     ev2_nonext_vakthros

    river_rapids
      1  policy_r40_facing      ev2_facing_river
      2  policy_fac_no_next     ev2_nonext_river

    sundapple_copse_circuit
      1  policy_r40_facing      ev2_facing_sundapple

Settings everywhere:

    chunked ☑ · ensemble ☑ · decay 1.0 · latency-compensate ☐

**Check `policy_weights` in the manifest after every flight.** One run this
session was named for a model it did not load and it was only caught in
scoring.

---

## Why so few models

The ablation round produced a spread of **0.039 rmse across all twelve
configurations**, against a noise floor of ~0.03. Offline cannot rank them —
so flying them all would be twelve flights to distinguish things that are not
distinguishable. Instead each flight below tests **one question**, and the
model is chosen because it is the sharpest available instrument for that
question, not because it scored best.

Two questions left to fly, three flights.

| Q | question | model | flown on |
|---|---|---|---|
| **Q1** | did the added eval data help or hurt? | `policy_fac_base` | wild, vakthros |
| **Q2** | is the `next` ring causing the multi-ring trouble? | `policy_fac_no_next` | vakthros, river |
| ~~Q3~~ | ~~is everything beyond `cur.u`/`cur.v` decoration?~~ | — | **answered offline, not flown** |

`policy_r40_facing` is the baseline on all four courses. Fly it **first** on
each course so the comparison is same-session.

---

## Course 1 — wild_preserve_stalom (17 training eps, memorised) · 2 flights

Where the new data landed hardest (+6 episodes) and where you have the richest
reference set. Best-case performance, not generalisation.

    1. policy_r40_facing     baseline
    2. policy_fac_base       Q1 - the data question

**Reference — `facing`, prior flight:** commit **23.1**, yawrev **1.71**,
|yaw| 39.45, tko **3.4%**, 0 flight losses, 2 ability presses. This is the
best flight of the project; anything here is measured against it.

---

## Course 2 — vakthros_ascent (0 training eps, unseen) · 3 flights

The discriminating course — genuinely held out, and the one whose reviews keep
naming multi-ring indecision.

    1. policy_r40_facing     baseline
    2. policy_fac_base       Q1 - does the data help where it was NOT trained?
    3. policy_fac_no_next    Q2 - multi-ring

**Reference — `facing`, prior flight:** commit **9.2**, yawrev **2.08**,
|yaw| 19.19, tko **17.5%**, 2 losses, 14 abilities. Note that flight had
tick-rate stalls (p95 82.7 ms) from a background job, so re-flying the
baseline here is worth it regardless.

Other prior vakthros flights: `r40` commit 5.4 / yawrev 4.23 / tko 10.7%;
`facing_vec512` commit 8.1 & 7.6 / yawrev 3.87 & 3.23.

---

## Course 3 — river_rapids (0 training eps, unseen, hardest) · 2 flights

The worst course on record. If `no_next` helps anywhere, it helps here.

    1. policy_r40_facing     baseline  (never flown here with facing)
    2. policy_fac_no_next    Q2 - multi-ring

**Reference — `r40`, prior flight:** commit **4.0** (lowest ever recorded),
yawrev 3.55, |yaw| 14.32, tko **21.0%**, **8 flight losses**. Everything about
this is bad, which makes it the most sensitive place to detect an improvement.

---

## Course 4 — sundapple_copse_circuit (4 training eps, thin) · 1 flight

    1. policy_r40_facing     baseline only

Sundapple gets one flight because no model in this round is specifically about
it — it is here to complete the `facing` familiarity curve (17 / 4 / 0 / 0),
which is the strongest evidence you have that performance tracks training
representation. If you need to cut a flight anywhere, cut this one last: the
curve is the thesis argument.

**Reference — `facing_vec512`, prior flights:** commit 8.4 & 13.0, yawrev
3.22 & 2.38, tko 15.3% & 21.3%, 4-5 losses.

---

## Decision rules — what each outcome means

### Q1 · `policy_fac_base` vs `policy_r40_facing`

The prediction is that it flies **worse**: ampY went 0.45 → 0.54 on the same
holdout while rmse got slightly worse (1.618 → 1.666), and high amplitude has
meant oscillation live twice this session.

- **commit ↓ and yawrev ↑** → adding takeover data at weight 4 is now hurting.
  Lower `--add-weight`, or stop adding correction data. Confirms amplitude as
  an anti-predictor a third time.
- **commit ≈ and tko ↓** → the data helped and the amplitude rule is broken.
  That would be a genuinely important negative result about our own metric.
- **Different answers on wild vs vakthros** → the data helps where it was
  collected and not elsewhere, i.e. it is memorisation, not skill.

### Q2 · `policy_fac_no_next` vs `policy_r40_facing`

- **yawrev ↓ and `two_rings` improves** → the next ring was the problem. Drop
  the block permanently: it is 8 of 23 columns for free.
- **≈ on both** → the next ring is inert; stop attacking multi-ring from the
  input side and look at the detector or the coherence pass instead.

### Q3 · answered offline — no flight needed

`policy_fac_uv_only` (only `cur.u`, `cur.v`; 21 of 23 columns zeroed) scores
**2.862** against the control's 2.668. That is **+0.194 — five times the
entire 0.039 spread of the twelve-model round**, and far outside the ~0.03
noise floor. Amplitude also fell to 0.31, the lowest of any model.

So the inputs are **not** decoration, and the flight was cancelled.

This resolves the round's apparent paradox. The vector columns are
individually **redundant** — remove any subset and the rest compensates, at a
cost of ≤0.036 — but collectively **load-bearing**, worth 0.194. Both facts
are the signature of a heavily redundant encoding, not of a useless one.

**Follow-up (14:15) — `facing_rate` is the exception, and it is a big one.**
Adding just `facing_rate`/`facing_present` back to the two-column model:

    holdout       u,v      u,v+facing   all 23
    new (846)    2.862       2.742       2.668
    old (553)    1.799       1.718       1.666

Two columns of measured yaw rate are worth **more than the other nineteen
combined** (−0.120 vs −0.074 new; −0.081 vs −0.052 old), reproduced on both
holdouts.

That explains why the twelve-model round looked flat: **every one of those
models carried `--facing-rate`.** The round tested the detection columns,
which are mutually redundant, while the column that actually matters was held
fixed. So the corrected reading is: `cur.u`/`cur.v` are the core,
`facing_rate` is the single most valuable input in the feature set, and the
remaining nineteen are redundant refinement with no individual one worth
targeting.

None of this changes the flight plan — Q1 and Q2 remain open and unanswered by
it.

---

## Scoring afterwards

    .venv/bin/python -u scripts/score_eval.py <episode> ...

**Rank on `commit` and `yawrev/s`.** They repeat to a few percent across
re-flights. Race time and takeover% moved 15-23% on a repeat of the *same*
model, so treat them as corroboration only. Never compare `commit` across
courses — it is a model×course property, not a model property.

**On compacted episodes `race_s`, `slow%`, `medspd` and losses cover kept
frames only** (the scorer prints a warning). The command-stream metrics come
from `policy_full.jsonl` and are complete.

Review fields that have carried real signal: `opposite_steering` (reproduces
`yawrev/s` almost exactly), `two_rings`, `no_detection`, `close_range`. Gate
counts have to be yours — no addon API exposes them (PROJECT.md §7 V9).
