# Live evaluation protocol

Frozen 2026-08-24, after the first T1/T2 round was found unusable for
comparison: the takeover *strategy* varied between flights, so the intervention
rate measured the pilot as much as the policy.

Re-checked against the code 2026-09-02; contradictions and superseded rules
removed (noted at the bottom).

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
fails.

**Three runs per model.** The same model produced 14 vs 19 grabs across two
flights, so a single run cannot separate anything. (`FLIGHT_CARD_FORMAT.md`
sets two flights as the project-wide floor for *any* claim; three is the
stricter standard for an eval comparison, not a competing rule.)

Record per run:

    race_time at failure        (telemetry, objective)
    in_race ended?              (telemetry, objective)
    the review rubric below     (subjective, but fixed axes)

## Eval runs — fallback: bounded intervention

Only if hands-off ends runs so fast that nothing is distinguishable.

**Intervene as soon as either is true:**

1. the current ring leaves the screen entirely, or
2. a terrain collision is imminent

Both are observable and fast. Neither asks whether it is "flying badly", and
**neither involves waiting** — see the superseded rule at the bottom.

**Recover to the gate, not to the line.** Put the character on a *normal
approach* to the current checkpoint — ring roughly centred, typical approach
distance — then release. The same target every time, however badly it erred. Do
not fly the racing line for it, and do not chase a gate it has already lost.

**Log the miss anyway.** Recovery keeps the race alive; it does not erase the
failure. A model rescued five times scores `gates_missed: 5` even if the race
completes. Decoupling "did it fail" from "did the race end" is what makes
prompt rescuing safe.

### Why prompt recovery, and not "wait and see"

- **The race auto-fails on a checkpoint timer.** Letting a run die ends the
  experiment after one event, and this protocol needs many events per race.
- **Awkward-spot recoveries poison everything after them.** Every gate after a
  bad recovery is the model failing at a state the *pilot* created, not at the
  course.

The cost is a larger, more discretionary intervention, which is why the
recovery target is specified geometrically rather than as "somewhere sensible".

### What this measures, and what it does not

It measures **interventions per gate** — how often the model needs rescuing.
Many events per race, so variance is far lower than a whole-race outcome.

It does **not** measure how far the policy gets unattended, which is the thing
that actually matters and is unmeasurable under a race timer. That needs its
own check: once a winner emerges, one **unattended attempt** on the best
config, accepting that the race dies. The rescued races give the ranking; the
unattended attempt gives the completion claim.

## DAgger runs

Intervene early, fly the recovery well, hand back cleanly. Consistency does not
matter; demonstration quality does. Every takeover frame is a valid label
regardless of what prompted it, so **pre-protocol flights are still good
training data** — they are simply not evidence about which model is better.
See `DAGGER_PROTOCOL.md`.

## Review rubric

Same axes every flight, or the reviews cannot be lined up. These are the fields
the live UI's review dialog actually writes (`REVIEW_FIELDS` in
`mountnav.actuation.ui`), to `<episode>/review.txt` and to
`docs/flight_reviews.md`:

    gates_cleared       checkpoints flown THROUGH (successes)
    gates_missed        checkpoints gone PAST (failures)
    yaw_aggression      too little | about right | too much
    close_range         worse than reference | same | better than reference
    no_detection        froze | drifted straight | turned to reacquire | ...
    two_rings           decisive | hesitates | oscillates | commits to WRONG one
    opposite_steering   none | occasional | frequent
    unattended_finish   no | close | yes
    notes               free text

`gates_cleared` and `gates_missed` are two fields on purpose: "gates passed"
read equally as "flown through" and "gone past" (2026-08-24), and a column
meaning opposite things on different flights is worse than no column.

## There is no objective progress metric, and there will not be one

Gate progress cannot be measured. No addon API exposes which checkpoint the
player is on (PROJECT.md §7 V9), so `Telemetry.ring_index` is 0 on every frame
of every recording and stays that way — the field survives in the strip layout
only because removing it would change the wire format and invalidate every
episode already recorded. *(Verified still true 2026-09-02.)*

So **"gates passed" is a manual count, permanently.** The objective signals are
`race_time`, `in_race`, glide speed, and the derived measures in
`scripts/score_eval.py` — takeover share, yaw reversal rate, slow-glide share,
ability presses.

**Read `docs/METRICS.md` before quoting a takeover number.** Compaction
rewrites `policy.jsonl`; a rate computed from it was wrong by 14x on one
episode. `score_eval.py` handles this — it detects `compacted_from` and reads
`policy_full.jsonl` — but anything computing a rate by hand must do the same.

---

## Superseded rules, kept so they are not reintroduced

- **"Wait the full 3 s before intervening."** From the first version of this
  protocol, alongside "never rescue a checkpoint". Both were abandoned on
  2026-08-24 for the two reasons under *Why prompt recovery*. The rule
  nevertheless survived in a summary table until 2026-09-02, contradicting the
  revision three paragraphs above it. **Do not wait. Intervene on the two
  observable triggers.**
