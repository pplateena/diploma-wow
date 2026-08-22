"""YOLO ring detector (supervisor-requested comparison against the DINO
trained head, docs/devlog.md 2026-08-21) - `scripts/prepare_yolo_dataset.py`
+ `scripts/train_yolo.py` produce the weights this wraps.

Same `Detector` protocol (`.detect(frame) -> Perception`) as
`DinoRingDetector`/`TrainedHeadDetector`, and the exact same `target_uv`/
`target_scale` conventions (normalized [-1, 1] center, log apparent-radius
scale) so it's a drop-in for `Tracker`/`PurePursuit` downstream - only
*how a detection is produced* differs. Structurally simpler than the DINO
detectors: YOLO regresses a box directly, so there's no score-field/flood-
fill localization step, no separate region_threshold/size_threshold - a
single confidence threshold on the top box does the whole job (mirrors
this project's existing "one ring in view at a time" assumption, same as
`localize_from_scores` always picking the single best-scoring patch as its
seed).
"""
from __future__ import annotations

import math
from time import perf_counter

from mountnav.perception.dino_head import default_device
from mountnav.schemas import Frame, Perception

DEFAULT_CONF_THRESHOLD = 0.25  # scripts/train_yolo.py's holdout sweep: best fp_rate/recall
                                # tradeoff on the 2026-08-21 run (fp_rate 0.08 at ~74% recall) -
                                # re-sweep with --eval-only if the training set changes materially


class YoloRingDetector:
    def __init__(self, weights_path, conf_threshold: float = DEFAULT_CONF_THRESHOLD,
                 device: str | None = None) -> None:
        from ultralytics import YOLO  # deferred - ultralytics is only needed if this is used

        self.conf_threshold = conf_threshold
        self.device = device or default_device()
        self.model = YOLO(str(weights_path))
        self.model.to(self.device)

    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        h, w = frame.image.shape[:2]
        result = self.model.predict(frame.image, conf=self.conf_threshold, verbose=False,
                                     device=self.device)[0]
        latency_ms = (perf_counter() - t_start) * 1000.0

        if len(result.boxes) == 0:
            return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                               target_uv=None, target_scale=0.0, target_visible_p=0.0,
                               traversability=None)

        best = int(result.boxes.conf.argmax())
        conf = float(result.boxes.conf[best])
        x1, y1, x2, y2 = (float(v) for v in result.boxes.xyxy[best])

        u = ((x1 + x2) / 2 / w) * 2 - 1
        v = ((y1 + y2) / 2 / h) * 2 - 1
        apparent_radius_px = math.sqrt(max((x2 - x1) * (y2 - y1), 1.0) / math.pi)
        target_scale = math.log(apparent_radius_px)

        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=(u, v), target_scale=target_scale, target_visible_p=conf,
                           traversability=None)
