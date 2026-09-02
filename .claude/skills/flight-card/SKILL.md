---
name: flight-card
description: Write or update a flight card / cheatsheet for live flights, in this project's mandated format — the table, the predictions written before flying, and the Actual results added after. Use whenever the user asks for a cheatsheet, a flight card, or a plan for a set of flights, and when a flown card needs its results recorded.
---

# Flight card

A flight card is a keyboard-side document: the user reads it mid-session with
the game running. Its job is to make the live read a **judgement** rather than
a description.

## 1. Resolve paths, then read the format

Read `.claude/paths.json`. Take `flight_card_format` (the authoritative spec)
and `flight_card_dir` (where cards live). **Read the format document before
writing anything** — it is fixed by the user's own spec and this skill does not
override it. If either key is missing or its target does not exist, stop and
ask; the docs may have been reorganised.

## 2. The two mandatory elements, in this order, before anything else

### A table — one row per flight

| policy | record name | what to look for |
|---|---|---|
| `<checkpoint name, or "(none)">` | `<the record dir to type in>` | `<the one thing this flight is FOR>` |

- **policy** — name only, no path, exactly as it goes in the UI field.
- **record name** — decided *before* the flight. A flight named at the keyboard
  is a flight whose name encodes nothing.
- **what to look for** — one sentence, the single question this flight answers.
  Two things being watched is two rows, or two flights.

Rows in the order they will be flown.

### Expected results — immediately below the table

Written **before flying**, with numbers wherever numbers exist. State them so
they can be **wrong**:

- ✅ "2–10 presses, clustered at recoveries, none on open sections"
- ✅ "takeover within 5–11%, the same band as the two v1 flights"
- ❌ "should fly well"  ❌ "watch how it handles the mid section"

This project has had offline proxies rank backwards four times. A card without
falsifiable predictions cannot catch the fifth.

Everything else — settings, button sequences, thresholds, glossaries — goes
**below** these two.

## 3. Standing rules on every card

- **State what is NOT verified**: which recordings the numbers came from, what
  was clamped or broken when those were made, which claim rests on n=1.
- **Two flights minimum per claim.** Session variance here is 1.7×; no single
  flight settles anything.
- **Name the provenance field.** If a manifest flag distinguishes this flight
  from the one it will be compared against, name it — `ensemble_decay` silently
  differing between generations invalidated a whole comparison once.

## 4. Recording it in the markdown

Two writes, and both matter.

**On creation** — after the card file exists, add one line to the *Existing
cards* list at the bottom of the format document, in the same style as the
entries already there:

```
- `<path to the card>` — <what round it covers> (current)
```

Mark superseded cards by dropping their `(current)` marker rather than deleting
the line. A card nobody can find is a card that gets rewritten from scratch.

**After the flight** — add an **Actual results** section *under* the
predictions.

- **Never edit the predictions.** A card whose predictions were quietly
  corrected to match the outcome is worthless, and worse, it looks reliable.
- Say plainly which predictions were wrong. That is the signal — it is the
  reason the card was written before flying.
- If the round produced decision data (scores, takeover rates, holdout
  metrics), that is a devlog trigger too: hand the numbers to the
  `devlog-writer` agent. The card records the flights; the devlog records what
  they established.

## 5. What this skill does not do

It writes and updates cards. It does not decide what to fly, which policy is
the baseline, or what a result means. If the card's own results look like they
settle a question, say so and stop — that call belongs to the driver
conversation.
