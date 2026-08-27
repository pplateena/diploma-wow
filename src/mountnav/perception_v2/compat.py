"""Expose a `Perceiver` through the old single-target `Detector` protocol.

Migration only. The v1 protocol is `detect(Frame) -> Perception`, one target,
no class — so a v2 perceiver has to be pinned to one ring class to fit
through it, and the other class's answer is discarded at the boundary. That
loss is the reason this is a temporary adapter and not the destination:
callers that want both classes should take `Detection` directly.

`Perception.target_visible_p` carries the DECISION's score, not a detector
confidence, since the two detectors' confidences are not comparable
(the head's saturates at 0.599 against YOLO's 0.895 median).
"""
from __future__ import annotations

from time import perf_counter

from mountnav.perception_v2.pipeline import Perceiver
from mountnav.schemas import Frame, Perception


class PerceiverDetector:
    """`Detector`-shaped view of one ring class of a `Perceiver`."""

    def __init__(self, perceiver: Perceiver, cls: str = "current") -> None:
        self.perceiver = perceiver
        self.cls = cls

    def detect(self, frame: Frame) -> Perception:
        t0 = perf_counter()
        det = self.perceiver.perceive(frame)
        c = det.of(self.cls)
        scale = 0.0
        if c is not None and c.extent is not None:
            scale = float(max(abs(c.extent[0]), abs(c.extent[1])))
        return Perception(
            seq=frame.seq, t_infer_end=perf_counter(),
            latency_ms=(perf_counter() - t0) * 1000.0,
            target_uv=(c.uv if c is not None else None),
            target_scale=scale,
            target_visible_p=(c.confidence if c is not None else 0.0),
            traversability=None)

    # passthroughs so the viewer's raw-display pipelines keep working
    def score_grid(self, frame: Frame):
        obs = self.perceiver.observer.observe(frame)
        g = obs.grid(self.cls)
        if g is None:
            raise ValueError(f"no grid for class {self.cls!r}")
        return g.scores, g.gh, g.gw

    def all_boxes(self, frame: Frame, conf_floor: float = 0.10, **_kw):
        obs = self.perceiver.observer.observe(frame)
        return [(b.u, b.v, b.conf, b.w, b.h, b.cls)
                for b in obs.boxes if b.conf >= conf_floor]
