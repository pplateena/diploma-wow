"""Corner-box geometry shared by the labeler (2026-08-23, clamping added
2026-08-26).

The clamp is the one rule three call sites have to agree on - a hand-drawn
box, a timeline-drawn box, and a cached v2 proposal - so it lives here and
is tested here rather than three times over.

Coordinates are normalized to [-1, 1] with the origin at screen centre, so
the frame spans 2.0 on each axis and "the edge" is +/-1.0.
"""
from __future__ import annotations

import pytest

from mountnav.viewer.boxes_geom import (
    EDGE, FRAME_SPAN, box_iou, box_wh, clamp_box, clamp_uv, is_degenerate,
)


def test_the_frame_spans_two_not_one():
    """The constant that makes "bigger than the screen" mean what it says.
    A box 1.0 wide covers HALF the frame, not all of it - conflating those
    is how a size filter ends up an order of magnitude off."""
    assert EDGE == 1.0 and FRAME_SPAN == 2.0


# --- clamping ---------------------------------------------------------------

def test_a_point_inside_the_frame_is_untouched():
    assert clamp_uv(0.5, -0.25) == (0.5, -0.25)
    assert clamp_uv(1.0, -1.0) == (1.0, -1.0)      # exactly on the edge


@pytest.mark.parametrize("u, v, expected", [
    (1.4, 0.2, (1.0, 0.2)),        # off the right edge only
    (-3.0, 0.2, (-1.0, 0.2)),      # off the left edge only
    (0.2, 1.9, (0.2, 1.0)),        # off the bottom only
    (0.2, -1.9, (0.2, -1.0)),      # off the top only
    (5.0, -5.0, (1.0, -1.0)),      # both axes, opposite corners
])
def test_clamping_is_per_axis(u, v, expected):
    """A ring leaving the side of the screen has a real y and an off-frame
    x. Clamping both would drag the box vertically for no reason."""
    assert clamp_uv(u, v) == expected


def test_clamp_box_moves_only_the_corners_that_left():
    #    x0 is fine, y0 is fine, x1 is off the right, y1 is fine
    assert clamp_box([-0.5, -0.2, 2.3, 0.4]) == [-0.5, -0.2, 1.0, 0.4]
    #    only y1 leaves
    assert clamp_box([-0.5, -0.2, 0.3, 4.0]) == [-0.5, -0.2, 0.3, 1.0]


def test_clamp_box_leaves_a_fully_inside_box_alone():
    box = [-0.5, -0.25, 0.5, 0.25]
    assert clamp_box(box) == box


def test_clamp_box_does_not_reorder_corners():
    """Clamping is not sorting - an inverted box stays inverted, so a caller
    that relies on corner order gets what it passed in."""
    assert clamp_box([0.6, 0.6, -0.4, -0.4]) == [0.6, 0.6, -0.4, -0.4]


def test_a_box_covering_the_whole_frame_survives_clamping():
    """The legitimate extreme: a ring being flown through fills the screen.
    Clamping must land it on the frame, not reject it."""
    assert clamp_box([-4.0, -4.0, 4.0, 4.0]) == [-1.0, -1.0, 1.0, 1.0]
    assert not is_degenerate(clamp_box([-4.0, -4.0, 4.0, 4.0]))


# --- degenerate boxes -------------------------------------------------------

def test_a_box_entirely_off_frame_clamps_to_nothing():
    """Both x coordinates past the same edge collapse onto it - zero width.
    That is the absence of a ring, and saving it would put a zero-area label
    in the training set."""
    assert is_degenerate(clamp_box([1.5, 0.1, 3.0, 0.4]))
    assert is_degenerate(clamp_box([-0.2, -9.0, 0.3, -2.0]))


def test_a_real_box_is_not_degenerate():
    assert not is_degenerate([-0.1, -0.1, 0.1, 0.1])
    assert not is_degenerate(clamp_box([0.9, -0.5, 1.6, 0.5]))   # trimmed, still real


def test_box_wh_is_orientation_independent():
    assert box_wh([-0.5, -0.25, 0.5, 0.25]) == (1.0, 0.5)
    assert box_wh([0.5, 0.25, -0.5, -0.25]) == (1.0, 0.5)


# --- iou (unchanged, guarded against the clamp edits) ----------------------

def test_iou_still_works():
    assert box_iou([0, 0, 1, 1], [0, 0, 1, 1]) == pytest.approx(1.0)
    assert box_iou([0, 0, 1, 1], [2, 2, 3, 3]) == 0.0
