"""mountnav.viewer.detector_config tests (2026-08-17) - only the pure
`build_detector` config-dispatch logic; real HSV/DINO construction is
already covered by tests/test_baseline_cv.py and tests/test_dino_head.py,
so this just checks the dispatch/error paths, not detection itself."""
from __future__ import annotations

import pytest

from mountnav.viewer.detector_config import build_detector


def test_build_detector_none_kind_returns_none():
    assert build_detector({"kind": "none"}) is None


def test_build_detector_unknown_kind_raises():
    with pytest.raises(ValueError, match="unknown detector kind"):
        build_detector({"kind": "not_a_real_kind"})


def test_build_detector_hsv_kind_builds_hsv_ring_detector():
    from mountnav.perception.baseline_cv import HsvRingDetector

    detector = build_detector({
        "kind": "hsv", "hsv_lower": (8, 85, 95), "hsv_upper": (25, 250, 245),
        "close_kernel_px": 5, "min_circularity": 0.3,
    })

    assert isinstance(detector, HsvRingDetector)
