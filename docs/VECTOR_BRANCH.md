# The vector branch: inputs, path, and measured decision weight

Everything here is measured from the trained checkpoints and the detection
cache, not inferred from the architecture. Reproduce with
`scripts/score_eval.py` (flights) and the branch-weight analysis described at
the bottom.

Source of truth: `src/mountnav/policy/features.py` (what the vector is),
`src/mountnav/policy/model.py` (how it enters the decision).

---

## 1. Inputs — the 21 (or 23) numbers

Two detection blocks of 8 columns, then telemetry, then optionally facing.
Column indices are exact; `cur.fresh` at index 2 is the gate column.

    idx  column         meaning
     0   cur.u          last-KNOWN screen x of the current ring, [-1,1]
     1   cur.v          last-known screen y
     2   cur.fresh      is THIS tick's detection real (0/1)   <- GATE COLUMN
     3   cur.age        seconds since last seen, capped at 2.0
     4   cur.conf       detector confidence of the last fused detection
     5   cur.du         screen velocity x, clipped +-5/s
     6   cur.dv         screen velocity y
     7   cur.rate_p     is that velocity real (0/1)
     8-15  nxt.*        the same eight columns for the `next` ring
    16   glide_spd      glide_speed / 100
    17   is_gliding
    18   is_flying
    19   is_falling
    20   telem_ok
    21   facing_rate    measured yaw rate from telemetry (only with --facing-rate)
    22   facing_present

Two design decisions matter for reading the rest of this document:

**Position is last-KNOWN, not current.** `cur.u/v` never blank out. When
detection drops they hold the last sighting while `age` counts up and `fresh`
goes to 0. The policy is expected to learn its own coast/decay from
`(u, v, fresh, age)` rather than being handed a null.

**Deliberate exclusions.** Ring *size* (a half-visible ring looks small
without being far). Absolute position, absolute facing, race time — all
course-memorisation poison. Commanded-action history — the inertia trap,
since "repeat previous action" is a baseline to beat, not an input to lean on.
`facing_rate` is admitted precisely because it is a *delta*, not an absolute.

---

## 2. The path into the decision

    vector (21-23)  ->  vec_encoder: Linear(input_dim -> vec_embed) + ReLU
    image           ->  resnet18 (frozen) -> 512  [-> optional img_embed bottleneck]

    GATE:   img = img * (1 - (1 - alpha) * cur.fresh)

    fused = concat([img, vec])  ->  Linear(-> 256) -> ReLU -> Linear(-> 16)
                                                          = 8 ticks x (dyaw, dpitch)

`vec_embed` is the width of the vector branch at the concat. Default 64,
against the backbone's 512 — the imbalance the knob exists to address.

---

## 3. Decision weight — three answers, and only the third is the real one

### (a) Nominal width: 89 / 11

512 image columns against 64 vector columns at the concat. This is the number
that motivated the `vec_embed` knob.

### (b) Learned weight: the network had already corrected most of it

Frobenius mass of the head's first layer, split by branch:

| model | vec_embed | img \|W\| | vec \|W\| | img share | img/unit | vec/unit |
|---|---|---|---|---|---|---|
| `ctl2` | 64 | 12.49 | 7.15 | 63.6% | 0.552 | 0.894 |
| `facing` | 64 | 12.18 | 7.19 | 62.9% | 0.538 | 0.899 |
| `vec512` | 512 | 11.48 | 13.29 | 46.4% | 0.508 | 0.587 |
| `facing_vec512` | 512 | 11.05 | 13.28 | 45.4% | 0.488 | 0.587 |
| `facing_vec256` | 256 | 11.66 | 11.02 | 51.4% | 0.515 | 0.689 |

At the default 64, the split is 64/36, not 89/11 — **training had already
compensated most of the width imbalance by weighting each vector unit 1.6x as
heavily as each image unit** (0.894 vs 0.552). Widening to 512 flips the
majority to the vector (46/54), but note *per-unit* weight falls from 0.894 to
0.587: widening does not make each vector unit stronger, it buys more units
and spreads the same job across them.

### (c) The gate makes it bimodal — and this is the answer

Measured across all 60,584 training ticks:

    current ring fresh       51,679    85.3%    gate CLOSED, image x 0
    current ring NOT fresh    8,905    14.7%    gate OPEN, image at full weight
      of which next visible   3,754     6.2%
      of which nothing at all 5,151     8.5%

So on **85.3% of ticks the decision is 100% vector.** The image branch is
multiplied by zero and is not in the loop at all. The table in (b) only
describes the other 14.7%.

**This reframes what `vec_embed` does.** It was introduced to rebalance
detections against pixels. But on six ticks out of seven there is nothing to
rebalance — the vector is already the sole decision-maker. What widening
actually buys is *internal capacity for the vector branch to represent its own
21-23 numbers*, not a shift in the vector-vs-pixel balance.

It also explains why weakening the gate hurt so sharply (alpha 0.1 already
costs 93% of alpha 0.3's damage): opening the gate does not add information on
those 85% of frames, it admits a branch that trains on only 14.7% of the data
and is known to memorise course appearance.

---

## 4. What the extra capacity was spent on

Per-input-column decision weight, `||W_head_vec @ W_vec_encoder||` by column.
Inputs are z-scored, so columns are directly comparable — read each as
"decision weight per standard deviation of that input".

| column | ctl2 | facing | vec512 | facing_vec512 | facing_vec256 |
|---|---|---|---|---|---|
| cur.u | 3.209 | 2.671 | 7.491 | 5.850 | 4.936 |
| cur.v | 2.469 | 2.521 | 6.130 | 5.460 | 4.080 |
| cur.fresh | 0.836 | 0.900 | 2.008 | 1.481 | 1.371 |
| cur.age | 1.242 | 1.005 | 2.995 | 2.395 | 2.022 |
| cur.conf | 2.238 | 1.937 | 5.238 | 4.736 | 3.532 |
| cur.du | 1.985 | 1.808 | 6.009 | 4.826 | 3.553 |
| cur.dv | 2.055 | 1.477 | 4.921 | 4.446 | 3.377 |
| nxt.u | 1.708 | 1.444 | 4.733 | 3.452 | 2.841 |
| nxt.v | 1.786 | 1.905 | 4.632 | 4.381 | 3.178 |
| nxt.conf | 0.913 | 0.867 | 3.469 | 2.870 | 1.975 |
| nxt.du | 0.987 | 1.009 | 3.691 | 2.732 | 1.877 |
| glide_spd | 1.558 | 1.507 | 4.635 | 4.022 | 2.675 |
| **facing_rate** | — | **3.233** | — | **6.675** | **5.479** |

Group shares of the vector branch's total weight:

| group | ctl2 | facing | vec512 | facing_vec512 | facing_vec256 |
|---|---|---|---|---|---|
| current ring | 64.3% | 47.4% | 60.3% | 48.7% | 50.4% |
| **next ring** | 22.8% | 22.4% | **29.6%** | 25.4% | 22.7% |
| telemetry | 12.9% | 9.5% | 10.1% | 9.7% | 8.2% |
| **facing** | — | **20.7%** | — | **16.1%** | **18.7%** |

Two findings here.

**`facing_rate` becomes the single most influential input in the model.** In
`facing` it scores 3.233 against `cur.u`'s 2.671 — the measured yaw rate
outweighs the current ring's screen position. In `facing_vec512`, 6.675
against 5.850. One column pair, added last, takes 16-21% of the entire vector
branch's decision weight. This is not a marginal feature.

**Widening `vec_embed` is not selective — but it does shift share to the
`next` ring.** ctl2 -> vec512 roughly doubles or triples *every* column
(cur.u 2.3x, cur.du 3.0x), so the extra capacity is spread rather than
targeted. The one real redistribution is the `next` ring's share rising from
22.8% to 29.6%, at the current ring's expense.

---

## 5. Connecting weights to live behaviour

The live flights (`docs/deprecated/results/2026-08-25_wild_preserve_flights.md`,
`2026-08-25_combo_flights.md`) line up with the two findings above.

**`vec512` -> more `next`-ring weight -> oscillation.** The `next` ring is by
definition the one that should *not* be steered at yet. Raising its share from
22.8% to 29.6% is a mechanistic candidate for vec512's reported failure —
"two_rings: oscillates between them", reversal rate 3.62/s against facing's
1.73/s. The model is attending more to a ring it must not fly at.

**`facing_rate` -> proprioception -> commitment.** The policy is otherwise
open-loop on its own actions: it emits a yaw rate and never learns whether the
character turned. `facing_rate` closes that loop, and it becomes the top input
column. Live, `facing` produced the highest commitment of any single-knob
model (commit 23.1) with the lowest reversal rate (1.73/s).

**The combination inherits both, and they compound the wrong way.**
`facing_vec512` carries facing at 16.1% *and* the next ring at 25.4%. High
commitment applied to increased attention on the wrong ring is precisely
"starts recovery on present checkpoint" and "too many overspins" — commit
35.1, the highest measured, on a model whose reversal rate stayed low (1.99/s).
It is not confused; it is confidently committed, sometimes to the wrong ring.

**Telemetry is nearly irrelevant throughout** — 8-13% of the branch across
every variant, and `glide_spd` carries most of it. `is_falling`, the terrain
signal, never exceeds 1.4.

---

## 6. Consequences worth holding onto

1. **The vector branch IS the policy on 85% of ticks.** Any statement of the
   form "the model relies too much on the image" is false for six ticks out of
   seven. Image-related failures can only be happening in the 14.7%.
2. **`vec_embed` is a capacity knob, not a balance knob** — the balance it was
   designed to fix does not exist while the gate is closed.
3. **The image branch trains on 14.7% of samples** and is the sole input on
   exactly those. That asymmetry, not the fusion width, is the live question
   worth attacking.
4. **`facing_rate` is the highest-value input found** by decision weight, and
   it is one column pair derived from telemetry the addon already sends.
5. The `next`-ring share is the one lever `vec_embed` actually moves, and it
   moves it in the direction the live reviews complain about.

---

## Reproducing

Branch and per-column weights: split `head.0.weight` at `img_dim` and take the
Frobenius norm of each part; per-column influence is
`||(W_head_vec @ W_vec_encoder)[:, j]||`, the linear path with the ReLU
ignored. Gate-closed fraction: run `fuse_detection` per class over
`data/policy_cache/hybrid/*.jsonl` for the training episode list stored in the
checkpoint's `meta`.
