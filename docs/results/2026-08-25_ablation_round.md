# Input-ablation + size round — 2026-08-25 13:30

Twelve models, four parallel shells grouped by attack point. Baseline is
`facing`. Training set grew with the compacted eval flights: **35,481 train /
846 holdout** (was 27,797 / 553); vakthros kept out of training entirely.

**This is a null result, and the null is the finding.**

## Results on the round's own holdout (846 chunks)

| model | grp | dim | rmse | Δ ctl | yaw | pitch | ampY |
|---|---|---|---|---|---|---|---|
| `policy_fac_scale` | D | 31 | 2.665 | −0.003 | 3.305 | 1.813 | 0.38 |
| **`policy_fac_base`** | A | 23 | **2.668** | — | 3.305 | 1.820 | 0.36 |
| `policy_fac_scale_cur` | D | 31 | 2.674 | +0.006 | 3.314 | 1.821 | 0.37 |
| `policy_fac_geom_only` | B | 23 | 2.678 | +0.010 | 3.323 | 1.817 | 0.37 |
| `policy_fac_tau_only` | D | 31 | 2.678 | +0.010 | 3.324 | 1.814 | 0.37 |
| `policy_fac_no_age` | A | 23 | 2.679 | +0.011 | 3.330 | 1.808 | 0.37 |
| `policy_fac_no_next` | B | 23 | 2.691 | +0.023 | 3.353 | 1.798 | 0.35 |
| `policy_fac_no_curfresh_next` | B | 23 | 2.692 | +0.024 | 3.360 | 1.791 | 0.35 |
| `policy_fac_no_curfresh` | A | 23 | 2.701 | +0.033 | 3.365 | 1.807 | 0.37 |
| `policy_fac_no_next_meta` | B | 23 | 2.703 | +0.035 | 3.368 | 1.807 | 0.37 |
| `policy_fac_no_uvrate` | C | 23 | 2.703 | +0.035 | 3.357 | 1.829 | 0.36 |
| `policy_fac_no_conf` | C | 23 | 2.704 | +0.036 | 3.353 | 1.840 | 0.38 |

`repeat_prev` = 2.523 — below every policy, as always.

**Total spread: 0.039 rmse (1.5%).** The knob round spread 0.169 on 553
chunks. Deleting the entire eight-column `next` block — 22% of the vector
branch's measured decision weight — costs 0.023.

## The same twelve on the OLD holdout (553 chunks)

Run to test whether the new holdout had simply stopped discriminating.

| model | rmse | ampY | | model | rmse | ampY |
|---|---|---|---|---|---|---|
| `policy_fac_tau_only` | 1.662 | 0.55 | | `policy_fac_geom_only` | 1.681 | 0.58 |
| `policy_fac_no_next` | 1.665 | 0.54 | | `policy_fac_no_conf` | 1.682 | 0.57 |
| `policy_fac_base` | 1.666 | 0.54 | | `policy_fac_no_curfresh_next` | 1.683 | 0.54 |
| `policy_fac_scale` | 1.667 | 0.58 | | `policy_fac_no_next_meta` | 1.689 | 0.57 |
| `policy_fac_scale_cur` | 1.671 | 0.56 | | `policy_fac_no_curfresh` | 1.698 | 0.59 |
| `policy_fac_no_age` | 1.679 | 0.55 | | `policy_fac_no_uvrate` | 1.704 | 0.56 |
| | | | | **`policy_r40_facing`** | **1.618** | **0.45** |

**Spread 0.042 — the same compression.** It is not the holdout. The inputs
genuinely do not matter at this margin, and the two holdouts broadly agree on
ordering (base/scale/tau/scale_cur at the top, no_curfresh/no_uvrate/
no_next_meta/no_conf at the bottom).

The established noise floor at 553 chunks is ~0.03. The entire round fits
inside twice that. **Nothing here is individually resolvable.**

## The level change was the holdout, not the models

| | old holdout (553) | new holdout (846) |
|---|---|---|
| `policy_r40_facing` | **1.618** | 2.727 |
| `policy_fac_base` | 1.666 | **2.668** |
| `repeat_prev` | 1.527 | 2.523 |

The same model scores +68% worse on the new holdout, and `repeat_prev` moves
+65%. The new holdout added two compacted vakthros takeover flights — almost
pure human corrective input during hard recovery, the hardest possible
prediction target. Each model wins on its own distribution.

## Two things that did NOT go the way they were predicted

**1. Every removal hurt; none helped.** Both user theories included:
`no_curfresh` +0.033, `no_next_meta` +0.035. No input is poisoning the model.
The ranking is close to monotone in *how many columns were removed*, which is
the signature of a redundant input set rather than of any specific harmful
column.

**2. The size block did nothing.** `scale` −0.003, `scale_cur` +0.006,
`tau_only` +0.010 on the new holdout; `tau_only` is nominally best on the old
one at 1.662. All inside noise. Tau is invariant to visibility bias as
designed — there is a test proving it to 1e-5 — and the policy still does not
want it. The hypothesis was sound and the measurement declined it.

## The warning sign: amplitude rose across the board

`policy_r40_facing` sits at **ampY 0.45** on the old holdout. Every model
trained with the added eval data sits at **0.54–0.59** on that same holdout,
while scoring slightly WORSE on rmse (1.662–1.704 vs 1.618).

Amplitude has been an anti-predictor of live quality twice this session
(wild_preserve flights; combo flights). The takeover data teaches large
corrective movements, so training on more of it raising amplitude is exactly
what should be expected — and the live meaning of high amplitude has
consistently been oscillation and overcommitment.

**So the round's models may fly worse than `policy_r40_facing` despite similar
offline numbers.** That is a live question, not an offline one.

## What this round actually establishes

The vector branch is the whole decision on 85.3% of ticks
(`docs/VECTOR_BRANCH.md`), yet removing a third of it costs ~1%. Both facts
can only be true together if **a small number of columns carry nearly all the
usable signal and the rest are redundant refinement** — most likely `cur.u`
and `cur.v`, the two highest-weighted columns by a wide margin.

### The decisive experiment this implies

Drop everything except `cur.u`, `cur.v` (and the gate flag):

    --drop-cols cur.age cur.conf cur.du cur.dv cur.rate_p "nxt.*" \
                glide_spd is_gliding is_flying is_falling telem_ok \
                facing_rate facing_present

If that also lands near 1.70, then the policy is "steer at the current ring's
screen position" and every input beyond two numbers is decoration — which
would redirect effort away from feature engineering entirely, toward the
architecture, the horizon, or the detector. One run, ~13 minutes.

Note it would also re-test `facing_rate`, which the weight analysis found to
be the single highest-weighted column. That claim and this round's null result
are in tension, and this experiment resolves it.

## Round mechanics

Four shells in parallel on one 3070: `OMP/MKL/OPENBLAS_NUM_THREADS=3`,
`--num-workers 2`, staggered starts 0/45/90/135 s, shared mmapped frame cache
(built for the ten new episodes first: 60 GB → 1.1 GB). Peak 3,584 MiB of
8,192, GPU pinned at 100%. Epoch times 17 s solo to 49 s under four-way
contention. All twelve exited 0.

## Regression found and fixed during the round

`vec_keep` was registered as a **persistent** buffer, so it joined
`state_dict` and every hybrid checkpoint saved before this feature failed to
load with `Missing key(s): vec_keep` — including `policy_r40_facing` and
`policy_hybrid_r40`, the two models live control loads. Caught only because
the 2×2 diagnostic returned empty cells.

Fixed by making the buffer non-persistent (it is derived from `vec_drop`,
which already round-trips through the checkpoint dict) and by having
`load_policy` strip a stray `vec_keep` so the twelve checkpoints saved during
the broken window also load. Regression test added; same failure mode as the
earlier `norm_mean`/`norm_std` incident.
