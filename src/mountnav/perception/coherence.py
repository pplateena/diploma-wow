"""Frame-level coherence for two-class ring detections (2026-08-23).

YOLO classifies every box independently, so a frame can come back saying
things that cannot all be true at once: two `current` checkpoints, or a
`next` ring sitting exactly on top of a `current` one. Nothing downstream
noticed, because mAP scores boxes against whichever ground-truth box they
best match and pools over the set - it never asks whether a single frame's
assignment is *coherent*.

Measured on the 132-frame holdout, before any of this
(`scripts/hybrid/measure_class_confusion.py`):

    model                   double-current   next-as-current
    yolo_2class (136ep)       25/116 (22%)      26/58 (45%)
    yolo_2class_e40           30/116 (26%)      12/58 (21%)

45% of both-ring frames had the *next* ring labelled `current`. That is the
user's live complaint - "it often finds 2 current checkpoints, and really
they are current+next" - and it was invisible in every aggregate metric
across five detector generations.

Four rules, applied in order:

1. **Same ring, two labels.** A `current` and a `next` overlapping at
   `merge_ios` with areas within `merge_max_area_ratio` are one ring named
   twice. Keep the higher-confidence class.
2. **Next inside current.** A `next` contained in a `current` is dropped
   *only* when their area ratio is below `next_inside_max_ratio`. Above it,
   the pair is the real through-the-gate geometry - measured at 20-50x on
   the detection cache - and deleting it would remove exactly the signal
   the two-class split exists to provide.
3. **At most one current**, chosen by `select_by`.
4. **Losing currents are reclassified, not deleted** (`reclassify_losers`).
   The detector already found that ring; it only named it wrong. Deleting
   discards a real detection and raises the miss rate, while relabelling
   turns a double-current frame into the current+next frame it actually is.

Nothing here is temporal - it is a pure function of one frame's boxes, so
it behaves identically offline, in the viewer, and live.

## What it moved (132-frame holdout, 58 both-ring frames)

    yolo_2class      double-current  next-as-current  wrong-current
      raw              25/116 (22%)     26/58 (45%)    22/58 (38%)
      + coherence        0/116 (0%)       5/58 (9%)    13/58 (22%)

**`wrong-current` is the column to read.** `next-as-current` asks whether
the next ring is covered *only* by a `current` box, which rule 4 satisfies
trivially - relabelling the loser puts a `next` box there whether or not
the right ring was chosen, so that column reads as a bigger win than it is.
`wrong-current` asks whether the one box finally steered at is on the true
current ring, and no relabelling can flatter it.

Both ablations came out one-sided:

- **Deleting losers instead of relabelling them** takes `next-missed` from
  21% to 60%. The losing `current` box is *sitting on the next ring*;
  deleting it removes the only detection there. Rule 4 is settled.
- **Rule 2 at the inherited 8x guard** cost one frame of `next-missed` and
  bought nothing (`next-as-current` and `wrong-current` both unchanged), so
  the guard is 3x here rather than `boxes.DEFAULT_MAX_AREA_RATIO`. The
  3-8x band was already measured at 0.110 median separation - genuinely
  separate rings, not one ring boxed twice.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from mountnav.perception.boxes import area_ratio, intersection_over_smaller

CURRENT_CLASS = "ring_current"
NEXT_CLASS = "ring_next"

#: How the surviving `current` is chosen.
#:
#: `conf` is deliberately NOT the default. Detector confidence is measurably
#: anti-correlated with what matters here: 0.87 on `solid` occlusion (which
#: is 100% flight-constrained) against 0.74 on `soft` (which is flight-easy).
#: `area` encodes the sequential-race prior - the checkpoint you are flying
#: at is nearer, therefore larger, than the one after it, and it is the
#: default: free, and not beaten by anything below.
#:
#: `head`/`area_head` are cross-model arbitration - two independently trained
#: models voting instead of one geometric heuristic. Fed `patch_scorer`
#: (the `current` head alone) they are *worse* than `area`: 15 wrong picks
#: against 13, a strict superset, fixing nothing and breaking two. A ring
#: looks like a ring, so the current head fires on both candidates and
#: cannot separate them. Fed `margin_scorer` (current vs next head) the
#: regression disappears - 14, and `area_head_margin` ties `area` exactly on
#: all three models.
#:
#: A tie on 58 frames is not equivalence, and the margin selector costs only
#: a second MLP over a backbone pass the policy already pays for, so it stays
#: as the first thing to re-check when the val set grows or live behaviour
#: disagrees with this table.
SELECTORS = ("area", "conf", "head", "area_head")


@dataclass(frozen=True)
class CoherenceConfig:
    #: Bias toward whichever ring was selected last frame, as a fraction of
    #: its score. 0 disables (the default, so nothing changes unless asked).
    #:
    #: `area` selection is **ill-conditioned when two candidates have equal
    #: area** - the winner is then decided by noise and can change every
    #: frame, which is the user's "can't decide when multiple rings of the
    #: same size are on screen". Measured on run22 and on a live policy
    #: flight: among frames whose top two `current` candidates are within
    #: 25% area, the selection jumps to a different ring on 26-31% of them,
    #: against a 4-7% baseline.
    #:
    #: A tie-break has to come from outside the frame, because within the
    #: frame there genuinely is no reason to prefer either. Last frame's
    #: answer is the cheapest such source and it is what a human uses:
    #: having committed to a ring, keep flying at it unless the other is
    #: clearly better. `stickiness=0.25` means a challenger must beat the
    #: incumbent by 25% to take it.
    stickiness: float = 0.0
    #: How near a candidate must be to the previous selection (uv units) to
    #: count as "the same ring still". Rings move a little between frames;
    #: 0.15 is well inside the 0.25-0.39 median separation measured between
    #: genuinely different rings (mountnav.perception.boxes).
    sticky_radius: float = 0.15
    merge_ios: float = 0.70
    merge_max_area_ratio: float = 3.0
    next_inside_max_ratio: float = 3.0
    select_by: str = "area"
    reclassify_losers: bool = True

    def __post_init__(self) -> None:
        if self.select_by not in SELECTORS:
            raise ValueError(f"unknown selector {self.select_by!r}; expected {SELECTORS}")


def _cls(box) -> str | None:
    return box[5] if len(box) > 5 else None


def _with_class(box, cls: str):
    return (*box[:5], cls, *box[6:])


def _area(box) -> float:
    return abs(box[3] * box[4])


def _contains(outer, inner, ios_threshold: float = 0.9) -> bool:
    """`inner` sits inside `outer` - nearly all of the smaller box overlaps
    and it is the smaller of the two."""
    return (_area(inner) < _area(outer)
            and intersection_over_smaller(outer, inner) >= ios_threshold)


def _distance(box, uv) -> float:
    return ((box[0] - uv[0]) ** 2 + (box[1] - uv[1]) ** 2) ** 0.5


def _score(box, selector: str, head_score: Callable[[Sequence], float] | None) -> float:
    if selector == "conf":
        return box[2]
    if selector == "area":
        return _area(box)
    hs = head_score(box) if head_score is not None else 0.0
    if selector == "head":
        return hs
    # `area_head`: the geometric prior, gated by whether the head agrees this
    # region looks like an active ring at all
    return _area(box) * (0.5 + hs)


@dataclass(frozen=True)
class Coherence:
    """What the pass decided, not just what survived.

    `enforce` returns `boxes` alone, which is all the controller and the
    policy features need. The viewer needs the reasoning: which pair it
    judged to be one ring seen twice (`converged` - painted as a single
    merged box carrying both confidences), and which `current` candidates
    lost the arbitration (`suppressed` - painted dimmed, so a wrong pick is
    visible on screen instead of having to be inferred from a metric later).

    That is the whole reason this is a record rather than a filtered list:
    a silent cull is exactly how the double-current problem stayed invisible
    for five detector generations.
    """
    boxes: list
    selected: tuple | None
    converged: list[tuple]
    suppressed: list
    dropped: list


def explain(boxes: list, cfg: CoherenceConfig | None = None,
            head_score: Callable[[Sequence], float] | None = None,
            previous_uv: tuple[float, float] | None = None) -> Coherence:
    """One frame's boxes made mutually consistent, with the reasoning kept.

    `boxes` are `(u, v, conf, w, h, cls)` tuples. `head_score(box) -> float`
    is optional; without it the `head` selectors score every box equally, so
    a caller with no DINOv2 grid available still gets rules 1-3.

    `previous_uv` is where the last frame's `current` was, used only when
    `cfg.stickiness` is set. It is an ARGUMENT rather than state held here
    on purpose: this stays a pure function of its inputs, so the caller that
    already tracks per-class history (`policy.features._StreamState`) owns
    the state and there is only one place it can drift.

    Class-less boxes (single-class weights) pass through untouched - there
    is no coherence to enforce when there is only one class.
    """
    cfg = cfg or CoherenceConfig()
    if not any(_cls(b) for b in boxes):
        return Coherence(list(boxes), None, [], [], [])

    kept = list(boxes)
    converged: list[tuple] = []
    dropped: list = []

    # 1. same ring wearing both labels
    drop: set[int] = set()
    for i, a in enumerate(kept):
        for j, b in enumerate(kept):
            if j <= i or i in drop or j in drop:
                continue
            if _cls(a) == _cls(b) or _cls(a) is None or _cls(b) is None:
                continue
            if (intersection_over_smaller(a, b) >= cfg.merge_ios
                    and area_ratio(a, b) <= cfg.merge_max_area_ratio):
                cur, nxt = (a, b) if _cls(a) == CURRENT_CLASS else (b, a)
                converged.append((cur, nxt))
                drop.add(j if a[2] >= b[2] else i)
    dropped += [b for i, b in enumerate(kept) if i in drop]
    kept = [b for i, b in enumerate(kept) if i not in drop]

    # 2. a `next` duplicated inside a `current` - but only when the size gap
    #    is small enough that it cannot be the real through-the-gate case
    currents = [b for b in kept if _cls(b) == CURRENT_CLASS]
    inside = [b for b in kept
              if _cls(b) == NEXT_CLASS
              and any(_contains(c, b) and area_ratio(c, b) < cfg.next_inside_max_ratio
                      for c in currents)]
    dropped += inside
    # by identity, not equality: two boxes can compare equal and only one of
    # them be the contained one
    inside_ids = {id(b) for b in inside}
    kept = [b for b in kept if id(b) not in inside_ids]

    # 3/4. exactly one current; the rest become `next` rather than vanishing
    suppressed: list = []
    currents = [b for b in kept if _cls(b) == CURRENT_CLASS]
    winner = None
    if currents:
        def scored(b):
            s = _score(b, cfg.select_by, head_score)
            if (cfg.stickiness and previous_uv is not None
                    and _distance(b, previous_uv) <= cfg.sticky_radius):
                s *= 1.0 + cfg.stickiness
            return s
        winner = max(currents, key=scored)
    if len(currents) > 1:
        out = []
        for b in kept:
            if _cls(b) != CURRENT_CLASS or b is winner:
                out.append(b)
            elif cfg.reclassify_losers:
                relabelled = _with_class(b, NEXT_CLASS)
                suppressed.append(relabelled)
                out.append(relabelled)
            else:
                suppressed.append(b)
                dropped.append(b)
        kept = out
    return Coherence(sorted(kept, key=lambda b: -b[2]), winner,
                     converged, suppressed, dropped)


def enforce(boxes: list, cfg: CoherenceConfig | None = None,
            head_score: Callable[[Sequence], float] | None = None,
            previous_uv: tuple[float, float] | None = None) -> list:
    """`explain(...).boxes` - the coherent box list on its own, for the
    controller and the policy features, which have no use for the
    reasoning."""
    return explain(boxes, cfg, head_score, previous_uv).boxes


def selected_current(boxes: list) -> tuple | None:
    """The one `current` box a coherent frame carries, if any - what the
    decision path steers at and what the viewer paints hot."""
    return next((b for b in boxes if _cls(b) == CURRENT_CLASS), None)


def patch_scorer(score, gh: int, gw: int, top_frac: float = 0.25):
    """A `head_score` callback reading a DINOv2 head's patch grid.

    `score, gh, gw` is exactly what `TrainedHeadDetector.score_grid` returns
    - the per-patch sigmoid of the `current` head, before any localization.
    Asking which of two YOLO boxes that grid likes better is cross-model
    arbitration: two independently trained models voting, rather than one
    geometric heuristic standing in for both.

    Pooled over the **top `top_frac`** of patches inside the box, not the
    mean and not the max. A ring is an annulus, so most patches inside its
    bounding box are the sky seen through the opening and would drag a mean
    down in proportion to box size - which would make the pooling a size
    prior in disguise, exactly what `head` exists to be independent of. A
    plain max is one patch of noise. The top quartile is the ring itself.

    Returns 0.0 for a box that lands outside the grid, so a degenerate box
    can never win the arbitration.
    """
    import numpy as np

    grid = np.asarray(score, dtype=float).reshape(gh, gw)

    def score_box(box) -> float:
        u, v, _conf, w, h = box[:5]
        c0 = int(np.floor((u - w / 2 + 1) / 2 * gw))
        c1 = int(np.ceil((u + w / 2 + 1) / 2 * gw))
        r0 = int(np.floor((v - h / 2 + 1) / 2 * gh))
        r1 = int(np.ceil((v + h / 2 + 1) / 2 * gh))
        c0, c1 = max(c0, 0), min(max(c1, c0 + 1), gw)
        r0, r1 = max(r0, 0), min(max(r1, r0 + 1), gh)
        if c0 >= gw or r0 >= gh:
            return 0.0
        patch = grid[r0:r1, c0:c1].ravel()
        if patch.size == 0:
            return 0.0
        k = max(1, int(round(patch.size * top_frac)))
        return float(np.sort(patch)[-k:].mean())

    return score_box


def margin_scorer(current_score, next_score, gh: int, gw: int,
                  top_frac: float = 0.25, eps: float = 1e-6):
    """A `head_score` callback using **both** DINOv2 heads, not just
    `current`.

    Measured first attempt (132-frame holdout, 58 both-ring frames): the
    `current` head alone picked the wrong ring on 15 frames against `area`'s
    13, and its failures were a strict superset - it fixed nothing and broke
    two. The reason is that the `current` head fires on the next ring too: a
    ring looks like a ring, so "how ring-like is this box" cannot separate
    two rings. Absolute ring-likeness is not the question.

    The `next` head makes it discriminative. What separates the two boxes is
    which head each one activates *more*, so this scores

        s_current / (s_current + s_next)

    - relative evidence, in [0, 1], 0.5 when the heads disagree flat. The
    ratio rather than the difference so it stays bounded and composes with
    the `area_head` product without a sign flip.

    Both grids come from the same backbone forward in the live path (the
    heads are two ~50us MLPs over one shared feature pass), so using the
    second one costs nothing that the first did not already cost.
    """
    s_cur = patch_scorer(current_score, gh, gw, top_frac)
    s_next = patch_scorer(next_score, gh, gw, top_frac)

    def score_box(box) -> float:
        c, n = s_cur(box), s_next(box)
        return c / (c + n + eps)

    return score_box
