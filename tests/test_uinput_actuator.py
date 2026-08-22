"""mountnav.actuation.uinput_actuator tests - only the pure rate->counts
conversion (`_rate_to_counts`), not `UInputActuator` itself: that class
opens a real `/dev/uinput` virtual device, which needs a live evdev-capable
environment (same reason `scripts/diagnostics/calibrate_input.py`'s device
I/O was verified manually, not via pytest - see docs/devlog.md 2026-08).
"""
from __future__ import annotations

from mountnav.actuation.uinput_actuator import _rate_to_counts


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
