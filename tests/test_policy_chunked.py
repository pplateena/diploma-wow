"""Chunked-execution tests (2026-08-23): the plan is played out over real
time instead of only its first step, a new plan restarts execution at its
head, and an exhausted plan commands zero rather than freezing.

The time-integration core (`chunk_window_degrees`) and the executor are
pure, so they're tested directly; the threaded loop gets one end-to-end
smoke test with fakes."""
from __future__ import annotations

import threading
from time import sleep

import math

import numpy as np
import pytest
import torch

from mountnav.actuation.logging import LoggingActuator
from mountnav.policy.live_chunked import (
    ChunkExecutor, chunk_window_degrees, run_chunked_policy_control,
)

SHAPE = (40, 20, 3)  # tall enough to slice off fields.BLOCK_PX rows


class FakeGrabber:
    """Yields frames in order; sets `stop_event` once exhausted. `pace_s`
    mimics a real capture backend delivering frames at a finite rate —
    without it the control loop drains every frame before the background
    inference thread has a chance to publish its first plan."""

    def __init__(self, frames, stop_event, pace_s: float = 0.0):
        self._frames = frames
        self._i = 0
        self._stop_event = stop_event
        self._pace_s = pace_s

    def grab(self):
        if self._pace_s:
            sleep(self._pace_s)
        image, t = self._frames[self._i]
        self._i += 1
        if self._i >= len(self._frames):
            self._stop_event.set()
        return image, t


class FakeMonitor:
    def __init__(self, motion=(0.0, 0.0), armed=True, mouse_right=True,
                 mouse_left=False):
        self._motion = motion
        self.armed = armed
        self.mouse_right = mouse_right
        self.mouse_left = mouse_left      # held LMB = takeover
        self.keys_held = ()
        self._presses: dict = {}

    def drain_presses(self):
        out, self._presses = self._presses, {}
        return out

    def sample_motion(self):
        return self._motion


def _frames(n):
    return [(np.zeros(SHAPE, dtype=np.uint8), 0.1 * (i + 1)) for i in range(n)]

PLAN = np.array([[1.0, -1.0], [2.0, -2.0], [3.0, -3.0], [4.0, -4.0]], dtype=np.float32)
TICK = 0.1  # plan_tick_s for these tests: each step covers 0.1s


def test_window_covers_exactly_one_step():
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.0, 0.1), [1.0, -1.0])
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.1, 0.2), [2.0, -2.0])


def test_window_splits_and_merges_steps():
    # half of step 0
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.0, 0.05), [0.5, -0.5])
    # second half of step 0 + first half of step 1
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.05, 0.15), [1.5, -1.5])
    # two whole steps at once
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.0, 0.2), [3.0, -3.0])


def test_window_clamps_past_the_plan_end():
    # plan spans 0.4s; asking beyond it contributes nothing extra
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.3, 0.9), [4.0, -4.0])
    np.testing.assert_allclose(chunk_window_degrees(PLAN, TICK, 0.5, 0.9), [0.0, 0.0])


def test_whole_plan_is_delivered_across_ticks_regardless_of_tick_size():
    """Total degrees delivered == the plan's own sum, whether the control
    loop ticks faster or slower than plan_tick_s."""
    for dt in (0.02, 0.1, 0.07, 0.25):
        ex = ChunkExecutor(TICK)
        ex.set_chunk(PLAN)
        total = np.zeros(2)
        for _ in range(int(0.4 / dt) + 2):
            dyaw, dpitch = ex.advance(dt)
            total += np.array([dyaw, dpitch]) * dt  # rate * dt = degrees injected
        np.testing.assert_allclose(total, PLAN.sum(axis=0), atol=1e-6)


def test_executor_advances_through_steps_not_stuck_on_first():
    ex = ChunkExecutor(TICK)
    ex.set_chunk(PLAN)
    rates = [ex.advance(TICK)[0] for _ in range(4)]
    # rate = degrees/dt, and each step covers exactly one dt here
    np.testing.assert_allclose(rates, [1.0 / TICK, 2.0 / TICK, 3.0 / TICK, 4.0 / TICK])


def test_new_plan_restarts_execution_at_its_head():
    ex = ChunkExecutor(TICK)
    ex.set_chunk(PLAN)
    ex.advance(TICK)          # consumed step 0
    ex.advance(TICK)          # consumed step 1
    assert ex.generation == 1
    other = np.array([[9.0, 0.0], [0.0, 0.0]], dtype=np.float32)
    ex.set_chunk(other)       # new plan -> cursor back to 0
    assert ex.generation == 2 and ex.cursor == 0.0
    np.testing.assert_allclose(ex.advance(TICK)[0], 9.0 / TICK)


def test_latency_compensation_skips_elapsed_plan_time():
    ex = ChunkExecutor(TICK)
    ex.set_chunk(PLAN, initial_cursor=0.2)  # 0.2s already elapsed -> start at step 2
    np.testing.assert_allclose(ex.advance(TICK)[0], 3.0 / TICK)


def test_exhausted_plan_commands_zero():
    ex = ChunkExecutor(TICK)
    ex.set_chunk(PLAN)
    for _ in range(4):
        ex.advance(TICK)
    assert ex.exhausted
    assert ex.advance(TICK) == (0.0, 0.0)


def test_no_plan_yet_commands_zero():
    ex = ChunkExecutor(TICK)
    assert ex.advance(TICK) == (0.0, 0.0)
    assert ex.exhausted


class FakeChunkPolicy:
    kind = "frame"
    horizon = 4
    input_hw = (16, 24)

    def __call__(self, x):
        return torch.tensor(PLAN, dtype=torch.float32).unsqueeze(0)


def test_threaded_loop_runs_and_injects():
    """End-to-end smoke: the loop starts its inference thread, adopts a
    plan, injects real commands, and shuts the thread down cleanly."""
    stop_event = threading.Event()
    actuator = LoggingActuator()
    run_chunked_policy_control(
        FakeGrabber(_frames(30), stop_event, pace_s=0.005), FakeMonitor(),
        FakeChunkPolicy(), actuator,
        plan_tick_s=TICK, stop_event=stop_event, status_interval_s=0)
    assert len(actuator.sent) == 30
    assert all(a.state == "POLICY_CHUNKED" for a in actuator.sent)
    # at least one tick actually commanded motion from the adopted plan
    assert any(a.dyaw != 0.0 for a in actuator.sent)


def test_vector_kind_requires_runtime():
    stop_event = threading.Event()

    class VecPolicy(FakeChunkPolicy):
        kind = "vector"

    with pytest.raises(ValueError, match="requires a feature_runtime"):
        run_chunked_policy_control(FakeGrabber(_frames(1), stop_event), FakeMonitor(),
                                   VecPolicy(), LoggingActuator(),
                                   stop_event=stop_event, status_interval_s=0)


# --- temporal ensembling (2026-08-24) --------------------------------------

def test_ensemble_averages_overlapping_plans():
    """Two live plans disagreeing: the output sits between them, weighted
    toward the newer one."""
    from mountnav.policy.live_chunked import EnsembleExecutor

    e = EnsembleExecutor(plan_tick_s=0.02, decay=0.3)
    e.set_chunk(np.array([[10.0, 0.0]] * 4))     # older, after the next insert
    e.set_chunk(np.array([[0.0, 0.0]] * 4))      # newer
    dyaw, _ = e.advance(0.02)
    w_old = math.exp(-0.3)
    expected = (w_old * 10.0) / (1.0 + w_old) / 0.02
    assert dyaw == pytest.approx(expected)
    assert e.n_active == 2


def test_a_single_plan_matches_the_plain_executor():
    """With one plan alive, ensembling must be a no-op - otherwise it would
    silently rescale every command."""
    from mountnav.policy.live_chunked import ChunkExecutor, EnsembleExecutor

    chunk = np.array([[3.0, -1.0], [4.0, 2.0], [0.0, 0.0], [1.0, 1.0]])
    plain, ens = ChunkExecutor(plan_tick_s=0.02), EnsembleExecutor(plan_tick_s=0.02)
    plain.set_chunk(chunk)
    ens.set_chunk(chunk)
    for _ in range(3):
        assert ens.advance(0.015) == pytest.approx(plain.advance(0.015))


def test_exhausted_plans_are_dropped_and_output_goes_to_zero():
    """Never keep acting on a used-up plan (the 2026-08-21 spin-off fix)."""
    from mountnav.policy.live_chunked import EnsembleExecutor

    e = EnsembleExecutor(plan_tick_s=0.02)
    e.set_chunk(np.array([[5.0, 5.0]] * 2))      # spans 0.04s
    e.advance(0.04)
    assert e.advance(0.02) == (0.0, 0.0)
    assert e.exhausted and e.n_active == 0


def test_plan_buffer_is_bounded():
    from mountnav.policy.live_chunked import EnsembleExecutor

    e = EnsembleExecutor(plan_tick_s=0.02, max_plans=3)
    for _ in range(10):
        e.set_chunk(np.array([[1.0, 0.0]] * 8))
    e.advance(0.001)
    assert e.n_active <= 3


def test_chunked_lmb_takeover_suspends_injection_and_records_both(tmp_path):
    """Chunked execution honours the same LMB takeover contract as
    single-step: nothing injected, planning continues, one frame carries the
    prediction and the human's input side by side."""
    import json
    from mountnav.actuation.logging import LoggingActuator
    from mountnav.recorder.writer import read_episode

    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    monitor = FakeMonitor(armed=True, mouse_left=True, motion=(4.0, -6.0))
    actuator = LoggingActuator()
    run_chunked_policy_control(
        FakeGrabber(_frames(12), stop_event, pace_s=0.005), monitor,
        FakeChunkPolicy(), actuator, plan_tick_s=TICK, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    assert all(a.dyaw == 0.0 and a.dpitch == 0.0 for a in actuator.sent)
    _m, _f, ticks = read_episode(record_dir)
    assert all(t.action.source == "human" and t.action.state == "TAKEOVER" for t in ticks)
    rows = [json.loads(l) for l in (record_dir / "policy.jsonl").read_text().splitlines()]
    assert rows and all(r["takeover"] is True for r in rows)
    assert all(r["commanded_deg_s"] == [0.0, 0.0] for r in rows)
    assert all(r["human_counts"] == [4.0, -6.0] for r in rows)


def test_both_executors_expose_the_same_attributes():
    """The recording path reads generation/step_index/cursor/exhausted/chunk
    off whichever executor is active, so a missing one is an AttributeError
    that only fires in the configuration nobody tests: ensemble + recording.
    2026-08-24: `cursor` was missing exactly that way."""
    from mountnav.policy.live_chunked import ChunkExecutor, EnsembleExecutor

    plain, ens = ChunkExecutor(plan_tick_s=TICK), EnsembleExecutor(plan_tick_s=TICK)
    for attr in ("generation", "step_index", "cursor", "exhausted", "chunk",
                 "advance", "set_chunk"):
        assert hasattr(plain, attr), f"ChunkExecutor lacks {attr}"
        assert hasattr(ens, attr), f"EnsembleExecutor lacks {attr}"

    for ex in (plain, ens):
        assert ex.cursor == 0.0
        ex.set_chunk(PLAN)
        ex.advance(TICK)
        assert ex.cursor == pytest.approx(TICK)


def test_ensemble_with_recording_writes_a_sidecar(tmp_path):
    """The configuration that was broken: ensembling ON and recording ON.
    Each is covered separately, their combination was not, and the sidecar
    read an attribute only the plain executor had."""
    import json
    from mountnav.recorder.writer import read_episode

    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    actuator = LoggingActuator()
    run_chunked_policy_control(
        FakeGrabber(_frames(12), stop_event, pace_s=0.005), FakeMonitor(),
        FakeChunkPolicy(), actuator, plan_tick_s=TICK,
        ensemble=True, ensemble_decay=0.3, ensemble_max_plans=4,
        record_dir=record_dir, record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    _m, _f, ticks = read_episode(record_dir)
    assert len(ticks) == 12
    rows = [json.loads(l) for l in (record_dir / "policy.jsonl").read_text().splitlines()]
    assert len(rows) == 12
    assert all("plan_cursor_s" in r and "n_active_plans" in r for r in rows)


def test_a_slow_tick_that_expires_the_new_plan_does_not_crash_recording(tmp_path):
    """A control tick longer than the plan's own span expires the plan on the
    tick it was created, leaving `executor.chunk` None. Recording used to call
    .tolist() on that and die mid-flight - and a frame hitch long enough to do
    it is exactly what a collision or a GPU stall produces (2026-08-24)."""
    import json
    from mountnav.recorder.writer import read_episode

    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    # pace each grab slower than the plan span (4 steps * TICK = 0.4s)
    run_chunked_policy_control(
        FakeGrabber(_frames(6), stop_event, pace_s=0.45), FakeMonitor(),
        FakeChunkPolicy(), LoggingActuator(), plan_tick_s=TICK,
        ensemble=True, ensemble_decay=0.3,
        record_dir=record_dir, record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    _m, _f, ticks = read_episode(record_dir)
    assert len(ticks) == 6
    rows = [json.loads(l) for l in (record_dir / "policy.jsonl").read_text().splitlines()]
    logged = [r for r in rows if "chunk_deg" in r]
    assert logged, "a new plan should still have been logged"
    assert all(r["chunk_deg"] for r in logged)


def test_chunks_never_span_a_time_gap(tmp_path):
    """Extraction is positional, so it assumes consecutive ticks. A compacted
    episode breaks that: surviving frames are adjacent by index and seconds
    apart by clock. A chunk spanning the cut would describe a jump across the
    course as one 8-tick action (2026-08-24)."""
    from mountnav.policy.chunks import extract_chunks
    from mountnav.schemas import Action, Telemetry, Tick

    def tick(seq, t):
        return Tick(seq=seq, t_tick=t,
                    telem=Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=0.0,
                                    ground_speed=0.0, charges=0.0, is_gliding=True,
                                    can_glide=True, is_flying=True, is_falling=False,
                                    in_race=True, race_starting=False, race_time=t,
                                    ring_index=0, game_time=t),
                    perception=None, target=None,
                    action=Action(dyaw=1.0, dpitch=0.0, ability="none", source="human",
                                  state="TAKEOVER", mouse_left=True, mouse_right=True,
                                  keys_held=()), stage_latency_ms={})

    # 12 consecutive ticks, then a 30s jump, then 12 more
    ticks = [tick(i, i * 0.021) for i in range(12)]
    ticks += [tick(100 + i, 30.0 + i * 0.021) for i in range(12)]

    kept = extract_chunks("ep", ticks, horizon=8, stride=1, target_shift=1)
    assert kept, "chunks wholly inside a contiguous run must survive"
    for s in kept:
        span = ticks[s.frame_idx: s.frame_idx + 9]
        assert max(b.t_tick - a.t_tick for a, b in zip(span, span[1:])) < 0.5

    # without the guard the cut-spanning chunks come back
    loose = extract_chunks("ep", ticks, horizon=8, stride=1, target_shift=1,
                           max_gap_s=1e9)
    assert len(loose) > len(kept)


# ---------------------------------------------------------------------------
# the rule-based speed controller riding along with the policy
# ---------------------------------------------------------------------------

class _SpyController:
    """Records every consultation. Fires `ability` on the first armed tick."""

    def __init__(self, ability="surge"):
        self.calls: list[float] = []
        self.resets = 0
        self._ability = ability
        self._fired = False

        class _S:
            reason = "spy"
        self.state = _S()

    def decide(self, t, telem):
        self.calls.append(t)
        if self._fired:
            return None
        self._fired = True
        return self._ability

    def reset(self):
        self.resets += 1
        self._fired = False


def test_the_speed_rule_ability_rides_on_the_action_and_is_injected():
    """One press path, not two: the ability goes on `Action`, so `send()`
    injects it and the same value lands in the recorded tick."""
    from mountnav.actuation.logging import LoggingActuator

    stop_event = threading.Event()
    act = LoggingActuator()
    ctl = _SpyController("ascent")
    run_chunked_policy_control(
        FakeGrabber(_frames(8), stop_event, pace_s=0.005), FakeMonitor(armed=True),
        FakeChunkPolicy(), act, plan_tick_s=TICK, speed_controller=ctl,
        stop_event=stop_event, status_interval_s=0)

    assert ctl.calls, "the rule was never consulted on an armed flight"
    assert [a.ability for a in act.sent].count("ascent") == 1
    assert [n for n, _ in act.abilities] == ["ascent"]


def test_the_speed_rule_is_not_consulted_during_a_takeover():
    """A decision taken while the human flies would burn the cooldown and
    stamp `last_press_t` for a press that never went out — and the human's
    own presses are what gets recorded in that window."""
    from mountnav.actuation.logging import LoggingActuator

    stop_event = threading.Event()
    act = LoggingActuator()
    ctl = _SpyController()
    run_chunked_policy_control(
        FakeGrabber(_frames(8), stop_event, pace_s=0.005),
        FakeMonitor(armed=True, mouse_left=True), FakeChunkPolicy(), act,
        plan_tick_s=TICK, speed_controller=ctl,
        stop_event=stop_event, status_interval_s=0)

    assert ctl.calls == []
    assert act.abilities == []
    assert all(a.ability == "none" for a in act.sent)


def test_the_speed_rule_is_not_consulted_while_disarmed():
    from mountnav.actuation.logging import LoggingActuator

    stop_event = threading.Event()
    act = LoggingActuator()
    ctl = _SpyController()
    run_chunked_policy_control(
        FakeGrabber(_frames(8), stop_event, pace_s=0.005),
        FakeMonitor(armed=False), FakeChunkPolicy(), act,
        plan_tick_s=TICK, speed_controller=ctl,
        stop_event=stop_event, status_interval_s=0)

    assert ctl.calls == []
    assert act.abilities == []


def test_no_controller_means_no_abilities_at_all():
    """The default. A policy flight with no rule attached must behave exactly
    as it did before the rule existed."""
    from mountnav.actuation.logging import LoggingActuator

    stop_event = threading.Event()
    act = LoggingActuator()
    run_chunked_policy_control(
        FakeGrabber(_frames(8), stop_event, pace_s=0.005), FakeMonitor(armed=True),
        FakeChunkPolicy(), act, plan_tick_s=TICK,
        stop_event=stop_event, status_interval_s=0)

    assert all(a.ability == "none" for a in act.sent)
    assert act.abilities == []


def test_a_recording_tells_the_rules_presses_apart_from_the_humans(tmp_path):
    """The provenance claim the cheatsheet makes. Until 2026-08-26 abilities
    were human-only, so `source` was never load-bearing for them; with a rule
    attached, "who pressed this" is only answerable through it. The manifest
    flag matters for the same reason `ensemble_decay` did — a flight you cannot
    tell had a second actor in it cannot be compared to one that did not.
    """
    import json
    from mountnav.actuation.logging import LoggingActuator
    from mountnav.recorder.writer import read_episode

    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    run_chunked_policy_control(
        FakeGrabber(_frames(12), stop_event, pace_s=0.005), FakeMonitor(armed=True),
        FakeChunkPolicy(), LoggingActuator(), plan_tick_s=TICK,
        speed_controller=_SpyController("surge"), record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy", "speed_rule": True},
        stop_event=stop_event, status_interval_s=0)

    manifest = json.loads((record_dir / "manifest.json").read_text())
    assert manifest["speed_rule"] is True

    _m, _f, ticks = read_episode(record_dir)
    fired = [t.action for t in ticks if t.action.ability != "none"]
    assert fired, "the rule's press never reached the recording"
    assert all(a.source == "policy" for a in fired)
    assert [a.ability for a in fired] == ["surge"]


# ---------------------------------------------------------------------------
# the speed rule's LIVE STATE in the policy status line (2026-08-27)
#
# From a flight report: "by the 50% mark speed control seemed to fell off ...
# need active live metrics on ruling state in ui control". The rule was
# observable only in the standalone speed-test mode, so during a real flight
# the operator could feel it stop helping and had no way to see it. The state
# that actually costs a flight is SLOW being un-armed - the rescue rule unable
# to fire at all - which is what these pin down.
# ---------------------------------------------------------------------------

class _Telem:
    """Only the fields the rule and the status snapshot read."""

    def __init__(self, glide_speed=60.0, is_gliding=True, is_falling=False,
                 charges=6.0, in_race=True):
        self.glide_speed = glide_speed
        self.is_gliding = is_gliding
        self.is_falling = is_falling
        self.charges = charges
        self.in_race = in_race


def test_reporting_never_advances_the_rules_own_timers():
    """THE constraint. The loop calls `decide` exactly once per tick; a second
    call from the reporting path would stamp `last_press_t` and burn the
    cooldown for a press that never went out."""
    from copy import deepcopy
    from mountnav.actuation.speed_control import SpeedController
    from mountnav.policy.live_chunked import speed_rule_status

    c = SpeedController()
    c.decide(0.0, _Telem(glide_speed=60.0))
    before = deepcopy(c.state.__dict__)
    for _ in range(3):
        speed_rule_status(c, _Telem(), t=1.0, armed=True, takeover=False,
                          last_ability=None, since_last_s=None, counts={})
    after = c.state.__dict__
    assert {k: v for k, v in after.items() if k != "speeds"} == \
           {k: v for k, v in before.items() if k != "speeds"}
    assert list(after["speeds"]) == list(before["speeds"])


def test_an_unarmed_slow_is_reported_with_how_long_it_has_been_off():
    """The measured failure: on `g3_pass_split_h4_wild` the mount spent 46.0s
    (41.2% of the flight) airborne below 35 with the rescue rule switched off.
    Nothing on screen said so."""
    from mountnav.actuation.speed_control import SpeedController
    from mountnav.policy.live_chunked import speed_rule_status

    c = SpeedController()
    assert c.decide(0.0, _Telem(glide_speed=30.0)) == "surge"   # SLOW fires
    assert c.state.slow_armed is False                          # ... and un-arms

    s = speed_rule_status(c, _Telem(glide_speed=31.0), t=5.0, armed=True,
                          takeover=False, last_ability="surge",
                          since_last_s=5.0, counts={"surge": 1})
    assert s["slow_armed"] is False
    assert s["slow_off_s"] == pytest.approx(5.0)
    assert s["slow_rearm_s"] == c.config.slow_rearm_s
    assert s["speed"] == pytest.approx(31.0) and s["grounded"] is False


def test_a_rearmed_slow_reports_no_off_stretch():
    from mountnav.actuation.speed_control import SpeedController
    from mountnav.policy.live_chunked import speed_rule_status

    c = SpeedController()
    c.decide(0.0, _Telem(glide_speed=30.0))
    c.decide(9.0, _Telem(glide_speed=60.0))        # past slow_clear_speed
    assert c.state.slow_armed is True
    s = speed_rule_status(c, _Telem(glide_speed=60.0), t=9.0, armed=True,
                          takeover=False, last_ability="surge",
                          since_last_s=9.0, counts={"surge": 1})
    assert s["slow_armed"] is True and s["slow_off_s"] is None


def test_the_snapshot_carries_the_rules_own_reason():
    """`state.reason` is the whole diagnostic value - it says why a tick did
    or did not fire."""
    from mountnav.actuation.speed_control import SpeedController
    from mountnav.policy.live_chunked import speed_rule_status

    c = SpeedController()
    c.decide(0.0, _Telem(glide_speed=60.0))
    assert c.state.reason == "nothing to do"
    s = speed_rule_status(c, _Telem(), t=0.0, armed=True, takeover=False,
                          last_ability=None, since_last_s=None, counts={})
    assert s["reason"] == "nothing to do"


@pytest.mark.parametrize("armed,takeover,expected", [
    (False, False, "disarmed - press F3 in-game to arm"),
    (True, True, "takeover - rule paused"),
])
def test_a_stale_reason_is_never_shown_as_live(armed, takeover, expected):
    """The rule is consulted only while the agent flies, so `state.reason`
    from minutes ago must not be presented as this tick's decision."""
    from mountnav.actuation.speed_control import SpeedController
    from mountnav.policy.live_chunked import speed_rule_status

    c = SpeedController()
    c.decide(0.0, _Telem(glide_speed=60.0))
    s = speed_rule_status(c, _Telem(), t=1.0, armed=armed, takeover=takeover,
                          last_ability=None, since_last_s=None, counts={})
    assert s["reason"] == expected


def test_the_snapshot_survives_a_controller_without_the_fields():
    """Reporting must never be able to kill a flight: every read is a
    `getattr` with a default."""
    from mountnav.policy.live_chunked import speed_rule_status

    s = speed_rule_status(object(), None, t=1.0, armed=True, takeover=False,
                          last_ability=None, since_last_s=None, counts={})
    assert s["speed"] is None and s["grounded"] is None
    assert s["slow_armed"] is True and s["slow_off_s"] is None


def _statuses(controller, n=8, **kw):
    from mountnav.actuation.logging import LoggingActuator

    stop_event = threading.Event()
    out: list[dict] = []
    run_chunked_policy_control(
        FakeGrabber(_frames(n), stop_event, pace_s=0.005),
        FakeMonitor(**kw), FakeChunkPolicy(), LoggingActuator(),
        plan_tick_s=TICK, speed_controller=controller, stop_event=stop_event,
        status_interval_s=1e-9, on_status=out.append)
    return out


def test_the_status_line_carries_the_rule_when_one_is_attached():
    out = _statuses(_SpyController("surge"), armed=True)
    assert out, "no status was ever emitted"
    assert all("rule" in s for s in out)
    last = out[-1]["rule"]
    assert last["last_ability"] == "surge" and last["counts"] == {"surge": 1}
    assert last["since_last_s"] is not None and last["reason"] == "spy"


def test_a_flight_without_the_rule_reports_exactly_what_it_always_did():
    """No empty suffix, no placeholder key: the rule-off status dict is the
    one every other mode emits."""
    out = _statuses(None, armed=True)
    assert out, "no status was ever emitted"
    assert all("rule" not in s for s in out)
    assert all(set(s) == {"hz", "armed", "state", "dyaw", "dpitch", "injected",
                          "plan_hz"} for s in out)


def test_the_rules_press_tally_is_not_the_humans():
    """`counts` must be the RULE's presses. The loop already drains the
    human's every tick into a variable of nearly the same name."""
    monitor = FakeMonitor(armed=True)
    monitor._presses = {"1": 3}       # the human mashing surge
    from mountnav.actuation.logging import LoggingActuator

    stop_event = threading.Event()
    out: list[dict] = []
    run_chunked_policy_control(
        FakeGrabber(_frames(8), stop_event, pace_s=0.005), monitor,
        FakeChunkPolicy(), LoggingActuator(), plan_tick_s=TICK,
        speed_controller=_SpyController("ascent"), stop_event=stop_event,
        status_interval_s=1e-9, on_status=out.append)
    assert out[-1]["rule"]["counts"] == {"ascent": 1}
