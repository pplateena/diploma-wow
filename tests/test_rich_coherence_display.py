"""Display roles for the coherence pass (2026-08-24).

Pure and Tk-free, like `BoxesPipeline.visible` itself - the point of the
culling being a display-time transform is that "did this rule eat a real
ring?" is answerable without a GPU or a window."""
from __future__ import annotations

import pytest

from mountnav.perception.coherence import CoherenceConfig
from mountnav.viewer.label_colors import COHERENCE_COLORS, dim
from mountnav.viewer.rich_detections import YoloBox, coherent_display

NEAR = YoloBox(0.0, 0.0, 0.90, 0.40, 0.40, "ring_current")
FAR = YoloBox(0.60, 0.0, 0.60, 0.12, 0.12, "ring_current")
SAME_RING_NEXT = YoloBox(0.01, 0.01, 0.50, 0.38, 0.38, "ring_next")
THROUGH_GATE = YoloBox(-0.02, -0.10, 0.70, 0.07, 0.07, "ring_next")


def by_role(boxes):
    return {b.role: b for b in boxes}


def test_the_steered_box_is_selected_even_when_it_is_also_a_convergence():
    """"Selected is always hot-orange" has to outrank the green, or on a
    frame where the chosen ring is also a merged pair the colour would
    answer the less useful question."""
    out = coherent_display([NEAR, SAME_RING_NEXT], CoherenceConfig())
    assert len(out) == 1
    assert out[0].role == "selected"
    assert out[0].conf_other == pytest.approx(0.50)   # still carries both numbers


def test_a_converged_pair_becomes_one_box_spanning_both():
    out = coherent_display([NEAR, SAME_RING_NEXT], CoherenceConfig())
    box = out[0]
    assert box.w_norm >= NEAR.w_norm and box.h_norm >= NEAR.h_norm


def test_the_losing_current_is_marked_suppressed_not_removed():
    """It stays on screen dimmed: a wrong pick has to be visible, not
    inferred from a metric afterwards."""
    out = coherent_display([NEAR, FAR], CoherenceConfig())
    roles = by_role(out)
    assert roles["selected"].u == pytest.approx(0.0)
    assert roles["suppressed"].u == pytest.approx(0.60)
    assert roles["suppressed"].cls == "ring_next"


def test_a_ring_seen_through_the_gate_keeps_its_own_box():
    """The two-class split exists for this frame; nothing may merge or
    dim it."""
    out = coherent_display([NEAR, THROUGH_GATE], CoherenceConfig())
    assert len(out) == 2
    assert by_role(out)["selected"].conf_other is None
    assert [b for b in out if b.role == ""][0].cls == "ring_next"


def test_single_class_boxes_get_no_roles():
    boxes = [YoloBox(0.0, 0.0, 0.9, 0.2, 0.2), YoloBox(0.5, 0.5, 0.8, 0.2, 0.2)]
    out = coherent_display(boxes, CoherenceConfig())
    assert all(b.role == "" and b.conf_other is None for b in out)


def test_dim_moves_toward_the_background_and_is_reversible_in_order():
    bright = COHERENCE_COLORS["selected"]
    assert dim(bright) != bright
    assert dim(bright, 0.0) == bright
    assert dim(bright, 1.0) == "#101014"
