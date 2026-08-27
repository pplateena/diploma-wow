"""The rule-based speed controller.

Sized against measurements, not intuition (2026-08-26, 31 clean runs):
53 fall episodes / median 0.46s, 46 ground episodes / median 0.54s with 54%
past the hold, and >=50 drops within 0.5s on 0.393% of ticks. The controller
fires 2.4x/race against a human mean of 15.3 — deliberately, because low press
count is BEST flying and that mean is inflated by pilots who did not know the
route.
"""
from __future__ import annotations

import pytest

from mountnav.actuation.speed_control import SpeedController, SpeedControlConfig


def tel(speed=60.0, gliding=True, falling=False, charges=6.0, in_race=True):
    return {"glide_speed": speed, "is_gliding": gliding, "is_falling": falling,
            "charges": charges, "in_race": in_race}


def test_falling_presses_surge():
    c = SpeedController()
    assert c.decide(0.0, tel(gliding=False, falling=True)) == "surge"


def test_ground_must_persist_before_ascent():
    """0.5s separates 'landed' and 'clipped a ridge' — 54% of ground episodes
    exceed it, so a shorter hold would fire on terrain scrapes."""
    c = SpeedController()
    g = tel(speed=0.0, gliding=False, falling=False)
    assert c.decide(0.0, g) is None
    assert c.decide(0.3, g) is None          # not settled yet
    assert c.decide(0.6, g) == "ascent"


def test_grounded_bypasses_the_impact_hold():
    """Landing IS a >=50 drop inside 0.5s, so the impact rule latched on every
    touchdown and its 1.0s hold outlasted the median 0.54s ground episode:
    ascent fired twice in 31 races. 'Do not shoot into the wall' is about
    AIRBORNE contact — on the ground there is no wall ahead."""
    c = SpeedController()
    c.decide(0.0, tel(speed=80.0))                       # fast, airborne
    g = tel(speed=0.0, gliding=False, falling=False)     # slams into the ground
    assert c.decide(0.1, g) is None                      # impact latches
    assert c.state.last_impact_t is not None
    assert c.decide(0.7, g) == "ascent"                  # still fires once settled


def test_airborne_impact_still_suppresses():
    """The rule must keep doing its job where it was meant to."""
    c = SpeedController()
    c.decide(0.0, tel(speed=80.0))
    assert c.decide(0.2, tel(speed=20.0)) is None        # -60 in 0.2s, airborne
    assert c.state.last_impact_t == pytest.approx(0.2)
    assert c.decide(0.6, tel(speed=20.0)) is None        # inside impact_hold
    assert "impact" in c.state.reason


def test_slow_is_edge_triggered_with_hysteresis():
    """A level trigger would fire every tick: 6.46% of ticks sit below 35."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=30.0)) == "surge"
    assert c.decide(5.0, tel(speed=30.0)) is None        # still slow, not re-armed
                                                        # (inside slow_rearm_s)
    c.decide(6.0, tel(speed=50.0))                       # back above clear speed
    assert c.decide(12.0, tel(speed=30.0)) == "surge"


def test_slow_threshold_is_a_rescue_not_a_band_regulator():
    """The comfort band is 45-50; 35 fires only after speed has collapsed."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=48.0)) is None
    assert c.decide(9.0, tel(speed=40.0)) is None


def test_cooldown_and_charges_gate_airborne_presses():
    c = SpeedController()
    assert c.decide(0.0, tel(speed=30.0)) == "surge"
    assert c.decide(0.5, tel(gliding=False, falling=True)) is None
    assert c.state.reason == "cooldown"
    # At zero charges the rescue is refused — but RECHARGE now answers instead
    # of the controller sitting mute, which is what `g3_a005_wild` did for 8.7s.
    c2 = SpeedController()
    assert c2.decide(0.0, tel(gliding=False, falling=True, charges=0.0)) == "brake"
    c3 = SpeedController(SpeedControlConfig(recharge_below=None))
    assert c3.decide(0.0, tel(gliding=False, falling=True, charges=0.0)) is None
    assert c3.state.reason == "no charges"


def test_nothing_fires_out_of_race_or_when_disabled():
    c = SpeedController()
    assert c.decide(0.0, tel(speed=0.0, in_race=False)) is None
    d = SpeedController(SpeedControlConfig(enabled=False))
    assert d.decide(0.0, tel(gliding=False, falling=True)) is None


def test_state_does_not_cross_an_episode_boundary():
    c = SpeedController()
    c.decide(0.0, tel(speed=30.0))
    c.reset()
    assert c.decide(0.1, tel(speed=30.0)) == "surge"     # cooldown did not carry


def test_grounded_ascent_is_rate_limited_to_the_ground_cooldown():
    """`settled` deliberately short-circuits the impact hold, and for a while
    it short-circuited the cooldown too — `_fire` clears `ground_since`, so the
    re-arm gap collapsed to `ground_hold_s` and a permanently-grounded mount
    pressed ascent every 0.55s (10 presses in 6s, measured). That is a whole
    race's charge budget spent on one bad landing.
    """
    c = SpeedController()
    g = tel(speed=0.0, gliding=False, falling=False)
    fires = [t / 20 for t in range(120) if c.decide(t / 20, g) is not None]
    gaps = [round(b - a, 2) for a, b in zip(fires, fires[1:])]
    assert gaps and all(g_ >= 1.5 for g_ in gaps), gaps
    assert len(fires) == 4          # not 10


def test_an_airborne_surge_does_not_delay_the_landings_ascent():
    """The ground cooldown is scoped to the previous GROUNDED press, not to
    `last_press_t`. A blanket cooldown would re-break what the `settled` bypass
    fixed: a landing normally follows a FALLING surge, and an unrelated 1.5s
    timer from that surge would block the ascent the landing actually needs.
    """
    c = SpeedController()
    assert c.decide(0.0, tel(gliding=False, falling=True)) == "surge"
    g = tel(speed=0.0, gliding=False, falling=False)
    for t in (0.5, 0.7, 0.9):
        assert c.decide(t, g) is None       # ground hold still maturing
    # 1.0s after touchdown, and only 1.0s after the surge — well inside
    # cooldown_s, yet the ascent must still land
    assert c.decide(1.0, g) == "ascent"


def test_the_ground_cooldown_is_its_own_knob():
    c = SpeedController(SpeedControlConfig(ground_cooldown_s=0.5))
    g = tel(speed=0.0, gliding=False, falling=False)
    fires = [t / 20 for t in range(120) if c.decide(t / 20, g) is not None]
    assert len(fires) == 10      # the old, unlimited behaviour, opted into


def test_the_in_race_gate_can_be_lifted_for_the_live_speed_test():
    """`not in race` is the first thing `decide` returns on, so with the gate
    up the live speed-test button does nothing at all unless a race is queued.
    Real flights keep it — outside a race the comfort band and the charge
    budget the thresholds were sized against do not apply."""
    off = SpeedController(SpeedControlConfig(require_in_race=False))
    assert off.decide(0.0, tel(gliding=False, falling=True, in_race=False)) == "surge"
    on = SpeedController()
    assert on.decide(0.0, tel(gliding=False, falling=True, in_race=False)) is None
    assert on.state.reason == "not in race"


def test_slow_rearms_on_a_timer_when_speed_never_recovers():
    """The rescue rule must not be able to disable itself for a whole flight.

    SLOW re-armed only above 45. On `g3_pass_split_h4_wild` (median speed 43.6)
    speed never got there, so SLOW fired once and the mount then spent 46.0s —
    41.2% of the flight — airborne below 35 with the rescue switched off.
    Measured 2026-08-27, and it is the dominant failure of that flight.
    """
    c = SpeedController()                      # slow_rearm_s defaults on
    assert c.decide(0.0, tel(speed=30.0)) == "surge"
    # speed hovers at 40: under the 35 trigger it never re-arms by speed, and
    # 40 < 45 so the old rule would stay locked out forever
    assert c.decide(2.0, tel(speed=30.0)) is None
    assert c.decide(8.1, tel(speed=30.0)) == "surge"      # timer re-armed it


def test_the_timed_rearm_can_be_switched_off():
    """`slow_rearm_s=None` restores speed-only re-arm — kept so the regression
    this fixes stays expressible, and pinned so it cannot come back by default."""
    c = SpeedController(SpeedControlConfig(slow_rearm_s=None))
    assert c.decide(0.0, tel(speed=30.0)) == "surge"
    for t in (2.0, 5.1, 30.0, 300.0):
        assert c.decide(t, tel(speed=30.0)) is None      # locked out for good
    assert c.decide(301.0, tel(speed=50.0)) is None      # only 45+ re-arms
    assert c.decide(302.0, tel(speed=30.0)) == "surge"


def test_speed_recovery_still_rearms_faster_than_the_timer():
    """The timer is a floor, not a replacement — crossing 45 re-arms at once."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=30.0)) == "surge"
    assert c.decide(1.0, tel(speed=50.0)) is None         # re-armed by speed
    assert c.state.slow_armed is True
    assert c.decide(2.0, tel(speed=30.0)) == "surge"      # well under 5s


# ---------------------------------------------------------------------------
# 2026-08-27: the four changes the wild flights forced
# ---------------------------------------------------------------------------

def test_recharge_fires_below_three_charges():
    """The operator's rule: press the vigor-regen key under 3 charges."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=60.0, charges=2.5)) == "brake"
    assert "recharge" in c.state.reason
    c2 = SpeedController()
    assert c2.decide(0.0, tel(speed=60.0, charges=4.0)) is None


def test_recharge_is_not_gated_by_the_charge_floor_it_cures():
    """`min_charges` blocks the abilities that SPEND a charge. Gating the one
    press that refills them on having charges is how `g3_a005_wild` sat at
    0.0 for 8.7s with the rule refusing to act."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=10.0, charges=0.0)) == "brake"


def test_recharge_fills_the_ground_hold_without_delaying_the_ascent():
    """Sitting on the ground low on charges, the wait for `ground_hold_s` is
    exactly when topping up is free. What must NOT happen is the recharge
    burning the cooldown so the ascent arrives late — `_fire` records it as an
    ordinary press, but `settled` bypasses `cooldown_s`, so it does not."""
    c = SpeedController()
    g = tel(speed=0.0, gliding=False, falling=False, charges=0.5)
    assert c.decide(0.0, g) == "brake"         # ground hold still maturing
    assert c.decide(0.6, g) == "ascent"        # on time regardless


def test_falling_no_longer_depends_on_a_flag_that_is_never_true():
    """`is_falling` was true for 0.0-1.2s of a 104-134s race across three
    policy flights, while gliding below 35 ran 24.7-47.5s. A deep speed
    collapse while airborne is the same emergency."""
    c = SpeedController()
    r = c.decide(0.0, tel(speed=15.0, gliding=True, falling=False))
    assert r == "surge" and c.state.reason.startswith("falling")


def test_falling_has_no_hysteresis_so_a_real_collapse_keeps_getting_help():
    """SLOW fires once and waits to re-arm. FALLING must not — that is the
    difference between 'slow' and 'going down'."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=15.0)) == "surge"      # no re-arm needed
    assert c.decide(2.0, tel(speed=15.0)) == "surge"      # fires again
    assert c.decide(4.0, tel(speed=15.0)) == "whirl"      # and escalates


def test_the_rescue_escalates_to_whirl_when_surge_is_not_working():
    """Surge gives ~43 from freefall, whirl ~65. On `g3speed_wild2` SLOW fired
    ~11 times into one 28.6s slow-glide stretch and never recovered it."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=30.0)) == "surge"
    assert c.decide(9.0, tel(speed=30.0)) == "surge"      # 2nd, still surge
    assert c.decide(18.0, tel(speed=30.0)) == "whirl"     # escalated


def test_recovering_speed_resets_the_escalation():
    """The counter asks 'is this working', not 'how long has it been'."""
    c = SpeedController()
    c.decide(0.0, tel(speed=30.0))
    c.decide(9.0, tel(speed=30.0))
    assert c.state.unrecovered == 2
    c.decide(10.0, tel(speed=55.0))                       # recovered
    assert c.state.unrecovered == 0
    assert c.decide(12.0, tel(speed=30.0)) == "surge"     # back to surge


def test_ascent_and_recharge_do_not_count_as_failed_rescues():
    c = SpeedController()
    g = tel(speed=0.0, gliding=False, falling=False)
    c.decide(0.0, g); c.decide(0.6, g)                    # ascent
    assert c.state.unrecovered == 0


def test_the_charge_band_spends_down_to_a_reserve_and_tops_up_below_three():
    """`min_charges` 1.0 was a cliff, not a reserve: `g3_a005_wild` reached 0.0
    and was stranded there 8.7s. 2.0 spend-floor + 3.0 recharge-ceiling is a
    band — there is always something left for the next problem."""
    c = SpeedController()
    assert c.decide(0.0, tel(speed=10.0, charges=5.0)) == "surge"   # plenty
    c2 = SpeedController()
    assert c2.decide(0.0, tel(speed=10.0, charges=1.5)) == "brake"  # under floor
    c3 = SpeedController()
    assert c3.decide(0.0, tel(speed=60.0, charges=2.5)) == "brake"  # topping up
