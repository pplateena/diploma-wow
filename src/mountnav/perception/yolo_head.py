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

from mountnav.perception.boxes import dedupe_boxes
from mountnav.perception.dino_head import default_device
from mountnav.schemas import Frame, Perception

DEFAULT_CONF_THRESHOLD = 0.25  # scripts/train_yolo.py's holdout sweep: best fp_rate/recall
                                # tradeoff on the 2026-08-21 run (fp_rate 0.08 at ~74% recall) -
                                # re-sweep with --eval-only if the training set changes materially


#: The class `detect()` steers at when the weights are multi-class. Named,
#: not an index, because index order is a property of whichever dataset the
#: weights came from - see scripts/hybrid/prepare_yolo_dataset.py's CLASS_IDS.
DEFAULT_TARGET_CLASS = "ring_current"


class YoloRingDetector:
    def __init__(self, weights_path, conf_threshold: float = DEFAULT_CONF_THRESHOLD,
                 device: str | None = None,
                 target_class: str | None = DEFAULT_TARGET_CLASS) -> None:
        """`target_class` restricts `detect()` to one class.

        Load-bearing since the two-class weights exist (2026-08-23):
        `detect()` used to take the single highest-confidence box of *any*
        class, so a `ring_next` box outscoring the current one would steer
        the bot at the wrong ring - reintroducing, at the very last step, the
        exact multi-ring failure the two-class split was built to remove.

        Ignored when the weights don't carry that class name (the mvp
        single-class `ring` weights), so both generations load unchanged."""
        from ultralytics import YOLO  # deferred - ultralytics is only needed if this is used

        self.conf_threshold = conf_threshold
        self.device = device or default_device()
        self.model = YOLO(str(weights_path))
        self.model.to(self.device)
        self.names = dict(self.model.names)
        self.target_class = target_class
        self.target_class_id = next(
            (i for i, name in self.names.items() if name == target_class), None)

    def class_name(self, class_id: int) -> str:
        return self.names.get(int(class_id), str(class_id))

    def _keep(self, class_id) -> bool:
        """Whether a detection of this class is what `detect()` steers at."""
        return self.target_class_id is None or int(class_id) == self.target_class_id

    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        h, w = frame.image.shape[:2]
        result = self.model.predict(frame.image, conf=self.conf_threshold, verbose=False,
                                     device=self.device)[0]
        latency_ms = (perf_counter() - t_start) * 1000.0

        candidates = [i for i in range(len(result.boxes))
                      if self._keep(result.boxes.cls[i])]
        if not candidates:
            return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                               target_uv=None, target_scale=0.0, target_visible_p=0.0,
                               traversability=None)

        best = max(candidates, key=lambda i: float(result.boxes.conf[i]))
        conf = float(result.boxes.conf[best])
        x1, y1, x2, y2 = (float(v) for v in result.boxes.xyxy[best])

        u = ((x1 + x2) / 2 / w) * 2 - 1
        v = ((y1 + y2) / 2 / h) * 2 - 1
        apparent_radius_px = math.sqrt(max((x2 - x1) * (y2 - y1), 1.0) / math.pi)
        target_scale = math.log(apparent_radius_px)

        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=(u, v), target_scale=target_scale, target_visible_p=conf,
                           traversability=None)

    def all_boxes(self, frame: Frame, conf_floor: float = 0.10,
                  dedupe_ios: float = 0.0, dedupe_mode: str = "best"
                  ) -> list[tuple[float, float, float, float, float, str]]:
        """Every box above `conf_floor` - independent of `self.
        conf_threshold` (the live-detection operating point) - for
        display/eyeballing (docs/deprecated/planning/DONE_label_view_detections_tasks.md), not
        part of the `Detector` protocol. Returns (u, v, conf, w_norm,
        h_norm, class_name) tuples sorted best-confidence-first; w_norm/h_norm
        are box extents in the same [-1, 1]-span normalized scale as u/v.

        The class name is **appended**, so callers unpacking the first five
        fields keep working. Unlike `detect()` this returns every class -
        showing only what the decision path would steer at is the opposite
        of what a raw display is for.

        `dedupe_ios > 0` collapses nested duplicates that NMS's IoU test
        cannot reach (`mountnav.perception.boxes`); 0 (the default) returns
        the raw superset, which is what a detection cache should store."""
        h, w = frame.image.shape[:2]
        result = self.model.predict(frame.image, conf=conf_floor, verbose=False,
                                     device=self.device)[0]
        boxes = []
        for i in range(len(result.boxes)):
            x1, y1, x2, y2 = (float(v) for v in result.boxes.xyxy[i])
            conf = float(result.boxes.conf[i])
            u = ((x1 + x2) / 2 / w) * 2 - 1
            v = ((y1 + y2) / 2 / h) * 2 - 1
            boxes.append((u, v, conf, (x2 - x1) / w * 2, (y2 - y1) / h * 2,
                          self.class_name(result.boxes.cls[i])))
        boxes.sort(key=lambda b: -b[2])
        return dedupe_boxes(boxes, dedupe_ios, dedupe_mode) if dedupe_ios > 0 else boxes
