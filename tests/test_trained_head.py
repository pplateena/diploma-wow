"""mountnav.perception.trained_head tests (2026-08-18) - pure module/logic
tests, no real DINOv2 forward pass involved (matches tests/test_dino_head.py's
speed convention)."""
from __future__ import annotations

import math

import numpy as np
import pytest
import torch

from mountnav.perception.dino_head import localize_from_scores
from mountnav.perception.trained_head import DEFAULT_SIZE_THRESHOLD, LinearHead, MlpHead, load_head, save_head


def test_linear_head_output_shape():
    head = LinearHead(dim=8)
    x = torch.randn(5, 8)

    out = head(x)

    assert out.shape == (5,)


def test_mlp_head_output_shape():
    head = MlpHead(dim=8, hidden=4)
    x = torch.randn(5, 8)

    out = head(x)

    assert out.shape == (5,)


def test_linear_head_single_sample_shape():
    head = LinearHead(dim=8)
    out = head(torch.randn(1, 8))

    assert out.shape == (1,)


def test_save_and_load_linear_head_round_trips(tmp_path):
    head = LinearHead(dim=8)
    x = torch.randn(3, 8)
    before = head(x)

    save_head(head, tmp_path / "head.pt", kind="linear")
    loaded = load_head(tmp_path / "head.pt")

    assert isinstance(loaded, LinearHead)
    assert torch.allclose(before, loaded(x))


def test_save_and_load_mlp_head_round_trips(tmp_path):
    head = MlpHead(dim=8, hidden=4)
    x = torch.randn(3, 8)
    before = head(x)

    save_head(head, tmp_path / "head.pt", kind="mlp")
    loaded = load_head(tmp_path / "head.pt")

    assert isinstance(loaded, MlpHead)
    assert torch.allclose(before, loaded(x))


# -- localize_from_scores (shared with dino_head.score_patches - these
# exercise it directly with an arbitrary score array, the way
# TrainedHeadDetector calls it) --------------------------------------------

def test_localize_from_scores_below_threshold_reports_not_visible():
    score = np.array([0.1, 0.2, 0.15, 0.05])

    target_uv, _, target_visible_p = localize_from_scores(
        score, gh=2, gw=2, w=100, h=100, score_threshold=0.5, region_threshold=0.5)

    assert target_uv is None
    assert target_visible_p == 0.0


def test_localize_from_scores_ring_loop_spans_full_extent():
    # same 5x5 hollow-loop construction as test_dino_head.py's
    # test_ring_loop_extent_spans_full_diameter_not_just_filled_area, but
    # driving localize_from_scores directly with a plain score array
    gh, gw = 5, 5
    score = np.zeros(gh * gw)
    for idx in range(gh * gw):
        gy, gx = divmod(idx, gw)
        if gy in (0, gh - 1) or gx in (0, gw - 1):
            score[idx] = 1.0

    target_uv, target_scale, _ = localize_from_scores(
        score, gh, gw, w=500, h=500, score_threshold=0.5, region_threshold=0.5)

    u, v = target_uv
    assert abs(u) < 1e-9 and abs(v) < 1e-9
    expected_radius = math.sqrt(500 * 500 / math.pi)
    assert math.exp(target_scale) == pytest.approx(expected_radius, rel=1e-6)


# -- size_threshold (2026-08-21) - decouples the size extent from the
# position region for TrainedHeadDetector's saturated sigmoid score field
# (see localize_from_scores's docstring and DEFAULT_SIZE_THRESHOLD's
# comment in trained_head.py) --------------------------------------------

def _hollow_loop_score(gh, gw, corner_cells, corner_score, loop_score):
    """Same 5x5 border-loop construction as the extent tests above, but a
    small `corner_cells` subset of the loop scores higher than the rest -
    models a trained head's saturated field, where most true-rim patches
    cluster near the top of the range but a few score lower."""
    score = np.zeros(gh * gw)
    for idx in range(gh * gw):
        gy, gx = divmod(idx, gw)
        if gy in (0, gh - 1) or gx in (0, gw - 1):
            score[idx] = corner_score if (gy, gx) in corner_cells else loop_score
    return score


def test_size_threshold_shrinks_extent_without_moving_position():
    gh, gw = 5, 5
    corner_cells = {(0, 0), (0, 1), (1, 0)}
    score = _hollow_loop_score(gh, gw, corner_cells, corner_score=2.0, loop_score=1.0)

    target_uv, target_scale, _ = localize_from_scores(
        score, gh, gw, w=500, h=500, score_threshold=0.5, region_threshold=0.5)
    target_uv_strict, target_scale_strict, _ = localize_from_scores(
        score, gh, gw, w=500, h=500, score_threshold=0.5, region_threshold=0.5,
        size_threshold=1.5)

    # region growth (and therefore position) is unaffected by size_threshold -
    # the full 16-patch loop still joins the region at region_threshold=0.5
    assert target_uv == target_uv_strict
    # but the size extent shrinks to just the high-scoring corner cluster
    assert math.exp(target_scale_strict) < math.exp(target_scale)
    cell_px = 500 / gw  # 2x2 corner block -> 100px cells
    expected_radius = math.sqrt((2 * cell_px) * (2 * cell_px) / math.pi)
    assert math.exp(target_scale_strict) == pytest.approx(expected_radius, rel=1e-6)


def test_size_threshold_falls_back_to_full_region_if_nothing_qualifies():
    gh, gw = 5, 5
    score = _hollow_loop_score(gh, gw, corner_cells=set(), corner_score=0.0, loop_score=1.0)

    _, target_scale, _ = localize_from_scores(
        score, gh, gw, w=500, h=500, score_threshold=0.5, region_threshold=0.5)
    _, target_scale_impossible, _ = localize_from_scores(
        score, gh, gw, w=500, h=500, score_threshold=0.5, region_threshold=0.5,
        size_threshold=5.0)  # nothing in the region scores this high

    assert target_scale_impossible == pytest.approx(target_scale)


def test_default_size_threshold_is_stricter_than_default_region_threshold():
    from mountnav.perception.trained_head import DEFAULT_REGION_THRESHOLD
    assert DEFAULT_SIZE_THRESHOLD > DEFAULT_REGION_THRESHOLD
