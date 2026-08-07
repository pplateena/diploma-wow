"""Replay reader tests (PROJECT.md §6 Phase 2: 'episode reader producing
`Frame` objects to the same interface as live capture'). No game, no
capture backend, no evdev device required.
"""
from __future__ import annotations

import numpy as np

from mountnav.recorder.writer import EpisodeWriter
from mountnav.replay.reader import EpisodeReader
from mountnav.schemas import Action, Frame, Telemetry, Tick

SHAPE = (12, 16, 3)


def make_tick(seq: int, decode_ok: bool = True) -> Tick:
    telem = Telemetry(
        x=100.0 + seq, y=-50.0, facing=90.0, glide_speed=12.5, ground_speed=0.0,
        charges=5.5, is_gliding=True, can_glide=True, is_flying=True,
        is_falling=False, in_race=True, race_starting=False, race_time=1.23, ring_index=2,
        game_time=1000.0 + seq * 0.02,
    ) if decode_ok else None
    action = Action(dyaw=1.5, dpitch=-0.5, ability="surge", source="human", state="VISIBLE",
                     mouse_left=False, mouse_right=True, keys_held=("KEY_W", "KEY_LEFTSHIFT"))
    return Tick(
        seq=seq if decode_ok else -1, t_tick=seq * 0.02, telem=telem,
        perception=None, target=None, action=action, stage_latency_ms={"decode": 0.2},
    )


def _write_episode(tmp_path, name, frames, ticks):
    w = EpisodeWriter(tmp_path / name, SHAPE, manifest={"course": "test"})
    for frame, tick in zip(frames, ticks):
        w.write(frame, tick)
    w.close()
    return tmp_path / name


def test_frames_match_live_capture_shape(tmp_path):
    rng = np.random.default_rng(0)
    frames = [rng.integers(0, 255, SHAPE, dtype=np.uint8) for _ in range(5)]
    ticks = [make_tick(seq) for seq in range(5)]
    episode_dir = _write_episode(tmp_path, "ep1", frames, ticks)

    reader = EpisodeReader(episode_dir)

    assert len(reader) == 5
    for i in range(5):
        frame = reader[i]
        assert isinstance(frame, Frame)
        assert frame.seq == ticks[i].seq
        assert frame.t_capture == ticks[i].t_tick
        assert np.array_equal(frame.image, frames[i])
        assert frame.telem == ticks[i].telem


def test_iteration_matches_indexing(tmp_path):
    # Frame has an ndarray field, so dataclass `==` is ambiguous (numpy
    # raises on truth-testing an array) - compare fields explicitly instead.
    rng = np.random.default_rng(1)
    frames = [rng.integers(0, 255, SHAPE, dtype=np.uint8) for _ in range(3)]
    ticks = [make_tick(seq) for seq in range(3)]
    episode_dir = _write_episode(tmp_path, "ep2", frames, ticks)

    reader = EpisodeReader(episode_dir)

    for from_iter, from_index in zip(reader, (reader[i] for i in range(len(reader)))):
        assert from_iter.seq == from_index.seq
        assert from_iter.t_capture == from_index.t_capture
        assert np.array_equal(from_iter.image, from_index.image)
        assert from_iter.telem == from_index.telem


def test_decode_failure_passed_through_unchanged(tmp_path):
    rng = np.random.default_rng(2)
    frame = rng.integers(0, 255, SHAPE, dtype=np.uint8)
    ticks = [make_tick(0), make_tick(1, decode_ok=False), make_tick(2)]
    episode_dir = _write_episode(tmp_path, "ep3", [frame, frame, frame], ticks)

    reader = EpisodeReader(episode_dir)

    failed = reader[1]
    assert failed.seq == -1
    assert failed.telem is None
