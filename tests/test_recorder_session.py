"""mountnav.recorder.session tests (2026-08-16) - the capture->decode->write
loop extracted out of scripts/record.py so scripts/record_ui.py can reuse it
against one persistent grabber. Uses fake Grabber/InputReader (duck-typed -
record_episode only calls .grab()/.sample(), never imports evdev or the
portal backend), no real capture device or display involved.

2026-08-27 additions cover the three things a demonstration recorded today
has to do: run the speed rule alongside the human (with `Action.source`
saying who pressed), bound the episode to the race itself via `in_race`, and
mark the held-LMB ticks that say which frames are a deliberate recovery. The
telemetry stream is scripted by monkeypatching `session.decode_strip`, so
none of it depends on rendering a real pixel strip."""
from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, replace

import numpy as np
import pytest

from mountnav import fields as F
from mountnav.actuation.speed_control import SpeedControlConfig, SpeedController
from mountnav.recorder.session import IN_RACE_STOP_TICKS, record_episode
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Telemetry
from mountnav.telemetry.decoder import DecodedStrip

FRAME_SHAPE = (20, 30, 3)  # taller than fields.BLOCK_PX=8, no real telemetry strip

TELEM = Telemetry(
    x=0.0, y=0.0, facing=0.0, glide_speed=60.0, ground_speed=0.0, charges=5.0,
    is_gliding=True, can_glide=True, is_flying=True, is_falling=False,
    in_race=False, race_starting=False, race_time=0.0, ring_index=0,
    game_time=0.0,
)


@dataclass
class _FakeSample:
    dyaw: float = 0.0
    dpitch: float = 0.0
    ability: str = "none"
    mouse_left: bool = False
    mouse_right: bool = True
    keys_held: tuple = ()


class _FakeGrabber:
    """Every grab() returns a fresh, distinct timestamp - never triggers the
    "no new frame yet" skip branch, so one grab() call == one written tick."""

    def __init__(self) -> None:
        self._t = 0.0

    def grab(self):
        self._t += 1.0
        image = np.zeros(FRAME_SHAPE, dtype=np.uint8)
        return image, self._t


class _FakeInputReader:
    def sample(self) -> _FakeSample:
        return _FakeSample()


class _ScriptedInputReader:
    """One `_FakeSample` per tick, then `none` forever - the human's presses,
    and optionally their LMB hold (the takeover marker)."""

    def __init__(self, abilities: list[str] | None = None,
                 lmb: list[bool] | None = None) -> None:
        self._abilities = list(abilities or [])
        self._lmb = list(lmb or [])

    def sample(self) -> _FakeSample:
        ability = self._abilities.pop(0) if self._abilities else "none"
        held = self._lmb.pop(0) if self._lmb else False
        return _FakeSample(ability=ability, mouse_left=held)


class _FakeActuator:
    """Only what the loop uses: `press_ability` + `close`. Records the whole
    call sequence so "called every tick, firing or not" is checkable."""

    def __init__(self) -> None:
        self.presses: list[str] = []
        self.closed = False

    def press_ability(self, name: str) -> bool:
        self.presses.append(name)
        return name != "none"

    def close(self) -> None:
        self.closed = True


class _SpyController:
    """Stands in for `SpeedController`: fires on the scripted ticks and counts
    its own calls, so "exactly once per tick" is a test rather than a hope."""

    class _State:
        reason = "test"

    def __init__(self, script: list[str | None], config=None) -> None:
        self._script = list(script)
        self.config = config or SpeedControlConfig()
        self.state = self._State()
        self.calls = 0

    def decide(self, t, telem):
        self.calls += 1
        return self._script.pop(0) if self._script else None

    def reset(self) -> None:
        pass


def _script_decode(monkeypatch, telems: list[Telemetry | None]):
    """Feed `record_episode` a scripted telemetry stream. The last entry
    repeats forever, so a test only has to write the interesting prefix."""
    seq = {"n": 0}

    def fake_decode(_image):
        i = min(seq["n"], len(telems) - 1)
        seq["n"] += 1
        telem = telems[i]
        return None if telem is None else DecodedStrip(seq=seq["n"], telem=telem)

    monkeypatch.setattr("mountnav.recorder.session.decode_strip", fake_decode)


def _in_race(flag: bool) -> Telemetry:
    return replace(TELEM, in_race=flag)


def _manifest_extra(**overrides) -> dict:
    base = {"course": "test_course", "mount": "test_mount", "fov": 90.0,
            "addon_version": "1.0", "git_sha": "deadbeef", "backend": "portal"}
    return {**base, **overrides}


def test_stop_event_ends_the_loop_at_an_exact_frame_count(tmp_path):
    stop_event = threading.Event()
    counts = []

    def on_tick(n_written, _elapsed_s):
        counts.append(n_written)
        if n_written == 5:
            stop_event.set()

    manifest = record_episode(
        _FakeGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
        stop_event=stop_event, on_tick=on_tick, in_race_gate=False,
    )

    assert counts == [1, 2, 3, 4, 5]
    assert manifest["n_frames"] == 5


def test_manifest_carries_extra_fields_and_writer_stats(tmp_path):
    stop_event = threading.Event()

    def on_tick(n_written, _elapsed_s):
        if n_written == 3:
            stop_event.set()

    manifest = record_episode(
        _FakeGrabber(), _FakeInputReader(), tmp_path / "out",
        _manifest_extra(course="crystalsong", mount="Windborne Velocity"),
        stop_event=stop_event, on_tick=on_tick, in_race_gate=False,
    )

    assert manifest["course"] == "crystalsong"
    assert manifest["mount"] == "Windborne Velocity"
    # cropped by fields.BLOCK_PX rows before storage, same as scripts/record.py
    assert manifest["resolution"] == [FRAME_SHAPE[1], FRAME_SHAPE[0] - F.BLOCK_PX]
    assert manifest["n_frames"] == 3
    assert "decode_failures" in manifest and "dropped_tick_fraction" in manifest


def test_raises_on_nonempty_out_dir(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "already_here.txt").write_text("x")

    class _GrabberThatMustNotBeCalled:
        def grab(self):
            raise AssertionError("grab() should never be called - the out_dir check must run first")

    with pytest.raises(FileExistsError):
        record_episode(_GrabberThatMustNotBeCalled(), _FakeInputReader(), out,
                        _manifest_extra(), stop_event=threading.Event(),
                        in_race_gate=False)


def test_raises_when_stopped_before_first_frame(tmp_path):
    stop_event = threading.Event()
    stop_event.set()  # already stopped - loop body never runs

    with pytest.raises(RuntimeError, match="no frames captured"):
        record_episode(_FakeGrabber(), _FakeInputReader(), tmp_path / "out",
                        _manifest_extra(), stop_event=stop_event, in_race_gate=False)


# -- the speed rule riding along (2026-08-27) -----------------------------


class _LimitedGrabber(_FakeGrabber):
    """`_FakeGrabber` that fails loudly instead of hanging the suite if a gate
    test's loop never reaches its stop condition."""

    def __init__(self, max_grabs: int = 200) -> None:
        super().__init__()
        self._left = max_grabs

    def grab(self):
        self._left -= 1
        if self._left < 0:
            raise AssertionError("record_episode never stopped")
        return super().grab()


def test_rule_presses_and_human_presses_are_separable_by_action_source(tmp_path, monkeypatch):
    """The whole point of recording with the rule on: an episode must still
    answer "who pressed this", the question a training set built from these
    flights has to ask."""
    _script_decode(monkeypatch, [_in_race(True)])
    stop_event = threading.Event()

    def on_tick(n_written, _elapsed_s):
        if n_written == 5:
            stop_event.set()

    # tick 2 is the collision: the rule fires `surge` while the human presses
    # `ascent`, so the rule wins that tick and the human's is carried forward.
    controller = _SpyController([None, "surge", None, None, None])
    human = _ScriptedInputReader(["none", "ascent", "none", "whirl", "none"])
    actuator = _FakeActuator()

    record_episode(
        _LimitedGrabber(), human, tmp_path / "out", _manifest_extra(),
        stop_event=stop_event, on_tick=on_tick, in_race_gate=False,
        speed_controller=controller, actuator=actuator,
    )

    _manifest, _frames, ticks = read_episode(tmp_path / "out")
    assert [(t.action.ability, t.action.source) for t in ticks] == [
        ("none", "human"),
        ("surge", "speed_rule"),   # the rule wins the tick it fired on
        ("ascent", "human"),       # the human's collided press, one tick later
        ("whirl", "human"),
        ("none", "human"),
    ]
    # exactly once per tick - `decide` keeps timers, so twice corrupts them
    assert controller.calls == 5
    # every tick, firing or not: that is how the deferred release lands, and
    # the teardown adds one final no-op so no key is left held down.
    assert actuator.presses == ["none", "surge", "none", "none", "none", "none"]
    assert actuator.closed


def test_manifest_carries_the_whole_speed_config(tmp_path, monkeypatch):
    """`asdict`, never a hand-listed subset: flights either side of a threshold
    change must not be separable only by file timestamp."""
    _script_decode(monkeypatch, [_in_race(True)])
    stop_event = threading.Event()
    config = SpeedControlConfig(slow_speed=12.5, cooldown_s=9.0)
    controller = SpeedController(config)

    manifest = record_episode(
        _LimitedGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
        stop_event=stop_event, in_race_gate=False,
        on_tick=lambda n, _e: stop_event.set() if n == 2 else None,
        speed_controller=controller, actuator=_FakeActuator(),
    )

    assert manifest["speed_rule"] is True
    assert manifest["speed_config"] == asdict(config)
    # every knob, not just the two this test changed - a new field must not be
    # forgettable
    assert set(manifest["speed_config"]) == set(asdict(SpeedControlConfig()))
    # and it survives to disk, which is where the provenance question is asked
    on_disk, _frames, _ticks = read_episode(tmp_path / "out")
    assert on_disk["speed_config"]["slow_speed"] == 12.5


def test_manifest_says_so_when_the_rule_was_off(tmp_path):
    stop_event = threading.Event()
    manifest = record_episode(
        _LimitedGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
        stop_event=stop_event, in_race_gate=False,
        on_tick=lambda n, _e: stop_event.set() if n == 2 else None,
    )
    assert manifest["speed_rule"] is False
    assert manifest["speed_config"] is None


# -- the in_race gate (2026-08-27) ----------------------------------------


def test_recording_starts_on_the_in_race_rising_edge(tmp_path, monkeypatch):
    _script_decode(monkeypatch, [_in_race(False)] * 3 + [_in_race(True)])
    stop_event = threading.Event()

    manifest = record_episode(
        _LimitedGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
        stop_event=stop_event,
        on_tick=lambda n, _e: stop_event.set() if n == 4 else None,
    )

    assert manifest["n_frames"] == 4
    _m, _frames, ticks = read_episode(tmp_path / "out")
    # the pre-race ticks are not in the episode at all
    assert all(t.telem.in_race for t in ticks)


def test_never_stops_before_the_first_in_race_tick(tmp_path, monkeypatch):
    """The falling edge must not fire off the initial, never-started state -
    otherwise the gate ends the episode before the race begins."""
    _script_decode(monkeypatch, [_in_race(False)])
    stop_event = threading.Event()

    class _StopsItself(_FakeGrabber):
        """Ends the wait from the outside, since a gate that never opens
        produces no `on_tick` to hang a stop condition on."""

        def __init__(self) -> None:
            super().__init__()
            self._n = 0

        def grab(self):
            self._n += 1
            if self._n > IN_RACE_STOP_TICKS * 4:
                stop_event.set()
            return super().grab()

    with pytest.raises(RuntimeError, match="no frames captured"):
        record_episode(
            _StopsItself(), _FakeInputReader(), tmp_path / "out",
            _manifest_extra(), stop_event=stop_event,
        )


def test_recording_stops_on_the_in_race_falling_edge(tmp_path, monkeypatch):
    _script_decode(monkeypatch, [_in_race(True)] * 3 + [_in_race(False)] * 20)

    manifest = record_episode(
        _LimitedGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
    )

    # 3 in-race ticks plus the debounce window that had to elapse before the
    # end was believed - the loop breaks on the tick that reaches the count,
    # so IN_RACE_STOP_TICKS - 1 out-of-race ticks are written first (~0.09s at
    # the measured ~47fps).
    assert manifest["n_frames"] == 3 + IN_RACE_STOP_TICKS - 1
    # finalised exactly as a manual Stop does
    on_disk, frames, ticks = read_episode(tmp_path / "out")
    assert on_disk["n_frames"] == len(ticks) == frames.shape[0]


def test_a_dropped_telemetry_decode_does_not_stop_a_recording(tmp_path, monkeypatch):
    """`telem=None` is no information (the decoder degrades rather than
    raising), never a False - a single dropped frame must not end a good run."""
    _script_decode(monkeypatch,
                   [_in_race(True)] + [None] * (IN_RACE_STOP_TICKS * 3) + [_in_race(True)])
    stop_event = threading.Event()

    manifest = record_episode(
        _LimitedGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
        stop_event=stop_event,
        on_tick=lambda n, _e: stop_event.set() if n == IN_RACE_STOP_TICKS * 3 else None,
    )

    # it recorded straight through the blackout instead of finalising in it
    assert manifest["n_frames"] == IN_RACE_STOP_TICKS * 3


def test_a_single_out_of_race_blip_does_not_stop_a_recording(tmp_path, monkeypatch):
    _script_decode(monkeypatch, [_in_race(True), _in_race(False), _in_race(True)])
    stop_event = threading.Event()

    manifest = record_episode(
        _LimitedGrabber(), _FakeInputReader(), tmp_path / "out", _manifest_extra(),
        stop_event=stop_event,
        on_tick=lambda n, _e: stop_event.set() if n == 12 else None,
    )

    assert manifest["n_frames"] == 12


# -- the held-LMB takeover marker (2026-08-27) ----------------------------


def test_a_held_lmb_tick_is_marked_and_round_trips(tmp_path, monkeypatch):
    """The marker that makes a `clean-bad` run usable: which frames are the
    deliberate recovery, as opposed to the flight into the mistake."""
    _script_decode(monkeypatch, [_in_race(True)])
    stop_event = threading.Event()
    human = _ScriptedInputReader(lmb=[False, True, True, False])

    record_episode(
        _LimitedGrabber(), human, tmp_path / "out", _manifest_extra(),
        stop_event=stop_event, in_race_gate=False,
        on_tick=lambda n, _e: stop_event.set() if n == 4 else None,
    )

    _m, _frames, ticks = read_episode(tmp_path / "out")
    assert [t.action.mouse_left for t in ticks] == [False, True, True, False]
    # the same (state, mouse_left) pair `policy.live_chunked` writes for the
    # same gesture, so one downstream filter covers both kinds of episode
    assert [t.action.state for t in ticks] == [
        "VISIBLE", "TAKEOVER", "TAKEOVER", "VISIBLE"]


def test_the_speed_rule_keeps_running_while_lmb_is_held(tmp_path, monkeypatch):
    """**Deliberately the opposite of `run_chunked_policy_control`**, where a
    takeover pauses the controller. Nothing is suspended during a recording -
    the human is always the pilot and LMB is a marker, not a mode - so the rule
    must still decide and still press with LMB down."""
    _script_decode(monkeypatch, [_in_race(True)])
    stop_event = threading.Event()
    controller = _SpyController([None, "surge", "ascent", None])
    actuator = _FakeActuator()
    # LMB held for the whole run, including the ticks the rule fires on
    human = _ScriptedInputReader(lmb=[True] * 4)

    record_episode(
        _LimitedGrabber(), human, tmp_path / "out", _manifest_extra(),
        stop_event=stop_event, in_race_gate=False,
        on_tick=lambda n, _e: stop_event.set() if n == 4 else None,
        speed_controller=controller, actuator=actuator,
    )

    assert controller.calls == 4                     # consulted on every held tick
    assert actuator.presses[:4] == ["none", "surge", "ascent", "none"]
    _m, _frames, ticks = read_episode(tmp_path / "out")
    # and the two axes stay independent: `source` says who pressed the
    # ability, `mouse_left`/`state` mark the human's grab
    assert [(t.action.source, t.action.mouse_left) for t in ticks] == [
        ("human", True), ("speed_rule", True), ("speed_rule", True), ("human", True)]
    assert all(t.action.state == "TAKEOVER" for t in ticks)


def test_git_sha_marks_a_dirty_tree(monkeypatch):
    # A bare sha from a dirty tree names a commit that does not contain the
    # code that ran - g6_baseline recorded one (2026-09-10).
    import subprocess
    from mountnav.recorder import session

    def fake_output(cmd, **kw):
        return b"abc123\n"

    class _R:
        def __init__(self, out): self.stdout = out

    monkeypatch.setattr(session.subprocess, "check_output", fake_output)
    monkeypatch.setattr(session.subprocess, "run", lambda *a, **k: _R(" M src/x.py\n"))
    assert session.git_sha() == "abc123+dirty"
    monkeypatch.setattr(session.subprocess, "run", lambda *a, **k: _R(""))
    assert session.git_sha() == "abc123"
