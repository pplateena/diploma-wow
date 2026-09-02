# Showcase evals — vakthros

Footage for DEMO 2. Optimised for how it looks.

---

## Flights

| policy | record name | what to look for |
|---|---|---|
| `g3_pass_split` | `eval_show_g3pass_vak` | Most decisive model on record — commit 41.8, takeover 5.9% on wild |
| `g5_optonly` | `eval_show_g5opt_vak` | Smoothest — 0.64 yaw-rev/s, zero losses, highest median speed |
| `g5_pass` | `eval_show_g5pass_vak` | Current-gen baseline, lowest gen5 takeover |
| `g3_a005_split` | `eval_show_g3a005_vak` | τ=0.10, reviewed as "more reactive to appearing ring" |
| `g5_bigdata` | `eval_show_g5big_vak` | **Never flown.** 45,149 chunks — 4× any other gen5 model, all adequate data. Best offline of the whole round. |
| `g5_gen3clean` | `eval_show_g5g3c_vak` | **Never flown.** 30,583 chunks, old cleans + takeover, no gen5 recordings. |

## What reads on camera

`commit` = decisive. `yawrev/s` (low) = smooth. Takeover = your hands appearing.
The best-looking flight is not the one with the best takeover number.

| policy | tko% | yawrev/s | commit | loss | prior flights |
|---|---|---|---|---|---|
| `g3_pass_split` | 5.9 | 0.72 | **41.8** | 1/0 | 3× wild |
| `g5_optonly` | 17.9 | **0.64** | 33.2 | **0/0** | 1× wild |
| `g5_pass` | 10.5 | 0.85 | 22.2 | 2/0 | 1× wild |
| `g5_bigdata` | — | — | — | — | **none** |
| `g5_gen3clean` | — | — | — | — | **none** |

The two unflown models, offline only (holdouts differ — `g5_gen3clean` is
scored on `clean`, the rest on `clean-optimal`, so its column is not
comparable):

| policy | train chunks | rmse | amp_yaw |
|---|---|---|---|
| `g5_bigdata` | **45,149** | **0.7270** | **0.4783** |
| `g5_pass` | 11,023 | 0.7303 | 0.4396 |
| `g5_optonly` | 5,627 | 0.7497 | 0.4374 |
| `g5_gen3clean` | 30,583 | 0.8094* | 0.5778* |

`g5_bigdata` is the only model this round to improve rmse **and** amp_yaw on
the identical holdout. Offline has ranked backwards six times, so that predicts
nothing — but it is the largest offline separation the round produced.

## Expected on vakthros

Gen2 models took 12–15.5% takeover there. Predict **10–20%** for g3.

Four clusters absorb 125 of 152 intervention onsets on this course:
`(-1992,-2712)` · `(-1981,-3203)` · `(-3108,-3516)` · `(-2762,-2650)`.
Same four for 7 of 8 models across four architectures.

## Actual results

Flown 2026-08-27, 22:19–22:50. **Three of the six planned flights never
happened** — `g5_optonly`, `g5_pass` and `g3_a005_split` have no vakthros
episode. `g5_bigdata` was flown six times instead. None of the nine episodes is
compacted, so every column below is sound.

| episode | policy | race_s | tko% | yawrev/s | commit | loss P/H | note |
|---|---|---|---|---|---|---|---|
| `eval_show_g3pass_vak` | `g3_pass_split` | 121.5 | 15.6 | 0.79 | 23.3 | 3/2 | *(review blank)* |
| `eval_show_g5g3c_vak` | `g5_gen3clean` | 119.6 | 5.8 | 0.95 | 29.6 | 2/1 | *(no review)* |
| `eval_show_g5g3c_vak2` | `g5_gen3clean` | 131.8 | 10.0 | 0.90 | 25.3 | 0/0 | "candidate" |
| `eval_show_g5big_vak` | `g5_bigdata` | 106.2 | 9.6 | 0.72 | 28.1 | 8/0 | *(no review)* |
| `eval_show_g5big_vak2` | `g5_bigdata` | 141.6 | 8.9 | 0.69 | 35.3 | 12/1 | "candidate 2" |
| `eval_show_g5big_vak3` | `g5_bigdata` | 60.5 | 11.9 | 1.06 | 21.5 | 2/0 | "dnf" |
| `eval_show_g5big_vak4` | `g5_bigdata` | 79.6 | 6.5 | 0.95 | 32.2 | 8/0 | "actually best self recovering model ever" |
| `eval_show_g5big_vak5` | `g5_bigdata` | 25.6 | **3.4** | 1.56 | 25.1 | 1/0 | "dnf all times but super good recoveries on start" |
| `eval_show_g5big_vak6` | `g5_bigdata` | 78.1 | 9.3 | 0.93 | 21.0 | 5/0 | "insanely good in recoveries … very ankward unseen previously trajectories, dnf" |

**The 10–20% prediction for g3 held** — 15.6%, at the top of the band and
higher than all four gen2 vakthros flights it was derived from.

`g5_bigdata` over 6 flights: takeover mean **8.27%**, **36 policy losses**
(mean 6.0/flight). `g5_gen3clean` over 2: takeover mean **7.90%**, 2 policy
losses. `eval_show_g5big_vak5`'s 3.4% is the **lowest takeover ever recorded on
vakthros**, on a DNF.

**Footage picks:** `eval_show_g5g3c_vak2` and `eval_show_g5big_vak2`.

Whether these onsets fall in the four clusters above is **not measured** —
`scripts/takeover_map.py` has not been run on them.

Full analysis: `docs/devlog.md`, "the showcase flights: recovery is real, and
it does not finish a course".

### Tenth flight, wild, 22:55

`eval_show_g5big_wild` — `g5_bigdata`, 92.2 s, **4.6%** takeover, 0.54
yawrev/s, **commit 56.2** (highest of any g3/g4/g5 flight on record), 1/0.
Review: *"bad, hesitant to recover, not good on performance and fixation,
dnf"*.

---

## Settings

chunked · ensemble decay 0.3 · plan tick 0.0199 · speed rule on · press **gen** before Start

## Retake

```bash
rm -rf data/episodes/<name>
```

Re-record under the same name. Nothing else to clean.
