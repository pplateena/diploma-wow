"""The live speed-test loop (`mountnav.actuation.speed_session`).

The mode's whole claim is a negative one - no detector, no steering, and no
key while disarmed - so that is what these test. The rule itself is tested
in `test_speed_control.py`; here the controller is usually a stub that always
fires, because "would the rule fire" is not the question this loop answers.

No display, no evdev, no game: the grabber, the input monitor and the
actuator are all fakes, and `decode_strip` is patched out (a real one wants a
rendered telemetry strip, which has nothing to do with what runs here).
"""
from __future__ import annotations

import itertools
import threading
from dataclasses import asdict

import numpy as np
import pytest

from mountnav import fields as F
from mountnav.actuation import speed_session
from mountnav.actuation.speed_control import SpeedControlConfig, SpeedController
from mountnav.actuation.speed_session import run_speed_test
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Telemetry

#: Small enough that every tick emits a status line.
EVERY_TICK = 1e-9


class _Decoded:
    def __init__(self, telem, seq=0):
        self.telem, self.seq = telem, seq


class _Telem:
    """Only the fields the loop and the rule read."""

    def __init__(self, glide_speed=60.0, is_gliding=True, is_falling=False,
                 charges=6.0, in_race=True):
        self.glide_speed = glide_speed
        self.is_gliding = is_gliding
        self.is_falling = is_falling
        self.charges = charges
        self.in_race = in_race


class _Grabber:
    """`n` distinct frames, then it sets the stop event - a real grabber never
    stops producing, the loop stops asking."""

    def __init__(self, n, stop_event, t0=100.0, dt=0.02):
        self.n, self.stop_event, self.t0, self.dt = n, stop_event, t0, dt
        self.i = 0
        self.image = np.zeros((4, 4, 3), np.uint8)

    def grab(self):
        if self.i >= self.n:
            # A REPEAT of the last timestamp, so the exhausted grabber cannot
            # smuggle in an (n+1)th tick before the stop is noticed.
            self.stop_event.set()
            return self.image, self.t0 + max(self.n - 1, 0) * self.dt
        t = self.t0 + self.i * self.dt
        self.i += 1
        return self.image, t


class _Monitor:
    """Only the fields the loop reads.

    `armed_seq`, when given, is one value per tick - the F3 toggle scripted
    ahead of time, since the loop samples `armed` exactly once per tick.
    `presses` is one `drain_presses()` result per tick.
    """

    def __init__(self, armed=True, motion=(0.0, 0.0), presses=None,
                 armed_seq=None):
        self._armed = armed
        self._armed_seq = list(armed_seq or [])
        self.motion = motion
        self._presses = list(presses or [])
        self.motion_samples = 0
        self.mouse_left = False
        self.keys_held = ()
        self.mouse_right = True

    @property
    def armed(self):
        if self._armed_seq:
            self._armed = self._armed_seq.pop(0)
        return self._armed

    @armed.setter
    def armed(self, value):
        self._armed = value

    def sample_motion(self):
        self.motion_samples += 1
        return self.motion

    def drain_presses(self):
        return self._presses.pop(0) if self._presses else {}


class _Actuator:
    def __init__(self):
        self.sent = []
        self.pressed = []
        self.closed = False

    def press_ability(self, name):
        self.pressed.append(name)

    def send(self, action):
        self.sent.append(action)

    def close(self):
        self.closed = True


class _AlwaysFires(SpeedController):
    """Fires `ability` on every tick it is consulted, and records the ticks."""

    def __init__(self, ability="surge"):
        super().__init__()
        self.ability = ability
        self.seen = []
        self.resets = 0

    def decide(self, t, telem):
        self.seen.append((t, telem))
        self.state.reason = "stub - always fires"
        return self.ability

    def reset(self):
        super().reset()
        self.resets += 1


@pytest.fixture(autouse=True)
def _no_real_decode(monkeypatch):
    monkeypatch.setattr(speed_session, "decode_strip",
                        lambda image: _Decoded(_Telem()))


def _run(monitor, controller, actuator, n=5, status_interval_s=0.0):
    stop = threading.Event()
    logs: list[str] = []
    status: list[dict] = []
    run_speed_test(_Grabber(n, stop), monitor, controller, actuator,
                   stop_event=stop, status_interval_s=status_interval_s,
                   on_status=status.append, on_log=logs.append)
    return logs, status


def test_a_disarmed_session_never_presses_a_key():
    """The safety property. The controller is not even consulted - a decision
    taken while disarmed would burn its cooldown for a press that never
    happened."""
    ctl = _AlwaysFires()
    act = _Actuator()
    logs, _ = _run(_Monitor(armed=False), ctl, act)
    assert ctl.seen == []
    assert set(act.pressed) == {"none"}          # no-ops only, so releases land
    assert not any("PRESS" in m for m in logs)


def test_an_armed_session_presses_what_the_rule_returns():
    ctl = _AlwaysFires("ascent")
    act = _Actuator()
    logs, _ = _run(_Monitor(armed=True), ctl, act, n=3)
    assert act.pressed[:3] == ["ascent", "ascent", "ascent"]
    assert len(ctl.seen) == 3
    assert sum("PRESS ascent" in m for m in logs) == 3


def test_nothing_is_ever_steered():
    """No detector, no tracker, no pursuit - and therefore no command. Every
    Action carries zeros, and never the ability (`send` honours
    `action.ability`, so putting it there would double every press)."""
    act = _Actuator()
    _run(_Monitor(armed=True), _AlwaysFires(), act, n=4)
    assert len(act.sent) == 4
    for a in act.sent:
        assert (a.dyaw, a.dpitch) == (0.0, 0.0)
        assert a.ability == "none"


def test_the_actuator_is_called_every_tick_so_a_release_can_land():
    """`press_ability` is non-blocking: the release is serviced on a later
    call, so a loop that only called it when firing would leave a key down
    until the next press - which could be never."""
    ctl = SpeedController()              # the real rule; steady flight fires nothing
    act = _Actuator()
    _run(_Monitor(armed=True), ctl, act, n=6)
    assert act.pressed == ["none"] * 7   # 6 ticks + the teardown release


def test_a_repeated_capture_timestamp_is_not_a_tick():
    """A frozen screen-cast returns the same frame forever; ticking on it
    would feed the rule duplicate telemetry at a made-up rate."""
    stop = threading.Event()

    class Frozen(_Grabber):
        def grab(self):
            self.i += 1
            if self.i > 20:
                self.stop_event.set()
            return self.image, self.t0          # always the same timestamp

    ctl = _AlwaysFires()
    act = _Actuator()
    run_speed_test(Frozen(0, stop), _Monitor(armed=True), ctl, act,
                   stop_event=stop, status_interval_s=0.0)
    assert len(ctl.seen) == 1                   # the first frame only
    assert len(act.sent) == 1


def test_arming_resets_the_controller():
    """Timers stamped before a disarmed gap describe a flight that was not
    being controlled - the first armed tick must start clean."""
    monitor = _Monitor(armed=False)
    ctl = _AlwaysFires()

    class Arming(_Grabber):
        def grab(self):
            out = super().grab()
            monitor.armed = True
            return out

    stop = threading.Event()
    run_speed_test(Arming(3, stop), monitor, ctl, _Actuator(),
                   stop_event=stop, status_interval_s=0.0)
    assert ctl.resets == 1


class _NoPressActuator:
    """An actuator predating `press_ability` — `send`/`close` only."""

    def __init__(self):
        self.sent = []

    def send(self, action):
        self.sent.append(action)

    def close(self):
        pass


def test_an_actuator_without_press_ability_still_runs():
    """The mode must degrade to logging the press rather than raising. This
    used to be asserted against `LoggingActuator`, which has since GROWN a
    `press_ability` — a dry run of the speed rule wants to record what would
    have been injected. So the degradation path needs a stub that genuinely
    lacks the method, or the test passes for the wrong reason.
    """
    act = _NoPressActuator()
    logs, _ = _run(_Monitor(armed=True), _AlwaysFires(), act, n=2)
    presses = [m for m in logs if "PRESS surge" in m]
    assert len(presses) == 2
    assert all("NOT injected" in m for m in presses)
    assert any("has no press_ability" in m for m in logs)
    assert len(act.sent) == 2


def test_the_dry_run_actuator_records_what_would_have_been_injected():
    from mountnav.actuation.logging import LoggingActuator

    act = LoggingActuator()
    logs, _ = _run(_Monitor(armed=True), _AlwaysFires(), act, n=2)
    assert [name for name, _ in act.abilities] == ["surge", "surge"]
    assert not any("NOT injected" in m for m in logs)
    # every Action still carries ability="none" — the press path is
    # press_ability, so nothing is double-counted through send()
    assert {a.ability for a in act.sent} == {"none"}


def test_an_unknown_ability_is_refused_not_injected():
    act = _Actuator()
    logs, _ = _run(_Monitor(armed=True), _AlwaysFires("teleport"), act, n=2)
    assert set(act.pressed) == {"none"}
    assert any("unknown ability" in m for m in logs)


def test_the_status_line_carries_the_rules_reason_and_its_inputs():
    act = _Actuator()
    _, status = _run(_Monitor(armed=True), _AlwaysFires(), act, n=4,
                     status_interval_s=EVERY_TICK)
    assert status, "no status was reported"
    s = status[-1]
    assert s["armed"] is True
    assert s["speed"] == 60.0
    assert s["grounded"] is False                # is_gliding -> not grounded
    assert s["in_race"] is True
    assert s["reason"] == "stub - always fires"
    assert s["last_ability"] == "surge"
    assert s["counts"]["surge"] >= 1
    assert s["since_last_s"] >= 0.0
    assert s["hz"] > 0.0


def test_a_disarmed_status_line_says_how_to_arm():
    _, status = _run(_Monitor(armed=False), _AlwaysFires(), _Actuator(), n=2,
                     status_interval_s=EVERY_TICK)
    assert "F3" in status[-1]["reason"]
    assert status[-1]["armed"] is False


def test_a_failed_decode_is_a_tick_with_no_telemetry_not_a_crash(monkeypatch):
    """Every module in the online loop degrades rather than raising."""
    monkeypatch.setattr(speed_session, "decode_strip", lambda image: None)
    act = _Actuator()
    _, status = _run(_Monitor(armed=True), SpeedController(), act, n=3,
                     status_interval_s=EVERY_TICK)
    assert act.closed is True
    assert status[-1]["speed"] is None
    assert status[-1]["reason"] == "no telemetry"


def test_the_session_always_releases_and_closes():
    act = _Actuator()
    _run(_Monitor(armed=True), _AlwaysFires(), act, n=3)
    assert act.pressed[-1] == "none"             # nothing left held down
    assert act.closed is True


def test_a_grabber_that_explodes_still_releases_and_closes():
    class Broken:
        def grab(self):
            raise RuntimeError("portal died")

    act = _Actuator()
    with pytest.raises(RuntimeError):
        run_speed_test(Broken(), _Monitor(armed=True), _AlwaysFires(), act,
                       stop_event=threading.Event(), status_interval_s=0.0)
    assert act.pressed == ["none"]
    assert act.closed is True


# ---------------------------------------------------------------------------
# recording (2026-08-27)
#
# The mode used to write nothing, so the human's own flying with the rule
# active - the clean demonstration data the next policy generation wants -
# was thrown away. These test the episode it now writes: the format every
# other recording path uses, and, crucially, that a recorded press can be
# attributed to whoever made it.
# ---------------------------------------------------------------------------

def _telemetry(**kw):
    """A REAL `Telemetry`, not the `_Telem` stub above: `EpisodeWriter` puts
    the tick through `dataclasses.asdict` + `json.dumps`, which a stub does
    not survive."""
    base = dict(x=1.0, y=2.0, facing=90.0, glide_speed=60.0, ground_speed=0.0,
                charges=6.0, is_gliding=True, can_glide=True, is_flying=True,
                is_falling=False, in_race=True, race_starting=False,
                race_time=12.0, ring_index=3, game_time=99.0)
    return Telemetry(**{**base, **kw})


def _patch_decode(monkeypatch):
    """Explicitly, inside each test rather than as a fixture: it has to land
    AFTER the autouse `_no_real_decode` above, not race it."""
    counter = itertools.count()
    monkeypatch.setattr(speed_session, "decode_strip",
                        lambda image: _Decoded(_telemetry(), next(counter)))


class _RecGrabber(_Grabber):
    """Frames tall enough to survive the telemetry-strip crop, each one
    distinct so a round trip can prove the right pixels landed in the right
    tick."""

    HEIGHT = F.BLOCK_PX + 4

    def grab(self):
        _, t = super().grab()
        self.image = np.full((self.HEIGHT, 4, 3), min(self.i, 250), np.uint8)
        return self.image, t


class _FiresOnTicks(SpeedController):
    """Fires on the given tick indices (0-based, counting only the ticks it is
    consulted on), nothing on the rest."""

    def __init__(self, ticks, ability="surge", config=None):
        super().__init__(config)
        self.ticks, self.ability, self.i = set(ticks), ability, 0

    def decide(self, t, telem):
        i, self.i = self.i, self.i + 1
        self.state.reason = "stub"
        return self.ability if i in self.ticks else None


def _record(tmp_path, monitor, controller, n=4, **kw):
    stop = threading.Event()
    logs: list[str] = []
    actuator = _Actuator()
    manifest = run_speed_test(
        _RecGrabber(n, stop), monitor, controller, actuator,
        record_dir=tmp_path / "ep", stop_event=stop, status_interval_s=0.0,
        on_log=logs.append, **kw)
    return manifest, logs, actuator


def test_a_recorded_speed_test_round_trips_through_read_episode(tmp_path, monkeypatch):
    """The whole point: these flights are training data now, so they have to
    come back out in the same format every other recording path writes."""
    _patch_decode(monkeypatch)
    monitor = _Monitor(armed=True, motion=(3.0, -1.5))
    manifest, _, _ = _record(tmp_path, monitor, _FiresOnTicks([]), n=4)

    man, frames, ticks = read_episode(tmp_path / "ep")
    assert man == manifest                      # the returned one IS the written one
    assert man["n_frames"] == len(ticks) == 4
    assert frames.shape == (4, _RecGrabber.HEIGHT - F.BLOCK_PX, 4, 3)
    assert [int(f[0, 0, 0]) for f in frames] == [1, 2, 3, 4]
    assert [t.seq for t in ticks] == [0, 1, 2, 3]
    for t in ticks:
        assert t.telem is not None and t.telem.glide_speed == 60.0
        # No detector ran, so there is nothing to claim it did.
        assert t.perception is None and t.target is None
        # The HUMAN is the pilot here: raw sample_motion counts, which is
        # what the chunk-target math expects per tick.
        assert (t.action.dyaw, t.action.dpitch) == (3.0, -1.5)
        assert t.action.state == "SPEED_TEST"
    assert monitor.motion_samples == 4


def test_the_rules_presses_and_the_humans_are_told_apart_by_source(tmp_path, monkeypatch):
    """Both actors press ability keys in this mode and both are real. A
    recording that cannot say which was which is not usable for training."""
    _patch_decode(monkeypatch)
    monitor = _Monitor(armed=True, presses=[{}, {"2": 1}, {}, {"3": 1}])
    manifest, _, _ = _record(tmp_path, monitor, _FiresOnTicks([0, 2]), n=4)

    _, _, ticks = read_episode(tmp_path / "ep")
    assert [t.action.source for t in ticks] == [
        "speed_rule", "human", "speed_rule", "human"]
    assert [t.action.ability for t in ticks] == [
        "surge", "ascent", "surge", "whirl"]
    assert manifest["n_frames"] == 4


def test_a_human_press_sharing_a_tick_with_the_rules_is_deferred_not_dropped(tmp_path, monkeypatch):
    """`Action.ability` is one edge per tick, so when both fire the rule wins
    the tick and the human's press moves to the next one - a tick of skew
    rather than a lost press."""
    _patch_decode(monkeypatch)
    monitor = _Monitor(armed=True, presses=[{"1": 1}, {}, {}])
    _record(tmp_path, monitor, _FiresOnTicks([0], ability="ascent"), n=3)

    _, _, ticks = read_episode(tmp_path / "ep")
    assert [(t.action.source, t.action.ability) for t in ticks] == [
        ("speed_rule", "ascent"), ("human", "surge"), ("human", "none")]


def test_the_manifest_carries_the_whole_rule_config(tmp_path, monkeypatch):
    """2026-08-27: the manifest said `speed_rule: true` and nothing about what
    the rule WAS, so two flights either side of a threshold change were
    separable only by file timestamp. `asdict` of the real config, so a new
    knob cannot be forgotten the way a hand-written list would."""
    _patch_decode(monkeypatch)
    config = SpeedControlConfig(slow_speed=31.0, slow_rearm_s=3.0,
                                fall_speed=17.5, escalate_after=4,
                                recharge_below=None, min_charges=1.0,
                                require_in_race=False)
    manifest, _, _ = _record(tmp_path, _Monitor(armed=True),
                             _FiresOnTicks([], config=config), n=2,
                             record_manifest_extra={"dry_run": True,
                                                    "backend": "portal"})

    man, _, _ = read_episode(tmp_path / "ep")
    assert man["kind"] == "speed_test" and man["speed_rule"] is True
    assert man["dry_run"] is True and man["backend"] == "portal"
    assert man["speed_config"] == asdict(config)
    for field in ("slow_rearm_s", "min_charges", "recharge_below", "fall_speed",
                  "escalate_after", "slow_speed"):
        assert man["speed_config"][field] == getattr(config, field)
    assert manifest is man or manifest["speed_config"] == man["speed_config"]


def test_record_on_arm_records_only_armed_ticks_and_ends_at_the_disarm(tmp_path, monkeypatch):
    """Same contract as the chunked-policy loop: the writer opens on the first
    armed tick and the F3 disarm ends the session, so one recording is one
    flight rather than a flight plus whatever came after it."""
    _patch_decode(monkeypatch)
    monitor = _Monitor(armed_seq=[False, True, True, False, True])
    manifest, logs, _ = _record(tmp_path, monitor, _FiresOnTicks([]), n=5)

    man, frames, ticks = read_episode(tmp_path / "ep")
    assert man["n_frames"] == len(ticks) == 2 == len(frames)
    assert [t.seq for t in ticks] == [1, 2]          # the armed ticks only
    assert any("F3 disarm" in m for m in logs)
    # The disarmed warm-up tick was still DRAINED, so the first recorded tick
    # cannot inherit a pile of counts from before the arm.
    assert monitor.motion_samples == 4               # 4 ticks, then the break
    assert manifest["n_frames"] == 2


def test_record_on_arm_off_records_every_tick(tmp_path, monkeypatch):
    _patch_decode(monkeypatch)
    monitor = _Monitor(armed_seq=[False, False, True])
    manifest, logs, _ = _record(tmp_path, monitor, _FiresOnTicks([]), n=3,
                                record_on_arm=False)

    _, _, ticks = read_episode(tmp_path / "ep")
    assert len(ticks) == 3 and manifest["n_frames"] == 3
    assert not any("F3 disarm" in m for m in logs)
    # Still no press while disarmed - recording changes what is KEPT, never
    # what is injected.
    assert all(t.action.ability == "none" for t in ticks)


def test_without_a_record_dir_nothing_is_written_and_no_manifest_is_returned(tmp_path):
    """The default. Blank record dir = a live check of the rule, exactly as
    the mode behaved before recording existed."""
    stop = threading.Event()
    monitor = _Monitor(armed=True)
    manifest = run_speed_test(_RecGrabber(3, stop), monitor, _AlwaysFires(),
                              _Actuator(), stop_event=stop,
                              status_interval_s=0.0)
    assert manifest is None
    assert list(tmp_path.iterdir()) == []
    # Not even drained: nothing reads the human's input when nothing keeps it.
    assert monitor.motion_samples == 0
