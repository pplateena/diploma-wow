"""mountnav.viewer.rim_color tests (2026-08-17) - extracted unchanged from
scripts/label_frames.py, previously untested directly."""
from __future__ import annotations

import numpy as np

from mountnav.viewer.rim_color import sample_rim_hsv


def test_sample_rim_hsv_prefers_saturated_rim_over_gray_core():
    # whole bbox red (highly saturated), central square gray (unsaturated) -
    # the "hollow interior" the ring's rim color must not be sampled from
    image = np.zeros((20, 20, 3), dtype=np.uint8)
    image[:, :] = [255, 0, 0]
    image[5:15, 5:15] = [128, 128, 128]

    result = sample_rim_hsv(image, 0, 0, 20, 20)

    assert result is not None
    hue, sat, val = result
    assert sat > 200  # came from the red rim band, not the gray core


def test_sample_rim_hsv_zero_size_bbox_returns_none():
    image = np.zeros((10, 10, 3), dtype=np.uint8)

    assert sample_rim_hsv(image, 5, 5, 5, 5) is None


def test_sample_rim_hsv_tiny_bbox_falls_back_to_whole_region_not_crash():
    image = np.full((10, 10, 3), 200, dtype=np.uint8)
    image[:, :] = [10, 200, 200]  # saturated, uniform - nothing left "outside the core" either way

    result = sample_rim_hsv(image, 0, 0, 2, 2)

    assert result is not None
