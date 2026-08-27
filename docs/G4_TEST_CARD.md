# g4 + rewritten speed rule — test card

Two things became testable at 01:22: **`g4_a010_t10`** (the τ/α de-confounder)
and the **rewritten speed rule**. They must not be tested in the same flight.
Format: `docs/FLIGHT_CARD_FORMAT.md`.

---

## Flights

The speed rule is **on for everything** — it is part of the system now, not a
variable. Every comparison below is rule-on against rule-on.

| policy | record name | what to look for |
|---|---|---|
| `g4_a010_t10` | `g4_t10_wild` | τ=0.10 with α=0.10. Does it beat the 105.3s rule-on baseline — and does the rewritten rule behave? |
| `g4_a010_t10` | `g4_t10_wild2` | Second flight. Session variance is 1.7×; one flight settles nothing. |
| `g3_a005_split` | `g3_a005_wild2` | If time allows. α=0.05 at the same τ, n=2. |

## The baseline, rule-on

| flight | race_s | tko% | loss |
|---|---|---|---|
| `g3speed_pass_split_wild` | 103.7 | 5.9 | 3 |
| `g3speed_wild2` | 106.8 | 5.7 | 2 |
| **mean** | **105.3** | **5.8** | 2.5 |
| `g3_a005_wild` | 104.0 | 7.2 | 1 |

`g3_pass_split` rule-on is **n=2** and tight (3.1s apart, 0.2pp apart). That is
the number to beat, and it is a far better reference than the single rule-off
87.0s flight ever was.

## Expected results

Written before flying, 2026-08-27 01:30.

- **g4 lands 95–110s, takeover 4–8%.** τ=0.10 raised offline `amp_yaw`
  0.3306 → 0.3487 (+5.5%), the metric that tracks "acts instead of drifting
  straight". I expect a small real gain over 105.3s, not a large one.
- **Worse than 110s or above 8% takeover** means offline `amp_yaw` ranked
  backwards — the fifth time on this project — and τ should be dropped as an
  axis rather than tuned further.
- **6–14 rule presses**, mixed `surge`/`whirl`/`brake`. **Over 20 means the
  charge band is too loose.**
- **No stranding at zero charges.** `g3_a005_wild` sat at 0.0 for 8.7s; the
  2.0/3.0 band exists to make that impossible. One occurrence is a failed fix.
- **Whirl actually fires** in a sustained slow stretch. If a 20s+ slow section
  produces no whirl, escalation is not reaching.
- **It will still fail the last sharp turn.** `own%` ≈ 0 has survived every
  model this project has trained.

**One confound to name rather than hide:** the two baseline flights used the
OLD rule; g4 will fly the rewritten one. So a difference is model-or-rule, not
model alone. With rule-off out of scope that is the honest cost, and it is
much smaller than comparing against a rule-off flight would have been.

The prediction I am least sure of is the press count — FALLING now has no
hysteresis and fires every 1.5s while airborne below 20, and nothing offline
bounds that honestly.

## Actual results

*(fill in after flying — do not edit the predictions above)*

---

## What changed since the last round

**Model.** `g4_a010_t10`, trained 01:16, on the exact g3 recipe (51,880 train /
4,044 holdout chunks, 83 add-episodes, add-weight 1.0, both course caps). The
α/τ square is now complete on one shared holdout:

| model | α | τ | rmse | **amp_yaw** |
|---|---|---|---|---|
| `g3_pass_split` | 0.10 | 0.30 | 1.5933 | 0.3306 |
| `g3_a005_split` | 0.05 | 0.10 | 1.5905 | 0.3364 |
| **`g4_a010_t10`** | **0.10** | **0.10** | 1.5913 | **0.3487** |

**τ helps (+5.5% amp), α=0.05 hurts (−3.5%).** rmse cannot separate them —
all three within 0.3% — so the live τ effect you reported on `g3_a005_split`
is attributable to τ, and it was better *despite* its α, not because of it.

**Rule.** Four changes:

| change | why |
|---|---|
| `brake` under 3 charges | your rule |
| FALLING = `is_falling` **or** airborne < 20 | `is_falling` was true 0.0–1.2s of a 104–134s race; slow gliding ran 24.7–47.5s |
| escalate to `whirl` after 2 unrecovered presses | surge ~43 vs whirl ~65; 11 surges never recovered one 28.6s stretch |
| `min_charges` 1.0 → **2.0** | `g3_a005_wild` reached 0.0 and was stranded 8.7s — 1.0 was a cliff, not a reserve |

Clean human runs barely move: **2.42 → 2.55** spending presses/race, plus 1.42
brake/race. The rule stays inert on flying that is going well.

## Settings

| | |
|---|---|
| execution | **chunked** — the rule is only wired into the chunked runner |
| ensemble decay | **0.3**, fixed |
| plan tick | 0.0199 |
| speed rule | **on** — always |
| record | press **gen** before Start |

The status line now shows the rule live, and **turns red when SLOW is
un-armed** — that is the state that silently sank the h4 flight. Unflown, so
tell me if it wraps or is too shouty.

## Read the numbers against the notes, not instead of them

Last round the two best-looking rows in the table were both DNFs, and the
lowest takeover ever recorded (1.8%) was a flight the operator chose not to
rescue. **`race_s` measures the recording; takeover% measures the operator.**
Neither means anything without the note.

Write the review even for a flight that goes fine — the second paragraph is
where the signal has been every time.

## Still open

- **The speed-test mode cannot record** — being fixed now. That is capability,
  not a plan: it makes human-flown runs with the rule active *capturable*.
  **What goes into the next generation is gated on the data revamp** the owner
  has a strategy for, and no dataset decision should be made ahead of it.
