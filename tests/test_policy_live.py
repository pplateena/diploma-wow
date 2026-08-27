"""run_policy_control tests (2026-08-22) - real fakes for grabber/monitor/
policy, no mocking framework, same conventions as tests/test_live_session.py.
Covers the MVP execution semantics (chunk step 0 commanded as a rate over
plan_tick_s, pitch_sign applied), disarmed => zero command, and the
policy.jsonl chunk sidecar written alongside a recorded episode."""
from __future__ import annotations

import json
import threading

import numpy as np
import torch

import pytest

from mountnav.actuation.logging import LoggingActuator
from mountnav.policy.features import FeatureConfig, build_base_matrix
from mountnav.policy.live import PolicyFeatureRuntime, run_policy_control
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Telemetry, Tick, Action as SchemaAction

SHAPE = (40, 20, 3)  # tall enough to slice off fields.BLOCK_PX rows


class FakeGrabber:
    def __init__(self, frames, stop_event):
        self._frames = frames
        self._i = 0
        self._stop_event = stop_event

    def grab(self):
        image, t = self._frames[self._i]
        self._i += 1
        if self._i >= len(self._frames):
            self._stop_event.set()
        return image, t


class FakeMonitor:
    def __init__(self, armed=True, mouse_right=True, motion=(0.0, 0.0),
                 mouse_left=False):
        self.armed = armed
        self.mouse_right = mouse_right
        self.mouse_left = mouse_left      # held LMB = takeover
        self.keys_held = ()
        self._presses: dict = {}
        self._motion = motion
        self.motion_samples = 0

    def drain_presses(self):
        out, self._presses = self._presses, {}
        return out

    def sample_motion(self):
        """Drains, like the real one - so a test can tell whether the loop
        read the human's counts once per tick or forgot to."""
        self.motion_samples += 1
        return self._motion


class FakePolicy:
    """Duck-typed ChunkPolicy: callable (B,3,H,W)->(B,horizon,2), plus
    .input_hw/.horizon - returns the same fixed chunk every call."""

    input_hw = (16, 24)

    def __init__(self, chunk):
        self._chunk = torch.tensor(chunk, dtype=torch.float32)
        self.horizon = self._chunk.shape[0]

    def __call__(self, x):
        assert x.shape == (1, 3, *self.input_hw)
        return self._chunk.unsqueeze(0)


def _frames(n):
    return [(np.zeros(SHAPE, dtype=np.uint8), 0.1 * (i + 1)) for i in range(n)]


CHUNK = [[0.42, -0.21], [1.0, 1.0], [2.0, 2.0]]


def test_commands_first_chunk_step_as_rate():
    stop_event = threading.Event()
    actuator = LoggingActuator()
    run_policy_control(FakeGrabber(_frames(2), stop_event), FakeMonitor(),
                       FakePolicy(CHUNK), actuator,
                       plan_tick_s=0.02, pitch_sign=-1.0,
                       stop_event=stop_event, status_interval_s=0)
    assert len(actuator.sent) == 2
    # chunk values round-trip through float32, hence approx not exact
    np.testing.assert_allclose(actuator.sent[0].dyaw, 0.42 / 0.02, rtol=1e-6)
    np.testing.assert_allclose(actuator.sent[0].dpitch, -(-0.21 / 0.02),
                               rtol=1e-6)  # pitch_sign=-1 applied
    assert actuator.sent[0].source == "policy"


def test_disarmed_commands_zero():
    stop_event = threading.Event()
    actuator = LoggingActuator()
    run_policy_control(FakeGrabber(_frames(2), stop_event), FakeMonitor(armed=False),
                       FakePolicy(CHUNK), actuator,
                       stop_event=stop_event, status_interval_s=0)
    assert all(a.dyaw == 0.0 and a.dpitch == 0.0 for a in actuator.sent)


def test_records_episode_with_chunk_sidecar(tmp_path):
    stop_event = threading.Event()
    actuator = LoggingActuator()
    record_dir = tmp_path / "ep"
    manifest = run_policy_control(
        FakeGrabber(_frames(3), stop_event), FakeMonitor(), FakePolicy(CHUNK), actuator,
        plan_tick_s=0.02, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    assert manifest is not None and manifest["n_frames"] == 3
    loaded_manifest, frames, ticks = read_episode(record_dir)
    assert loaded_manifest["kind"] == "live_policy"
    assert len(ticks) == 3
    assert ticks[0].action.source == "policy"
    assert "policy" in ticks[0].stage_latency_ms  # inference latency recorded

    sidecar = [json.loads(line)
               for line in (record_dir / "policy.jsonl").read_text().splitlines()]
    assert len(sidecar) == 3
    assert sidecar[0]["frame_idx"] == 0 and sidecar[2]["frame_idx"] == 2
    np.testing.assert_allclose(sidecar[0]["chunk_deg"], CHUNK, rtol=1e-6)
    assert sidecar[0]["plan_tick_s"] == 0.02
    np.testing.assert_allclose(sidecar[0]["commanded_deg_s"][0], 0.42 / 0.02, rtol=1e-6)
    assert sidecar[0]["armed"] is True
    # sidecar t_capture matches the recorded tick's own timestamp - the key
    # the gap analysis joins on
    assert sidecar[1]["t_capture"] == ticks[1].t_tick


class FakeVectorPolicy:
    """Duck-typed VectorPolicy: kind='vector', callable (B, dim) -> chunk;
    records the vectors it was given so the test can assert on them."""

    kind = "vector"
    horizon = 3

    def __init__(self):
        self.seen = []

    def __call__(self, vec):
        self.seen.append(vec.numpy().copy())
        return torch.tensor(CHUNK, dtype=torch.float32).unsqueeze(0)


def _runtime(cfg=None):
    from mountnav.policy.features import base_dim
    cfg = cfg or FeatureConfig(history=2)
    d = base_dim(cfg)
    source = lambda frame: {"yolo": [[0.5, -0.5, 0.9]], "head": None}
    return PolicyFeatureRuntime(cfg, np.zeros(d, np.float32), np.ones(d, np.float32), source)


def test_vector_policy_steers_via_feature_runtime():
    stop_event = threading.Event()
    actuator = LoggingActuator()
    policy = FakeVectorPolicy()
    run_policy_control(FakeGrabber(_frames(2), stop_event), FakeMonitor(), policy,
                       actuator, feature_runtime=_runtime(), plan_tick_s=0.02,
                       stop_event=stop_event, status_interval_s=0)
    assert len(actuator.sent) == 2
    np.testing.assert_allclose(actuator.sent[0].dyaw, 0.42 / 0.02, rtol=1e-6)
    # history=2: vector dim = 2 * base_dim, and the detection made it in
    cfg = FeatureConfig(history=2)
    from mountnav.policy.features import base_dim
    assert policy.seen[0].shape == (1, 2 * base_dim(cfg))
    assert 0.5 in policy.seen[0]  # the fused uv reached the policy


def test_vector_kind_requires_runtime():
    stop_event = threading.Event()
    with pytest.raises(ValueError, match="requires a feature_runtime"):
        run_policy_control(FakeGrabber(_frames(1), stop_event), FakeMonitor(),
                           FakeVectorPolicy(), LoggingActuator(),
                           stop_event=stop_event, status_interval_s=0)


def test_runtime_matches_offline_feature_builder():
    """Train/live parity: PolicyFeatureRuntime.step over a sequence must
    produce exactly what build_base_matrix computes offline for the same
    ticks and cache rows (history=1 so rows compare directly)."""
    cfg = FeatureConfig(use_uv_rate=True)
    telem = Telemetry(x=0, y=0, facing=0, glide_speed=50.0, ground_speed=0,
                      charges=3, is_gliding=True, can_glide=True, is_flying=True,
                      is_falling=False, in_race=True, race_starting=False,
                      race_time=1.0, ring_index=0, game_time=1.0)
    action = SchemaAction(dyaw=0, dpitch=0, ability="none", source="human",
                          state="V", mouse_left=False, mouse_right=True, keys_held=())
    ticks = [Tick(seq=i, t_tick=i * 0.1, telem=telem, perception=None, target=None,
                  action=action, stage_latency_ms={}) for i in range(4)]
    rows = [{"yolo": [[0.1 * i, -0.1 * i, 0.9]], "head": None} if i != 2
            else {"yolo": [], "head": None} for i in range(4)]

    offline, _ = build_base_matrix(ticks, rows, cfg)

    from mountnav.policy.features import base_dim
    d = base_dim(cfg)
    rows_iter = iter(rows)
    runtime = PolicyFeatureRuntime(cfg, np.zeros(d, np.float32), np.ones(d, np.float32),
                                   lambda frame: next(rows_iter))
    from mountnav.schemas import Frame
    live = np.stack([runtime.step(Frame(seq=i, t_capture=i * 0.1,
                                        image=np.zeros(SHAPE, np.uint8), telem=telem))
                     for i in range(4)])
    np.testing.assert_allclose(live, offline, rtol=1e-6)


# --- takeover recording (2026-08-24) ---------------------------------------

def test_takeover_records_the_humans_correction_not_zeros(tmp_path):
    """The point of the whole mechanism: when the human is flying, their input
    is the label. Before this, a takeover recorded `dyaw=0, dpitch=0` - the one
    moment worth learning from was the one moment thrown away.

    `record_on_arm=False` is the DAgger-style path: record everything from the
    first frame. Eval runs use the default (arm-gated) instead - see
    `docs/EVAL_PROTOCOL.md` and the test below."""
    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    monitor = FakeMonitor(armed=False, motion=(7.0, -3.0))
    run_policy_control(
        FakeGrabber(_frames(3), stop_event), monitor, FakePolicy(CHUNK),
        LoggingActuator(), plan_tick_s=0.02, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"}, record_on_arm=False,
        stop_event=stop_event, status_interval_s=0)

    _m, _f, ticks = read_episode(record_dir)
    assert [t.action.source for t in ticks] == ["human"] * 3
    assert [t.action.state for t in ticks] == ["TAKEOVER"] * 3
    # raw REL counts, NOT deg/s - that is the unit `policy.chunks` multiplies
    # by DEG_PER_COUNT for a human action
    assert (ticks[0].action.dyaw, ticks[0].action.dpitch) == (7.0, -3.0)


def test_armed_ticks_still_record_the_policy_action(tmp_path):
    """Human motion during an armed tick is not a correction - the policy is
    driving, and the mouse may be moving for camera reasons."""
    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    monitor = FakeMonitor(armed=True, motion=(99.0, 99.0))
    run_policy_control(
        FakeGrabber(_frames(2), stop_event), monitor, FakePolicy(CHUNK),
        LoggingActuator(), plan_tick_s=0.02, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    _m, _f, ticks = read_episode(record_dir)
    assert all(t.action.source == "policy" for t in ticks)
    assert ticks[0].action.dyaw != 99.0


def test_motion_is_drained_every_tick_even_while_armed(tmp_path):
    """Counts must not accumulate across armed ticks and then land in the
    first takeover tick as one giant spurious correction."""
    stop_event = threading.Event()
    monitor = FakeMonitor(armed=True, motion=(1.0, 1.0))
    run_policy_control(
        FakeGrabber(_frames(4), stop_event), monitor, FakePolicy(CHUNK),
        LoggingActuator(), plan_tick_s=0.02,
        stop_event=stop_event, status_interval_s=0)
    assert monitor.motion_samples == 4


def test_a_mixed_episode_yields_only_human_chunks():
    """One takeover episode holds both sources in different units. Training
    must take the human ticks and nothing that straddles the boundary."""
    from pathlib import Path

    from mountnav.policy.chunks import extract_chunks
    from mountnav.schemas import Action, Telemetry, Tick

    def tick(i, source):
        return Tick(seq=i, t_tick=0.03 * i,
                    telem=Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=30.0,
                                    ground_speed=0.0, charges=0, is_gliding=True,
                                    can_glide=True, is_flying=True, is_falling=False,
                                    in_race=True, race_starting=False, race_time=1.0,
                                    ring_index=0, game_time=1.0),
                    perception=None, target=None,
                    action=Action(dyaw=1.0, dpitch=0.0, ability="none", source=source,
                                  state="X", mouse_left=False, mouse_right=True,
                                  keys_held=()),
                    stage_latency_ms={})

    ticks = [tick(i, "policy" if i < 10 else "human") for i in range(24)]
    chunks = extract_chunks(Path("ep"), ticks, horizon=4, stride=1,
                            require_in_race=True, require_source="human")
    # every surviving chunk is entirely human-authored
    assert chunks
    assert all(c.frame_idx >= 10 for c in chunks)


# --- LMB takeover (2026-08-24) ---------------------------------------------

def test_lmb_takeover_suspends_injection_but_keeps_predicting(tmp_path):
    """The behaviour the user asked for: hold LMB while ARMED and the policy
    stops driving the mouse, keeps predicting, and one frame ends up carrying
    BOTH answers so they can be compared directly."""
    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    monitor = FakeMonitor(armed=True, mouse_left=True, motion=(5.0, -2.0))
    actuator = LoggingActuator()
    run_policy_control(
        FakeGrabber(_frames(3), stop_event), monitor, FakePolicy(CHUNK),
        actuator, plan_tick_s=0.02, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    # nothing was steered while the human held LMB
    assert all(a.dyaw == 0.0 and a.dpitch == 0.0 for a in actuator.sent)

    _m, _f, ticks = read_episode(record_dir)
    assert [t.action.source for t in ticks] == ["human"] * 3
    assert [t.action.state for t in ticks] == ["TAKEOVER"] * 3
    assert (ticks[0].action.dyaw, ticks[0].action.dpitch) == (5.0, -2.0)
    assert ticks[0].action.mouse_left is True

    rows = [json.loads(l) for l in (record_dir / "policy.jsonl").read_text().splitlines()]
    assert len(rows) == 3
    for row in rows:
        assert row["takeover"] is True
        assert row["commanded_deg_s"] == [0.0, 0.0]       # nothing sent
        assert row["predicted_deg_s"] != [0.0, 0.0]       # still predicted
        assert row["human_counts"] == [5.0, -2.0]         # human on the SAME frame


def test_releasing_lmb_returns_control_to_the_policy(tmp_path):
    """Takeover is momentary, not a mode: dropping LMB resumes injection."""
    stop_event = threading.Event()
    monitor = FakeMonitor(armed=True, mouse_left=False, motion=(0.0, 0.0))
    actuator = LoggingActuator()
    run_policy_control(
        FakeGrabber(_frames(2), stop_event), monitor, FakePolicy(CHUNK),
        actuator, plan_tick_s=0.02, stop_event=stop_event, status_interval_s=0)
    assert any(a.dyaw != 0.0 for a in actuator.sent), "policy should be steering"
    assert all(a.state == "POLICY" for a in actuator.sent)



# --- arm-gated recording (2026-08-24, eval protocol) -----------------------

def test_recording_does_not_start_until_armed(tmp_path):
    """F3 starts the recording. An eval run must contain the flight and
    nothing else - not the pre-arm setup or the race countdown."""
    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    run_policy_control(
        FakeGrabber(_frames(4), stop_event), FakeMonitor(armed=False),
        FakePolicy(CHUNK), LoggingActuator(), plan_tick_s=0.02,
        record_dir=record_dir, stop_event=stop_event, status_interval_s=0)
    assert not record_dir.exists(), "nothing should be recorded before arming"


def test_disarming_ends_the_recording_and_the_session(tmp_path):
    """F3 again stops it. The loop returns rather than idling, so the UI can
    prompt for the flight review while it is still fresh."""
    class ArmsThenDisarms:
        """Armed for the first 3 ticks, then F3 is pressed."""
        mouse_right = True
        mouse_left = False
        keys_held = ()

        def drain_presses(self):
            return {}

        def __init__(self):
            self.n = 0

        @property
        def armed(self):
            return self.n < 3

        def sample_motion(self):
            self.n += 1
            return (0.0, 0.0)

    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    manifest = run_policy_control(
        FakeGrabber(_frames(20), stop_event), ArmsThenDisarms(), FakePolicy(CHUNK),
        LoggingActuator(), plan_tick_s=0.02, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)
    assert manifest is not None
    # stopped on the disarm, well short of the 20 available frames
    assert 0 < manifest["n_frames"] < 20


def test_ability_presses_are_recorded_as_edges_not_holds(tmp_path):
    """The policy never presses abilities, so every press is the human
    intervening. Counted as key-down EDGES because space is tapped repeatedly
    for altitude - a held-state sample would score five taps as one press
    (2026-08-25)."""
    import json

    class PressingMonitor(FakeMonitor):
        def __init__(self):
            super().__init__(armed=True)
            self.keys_held = ("1",)
            self._queue = [{"1": 1}, {}, {"space": 3, "3": 1}]

        def drain_presses(self):
            return self._queue.pop(0) if self._queue else {}

    stop_event = threading.Event()
    record_dir = tmp_path / "ep"
    run_policy_control(
        FakeGrabber(_frames(3), stop_event), PressingMonitor(), FakePolicy(CHUNK),
        LoggingActuator(), plan_tick_s=0.02, record_dir=record_dir,
        record_manifest_extra={"kind": "live_policy"},
        stop_event=stop_event, status_interval_s=0)

    rows = [json.loads(l) for l in (record_dir / "policy.jsonl").read_text().splitlines()]
    assert [r["ability_presses"] for r in rows] == [{"1": 1}, {}, {"space": 3, "3": 1}]
    assert all(r["keys_held"] == ["1"] for r in rows)

    _m, _f, ticks = read_episode(record_dir)
    assert all(t.action.keys_held == ("1",) for t in ticks)
