"""The in-race gate (2026-09-16): a race ending stops steering and recording.

It only ever takes control away. A race STARTING does not arm anything - that
stays the operator's - so there is no state in which the gate withholds control
the operator has armed.

The recorder has gated RECORDING this way since 2026-08-27; these tests cover
the shared rule both live loops now use, and the two ways it could go wrong in
the air: ending a session that never started, and ending a good one on a single
dropped frame.
"""
from __future__ import annotations

from types import SimpleNamespace

from mountnav.in_race import IN_RACE_STOP_TICKS, RUN, STOP, InRaceGate


def _t(in_race):
    return None if in_race is None else SimpleNamespace(in_race=in_race)


def test_the_gate_never_withholds_control_before_a_race():
    """It can only take control away (owner, 2026-09-16). Outside a race,
    whether anything steers is the operator's arming, not this."""
    gate = InRaceGate()
    assert [gate.update(_t(False)) for _ in range(20)] == [RUN] * 20


def test_the_stop_edge_cannot_fire_before_the_start_edge():
    """A session armed outside a race would otherwise end itself at once."""
    gate = InRaceGate()
    for _ in range(IN_RACE_STOP_TICKS * 3):
        assert gate.update(_t(False)) == RUN


def test_it_stops_when_the_race_ends():
    gate = InRaceGate()
    assert gate.update(_t(False)) == RUN
    assert gate.update(_t(True)) == RUN
    # the debounce still RUNs, so the last ticks of a race are recorded
    assert [gate.update(_t(False)) for _ in range(IN_RACE_STOP_TICKS - 1)] \
        == [RUN] * (IN_RACE_STOP_TICKS - 1)
    assert gate.update(_t(False)) == STOP


def test_a_failed_decode_is_not_a_false():
    """`decode_strip` degrades to None on a checksum failure. A dropped frame
    carries no information and must never end a good run."""
    gate = InRaceGate()
    gate.update(_t(True))
    assert [gate.update(None) for _ in range(IN_RACE_STOP_TICKS * 4)] \
        == [RUN] * (IN_RACE_STOP_TICKS * 4)


def test_a_single_blip_does_not_end_the_race():
    gate = InRaceGate()
    gate.update(_t(True))
    for _ in range(IN_RACE_STOP_TICKS - 1):
        assert gate.update(_t(False)) == RUN
    assert gate.update(_t(True)) == RUN          # recovered: counter resets
    assert [gate.update(_t(False)) for _ in range(IN_RACE_STOP_TICKS - 1)] \
        == [RUN] * (IN_RACE_STOP_TICKS - 1)      # full debounce needed again


def test_the_gate_can_be_turned_off():
    gate = InRaceGate(enabled=False)
    assert [gate.update(_t(x)) for x in (False, None, True, False)] == [RUN] * 4


# ---------------------------------------------------------------------------
# arming never carries over between sessions (2026-09-16)
# ---------------------------------------------------------------------------
# The UI builds one LiveInputMonitor when it connects and reuses it for every
# flight, so `armed` survived a session: after a race ended, the next Start
# inherited the previous flight's arm latch and the policy took the stick with
# no key pressed. Every live loop now disarms before its first tick.

def test_disarm_drops_the_latch():
    from mountnav.actuation.live_input import LiveInputMonitor
    m = LiveInputMonitor.__new__(LiveInputMonitor)   # no evdev devices needed
    import threading
    m._lock = threading.Lock()
    m._armed = True
    m.disarm()
    assert m.armed is False


def test_every_live_loop_disarms_before_its_first_tick():
    """Checked on the source, because reaching the loop needs a grabber, a
    monitor, an actuator and a policy - and the guarantee is one line in each."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "mountnav"
    for rel in ("actuation/live_session.py", "policy/live.py", "policy/live_chunked.py"):
        src = (root / rel).read_text()
        assert 'monitor.disarm()' in src, rel
        # before the loop, not inside it
        assert src.index("monitor.disarm()") < src.index("while not _should_stop()"), rel
