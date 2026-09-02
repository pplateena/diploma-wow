---
name: flight-card
description: Write or update a flight card / cheatsheet for live flights, and register it correctly. Use whenever the user asks for a cheatsheet, a flight card, or a plan for a set of flights, and when a flown card needs its results recorded.
---

# Flight card

A flight card is a keyboard-side document: the user reads it mid-session with
the game running. Its job is to make the live read a **judgement** rather than
a description.

**This skill is procedure only.** The format itself — what a card must contain
and in what order — lives in one place and this skill does not restate it.
Restating it created two sources of truth once already.

## 1. Resolve paths, then read the format

Read `.claude/paths.json`. Take `flight_card_format` (the authoritative spec)
and `flight_card_dir` (where cards live).

**Read the format document before writing anything, every time.** Do not write
a card from memory of the rules, and do not summarise them back to the user
from this file — quote the format document. If either path key is missing or
its target does not exist, stop and ask; the docs may have been reorganised.

## 2. Write the card to `flight_card_dir`

Follow the format document exactly. It is fixed by the user's own spec and
neither you nor this skill overrides it.

## 3. Register it

Add the card to the **Existing cards** list in the format document, under
**Current**, in the style of the entries already there.

When a card is superseded, move it to `docs/deprecated/cards/`, move its line
to the **Retired** group, and add a row to `docs/deprecated/README.md` with its
lifecycle — last touched, whether it was used, why it stopped. A card nobody
can find gets rewritten from scratch.

## 4. After the flight

Add an **Actual results** section *under* the predictions.

- **Never edit the predictions.** A card whose predictions were quietly
  corrected to match the outcome is worthless, and worse, it looks reliable.
- Say plainly which predictions were wrong. That is the signal, and the reason
  the card was written before flying.
- If the round produced decision data — scores, takeover rates, holdout metrics
  — that is a devlog trigger too: hand the numbers to the `devlog-writer`
  agent. The card records the flights; the devlog records what they
  established.

## What this skill does not do

It writes, registers and updates cards. It does not decide what to fly, which
policy is the baseline, or what a result means. If a card's results look like
they settle a question, say so and stop — that call belongs to the driver
conversation.
