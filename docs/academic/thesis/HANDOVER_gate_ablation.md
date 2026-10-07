# Handover — the gate-ablation series (g6)

For the development tree (`main`). Written 2026-10-07 from `docs-infra` @ `bde0ee5`; every
setting below was read from `g6_clean_dag_w30.pt`'s meta and from
`scripts/gen5/train_policy_gen5.py`.

## Why these models

The thesis's aim and novelty rest on the sliding gate: **damp the image branch while a
checkpoint is seen, release it when it is lost.** Only the first half has evidence, and that
evidence is from v1 (2026-08-24), not g6. The "image helps when the target is lost" half has
none: the only number for it (1.068 → 0.891) was withdrawn the day it was measured. **None of
the 14 g6 checkpoints lacks the image branch or the gate**, so the current generation cannot
answer either half. This series fills thesis §3.5, Table 3.9 and conclusion 5.

## The models

All use the `g6_clean_dag_w30` recipe and change **one** thing each.

| name | change | flag | what it answers |
|---|---|---|---|
| `g6_w30_repro` | nothing | — | the recipe reproduces before anything is varied (must match w30's holdout rmse 0.7659) |
| `g6_w30_noimg` | no image branch: 18 features → 64 → 256 → 16 | **needs code** | does the image help at all, especially with the target lost? |
| `g6_w30_nogate` | image always at full strength | `--gate none` | does the gate itself help, beyond having the image? |
| `g6_w30_hardgate` *(optional)* | image fully off while seen (α = 0) | `--gate-alpha 0.0` | is the leftover 10 % worth anything? |
| `g6_w30_seed1` | different seed only | `--seed 1` | **how big a difference is just training noise** |

**The w30 recipe, from its meta:** mix `clean-optimal:0.7,dagger:0.3` (`--mix-mode
oversample`; 58 534 clean + 25 086 DAgger chunks, i.e. 6 315 DAgger chunks ×3.97),
`--detections density_lb050_p098_pk050_cur020_nex040`, `--gate sliding --gate-alpha 0.1 --tau
0.30`, horizon 8, stride 2, target shift 1, 8 epochs, lr 3e-4, weight decay 1e-4, batch 64,
`smooth_l1`, frozen backbone, `vec_embed 64`, `img_embed 0`, `hidden 256`, seed 0, the
default holdout (`g6_wildStalom_default_opt1` + `_reverse_opt1`, 2 529 chunks). The 18
feature columns are in the meta's `feature_spec`. Check them with `--dry-run` before training.

**`noimg` needs a code change.** `train_policy_gen5.py` always builds `HybridPolicy` (line ~601).
Keep the vector branch and head identical (18 → 64 → ReLU, then → 256 → ReLU → 16) and drop
only the ResNet branch, so the comparison isolates the image. `VectorPolicy` in `model.py` is a
different shape (hidden 128, no 64-d embed) and would change two things at once. Check that
`load_policy` and the live loader (`policy/live_v2.py`) accept the new kind.

## Offline check (cheap, do first; no flights)

Score **every** g6 checkpoint, the 14 existing ones and the new ones, on the holdout split
three ways by the gate's own signal `g = max(@cur.recency, @nxt.recency)`:
**seen** (`cur.present = 1`), **lost** (`g < 0.05`, gate fully open), **between**. On each
part report, for yaw:

- rmse;
- amplitude ratio;
- **Pearson correlation with the operator**. This is the scale-invariant one; plain rmse
  rewards timid predictions, which is what sank the v1 number.

On *seen* frames, also report the share of predicted yaw pointing toward the ring. The
definition lives only in the devlog (2026-08-24 entry); re-implement it and say so.
Pitch is reported but not used for any verdict: it is unverifiable (no pitch or altitude in
the telemetry).

**What we expect (the owner puts ~80 % on it), written down before training:**

- on **lost** frames, `w30` beats `noimg` on correlation;
- on **seen** frames, `w30` beats `nogate` on toward-ring share;
- `|w30 − seed1|` is smaller than both gaps.

**A gap counts only if it exceeds `|w30 − seed1|`.** If it doesn't, the result is "not
distinguishable from training noise", and that goes in the thesis as such.

## Live check

- **Who flies:** `g6_clean_dag_w30` (control), `noimg`, `nogate`; add `hardgate` only if
  offline makes it interesting. 4–5 flights each, ≈12–15 flights.
- **Where:** holdout `wild_preserve_stalom`, default mode.
- **When:** **one session**, alternating order (A B C C B A …). The same model gave 19 onsets
  in one session and 27 in another, so cross-session numbers don't compare.
- **Rescue rule:** fixed, the 18.09 one. Take over when the target has been ~2 s behind, or
  just before a wall. Don't change it mid-session.
- **Execution:** keep the settings every g6 flight used: chunked + temporal ensemble, decay
  0.3, ≤ 8 plans, `plan_tick_s 0.0199`, `latency_compensate false`, same detector. Confirm in
  each manifest afterwards.
- **Flight card:** write it before flying (`docs/FLIGHT_CARD_FORMAT.md`), with one
  falsifiable expectation per model.
- **Score:** `scripts/score_eval.py` and `scripts/ring_eval.py`. Per flight: takeover share
  (ticks, from `policy.jsonl`), takeover onsets, onsets by category (especially "ring behind,
  never approached"), held-segment time ratio, deviation from the reference line, and
  **current-ring detection presence**. Presence ran 29.5–43.1 % on morning flights against
  45.2–52.9 % on evening ones, so check it hasn't drifted between models.

## What to send back to the thesis tree

1. The offline table: model × {seen, lost, between} × {rmse, amp, corr} plus the toward-ring
   share. Include the 14 old checkpoints.
2. The seed gap, `|w30 − seed1|`, on each of those measures.
3. The flight card with its results, one row per flight, flight IDs included.
4. The devlog entry, and a commit of `docs/FLIGHT_CARDS.md`. The 18.09 cards are still
   uncommitted there, and the thesis cites them.

Then `git merge main` into `docs-infra`, and §3.5, Table 3.9, conclusion 5 and the АНОТАЦІЯ
sentence get filled from the committed record.
