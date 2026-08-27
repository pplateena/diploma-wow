"""Stage 2 -> 3: choose one candidate per class from raw evidence.

Pure — no model, no I/O, no device. It takes an `Observation` and returns a
`Decision`, so it can be re-run over recorded observations forever, which is
what makes rules and thresholds comparable without a GPU.

## What it deliberately does NOT do

**No pre-filtering.** No de-duplication, no coherence pre-pass, no confidence
gate before scoring. Every one of those discards a candidate before the
decision can weigh it, and the correct ring may be the one discarded. The v1
pipeline's failure is the cautionary case: its coherence rule relabelled every
losing `current` box as `next`, which was harmless when NMS had already
collapsed duplicates (0.3 boxes/frame relabelled) and catastrophic without it
(10.7 boxes/frame, giving 75.3% wrong-ring on `next`). A rule whose
correctness depends on an unstated property of its input is the thing this
module exists to avoid.

**A detector's class label is evidence, not a gate.** YOLO's own `ring_current`
/ `ring_next` label is wrong often enough to have driven the whole two-class
investigation, so every box is scored as a candidate for BOTH classes and the
label contributes to the score rather than deciding which stream a box may
enter.

## How a candidate is scored

The two detectors are complementary in a measured way (2026-08-25, 405
both-ring labelled frames): DINO essentially never picks the wrong ring
(0.5% against YOLO's 8.4%) but invents rings three times as often; YOLO misses
38% of `next` rings that DINO finds. So neither is a fallback for the other,
and the score uses both:

    score(box, cls) = evidence(cls) - evidence(other) + label_bonus

`evidence` is patch mass from that class's head, measured inside the box. The
difference form is deliberate: it needs no weight to trade the two terms
against each other, and its sign already answers "is this box more this-class
than other-class". A candidate scoring <= 0 has more evidence against it than
for it and is not emitted.

Two ways to measure mass are provided because the right one is an empirical
question the labels can answer (`scripts/perception/derive.py`):

    density   mass inside / cells inside     favours a tight box on the peak
    share     mass inside / mass total       favours a box covering the ring

**Undervied parameters are arguments here, not config fields.** Nothing enters
`PerceptionConfig` until a curve justifies it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mountnav.perception_v2.types import (
    Box, Candidate, ClassDecision, Decision, Observation, PatchGrid,
)


@dataclass(frozen=True)
class SelectParams:
    """Selection knobs. NOT in `PerceptionConfig` — none is derived yet.

    `label_bonus` is the only free weight in the scorer; the two evidence
    terms trade against each other by subtraction and need none. 0.0 makes the
    detector's class label count for nothing, which is the honest default
    until a curve says otherwise.
    """
    #: Ignore boxes below this confidence when building candidates. NOT the
    #: capture floor (`PerceptionConfig.yolo_conf`, 0.10) - that decides what
    #: is RECORDED and can only be lowered by re-running the detector. This
    #: one is a decision-stage filter over already-recorded evidence, so it
    #: is free to sweep.
    yolo_min_conf: float = 0.0
    #: Only patch cells at or above this score contribute evidence.
    #:
    #: 0.98 by user's visual calibration (2026-08-25), and consistent with the
    #: measured distribution: patch scores are extremely sparse and saturated
    #: - on a typical frame 534 of 576 cells score under 0.01 and the ones
    #: that fire go almost straight to ~1.0, so there is very little middle
    #: ground to lose. At 0.98 about 8 cells per frame contribute, against 576
    #: at 0.0 where 534 near-zeros mostly cancel between the two classes.
    #:
    #: NOT yet in `PerceptionConfig`: it has a calibration behind it but not a
    #: curve scored against the frozen metric.
    patch_min_score: float = 0.98
    mass: str = "density"        # "density" | "share"
    label_bonus: float = 0.0
    peak_frac: float = 0.5       # head candidate: cells >= peak_frac * max
    # Admission: minimum absolute evidence before anything is emitted, per
    # class. `score > 0` alone is far too weak - on an empty frame the two
    # heads' masses still differ, so a candidate always wins and 91.5% of
    # empty frames got a `current` detection.
    #
    # DERIVED, not chosen (scripts/perception/derive.py, 2026-08-25). Of every
    # available statistic, absolute `mass` separates present from absent best
    # on `current` (AUC 0.848) and near-best on `next` (0.792); the score the
    # rule was admitting on is the WEAKEST at 0.752/0.805. The two classes get
    # different values because their distributions differ sharply: on absent
    # frames the median mass is 0.48 for `current` and 0.14 for `next`.
    min_mass: tuple[tuple[str, float], ...] = ()


def _cells_in_box(grid: PatchGrid, box_uv: tuple[float, float],
                  box_wh: tuple[float, float]) -> np.ndarray:
    """Flat indices of cells whose centre lies inside the box."""
    u, v = box_uv
    hw, hh = abs(box_wh[0]) / 2, abs(box_wh[1]) / 2
    cols = (np.arange(grid.gw) + 0.5) / grid.gw * 2 - 1
    rows = (np.arange(grid.gh) + 0.5) / grid.gh * 2 - 1
    inside = ((np.abs(cols - u) <= hw)[None, :] & (np.abs(rows - v) <= hh)[:, None])
    return np.flatnonzero(inside.ravel())


def _evidence(grid: PatchGrid | None, uv, wh, mass: str,
              patch_min: float = 0.0) -> float:
    """Patch mass of one head inside a box, normalised per `mass`.

    `patch_min` zeroes cells below a score before summing, so weak background
    activation stops counting as evidence. The denominator is unchanged - a
    box full of sub-threshold cells scores low rather than being renormalised
    back up, which is the behaviour that makes the threshold do anything.
    """
    if grid is None or wh is None:
        return 0.0
    idx = _cells_in_box(grid, uv, wh)
    if idx.size == 0:
        return 0.0
    vals = grid.scores[idx]
    if patch_min > 0.0:
        vals = np.where(vals >= patch_min, vals, 0.0)
    inside = float(vals.sum())
    if mass == "density":
        return inside / idx.size
    total = float(grid.scores.sum())
    return inside / total if total > 0 else 0.0


def _head_candidate(grid: PatchGrid, cls: str, params: SelectParams) -> Candidate | None:
    """The head's own answer: mass-weighted centroid of its peak region.

    The region is defined RELATIVE to the frame's own maximum
    (`peak_frac * max`) rather than by an absolute score threshold, so it
    scales with how confident the head happens to be on this frame instead of
    inheriting a fixed cutoff. `peak_frac` is still a free parameter and is
    flagged as such.
    """
    peak = float(grid.scores.max())
    if peak <= 0.0:
        return None
    idx = grid.above(peak * params.peak_frac)
    if idx.size == 0:
        return None
    w = grid.scores[idx]
    pts = np.array([grid.cell_uv(int(i)) for i in idx])
    uv = tuple((pts * w[:, None]).sum(axis=0) / w.sum())
    cw, ch = grid.cell_extent()
    extent = (float(np.ptp(pts[:, 0]) + cw), float(np.ptp(pts[:, 1]) + ch))
    return Candidate(cls=cls, uv=(float(uv[0]), float(uv[1])), extent=extent,
                     evidence=("dino",), scores=(("dino_peak", peak),),
                     score=0.0, rule="head-peak")


def select(obs: Observation, params: SelectParams | None = None,
           classes: tuple[str, ...] = ("current", "next")) -> Decision:
    """One best candidate per class, or none, with everything considered kept."""
    p = params or SelectParams()
    grids = {c: obs.grid(c) for c in classes}
    out: list[ClassDecision] = []

    for cls in classes:
        other = next((c for c in classes if c != cls), None)
        cands: list[Candidate] = []

        # every box is a candidate for every class - the detector's own label
        # is evidence, not a gate
        for b in obs.boxes:
            if b.conf < p.yolo_min_conf:
                continue
            uv, wh = (b.u, b.v), (b.w, b.h)
            mine = _evidence(grids.get(cls), uv, wh, p.mass, p.patch_min_score)
            theirs = _evidence(grids.get(other), uv, wh, p.mass,
                               p.patch_min_score) if other else 0.0
            labelled = b.cls in (cls, f"ring_{cls}")
            s = mine - theirs + (p.label_bonus if labelled else 0.0)
            cands.append(Candidate(
                cls=cls, uv=uv, extent=wh,
                evidence=("yolo",) + (("dino",) if mine > 0 else ()),
                scores=(("yolo_conf", b.conf), (f"mass_{cls}", mine),
                        (f"mass_{other}", theirs)),
                score=float(s), rule="box"))

        # the head's own answer, for the frames YOLO has nothing on - measured
        # 2026-08-25: YOLO misses 38% of `next` rings that DINO finds
        g = grids.get(cls)
        if g is not None:
            hc = _head_candidate(g, cls, p)
            if hc is not None:
                mine = _evidence(g, hc.uv, hc.extent, p.mass, p.patch_min_score)
                theirs = _evidence(grids.get(other), hc.uv, hc.extent, p.mass,
                                   p.patch_min_score) if other else 0.0
                cands.append(Candidate(
                    cls=hc.cls, uv=hc.uv, extent=hc.extent, evidence=hc.evidence,
                    scores=hc.scores + ((f"mass_{cls}", mine),
                                        (f"mass_{other}", theirs)),
                    score=float(mine - theirs), rule="head-peak"))

        floor = dict(p.min_mass).get(cls, 0.0)
        admitted = []
        for c in cands:
            if c.score <= 0.0:
                continue
            if float(dict(c.scores).get(f"mass_{cls}", 0.0)) < floor:
                continue
            admitted.append(c)
        if admitted:
            best = max(admitted, key=lambda c: c.score)
            rule = f"max score ({best.rule})"
        elif not cands:
            best, rule = None, "no evidence"
        elif not any(c.score > 0.0 for c in cands):
            best, rule = None, "no candidate with more evidence for than against"
        else:
            best, rule = None, f"evidence below admission floor {floor:.3f}"
        out.append(ClassDecision(cls=cls, chosen=best,
                                 considered=tuple(cands), rule=rule))

    return Decision(seq=obs.seq, classes=tuple(out))
