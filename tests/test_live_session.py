"""run_live_control tests (2026-08-21) - real fakes for grabber/monitor/
detector, no mocking framework, same conventions as tests/test_loop.py's
run_replay tests. Covers the `steer_on_fresh_detection_only` fix: a
recorded live session showed one noisy detection's frozen, undecayed
extrapolated rate commanding a large steering rate for hundreds of ms
with nothing actually detected ("spinning off") - see docs/devlog.md,
2026-08-21."""
from __future__ import annotations

import threading

import numpy as np

from mountnav.actuation.live_session import run_live_control
from mountnav.actuation.logging import LoggingActuator
from mountnav.planning.pursuit import PurePursuit
from mountnav.schemas import Perception
from mountnav.tracking.tracker import Tracker

SHAPE = (40, 20, 3)  # tall enough to slice off fields.BLOCK_PX rows


class FakeGrabber:
    """Yields `frames` in order (image, t_capture); sets `stop_event` once
    exhausted so `run_live_control` processes exactly `len(frames)` ticks."""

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
    armed = True
    mouse_right = True
    mouse_left = False
    keys_held = ()

    def drain_presses(self):
        return {}


class FakeDetector:
    """Returns pre-built `target_uv`s in order, one per `.detect()` call."""

    def __init__(self, target_uvs):
        self._target_uvs = list(target_uvs)
        self._i = 0

    def detect(self, frame):
        uv = self._target_uvs[self._i]
        self._i += 1
        return Perception(seq=frame.seq, t_infer_end=0.0, latency_ms=0.0, target_uv=uv,
                           target_scale=0.0, target_visible_p=1.0 if uv is not None else 0.0,
                           traversability=None)


def _image() -> np.ndarray:
    return np.zeros(SHAPE, dtype=np.uint8)


def test_stale_extrapolated_target_commands_zero_by_default():
    """Tick 1: fresh detection at (0,0). Tick 2: fresh detection jumps to
    (0.5,0) -> tracker computes a real rate. Tick 3: no detection -> the
    tracker still extrapolates a (clamped, nonzero) target with that same
    frozen rate, but with the fix, nothing detected this tick means zero
    command."""
    stop_event = threading.Event()
    frames = [(_image(), 0.0), (_image(), 0.1), (_image(), 0.2)]
    grabber = FakeGrabber(frames, stop_event)
    detector = FakeDetector([(0.0, 0.0), (0.5, 0.0), None])
    tracker = Tracker()
    pursuit = PurePursuit(k_p=1.0, k_lead=1.0)
    actuator = LoggingActuator()

    run_live_control(grabber, FakeMonitor(), detector, tracker, pursuit, actuator,
                      stop_event=stop_event, status_interval_s=0)

    assert len(actuator.sent) == 3
    assert actuator.sent[2].dyaw == 0.0
    assert actuator.sent[2].dpitch == 0.0


def test_extrapolate_steering_flag_restores_old_behavior():
    """Same scenario, `steer_on_fresh_detection_only=False` - the stale
    extrapolated target (clamped uv, frozen rate) drives a real, nonzero
    command instead, matching pre-fix behavior."""
    stop_event = threading.Event()
    frames = [(_image(), 0.0), (_image(), 0.1), (_image(), 0.2)]
    grabber = FakeGrabber(frames, stop_event)
    detector = FakeDetector([(0.0, 0.0), (0.5, 0.0), None])
    tracker = Tracker()
    pursuit = PurePursuit(k_p=1.0, k_lead=1.0)
    actuator = LoggingActuator()

    run_live_control(grabber, FakeMonitor(), detector, tracker, pursuit, actuator,
                      steer_on_fresh_detection_only=False,
                      stop_event=stop_event, status_interval_s=0)

    assert actuator.sent[2].dyaw != 0.0


def test_fresh_detection_still_steers_normally():
    stop_event = threading.Event()
    frames = [(_image(), 0.0)]
    grabber = FakeGrabber(frames, stop_event)
    detector = FakeDetector([(0.5, -0.5)])
    tracker = Tracker()
    pursuit = PurePursuit(k_p=10.0, k_lead=0.0)
    actuator = LoggingActuator()

    run_live_control(grabber, FakeMonitor(), detector, tracker, pursuit, actuator,
                      stop_event=stop_event, status_interval_s=0)

    assert actuator.sent[0].dyaw == 5.0
    assert actuator.sent[0].dpitch == -5.0
