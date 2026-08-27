"""Stage 1 -> 2: run the detectors, keep everything they emit.

This module has exactly one job and deliberately does nothing else. It does
not filter, de-duplicate, localise, arbitrate classes, or fuse. Every one of
those is a DECISION, and putting a decision here is how the previous design
ended up with its selection logic spread across `perception/fallback.py`,
`perception/coherence.py`, `perception/boxes.py` and `policy/features.py` with
no single owner.

Two things it does do, because they are lossless:

- **One DINOv2 forward for all heads.** `TrainedHeadDetector.detect()` ran the
  backbone once per head on an identical image; measured 2026-08-25 that cost
  12.01 ms for the pair against 5.83 ms shared, bit-identical output.
- **Record what could not be captured raw** (`Observation.losses`), so an
  irreducible loss is never later mistaken for a choice.
"""
from __future__ import annotations

from time import perf_counter

import numpy as np
import torch

from mountnav.perception.dino_head import extract_patch_grid
from mountnav.perception.trained_head import TrainedHeadDetector
from mountnav.perception_v2.config import PerceptionConfig
from mountnav.perception_v2.types import Box, Observation, PatchGrid, Preprocess
from mountnav.schemas import Frame


class Observer:
    """Holds the detectors and produces raw `Observation`s.

    `heads` maps a ring class to its trained head; they must share a backbone
    (they do when built normally - `shared_backbone` hands out one trunk per
    model/device/precision), which is what makes the single forward valid.
    """

    def __init__(self, yolo, heads: dict[str, TrainedHeadDetector],
                 config: PerceptionConfig | None = None) -> None:
        self.yolo = yolo
        self.heads = dict(heads)
        self.config = config or PerceptionConfig()
        if self.heads:
            first = next(iter(self.heads.values()))
            for name, h in self.heads.items():
                if h.model is not first.model or h.grid_target != first.grid_target:
                    raise ValueError(
                        f"head {name!r} does not share the backbone/grid of the "
                        f"others; one forward pass cannot serve them all")
            self._ref = first
        else:
            self._ref = None

    # -- losses we cannot avoid, named so they are never mistaken for choices
    def _losses(self) -> tuple[str, ...]:
        c = self.config
        out = [
            f"ultralytics NMS still runs at iou={c.yolo_iou}; box count had NOT "
            f"converged there (12.3 @0.70 -> 21.8 @0.90 -> 26.9 @0.95 -> 38.2 "
            f"@0.99), so unknown suppression remains",
            "yolo resizes the frame to its own imgsz before inference",
        ]
        if self._ref is not None:
            out.append(f"dino resizes the frame to {self._ref.grid_target} "
                       f"before patch extraction")
        return tuple(out)

    def observe(self, frame: Frame) -> Observation:
        h, w = frame.image.shape[:2]
        lat: list[tuple[str, float]] = []
        pre: list[Preprocess] = []

        t0 = perf_counter()
        boxes = self._yolo_boxes(frame, w, h)
        lat.append(("yolo", (perf_counter() - t0) * 1000.0))
        pre.append(Preprocess("yolo", self._yolo_imgsz(), (h, w)))

        t1 = perf_counter()
        grids = self._grids(frame)
        if self.heads:
            lat.append(("dino", (perf_counter() - t1) * 1000.0))
            pre.append(Preprocess("dino", tuple(self._ref.grid_target), (h, w)))

        return Observation(
            seq=frame.seq, t_capture=frame.t_capture, frame_hw=(h, w),
            boxes=boxes, grids=grids, preprocess=tuple(pre),
            latency_ms=tuple(lat), losses=self._losses())

    # -- detectors ---------------------------------------------------------
    def _yolo_imgsz(self) -> tuple[int, int]:
        sz = getattr(getattr(self.yolo.model, "overrides", {}), "get", lambda *_: None)("imgsz")
        if isinstance(sz, int):
            return (sz, sz)
        if isinstance(sz, (list, tuple)) and len(sz) == 2:
            return tuple(int(x) for x in sz)
        return (640, 640)          # ultralytics default

    def _yolo_boxes(self, frame: Frame, w: int, h: int) -> tuple[Box, ...]:
        """Every box the model emits at the loosest settings it accepts.

        Measured 2026-08-25: the v1 cache's conf=0.10 kept a mean of 1.3
        boxes/frame against 38.2 available - ~97% discarded before any
        decision could weigh it - and the filtering saved no time at all
        (11.6 ms vs 11.7 ms)."""
        c = self.config
        res = self.yolo.model.predict(
            frame.image, conf=c.yolo_conf, iou=c.yolo_iou, max_det=c.yolo_max_det,
            verbose=False, device=self.yolo.device)[0]
        # ONE transfer, then iterate on CPU. Indexing the result tensors per
        # box forces a GPU->CPU sync each time; at v1's 1.3 boxes/frame that
        # was invisible, at 37 it costs ~28 ms/frame (measured 2026-08-25:
        # yolo 36.7ms -> 8.9ms). Keeping every box makes the access pattern,
        # not the detector settings, the thing that matters.
        xyxy = res.boxes.xyxy.cpu().numpy()
        confs = res.boxes.conf.cpu().numpy()
        clss = res.boxes.cls.cpu().numpy()
        out = []
        for (x1, y1, x2, y2), cf, cl in zip(xyxy, confs, clss):
            out.append(Box(
                u=float(((x1 + x2) / 2 / w) * 2 - 1),
                v=float(((y1 + y2) / 2 / h) * 2 - 1),
                w=float((x2 - x1) / w * 2),
                h=float((y2 - y1) / h * 2),
                conf=float(cf),
                cls=self.yolo.class_name(cl),
                detector="yolo"))
        return tuple(out)

    def _grids(self, frame: Frame) -> tuple[PatchGrid, ...]:
        """Full score grid per head from ONE backbone forward.

        Stored whole, not thresholded: a threshold applied here could only
        ever be raised later, which is precisely what made the low end of the
        DINO sweep unreachable from the v1 cache and forced a recompute."""
        if not self.heads:
            return ()
        ref = self._ref
        patches, gh, gw = extract_patch_grid(ref.model, ref.processor,
                                             frame.image, ref.grid_target)
        tensor = torch.from_numpy(patches).to(ref.device)
        out = []
        with torch.no_grad():
            for cls, head in self.heads.items():
                scores = torch.sigmoid(head.head(tensor)).cpu().numpy()
                out.append(PatchGrid(cls=cls, detector="dino", gh=gh, gw=gw,
                                     scores=np.ascontiguousarray(scores, dtype=np.float32)))
        return tuple(out)

    @property
    def grid_shape(self) -> tuple[int, int]:
        """(gh, gw) — needed by `ObservationWriter` before the first frame."""
        if self._ref is None:
            return (0, 0)
        gt = self._ref.grid_target
        patch = getattr(self._ref.model.config, "patch_size", 14)
        return (gt[0] // patch, gt[1] // patch)
