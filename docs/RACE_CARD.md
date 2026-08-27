# Race card — 4-race eval batch (2026-08-24)

Interleaved 2x2: model x ensemble decay. Fly in this order.

## The four races

| # | paste into **policy** | **record name** | ensemble decay |
|---|---|---|---|
| 1 | `policy_hybrid_gated` | `eval_gated_d03` | `0.3` |
| 2 | `policy_vector_v2` | `eval_vector_d03` | `0.3` |
| 3 | `policy_hybrid_gated` | `eval_gated_d10` | `1.0` |
| 4 | `policy_vector_v2` | `eval_vector_d10` | `1.0` |

Alternating both factors controls for skill drift over the session. Do not
block them (1,3 then 2,4) - that reintroduces exactly what interleaving removes.

## Settings — identical in all four

    stage                 hybrid
    steering              policy
    plan tick s           0.021
    pitch sign            1.0
    ensemble max plans    8
    ensemble decay        per the table above
    record name           per the table above

    chunked execution     [x]
    temporal ensemble     [x]
    latency-compensate    [ ]   <- competing fix, must stay off
    dry run               [ ]
    steer only on fresh   (ignored in policy mode)

## Run length

**Stay armed 3-5 minutes.** Variance falls with events per race, not with
number of races - one long race beats two short ones. F3 starts the recording,
F3 ends it and opens the review form.

Arm once airborne and gliding.

## Takeover rules (protocol v2)

**Grab (hold LMB) as soon as either:**

1. the current ring leaves the screen entirely, or
2. a terrain collision is imminent

Nothing else. Not "it is flying badly".

**Recover to the gate, not the line.** Put the character on a normal approach
to the current checkpoint - ring roughly centred, typical approach distance -
then release. Same target every time, however badly it erred. Do not fly the
racing line for it. Do not chase a gate it has already lost.

**Release** as soon as the ring is centred and you are pointed at it.

**Log the miss anyway.** Recovery keeps the race alive; it does not erase the
failure. Rescued five times = `gates_missed: 5`, even if the race completes.

## Review form (opens on F3 disarm)

    gates_cleared       flown THROUGH   (successes)
    gates_missed        gone PAST       (failures)
    yaw_aggression      too little | about right | too much
    close_range         worse | same | better than reference
    no_detection        froze | drifted | turned to reacquire | spun
    two_rings           decisive | hesitates | oscillates | commits to WRONG one
    opposite_steering   none | occasional | frequent
    unattended_finish   no | close | yes
    notes               free text

Every field is also free-text - type your own if none fit.

**Also note roughly how many gates the race contained.** `gates_missed: 3`
means very different things over 6 gates and over 20, and checkpoint progress
is not obtainable from any addon API (PROJECT.md §7 V9), so the denominator
cannot be recovered afterwards. Your count is the only record of it.

## What I will be watching

`no_detection` on **gated vs vector** is the whole ballgame. The gating only
changes behaviour when no ring is visible, so if the two are equally bad there,
the mechanism is not delivering - regardless of what the offline table says.

## Afterwards

One **unattended attempt** on whichever config wins, accepting the race dies.
The rescued races give the ranking; the unattended attempt gives the completion
claim.
