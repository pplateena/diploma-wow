"""HSV ring detector tests (PROJECT.md §6 Phase 3). Synthetic images only -
no real WoW screenshot exists to test the actual ring color against yet
(see baseline_cv.py's module docstring)."""
from __future__ import annotations

import math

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


def _fragmented_ring(center=(100, 100), radius=60, thickness=12, arc_deg=30, gap_deg=15):
    """A rim broken into separate arcs, simulating a color mask that only
    catches part of a real rim under uneven lighting/a gradient trim."""
    image = blank_image()
    start = 0
    while start < 360:
        cv2.ellipse(image, center, (radius, radius), 0, start, start + arc_deg,
                     (0, 255, 0), thickness=thickness)
        start += arc_deg + gap_deg
    return image


def test_without_closing_fragmented_rim_yields_undersized_detection():
    frame = make_frame(_fragmented_ring())
    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER, min_area_px=10.0)
    result = detector.detect(frame)

    # finds *a* fragment, not the whole ring - center is off, size is tiny
    assert result.target_visible_p == 1.0
    u, v = result.target_uv
    assert abs(u) > 0.1 or abs(v) > 0.1  # true center is (0, 0)


def test_circularity_rejects_larger_non_circular_blob_in_favor_of_true_circle():
    image = blank_image()
    cv2.circle(image, (60, 60), 25, (0, 255, 0), thickness=-1)  # true target, area ~1963px
    # a bigger, but non-circular (star-ish), same-color blob elsewhere in frame
    star = np.array([[140, 20], [155, 45], [180, 50], [160, 70], [168, 95],
                      [140, 80], [112, 95], [120, 70], [100, 50], [125, 45]])
    cv2.fillPoly(image, [star], (0, 255, 0))  # area ~2630px - larger than the circle
    frame = make_frame(image)

    without_circularity = HsvRingDetector(GREEN_LOWER, GREEN_UPPER, min_area_px=10.0)
    result_no_filter = without_circularity.detect(frame)
    # without a shape filter, "pick largest area" grabs the star, not the circle
    u, v = result_no_filter.target_uv
    assert u > 0  # star is on the right half of the frame; circle is on the left

    with_circularity = HsvRingDetector(GREEN_LOWER, GREEN_UPPER, min_area_px=10.0,
                                        min_circularity=0.6)
    result_filtered = with_circularity.detect(frame)
    u, v = result_filtered.target_uv
    assert u < 0  # star rejected by circularity, true circle found instead


def test_close_kernel_merges_fragments_into_full_ring():
    frame = make_frame(_fragmented_ring())
    detector = HsvRingDetector(GREEN_LOWER, GREEN_UPPER, min_area_px=10.0, close_kernel_px=15)
    result = detector.detect(frame)

    assert result.target_visible_p == 1.0
    u, v = result.target_uv
    assert abs(u) < 0.02 and abs(v) < 0.02  # true center (0,0), now accurate
    apparent_radius_px = math.exp(result.target_scale)
    assert 55 < apparent_radius_px < 75  # true outer radius ~66px (was ~12px unmerged)
