"""Box geometry helpers - de-duplication of overlapping ring boxes
(2026-08-23).

Why this exists: YOLO's NMS suppresses by **IoU**, and ultralytics'
default `iou=0.7` cannot remove a *nested* box - a box 40% the area of
another and fully contained inside it scores IoU 0.4 and survives. That is
exactly the "easy case" the user pointed at: three boxes stacked on one
ring at conf 0.33/0.34/0.46, all describing the same object.

The fix is **intersection-over-smaller** (IoS), not IoU: a fully contained
box scores 1.0 regardless of how much smaller it is, so one threshold
removes nested duplicates without touching genuinely separate rings.

Measured on the clean batch (run21-25, boxes >= 0.25 conf): 12-20% of
frames carry >= 2 boxes, but only 6-25% of those pairs sit closer than
0.10 uv - the median pair is 0.25-0.39 uv apart. So most multi-box frames
are two *different* objects (current + next checkpoint), and de-duplication
must be conservative: merging two real rings would place a phantom target
between them, which is strictly worse than picking either one. IoS with a
high threshold does that - it only collapses boxes that are essentially
the same region.

**The size guard is not optional.** IoS alone cannot tell "the same ring
boxed twice" from "a small distant ring seen *through* a large near one" -
and in this game the second case is common, because flying at a gate means
looking through it at the next one. Measured over the 10-episode cache
(601 pairs that IoS 0.70 would merge), separation tracks size disparity
exactly:

    area ratio    n    median center separation
      1 -  3x    434            0.030      <- genuine duplicates
      3 -  8x     81            0.110
      8 - 15x     49            0.149
     15 - 40x     32            0.188      <- next checkpoint through the gate
     40+          5             0.151

So a merge is refused when the boxes' areas differ by more than
`max_area_ratio`. The harm is deliberately asymmetric: a wrong merge
deletes the next-checkpoint ring, which is precisely the signal the
policy is being given; a missed merge only wastes one top-k slot. At the
8x default, 86% of IoS-matched pairs still merge and the 86 worst are
refused (4x: 78%/133 refused, 15x: 94%/37 refused).

Grouping is transitive (union-find): a chain A inside B, B overlapping C
collapses to one cluster, so no duplicate survives a chain of pairwise
merges.

Boxes are `(u, v, conf, w, h)` - the tuple `YoloRingDetector.all_boxes`
already returns - with `u, v` the center and `w, h` the extents, all in the
project's [-1, 1]-span normalized screen scale. An optional **sixth**
element carries the class name; when present on both boxes and the two
differ, they never merge.

That class test supersedes the size guard for the case it was invented
for. The guard exists because a distant ring seen *through* a near one is
geometrically contained in it; with two-class weights that pair is now
labelled `ring_next` inside `ring_current` and is rejected exactly, not
statistically. The guard stays as the backstop for single-class weights and
for two boxes of the same class at wildly different sizes.
"""
from __future__ import annotations

DEFAULT_IOS_THRESHOLD = 0.70
DEFAULT_MAX_AREA_RATIO = 8.0

Box = tuple[float, float, float, float, float]


def _corners(box: Box) -> tuple[float, float, float, float]:
    u, v, _, w, h = box[:5]
    return u - w / 2, v - h / 2, u + w / 2, v + h / 2


def _class_of(box: Box) -> str | None:
    """The optional appended class name, or None for a class-less box."""
    return box[5] if len(box) > 5 else None


def same_class(a: Box, b: Box) -> bool:
    """True unless both boxes carry a class name and the names differ.
    Class-less boxes (single-class weights, cache v2 rows) are never
    separated by this test."""
    ca, cb = _class_of(a), _class_of(b)
    return ca is None or cb is None or ca == cb


def _area(box: Box) -> float:
    return abs(box[3] * box[4])


def area_ratio(a: Box, b: Box) -> float:
    """Larger area / smaller area, >= 1. Infinite if either is degenerate."""
    aa, ab = _area(a), _area(b)
    lo, hi = min(aa, ab), max(aa, ab)
    return float("inf") if lo <= 0 else hi / lo


def intersection_over_smaller(a: Box, b: Box) -> float:
    """Overlap area / area of the *smaller* box. 1.0 when one box is fully
    contained in the other, at any size ratio - which is the case plain IoU
    (and therefore NMS) is blind to."""
    ax0, ay0, ax1, ay1 = _corners(a)
    bx0, by0, bx1, by1 = _corners(b)
    iw = min(ax1, bx1) - max(ax0, bx0)
    ih = min(ay1, by1) - max(ay0, by0)
    if iw <= 0 or ih <= 0:
        return 0.0
    smaller = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
    return 0.0 if smaller <= 0 else (iw * ih) / smaller


def _cluster(boxes: list[Box], threshold: float, max_area_ratio: float) -> list[list[int]]:
    parent = list(range(len(boxes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if (same_class(boxes[i], boxes[j])
                    and intersection_over_smaller(boxes[i], boxes[j]) >= threshold
                    and area_ratio(boxes[i], boxes[j]) <= max_area_ratio):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj

    groups: dict[int, list[int]] = {}
    for i in range(len(boxes)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def _union(cluster: list[Box]) -> Box:
    x0 = min(_corners(b)[0] for b in cluster)
    y0 = min(_corners(b)[1] for b in cluster)
    x1 = max(_corners(b)[2] for b in cluster)
    y1 = max(_corners(b)[3] for b in cluster)
    merged = ((x0 + x1) / 2, (y0 + y1) / 2, max(b[2] for b in cluster), x1 - x0, y1 - y0)
    # a cluster is single-class by construction, so any member's class is the
    # cluster's class
    cls = next((_class_of(b) for b in cluster if _class_of(b) is not None), None)
    return merged if cls is None else (*merged, cls)


def dedupe_boxes(boxes: list[Box], ios_threshold: float = DEFAULT_IOS_THRESHOLD,
                 mode: str = "best",
                 max_area_ratio: float = DEFAULT_MAX_AREA_RATIO) -> list[Box]:
    """Collapse boxes describing the same object; return best-confidence
    first.

    Two boxes merge only if they are **the same class** (when both carry
    one), overlap by `ios_threshold` on intersection-over-smaller, **and**
    their areas are within `max_area_ratio` of each other - see the module
    docstring for why the class test and the size guard matter as much as
    the overlap test.

    `mode="best"` keeps each cluster's highest-confidence box (NMS's own
    rule, just with a containment test instead of IoU) - the conservative
    default. `mode="union"` replaces the cluster with its bounding box,
    which recovers the full ring extent when YOLO fragments one ring into
    partial boxes, at the cost of inflating the box if the cluster was not
    actually one object. Kept as a sweepable axis rather than a guess.
    """
    if len(boxes) < 2:
        return list(boxes)
    if mode not in ("best", "union"):
        raise ValueError(f"unknown merge mode: {mode!r}")
    out: list[Box] = []
    for idx in _cluster(boxes, ios_threshold, max_area_ratio):
        cluster = [boxes[i] for i in idx]
        out.append(max(cluster, key=lambda b: b[2]) if mode == "best" else _union(cluster))
    return sorted(out, key=lambda b: -b[2])
