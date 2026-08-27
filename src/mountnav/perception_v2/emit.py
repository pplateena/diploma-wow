"""Stage 3 -> 4: the decision becomes what the policy is allowed to see.

Deliberately thin. Everything interesting already happened in `select.py`;
this exists so that stage 4 is a separate, named type rather than the
selection's internal state leaking downstream — which is how `policy/features`
ended up owning perception logic in v1.

Two shape decisions are made here and are recorded rather than buried:

- **One point per class.** The evidence is a distribution (patch mass plus
  boxes) and this collapses it to a single `uv`. That is an assumption the
  policy's fixed-width input currently forces, not a property of the data.
- **Confidence is the decision's own score**, not a detector's. Detector
  confidences are not comparable to each other (the head's saturates at 0.599
  against YOLO's 0.895 median), so passing either downstream would smuggle
  detector identity through a field labelled "confidence".
"""
from __future__ import annotations

from mountnav.perception_v2.types import (
    ClassDetection, Decision, Detection, Observation,
)


def emit(obs: Observation, decision: Decision) -> Detection:
    classes = []
    for cd in decision.classes:
        c = cd.chosen
        classes.append(ClassDetection(
            cls=cd.cls,
            uv=c.uv if c else None,
            extent=c.extent if c else None,
            confidence=float(c.score) if c else 0.0,
            present=c is not None))
    return Detection(seq=obs.seq, t_capture=obs.t_capture, classes=tuple(classes))
