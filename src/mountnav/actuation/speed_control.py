"""Rule-based speed controller: when to press a mount ability.

Deliberately NOT a learned policy and deliberately NOT reading detections.
Both are choices with reasons.

**Not learned**, because the demonstrations disagree with themselves about
ability use, and in a way that inverts the usual reading. Measured over 30
clean runs (2026-08-26): 0-7 presses per race in `run21`-`run31`, but 19-39 in
`run1`-`run9`. Low press count is BEST flying — a pilot who knows the line
does not need boosts — so fitting the mean (10.4 surges/race) would be fitting
the pilots who did not know the route. The user's framing: 2-10 presses for a
good pilot not chasing pace, 40-60 for someone who does not know it.

**Not reading detections**, at the user's instruction: coupling the controller
to perception would make every misfire ambiguous between "wrong rule" and
"bad detection". It is purely proprioceptive — telemetry only — so a misfire
is always the rule's fault.

## The rules, and what sized them

    rule       emits    fires/race   what sized it
    GROUNDED   ascent      0.84       46 ground episodes, median 0.54s; 54%
                                      exceed the 0.5s hold, which is what
                                      separates "landed" from "clipped terrain"
    SLOW       surge       1.00       35 threshold, edge-triggered, re-arms
                                      only above 45
    FALLING    surge       0.58       53 fall episodes, median 0.46s
    IMPACT     suppresses    —        >=50 drop within 0.5s on 0.393% of ticks
                                      (median drop 82) — rare and clean

2.42 presses/race total over the 31 clean runs, against a human mean of 15.3.
The fires/race column is what the controller ACTUALLY does on that data; it is
not the rate at which each condition occurs, which is higher — the holds and
cooldowns absorb the difference. Only `ascent` and `surge` are ever emitted:
no path produces `whirl` or `brake`.

`SLOW` is a RESCUE rule, not a band regulator. The human presses at a median
speed of 56.2, inside the 45-50 comfort band, but that statistic comes from
the mixed pilot population above. 35 fires only when speed has genuinely
collapsed.

The speed-delta gate does NOT belong on `SLOW`: of ticks below 35, **91% are
already calm** (drop < 10 over 0.5s), so the filter removes 9% and earns its
place in `IMPACT` instead. Being slow and being in a crash are near-disjoint.

## Why IMPACT suppresses rather than triggers

Hitting terrain is momentum-based, not instantaneous — a fast flick off a
direct wall does not cost full speed, and the loss spreads over several
ticks. Boosting INTO a wall you are still scraping wastes a charge and pushes
you further in. The rule waits for the camera to be recovered, expressed as
"no further major loss for `impact_hold_s`", before any press is allowed.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

#: Speed below which `SLOW` fires. A rescue threshold: the comfort band is
#: 45-50 and the flick zone starts at 60, so 35 is well under "slow" (<40)
#: and does not top up a merely unhurried line.
SLOW_SPEED = 35.0
#: Re-arm above this, so hovering at the threshold cannot chatter.
SLOW_CLEAR_SPEED = 45.0
#: Re-arm SLOW this long after it fired, even if speed never reached
#: `SLOW_CLEAR_SPEED`. Without it the rescue rule can disable itself for a whole
#: flight: measured 2026-08-27 on `g3_pass_split_h4_wild`, whose median speed
#: was 43.6 and which therefore never crossed 45 — SLOW fired once and the mount
#: then spent **46.0s (41.2% of the flight) airborne below 35 with the rescue
#: rule switched off**. Hysteresis exists to stop chatter at the threshold, but
#: `cooldown_s` already does that; the absolute re-arm was belt-and-braces and
#: the belt is what broke.
#:
#: Sized by sweep over the two rule flights and the 31 clean runs
#: (2026-08-27). On clean runs the value barely matters — 2.42/race with the
#: timer off, 2.48 at both 5s and 8s — which is the property that makes it safe:
#: it is inert on flights that are flying well and only activates on one that is
#: genuinely stuck. On the stuck h4 flight it drives surges 7 -> 21 (3s),
#: 16 (5s), 13 (8s), 11 (12s). 8s keeps a 46s stuck stretch inside the six-charge
#: budget instead of spending it in half the time.
#:
#: **What the sweep cannot answer**: the replay reads RECORDED telemetry, so the
#: speed a hypothetical extra surge would have produced is not simulated, and
#: neither is the charge it would have cost. It says how many more presses fire,
#: never whether they help. That needs a flight.
SLOW_REARM_S = 8.0
#: Airborne speed under which the state is a genuine emergency rather than
#: merely slow. `is_falling` was the original trigger for this and turned out to
#: be nearly dead in flight: measured 2026-08-27 over three policy flights it is
#: true for **0.0-1.2s of a 104-134s race**, while "gliding below 35" runs
#: 24.7-47.5s. The operator's report — *"was falling right in front of cp for
#: long time with no glide speed, or dont understand that its falling"* — is
#: exactly that gap. What a pilot calls falling is slow gliding, not the addon's
#: flag, so FALLING now fires on either.
FALL_SPEED = 20.0
#: After this many rescue presses with no recovery past `slow_clear_speed`,
#: escalate from surge to whirl. The user's own numbers: surge gives ~43 from
#: freefall, whirl ~65. On `g3speed_wild2` SLOW fired ~11 times into one 28.6s
#: slow-glide stretch and never recovered it — repeating a 43 that is not
#: working is how a charge budget is spent for nothing.
ESCALATE_AFTER = 2
#: Press the vigor-regen key below this many charges. `g3_a005_wild` ran the
#: budget to **0.0 with 8.7s stranded there** on 12 surges, so "spend until
#: empty" is a real failure mode, not a hypothetical.
RECHARGE_BELOW = 3.0
#: A drop of this much within `LOSS_WINDOW_S` is an impact, not glide decay.
#: Ordinary decay is ~2/s in level flight; this is two orders above it.
IMPACT_LOSS = 50.0
LOSS_WINDOW_S = 0.5
#: Ground contact must persist this long to count as landed rather than a
#: clipped ridge. 54% of ground episodes exceed it.
GROUND_HOLD_S = 0.5
#: No press for this long after an impact — recover the camera first.
IMPACT_HOLD_S = 1.0
#: Minimum gap between presses of any kind.
COOLDOWN_S = 1.5


@dataclass
class SpeedControlConfig:
    slow_speed: float = SLOW_SPEED
    slow_clear_speed: float = SLOW_CLEAR_SPEED
    #: `None` restores the old speed-only re-arm (used by one regression test).
    slow_rearm_s: float | None = SLOW_REARM_S
    fall_speed: float = FALL_SPEED
    escalate_after: int = ESCALATE_AFTER
    recharge_below: float | None = RECHARGE_BELOW
    impact_loss: float = IMPACT_LOSS
    loss_window_s: float = LOSS_WINDOW_S
    ground_hold_s: float = GROUND_HOLD_S
    impact_hold_s: float = IMPACT_HOLD_S
    cooldown_s: float = COOLDOWN_S
    #: Minimum gap between two GROUNDED ascents specifically. Separate from
    #: `cooldown_s` because the two limit different things: `cooldown_s` stops
    #: a rescue being spent twice on one airborne problem, while this stops a
    #: bad landing draining the charge budget. Sized on the 31 clean runs —
    #: see the sweep in the devlog; 0.5 (i.e. no limit beyond the ground hold)
    #: gives 33 ascents, 1.5 gives 26.
    ground_cooldown_s: float = COOLDOWN_S
    #: Charges below which nothing fires, so a rescue is never spent on a
    #: routine top-up. Telemetry reports 4-6 in practice.
    #: Stop SPENDING at this many charges, leaving a real reserve. Was 1.0,
    #: which is not a reserve — `g3_a005_wild` still reached 0.0 and sat there
    #: 8.7s. Paired with `recharge_below` (3.0) this gives a band rather than a
    #: cliff: spend down to 2, top up under 3, and never strand at zero.
    min_charges: float = 2.0
    enabled: bool = True
    #: Gate everything on `in_race`. True for real flights — outside a race the
    #: rule's whole frame of reference (comfort band, charge budget) is wrong.
    #: The live speed-test mode sets it False so the four behaviours can be
    #: exercised on open ground without queueing a race first.
    require_in_race: bool = True


@dataclass
class SpeedControlState:
    """Everything the controller remembers. Exposed so a dry run can inspect
    why a decision was taken rather than inferring it from the output."""
    last_press_t: float | None = None
    #: Separate from `last_press_t` on purpose — see the cooldown block in
    #: `decide`. A grounded ascent is rate-limited against the previous
    #: GROUNDED press only, never against an unrelated airborne surge.
    last_ground_press_t: float | None = None
    last_impact_t: float | None = None
    ground_since: float | None = None
    slow_armed: bool = True
    slow_press_t: float | None = None
    #: Rescue presses since speed was last healthy. Reset by recovery, not by
    #: time — the question escalation asks is "is this working", not "how long".
    unrecovered: int = 0
    reason: str = ""
    speeds: deque = field(default_factory=lambda: deque())


class SpeedController:
    """`decide(t, telem) -> ability name | None`. Pure: no I/O, no injection.

    One instance per flight; `reset()` between episodes so nothing carries
    across a boundary that cannot occur live.
    """

    def __init__(self, config: SpeedControlConfig | None = None) -> None:
        self.config = config or SpeedControlConfig()
        self.state = SpeedControlState()

    def reset(self) -> None:
        self.state = SpeedControlState()

    def _window_drop(self, t: float, speed: float) -> float:
        """Largest speed seen in the last `loss_window_s`, minus now."""
        s = self.state
        s.speeds.append((t, speed))
        while s.speeds and t - s.speeds[0][0] > self.config.loss_window_s:
            s.speeds.popleft()
        return max(v for _, v in s.speeds) - speed

    def decide(self, t: float, telem) -> str | None:
        c, s = self.config, self.state
        s.reason = ""
        if not c.enabled or telem is None:
            s.reason = "disabled" if not c.enabled else "no telemetry"
            return None

        get = (telem.get if isinstance(telem, dict)
               else lambda k, d=None: getattr(telem, k, d))
        if c.require_in_race and not get("in_race"):
            s.reason = "not in race"
            return None

        speed = get("glide_speed")
        gliding, falling = bool(get("is_gliding")), bool(get("is_falling"))
        grounded = not gliding and not falling
        charges = get("charges")

        # The ground timer updates BEFORE any early return — a landing begins
        # WITH an impact (that is what hitting the ground is), so leaving this
        # below the impact check meant `ground_since` was never stamped while
        # the drop was still inside its window, and the hold started counting
        # from the wrong instant.
        #
        # `is None`, NOT falsiness: a legitimate ground_since of 0.0 is falsy,
        # so `s.ground_since or t` re-stamped the timer every tick and it could
        # never mature. Third time this exact shape has bitten in this codebase
        # (`FacingRate._last_t or t`, and the decay replay's cursor).
        if not grounded:
            s.ground_since = None
        elif s.ground_since is None:
            s.ground_since = t

        if speed is not None and self._window_drop(t, float(speed)) >= c.impact_loss:
            s.last_impact_t = t
            if not (grounded and t - s.ground_since >= c.ground_hold_s):
                s.reason = "impact — suppressing"
                return None

        # Two ways back to armed. Speed recovering past the clear threshold is
        # the intended one; the timer is the floor that stops a flight which
        # never gets there from disabling its own rescue for good.
        if speed is not None and float(speed) >= c.slow_clear_speed:
            s.slow_armed = True
            s.unrecovered = 0          # whatever we did, it worked
        elif (not s.slow_armed and c.slow_rearm_s is not None
                and s.slow_press_t is not None
                and t - s.slow_press_t >= c.slow_rearm_s):
            s.slow_armed = True

        # GROUNDED bypasses both holds. Landing IS a >=50 drop within 0.5s, so
        # the impact rule latched on every touchdown and its 1.0s hold outlasts
        # the median ground episode (0.54s) — measured, ascent fired twice in 31
        # races, blocked 159x by cooldown and 88x by impact. But "don't shoot
        # into the wall" is about AIRBORNE contact: on the ground there is no
        # wall ahead and no camera to recover, and waiting improves nothing.
        # Re-arming still needs a fresh `ground_hold_s` on the ground, because
        # `_fire` clears `ground_since`, so this cannot chatter.
        settled = (grounded and s.ground_since is not None
                   and t - s.ground_since >= c.ground_hold_s)

        if not settled:
            if s.last_impact_t is not None and t - s.last_impact_t < c.impact_hold_s:
                s.reason = "recovering from impact"
                return None
            if s.last_press_t is not None and t - s.last_press_t < c.cooldown_s:
                s.reason = "cooldown"
                return None
        else:
            # `settled` short-circuited the whole block above, which bypassed
            # the impact hold (intended — see the comment on `settled`) and the
            # cooldown (NOT intended). Since `_fire` clears `ground_since`, the
            # re-arm gap collapsed to `ground_hold_s`: measured 10 presses in
            # 6 s at a 0.55 s cadence while permanently grounded, enough to
            # spend a whole race's charge budget on one bad landing.
            #
            # The cooldown here is scoped to the previous GROUNDED press rather
            # than to `last_press_t`. A blanket cooldown would re-break what the
            # bypass fixed: landing usually follows a FALLING surge, and an
            # unrelated 1.5 s timer from that surge would block the ascent the
            # landing actually needs (that path is what took ascent from 2 to 33
            # over the 31 clean runs).
            if (s.last_ground_press_t is not None
                    and t - s.last_ground_press_t < c.ground_cooldown_s):
                s.reason = "ground cooldown"
                return None
        low_charges = charges is not None and float(charges) < c.min_charges
        if low_charges and not self._wants_recharge(charges):
            s.reason = "no charges"
            return None

        if settled:
            return self._fire(t, "ascent", "grounded")

        # FALLING is no longer `is_falling` alone — see FALL_SPEED. Below
        # `fall_speed` and airborne is the same emergency by any useful
        # definition, and unlike SLOW it carries no hysteresis, so a genuine
        # collapse keeps getting help instead of one press and silence.
        deep = (speed is not None and float(speed) < c.fall_speed
                and not grounded)
        if not low_charges and (falling or deep):
            why = "falling" if falling else f"falling ({float(speed):.1f})"
            return self._fire(t, self._rescue_ability(), why)
        # SLOW is an AIRBORNE rule. On the ground, surge pushes you along the
        # floor and spends a charge for nothing — the state wants altitude,
        # which is what GROUNDED is for. The user's own phrasing gates it:
        # "speed below 35 and nothing not ordinary is happening", and being on
        # the ground is not ordinary. Without this the first grounded tick
        # fires surge at speed 0 before the ground timer can mature.
        if speed is not None and float(speed) < c.slow_speed and s.slow_armed \
                and not grounded and not low_charges:
            s.slow_armed = False
            s.slow_press_t = t
            return self._fire(t, self._rescue_ability(), f"slow ({float(speed):.1f})")

        # RECHARGE last: it competes with nothing, it only fills the gaps the
        # rescue rules leave. Deliberately NOT gated on `min_charges` — it is
        # the one press that does not spend a charge, and gating the cure on
        # the symptom is how `g3_a005_wild` sat at 0.0 charges for 8.7s.
        if self._wants_recharge(charges):
            return self._fire(t, "brake", f"recharge ({float(charges):.1f})")

        s.reason = "nothing to do"
        return None

    def _wants_recharge(self, charges) -> bool:
        c = self.config
        return (c.recharge_below is not None and charges is not None
                and float(charges) < c.recharge_below)

    def _rescue_ability(self) -> str:
        """surge, or whirl once surge has demonstrably not worked."""
        return ("whirl" if self.state.unrecovered >= self.config.escalate_after
                else "surge")

    def _fire(self, t: float, ability: str, why: str) -> str:
        if ability in ("surge", "whirl"):
            self.state.unrecovered += 1
        if why == "grounded":
            self.state.last_ground_press_t = t
            # Only a press that actually LEAVES the ground restarts the ground
            # timer. Clearing it unconditionally meant a recharge taken while
            # waiting out `ground_hold_s` re-stamped the timer and pushed the
            # ascent a full cooldown later — the recharge rule delaying the
            # rule it was supposed to be free alongside.
            self.state.ground_since = None
        self.state.last_press_t = t
        self.state.reason = why
        return ability
