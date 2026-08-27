# Rerun card — 2026-08-27, after the SLOW re-arm fix

What is worth re-flying now that `slow_rearm_s` exists, and why each one.
Current generation only (`g3_*`, baseline `g3_pass_split`). Format:
`docs/FLIGHT_CARD_FORMAT.md`.

---

## Flights

| policy | record name | what to look for |
|---|---|---|
| `g3_pass_split` | `g3_base_wild2` | **Rule OFF.** The baseline is still n=1. Does 87.0s / 5.5% / zero losses reproduce at all? |
| `g3_pass_split_h4` | `g3_h4_rearm_wild` | **Rule ON, fixed.** Was h4 genuinely bad, or was it a locked-out rescue? The fix changes this flight and only this one. |
| `g3_pass_split` | `g3speed_wild2` | **Rule ON.** The fix leaves this config bit-identical, so this is a pure repeat: were 103.7s and 3 losses real, or a bad run? |
| `g3_a005_split` | `g3_a005_wild` | Never flown. α=0.05 τ=0.10 with the split columns. |

Fly **1 and 2 first**. Everything currently claimed about this generation rests
on single flights, and 2 is the only flight whose outcome the fix can change.

## Expected results

Written before flying, 2026-08-27.

- **Flight 1 does not reproduce 87.0s.** I predict **90–105s** and **5–11%**
  takeover. The record was the best wild flight of the generation and best
  flights are usually somewhat lucky. If it comes back at 87s ±3 and zero
  losses, the baseline is real and stronger than I think.
- **Flight 2 improves on 132.9s but stays worse than h8.** Predict
  **105–125s**, takeover **8–12%**. The fix takes h4 from 7 surges to 13 on the
  recorded telemetry, so if the lockout was the whole story this should land
  near flight 3's numbers — I do not believe it will. **h4 was also worse on
  `|yaw|` (18.53 vs 30.23) and commit (24.6 vs 41.8), which the rescue rule
  cannot touch.**
- **Flight 2 does NOT reach h8 parity.** Stated separately because it is the
  claim the flight most tempts you to make.
- **Flight 3 lands 90–110s with 0–3 losses.** The 3 losses are the number I
  most expect to be a one-off.
- **Flight 4 is a coin flip.** No logged baseline for α=0.05 with split
  columns; stated so it cannot be claimed as expected either way afterwards.

**Across flights 2 and 3, watch the press count.** The rule should stay in the
2–10 band on a flight that is going well, and only exceed it on one that is
stuck. If a *good* flight comes back with 15+ presses, `slow_rearm_s=8.0` is
too aggressive and that is the finding.

## Actual results

Flown 2026-08-27 00:45-00:52. **Flight 1 was skipped again** — `g3_base_wild2`
does not exist, so the rule-off baseline is still the single 87.0s flight and
every row below is measured against n=1. Third time it has been carded first
and not flown.

| flight | episode | race_s | tko% | slow% | medspd | loss P/H | rule presses |
|---|---|---|---|---|---|---|---|
| 1 rule OFF | *(not flown)* | — | — | — | — | — | — |
| 2 h4, fixed | `g3_h4_rearm_wild` | 92.0 | **1.8** | 21.6 | 51.5 | 0/0 | 6 surge |
| 3 h8, repeat | `g3speed_wild2` | 106.8 | 5.7 | 34.6 | 44.8 | 2/0 | 12 surge / 1 ascent |
| 4 α=0.05 τ=0.10 | `g3_a005_wild` | 104.0 | 7.2 | 39.4 | 45.6 | 1/0 | 12 surge / 1 ascent |

**Scored against the predictions:**

- ❌ *"Flight 2 improves on 132.9s but stays worse than h8; predict 105–125s,
  takeover 8–12%"* — **wrong on the numbers, right on the verdict.** 92.0s and
  1.8%, both outside the predicted band and both better than h8. But the flight
  **failed the hard middle section**, and the 1.8% is low because the operator
  deliberately did not intervene: *"didnt intervene, resulted in failing in the
  middle hard part."* The predicted band was beaten by a flight that lost.
- ✅ *"Flight 2 does NOT reach h8 parity"* — right, on the review
  (*"majorly worse then best seen"*), not on the table.
- ❌ *"The fix takes h4 from 7 surges to 13"* — live gave **6**, fewer than the
  broken flight's 7. The fixed flight was never stuck (1.3s un-armed below 35,
  against 46.0s on the broken one), so the fix had nothing to do. **The
  improvement is not attributable to it.**
- ✅ *"Flight 3 lands 90–110s with 0–3 losses"* — 106.8s, 2 losses. The 3
  losses were indeed a one-off.
- ⬜ *"Flight 4 is a coin flip"* — the operator calls it the new baseline
  (*"much better recoveries compared to bigger tau, much more reactive to
  appearing ring"*), which the table does not show (7.2% is the round's second
  highest takeover). α and τ are **confounded** in that checkpoint, so the
  review's τ attribution is a hypothesis.
- ❌ *"Watch the press count — 15+ on a good flight means 8.0 is too
  aggressive"* — **the threshold was set at the wrong number.** At **12**
  presses `g3_a005_wild` ran the charge bar to **zero**: 8.7s at 0.000 charges,
  6.0s of the rule blocked on `no charges`. No earlier flight went below 4.125.
  Re-tune rather than revert — it happened on the best-reviewed flight of the
  round.

**The two best-looking rows in this table are both DNFs** (`g3_h4_rearm_wild`
here, `g3_pass_split_h4_wild2` on the previous card). Full analysis in
`docs/devlog.md` 2026-08-27 01:00.

---

## What changed since the last round

`SLOW` re-arms on **speed ≥ 45 OR 8s since it fired**, instead of speed alone.
Before, a flight whose speed never reached 45 disabled its own rescue rule
permanently — measured at **46.0s of `g3_pass_split_h4_wild`'s 133.0s race — 34.6%**.
(This read 41.2% when written; the seconds reproduce exactly, the
percentage does not under any denominator. See the devlog entry.)

Effect on the flights already flown, replayed against their own telemetry:

| flight | before | after |
|---|---|---|
| `g3speed_pass_split_wild` (h8) | 7 surge / 3 ascent | **unchanged** |
| `g3_pass_split_h4_wild` (h4) | 7 surge / 5 ascent | 13 surge / 5 ascent |
| 31 clean runs | 2.42/race | 2.48/race |

Inert on flights that are flying well; active only on one that is stuck. That
asymmetry is why flight 2 is the interesting rerun and flight 3 is a pure
repeat.

**The replay cannot tell you whether the extra surges help.** It reads recorded
telemetry, so the speed a hypothetical surge would have produced is not
simulated and neither is the charge it would have cost. With 6 charges and
`min_charges` at 1, the live count will be lower than 13. Only the flight
answers this.

## Where the generation actually stands

| policy | flights | tko% | race_s | loss | note |
|---|---|---|---|---|---|
| **`g3_pass_split`** | 2 | 5.5 / 5.9 | 87.0 / 103.7 | 0 / 3 | baseline; one rule-off, one rule-on |
| `g3_nopass_split` | 1 | 14.9 | 97.9 | 1 | α=0.00 |
| `g3_pass_split_h4` | 1 | 11.4 | 132.9 | 5 | flown with the broken re-arm |
| `g3_a005_split` | 0 | — | — | — | never flown |

**Every row is n=1 per configuration.** Session variance on this project is
1.7×, so nothing here is settled — including the claim that `g3_pass_split` is
the best model, which rests on the single 87.0s flight.

## Settings

| | |
|---|---|
| execution | **chunked** (the rule is only wired into the chunked runner) |
| ensemble decay | **0.3**, fixed — do not vary it in this round |
| plan tick | 0.0199 |
| speed rule | **off** for flight 1, **on** for 2, 3, 4 |
| record | press **gen** before Start — a blank record dir silently does not record |

After each flight verify `policy_weights` and **`speed_rule`** in
`manifest.json`. A rule-on and a rule-off flight are indistinguishable
afterwards without it.

Score with:

```bash
.venv/bin/python -u scripts/score_eval.py g3_base_wild2 g3_h4_rearm_wild g3speed_wild2
```
