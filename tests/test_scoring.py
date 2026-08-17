"""Offline scoring tests (PROJECT.md §5.3, §6 Phase 3)."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from mountnav.perception.baseline_cv import HsvRingDetector
from mountnav.planning.pursuit import PurePursuit
from mountnav.recorder.writer import EpisodeWriter
from mountnav.replay.reader import EpisodeReader
from mountnav.replay.scoring import (
    ability_timing, latency_sensitivity_sweep, ring_center_error, steering_agreement,
)
from mountnav.schemas import Action, NavTarget, Perception, Telemetry, Tick

SHAPE = (64, 64, 3)
GREEN_LOWER = (50, 100, 100)
GREEN_UPPER = (70, 255, 255)


def make_action(dyaw=0.0, dpitch=0.0, ability="none", t_tick=0.0) -> Action:
    return Action(dyaw=dyaw, dpitch=dpitch, ability=ability, source="human", state="VISIBLE",
                  mouse_left=False, mouse_right=True, keys_held=())


def make_tick(seq, t_tick, dyaw=0.0, dpitch=0.0, ability="none",
              perception=None, target=None) -> Tick:
    return Tick(seq=seq, t_tick=t_tick, telem=None, perception=perception, target=target,
                action=make_action(dyaw, dpitch, ability, t_tick), stage_latency_ms={})


def test_steering_agreement_identical_streams_zero_rmse():
    ticks = [make_tick(i, i * 0.1, dyaw=float(i), dpitch=float(-i)) for i in range(5)]
    result = steering_agreement(ticks, ticks)

    assert result["rmse_dyaw"] == 0.0
    assert result["rmse_dpitch"] == 0.0
    assert abs(result["corr_dyaw"] - 1.0) < 1e-9


def test_steering_agreement_detects_constant_offset():
    human = [make_tick(i, i * 0.1, dyaw=1.0) for i in range(5)]
    agent = [make_tick(i, i * 0.1, dyaw=3.0) for i in range(5)]
    result = steering_agreement(agent, human)

    assert result["rmse_dyaw"] == 2.0


def test_ability_timing_matches_within_window():
    human = [make_tick(0, 1.000, ability="surge")]
    agent = [make_tick(0, 1.100, ability="surge")]  # 100ms late, within 200ms window
    result = ability_timing(agent, human, window_ms=200.0)

    assert result == {"tp": 1, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0}


def test_ability_timing_rejects_outside_window():
    human = [make_tick(0, 1.000, ability="surge")]
    agent = [make_tick(0, 1.500, ability="surge")]  # 500ms late, outside window
    result = ability_timing(agent, human, window_ms=200.0)

    assert result["tp"] == 0
    assert result["fp"] == 1
    assert result["fn"] == 1


def test_ability_timing_rejects_mismatched_ability_type():
    human = [make_tick(0, 1.000, ability="surge")]
    agent = [make_tick(0, 1.000, ability="ascent")]
    result = ability_timing(agent, human, window_ms=200.0)

    assert result["tp"] == 0
    assert result["fp"] == 1
    assert result["fn"] == 1


def test_ring_center_error_computes_pixel_distance():
    perception = Perception(seq=0, t_infer_end=0.0, latency_ms=1.0, target_uv=(0.5, 0.0),
                             target_scale=0.0, target_visible_p=1.0, traversability=None)
    target = NavTarget(uv=(0.5, 0.0), uv_rate=(0.0, 0.0), range_proxy=1.0, confidence=1.0, age_ms=0.0)
    agent_ticks = [make_tick(0, 0.0, perception=perception, target=target)]
    # bbox centered at (0,0), prediction at u=0.5 -> 0.5 off-center
    labels = [{"frame_idx": 0, "bbox": [-0.1, -0.1, 0.1, 0.1]}]

    result = ring_center_error(agent_ticks, labels, image_size=(100, 100))

    assert result["n_missed"] == 0
    assert result["mean_error_px"] == 25.0  # 0.5 * (100/2)
    assert result["records"][0]["range_proxy"] == 1.0
    # bbox is 10x10px -> gt radius sqrt(100/pi)=5.64px; predicted radius exp(target_scale=0)=1.0px
    assert result["records"][0]["size_error_px"] == pytest.approx(1.0 - 5.6419, abs=1e-3)


def test_ring_center_error_skips_not_visible_labels():
    agent_ticks = [make_tick(0, 0.0)]
    labels = [{"frame_idx": 0, "bbox": None}]

    result = ring_center_error(agent_ticks, labels, image_size=(100, 100))

    assert result["n_labels_with_ring"] == 0
    assert result["mean_error_px"] is None


def test_ring_center_error_counts_false_positive_on_no_ring_frame():
    perception = Perception(seq=0, t_infer_end=0.0, latency_ms=1.0, target_uv=(0.0, 0.0),
                             target_scale=0.0, target_visible_p=0.9, traversability=None)
    agent_ticks = [make_tick(0, 0.0, perception=perception)]  # fired despite no ring
    labels = [{"frame_idx": 0, "bbox": None}]

    result = ring_center_error(agent_ticks, labels, image_size=(100, 100))

    assert result["n_no_ring_labels"] == 1
    assert result["n_false_positives"] == 1
    assert result["false_positive_rate"] == 1.0


def test_ring_center_error_no_false_positive_when_detector_stays_silent():
    agent_ticks = [make_tick(0, 0.0, perception=None)]  # correctly found nothing
    labels = [{"frame_idx": 0, "bbox": None}]

    result = ring_center_error(agent_ticks, labels, image_size=(100, 100))

    assert result["n_no_ring_labels"] == 1
    assert result["n_false_positives"] == 0
    assert result["false_positive_rate"] == 0.0


def test_ring_center_error_counts_missed_detection():
    agent_ticks = [make_tick(0, 0.0, perception=None)]  # detector found nothing
    labels = [{"frame_idx": 0, "bbox": [0.0, 0.0, 0.2, 0.2]}]

    result = ring_center_error(agent_ticks, labels, image_size=(100, 100))

    assert result["n_labels_with_ring"] == 1
    assert result["n_missed"] == 1
    assert result["mean_error_px"] is None


def test_latency_sensitivity_sweep_produces_one_result_per_k(tmp_path):
    w = EpisodeWriter(tmp_path / "ep", SHAPE, manifest={"course": "test"})
    for i, cx in enumerate([20, 30, 40, 50]):
        img = np.zeros(SHAPE, dtype=np.uint8)
        cv2.circle(img, (cx, 32), 12, (0, 255, 0), thickness=-1)
        telem = Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=50.0, ground_speed=0.0,
                           charges=2.0, is_gliding=True, can_glide=True, is_flying=True,
                           is_falling=False, in_race=True, race_starting=False, race_time=i * 0.1,
                           ring_index=0, game_time=i * 0.1)
        w.write(img, Tick(seq=i, t_tick=i * 0.1, telem=telem, perception=None, target=None,
                           action=make_action(t_tick=i * 0.1), stage_latency_ms={}))
    w.close()

    reader = EpisodeReader(tmp_path / "ep")
    human_ticks = reader.human_ticks()
    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER)

    results = latency_sensitivity_sweep(reader, detector, PurePursuit(), human_ticks, ks=[0, 1])

    assert [r["k"] for r in results] == [0, 1]
    for r in results:
        assert "rmse_dyaw" in r
