"""HSV ring detector, Stage 0 perception (PROJECT.md §6 Phase 3): "HSV ring
detector with a geometric plausibility check (aspect ratio, area vs expected
range)." Also adds circularity (`min_circularity`, opt-in) on top of that -
color alone isn't unique to the ring in a full 3D scene, and aspect ratio is
too weak a shape check on its own (a square or star-shaped blob can match it
by chance); circularity is a real geometric filter that those can't fake.

The ring's actual color has never been measured (checked PROJECT.md and
docs/devlog.md - no HSV/color reference exists anywhere in the project
yet). So `hsv_lower`/`hsv_upper` are required constructor arguments, not a
hardcoded "WoW ring color" default - this detector is a real, generic,
tested color+shape detector; calibrating it against the actual game is a
separate empirical step (same shape as V7's mouse-counts-per-degree
calibration), logged as open in docs/devlog.md.

Frozen backbone + small heads (D1) will eventually replace this; this
Stage-0 baseline exists to unblock the loop/tracker/pursuit machinery and,
later, to auto-label a training set for that head (Phase 4).
"""
from __future__ import annotations

import math
from time import perf_counter

import cv2
import numpy as np

from mountnav.schemas import Frame, Perception


def _circularity(contour: np.ndarray) -> float:
    """1.0 for a perfect circle, well below that for blobby/irregular
    shapes - unlike aspect ratio, which a non-circular blob can easily
    match by chance (a star or a square both have aspect ~1.0)."""
    area = cv2.contourArea(contour)
    perimeter = cv2.arcLength(contour, True)
    if perimeter == 0:
        return 0.0
    return 4 * math.pi * area / (perimeter ** 2)


def _color_mask(hsv: np.ndarray, lower: tuple[int, int, int],
                 upper: tuple[int, int, int]) -> np.ndarray:
    lo = np.array(lower, dtype=np.uint8)
    hi = np.array(upper, dtype=np.uint8)
    if lo[0] <= hi[0]:
        return cv2.inRange(hsv, lo, hi)
    # hue wraps past 179 (e.g. a red range spanning both ends of the wheel)
    mask_a = cv2.inRange(hsv, np.array([0, lo[1], lo[2]], dtype=np.uint8),
                          np.array([hi[0], hi[1], hi[2]], dtype=np.uint8))
    mask_b = cv2.inRange(hsv, np.array([lo[0], lo[1], lo[2]], dtype=np.uint8),
                          np.array([179, hi[1], hi[2]], dtype=np.uint8))
    return mask_a | mask_b


class HsvRingDetector:
    def __init__(self, hsv_lower: tuple[int, int, int], hsv_upper: tuple[int, int, int],
                 min_area_px: float = 200.0, max_area_px: float = 200_000.0,
                 min_aspect: float = 0.5, max_aspect: float = 2.0,
                 close_kernel_px: int = 0, min_circularity: float = 0.0) -> None:
        self.hsv_lower = hsv_lower
        self.hsv_upper = hsv_upper
        self.min_area_px = min_area_px
        self.max_area_px = max_area_px
        self.min_aspect = min_aspect
        self.max_aspect = max_aspect
        # Color alone isn't unique to the ring in a full 3D scene (other
        # props, lighting, terrain can land in the same hue range) - aspect
        # ratio is a weak shape filter since non-circular blobs (a square,
        # a star) can easily match it by chance. Circularity is a real
        # geometric check on top: 0.0 = disabled (default, matches every
        # existing calibration/test), opt in explicitly once color/close
        # tuning alone isn't discriminative enough.
        self.min_circularity = min_circularity
        # Real rims often only partly pass the color mask (uneven lighting,
        # a gradient trim/glow) - findContours then sees several small
        # fragments of the rim, not one ring-shaped contour, so "pick the
        # largest" grabs a small piece instead of the whole thing (small
        # apparent radius, right-ish position - see docs/devlog.md). A
        # morphological close (dilate then erode) bridges gaps up to about
        # close_kernel_px wide *before* contours are extracted, merging
        # nearby fragments back into one contour. 0 = disabled (default -
        # matches every existing calibration/test, opt in explicitly).
        self.close_kernel_px = close_kernel_px

    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        h, w = frame.image.shape[:2]

        hsv = cv2.cvtColor(frame.image, cv2.COLOR_RGB2HSV)
        mask = _color_mask(hsv, self.hsv_lower, self.hsv_upper)
        if self.close_kernel_px > 0:
            kernel = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (self.close_kernel_px, self.close_kernel_px))
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        best = None
        best_area = 0.0
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < self.min_area_px or area > self.max_area_px:
                continue
            _, _, bw, bh = cv2.boundingRect(contour)
            if bh == 0:
                continue
            aspect = bw / bh
            if aspect < self.min_aspect or aspect > self.max_aspect:
                continue
            if self.min_circularity > 0.0 and _circularity(contour) < self.min_circularity:
                continue
            if area > best_area:
                best_area = area
                best = contour

        if best is None:
            target_uv = None
            target_scale = 0.0
            target_visible_p = 0.0
        else:
            moments = cv2.moments(best)
            cx = moments["m10"] / moments["m00"]
            cy = moments["m01"] / moments["m00"]
            target_uv = ((cx - w / 2) / (w / 2), (cy - h / 2) / (h / 2))
            apparent_radius_px = math.sqrt(best_area / math.pi)
            target_scale = math.log(apparent_radius_px)
            target_visible_p = 1.0

        latency_ms = (perf_counter() - t_start) * 1000.0
        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=target_uv, target_scale=target_scale,
                           target_visible_p=target_visible_p, traversability=None)
