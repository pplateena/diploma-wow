# Speed rule — flight card, 2026-08-27

**Preserved, not current.** This was the flight-card half of
`docs/SPEED_RULE_CHEATSHEET.md`, split out on 2026-09-02 when that file became
the speed-control mechanic spec.

Its **Actual results were never filled in**. Per `docs/FLIGHT_CARD_FORMAT.md`,
predictions are never edited after the fact — so this is kept verbatim rather
than corrected or completed.

Note that the mechanic has since changed in ways these predictions do not
account for: escalation (`surge` -> `whirl`), the recharge behaviour (`brake`),
the absolute SLOW re-arm timer, and `min_charges` 1.0 -> 2.0. The predictions
below describe a four-behaviour rule that no longer exists in that form.

---

## Flights

| policy | record name | what to look for |
|---|---|---|
| `(none)` | *not recorded* | Does the rule press the right key at the right moment, with nothing else in the loop? **(flown 2026-08-27 — clean)** |
| `g3_pass_split` | `g3speed_<course>_1` | Does the rule help or hurt a policy flight — and does a press ever throw the policy off? |
| `g3_pass_split` | `g3speed_<course>_2` | Second flight of the same config. Session variance is 1.7×; one flight settles nothing. |

Fly a **rule-off** flight of `g3_pass_split` in the same session if there
isn't a recent one — the comparison is worthless against a flight from a
different day. `manifest.json` carries `speed_rule: true|false` to tell them
apart.

## Expected results

Written before flying, 2026-08-27.

- **2–10 presses per race**, `ascent` + `surge` only. The offline dry run says
  2.4/race on clean human runs; a policy flight stalls more, so the honest
  prediction is **higher — 4–12** — and above ~15 the rule is fighting the line
  rather than rescuing it.
- **Presses cluster at recoveries** — after a stall, after terrain contact —
  and **none on fast open sections**.
- **Zero presses while disarmed or during an LMB takeover.** This is a
  correctness property, not a preference. One press there is a bug.
- **No key stuck down.** Ever, once.
- **Takeover % within the rule-off flight's band, or better.** `g3_pass_split`
  is 5.5% takeover with zero losses. I predict the rule **does not improve
  takeover** — it fires 2-3 times a race and the failures are the same 4–6
  places that defeat every model. If takeover moves either way by more than
  ~3pp, something more interesting than the rule is happening.
- **The rule will not fix the mid-section failure.** That is a perception and
  route problem; a surge into the same wrong turn is a faster wrong turn.

The prediction most likely to be wrong is IMPACT — see *What is NOT verified*.

## Actual results

*(fill in after the flights — and do not edit the predictions above)*

## Buttons

| flight | button | checkbox | steers | records |
|---|---|---|---|---|
| speed only | `Speed test` | — | no | no |
| policy + rule | `Start` | **speed rule** | yes | yes |

- **Chunked execution is required.** With `single-step` selected the checkbox
  logs `speed rule is only wired into chunked execution - running WITHOUT it`
  and the flight proceeds with no rule. Read the log line.
- `dry run` suppresses all injection, rule included — the presses are logged,
  not sent.
- F3 arms as always. **The rule is never consulted while disarmed or during an
  LMB takeover**, so nothing fires while you fly. It resets on every arm edge.
- `speed test` mode lifts the `in_race` gate so you can test on open ground.
  A **policy flight keeps it** — outside a race the rule does nothing.

---
