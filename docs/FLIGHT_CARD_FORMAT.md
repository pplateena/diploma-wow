# Flight card format

**The required shape for every flight card / cheatsheet in this project.**
When the user asks for a cheatsheet or a flight card, this is what it means.
Fixed 2026-08-27 by the user's own spec: *"table with policy-record name-what
to look for, below expected results"*.

---

## The shape

Cards are **appended** to `docs/FLIGHT_CARDS.md`, one dated section per test.
The `flight-card` skill writes them.

### Before the flights: one table

| policy | record name | what to look for | expected |
|---|---|---|---|
| `<bare model name; the active stage resolves it>` | `<record dir to type>` | `<the one question this flight answers>` | `<one line: the prediction and why>` |

- One row per flight, in flying order, each model's flights back to back.
  Names are decided before flying. The section heading names the stage in
  use (`— stage: atlas`).
- **expected** must be falsifiable: "takeover 12–25%, like g5_optonly" and not
  "should fly well". "Unexpected performance is acceptable" is a valid note.
- Nothing else is stored. Chat gets the same table plus a short reasoning.

### After the flights: Results, under the same section

- the live review note, processed into short points;
- metrics, only if they were produced by analysis and handed over;
- one line per expectation: held or wrong. **Never edit the expectations.**

Two flights minimum per claim; session variance here is 1.7×.

## Existing cards

**Current**: `docs/FLIGHT_CARDS.md`, append-only, from G6 on.

**Earlier per-file cards**

- `docs/G5_FLIGHT_CARD.md` — the gen5 models on the rebuilt dataset. Its round
  is complete, with actual results filled in; retire it once the G6 round is
  flown

**Retired** (`docs/deprecated/cards/`, with lifecycle notes in that folder's
README) — kept because a card records what was predicted before a flight, which
stays evidence even when the round is over:

- `G4_TEST_CARD.md` — g4 + the rewritten speed rule
- `RERUN_CARD.md` — the 2026-08-27 rerun round after the SLOW re-arm fix
- `WILD_FLIGHT_CARD.md` — policy flights on the wild course
- `RACE_CARD.md` — 4-race eval batch, 2026-08-24
- `POLICY_CHEATSHEET.md` — a model index rather than a flight card
- `SPEED_RULE_FLIGHT_CARD_2026-08-27.md` — split from the speed-rule doc when
  that became a mechanic spec; its Actual results were never filled in
- `docs/deprecated/defense/mkr2/SHOWCASE_EVAL_CARD.md` — DEMO 2 footage flights

**Not a card.** `docs/SPEED_RULE_CHEATSHEET.md` was listed here once; it is now
the source-of-truth spec for the speed-control mechanic across recording and
live control, not a record of any flight.

## Writing one

`/flight-card` carries the procedure — where cards live, how to register a new
one here, and how to add Actual results afterwards. **This document stays the
authority on the format itself**; the skill defers to it rather than restating
it, so the rules have one home.
