# Live evaluation protocol

Frozen 2026-08-24, after the first T1/T2 round was found unusable for
comparison: the takeover *strategy* varied between flights, so the
intervention rate measured the pilot as much as the policy.

## The problem it fixes

Takeover serves two purposes that want opposite behaviour:

| | wants |
|---|---|
| **measurement** | minimal, rule-based, identical intervention every run |
| **training data (DAgger)** | rich, well-executed recovery demonstrations |

Mixing them corrupts both. **Run types are separate and never compared across.**

    eval_<theory>_<n>     strict protocol below, for comparing models
    dagger_<n>            free intervention, for collecting corrections

## Eval runs — primary: hands off

Arm, then do not touch the mouse. Let the policy fly until it definitively
fails. **Three runs per model** - the same model produced 14 vs 19 grabs across
two flights, so a single run cannot separate anything.

Record per run:

    race_time at failure        (telemetry, objective)
    in_race ended?              (telemetry, objective)
    the review rubric below     (subjective, but fixed axes)

This protocol makes the three hard questions moot, which is the point - each
one is a place the pilot's judgement leaks into the result.

## Eval runs — fallback: bounded intervention

Only if hands-off ends runs so fast that nothing is distinguishable.

**Intervene as soon as either is true:**

1. the current ring leaves the screen entirely, or
2. a terrain collision is imminent

Both are observable and fast. Neither asks whether it is "flying badly".

**Recover to the gate, not to the line.** Put the character on a *normal
approach* to the current checkpoint - ring roughly centred, typical approach
distance - then release. The same target every time, however badly it erred.
Do not fly the racing line for it, and do not chase a gate it has already lost.

**Log the miss anyway.** Recovery exists to keep the race alive, not to erase
the failure: a model rescued five times scores `gates_missed: 5` even if the
race completes. Decoupling "did it fail" from "did the race end" is what makes
prompt rescuing safe.

### Why prompt recovery, and not "wait and see" (revised 2026-08-24)

The first version of this protocol said to wait 3 seconds and never rescue a
checkpoint. Two problems, both found on the first eval flight:

- **The race auto-fails on a checkpoint timer.** Letting the run die ends the
  experiment after one event. The noise measurement (below) says we need many
  events per race, so waiting is exactly backwards.
- **Awkward-spot recoveries poison everything after them.** Every gate that
  follows a bad recovery is the model failing at a state the *pilot* created,
  not at the course - which is what "ruined default route because had to
  recover in awkward spots" (user, flight 1) describes.

The cost is that the intervention is larger and more discretionary, which is
why the recovery target is specified geometrically rather than as "somewhere
sensible".

### What this measures, and what it does not

It measures **interventions per gate** - how often the model needs rescuing.
Many events per race, so the variance is far lower than a whole-race outcome.

It does **not** measure how far the policy gets unattended, which is the thing
that actually matters and is unmeasurable under a race timer. That needs its
own check: once a winner emerges, one **unattended attempt** on the best
config, accepting that the race dies. The rescued races give the ranking; the
unattended attempt gives the completion claim.

The three questions, answered under this protocol:

| question | eval answer | dagger answer |
|---|---|---|
| how long to steer, where to hand back | until a ring is visible, then release immediately | until the line is genuinely good |
| allow a missed checkpoint? | **always allow** | allow; do not chase |
| wait for loss of control, or reacquire ASAP? | **wait the full 3s** - the no-detection case is what is under test | turn immediately, demonstrate the recovery |

## DAgger runs

Intervene early, fly the recovery well, hand back cleanly. Consistency does not
matter; demonstration quality does. Every takeover frame is a valid label
regardless of what prompted it, so **the pre-protocol flights are still good
training data** - they are simply not evidence about which model is better.

## Review rubric

Same axes every flight, or the reviews cannot be lined up:

    gates_cleared       checkpoints flown THROUGH (successes)
    gates_missed        checkpoints gone PAST (failures)
    yaw_aggression      too little | about right | too much
    close_range         worse | same | better than the reference
    no_detection        froze | drifted | turned to reacquire | spun
    two_rings           decisive | hesitates | oscillates | commits to WRONG one
    opposite_steering   none | occasional | frequent
    unattended_finish   no | close | yes
    notes               free text

`gates_cleared` and `gates_missed` are two fields on purpose: "gates passed"
read equally as "flown through" and "gone past" (2026-08-24), and a column
meaning opposite things on different flights is worse than no column. Since
the protocol forbids rescuing a checkpoint, `gates_missed` is a clean count of
the model's failures rather than a measure of the pilot.

## There is no objective progress metric, and there will not be one

Gate progress cannot be measured. No addon API exposes which checkpoint the
player is on (PROJECT.md §7 V9, closed 2026-08-25), so `Telemetry.ring_index`
is 0 on every frame of every recording and stays that way - the field survives
in the strip layout only because removing it would change the wire format and
invalidate every episode already recorded.

So **"gates passed" is a manual count, permanently.** The objective signals
from telemetry are `race_time`, `in_race`, glide speed and the derived
measures in `scripts/score_eval.py` (takeover share, yaw reversal rate,
commitment, slow-glide share, ability presses). Those turned out to reproduce
the human's `opposite_steering` and stability judgements closely
(`docs/results/2026-08-25_wild_preserve_flights.md`), which is the practical
answer to the judgement-free ambition: not one progress counter, but several
cheap objective proxies cross-checked against the written review.
