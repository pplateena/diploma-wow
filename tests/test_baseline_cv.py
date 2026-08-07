"""HSV ring detector tests (PROJECT.md §6 Phase 3). Synthetic images only -
no real WoW screenshot exists to test the actual ring color against yet
(see baseline_cv.py's module docstring)."""
from __future__ import annotations

import cv2
import numpy as np

from mountnav.perception.baseline_cv import HsvRingDetector
from mountnav.schemas import Frame

SIZE = 200
GREEN_LOWER = (50, 100, 100)
GREEN_UPPER = (70, 255, 255)


def make_frame(image: np.ndarray, seq: int = 1) -> Frame:
    return Frame(seq=seq, t_capture=0.0, image=image, telem=None)


def blank_image() -> np.ndarray:
    return np.zeros((SIZE, SIZE, 3), dtype=np.uint8)


def test_detects_plausible_colored_blob():
    image = blank_image()
    cv2.circle(image, (120, 80), 25, (0, 255, 0), thickness=-1)  # RGB green
    frame = make_frame(image)

    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER)
    result = detector.detect(frame)

    assert result.target_visible_p == 1.0
    assert result.target_uv is not None
    u, v = result.target_uv
    # center at (120, 80) in a 200x200 image, normalized around image center
    assert 0.1 < u < 0.3
    assert -0.3 < v < -0.1
    assert result.seq == 1


def test_no_match_in_blank_image():
    frame = make_frame(blank_image())
    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER)
    result = detector.detect(frame)

    assert result.target_visible_p == 0.0
    assert result.target_uv is None


def test_too_small_blob_rejected_by_area_plausibility():
    image = blank_image()
    cv2.circle(image, (100, 100), 3, (0, 255, 0), thickness=-1)  # ~28px area
    frame = make_frame(image)

    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER, min_area_px=200.0)
    result = detector.detect(frame)

    assert result.target_visible_p == 0.0


def test_elongated_blob_rejected_by_aspect_plausibility():
    image = blank_image()
    cv2.rectangle(image, (20, 95), (180, 105), (0, 255, 0), thickness=-1)  # wide, thin
    frame = make_frame(image)

    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER, max_aspect=2.0)
    result = detector.detect(frame)

    assert result.target_visible_p == 0.0
