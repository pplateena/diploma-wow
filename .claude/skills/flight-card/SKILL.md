---
name: flight-card
description: Write a flight card / cheatsheet for live flights, and fill in its Results after the flights. Use whenever the user asks for a cheatsheet, a flight card or a plan for a set of flights - AND automatically whenever flight results are being discussed (review notes, scores, "how did it go") for a test that has a card.
---

# Flight card

A card has two moments: **before** the flights (the table and expectations)
and **after** them (the results). Both are appended to one file.

Read `.claude/paths.json` for `flight_cards` (the append-only file) and
`flight_card_format` (the shape). If either is missing, stop and ask.

## Before the flights

**Work only from data already present.** One small read of the latest results
for a prior is enough. Never start a research round to sharpen a prediction.
"Unexpected performance is an acceptable result" is a valid note.

1. **Append** a new dated section to `flight_cards` in the format's shape: the
   table, with one line of expectation-and-reasoning per flight. Nothing else
   is stored.
   - **Several models on one card: fly each model's flights back to back**,
     e.g. default, default, reverse, reverse. Never interleave them (owner,
     2026-09-10).
   - **The policy column holds the bare model name** (`g6_baseline`), not
     `stage/policies/…`: the UI's active stage resolves it. Put the stage in
     the section heading instead (`— stage: atlas`), so the card records which
     stage was in use.
2. **In chat, send the same table** so it can be copied, followed by at most
   half of the reasoning, weighted toward *what to look for*.

## After the flights: fill in Results

Triggered by the user reporting results or starting to think about them. No
separate request is needed.

1. Append a **Results** block under that test's section:
   - the live review note, processed into short points;
   - metrics, **only when they are handed to you** — fill them in, never run
     the scoring yourself;
   - one line per expectation: held or wrong. Never edit the expectations.
2. If the results carry decision data, that's a devlog trigger: hand the
   numbers to `devlog-writer`.

## What this skill does not do

It does not decide what to fly, rank policies, or conclude what a result
means. It does not research or build anything.
