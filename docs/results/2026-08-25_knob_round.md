# Knob round — 2026-08-25 02:05

All six runs share `policy_hybrid_r40`'s exact recipe (gated hybrid, frozen
trunk, per-class, coherence `area`, stickiness 0.25, smooth_l1, 20 epochs,
takeover weight 4, wild_preserve capped at 20%). **One variable each.**

Holdout: `dag_vakthros` + `dag_river_rapids`, 553 chunks, two courses that
appear nowhere in training. The first holdout in this project containing
genuine ring-loss (up to 2.0s) rather than detector flicker.

| model | knob | dim | rmse | amp_yaw | amp_pitch |
|---|---|---|---|---|---|
| `policy_r40_ctl2` | control | 21 | 1.665 | 0.44 | 0.29 |
| **`policy_r40_facing`** | **+ measured yaw rate** | **23** | **1.618** | 0.45 | 0.29 |
| `policy_r40_vec512` | vec_embed 512 | 21 | 1.637 | 0.49 | 0.35 |
| `policy_r40_vec256` | vec_embed 256 | 21 | 1.662 | 0.49 | 0.34 |
| `policy_r40_a03` | image passthrough 0.3 | 21 | 1.752 | 0.52 | 0.38 |
| `policy_r40_a07` | image passthrough 0.7 | 21 | 1.834 | 0.57 | 0.31 |

## Reading

**`facing_rate` is the best result: rmse 1.665 -> 1.618 (-2.8%)** at equal
amplitude. It is also the only knob that added *information* rather than
re-weighting what was already there — the policy was open-loop on its own
actions and now sees whether the character actually turned.

**`vec_embed` helps, monotonically**: 64 -> 256 -> 512 gives 1.665 / 1.662 /
1.637, and lifts amplitude 0.44 -> 0.49. Giving detections comparable width to
the 512 image dimensions does something, though less than facing.

**Weakening the gate HURTS**: alpha 0.0 / 0.3 / 0.7 gives 1.665 / 1.752 /
1.834. (Extended 2026-08-25 with alpha 0.1 / 0.2 at 1.746 / 1.747, which shows
this is a STEP at any nonzero alpha rather than a gradient - see below.) Letting the image speak while a ring is visible makes
it *worse*, which is direct evidence for the hard gate and consistent with the
course-memorisation finding — the pixel branch pulls steering away from the
ring it can see. Note amplitude RISES as rmse worsens (0.44 -> 0.57), the same
decoupling seen all session.

## The gain is yaw-only (user's observation, confirmed)

    model              rmse    rmse_yaw   rmse_pitch
    policy_r40_ctl2    1.665     1.849       1.458
    policy_r40_facing  1.618     1.761       1.462
    change            -2.8%     -4.8%       +0.3%  (noise)

`facing` is horizontal heading, so `facing_rate` closes the loop on yaw and
leaves pitch fully open. Its value is decomposition: `uv_rate` conflates yaw,
pitch and translation, and measured yaw supplies one term, making the remainder
attributable. That is how a wall-slide becomes observable.

**There is no pitch counterpart available.** The addon wire format
(`fields.lua`) carries `x`/`y` as ground-plane yards - no altitude, no pitch.
Exposing altitude would make `d(alt)/dt` the direct analogue, and is one field
in `fields.lua` plus a regenerated `fields.py`.

## Caveats

- **553 holdout chunks.** Differences under ~0.03 rmse are not resolvable;
  treat vec256-vs-ctl2 (0.003) as a tie.
- **RMSE has ranked models backwards against live flying before** — `r60` won
  every offline metric and flew worst. None of this is settled until flown.
- The `facing_rate` and `vec_embed` gains are untested **together**.

## Next

1. Fly `policy_r40_facing` against `policy_hybrid_r40` on both holdout courses.
2. Combine `--facing-rate --vec-embed 512` if the flight confirms.
3. Fix the pre-existing `uv_rate` saturation (next.du/dv pinned on ~20% of
   frames — ring switches read as velocity). Untouched so far.


---

## Low-alpha follow-up — 2026-08-25 11:24

Flown-review feedback on `policy_r40_a03` asked for 0.1 and 0.2 ("0.7 is no
go"). Same recipe, same holdout:

| alpha | rmse | yaw | pitch | amp_yaw |
|---|---|---|---|---|
| 0.0 (hard gate) | **1.665** | 1.849 | 1.458 | 0.44 |
| 0.1 | 1.746 | 2.006 | 1.440 | 0.51 |
| 0.2 | 1.747 | 2.020 | 1.423 | 0.53 |
| 0.3 | 1.752 | — | — | 0.52 |
| 0.7 | 1.834 | — | — | 0.57 |

**The penalty is a step, not a slope.** Going from a hard gate to 10%
passthrough costs 0.081 rmse; going from 10% all the way to 30% costs a
further 0.006. Alpha 0.1 already incurs 93% of alpha 0.3's damage.

That is a stronger statement than the "monotonic" reading from the knob round,
and it answers the standing question of why the image is zeroed rather than
attenuated when a ring is fresh. It is not that zero happens to be the best
point on a smooth trade-off. **Any admixture of the pixel branch while a ring
is visible is nearly as harmful as a lot of it** — consistent with the
course-memorisation finding, where the image branch has learned route
appearance and pulls steering away from the ring actually on screen. A small
weight on a systematically wrong signal is still a wrong signal.

Note also that `amp_yaw` climbs 0.44 -> 0.51 -> 0.53 as rmse worsens. After
the wild_preserve flights showed amplitude ranking backwards against live
quality, that rise should be read as a warning rather than a feature: these
would be predicted to fly like `a03` did ("very unstable, sometimes starts to
spin off even on clear rings"). **Not recommended for flight time** — the
question they were trained to answer has been answered.
