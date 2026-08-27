# Combo flights — wild_preserve, 2026-08-25 11:32

Two flights intended to test the combined `facing + vec_embed` models against
the standalone knobs. One of them did not fly the model its name claims.

## Run integrity: `facing_vec512` was never flown

`eval_r40_facing_vec512_wild_preserve/manifest.json` records

    policy_weights : data/models/hybrid/policies/policy_r40_vec512.pt
    use_facing_rate: False

so the loaded model was plain `vec512` (21-d features, no yaw rate), not
`policy_r40_facing_vec512.pt` (23-d). The episode is a **second flight of
vec512** under a combo's name. `policy_r40_facing_vec512` remains untested.

The vec256 run is genuine: `policy_r40_facing_vec256.pt`, `use_facing_rate:
True`.

| run | model loaded | race_s | tko% | yawrev/s | \|yaw\| | commit | slow% | medspd | abilities |
|---|---|---|---|---|---|---|---|---|---|
| `eval_r40_facing` | facing | 68.1 | 3.4 | 1.73 | 39.95 | 23.1 | 12.2 | 53.2 | `1`×2 |
| `evalrr40_facing_vec256` | **facing_vec256** | 43.7* | 5.2 | 2.06 | 64.23 | 31.1 | 5.8 | 63.9 | `1`×1 `3`×1 |
| `eval_r40_facing_vec512` | **vec512 (mislabelled)** | 99.7 | 11.2 | 3.77 | 46.09 | 12.2 | 16.6 | 52.9 | `1`×5 `3`×3 `space`×3 |
| `eval_r40_vec512` | vec512 | 86.8 | 14.6 | 3.62 | 43.43 | 12.0 | 11.9 | 56.3 | `1`×2 `3`×1 |

\* did not finish, so race time is not comparable.

## The accident bought a reproducibility check

vec512 has now been flown twice, independently, four minutes apart:

    metric        flight 1   flight 2   spread
    commit          12.0       12.2      +2%
    yawrev/s        3.62       3.77      +4%
    |yaw|          43.43      46.09      +6%
    race_s          86.8       99.7     +15%
    takeover%       14.6       11.2     -23%

**This calibrates which metrics survive n=1.** `commit` and `yawrev/s` repeat
to within a few percent; race time and takeover share move by 15-23% on the
same model and the same course. The new command-stream metrics are therefore
the ones to rank on, and the softer ones should only be quoted as
corroboration — which is fortunate, because they were the ones doing the most
rhetorical work in the previous write-up.

## `commit` has an optimum, and the combo overshoots it

    vec512 (x2)     12.0, 12.2   oscillates - "not stable, fixation worse"
    a03             12.4         oscillates - "spins off even on clear rings"
    facing          23.1         BEST - "precise and fast", "very snappy"
    facing_vec256   31.1         overspins - "commits to the full turns too much"

Commitment is not monotone-better. Too low is oscillation; too high is
overshoot. `facing_vec256` sits 35% above the one configuration that flew
well, and its mean |yaw| of **64.23 is 61% above facing's 39.95** — the
overspin, quantified. Its reversal rate (2.06/s) is nearly as low as facing's,
confirming this is not the oscillation failure mode: it is committing cleanly
to turns that are simply too large, and then not arresting them.

Corroborating: it carries the *highest* median speed (63.9) and the *lowest*
slow-glide (5.8%) in the set, and still did not finish. It is fast and
confident in the wrong direction — which is precisely why speed-based terrain
metrics cannot be used alone to rank models.

## "Might the image passthrough leak in this test?" — no

Checked directly. Both combo checkpoints carry `gate_alpha = 0.0`,
`gate_col = 2`: a hard gate, image branch fully zeroed whenever the `current`
detection is fresh.

More decisively, the mechanism rules itself out. The reported symptom is
recovery behaviour **on clearly present checkpoints** — and when a checkpoint
is present, `fresh = 1`, so the image contributes exactly nothing. Whatever is
producing the overspin on visible rings is coming from the **vector branch**,
not from pixels. The intuition points at the right symptom and the wrong
branch.

The likelier mechanism is that both knobs push the same direction on turn
magnitude and compound: `facing_rate` supplies proprioception that increases
commitment (its whole value), while a wider `vec_embed` increases the
detection branch's authority over the command. Offline they added to a better
RMSE; live they add to a turn the controller cannot arrest.

## What is and is not established

Established: `facing_vec256` flies worse than `facing` alone, and worse than
the standalone knobs, by the human's read and by every command-stream metric.

**Not** established: that the combination *as a family* fails.
`policy_r40_facing_vec512` is untested, and the live decomposition is
incomplete — `vec256` has never been flown standalone, so the 256 branch has
no control. Given `facing_vec512` is the milder of the two fusion widths on
amplitude (0.50 vs 0.54), it would be expected to land between facing's 23.1
and vec256's 31.1 on commitment.

That is one flight to close out the family, and it is worth taking because the
prediction is falsifiable and the result decides whether `vec_embed` is
abandoned or merely capped.

## Standing caveats

- One course, memorised (`wild_preserve` is the most-represented in training).
- `facing`'s 23.1 is one flight; the reproducibility check above was on
  vec512, not on facing.
- Gate counts unavailable (PROJECT.md §7 V9) — the two combo reviews left
  every structured field blank, so the human evidence here is free-text only.


---

# `facing_vec512`, flown correctly — 2026-08-25 11:42

`eval2_r40_facing_vec512_wild_preserve`. Manifest verified:
`policy_r40_facing_vec512.pt`, `use_facing_rate: True`.

| run | race_s | tko% | yawrev/s | \|yaw\| | commit | pitrev/s | slow% | medspd | abilities |
|---|---|---|---|---|---|---|---|---|---|
| `facing` | 68.1 | 3.4 | 1.73 | 39.95 | 23.1 | 2.04 | 12.2 | 53.2 | `1`×2 |
| **`facing_vec512`** | 96.9 | 6.5 | 1.99 | 69.91 | **35.1** | 4.04 | 18.3 | 51.3 | `1`×9 `3`×1 |
| `facing_vec256` | 43.7* | 5.2 | 2.06 | 64.23 | 31.1 | 4.15 | 5.8 | 63.9 | `1`×1 `3`×1 |
| `vec512` | 86.8 | 14.6 | 3.62 | 43.43 | 12.0 | 3.55 | 11.9 | 56.3 | `1`×2 `3`×1 |
| `a03` | 75.7 | 9.8 | 3.87 | 47.88 | 12.4 | 3.11 | 16.5 | 55.4 | `1`×5 `3`×1 |

\* did not finish.

## The prediction was wrong, and the way it was wrong is the result

`facing_vec512` was predicted to land between facing (23.1) and vec256 (31.1)
on commitment, being the milder fusion width on amplitude. It came in at
**35.1 — above both.** Amplitude did not predict commitment any better than it
predicted quality.

What did hold: **reversals stayed low (1.99/s, against facing's 1.73)**. So
this is not the oscillation failure mode at all. `facing_vec512` sits at the
far end of a single clean axis - it commits harder than anything flown, and it
does not change its mind.

    oscillating  <-- 12.0  12.2  12.4 ---- 23.1 ---- 31.1  35.1 --> overcommitted
                     vec512  a03          facing        v256  fv512

## The human note decomposes the failure into two separable problems

> "recovery when completely mistaken is best ever, circles around till cp is
> found addressing the pitch correctly ... Has tendency to start recovery on
> present checkpoint - bad ... too many overspins, but fixates on captures"

These are two different faculties, and high commitment helps one while hurting
the other:

1. **Recovery quality** — what the model does once genuinely lost. Best of any
   flight, explicitly. This is commitment paying off: a sustained sweep that
   holds its direction until the checkpoint reappears is exactly what commit
   35.1 buys.
2. **Recovery triggering** — deciding *whether* it is lost. This is the
   failure: entering that sweep while a checkpoint is plainly visible.

The model is good at recovering and bad at knowing when to recover. That is a
**decision problem, not a steering problem**, and it is the first time the two
have come apart cleanly enough to name. Every metric here is a global average
over both regimes, which is why `commit 35.1` reads as "worse" while the human
reads the same flight as "best wide model ever".

Corroborating cost: 18.3% slow-glide (the worst of any run) and **nine**
speed-boost presses, the most in the set — the price of the false recoveries.

## The pitch observation confirms the combo round

The note says recovery addresses "the pitch correctly", and `pitrev/s` is 4.04
here against facing's 2.04. The combo round measured `vec_embed` as the only
knob that ever moved pitch (`amp_pitch` 0.29 -> 0.35). This is that offline
number showing up as visible behaviour, and it is the cleanest offline->live
confirmation of the session.

## On "here i want frame 0.1 to leak inside" — the intuition needs redirecting

The stated trigger is the *hardest detection spot* at the finish checkpoint.
But `gate_alpha` does not act there. The gate is `img * (1 - (1-alpha)*fresh)`:
when detection genuinely fails, `fresh = 0` and **the image branch is already
fully on at any alpha**. Raising alpha to 0.1 changes nothing whatsoever about
the no-detection case.

`gate_alpha` only has an effect on frames where a ring IS detected.

So the intuition is worth acting on only under a specific hypothesis: that the
detector is emitting a **false or badly-placed detection** at that spot rather
than no detection. Then `fresh = 1`, the image is zeroed, and the policy is
steering on a bad box with vision switched off — which would explain both the
finish-checkpoint failure AND "starts recovery on present checkpoint" with one
mechanism.

That hypothesis is testable and it revises the earlier recommendation to skip
`policy_r40_a01`. Offline RMSE cannot see this: false-detection moments are
rare in the holdout, and alpha 0.1 costs 0.081 rmse in aggregate, which is
what "not recommended" was based on. If the mechanism is real, a01 trades
average accuracy for robustness in exactly the moments that end races.

**Before flying a01, the cheaper check:** replay these frames through the
detector and split `commit` by whether a detection was fresh. If the big turns
are happening on fresh-detection frames, the hypothesis is confirmed and the
false-recovery problem is a detector problem. Requires GPU, so it waits until
live testing is finished.
