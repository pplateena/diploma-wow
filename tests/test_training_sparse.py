"""Training on pruned DAgger episodes without letting the pruning show (2026-09-16).

A pruned episode keeps frames - and so detections - only around takeover
spans. Two things then go wrong silently if nothing stops them:

1. **Feature memory reaches across the gap.** `@cur.log_age`, `@cur.recency`,
   `@cur.last_size` and `@cur.seen` carry when the ring was last seen. At the
   start of a kept run they hold what was true before the gap, where a dense
   recording would have seen the ring a moment ago. `exact_state_mask` keeps
   only the chunks whose row a dense recording would have produced.
2. **Normalization over unobserved ticks.** ~70% of a pruned episode's ticks
   were never shown to a detector and read as "no ring". `fit_normalization`
   with `observed=` fits over the ticks that had a frame.

Synthetic detection rows only; nothing under data/.
"""
from __future__ import annotations

import numpy as np
import pytest

from mountnav.policy.features_v2 import LIVE_BASELINE, FeatureSpec, build_matrix
from mountnav.policy.training_gen5 import (
    RECENCY_SETTLE_TAUS, exact_state_mask, fit_normalization, memory_requirements,
)

SPEC = FeatureSpec(columns=LIVE_BASELINE)
DT = 0.023


def _det(cur: bool = False, nxt: bool = False, size: float = 0.1) -> dict:
    classes = []
    if cur:
        classes.append({"cls": "current", "present": True, "uv": [0.1, 0.2],
                        "extent": [size, size]})
    if nxt:
        classes.append({"cls": "next", "present": True, "uv": [0.3, 0.4],
                        "extent": [size, size]})
    return {"classes": classes}


def _ts(n: int) -> list[float]:
    return [i * DT for i in range(n)]


# ---------------------------------------------------------------------------
# which columns are memory, and how they are judged
# ---------------------------------------------------------------------------

def test_the_baseline_memory_columns_are_exactly_the_detection_state_ones():
    reqs = memory_requirements(SPEC)
    assert set(reqs) == {"@cur.log_age", "@cur.last_size", "@cur.seen",
                         "@cur.recency:0.30", "@nxt.recency:0.30"}
    assert reqs["@cur.log_age"] == ("current", None)
    assert reqs["@nxt.recency:0.30"][0] == "next"
    assert reqs["@cur.recency:0.30"][1] == pytest.approx(RECENCY_SETTLE_TAUS * 0.30)


def test_telemetry_columns_are_never_judged():
    """They read ticks.jsonl, which a pruned episode keeps whole."""
    reqs = memory_requirements(SPEC)
    assert not any(c in reqs for c in ("@facing_rate", "@facing_delta:0.50",
                                       "@glide_decel", "@boost"))


def test_an_unclassified_detection_column_is_refused_not_waved_through():
    """`FeatureSpec` already rejects unregistered names, so the case this
    guards is a NEW per-class column registered in features_v2 later and never
    classified here. A stub spec stands in for that future registration."""
    from types import SimpleNamespace
    with pytest.raises(ValueError, match="does not know"):
        memory_requirements(SimpleNamespace(columns=("@cur.age", "@cur.mystery")))


# ---------------------------------------------------------------------------
# the mask
# ---------------------------------------------------------------------------

def test_a_dense_run_seen_from_the_start_is_exact_everywhere():
    n = 20
    dets = [_det(cur=True, nxt=True) for _ in range(n)]
    mask = exact_state_mask(_ts(n), dets, np.ones(n, bool), SPEC)
    assert mask.all()


def test_ticks_without_a_frame_are_never_exact():
    n = 20
    observed = np.zeros(n, bool)
    observed[5:15] = True
    dets = [_det(cur=True, nxt=True) if observed[i] else None for i in range(n)]
    mask = exact_state_mask(_ts(n), dets, observed, SPEC)
    assert not mask[:5].any() and not mask[15:].any()
    assert mask[5:15].all()


def test_the_start_of_a_run_is_inexact_until_the_ring_is_seen_in_it():
    """The bug: cur seen before the gap, not yet inside the run. log_age and
    last_size still describe the sighting from before the gap."""
    n = 30
    observed = np.zeros(n, bool)
    observed[:5] = True                              # first run: cur seen
    observed[15:] = True                             # second run after a gap
    dets = [None] * n
    for i in range(5):
        dets[i] = _det(cur=True, nxt=True)
    for i in range(20, n):                           # cur reappears at tick 20
        dets[i] = _det(cur=True, nxt=True)
    mask = exact_state_mask(_ts(n), dets, observed, SPEC)
    assert not mask[15:20].any(), "memory from before the gap was accepted"
    assert mask[20:].all()


def test_this_matters_the_features_really_differ_at_the_run_start():
    """Build the matrix both ways - dense truth (cur seen through the gap) and
    the pruned view - and show the rows the mask rejects are the ones that
    differ, and the ones it keeps are identical."""
    n = 40
    observed = np.zeros(n, bool)
    observed[:5] = True
    observed[20:] = True
    truth = [_det(cur=True, nxt=True) if i < 18 or i >= 24 else _det()
             for i in range(n)]
    pruned = [truth[i] if observed[i] else None for i in range(n)]
    telems = [None] * n
    dense = build_matrix(_ts(n), truth, telems, SPEC)
    sparse = build_matrix(_ts(n), pruned, telems, SPEC)
    mask = exact_state_mask(_ts(n), pruned, observed, SPEC)
    differs = ~np.isclose(dense, sparse, atol=1e-2).all(axis=1)
    assert differs[20:24].any(), "fixture does not exercise the gap"
    assert not (mask & differs).any(), "the mask kept a row that differs"
    assert mask[24:].all()


def test_seen_is_monotone_so_an_earlier_sighting_is_enough_for_it():
    spec = FeatureSpec(columns=("@cur.seen",))
    n = 12
    observed = np.array([1, 1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1], bool)
    dets = [_det(cur=True), _det()] + [None, None] + [_det()] * 8
    mask = exact_state_mask(_ts(n), dets, observed, spec)
    assert mask[4:].all()


def test_last_size_needs_a_sighting_that_carried_a_size():
    spec = FeatureSpec(columns=("@cur.last_size",))
    n = 6
    observed = np.ones(n, bool)
    dets = [_det(cur=True, size=0.0), _det(cur=True, size=0.0),
            _det(cur=True, size=0.2), _det(), _det(), _det()]
    mask = exact_state_mask(_ts(n), dets, observed, spec)
    assert list(mask) == [False, False, True, True, True, True]


def test_recency_settles_once_the_run_outlasts_it():
    """nxt never seen in the run: recency is still exact after ln(100)*tau."""
    spec = FeatureSpec(columns=("@nxt.recency:0.30",))
    settle = RECENCY_SETTLE_TAUS * 0.30
    n = int(settle / DT) + 10
    observed = np.ones(n, bool)
    observed[0] = False                              # a gap right before
    dets = [None] + [_det()] * (n - 1)
    mask = exact_state_mask(_ts(n), dets, observed, spec)
    first_ok = int(np.argmax(mask))
    assert (first_ok - 1) * DT >= settle - DT
    assert mask[first_ok:].all() and not mask[:first_ok].any()


def test_a_history_window_needs_every_row_stored():
    spec = FeatureSpec(columns=("cur.present",), history=3)
    n = 10
    observed = np.ones(n, bool)
    observed[4] = False
    mask = exact_state_mask(_ts(n), [_det(cur=True)] * n, observed, spec)
    assert not mask[4] and not mask[5] and not mask[6]
    assert mask[7:].all() and mask[2:4].all()


def test_mismatched_lengths_are_refused():
    with pytest.raises(ValueError):
        exact_state_mask(_ts(5), [None] * 4, np.ones(5, bool), SPEC)


# ---------------------------------------------------------------------------
# normalization
# ---------------------------------------------------------------------------

def test_normalization_ignores_ticks_nobody_looked_at():
    spec = FeatureSpec(columns=("cur.uv.0",))
    mat = np.array([[1.0], [3.0], [0.0], [0.0], [0.0], [0.0]], np.float32)
    observed = np.array([True, True, False, False, False, False])
    mean, std = fit_normalization({"ep": mat}, spec, observed={"ep": observed})
    assert mean[0] == pytest.approx(2.0)
    assert std[0] == pytest.approx(1.0)
    mean_all, _ = fit_normalization({"ep": mat}, spec)
    assert mean_all[0] == pytest.approx(4.0 / 6.0), "the unfixed number, for contrast"


def test_normalization_of_dense_episodes_is_unchanged():
    spec = FeatureSpec(columns=("cur.uv.0",))
    mat = np.arange(10, dtype=np.float32).reshape(-1, 1)
    a = fit_normalization({"ep": mat}, spec)
    b = fit_normalization({"ep": mat}, spec, observed={})
    assert np.allclose(a[0], b[0]) and np.allclose(a[1], b[1])


def test_the_observed_mask_and_a_segment_span_combine():
    spec = FeatureSpec(columns=("cur.uv.0",))
    mat = np.array([[1.0], [2.0], [100.0], [0.0], [3.0]], np.float32)
    observed = np.array([True, True, True, False, True])
    mean, _ = fit_normalization({"ep": mat}, spec, exclude={"ep": (2, 2)},
                                observed={"ep": observed})
    assert mean[0] == pytest.approx(2.0)


def test_a_mask_of_the_wrong_length_is_refused():
    spec = FeatureSpec(columns=("cur.uv.0",))
    with pytest.raises(ValueError, match="observed mask"):
        fit_normalization({"ep": np.zeros((4, 1), np.float32)}, spec,
                          observed={"ep": np.ones(3, bool)})
