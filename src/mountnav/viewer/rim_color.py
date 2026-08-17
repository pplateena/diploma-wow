"""Representative rim-color sampling for a labeled bbox - extracted from
scripts/label_frames.py unchanged (2026-08-17), reused by the merged
viewer/labeler's click-to-bbox flow in both random-batch and timeline mode.
"""
from __future__ import annotations

import cv2
import numpy as np

_CORE_FRACTION = 0.5  # central square (by side length) excluded as "hollow interior"
_TOP_SATURATION_PCT = 90  # sample from the most-saturated 10% of rim-band pixels


def sample_rim_hsv(image: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> list[float] | None:
    """Representative rim color within a bbox: excludes the central square
    (the hollow interior - background, not ring material) and, among what's
    left, prefers the most saturated pixels (more likely the bright rim
    itself than duller background still inside the box's corners)."""
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return None
    core_x0 = x0 + int(bw * (1 - _CORE_FRACTION) / 2)
    core_x1 = x0 + int(bw * (1 + _CORE_FRACTION) / 2)
    core_y0 = y0 + int(bh * (1 - _CORE_FRACTION) / 2)
    core_y1 = y0 + int(bh * (1 + _CORE_FRACTION) / 2)

    region = image[y0:y1, x0:x1]
    hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV).reshape(-1, 3).astype(np.float64)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    core_mask = (xx >= core_x0) & (xx < core_x1) & (yy >= core_y0) & (yy < core_y1)
    rim_hsv = hsv[~core_mask.reshape(-1)]
    if rim_hsv.size == 0:
        rim_hsv = hsv  # degenerate (tiny) bbox: nothing left outside the core, use it all
    if rim_hsv.size == 0:
        return None

    sat = rim_hsv[:, 1]
    threshold = np.percentile(sat, _TOP_SATURATION_PCT)
    top = rim_hsv[sat >= threshold]
    if top.size == 0:
        top = rim_hsv
    return np.median(top, axis=0).tolist()
