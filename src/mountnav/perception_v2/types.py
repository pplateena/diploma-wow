"""Stage types for perception_v2. See `docs/PERCEPTION_V2.md`.

Four stages, four types, each separately inspectable:

    Frame -> Observation -> Decision -> Detection

The governing rule is **no data loss and no assumptions before the decision**.
An `Observation` is everything the detectors emitted, at the loosest settings
they allow; nothing is filtered, de-duplicated, localised or fused on the way
in. Measured 2026-08-25: the old cache stored a mean of 1.3 YOLO boxes per
frame against 38.2 available, i.e. it discarded ~97% of the detector's output
before any decision could weigh it — and relaxing the filters costs 11.7 ms
against 11.6, nothing.

Every type is frozen and built from tuples rather than dicts, so it is
hashable, cheap to copy, and cannot be mutated behind a caller's back.
Coordinates follow the project convention: normalized `[-1, 1]`, origin at
screen centre, extents in the same units.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass(frozen=True)
class Box:
    """One detector box, exactly as emitted. `conf` is the detector's own raw
    score — never rescaled, never compared across detectors without an
    explicit, recorded calibration (the head's old `visible_p` saturated at
    0.599 while YOLO's median was 0.895, and every comparison that used them
    together was silently deciding by detector identity)."""
    u: float
    v: float
    w: float
    h: float
    conf: float
    cls: str | None
    detector: str

    @property
    def uv(self) -> tuple[float, float]:
        return (self.u, self.v)

    @property
    def area(self) -> float:
        return abs(self.w * self.h)


@dataclass(frozen=True)
class PatchGrid:
    """A head's full score grid — every cell, not a thresholded subset.

    Stored whole because a threshold applied at record time can only ever be
    raised later, never lowered: that is what forced a re-measure when the
    0.5/0.7 end of the DINO sweep turned out to be unreachable from the cache.
    576 float32 per head per frame is ~2.3 KB; there is no reason to quantise.
    """
    cls: str
    detector: str
    gh: int
    gw: int
    scores: np.ndarray          # (gh*gw,) float32, raw sigmoid output

    def cell_uv(self, idx: int) -> tuple[float, float]:
        """Centre of cell `idx` in normalized screen coords."""
        r, c = divmod(int(idx), self.gw)
        return ((c + 0.5) / self.gw * 2 - 1, (r + 0.5) / self.gh * 2 - 1)

    def cell_extent(self) -> tuple[float, float]:
        return (2.0 / self.gw, 2.0 / self.gh)

    def above(self, threshold: float) -> np.ndarray:
        """Flat indices of cells at or above `threshold`."""
        return np.flatnonzero(self.scores >= threshold)


@dataclass(frozen=True)
class Preprocess:
    """What each detector was actually fed. Recorded because the mapping from
    model space back to screen space is otherwise unreconstructible, and a
    silent resize is an assumption like any other."""
    detector: str
    input_hw: tuple[int, int]
    source_hw: tuple[int, int]


@dataclass(frozen=True)
class Observation:
    """Stage 2 — raw detector output for one frame. No fusion, no filtering.

    `losses` names what could NOT be captured raw, so an irreducible loss is
    never mistaken for a choice. Currently: ultralytics applies NMS internally
    even at iou=0.99 (box count was still climbing at 38.2 there, so it has
    not converged), and both detectors resize the frame to their own input
    resolution.
    """
    seq: int
    t_capture: float
    frame_hw: tuple[int, int]
    boxes: tuple[Box, ...]
    grids: tuple[PatchGrid, ...]
    preprocess: tuple[Preprocess, ...] = ()
    latency_ms: tuple[tuple[str, float], ...] = ()
    losses: tuple[str, ...] = ()

    def grid(self, cls: str) -> PatchGrid | None:
        return next((g for g in self.grids if g.cls == cls), None)

    def boxes_of(self, cls: str) -> tuple[Box, ...]:
        return tuple(b for b in self.boxes if b.cls in (cls, f"ring_{cls}"))


@dataclass(frozen=True)
class Candidate:
    """One possible answer for one class, with the evidence that produced it.

    `evidence` and `scores` are kept so a decision can be re-read rather than
    re-derived: the reason a candidate won has to survive into the record, or
    every "why did it steer there" question becomes inference again.
    """
    cls: str
    uv: tuple[float, float]
    extent: tuple[float, float] | None
    evidence: tuple[str, ...]                    # detectors supporting it
    scores: tuple[tuple[str, float], ...]        # per-source raw score
    score: float                                 # the decision's own score
    rule: str                                    # what produced this candidate


@dataclass(frozen=True)
class ClassDecision:
    cls: str
    chosen: Candidate | None
    considered: tuple[Candidate, ...]
    rule: str                                    # why the winner won, or why none did


@dataclass(frozen=True)
class Decision:
    """Stage 3 — the selection, with everything it looked at."""
    seq: int
    classes: tuple[ClassDecision, ...]

    def of(self, cls: str) -> ClassDecision | None:
        return next((c for c in self.classes if c.cls == cls), None)


@dataclass(frozen=True)
class ClassDetection:
    cls: str
    uv: tuple[float, float] | None
    extent: tuple[float, float] | None
    confidence: float
    present: bool


@dataclass(frozen=True)
class Detection:
    """Stage 4 — what leaves perception and enters the policy.

    This is the ONLY type `policy/` may import. Its shape is itself a
    decision, not a given: collapsing a distribution of patch mass and boxes
    to one point per class is an assumption, and it is recorded here rather
    than buried so that widening it later is a visible change.
    """
    seq: int
    t_capture: float
    classes: tuple[ClassDetection, ...]

    def of(self, cls: str) -> ClassDetection | None:
        return next((c for c in self.classes if c.cls == cls), None)
