# Flight card format

**The required shape for every flight card / cheatsheet in this project.**
When the user asks for a cheatsheet or a flight card, this is what it means.
Fixed 2026-08-27 by the user's own spec: *"table with policy-record name-what
to look for, below expected results"*.

---

## The mandatory core

Two elements, in this order, before anything else on the page:

### 1. A table — one row per flight

| policy | record name | what to look for |
|---|---|---|
| `<checkpoint name, or "(none)">` | `<the record dir to type in>` | `<the one thing this flight is FOR>` |

- **policy** — name only, no path, exactly as it goes in the UI field. `(none)`
  when the flight has no policy.
- **record name** — the actual string to type into the record field. Decided
  *before* the flight, not after; a flight named at the keyboard is a flight
  whose name encodes nothing.
- **what to look for** — one sentence. The single question this flight
  answers. Not a checklist, not settings — those go below the table. If two
  things are being watched, that is two rows or two flights.

One row per flight, in the order they will be flown.

### 2. Expected results — immediately below the table

What you predict, **written before flying**. Numbers where numbers exist.

This is the part that makes the card worth writing: a prediction recorded
before the flight is the only thing that makes the live read a judgement
rather than a description. This project has had offline proxies rank
backwards four times; a card without predictions cannot catch the fifth.

State them so they can be **wrong**:

- ✅ "2–10 presses, clustered at recoveries, none on open sections"
- ✅ "takeover within 5–11%, the same band as the two v1 flights"
- ❌ "should fly well"
- ❌ "watch how it handles the mid section"

---

## After the flight

Add an **Actual results** section under the predictions. **Do not edit the
predictions** — a card whose predictions were quietly corrected to match the
outcome is worthless, and worse, it looks reliable.

Say plainly which predictions were wrong. That is the signal.

---

## Everything else is optional

Settings, button sequences, threshold tables, status-line glossaries, what to
watch for, what is not verified — all useful, all *below* the two required
elements. A reader at the keyboard mid-session reads the table and the
predictions; everything after that is reference.

## Standing rules that apply to every card

- **State what is NOT verified.** Every card carries the known limits of the
  numbers on it — which recordings they came from, what was clamped or broken
  when those were made, which claim rests on n=1.
- **Two flights minimum per claim.** Session variance on this project is 1.7×;
  no single flight settles anything.
- **Name the provenance field.** If a manifest flag distinguishes this flight
  from the one it will be compared against, name it on the card. `ensemble_decay`
  silently differing between generations invalidated a whole comparison once.

## Existing cards

**Current**

- `docs/G5_FLIGHT_CARD.md` — the gen5 models on the rebuilt dataset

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
