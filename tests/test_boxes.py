"""Box de-duplication tests (2026-08-23): nested duplicates collapse,
genuinely separate rings do not, and chains group transitively.

The "must NOT merge" cases matter more than the "must merge" ones here -
collapsing a current + next checkpoint pair into one box would put the
policy's target between two real rings, which is worse than picking
either (docs/devlog.md 2026-08-23)."""
from __future__ import annotations

import pytest

from mountnav.perception.boxes import (
    area_ratio, dedupe_boxes, intersection_over_smaller, same_class,
)

# (u, v, conf, w, h)
BIG = (0.0, 0.0, 0.46, 0.40, 0.40)
NESTED = (0.05, 0.05, 0.34, 0.16, 0.16)      # fully inside BIG - IoU only 0.16
FAR = (0.60, 0.0, 0.71, 0.20, 0.20)          # a different ring entirely


def test_nested_box_scores_one_on_ios_but_low_on_iou():
    assert intersection_over_smaller(BIG, NESTED) == pytest.approx(1.0)
    assert intersection_over_smaller(NESTED, BIG) == pytest.approx(1.0)


def test_disjoint_boxes_score_zero():
    assert intersection_over_smaller(BIG, FAR) == 0.0


def test_nested_duplicates_collapse_to_the_confident_one():
    out = dedupe_boxes([BIG, NESTED])
    assert out == [BIG]


def test_two_real_rings_are_never_merged():
    out = dedupe_boxes([BIG, FAR])
    assert len(out) == 2
    assert out[0] == FAR  # sorted best-confidence first


def test_the_hard_case_keeps_both_rings_while_de_duping_one_of_them():
    """Image #3: current ring (with a nested duplicate) plus the next
    checkpoint nearby. Two objects out, not one, not three."""
    out = dedupe_boxes([BIG, NESTED, FAR])
    assert out == [FAR, BIG]


def test_partial_overlap_below_threshold_survives():
    # half of the smaller box's area overlaps -> IoS 0.5, under the 0.70 default
    other = (0.20, 0.0, 0.30, 0.20, 0.40)
    assert intersection_over_smaller(BIG, other) == pytest.approx(0.5)
    assert len(dedupe_boxes([BIG, other])) == 2


def test_chain_groups_transitively():
    """A inside B, B overlapping C, but A and C overlap too little to
    merge directly: one cluster, not a merge that leaves a duplicate
    behind."""
    a = (-0.07, 0.0, 0.30, 0.16, 0.16)   # fully inside b, 3.5x smaller
    b = (0.0, 0.0, 0.50, 0.30, 0.30)
    c = (0.06, 0.0, 0.40, 0.30, 0.30)    # IoS 0.8 with b
    assert intersection_over_smaller(a, c) == pytest.approx(0.625)
    assert dedupe_boxes([a, b, c]) == [b]


def test_union_mode_takes_the_cluster_bounding_box():
    """A box mostly inside BIG but poking out of its right edge: the union
    stretches to cover both, and carries the cluster's best confidence."""
    partial = (0.14, 0.0, 0.30, 0.20, 0.20)   # x 0.04..0.24 -> IoS 0.8 with BIG
    assert intersection_over_smaller(BIG, partial) == pytest.approx(0.8)
    out = dedupe_boxes([BIG, partial], mode="union")
    assert len(out) == 1
    u, v, conf, w, h = out[0]
    assert conf == 0.46                            # cluster's best confidence
    assert (w, h) == pytest.approx((0.44, 0.40))   # x spans -0.20 .. 0.24
    assert (u, v) == pytest.approx((0.02, 0.0))


def test_single_and_empty_inputs_pass_through():
    assert dedupe_boxes([]) == []
    assert dedupe_boxes([BIG]) == [BIG]


def test_unknown_mode_rejected():
    with pytest.raises(ValueError, match="unknown merge mode"):
        dedupe_boxes([BIG, NESTED], mode="average")


# --- the size guard: a ring seen THROUGH a ring is not a duplicate ---

# Real pair from the cache (run23 frame 493): a huge near ring the player is
# flying at, with the next checkpoint visible through its opening. IoS 0.87 -
# containment says "duplicate" - but the areas differ by 34x and the centers
# sit 0.39 uv apart.
NEAR_GATE = (0.02, 0.17, 0.84, 0.52, 0.89)
NEXT_THROUGH_GATE = (-0.02, -0.22, 0.72, 0.09, 0.15)


def test_ring_seen_through_a_gate_is_contained_but_not_merged():
    assert intersection_over_smaller(NEAR_GATE, NEXT_THROUGH_GATE) > 0.70
    assert area_ratio(NEAR_GATE, NEXT_THROUGH_GATE) > 30
    assert len(dedupe_boxes([NEAR_GATE, NEXT_THROUGH_GATE])) == 2


def test_without_the_size_guard_the_next_checkpoint_is_deleted():
    """Why the guard is not optional: IoS alone eats the exact signal the
    two-class work is meant to add."""
    out = dedupe_boxes([NEAR_GATE, NEXT_THROUGH_GATE], max_area_ratio=float("inf"))
    assert out == [NEAR_GATE]


def test_guard_still_allows_ordinary_nested_duplicates():
    assert area_ratio(BIG, NESTED) == pytest.approx(6.25)   # under the 8x default
    assert dedupe_boxes([BIG, NESTED]) == [BIG]


def test_degenerate_zero_area_box_never_merges():
    flat = (0.0, 0.0, 0.20, 0.0, 0.10)
    assert area_ratio(BIG, flat) == float("inf")
    assert len(dedupe_boxes([BIG, flat])) == 2


# --- class-aware de-duplication (2026-08-23) -------------------------------

# Same geometry as the through-the-gate pair, now carrying class names from
# two-class weights: rejected exactly rather than statistically.
NEAR_CUR = (0.02, 0.17, 0.84, 0.52, 0.89, "ring_current")
NEXT_THROUGH = (-0.02, -0.22, 0.72, 0.09, 0.15, "ring_next")


def test_boxes_of_different_classes_never_merge():
    assert not same_class(NEAR_CUR, NEXT_THROUGH)
    # even with the size guard disabled, which is what used to reject this pair
    out = dedupe_boxes([NEAR_CUR, NEXT_THROUGH], max_area_ratio=float("inf"))
    assert len(out) == 2


def test_same_class_duplicates_still_merge():
    big = (0.0, 0.0, 0.46, 0.40, 0.40, "ring_current")
    nested = (0.05, 0.05, 0.34, 0.16, 0.16, "ring_current")
    assert dedupe_boxes([big, nested]) == [big]


def test_classless_boxes_are_never_separated_by_the_class_test():
    """Single-class weights and cache v2 rows carry no class - the test must
    not start splitting them."""
    assert same_class(BIG, NESTED)
    assert dedupe_boxes([BIG, NESTED]) == [BIG]


def test_a_classed_and_a_classless_box_still_merge():
    assert same_class(BIG, (0.05, 0.05, 0.34, 0.16, 0.16, "ring_current"))


def test_union_mode_carries_the_cluster_class():
    a = (0.0, 0.0, 0.46, 0.40, 0.40, "ring_current")
    b = (0.14, 0.0, 0.30, 0.20, 0.20, "ring_current")
    out = dedupe_boxes([a, b], mode="union")
    assert len(out) == 1 and out[0][5] == "ring_current"
