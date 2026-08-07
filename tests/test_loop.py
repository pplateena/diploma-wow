"""Replay driver integration test (PROJECT.md §6 Phase 3 exit criteria:
"running scripts/replay.py over a recorded human run produces a dyaw/dpitch
stream... No keystroke has ever been sent."). Builds a tiny synthetic
episode end-to-end through EpisodeWriter -> EpisodeReader -> run_replay,
same conventions as tests/test_replay_reader.py (tmp_path, no mocks).
"""
from __future__ import annotations

import cv2
import numpy as np

from mountnav.actuation.logging import LoggingActuator
from mountnav.perception.baseline_cv import HsvRingDetector
from mountnav.planning.pursuit import PurePursuit
from mountnav.recorder.writer import EpisodeWriter
from mountnav.replay.reader import EpisodeReader
from mountnav.loop.replay_driver import run_replay
from mountnav.schemas import Action, Telemetry, Tick
from mountnav.tracking.tracker import VISIBLE, Tracker

SHAPE = (64, 64, 3)
GREEN_LOWER = (50, 100, 100)
GREEN_UPPER = (70, 255, 255)


def make_frame_image(cx: int) -> np.ndarray:
    image = np.zeros(SHAPE, dtype=np.uint8)
    cv2.circle(image, (cx, 32), 12, (0, 255, 0), thickness=-1)  # area ~450px, clear of the 200px plausibility floor
    return image


def make_tick(seq: int, t: float) -> Tick:
    telem = Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=50.0, ground_speed=0.0,
                       charges=2.0, is_gliding=True, can_glide=True, is_flying=True,
                       is_falling=False, in_race=True, race_starting=False, race_time=t,
                       ring_index=0, game_time=t)
    action = Action(dyaw=0.0, dpitch=0.0, ability="none", source="human", state="VISIBLE",
                     mouse_left=False, mouse_right=True, keys_held=())
    return Tick(seq=seq, t_tick=t, telem=telem, perception=None, target=None,
                action=action, stage_latency_ms={})


def write_episode(tmp_path, name, centers):
    w = EpisodeWriter(tmp_path / name, SHAPE, manifest={"course": "test"})
    for i, cx in enumerate(centers):
        w.write(make_frame_image(cx), make_tick(i, i * 0.1))
    w.close()
    return tmp_path / name


def test_replay_produces_one_tick_per_frame(tmp_path):
    episode_dir = write_episode(tmp_path, "ep1", centers=[20, 30, 40, 50])
    reader = EpisodeReader(episode_dir)
    actuator = LoggingActuator()

    ticks = run_replay(reader, HsvRingDetector(GREEN_LOWER, GREEN_UPPER), Tracker(),
                        PurePursuit(), actuator)

    assert len(ticks) == 4
    assert len(actuator.sent) == 4
    for tick in ticks:
        assert tick.target is not None
        assert tick.action.state == VISIBLE


def test_perception_delay_shifts_when_target_becomes_available(tmp_path):
    episode_dir = write_episode(tmp_path, "ep2", centers=[20, 30, 40, 50])
    reader = EpisodeReader(episode_dir)
    actuator = LoggingActuator()

    ticks = run_replay(reader, HsvRingDetector(GREEN_LOWER, GREEN_UPPER), Tracker(),
                        PurePursuit(), actuator, perception_delay_ticks=1)

    assert ticks[0].perception is None
    assert ticks[0].target is None
    assert ticks[1].perception is not None
