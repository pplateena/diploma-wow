"""Raw multi-detection display pipeline tests (round 2,
docs/deprecated/planning/DONE_label_view_detections_tasks.md) - fake detectors only, no real
model/GPU (matches this suite's speed convention)."""
from __future__ import annotations

import numpy as np
import pytest

from mountnav.schemas import Action, Telemetry, Tick
from mountnav.viewer.rich_detections import (
    BoxesPipeline, ScoreGrid, ScoreGridPipeline, YoloBox, score_alpha,
)


def make_tick(seq: int) -> Tick:
    telem = Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=0.0, ground_speed=0.0, charges=0.0,
                       is_gliding=True, can_glide=True, is_flying=True, is_falling=False,
                       in_race=True, race_starting=False, race_time=0.0, ring_index=0,
                       game_time=0.0)
    action = Action(dyaw=0.0, dpitch=0.0, ability="none", source="human", state="VISIBLE",
                     mouse_left=False, mouse_right=True, keys_held=())
    return Tick(seq=seq, t_tick=seq * 0.02, telem=telem, perception=None, target=None,
                action=action, stage_latency_ms={})


# -- score_alpha --------------------------------------------------------------

def test_score_alpha_below_threshold_is_zero():
    assert score_alpha(0.5, threshold=0.9) == 0.0


def test_score_alpha_at_max_score_is_one():
    assert score_alpha(1.0, threshold=0.9) == 1.0


def test_score_alpha_ramps_linearly_between_threshold_and_one():
    # halfway between 0.9 and 1.0
    assert score_alpha(0.95, threshold=0.9) == pytest.approx(0.5)


def test_score_alpha_degenerate_threshold_at_ceiling():
    assert score_alpha(1.0, threshold=1.0) == 1.0
    assert score_alpha(0.999, threshold=1.0) == 0.0


# -- BoxesPipeline --------------------------------------------------------------

class _FakeYoloDetector:
    def __init__(self, boxes):
        self._boxes = boxes
        self.last_frame = None
        self.last_conf_floor = None

    def all_boxes(self, frame, conf_floor):
        self.last_frame = frame
        self.last_conf_floor = conf_floor
        return self._boxes


def test_boxes_pipeline_wraps_detector_output_as_yolobox():
    detector = _FakeYoloDetector([(0.1, -0.2, 0.9, 0.3, 0.3), (0.5, 0.5, 0.2, 0.1, 0.1)])
    pipeline = BoxesPipeline(id=1, name="yolo", color="#39ff6a", detector=detector,
                              conf_floor=0.10)
    frames = np.zeros((1, 4, 6, 3), dtype=np.uint8)
    ticks = [make_tick(0)]

    boxes = pipeline.compute(episode_dir=None, ticks=ticks, frames=frames, idx=0)

    assert len(boxes) == 2
    assert boxes[0].u == 0.1 and boxes[0].conf == 0.9
    assert detector.last_conf_floor == 0.10


# -- ScoreGridPipeline --------------------------------------------------------------

class _FakeScoreDetector:
    def __init__(self, score, gh, gw):
        self._score, self._gh, self._gw = score, gh, gw
        self.last_frame = None

    def score_grid(self, frame):
        self.last_frame = frame
        return self._score, self._gh, self._gw


def test_score_grid_pipeline_wraps_detector_output():
    score = np.array([0.1, 0.99, 0.5, 0.2])
    detector = _FakeScoreDetector(score, gh=2, gw=2)
    pipeline = ScoreGridPipeline(id=2, name="trained", color="#39d9ff", detector=detector,
                                  display_threshold=0.96)
    frames = np.zeros((1, 4, 6, 3), dtype=np.uint8)
    ticks = [make_tick(0)]

    result = pipeline.compute(episode_dir=None, ticks=ticks, frames=frames, idx=0)

    assert isinstance(result, ScoreGrid)
    assert result.gh == 2 and result.gw == 2
    np.testing.assert_array_equal(result.score, score)
    assert detector.last_frame.seq == 0


# --- display-time de-duplication toggle (2026-08-23) ---

def _boxes():
    """One ring seen as two stacked boxes, plus a second real ring."""
    return [YoloBox(0.60, 0.0, 0.71, 0.20, 0.20),    # separate ring
            YoloBox(0.0, 0.0, 0.46, 0.40, 0.40),     # ring A, full extent
            YoloBox(0.05, 0.05, 0.34, 0.16, 0.16)]   # ring A again, nested


def _pipeline():
    p = BoxesPipeline(id=1, name="n", color="#fff", detector=None, conf_floor=0.10)
    p.display_min_conf = 0.10
    return p


def test_visible_passes_everything_through_with_dedupe_off():
    p = _pipeline()
    assert p.visible(_boxes()) == _boxes()


def test_visible_collapses_the_nested_duplicate_but_keeps_both_rings():
    p = _pipeline()
    p.display_dedupe_ios = 0.70
    shown = p.visible(_boxes())
    assert [b.conf for b in shown] == [0.71, 0.46]


def test_dedupe_is_a_pure_display_transform_and_toggles_back():
    """The A/B the toggle exists for: same computed list in, both views
    out, no recompute between them."""
    p, boxes = _pipeline(), _boxes()
    p.display_dedupe_ios = 0.70
    assert len(p.visible(boxes)) == 2
    p.display_dedupe_ios = 0.0
    assert len(p.visible(boxes)) == 3


def test_confidence_filter_applies_before_dedupe():
    p = _pipeline()
    p.display_min_conf = 0.50
    p.display_dedupe_ios = 0.70
    assert [b.conf for b in p.visible(_boxes())] == [0.71]


# --- label box overlay entries (2026-08-23) --------------------------------

def test_box_overlay_tints_left_by_occlusion_and_right_by_traversability():
    from mountnav.viewer.label_colors import OCCLUSION_COLORS, TRAVERSE_COLORS, box_overlay
    entry = box_overlay([0.0, 0.0, 0.2, 0.2], "current", "solid", "blocked")
    assert entry["left"] == OCCLUSION_COLORS["solid"]
    assert entry["right"] == TRAVERSE_COLORS["blocked"]


def test_next_box_overlay_has_no_right_half():
    """`next` boxes carry no traversability, so the occlusion tint spans
    the whole box rather than leaving a blank half."""
    from mountnav.viewer.label_colors import box_overlay
    entry = box_overlay([0.0, 0.0, 0.2, 0.2], "next", "soft")
    assert entry["left"] is not None and entry["right"] is None


def test_unclassified_box_overlay_has_no_tint_at_all():
    """Mid-prompt: "not answered yet" must look different from any answer."""
    from mountnav.viewer.label_colors import box_overlay
    entry = box_overlay([0.0, 0.0, 0.2, 0.2], "current")
    assert entry["left"] is None and entry["right"] is None
    assert entry["outline"] is not None


def test_class_label_reads_like_the_detector_confidence_caption():
    from mountnav.viewer.label_colors import class_label
    assert class_label("soft", "open") == "soft-open"
    assert class_label("clear", None) == "clear"      # a `next` box
    assert class_label(None, None) == ""              # unclassified: no caption


def test_box_overlay_carries_the_caption():
    from mountnav.viewer.label_colors import box_overlay
    assert box_overlay([0, 0, 0.2, 0.2], "current", "solid", "blocked")["label"] \
        == "solid-blocked"
    assert box_overlay([0, 0, 0.2, 0.2], "current")["label"] == ""
