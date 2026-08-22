"""Fallback detector composition (2026-08-21, user request): try one
detector first, fall back to a second only when the first finds nothing.

Motivating case: YOLO is precise when it fires but has lower recall on
hard frames (occlusion, unusual lighting); the DINO trained head is worse
on position/size but catches more of those hard cases. "Use YOLO when it
works, trained head when it doesn't" combines each one's actual strength
instead of picking one detector to be wrong about.

Deliberately generic over `Detector` - not YOLO/DINO-specific - so it
composes any two detectors, including nesting (a fallback of fallbacks).
"""
from __future__ import annotations

from time import perf_counter

from mountnav.perception.base import Detector
from mountnav.schemas import Frame, Perception


class FallbackDetector:
    def __init__(self, primary: Detector, secondary: Detector) -> None:
        self.primary = primary
        self.secondary = secondary

    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        result = self.primary.detect(frame)
        if result.target_uv is None:
            result = self.secondary.detect(frame)
        latency_ms = (perf_counter() - t_start) * 1000.0
        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=result.target_uv, target_scale=result.target_scale,
                           target_visible_p=result.target_visible_p,
                           traversability=result.traversability)
