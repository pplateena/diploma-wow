"""Colours for label classes, in one place so the overlay, the class
prompt and the screens' legends can never disagree (2026-08-23).

A labelled box is tinted in two halves: **left = occlusion, right =
traversability**, so both axes are readable at a glance without opening the
label file. `next` boxes carry no traversability, so their occlusion tint
spans the whole box.

The occlusion ramp is ordered by how much the occluder hides:
`clear` blue -> `soft` blue-purple -> `solid` purple. `self` and `ring` sit
off that ramp (green, orange) because they are *kinds* of occluder rather
than degrees of one - your own mount and another checkpoint are recognisable
categories, not points on a severity scale.

The traversability ramp is the obvious traffic-light one, with grey for
`unsure` so an unanswered-but-honest box never reads as a verdict.
"""
from __future__ import annotations

from mountnav.viewer.labels_io import CURRENT, NEXT

#: Box outline, by ring class.
CLASS_COLORS = {CURRENT: "#e0c040", NEXT: "#4090e0"}

#: Left-half tint, by occlusion (axis A).
OCCLUSION_COLORS = {
    "clear": "#3a7bd5",   # blue
    "soft": "#7b5bd5",    # blue-purple: midway along the ramp
    "solid": "#a03ad5",   # purple
    "self": "#3ad57b",    # green
    "ring": "#e08a20",    # orange
}

#: Right-half tint, by traversability (axis B).
TRAVERSE_COLORS = {
    "open": "#39d55b",     # green
    "partial": "#e0c040",  # yellow
    "blocked": "#d54040",  # red
    "unsure": "#808090",   # grey
}

#: Tk stipple pattern for the tints. A solid fill would hide the ring the
#: box is meant to describe; a 25% stipple reads as a tint while leaving the
#: pixels underneath judgeable - which matters because the whole point of
#: looking at a labelled frame is re-checking the extent call.
TINT_STIPPLE = "gray25"


#: Detector class name -> label class. The two-class YOLO names its classes
#: `ring_current`/`ring_next`; sharing the label colours means a prediction
#: and the ground truth of the same class come out the same hue, so
#: agreement (and disagreement) is visible without reading anything.
DETECTOR_CLASS_ALIASES = {"ring_current": CURRENT, "ring_next": NEXT,
                          CURRENT: CURRENT, NEXT: NEXT}


def detector_class_color(name: str | None, fallback: str) -> str:
    """Colour for a detector's class name, or `fallback` for single-class
    weights (whose one class carries no current/next meaning)."""
    return CLASS_COLORS.get(DETECTOR_CLASS_ALIASES.get(name or "", ""), fallback)


def short_class(name: str | None) -> str:
    """`ring_current` -> `current`, for captions where space is tight."""
    return (name or "").removeprefix("ring_")


def class_label(occlusion: str | None, traversable: str | None) -> str:
    """Short caption for a box, e.g. `"soft-open"`, or `"clear"` for a
    `next` box (which has no traversability). Empty while unclassified.

    The tints say the same thing faster, but they can't be read back
    precisely - two adjacent hues are easy to confuse at a glance, and the
    caption is what makes a screenshot of a labelled frame quotable."""
    return "-".join(part for part in (occlusion, traversable) if part)


def box_overlay(bbox: list[float], cls: str, occlusion: str | None = None,
                traversable: str | None = None) -> dict:
    """One entry for `FrameCanvas.set_gt_boxes`.

    An unclassified box (mid-prompt) simply gets no tint and no caption, so
    "not answered yet" looks different from any answer."""
    return {
        "bbox": bbox,
        "outline": CLASS_COLORS.get(cls, "#d8d8e0"),
        "left": OCCLUSION_COLORS.get(occlusion or ""),
        "right": TRAVERSE_COLORS.get(traversable or ""),
        "label": class_label(occlusion, traversable),
    }


#: Dash pattern for a MACHINE SUGGESTION (perception_v2's cached detection,
#: offered for acceptance) as opposed to a committed label.
#:
#: The distinction is drawn in *line style*, not in hue: hue is already
#: spoken for by the ring class, and a suggestion whose colour did not say
#: `current`/`next` would need reading rather than glancing. Dashed + dimmed
#: + a `?` caption says "nobody has agreed to this yet" three ways at once,
#: which is the one thing that must never be ambiguous - a suggestion
#: mistaken for a label is a label nobody checked.
SUGGESTION_DASH = (5, 3)


def suggestion_overlay(bbox: list[float], cls: str, confidence: float) -> dict:
    """One entry for `FrameCanvas.set_suggestion_boxes`."""
    return {
        "bbox": bbox,
        "outline": dim(CLASS_COLORS.get(cls, "#d8d8e0"), 0.35),
        "label": f"? {cls} {confidence:.2f}",
    }


#: Outline colours for a box's *coherence role* - what the culling pass
#: (`mountnav.perception.coherence`) decided about it, which overrides the
#: class hue because it is the more urgent thing to see.
#:
#: `selected` is deliberately a hot orange no other overlay uses: on a frame
#: with several `current` candidates, the only question worth answering at a
#: glance is *which one is actually being steered at*, and that has to be
#: unmistakable rather than merely different.
#:
#: `converged` (green) marks a pair the pass judged to be one ring wearing
#: both labels. It replaces the gold/blue pair rather than drawing over it -
#: two overlapping outlines in two hues is exactly the display that made the
#: double-current problem hard to see in the first place.
COHERENCE_COLORS = {"selected": "#ff7a18", "converged": "#2ee06a"}


def dim(color: str, amount: float = 0.5, bg: str = "#101014") -> str:
    """`color` blended `amount` of the way toward the canvas background.

    This is how a suppressed box gets its "50% transparency": Tk canvas
    outlines have no alpha channel, and `-outlinestipple` - the usual
    substitute - dashes a 1-2px line into near-invisibility, which would
    hide the very box the reviewer is being asked to check. Blending keeps
    the full outline and only drops its contrast.
    """
    def rgb(c: str) -> tuple[int, int, int]:
        c = c.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)

    fr, fg, fb = rgb(color)
    br, bg_, bb = rgb(bg)
    a = max(0.0, min(1.0, amount))
    return "#%02x%02x%02x" % (round(fr + (br - fr) * a),
                              round(fg + (bg_ - fg) * a),
                              round(fb + (bb - fb) * a))


#: Dots marking the detections a policy actually steered from, drawn by the
#: `policy` comparison. Deliberately not the class outline colours: these sit
#: on top of whatever boxes are already displayed, and re-using gold/blue
#: would make a policy's input indistinguishable from a detector's output at
#: a glance - the one comparison the overlay exists to support.
#:
#: No caption, ever. Confidence and class names are already carried by the
#: box overlays; repeating them here would clutter exactly the frames worth
#: studying, and the two colours say which class it is.
DECISION_COLORS = {CURRENT: "#ff7a18", NEXT: "#b46bff"}
