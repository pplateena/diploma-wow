"""Corner-form box overlap, for viewer readouts (2026-08-23).

Separate from `mountnav.perception.boxes`, which works in the detector's
`(u, v, conf, w, h)` centre form and exists to *decide* whether two boxes
are the same object. This is plain IoU over `(u0, v0, u1, v1)` corner boxes
- what a labelled box looks like - purely to report agreement between a
prediction and the ground truth on screen.
"""
from __future__ import annotations

#: Half-extent of the frame in normalized coordinates - screen centre is the
#: origin and every edge is +/-1.0, so the frame spans 2.0 on each axis.
#: Named because "1.0" and "2.0" read identically in the code and mean
#: completely different things (an edge, versus the whole width).
EDGE = 1.0
FRAME_SPAN = 2 * EDGE


def clamp_uv(u: float, v: float) -> tuple[float, float]:
    """One point pulled inside the frame, **per axis independently**.

    A ring leaving the side of the screen has a real y and an off-frame x;
    clamping both would drag the box vertically for no reason. Only the axis
    that actually left is moved.
    """
    return (min(EDGE, max(-EDGE, u)), min(EDGE, max(-EDGE, v)))


def clamp_box(bbox: list[float]) -> list[float]:
    """A corner-form box with every coordinate pulled inside the frame.

    **Applied in normalized [-1, 1] space - the space the label file
    stores - never in widget pixels.** A canvas may be letterboxed and
    scaled, so a box clamped to what looks like the edge on screen can still
    be stored out of range; clamping where the number is written is the only
    version that cannot drift from what a scaled view happens to show.

    Partly-off-screen rings are constant in this data (a checkpoint leaves
    the frame edge on the way through it), and before this a drag simply
    refused to go past the boundary - so an edge ring could not be boxed at
    all without under-drawing it (2026-08-26, reported while labelling).
    """
    u0, v0 = clamp_uv(bbox[0], bbox[1])
    u1, v1 = clamp_uv(bbox[2], bbox[3])
    return [u0, v0, u1, v1]


def box_wh(bbox: list[float]) -> tuple[float, float]:
    """(width, height) of a corner-form box, orientation-independent."""
    return abs(bbox[2] - bbox[0]), abs(bbox[3] - bbox[1])


def is_degenerate(bbox: list[float], min_side: float = 1e-6) -> bool:
    """Whether a box has collapsed to a line or a point.

    The case that matters after clamping: a box lying entirely outside the
    frame clamps onto the edge and becomes zero-width or zero-height. It is
    not a ring, it is the absence of one, and saving it would put a
    zero-area label in the training set.
    """
    w, h = box_wh(bbox)
    return w < min_side or h < min_side


def box_iou(a: list[float], b: list[float]) -> float:
    """Intersection over union of two corner-form boxes; 0.0 if disjoint."""
    ax0, ax1 = sorted((a[0], a[2]))
    ay0, ay1 = sorted((a[1], a[3]))
    bx0, bx1 = sorted((b[0], b[2]))
    by0, by1 = sorted((b[1], b[3]))
    iw = min(ax1, bx1) - max(ax0, bx0)
    ih = min(ay1, by1) - max(ay0, by0)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return 0.0 if union <= 0 else inter / union
