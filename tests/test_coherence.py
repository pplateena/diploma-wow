"""Frame-level coherence rules (2026-08-23).

The rule that needs the most protection is #2: a `next` inside a `current`
is the REAL through-the-gate geometry when the size gap is large, and a
duplicate when it is small. Deleting the real one removes the signal the
two-class split exists to provide."""
from __future__ import annotations

import pytest

from mountnav.perception.coherence import (
    CURRENT_CLASS, NEXT_CLASS, CoherenceConfig, enforce, selected_current,
)

# (u, v, conf, w, h, cls)
BIG_CUR = (0.0, 0.0, 0.80, 0.40, 0.40, CURRENT_CLASS)
FAR_CUR = (0.60, 0.0, 0.60, 0.12, 0.12, CURRENT_CLASS)
FAR_NEXT = (0.60, 0.0, 0.60, 0.12, 0.12, NEXT_CLASS)


def classes(boxes):
    return [b[5] for b in boxes]


# --- rule 1: one ring, two labels -----------------------------------------

def test_same_ring_labelled_both_ways_keeps_the_confident_one():
    a = (0.0, 0.0, 0.90, 0.20, 0.20, CURRENT_CLASS)
    b = (0.01, 0.01, 0.40, 0.19, 0.19, NEXT_CLASS)
    out = enforce([a, b])
    assert out == [a]


def test_two_genuinely_separate_rings_both_survive():
    out = enforce([BIG_CUR, FAR_NEXT])
    assert len(out) == 2 and set(classes(out)) == {CURRENT_CLASS, NEXT_CLASS}


# --- rule 2: next inside current ------------------------------------------

def test_a_next_seen_through_the_gate_is_kept():
    """Measured on the real cache at 20-50x area ratio - this is the
    physical configuration, not an error."""
    through = (-0.02, -0.10, 0.70, 0.07, 0.07, NEXT_CLASS)   # ~33x smaller
    out = enforce([BIG_CUR, through])
    assert len(out) == 2 and NEXT_CLASS in classes(out)


def test_a_similar_sized_next_inside_a_current_is_dropped():
    dup = (0.02, 0.02, 0.50, 0.30, 0.30, NEXT_CLASS)          # ~1.8x smaller
    out = enforce([BIG_CUR, dup])
    assert classes(out) == [CURRENT_CLASS]


# --- rules 3/4: one current ------------------------------------------------

def test_only_one_current_survives():
    out = enforce([BIG_CUR, FAR_CUR])
    assert sum(c == CURRENT_CLASS for c in classes(out)) == 1


def test_the_losing_current_becomes_next_rather_than_vanishing():
    """The detector found that ring; it only named it wrong. Deleting
    discards a real detection and raises the miss rate."""
    out = enforce([BIG_CUR, FAR_CUR])
    assert len(out) == 2
    assert classes(out).count(NEXT_CLASS) == 1


def test_losers_can_be_deleted_instead():
    out = enforce([BIG_CUR, FAR_CUR],
                  CoherenceConfig(reclassify_losers=False))
    assert classes(out) == [CURRENT_CLASS]


def test_area_selector_prefers_the_nearer_ring_over_the_confident_one():
    """The sequential-race prior: the checkpoint you are flying at is nearer,
    so larger. Confidence is anti-correlated with what matters here."""
    small_confident = (0.6, 0.0, 0.99, 0.10, 0.10, CURRENT_CLASS)
    big_unsure = (0.0, 0.0, 0.30, 0.40, 0.40, CURRENT_CLASS)
    out = enforce([small_confident, big_unsure], CoherenceConfig(select_by="area"))
    assert selected_current(out)[3] == pytest.approx(0.40)


def test_conf_selector_picks_the_other_one():
    small_confident = (0.6, 0.0, 0.99, 0.10, 0.10, CURRENT_CLASS)
    big_unsure = (0.0, 0.0, 0.30, 0.40, 0.40, CURRENT_CLASS)
    out = enforce([small_confident, big_unsure], CoherenceConfig(select_by="conf"))
    assert selected_current(out)[2] == pytest.approx(0.99)


def test_head_selector_uses_the_dino_score():
    a = (0.0, 0.0, 0.90, 0.40, 0.40, CURRENT_CLASS)
    b = (0.6, 0.0, 0.50, 0.10, 0.10, CURRENT_CLASS)
    scores = {id(a): 0.1, id(b): 0.9}
    out = enforce([a, b], CoherenceConfig(select_by="head"),
                  head_score=lambda box: scores[id(box)])
    assert selected_current(out)[0] == pytest.approx(0.6)


def test_head_selector_without_a_scorer_does_not_crash():
    out = enforce([BIG_CUR, FAR_CUR], CoherenceConfig(select_by="head"))
    assert sum(c == CURRENT_CLASS for c in classes(out)) == 1


def test_unknown_selector_rejected():
    with pytest.raises(ValueError, match="unknown selector"):
        CoherenceConfig(select_by="vibes")


# --- pass-through ----------------------------------------------------------

def test_single_class_boxes_are_untouched():
    """Single-class weights have no coherence to enforce."""
    boxes = [(0.0, 0.0, 0.9, 0.2, 0.2), (0.5, 0.5, 0.8, 0.2, 0.2)]
    assert enforce(boxes) == boxes


def test_empty_and_single_box_frames():
    assert enforce([]) == []
    assert enforce([BIG_CUR]) == [BIG_CUR]


def test_a_frame_with_only_next_boxes_is_left_alone():
    out = enforce([FAR_NEXT])
    assert classes(out) == [NEXT_CLASS]


def test_selected_current_returns_none_when_there_is_none():
    assert selected_current([FAR_NEXT]) is None


# --- patch pooling ---------------------------------------------------------

def test_patch_scorer_prefers_the_box_over_the_ring():
    """A hot 2x2 blob at grid top-left; the box covering it must win."""
    import numpy as np

    from mountnav.perception.coherence import patch_scorer

    grid = np.zeros((10, 10))
    grid[1:3, 1:3] = 0.9
    s = patch_scorer(grid.ravel(), 10, 10)
    on_blob = (-0.6, -0.6, 0.5, 0.3, 0.3, CURRENT_CLASS)
    elsewhere = (0.6, 0.6, 0.5, 0.3, 0.3, CURRENT_CLASS)
    assert s(on_blob) > 0.5
    assert s(elsewhere) == pytest.approx(0.0)


def test_patch_scorer_is_not_a_size_prior():
    """Two rings of different size, each filling its own box the same way -
    the near/large one must not be penalised for being large, or `head`
    would be an inverted `area` prior and would systematically pick the
    far ring, which is the exact error being culled.

    A real ring's annulus is a roughly constant fraction of its bounding
    box (the stroke scales with the ring), which is why pooling a *fraction*
    of patches rather than a fixed count is the scale-invariant choice."""
    import numpy as np

    from mountnav.perception.coherence import patch_scorer

    grid = np.zeros((40, 40))
    grid[2:10, 2:10] = 0.9          # large ring, filling a large box
    grid[2:10, 2:10][2:6, 2:6] = 0.0    # hollow centre
    grid[30:34, 30:34] = 0.9        # small ring, filling a small box
    grid[30:34, 30:34][1:3, 1:3] = 0.0
    s = patch_scorer(grid.ravel(), 40, 40)
    large = (-0.7, -0.7, 0.5, 0.4, 0.4, CURRENT_CLASS)
    small = (0.6, 0.6, 0.5, 0.2, 0.2, CURRENT_CLASS)
    assert s(large) == pytest.approx(s(small), abs=0.15)


def test_patch_scorer_survives_an_offscreen_box():
    import numpy as np

    from mountnav.perception.coherence import patch_scorer

    s = patch_scorer(np.ones(100), 10, 10)
    assert s((5.0, 5.0, 0.5, 0.1, 0.1, CURRENT_CLASS)) == pytest.approx(0.0)


def test_margin_scorer_separates_two_equally_ring_like_boxes():
    """The failure `margin_scorer` exists to fix: both boxes look like rings
    to the `current` head, so only the `next` head's disagreement can tell
    them apart."""
    import numpy as np

    from mountnav.perception.coherence import margin_scorer, patch_scorer

    cur = np.zeros((20, 20))
    nxt = np.zeros((20, 20))
    cur[2:6, 2:6] = 0.8       # the current head likes BOTH rings...
    cur[14:18, 14:18] = 0.8
    nxt[14:18, 14:18] = 0.9   # ...but only the second one looks `next`

    a = (-0.6, -0.6, 0.5, 0.25, 0.25, CURRENT_CLASS)
    b = (0.6, 0.6, 0.5, 0.25, 0.25, CURRENT_CLASS)

    plain = patch_scorer(cur.ravel(), 20, 20)
    assert plain(a) == pytest.approx(plain(b), abs=0.05)   # indistinguishable

    m = margin_scorer(cur.ravel(), nxt.ravel(), 20, 20)
    assert m(a) > m(b)


def test_margin_scorer_stays_in_unit_range():
    """`area_head` multiplies by (0.5 + score); a negative would flip the
    product's ordering."""
    import numpy as np

    from mountnav.perception.coherence import margin_scorer

    rng = np.random.default_rng(0)
    m = margin_scorer(rng.random(400), rng.random(400), 20, 20)
    for _ in range(20):
        u, v = rng.uniform(-0.8, 0.8, 2)
        assert 0.0 <= m((u, v, 0.5, 0.2, 0.2, CURRENT_CLASS)) <= 1.0


# --- the decision record ---------------------------------------------------

def test_explain_reports_the_converged_pair():
    """The viewer paints these as one merged box carrying both confidences,
    so it needs the pair, not just the survivor."""
    from mountnav.perception.coherence import explain

    a = (0.0, 0.0, 0.90, 0.20, 0.20, CURRENT_CLASS)
    b = (0.01, 0.01, 0.40, 0.19, 0.19, NEXT_CLASS)
    rec = explain([a, b])
    assert rec.converged == [(a, b)]
    assert rec.boxes == [a]
    assert rec.dropped == [b]


def test_explain_reports_the_suppressed_current():
    from mountnav.perception.coherence import explain

    rec = explain([BIG_CUR, FAR_CUR])
    assert rec.selected == BIG_CUR
    assert len(rec.suppressed) == 1
    assert rec.suppressed[0][:5] == FAR_CUR[:5]
    assert rec.suppressed[0][5] == NEXT_CLASS


def test_explain_selects_even_when_there_is_only_one_current():
    """`selected` is what the viewer paints hot-orange; a lone current is
    still the one being steered at."""
    from mountnav.perception.coherence import explain

    rec = explain([BIG_CUR, FAR_NEXT])
    assert rec.selected == BIG_CUR
    assert rec.suppressed == []


def test_explain_selected_is_none_with_no_current():
    from mountnav.perception.coherence import explain

    assert explain([FAR_NEXT]).selected is None


def test_enforce_matches_explain():
    from mountnav.perception.coherence import explain

    boxes = [BIG_CUR, FAR_CUR, FAR_NEXT]
    assert enforce(boxes) == explain(boxes).boxes


def test_deleted_losers_are_reported_as_both_suppressed_and_dropped():
    from mountnav.perception.coherence import explain

    rec = explain([BIG_CUR, FAR_CUR], CoherenceConfig(reclassify_losers=False))
    assert rec.suppressed == [FAR_CUR] and FAR_CUR in rec.dropped
    assert rec.boxes == [BIG_CUR]


# --- selection hysteresis (2026-08-24) -------------------------------------

NEAR_A = (-0.2, 0.0, 0.60, 0.200, 0.200, CURRENT_CLASS)
NEAR_B = (0.2, 0.0, 0.62, 0.205, 0.205, CURRENT_CLASS)   # marginally bigger


def test_without_stickiness_a_near_tie_is_decided_by_the_margin_alone():
    """B wins on area by 5% - and would keep winning or losing on noise
    alone, which is the oscillation this exists to stop."""
    assert selected_current(enforce([NEAR_A, NEAR_B]))[0] == pytest.approx(0.2)


def test_stickiness_keeps_the_incumbent_through_a_near_tie():
    cfg = CoherenceConfig(stickiness=0.25)
    out = enforce([NEAR_A, NEAR_B], cfg, previous_uv=(-0.2, 0.0))
    assert selected_current(out)[0] == pytest.approx(-0.2)


def test_stickiness_yields_to_a_clearly_better_candidate():
    """Hysteresis must not lock onto a wrong ring forever - a challenger
    beating the incumbent by more than `stickiness` still takes it."""
    incumbent = (-0.2, 0.0, 0.6, 0.10, 0.10, CURRENT_CLASS)
    much_bigger = (0.2, 0.0, 0.6, 0.40, 0.40, CURRENT_CLASS)
    out = enforce([incumbent, much_bigger], CoherenceConfig(stickiness=0.25),
                  previous_uv=(-0.2, 0.0))
    assert selected_current(out)[0] == pytest.approx(0.2)


def test_stickiness_only_applies_within_the_radius():
    """A previous selection far from every candidate is not evidence about
    any of them."""
    cfg = CoherenceConfig(stickiness=0.9)
    out = enforce([NEAR_A, NEAR_B], cfg, previous_uv=(0.9, 0.9))
    assert selected_current(out)[0] == pytest.approx(0.2)   # margin decides again


def test_no_previous_selection_behaves_exactly_as_before():
    cfg = CoherenceConfig(stickiness=0.5)
    assert enforce([NEAR_A, NEAR_B], cfg) == enforce([NEAR_A, NEAR_B])


def test_stickiness_defaults_off():
    assert CoherenceConfig().stickiness == 0.0
