"""DINOv2 nearest-centroid scoring tests (PROJECT.md Phase 5, compressed).
Only the pure `score_patches` logic is tested here - no real model/network
involved, matching the rest of this test suite's speed (real DINOv2
inference is a slow, separate, manually-run smoke test, not part of the
default pytest run)."""
from __future__ import annotations

import numpy as np
import pytest

from mountnav.perception.dino_head import classify_patches_by_bbox, cosine_score, score_patches

DIM = 8


def test_cosine_score_matches_score_patches_before_localization():
    """`cosine_score` was factored out of `score_patches` (round 2,
    docs/deprecated/planning/DONE_label_view_detections_tasks.md - `DinoRingDetector.score_grid`
    needs the raw field, not just the localized result) - confirms the
    refactor didn't change the computed score itself."""
    positive_centroid = _unit(np.ones(DIM))
    negative_centroid = _unit(-np.ones(DIM))
    rng = np.random.default_rng(0)
    patches = rng.normal(size=(6, DIM))

    score = cosine_score(patches, positive_centroid, negative_centroid)

    norm = patches / np.linalg.norm(patches, axis=1, keepdims=True)
    expected = norm @ positive_centroid - norm @ negative_centroid
    np.testing.assert_allclose(score, expected)


def _unit(v):
    v = np.array(v, dtype=np.float64)
    return v / np.linalg.norm(v)


def test_picks_the_patch_closest_to_positive_centroid():
    gh, gw = 3, 3  # 9 patches, indices 0..8 in row-major order
    positive_centroid = _unit(np.ones(DIM))
    negative_centroid = _unit(-np.ones(DIM))

    patches = np.tile(negative_centroid, (gh * gw, 1))
    patches[4] = positive_centroid  # row=1, col=1 -> dead center of a 3x3 grid

    target_uv, target_scale, target_visible_p = score_patches(
        patches, gh, gw, w=100, h=100,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0,
    )

    assert target_uv is not None
    u, v = target_uv
    assert abs(u) < 1e-9 and abs(v) < 1e-9
    assert target_visible_p > 0.5


def test_below_threshold_reports_not_visible():
    gh, gw = 2, 2
    positive_centroid = _unit(np.ones(DIM))
    negative_centroid = _unit(-np.ones(DIM))
    # orthogonal to both centroids -> sim_pos == sim_neg == 0 -> score == 0 everywhere
    ambiguous = _unit(np.array([1, -1, 1, -1, 1, -1, 1, -1]))
    patches = np.tile(ambiguous, (gh * gw, 1))

    target_uv, target_scale, target_visible_p = score_patches(
        patches, gh, gw, w=100, h=100,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.5,  # deliberately strict
    )

    assert target_uv is None
    assert target_visible_p == 0.0


def test_grid_position_maps_to_correct_uv():
    gh, gw = 4, 4
    positive_centroid = _unit(np.ones(DIM))
    negative_centroid = _unit(-np.ones(DIM))
    patches = np.tile(negative_centroid, (gh * gw, 1))
    patches[0] = positive_centroid  # top-left patch (row 0, col 0)

    target_uv, _, _ = score_patches(
        patches, gh, gw, w=200, h=200,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0,
    )

    u, v = target_uv
    assert u < -0.5 and v < -0.5  # near the top-left corner of the frame


def _ring_loop_patches(gh, gw, positive_centroid, negative_centroid):
    """A hollow square loop (border cells "ring-like", interior
    "background") - the patch-grid equivalent of a real ring's rim +
    dissimilar hollow interior."""
    patches = np.zeros((gh * gw, len(positive_centroid)))
    for idx in range(gh * gw):
        gy, gx = divmod(idx, gw)
        on_border = gy in (0, gh - 1) or gx in (0, gw - 1)
        patches[idx] = positive_centroid if on_border else negative_centroid
    return patches


def test_ring_loop_extent_spans_full_diameter_not_just_filled_area():
    # 5x5 grid over a 500x500 image -> 100px cells. Border loop has 16 of
    # 25 patches (small filled *area*) but must span the *full* grid.
    gh, gw = 5, 5
    positive_centroid = _unit(np.ones(DIM))
    negative_centroid = _unit(-np.ones(DIM))
    patches = _ring_loop_patches(gh, gw, positive_centroid, negative_centroid)

    target_uv, target_scale, _ = score_patches(
        patches, gh, gw, w=500, h=500,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0,
    )

    u, v = target_uv
    assert abs(u) < 1e-9 and abs(v) < 1e-9  # centroid of the loop = true center, not a corner
    import math
    expected_radius = math.sqrt(500 * 500 / math.pi)  # bbox spans the whole 500x500 frame
    assert math.exp(target_scale) == pytest.approx(expected_radius, rel=1e-6)


def test_stricter_region_threshold_shrinks_the_filled_region():
    gh, gw = 5, 5
    positive_centroid = _unit(np.ones(DIM))
    negative_centroid = _unit(-np.ones(DIM))
    patches = _ring_loop_patches(gh, gw, positive_centroid, negative_centroid)
    # every border patch scores exactly 2.0 (identical unit vectors dotted
    # against opposite centroids) - region_threshold above that admits only
    # the seed patch itself, below/equal admits the whole connected loop
    _, scale_loose, _ = score_patches(
        patches, gh, gw, w=500, h=500,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0, region_threshold=0.0,
    )
    _, scale_strict, _ = score_patches(
        patches, gh, gw, w=500, h=500,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0, region_threshold=2.5,
    )

    assert scale_strict < scale_loose


def test_target_scale_reflects_connected_extent_not_one_patch():
    # 4x4 grid over a 400x400 image -> each cell is 100x100px
    gh, gw = 4, 4
    positive_centroid = np.array([1.0, 0.0])
    negative_centroid = np.array([0.0, 1.0])

    def make_patches(positive_indices):
        patches = np.tile(negative_centroid, (gh * gw, 1))
        for idx in positive_indices:
            patches[idx] = positive_centroid
        return patches

    _, scale_one_patch, _ = score_patches(
        make_patches([0]), gh, gw, w=400, h=400,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0,
    )
    # a contiguous 2x2 block: indices (0,0),(0,1),(1,0),(1,1) = 0,1,4,5
    _, scale_2x2_block, _ = score_patches(
        make_patches([0, 1, 4, 5]), gh, gw, w=400, h=400,
        positive_centroid=positive_centroid, negative_centroid=negative_centroid,
        score_threshold=0.0,
    )

    assert scale_2x2_block > scale_one_patch  # 4 connected patches -> bigger apparent radius
    import math
    assert scale_one_patch == pytest.approx(math.log(math.sqrt(100 * 100 / math.pi)), abs=1e-6)
    assert scale_2x2_block == pytest.approx(math.log(math.sqrt(4 * 100 * 100 / math.pi)), abs=1e-6)


def test_classify_patches_by_bbox_separates_center_from_corners():
    # 4x4 grid over a 100x100 image -> cell centers at 12.5/37.5/62.5/87.5 in each dim
    gh, gw = 4, 4
    bbox_px = (25, 25, 75, 75)  # covers the middle two cell-centers in each dim

    positive, negative = classify_patches_by_bbox(bbox_px, gh, gw, w=100, h=100,
                                                    margin_frac=0.15)

    center_idx = 1 * gw + 1  # row=1, col=1 -> center (37.5, 37.5), inside the bbox
    corner_idx = 0 * gw + 0  # row=0, col=0 -> corner (12.5, 12.5), well outside
    assert center_idx in positive
    assert corner_idx in negative
    assert center_idx not in negative
    assert corner_idx not in positive


def test_detect_shared_matches_per_head_detect_and_rejects_mismatched_backbones():
    """One patch-grid extraction for N heads must be equivalent to N separate
    `detect()` calls — the grid is a pure function of image and backbone, so
    only the MLP differs. Measured 2026-08-25: 10.8ms -> 5.8ms for the pair
    with zero output difference over 60 real frames.

    And a head that does NOT share the backbone must raise rather than be
    silently scored against another head's grid."""
    import numpy as np
    import torch

    from mountnav.perception.trained_head import TrainedHeadDetector, detect_shared
    from mountnav.schemas import Frame

    class _Tiny(torch.nn.Module):
        def __init__(self, bias: float) -> None:
            super().__init__()
            self.lin = torch.nn.Linear(4, 1)
            torch.nn.init.constant_(self.lin.weight, 0.5)
            torch.nn.init.constant_(self.lin.bias, bias)

        def forward(self, x):
            return self.lin(x).squeeze(-1)

    class _Stub(TrainedHeadDetector):
        """Bypasses __init__ so the test needs no DINOv2 download."""

        def __init__(self, head, model, thresholds=(0.5, 0.4, None)) -> None:
            self.head = head.eval()
            self.model = model
            self.processor = None
            self.grid_target = (4, 4)
            self.device = "cpu"
            self.score_threshold, self.region_threshold, self.size_threshold = thresholds

    trunk, other = object(), object()
    a, b = _Stub(_Tiny(0.0), trunk), _Stub(_Tiny(1.0), trunk)
    frame = Frame(seq=0, t_capture=0.0,
                  image=np.zeros((32, 48, 3), dtype=np.uint8), telem=None)

    grid = np.random.default_rng(0).random((16, 4)).astype(np.float32)

    def fake_extract(model, processor, image, target):
        assert model is trunk
        return grid, 4, 4

    import mountnav.perception.trained_head as th
    real = th.extract_patch_grid
    th.extract_patch_grid = fake_extract
    try:
        shared = detect_shared({"current": a, "next": b}, frame)
        sep = {"current": a.detect(frame), "next": b.detect(frame)}
        for k in ("current", "next"):
            assert shared[k].target_uv == sep[k].target_uv
            assert shared[k].target_visible_p == pytest.approx(sep[k].target_visible_p)
        # the two heads must not collapse to the same answer
        assert shared["current"].target_visible_p != shared["next"].target_visible_p

        with pytest.raises(ValueError):
            detect_shared({"current": a, "next": _Stub(_Tiny(0.0), other)}, frame)
    finally:
        th.extract_patch_grid = real
