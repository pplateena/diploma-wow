# gen5 — first flights

Three policies trained on the rebuilt, uncontaminated dataset. Format:
`docs/FLIGHT_CARD_FORMAT.md`. Written 2026-08-27 03:45, before flying.

---

## Flights

| policy | record name | what to look for |
|---|---|---|
| `g5_pass` | `g5f_pass_wild` | τ=0.30. The config that flew best on the old data. Does a clean-data model beat the 105.3s / 5.8% baseline at all? |
| `g5_a010t10` | `g5f_t10_wild` | τ=0.10. Offline says this is the best of the three. Offline said that last time too, and it flew worst. |
| `g5_pass` | `g5f_pass_wild2` | Second flight. 1.7× session variance; one flight settles nothing. |
| `g5_a005` | `g5f_a005_wild` | Only if time allows. α=0.05 at the same τ. |

Fly **1 and 2 first** — they are the two ends of the τ axis and the whole
question. Speed rule **on** for all (it is part of the system now).

## Expected results

- **`g5_pass` beats `g5_a010t10` live, contradicting the offline ranking.**
  This is the explicit bet. `amp_yaw` orders them `a010t10 (0.4474) > a005
  (0.4450) > pass (0.4396)` — the *identical* ordering measured on the
  contaminated set, where `a010t10` had the best offline amp and the worst
  flight (121.6s / 8.5% against 105.3s / 5.8%). Clean data reproduced the
  ordering without redeeming it.
- **Both land 95–125s, takeover 5–12%.** Wide on purpose: these models saw
  **11,023 chunks against g3's 51,880**, so a data-starvation regression is as
  likely as a cleanliness gain. **Worse than 125s or above 12% probably means
  9 runs is not enough data**, not that the gate choice is wrong.
- **Recoveries improve, pace does not.** The new data's whole content is 3
  deliberate-failure runs with 2,860 marked recovery ticks. If anything moved,
  it should be behaviour after a miss — watch that specifically, and write it
  down even if the clock disagrees.
- **The last sharp turn still fails.** `own%` ≈ 0 has survived every model this
  project has trained; a cleaner dataset is not a route solution.
- **Detection is better, so blackouts should be shorter.** Current-ring
  detection on this footage is 71.4% against 66.1% on the old demos.

The prediction I am least sure of is the takeover band — no gen5 model has
flown, and 11k chunks is uncharted for this architecture.

## Correction to the premises above (2026-08-27 03:52, still before flying)

Two numbers in the predictions are wrong. They are **not** edited in place —
the rule is that predictions stay as written — but they were wrong when
written and the corrections change what to expect.

**1. Detection is 67.2% current / 27.8% next over all nine, not 71.4% / 30.7%.**
The higher figure was wild+river only (15,391 of 25,583 frames). Per course:

| course | frames | current | next |
|---|---|---|---|
| wild | 6,625 | 70.6% | 34.0% |
| river | 8,766 | 72.1% | 28.2% |
| **vakthros** | **10,192** | **60.8%** | **23.3%** |

Against the old clean-demo baseline of 66.1%, the honest reading is **67.2% ≈
parity, not an improvement**.

**Second correction, 2026-08-27 (post-flight): even parity was too generous.**
The 66.1% figure was measured over ALL human runs (`run1`–`run31`). The data
actually *retained* after the audit is the `clean` section, `run21`–`run31`,
which re-derives from disk to **68.4% current**. Against the baseline that
matters — the data still in the training set — gen5 is **1.2pp WORSE**, not
better and not at parity. Every earlier claim in this file that the fresh
recordings "read better than the data the detector was tuned on" is
unsupported. And **vakthros is BELOW the baseline** — with
`g5_vak_opt2` at 50.4% — while supplying 40% of the frames and 4,387 of the
11,023 training chunks. So "blackouts should be shorter" is unsupported, and
on vakthros the opposite is more likely.

**2. Marked recovery is 5,020 ticks, not 2,860.** `g5_river_bad1` was omitted
entirely from my count: it carries **2,150 TAKEOVER ticks in 20 holds, longest
7.6 s** — the largest of the three bad runs. So the recovery-behaviour
prediction has nearly twice the supporting data I claimed.

Neither correction changes the central bet (`g5_pass` beats `g5_a010t10`,
contradicting the offline ranking). Both change the perception premise: this
dataset is **cleaner in provenance, not sharper to the detector**, and vakthros
is the weak course.

## Actual results

Five flights, 03:47–04:04. Full analysis in `docs/devlog.md`, entry
"the gen5 flights: the deliberate-failure runs cost commitment, and removing
them cost recovery".

| flight | policy | race_s | tko% | commit | loss P/H |
|---|---|---|---|---|---|
| `g5f_pass_wild` | `g5_pass` | 133.6 | 10.5 | 22.2 | 2/0 |
| `g5f_t10_wild` | `g5_a010t10` | 19.8 | 29.3 | — | 1/0 |
| `g5f_t10_wild2` | `g5_a010t10` | 95.7 | 12.7 | 16.7 | 0/1 |
| `g5f_a005_wild` | `g5_a005` | 91.7 | 34.2 | 16.9 | 0/3 |
| `g5_optonly_wild` | `g5_optonly` | 64.7 | 17.9 | **33.2** | 0/0 |

`g5f_t10_wild` is a DNF (*"need rerun, failed badly"*) and was reflown as
`g5f_t10_wild2`. `g5f_pass_wild2` was not flown; the slot went to
`g5_optonly`, an unplanned control trained mid-round on `clean-optimal` only.

**The bet held.** `g5_pass` beat `g5_a010t10` live — 10.5% vs 12.7% takeover,
commit 22.2 vs 16.7 — against an offline ranking that put `a010t10` first.
`g5_a005`, mid-ranked offline, flew worst of the round.

**Both flights landed in the escape clause**, as written: 133.6 s is over
125 s, 12.7% is over 12%. Data volume is confounded on every gen5 row.

**Recoveries did not improve; commitment collapsed.** Review: *"gen3 was times
better in general performace. gen5 has great tendancies behaviurs and lacks
execution and commitment of them."* Mean commit 18.6 against gen3's 34.8, a
46% drop, traced to the 6,128 `VISIBLE` ticks in the `clean-bad` runs — the
operator flying deliberately wrong with the ring on screen, 24% of the dataset.

**The control settled it and exposed the other half.** `g5_optonly`, identical
but for `--sections clean-optimal` (5,627 chunks), recovered commit to 33.2
with the round's lowest `yawrev/s`, lowest `slow%`, highest `medspd` and zero
losses — while takeover rose to 17.9%: *"pretty sure recovery can't happen
here"*. It also scores **worse than `g5_pass` offline on both rmse and
`amp_yaw`**, making this the sixth time the offline metric ranked backwards.

Next: keep the 5,010 `TAKEOVER` ticks, drop the 6,128 `VISIBLE` ones, retrain.

---

## The three

All identical but for the gate: 18-column split-glide vector, horizon 8,
history 1, `density_lb050_p098_pk050_cur020_nex040`, 8 epochs, 11,023 train /
1,430 holdout chunks, same segment holdout.

| model | α | τ | rmse | amp_yaw | cmp_yaw |
|---|---|---|---|---|---|
| `g5_pass` | 0.10 | 0.30 | 0.7303 | 0.4396 | 6.245 |
| `g5_a005` | 0.05 | 0.10 | 0.7322 | 0.4450 | 6.283 |
| `g5_a010t10` | 0.10 | 0.10 | 0.7319 | **0.4474** | 6.272 |
| repeat_prev | | | 0.6741 | 0.9771 | 5.763 |

**rmse cannot separate them — 0.3% apart.** Do not use it to rank. `amp_yaw`
can, and has been wrong before; that is what these flights test.

`amp_yaw` ~0.44 here vs ~0.33 on the old generation is **not** a like-for-like
improvement — different holdout (segment vs episode) over different data.

## Settings

| | |
|---|---|
| execution | **chunked** — the speed rule is only wired there |
| ensemble decay | **0.3**, fixed |
| plan tick | 0.0199 |
| speed rule | **on** |
| record | press **gen** before Start |

Verify `policy_weights` and `speed_config` in the manifest after each flight.

## Read the numbers against the notes

Two rounds ago the two best-looking rows in the table were both DNFs, and the
lowest takeover ever recorded (1.8%) was a flight the operator chose not to
rescue. **`race_s` measures the recording; takeover% measures the operator.**
Write the second paragraph of the review even when a flight goes fine — that is
where the signal has been every time.

## What is new under these flights

Everything below the policy changed tonight:

- **Dataset**: 9 fresh runs, 25,583 frames, 3 courses, speed rule active
  throughout, recovery frames marked by held LMB (2,860 `TAKEOVER` ticks).
  Zero contaminated sections — the previous set was 40.5% data the rules
  excluded, with `run5` (30.4 presses/race) sitting in the holdout.
- **Holdout**: contiguous segment per optimal run, 9-tick purge, all three
  courses scored. The old holdout measured one course.
- **Guard**: no episode reaches training or holdout without a section check,
  through any door.

So a bad result here is not necessarily the gate. It could be the data volume,
and that is worth separating before concluding anything about τ.
