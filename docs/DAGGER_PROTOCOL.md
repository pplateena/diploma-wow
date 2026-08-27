# DAgger recording protocol

**DAgger** = Dataset Aggregation (Ross, Gordon & Bagnell 2011). Fly the policy,
correct it, the corrections become new training labels, retrain, repeat. It
exists to fix **covariate shift**: the policy reaches states your own
demonstrations never contained, so it never learned what to do there.

This is the **opposite** of `EVAL_PROTOCOL.md`. Eval minimises intervention to
keep the measurement clean. DAgger maximises useful intervention to
manufacture data. **Never mix the two in one analysis** - name runs `dagger_*`.

## The problem this data has to solve

Measured over the 10 cached training episodes:

    21% of frames have NO current detection

and on those frames the human's yaw has

    mean  +0.183      std  1.420        |mean| / std = 0.13

A near-zero mean with high variance. Under a mean-seeking loss the
error-minimising output there is **zero** - which is exactly the observed
"drifts straight, no tactic to find, random" behaviour. The model is not
broken; it is correctly optimising an objective that rewards hedging on the
hardest fifth of the data.

Recovery demonstrations are the antidote because they are the states where the
right answer is emphatically *not* the mean. Everything below serves that.

## Why natural flying cannot produce this data

You rarely lose a ring, so ordinary demonstrations - and ordinary eval flights
- contain almost none of the states that matter. **The states have to be
manufactured.** That is the single biggest difference from every other kind of
recording made in this project.

## Recording rules

Fly the **current best hybrid**. Arm (F3) to start recording, disarm to stop.

**Intervene deliberately and often.** Target roughly 25-40% of armed frames in
takeover - far higher than the 7-12% an eval run produces.

**Manufacture ring-loss states on purpose.** Do not wait for them:

- steer away until the ring leaves the screen, release, and let the policy try
- release it pointing at empty sky, or at terrain with no gate in view
- hand back mid-turn rather than lined up

Then **demonstrate the recovery you actually want**: turn to reacquire, take
the line you would take, and hand back only once it is genuinely recoverable.
Recovery quality is the whole product here - consistency is not required.

**Intervene against the model's decision**, not only when it fails. If it
commits to the wrong ring of two, take over and fly the right one. That is a
label the model cannot get any other way.

**Do not** apply eval rules: no "release the instant a ring is on screen", no
"never rescue a checkpoint", no waiting for failure. Those exist to keep a
measurement clean and they starve this dataset.

## What gets used

`extract_chunks` defaults to `require_source="human"`, and rejects any chunk
straddling a policy/human boundary. So a takeover recording contributes **only
its takeover stretches** - the policy-driven frames are ignored, and the two
unit systems (raw counts for human, deg/s for policy) can never mix inside one
training sample.

A 3000-tick recording at 30% takeover yields roughly 100-300 usable chunks.

## Training variants

The recovery chunks banked so far are 12.7% of the base training set, which is
close to the 21% no-detection share that produced the problem in the first
place - unweighted, they get outvoted by the same arithmetic.

    # only recovery frames
    --train-episodes dagger_1 dagger_2 ...

    # mix at the natural rate
    --add-episodes dagger_1 dagger_2 ...

    # upweighted (oversampling, equivalent in expectation to a loss weight)
    --add-episodes dagger_1 dagger_2 ... --add-weight 3

Start from the current best hybrid's configuration:

    --model hybrid --per-class --sections clean --holdout run22
    --cache-dir data/policy_cache/hybrid --loss smooth_l1
    --coherence-select area --coherence-stickiness 0.25
    --freeze-backbone --gate-detections --epochs 20 --eval-every 5

## Before training

**Every DAgger episode must be detection-cached** or it is invisible to
vector/hybrid training:

    .venv/bin/python -u scripts/hybrid/cache_detections.py dagger_1 ... --stage hybrid

~90s per episode.

## What to watch for

The failure mode of DAgger is **teaching the model to need rescuing**: if you
always intervene at the same moment, it learns the state just before your
intervention and nothing after it. Vary where you hand back, and include
recoveries you start from genuinely bad positions.

The second failure mode is **distribution collapse**: training on recovery
frames alone (`--train-episodes`) produces a model that is good at recovering
and has forgotten how to race. That variant is a diagnostic, not a candidate.
