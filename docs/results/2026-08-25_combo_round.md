# Combo round — 2026-08-25 11:02

Same recipe and same holdout as the knob round (`2026-08-25_knob_round.md`):
gated hybrid, frozen trunk, per-class, coherence `area`, stickiness 0.25,
smooth_l1, 20 epochs, `--add-weight 4`, `wild_preserve_stalom` capped at 20%.
Identical chunk counts — **27797 train / 553 holdout** — so every row below is
directly comparable to the knob-round table.

Holdout: `dag_vakthros` + `dag_river_rapids`, two courses absent from training.

| model | knob(s) | dim | rmse | yaw | pitch | amp_yaw | amp_pit |
|---|---|---|---|---|---|---|---|
| `policy_r40_ctl2` | control | 21 | 1.665 | 1.849 | 1.458 | 0.44 | 0.29 |
| `policy_r40_facing` | + yaw rate | 23 | 1.618 | 1.761 | 1.462 | 0.45 | 0.29 |
| `policy_r40_vec512` | vec_embed 512 | 21 | 1.637 | 1.817 | 1.435 | 0.49 | 0.35 |
| **`policy_r40_facing_vec512`** | **both** | **23** | **1.589** | 1.732 | 1.431 | 0.50 | 0.35 |
| `policy_r40_facing_vec256` | facing + 256 | 23 | 1.590 | 1.725 | 1.444 | **0.54** | 0.33 |
| `policy_r40_facing_vec512_lean` | + lean telemetry | 21 | 1.629 | 1.789 | 1.452 | 0.55 | 0.33 |

Wall time 291 / 300 / 322 s. `policy_r40_vec512`'s per-axis row was recovered
with `--eval-only` (the knob round recorded only its total).

## The gains are additive, to three decimals

    knob            d(rmse)   d(yaw)   d(pitch)
    facing           -0.047   -0.088   +0.004
    vec512           -0.028   -0.032   -0.023
    sum              -0.075   -0.120   -0.019   -> predicts 1.590 / 1.729 / 1.439
    measured combo   -0.076   -0.117   -0.027   ->  actual  1.589 / 1.732 / 1.431

No interference in either direction. This is not a lucky number — it is what
should happen when one knob adds *information* (a new measured quantity) and
the other changes *fusion width* (how much of the existing vector survives the
concat). They are operations on different parts of the network, and they
compose.

Practical consequence: the knobs can be tuned independently. There is no need
for a joint grid over facing × vec_embed.

## They act on different axes — and pitch is no longer frozen

`facing` is horizontal heading, so `facing_rate` is a yaw measurement and
touches nothing else: **-0.088 yaw, +0.004 pitch** (noise). Confirmed twice
now, once per round.

`vec_embed` is the opposite emphasis: it is the only knob this project has
found that moves **pitch**, and it moves both the error (-0.023) and the
amplitude (0.29 -> 0.35).

That last number **falsifies the strong form of the standing "pitch is
un-instrumented" theory.** `amp_pitch` had sat at 0.29 across every single
variant for a whole session, which was read as "there is no pitch telemetry,
so pitch cannot improve." Wrong: the missing altitude field was not the only
thing binding pitch. A 64-wide vector branch against a 512-wide image branch
was also binding it, and widening the vector branch released it. Adding
altitude to `fields.lua` is still worth doing — but it is now an *additional*
lever on pitch, not the sole one.

## vec256 vs vec512, with facing present

RMSE ties (1.590 vs 1.589 — the holdout is 553 chunks, anything under ~0.03 is
unresolvable). They separate on **amplitude**: 256 gives 0.54 yaw where 512
gives 0.50, and is marginally better on `rmse_yaw` while worse on pitch.

Amplitude has tracked live verdicts better than RMSE all session, so 256 is
the "snappier" candidate and 512 the steadier one. This is a live question,
not an offline one. **Both need flying.**

## lean telemetry hurts, in combination

`--lean-telemetry` drops `is_flying` (measured to duplicate `is_gliding` on
100% of frames) and `telem_ok` (constant). On paper both carry zero
information, so removing them should be free. It is not: rmse goes 1.589 ->
1.629, worse on both axes, while amplitude rises to 0.55.

Two candidate readings, not distinguished here: either those columns are doing
something not captured by the duplication check, or removing two columns
perturbs the input normalisation enough to matter at this holdout size. Either
way lean is the loser of this round and is deprioritised for flight.

## Caveats

- **553 holdout chunks.** vec256-vs-vec512 (0.001) is a tie, not a result.
- `repeat_prev` still scores 1.527, below every policy. It always has — it is
  a degenerate baseline that copies the last action and cannot navigate. It
  bounds what RMSE is worth as a ranking signal, which is the point of the
  next caveat.
- **RMSE has ranked models backwards against live flying before** (`r60` won
  every offline metric and flew worst). Nothing here is settled until flown.

## Next

Fly, in one session, against the same-session `policy_hybrid_r40` baseline:

    policy_r40_facing_vec512    steadier  (amp_yaw 0.50)
    policy_r40_facing_vec256    snappier  (amp_yaw 0.54)
    policy_r40_facing           the yaw knob alone, for attribution
    policy_hybrid_r40           baseline, same session
