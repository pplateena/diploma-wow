"""mountnav.recorder.session tests (2026-08-16) - the capture->decode->write
loop extracted out of scripts/record.py so scripts/record_ui.py can reuse it
against one persistent grabber. Uses fake Grabber/InputReader (duck-typed -
record_episode only calls .grab()/.sample(), never imports evdev or the
portal backend), no real capture device or display involved."""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
import pytest

from mountnav import fields as F
from mountnav.recorder.session import record_episode

FRAME_SHAPE = (20, 30, 3)  # taller than fields.BLOCK_PX=8, no real telemetry strip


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
        stop_event=stop_event, on_tick=on_tick,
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
        stop_event=stop_event, on_tick=on_tick,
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
                        _manifest_extra(), stop_event=threading.Event())


def test_raises_when_stopped_before_first_frame(tmp_path):
    stop_event = threading.Event()
    stop_event.set()  # already stopped - loop body never runs

    with pytest.raises(RuntimeError, match="no frames captured"):
        record_episode(_FakeGrabber(), _FakeInputReader(), tmp_path / "out",
                        _manifest_extra(), stop_event=stop_event)
