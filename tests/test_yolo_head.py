"""YoloRingDetector.all_boxes tests (round 2, docs/deprecated/planning/DONE_label_view_detections_tasks.md)
- a fake ultralytics-shaped result, no real model/weights loaded (matches
this suite's speed convention: fast, synthetic/fake data only)."""
from __future__ import annotations

import numpy as np
import pytest
import torch

from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.schemas import Frame

W, H = 100, 100


class _FakeBoxes:
    def __init__(self, xyxy, conf, cls=None):
        self.xyxy = torch.tensor(xyxy, dtype=torch.float32)
        self.conf = torch.tensor(conf, dtype=torch.float32)
        # every real ultralytics result carries a class column, single-class
        # weights included (all zeros there)
        self.cls = torch.tensor(cls if cls is not None else [0] * len(conf),
                                dtype=torch.float32)

    def __len__(self):
        return len(self.conf)


class _FakeResult:
    def __init__(self, boxes):
        self.boxes = boxes


class _FakeModel:
    def __init__(self, result):
        self._result = result
        self.last_conf_arg = None

    def predict(self, image, conf, verbose, device):
        self.last_conf_arg = conf
        return [self._result]


def _make_detector(xyxy, conf, cls=None, names=None, target_class=None):
    detector = YoloRingDetector.__new__(YoloRingDetector)  # skip __init__ (real weights load)
    detector.device = "cpu"
    detector.conf_threshold = 0.25
    detector.model = _FakeModel(_FakeResult(_FakeBoxes(xyxy, conf, cls)))
    detector.names = names or {0: "ring"}
    detector.target_class = target_class
    detector.target_class_id = next(
        (i for i, n in detector.names.items() if n == target_class), None)
    return detector


TWO_CLASS = {0: "ring_current", 1: "ring_next"}


def _make_frame():
    return Frame(seq=0, t_capture=0.0, image=np.zeros((H, W, 3), dtype=np.uint8), telem=None)


def test_all_boxes_returns_every_box_sorted_best_first():
    detector = _make_detector(xyxy=[[10, 10, 30, 30], [40, 40, 90, 90]], conf=[0.15, 0.9])

    boxes = detector.all_boxes(_make_frame(), conf_floor=0.10)

    assert len(boxes) == 2
    assert boxes[0][2] == pytest.approx(0.9)  # highest-confidence box first
    assert boxes[1][2] == pytest.approx(0.15)


def test_all_boxes_uses_the_given_floor_not_conf_threshold():
    detector = _make_detector(xyxy=[[10, 10, 30, 30]], conf=[0.15])

    detector.all_boxes(_make_frame(), conf_floor=0.10)

    # the floor passed to all_boxes() reaches the model, not the
    # detector's own (stricter) live-detection conf_threshold=0.25
    assert detector.model.last_conf_arg == 0.10


def test_all_boxes_uv_and_size_are_normalized_correctly():
    detector = _make_detector(xyxy=[[0, 0, W, H]], conf=[0.5])  # box covers the whole frame

    (u, v, conf, w_norm, h_norm, cls), = detector.all_boxes(_make_frame(),
                                                            conf_floor=0.10)

    assert u == 0.0 and v == 0.0  # centered
    assert w_norm == 2.0 and h_norm == 2.0  # full-frame box spans the whole [-1, 1] range
    assert conf == 0.5
    assert cls == "ring"   # class appended, not substituted


def test_all_boxes_empty_result():
    detector = _make_detector(xyxy=[], conf=[])

    assert detector.all_boxes(_make_frame(), conf_floor=0.10) == []


# --- class filtering with two-class weights (2026-08-23) -------------------

def test_detect_steers_at_the_target_class_not_the_top_box():
    """The real bug: a `ring_next` box outscoring the current one would
    steer the bot at the wrong ring. Measured on 3/25 real frames."""
    detector = _make_detector(xyxy=[[10, 10, 30, 30], [60, 60, 90, 90]],
                              conf=[0.14, 0.97], cls=[0, 1],
                              names=TWO_CLASS, target_class="ring_current")
    perception = detector.detect(_make_frame())
    # the low-confidence current box, not the high-confidence next one
    assert perception.target_visible_p == pytest.approx(0.14)
    assert perception.target_uv[0] == pytest.approx(2 * 20 / W - 1)


def test_detect_reports_nothing_when_only_other_classes_are_present():
    detector = _make_detector(xyxy=[[60, 60, 90, 90]], conf=[0.97], cls=[1],
                              names=TWO_CLASS, target_class="ring_current")
    assert detector.detect(_make_frame()).target_uv is None


def test_single_class_weights_are_unaffected_by_the_filter():
    """mvp weights name their one class `ring`, so the filter finds no id
    and stays inactive rather than rejecting everything."""
    detector = _make_detector(xyxy=[[10, 10, 30, 30]], conf=[0.9],
                              names={0: "ring"}, target_class="ring_current")
    assert detector.target_class_id is None
    assert detector.detect(_make_frame()).target_uv is not None


def test_all_boxes_returns_every_class_unlike_detect():
    """A raw display showing only the steering class would defeat its own
    purpose."""
    detector = _make_detector(xyxy=[[10, 10, 30, 30], [60, 60, 90, 90]],
                              conf=[0.14, 0.97], cls=[0, 1],
                              names=TWO_CLASS, target_class="ring_current")
    boxes = detector.all_boxes(_make_frame(), conf_floor=0.10)
    assert [b[5] for b in boxes] == ["ring_next", "ring_current"]   # best conf first
