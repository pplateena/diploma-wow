"""mountnav.actuation.uinput_actuator tests - only the pure rate->counts
conversion (`_rate_to_counts`), not `UInputActuator` itself: that class
opens a real `/dev/uinput` virtual device, which needs a live evdev-capable
environment (same reason `scripts/diagnostics/calibrate_input.py`'s device
I/O was verified manually, not via pytest - see docs/devlog.md 2026-08).
"""
from __future__ import annotations

import pytest

from mountnav.actuation.uinput_actuator import (
    ABILITY_CODES, AbilityKeyer, UInputActuator, _rate_to_counts)
from mountnav.recorder.input_capture import ABILITY_KEYS


def test_zero_rate_never_produces_counts():
    counts, leftover = _rate_to_counts(0.0, 1.0, 0.0, counts_per_degree=10.0)
    assert counts == 0
    assert leftover == 0.0


def test_large_rate_produces_immediate_counts():
    counts, leftover = _rate_to_counts(30.0, 1.0, 0.0, counts_per_degree=10.0)
    assert counts == 300
    assert leftover == 0.0


def test_small_sustained_rate_accumulates_instead_of_truncating_to_zero():
    # 2 deg/s at 10 counts/degree over a 16ms tick = 0.32 counts/tick - below
    # 1, so a naive per-tick round/truncate would drop it forever. The carry
    # must let it accumulate into a real count eventually.
    counts_per_degree = 10.0
    rate, dt = 2.0, 0.016
    leftover = 0.0
    total_counts = 0
    for _ in range(200):  # ~3.2s of ticks
        counts, leftover = _rate_to_counts(rate, dt, leftover, counts_per_degree)
        total_counts += counts
    expected = rate * dt * 200 * counts_per_degree
    assert total_counts == round(expected) or abs(total_counts - expected) < 1


def test_negative_rate_produces_negative_counts_symmetrically():
    counts_per_degree = 10.0
    pos_counts, pos_leftover = _rate_to_counts(5.0, 1.0, 0.0, counts_per_degree)
    neg_counts, neg_leftover = _rate_to_counts(-5.0, 1.0, 0.0, counts_per_degree)
    assert neg_counts == -pos_counts
    assert neg_leftover == -pos_leftover


def test_leftover_carries_forward_across_calls():
    counts_per_degree = 10.0
    # 0.7 deg over 1s at 10 counts/degree = 7.0 counts exactly, but split
    # into two half-second ticks it's 3.5 + 3.5 - the leftover from the
    # first call must feed into the second for the total to still be 7.
    counts_a, leftover_a = _rate_to_counts(0.7, 0.5, 0.0, counts_per_degree)
    counts_b, leftover_b = _rate_to_counts(0.7, 0.5, leftover_a, counts_per_degree)
    assert counts_a + counts_b == 7
    assert leftover_b == 0.0


# ---------------------------------------------------------------------------
# AbilityKeyer — the press/release scheduling, with no device attached
# ---------------------------------------------------------------------------

class FakeKeys:
    """Records (code, value) writes in order. `value` 1 is down, 0 is up."""

    def __init__(self):
        self.writes: list[tuple[int, int]] = []

    def __call__(self, code: int, value: int) -> None:
        self.writes.append((code, value))

    def down(self):
        return [c for c, v in self.writes if v == 1]

    def up(self):
        return [c for c, v in self.writes if v == 0]


def test_the_injected_key_is_the_one_the_recorder_would_read_back():
    """ABILITY_CODES is inverted from the recorder's ABILITY_KEYS rather than
    written out again. If it were a second hand-maintained table, a re-bind
    would silently make the agent press one key and log a different one."""
    for code, name in ABILITY_KEYS.items():
        assert ABILITY_CODES[name] == code
    assert set(ABILITY_CODES) == {"surge", "ascent", "whirl", "brake"}


def test_a_press_goes_down_now_and_up_only_after_the_hold():
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.04)
    assert k.press("surge", now=0.0) is True
    assert w.writes == [(ABILITY_CODES["surge"], 1)]     # down, not yet up
    k.service(now=0.02)
    assert w.up() == []                                   # hold not elapsed
    k.service(now=0.05)
    assert w.writes[-1] == (ABILITY_CODES["surge"], 0)


def test_none_is_a_cheap_noop_because_it_is_almost_every_tick():
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.04)
    assert k.press("none", now=0.0) is False
    assert k.press("not_an_ability", now=0.0) is False
    assert w.writes == []
    assert k.counts == {}


def test_servicing_a_none_press_still_releases_a_held_key():
    """The live speed loop calls press_ability("none") on every non-firing
    tick and relies on that to land the release."""
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.04)
    k.press("ascent", now=0.0)
    k.press("none", now=0.05)
    assert w.writes[-1] == (ABILITY_CODES["ascent"], 0)


def test_a_press_while_another_is_held_releases_the_first_one_first():
    """Two keys down at once reads as neither — the game takes edges."""
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.04)
    k.press("surge", now=0.0)
    k.press("ascent", now=0.01)          # inside surge's hold
    assert w.writes == [(ABILITY_CODES["surge"], 1),
                        (ABILITY_CODES["surge"], 0),
                        (ABILITY_CODES["ascent"], 1)]


def test_a_stalled_loop_releases_late_rather_than_never():
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.04)
    k.press("whirl", now=0.0)
    k.service(now=9.0)                    # loop hung for 9s, then resumed
    assert w.writes[-1] == (ABILITY_CODES["whirl"], 0)


def test_release_now_is_idempotent_so_teardown_cannot_double_release():
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.04)
    k.press("brake", now=0.0)
    k.release_now()
    k.release_now()
    assert w.up() == [ABILITY_CODES["brake"]]


def test_counts_and_last_ability_are_exposed_for_the_status_line():
    w = FakeKeys()
    k = AbilityKeyer(w, hold_s=0.0)
    for name in ("surge", "surge", "ascent"):
        k.press(name, now=0.0)
    assert k.counts == {"surge": 2, "ascent": 1}
    assert k.last_ability == "ascent"


def test_an_actuator_without_a_key_device_refuses_loudly_not_silently():
    """`abilities=False` skips the key device so a steering flight does not
    hotplug a virtual keyboard. If something then tries to press, that must be
    an error: a controller that believes it is pressing keys on a flight where
    nothing is injected looks exactly like a rule that never fired."""
    act = UInputActuator.__new__(UInputActuator)   # no /dev/uinput needed
    act._kb, act.keyer = None, None
    assert act.press_ability("none") is False
    assert act.press_ability("not_an_ability") is False
    with pytest.raises(RuntimeError, match="abilities=False"):
        act.press_ability("surge")
    act.service()                                   # must not raise
