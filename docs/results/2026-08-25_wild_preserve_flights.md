# Live flights — wild_preserve, 2026-08-25 11:09

Three knob-round models flown back to back on `wild_preserve_stalom`, chunked +
ensemble, decay 1.0, latency-compensate off. Human review in each episode's
`review.txt`; objective metrics from `scripts/score_eval.py`.

| model | rmse (offline) | amp_yaw | race_s | tko% | yawrev/s | \|yaw\| | commit | slow% | abilities |
|---|---|---|---|---|---|---|---|---|---|
| **`policy_r40_facing`** | **1.618** | 0.45 | **68.1** | **3.4** | **1.73** | 39.95 | **23.1** | 12.2 | `1`×2 |
| `policy_r40_vec512` | 1.637 | 0.49 | 86.8 | 14.6 | 3.62 | 43.43 | 12.0 | 11.9 | `1`×2 `3`×1 |
| `policy_r40_a03` | 1.752 | 0.52 | 75.7 | 9.8 | 3.87 | 47.88 | 12.4 | **16.5** | `1`×5 `3`×1 |

Human verdicts, condensed:

- **facing** — "best yet, precise and fast", "probably best yet, very snappy",
  opposite steering *none*, "closest to the unattended ever", "very-very good".
- **vec512** — "not stable, fixation worse, snappiness worse", "oscillates
  between them", opposite steering *occasional*. Redeeming note: "often
  recovers by 180+ degree turn in same direction, recovers more than half of
  times", good direction on hard recoveries.
- **a03** — "very unstable, sometimes starts to spin off even on clear rings",
  opposite steering *frequent*, "very indecisive" on two rings. Verdict:
  "0.7 is no go", test 0.1 and 0.2.

## RMSE ranked correctly. Amplitude ranked exactly backwards.

    offline rmse    facing 1.618  <  vec512 1.637  <  a03 1.752
    live quality    facing        >  vec512        >  a03            SAME ORDER
    offline amp     facing 0.45   <  vec512 0.49   <  a03 0.52       REVERSED
    live |yaw|      facing 39.95  <  vec512 43.43  <  a03 47.88      REVERSED

This is a direct hit on the working assumption of the last two sessions. After
`r60` won every offline metric and flew worst, amplitude was promoted as the
metric that "tracked live verdicts better" than RMSE. On this batch it is the
metric that fails, and RMSE is the one that holds — including reproducing the
ordering *live*, where mean |yaw| lands in the same order as the offline
amplitude ratio and equally opposite to quality.

The reason is now measurable: **amplitude cannot distinguish commitment from
oscillation.** Both raise the magnitude of the command stream. Only one of them
keeps its sign.

## The metric that does work: reversals, and commitment

`yawrev/s` counts sign changes of the commanded yaw rate outside a 2 deg/s
deadband. It reproduces the human's `opposite_steering` field verbatim:

    facing   1.73 rev/s   opposite_steering: none
    vec512   3.62 rev/s   opposite_steering: occasional  ("oscillates between them")
    a03      3.87 rev/s   opposite_steering: frequent

`commit` = mean |yaw| / reversal rate, degrees of commanded rate spent per
change of mind. **facing commits nearly twice as far as either other model**
(23.1 vs 12.0 / 12.4) — which is exactly what "precise and fast" *and* "very
snappy" mean simultaneously, and what amplitude alone could never express.

Note that vec512 and a03 have nearly identical commitment. They fail
differently: a03 fails by swinging harder (highest |yaw|, highest slow-glide at
16.5%), vec512 by taking longer to settle (slowest race by 27%, highest
takeover).

## Corroborating signals

- **Race time**: facing 68.1 s vs vec512 86.8 s (+27%) and a03 75.7 s (+11%).
- **Takeover**: 3.4% vs 14.6% and 9.8% — facing needed roughly a quarter of
  the human intervention of vec512.
- **Abilities as a rescue signal, working as designed**: a03 took 5 presses of
  `1` against facing's 2. The speed boost is what the human reaches for when
  the policy has bled speed, and it tracks the slow-glide column (16.5% vs
  12.2%).
- **Flight losses: zero everywhere.** wild_preserve does not punish altitude
  loss the way vakthros does, so this metric carries no signal on this course
  and the discrimination has to come from time, takeover and reversals.

## What this does to the combo round

`policy_r40_facing_vec512` and `policy_r40_facing_vec256` are trained and
unflown, and this batch changes the prediction for them.

The combo round established that facing and vec_embed are **additive in
offline RMSE**. This batch shows vec512, on its own, flying *worse* than the
human's memory of the control despite a better offline RMSE than the control.
So offline additivity does not license the inference that the combination flies
better — vec_embed's live contribution is instability, and adding it to the one
model with high commitment may well dilute exactly the property that makes
facing good.

It also invalidates the recommendation made earlier today that
`facing_vec256` is the "snappier, therefore promising" candidate on the
strength of amp_yaw 0.54. That is the highest amplitude in the entire set, and
amplitude just ranked backwards. **`facing_vec256` should now be expected to
oscillate**, and its flight is a test of that prediction rather than a
promising bet.

## Caveats

- **n = 1 per model, one course, one session.** Race time in particular is
  sensitive to route choice and to when the human intervened.
- **No same-course baseline exists.** There is no `policy_hybrid_r40` or
  `policy_r40_ctl2` flight on wild_preserve; "worse than ctl" in the reviews is
  against memory. A control flight here is cheap and would anchor the table.
- **wild_preserve is the memorised course** — most-represented in training and
  still 20% of the takeover pool after capping. Absolute numbers are best-case;
  the vakthros / river_rapids flights remain the generalisation evidence.
- `takeover%` is partly a human judgement about when to rescue, not a pure
  property of the policy. It agrees with everything else here, which is why it
  is quoted.

## What cannot be scored here

`gates_cleared` / `gates_missed` are blank in all three reviews and stay that
way: checkpoint progress is not exposed by any addon API (PROJECT.md §7 V9),
so the human's count is the only record. Detection behaviour is likewise not
recoverable from a live episode — the live loop feeds detections straight into
the policy's feature builder and never builds a `Perception` — so the
`no_detection` field rests on the human's read unless the frames are replayed
through a detector offline.

Neither is a gap to be closed. Both are why `review.txt` exists.
