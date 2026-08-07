"""Detector interface. Two real implementations now exist (`baseline_cv.
HsvRingDetector`, `dino_head.DinoRingDetector`) - same reasoning as
`capture.base.Grabber`/`actuation.base.Actuator`: a Protocol is only worth
it once there's more than one implementor to share it."""
from __future__ import annotations

from typing import Protocol

from mountnav.schemas import Frame, Perception


class Detector(Protocol):
    def detect(self, frame: Frame) -> Perception: ...
