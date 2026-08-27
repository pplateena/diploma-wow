# Wild — policy flight card

Course: **wild**. Best model and every comparison that exists on this course.
Written 2026-08-27. Format: `docs/FLIGHT_CARD_FORMAT.md`.

---

## Flights

| policy | record name | what to look for |
|---|---|---|
| `g3_pass_split` | `g3_pass_split_wild2` | **The missing second flight.** Does 5.5% / zero losses reproduce, or was the record a good run? |
| `g3_pass_split` | `g3speed_pass_split_wild` | Speed rule ON. Does pressing surge fix the understeer that four separate flights blamed on speed? |
| `g3_pass_split_h4` | `g3_pass_split_h4_wild` | Never flown. Horizon 4 against horizon 8 with the split columns. |

Fly them **in this order**. Flight 1 is worth more than the other two combined:
`g3_pass_split` is the model of record on the strength of **one** wild flight,
and the standing rule on this project is two flights minimum because session
variance is 1.7×. Everything below is being compared against an n=1 number.

Keep the executor fixed — **`ensemble_decay` 0.3**, chunked. It is what makes
the nine ev4 flights and everything since mutually comparable, and a silent
difference in it already invalidated one cross-generation comparison.

## Expected results

Written before flying, 2026-08-27.

- **Flight 1 lands 5–11% takeover, not 5.5%.** A repeat of exactly 5.5% would
  be luck. I expect the pair to *mean* near 7% and for the record to look
  slightly worse in hindsight — that is the usual shape here.
- **Flight 1 keeps zero or one loss.** Two or more would mean the zero-loss
  result was the outlier, not the model.
- **Flight 2 does not improve takeover, and may cost 1–3pp.** The rule fires
  2–4 times a race and the failures on wild are the *last sharp turn*, which is
  a perception and route problem. A surge into the same wrong turn is a faster
  wrong turn.
- **Flight 2's honest target is race time, not takeover** — if speed is really
  the missing axis, 87.0s should come down. I predict **80–87s**.
- **Both g3 flights fail at the same last turn** as `g3_pass` and `g3_nopass`
  already did. `own%` ≈ 0 has survived every model this project has trained.
- **Flight 3 is a coin flip.** The h2/h4 sweep was never written up, so there
  is no logged baseline to predict from. Stated so it cannot be claimed later
  as expected either way.

The prediction most likely to be wrong is flight 2's — see *What is NOT
verified* in `docs/SPEED_RULE_CHEATSHEET.md`.

## Actual results

Flown 2026-08-27 00:26 and 00:29. **Flight 1 was skipped** — the second
rule-off `g3_pass_split` flight still does not exist, so the baseline is still
n=1 and everything below is measured against one flight.

| flight | config | race_s | tko% | slow% | medspd | loss P/H | rule presses |
|---|---|---|---|---|---|---|---|
| `g3_pass_split_wild` | h8, rule **off** | **87.0** | **5.5** | 31.5 | 49.6 | **0/0** | — |
| `g3speed_pass_split_wild` | h8, rule **on** | 103.7 | 5.9 | **18.1** | **53.1** | 3/0 | 9 |
| `g3_pass_split_h4_wild` | h4, rule **on** | 132.9 | 11.4 | 40.3 | 43.6 | 5/0 | 10 |
| `g3_pass_split_h4_wild2` | h4, rule **on** | 78.5 | 3.3 | 45.7 | 42.7 | 0/0 | 2 |

`g3_pass_split_h4_wild2` was not on this card — an unplanned second h4 flight
at 00:33, still pre-fix. **It is a DNF** (*"seems like steering stopped working
midway here as well didn't finish"*) and its recording begins at `race_time`
6.64, so its 78.5s is a truncated race clipped at both ends, not a fast one.
Added here because leaving the round's best-looking row out of the table is
how it gets cited later as a result. See `docs/devlog.md` 2026-08-27 01:00.

**Scored against the predictions:**

- ✅ *"Flight 2 does not improve takeover, may cost 1–3pp"* — **right**.
  5.5 -> 5.9, +0.4pp, noise.
- ❌ *"Flight 2's honest target is race time; I predict 80–87s"* — **wrong, and
  badly**. 103.7s, **16.7s slower**, with 3 flight losses against 0.
- ✅ *"Flight 3 is a coin flip"* — it lost. 132.9s, 11.4% takeover, 5 losses.
- ⬜ *"Both g3 flights fail at the same last turn"* — neither review mentions
  it. Unresolved, not confirmed.

**The rule did exactly what it was built to do, and the race got slower.**
`slow%` nearly halved (31.5 -> 18.1) and median speed rose 49.6 -> 53.1, above
the comfort band. So the mechanism works. But race time went UP 16.7s and
losses went 0 -> 3. Higher speed, slower race. The human review disagrees with
the numbers — *"passed, might be best ever recorded, performed well at
recoveries"* — and per `score_eval.py`'s own docstring the review is the
primary evidence, so this is recorded as a **conflict, not a result**. n=1 on
both sides.

### The SLOW re-arm locks the rule out — measured

The user's live read was *"by the 50% mark speed control seemed to fell off"*.
It did not stop firing (h4 fired at 102s, 115s, 125s), but replaying
`SpeedController` over each flight's own telemetry shows the rescue rule
disabled for most of the bad flight:

| flight | airborne & speed<35 with SLOW un-armed | % of flight un-armed |
|---|---|---|
| `g3speed_pass_split_wild` | 8.2s | 7.9% |
| `g3_pass_split_h4_wild` | **46.0s** | **34.6%** |

*(Corrected 2026-08-27: this row read 41.2% when first written. The 46.0s
reproduces exactly; the percentage does not under any denominator — in-race
133.0s gives 34.6%, airborne 128.8s gives 35.7%. The same computation gives the
row above exactly, so it was arithmetic, not a different definition. `41.2%` is
still carried in `speed_control.py`'s `SLOW_REARM_S` comment and
`live_chunked.py`'s `speed_status` docstring.)*

SLOW is edge-triggered and re-arms only above **45**. On a flight where the
policy cannot build speed — h4's median was 43.6 — speed never crosses 45, so
SLOW fires once and is **permanently disabled**. The mount spent 46 seconds
airborne below 35 with the rescue rule switched off.

This was flagged as a risk when the rule was designed (*"a flight that
oscillates 30–44 gets exactly one rescue and then never again"*) and dismissed
as unlikely. It is the dominant failure mode of the h4 flight.

### Not a bug: the 27-28s surge burst

Four surges inside 1.2s in the h4 flight are **human** (`source="human"`),
pressed during a takeover. The rule's own cooldown was never violated —
`source` on the recorded Action is what makes this answerable at all.

Charges were never the limit: minimum seen was 4.125 of 6, and `no charges`
never appears in the replayed reasons. Telemetry decoded on 100% of ticks in
both flights.

---

## Current generation on wild

| policy | episode | tko% | loss | race_s | notes |
|---|---|---|---|---|---|
| **`g3_pass_split`** | `g3_pass_split_wild` | **5.5** | **0** | **87.0** | baseline, α=0.10, **n=1** |
| `g3_nopass_split` | `g3_nopass_split_wild` | 14.9 | 1 | 97.9 | α=0.00 — the alpha result |
| `g3_a005_split` | — | — | — | — | never flown, α=0.05 τ=0.10 |
| `g3_pass_split_h4` | — | — | — | — | never flown, horizon 4 |

That is the whole comparison set. **`g3_pass_split` is the baseline and every
test starts from it.**

One number from before this generation, cited because it qualifies the claim
above rather than because it is under investigation: the v1 baseline flew wild
twice at 4.7% and 6.2%, **mean exactly 5.5%** — the same as `g3_pass_split`'s
single flight, with 2 losses against its 0. So what g3 actually supports is
*"reached v1's level on wild, with better losses and pace"*, on one flight.
Flight 1 is what turns that into a claim worth making.

Older-generation wild numbers (gen2, ev4, retired) are in `docs/devlog.md`.
They are history, not the comparison set — see the scope rule in CLAUDE.md.

## The standing hypothesis this tests

Four independent flight reports now say the policy **can see speed and cannot
act on it** — most recently `g3_pass`'s *"not enough glide speed caused
understeer"*. The vector carries `@glide_rate`, `@glide_decel` and `@boost`;
the policy still does not press anything, because **no policy in this project
has ever emitted an ability** — until 2026-08-27 the actuator could not send a
keystroke at all.

Flight 2 is the first test of whether an external rule closes that gap.
It is deliberately *not* a learned solution: the rule is proprioceptive,
reads no detections, and is described in `docs/SPEED_RULE_CHEATSHEET.md`.

## Settings

| | |
|---|---|
| execution | **chunked** (the rule is only wired into the chunked runner) |
| ensemble decay | **0.3**, fixed |
| plan tick | 0.0199 |
| speed rule | off for flights 1 and 3, **on** for flight 2 |
| record | press **gen** before Start — a blank record dir does not record |

Verify after every flight: `policy_weights` in the manifest, and
**`speed_rule: true|false`** — without it, a rule-on and a rule-off flight are
indistinguishable after the fact.
