"""Raw, un-fused multi-detection display pipelines (round 2,
docs/deprecated/planning/DONE_label_view_detections_tasks.md) - the single-target `Detector`
protocol (`detect(Frame) -> Perception`) stays untouched; this is
viewer-only display plumbing sitting alongside it.

Extraction itself lives on the detector classes as additive methods
(`YoloRingDetector.all_boxes`, `DinoRingDetector`/`TrainedHeadDetector.
score_grid`) so it's covered by their own tests with fake models/data.
This module mirrors `comparison.py`'s pipeline shape (`.id`/`.name`/
`.color`, one blocking per-frame call) for the two display modes:

- `BoxesPipeline` (`mode = "boxes"`): every YOLO box above a fixed, low
  display floor (independent of the detector's own live-detection
  `conf_threshold`) - a UI-side confidence slider then filters this
  already-computed list, no recomputation needed as it moves. Nested-box
  de-duplication (`mountnav.perception.boxes`) is applied the same way, as
  a *display-time* transform, so the de-duped and raw views of one frame
  can be toggled back and forth with no GPU work in between - which is the
  point of having the toggle at all (2026-08-23: eyeballing whether IoS
  de-duplication collapses only genuine duplicates and never two real
  rings).
- `ScoreGridPipeline` (`mode = "patch-scores"`): the whole per-patch score
  field (`dino`- or `trained`-kind configs), unfiltered - `score_alpha`
  below does the saturation-aware threshold->alpha mapping at *display*
  time, over the same cached raw array, for the same reason.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import numpy as np

from mountnav.perception.boxes import (
    DEFAULT_IOS_THRESHOLD, DEFAULT_MAX_AREA_RATIO, dedupe_boxes,
)
from mountnav.perception.coherence import CoherenceConfig, explain
from mountnav.viewer.label_colors import detector_class_color
from mountnav.perception.dino_head import DinoRingDetector
from mountnav.perception.trained_head import TrainedHeadDetector
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.schemas import Frame, Tick

YOLO_DISPLAY_FLOOR = 0.10  # matches scripts/cache_detections.py's CACHE_FLOOR_CONF


@dataclass(frozen=True)
class YoloBox:
    u: float
    v: float
    conf: float
    w_norm: float
    h_norm: float
    #: Detector class name (`ring_current`/`ring_next`), or "" for
    #: single-class weights. Appended last so 5-tuple construction from the
    #: mvp weights still works.
    cls: str = ""
    #: What the coherence pass decided - "selected" (the one `current` being
    #: steered at), "suppressed" (a `current` that lost the arbitration and
    #: was relabelled), or "" (untouched). Drives the outline colour ahead
    #: of `cls`.
    #:
    #: Convergence is *not* a role, it is `conf_other` below. A merged ring
    #: is usually also the selected one, and "selected is always hot-orange"
    #: has to outrank it - otherwise the green would win on nearly every
    #: frame and the one thing the colour exists to answer ("which ring is
    #: being steered at") would go unanswered.
    role: str = ""
    #: The *other* class's confidence when this box is a **convergence** -
    #: one ring the detector named both `current` and `next`. Set means
    #: converged: the outline goes green unless a role overrides it, and the
    #: caption shows both numbers.
    conf_other: float | None = None


def _union(a, b) -> tuple[float, float, float, float]:
    """Bounding box of two boxes, as (u, v, w, h)."""
    x0 = min(a.u - a.w_norm / 2, b.u - b.w_norm / 2)
    x1 = max(a.u + a.w_norm / 2, b.u + b.w_norm / 2)
    y0 = min(a.v - a.h_norm / 2, b.v - b.h_norm / 2)
    y1 = max(a.v + a.h_norm / 2, b.v + b.h_norm / 2)
    return (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0


def coherent_display(boxes: list[YoloBox], cfg: CoherenceConfig | None = None,
                     head_score=None) -> list[YoloBox]:
    """`boxes` after the coherence pass, each tagged with the role that
    decided its fate.

    Display-time and pure, exactly like `dedupe_boxes` above - the raw
    superset stays cached, so the culling can be toggled on and off over one
    frame with no GPU work in between. That toggle is the point: it is how
    you check whether a rule culled a real ring, which is the failure mode
    that matters and the one no aggregate metric shows.
    """
    tuples = [(b.u, b.v, b.conf, b.w_norm, b.h_norm, b.cls) for b in boxes]
    rec = explain(tuples, cfg, head_score)

    # a converged pair is replaced by one merged outline carrying both
    # confidences, rather than the two overlapping ones that hid the problem
    # the surviving half of a converged pair keeps its identity (and so its
    # role) but is redrawn as the union of the two, carrying both numbers
    merged: dict[int, tuple[float, float, float, float, float]] = {}
    for cur, nxt in rec.converged:
        survivor, other = (cur, nxt) if cur[2] >= nxt[2] else (nxt, cur)
        u, v, w, h = _union(YoloBox(*cur), YoloBox(*nxt))
        merged[id(survivor)] = (u, v, w, h, other[2])

    suppressed = {id(b) for b in rec.suppressed}
    out: list[YoloBox] = []
    for box in rec.boxes:
        role = ("selected" if box is rec.selected
                else "suppressed" if id(box) in suppressed else "")
        u, v, w, h, conf_other = merged.get(
            id(box), (box[0], box[1], box[3], box[4], None))
        out.append(YoloBox(u, v, box[2], w, h, box[5] if len(box) > 5 else "",
                           role, conf_other))
    return out


@dataclass(frozen=True)
class ScoreGrid:
    score: np.ndarray  # (gh*gw,), raw - dino's cosine_score range or trained's sigmoid [0,1]
    gh: int
    gw: int


def score_alpha(score: float, threshold: float) -> float:
    """Saturation-aware display alpha: a linear ramp over the raw [0, 1]-
    ish score would look nearly binary (the trained head's
    DEFAULT_SCORE_THRESHOLD docstring: median score on real rim patches is
    0.995) - ramps from the display `threshold` to the score range's own
    max (1.0) instead, clamped to [0, 1]. `threshold >= 1.0` is a
    degenerate edge (an all-or-nothing display cutoff at the ceiling)."""
    if threshold >= 1.0:
        return 1.0 if score >= 1.0 else 0.0
    return max(0.0, min(1.0, (score - threshold) / (1.0 - threshold)))


class BoxesPipeline:
    mode = "boxes"

    def __init__(self, id: int, name: str, color: str, detector: YoloRingDetector,
                 conf_floor: float = YOLO_DISPLAY_FLOOR) -> None:
        self.id = id
        self.name = name
        self.color = color
        self.detector = detector
        self.conf_floor = conf_floor  # compute-time floor - never changes what's fetched
        # display-time-only filter over the already-computed list below -
        # freely mutable (a UI slider/entry writes this directly) without
        # ever triggering a recompute; starts equal to conf_floor (show
        # everything that was fetched) unless the caller raises it.
        self.display_min_conf = conf_floor
        # 0 = off (show YOLO's raw output). Display-time only, same as
        # display_min_conf: flipping it re-filters the cached box list.
        self.display_dedupe_ios = 0.0
        self.display_dedupe_mode = "best"
        self.display_dedupe_max_area_ratio = DEFAULT_MAX_AREA_RATIO
        # None = off (draw YOLO's raw classes). Display-time only, same as
        # the two above.
        self.display_coherence: CoherenceConfig | None = None
        self.last_ms: float | None = None
        self.args = ""          # full config, rendered on the row

    def compute(self, episode_dir: Path, ticks: list[Tick], frames, idx: int) -> list[YoloBox]:
        tick = ticks[idx]
        frame = Frame(seq=tick.seq, t_capture=tick.t_tick, image=frames[idx], telem=tick.telem)
        t0 = perf_counter()
        # de-duplication happens in `visible()`, never here: the cache must
        # hold the raw superset so the toggle stays free
        boxes = [YoloBox(*box) for box in self.detector.all_boxes(frame, self.conf_floor)]
        # wall-clock per frame, so a showcase answers "is this flyable"
        # alongside "is this accurate" - the two questions this project keeps
        # having to ask separately
        self.last_ms = (perf_counter() - t0) * 1000.0
        return boxes

    def visible(self, boxes: list[YoloBox]) -> list[YoloBox]:
        """What to actually draw for a computed frame: confidence filter,
        then optional nested-box de-duplication. Pure, so the "does de-dup
        eat a real ring?" question is testable without Tk."""
        shown = [b for b in boxes if b.conf >= self.display_min_conf]
        if self.display_dedupe_ios > 0:
            # class travels through de-duplication: two different classes must
            # never merge, however much they overlap
            kept = dedupe_boxes([(b.u, b.v, b.conf, b.w_norm, b.h_norm, b.cls) for b in shown],
                                self.display_dedupe_ios, self.display_dedupe_mode,
                                self.display_dedupe_max_area_ratio)
            shown = [YoloBox(*k) for k in kept]
        if self.display_coherence is not None:
            shown = coherent_display(shown, self.display_coherence)
        return shown


class ScoreGridPipeline:
    mode = "patch-scores"

    def __init__(self, id: int, name: str, color: str,
                 detector: TrainedHeadDetector | DinoRingDetector,
                 display_threshold: float) -> None:
        self.id = id
        self.name = name
        self.color = color
        self.detector = detector
        # display-time-only, like BoxesPipeline.display_min_conf above -
        # compute() always returns the full, unfiltered score field, so
        # this can be freely mutated (a UI slider/entry writes it
        # directly) without ever triggering a recompute.
        self.display_threshold = display_threshold
        self.last_ms: float | None = None
        self.args = ""

    def compute(self, episode_dir: Path, ticks: list[Tick], frames, idx: int) -> ScoreGrid:
        tick = ticks[idx]
        frame = Frame(seq=tick.seq, t_capture=tick.t_tick, image=frames[idx], telem=tick.telem)
        t0 = perf_counter()
        score, gh, gw = self.detector.score_grid(frame)
        self.last_ms = (perf_counter() - t0) * 1000.0
        return ScoreGrid(score=score, gh=gh, gw=gw)


class DecisionPipeline:
    """perception_v2's decision, drawn as boxes — every candidate, both classes.

    Reuses `mode = "boxes"` and emits `YoloBox`, so the canvas renders it with
    no changes: the winning candidate for each class carries
    `role="selected"` (hot orange) and every rejected one `role="suppressed"`.
    `conf` is the DECISION's score, not a detector confidence, so the display
    threshold slider filters by how strongly the rule preferred a candidate —
    which is the quantity worth eyeballing.

    This is the whole point of keeping `Decision.considered`: what v2 does
    differently is not its final uv, it is which alternatives it weighed and
    why one won, and none of that is visible through the single-target
    `Detector` protocol.
    """
    mode = "boxes"

    def __init__(self, id: int, name: str, color: str, perceiver,
                 classes: tuple[str, ...] = ("current", "next")) -> None:
        self.id = id
        self.name = name
        self.color = color
        self.perceiver = perceiver
        self.classes = classes
        self.conf_floor = 0.0
        self.display_min_conf = 0.0
        self.display_dedupe_ios = 0.0
        self.display_dedupe_mode = "best"
        self.display_dedupe_max_area_ratio = DEFAULT_MAX_AREA_RATIO
        self.display_coherence: CoherenceConfig | None = None
        #: show every candidate, or only the winners. Display-time only.
        self.display_all_candidates = True
        #: per-class visibility, display-time only - no recompute when toggled.
        #: `current` and `next` are independent because the interesting
        #: question is usually about one of them at a time and the other's
        #: candidates are just clutter on top of it.
        self.show_boxes = {c: True for c in classes}
        self.show_patches = {c: False for c in classes}
        #: draw the chosen candidate's ring, at its own box radius. Separate
        #: from `show_boxes` and per class, so ring-only, boxes-only, both and
        #: neither are all reachable - the ring answers "what is aimed at" and
        #: the boxes answer "what was considered", and those are different
        #: questions to have on screen at once.
        self.show_rings = {c: True for c in classes}
        #: Main colour PER CLASS. A single showcase colour cannot work here:
        #: one v2 showcase always draws two classes, and collapsing them to
        #: one hue makes "which ring is this" unanswerable - the question the
        #: two-class split exists for. Rejected candidates take the dimmed
        #: version of their own class colour, so hue stays class and contrast
        #: stays chosen-or-not.
        self.class_colors = {c: detector_class_color(f"ring_{c}", color)
                             for c in classes}
        #: raw grids from the last computed frame, kept so the patch overlay
        #: is a display toggle rather than a second inference
        self.last_grids: dict[str, tuple] = {}
        self.last_ms: float | None = None
        #: time for the decision alone, when re-run without re-observing
        self.last_select_ms: float | None = None
        self.last_observation = None
        self.last_rules: dict[str, str] = {}
        self.args = ""

    def compute(self, episode_dir: Path, ticks: list[Tick], frames, idx: int) -> list[YoloBox]:
        tick = ticks[idx]
        frame = Frame(seq=tick.seq, t_capture=tick.t_tick, image=frames[idx],
                      telem=tick.telem)
        t0 = perf_counter()
        self.perceiver.perceive(frame)
        self.last_ms = (perf_counter() - t0) * 1000.0
        self.last_observation = self.perceiver.last_observation
        return self._boxes(self.perceiver.last_decision, self.last_observation)

    def reselect(self) -> list[YoloBox]:
        """Re-run the DECISION on the cached observation, no detectors.

        This is what stage 2 being raw and stage 2->3 being pure buys: moving
        a decision knob costs ~1 ms instead of a re-inference, because the
        evidence never had to be recomputed - only re-weighed.
        """
        obs = self.last_observation
        if obs is None:
            return []
        from mountnav.perception_v2.select import select
        t0 = perf_counter()
        dec = select(obs, self.perceiver.params)
        self.last_select_ms = (perf_counter() - t0) * 1000.0
        return self._boxes(dec, obs)

    def _boxes(self, dec, obs) -> list[YoloBox]:
        self.last_grids = {}
        if obs is not None:
            for g in obs.grids:
                self.last_grids[g.cls] = (g.scores, g.gh, g.gw)
        out: list[YoloBox] = []
        self.last_rules = {}
        for cls in self.classes:
            cd = dec.of(cls) if dec else None
            if cd is None:
                continue
            self.last_rules[cls] = cd.rule
            for cand in cd.considered:
                w, h = cand.extent or (0.02, 0.02)
                out.append(YoloBox(
                    u=cand.uv[0], v=cand.uv[1], conf=float(cand.score),
                    w_norm=abs(w), h_norm=abs(h), cls=f"ring_{cls}",
                    role=("selected" if cand is cd.chosen else "suppressed")))
        return out

    def selected(self, boxes: list[YoloBox]) -> list[YoloBox]:
        """Winning candidates for classes with rings enabled.

        Deliberately NOT filtered by `display_min_conf` or `show_boxes`: the
        chosen ring is the decision's answer, and hiding it because the
        clutter slider moved would hide the one thing that is never clutter.
        """
        return [b for b in boxes if b.role == "selected"
                and self.show_rings.get(b.cls.replace("ring_", ""), False)]

    def visible(self, boxes: list[YoloBox]) -> list[YoloBox]:
        shown = [b for b in boxes if b.conf >= self.display_min_conf]
        shown = [b for b in shown
                 if self.show_boxes.get(b.cls.replace("ring_", ""), True)]
        if not self.display_all_candidates:
            shown = [b for b in shown if b.role == "selected"]
        return shown
