"""Per-box condition predictor (2026-08-23) - pooling geometry and the
target mapping, which are where a silent error would hide."""
from __future__ import annotations

import numpy as np
import pytest
import torch

from mountnav.perception.condition import (
    CONSTRAINED, OPEN, ConditionNet, binary_traversability, box_geometry, feature_dim,
    load_condition_net, pool_region, save_condition_net,
)

GH, GW, DIM = 6, 8, 4


def _patches(value_fn):
    """(gh*gw, DIM) where each cell's vector is value_fn(gy, gx)."""
    return np.stack([np.full(DIM, value_fn(y, x), dtype=np.float32)
                     for y in range(GH) for x in range(GW)])


def test_interior_and_margin_are_pooled_separately():
    """The occluder usually extends past the ring, so the margin has to be
    its own vector rather than diluted into the interior."""
    # left half = 1.0, right half = 0.0
    patches = _patches(lambda y, x: 1.0 if x < GW // 2 else 0.0)
    inner, margin = np.split(pool_region(patches, GH, GW, [-0.9, -0.5, -0.6, 0.5]), 2)
    assert inner.mean() == pytest.approx(1.0)     # box sits in the left half
    assert margin.mean() == pytest.approx(1.0)    # its margin too, still left


def test_margin_picks_up_context_the_box_excludes():
    patches = _patches(lambda y, x: 1.0 if x == 0 else 0.0)
    # a box just right of column 0 - its interior misses the bright column,
    # its dilated margin should reach it
    inner, margin = np.split(pool_region(patches, GH, GW, [-0.7, -0.5, -0.5, 0.5]), 2)
    assert inner.mean() == pytest.approx(0.0)
    assert margin.mean() > 0.0


def test_empty_region_contributes_zeros_not_the_other_region():
    """A full-frame box has no margin; borrowing the interior's vector there
    would invent context that is not in the image."""
    patches = _patches(lambda y, x: 1.0)
    inner, margin = np.split(pool_region(patches, GH, GW, [-1.0, -1.0, 1.0, 1.0]), 2)
    assert inner.mean() == pytest.approx(1.0)
    assert margin.mean() == pytest.approx(0.0)


def test_pooling_is_size_aware_not_just_position():
    """Same centre, different size, asymmetric field: a ring occupying a
    third of the screen is a different situation from the same texture at a
    tenth of it. (A symmetric field would pool identically at both sizes,
    which is why this fixture is one-sided.)"""
    patches = _patches(lambda y, x: 1.0 if x < 2 else 0.0)
    small = pool_region(patches, GH, GW, [-0.1, -0.1, 0.1, 0.1])
    large = pool_region(patches, GH, GW, [-1.0, -1.0, 1.0, 1.0])
    assert np.split(small, 2)[0].mean() == pytest.approx(0.0)
    assert np.split(large, 2)[0].mean() > 0.0


def test_box_geometry_carries_scale_and_position():
    g = box_geometry([-0.2, -0.1, 0.2, 0.1])
    assert g[0] == pytest.approx(0.4) and g[1] == pytest.approx(0.2)
    assert g[2] == pytest.approx(0.08)              # area
    assert g[4] == pytest.approx(0.0) and g[5] == pytest.approx(0.0)


# --- target mapping --------------------------------------------------------

def test_partial_and_blocked_are_both_constrained():
    assert binary_traversability("partial") == CONSTRAINED
    assert binary_traversability("blocked") == CONSTRAINED


def test_open_maps_to_open():
    assert binary_traversability("open") == OPEN


def test_unsure_is_excluded_rather_than_forced():
    """`unsure` means the labeller could not read the frame - folding it
    either way would manufacture the guessed-label problem it exists to
    avoid."""
    assert binary_traversability("unsure") is None


def test_a_deferred_answer_is_excluded_too():
    """Boxes labelled with 'skip class prompt' on have no answer at all."""
    assert binary_traversability(None) is None


# --- model round-trip ------------------------------------------------------

def test_two_heads_produce_two_outputs():
    net = ConditionNet(dim=feature_dim(), hidden=8)
    occ, trav = net(torch.zeros(3, feature_dim()))
    assert occ.shape == (3, 5) and trav.shape == (3,)


def test_save_load_round_trip(tmp_path):
    net = ConditionNet(dim=feature_dim(), hidden=8)
    net.eval()          # the trunk has dropout; compare inference behaviour
    path = tmp_path / "condition.pt"
    save_condition_net(net, path, {"stage": "hybrid"})
    loaded = load_condition_net(path)
    x = torch.randn(2, feature_dim())
    a, b = net(x)
    c, d = loaded(x)
    assert loaded.meta["stage"] == "hybrid"
    torch.testing.assert_close(a, c)
    torch.testing.assert_close(b, d)
