# DAgger recording protocol

**DAgger** = Dataset Aggregation (Ross, Gordon & Bagnell 2011). Fly the policy,
correct it, the corrections become new training labels, retrain, repeat. It
exists to fix **covariate shift**: the policy reaches states your own
demonstrations never contained, so it never learned what to do there.

This is the **opposite** of `EVAL_PROTOCOL.md`. Eval minimises intervention to
keep the measurement clean; DAgger maximises useful intervention to manufacture
data. **Never mix the two in one analysis** — name runs `dagger_*`.

> **Scope, 2026-09-02.** This document covers **recording only**. Its former
> training recipe was removed as unsafe — see *Training: deliberately absent*
> at the bottom. The recording rules below were re-checked against the code on
> the same date and hold.

---

## Why the data has to be manufactured

The policy hedges where it cannot see. On frames with no current detection the
human's yaw is near-zero-mean with high variance, so under a mean-seeking loss
the error-minimising output is **zero** — which is exactly the observed "drifts
straight, no tactic, random" behaviour. The model is not broken; it is
correctly optimising an objective that rewards hedging on the hardest frames.

Recovery demonstrations are the antidote because they are the states where the
right answer is emphatically *not* the mean.

You rarely lose a ring, so ordinary demonstrations — and ordinary eval flights
— contain almost none of these states. **They have to be manufactured.** That
is the single biggest difference from every other kind of recording here.

> The specific shares this argument was originally sized on (no-detection
> frame share, and the mean/std of human yaw on those frames) were measured on
> a pre-2026-08-27 cache and are **not restated here**, because the dataset
> audit of that date invalidated the composition they were drawn from.
> Re-measure before quoting a number. The mechanism above does not depend on
> the exact value.

## Recording rules

Arm (F3) to start recording, disarm to stop.

**Intervene deliberately and often** — far more than an eval run. The point is
demonstration density, not a clean measurement.

**Manufacture ring-loss states on purpose.** Do not wait for them:

- steer away until the ring leaves the screen, release, let the policy try
- release it pointing at empty sky, or at terrain with no gate in view
- hand back mid-turn rather than lined up

Then **demonstrate the recovery you actually want**: turn to reacquire, take
the line you would take, hand back only once it is genuinely recoverable.
Recovery quality is the whole product; consistency is not required.

**Intervene against the model's decision**, not only when it fails. If it
commits to the wrong ring of two, take over and fly the right one. That is a
label the model cannot get any other way.

**Do not apply eval rules.** No "release the instant a ring is on screen", no
"never rescue a checkpoint", no waiting for failure. Those exist to keep a
measurement clean and they starve this dataset.

## What of a takeover recording is usable

Verified against `mountnav.policy.chunks` on 2026-09-02:

- `extract_chunks` defaults to `require_source="human"`, and
- it rejects any chunk straddling a policy/human boundary.

So a takeover recording contributes **only its takeover stretches**. The
policy-driven frames are ignored, and the two unit systems — raw counts for
human, deg/s for policy — can never mix inside one training sample.

## Before training

Every DAgger episode must be detection-cached or it is invisible to
vector/hybrid training:

```bash
.venv/bin/python -u scripts/hybrid/cache_detections.py dagger_1 ... --stage hybrid
```

## Failure modes to watch for

- **Teaching the model to need rescuing.** If you always intervene at the same
  moment, it learns the state just before your intervention and nothing after
  it. Vary where you hand back, and include recoveries started from genuinely
  bad positions.
- **Distribution collapse.** Training on recovery frames alone produces a model
  that is good at recovering and has forgotten how to race. That variant is a
  diagnostic, not a candidate.

---

## Training: deliberately absent

**This document used to carry a concrete training recipe. It was removed on
2026-09-02 because following it would corrupt the training set.** Recorded here
so the mistake is not reintroduced:

- It passed **`--holdout run22`**, while `data/stages.json` declares the hybrid
  holdout as **`run20`, `run4`, `run22`**. Following it trains on two declared
  holdout episodes.
- It targeted **`scripts/train_policy.py`**, whose composition hole caused the
  2026-08-27 audit finding: `--sections clean` filtered only
  `discover_episodes` and governed 11 of 98 rows, while **`--add-episodes` (83
  rows) and `--holdout` (4 rows) appended with no section check at all** — and
  the filter printed reassuringly throughout. DAgger uses precisely those two
  doors.
- It named a "current best hybrid" and a recovery-share percentage that no
  longer describe any current model or dataset.

`scripts/gen5/train_policy_gen5.py` exists specifically to close that hole:
one `select_episodes` function checks the section constraint over the **final
union** of every door, prints the full composition of both training and holdout
sets before a batch is loaded, and refuses to train on anything outside
`--allowed-sections`.

**No replacement recipe is given here on purpose.** The gen6 pipeline — its
recorder format, its stage layout and its holdout policy — is not settled, and
a recipe written against the old interface is how this document became unsafe
in the first place. When it settles, add the recipe *and* the guard it relies
on, and state which script it targets.
