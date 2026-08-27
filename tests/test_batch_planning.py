"""Batch planning: coverage-weighted allocation + timeline spreading.

Both behaviours came from real reports - every pick landing in the first 8%
of every episode, and equal round-robin leaving under-covered runs behind."""
from __future__ import annotations

import random
from collections import Counter
from pathlib import Path

import pytest

from mountnav.viewer.sampling import (
    allocate_by_coverage, label_density, plan_batch, spread_over_timeline,
)


class FakeEpisode:
    def __init__(self, name, n_frames):
        self.path = Path("data/episodes") / name
        self.n_frames = n_frames


SECTIONS = {"run6": "dirty", "run7": "dirty", "run20": "dirty",
            "run1": "optimal", "run21": "clean", "run_control": "control"}


# --- allocation ------------------------------------------------------------

def test_allocation_is_inverse_to_coverage():
    """The user's own spec: a 10%-covered run and a 1%-covered run split 11
    labels roughly 1 and 10."""
    got = allocate_by_coverage(11, ["a", "b"], {"a": 100, "b": 10}, {"a": 1000, "b": 1000})
    assert got["b"] > got["a"] * 5
    assert got["a"] + got["b"] == 11


def test_allocation_equalises_density_not_count():
    """A 4000-frame run needs more labels than a 1000-frame run to reach the
    same coverage, so it gets more."""
    got = allocate_by_coverage(50, ["long", "short"], {"long": 10, "short": 10},
                               {"long": 4000, "short": 1000})
    assert got["long"] > got["short"]


def test_an_unlabelled_episode_gets_a_large_but_finite_share():
    got = allocate_by_coverage(20, ["fresh", "done"], {"fresh": 0, "done": 200},
                               {"fresh": 1000, "done": 1000})
    assert got["fresh"] > got["done"]
    assert got["fresh"] + got["done"] == 20        # not infinite, not a crash


def test_allocation_sums_exactly_to_the_quota():
    got = allocate_by_coverage(37, list("abcde"),
                               {c: i * 3 for i, c in enumerate("abcde")},
                               {c: 1000 for c in "abcde"})
    assert sum(got.values()) == 37


def test_zero_quota_allocates_nothing():
    assert allocate_by_coverage(0, ["a"], {"a": 1}, {"a": 10}) == {}


def test_density_smoothing_keeps_zero_finite():
    assert label_density(0, 1000) > 0


# --- timeline spreading ----------------------------------------------------

def test_picks_avoid_regions_that_are_already_labelled():
    """The reported bug: re-running the labeller kept serving the same
    opening region."""
    labeled = set(range(0, 200))          # first fifth of a 1000-frame run
    got = spread_over_timeline(1000, labeled, 10, bins=10, rng=random.Random(0))
    assert all(i >= 200 for i in got)


def test_picks_spread_across_the_whole_episode():
    got = spread_over_timeline(1000, set(), 10, bins=10, rng=random.Random(0))
    assert min(got) < 200 and max(got) > 800
    # one per bin, so no two picks share a bin
    assert len({i // 100 for i in got}) == 10


def test_never_returns_an_already_labelled_frame():
    labeled = {i for i in range(0, 1000, 2)}
    got = spread_over_timeline(1000, labeled, 50, rng=random.Random(0))
    assert not (set(got) & labeled)


def test_exhausted_episode_returns_what_it_has():
    got = spread_over_timeline(10, set(range(8)), 5, rng=random.Random(0))
    assert sorted(got) == [8, 9]


def test_no_duplicates():
    got = spread_over_timeline(500, set(), 100, rng=random.Random(0))
    assert len(set(got)) == len(got)


# --- plan_batch ------------------------------------------------------------

@pytest.fixture
def episodes():
    return [FakeEpisode("run6", 2000), FakeEpisode("run7", 2000),
            FakeEpisode("run20", 2000), FakeEpisode("run1", 2000),
            FakeEpisode("run21", 2000), FakeEpisode("run_control", 2000)]


def _labels(**per_episode):
    return [{"episode": f"data/episodes/{name}", "frame_idx": i}
            for name, n in per_episode.items() for i in range(n)]


def test_holdout_is_excluded_by_default(episodes):
    got = plan_batch(episodes, [], SECTIONS, 30, holdout={"run20"}, seed=0)
    assert "run20" not in {p.name for p, _ in got}


def test_holdout_only_targets_the_validation_episodes(episodes):
    """Building a val set was impossible before this - and without one no
    detector number means anything."""
    got = plan_batch(episodes, [], SECTIONS, 20, holdout={"run20", "run1"},
                     holdout_only=True, seed=0)
    assert {p.name for p, _ in got} == {"run20", "run1"}
    assert len(got) == 20


def test_excluded_episodes_never_appear(episodes):
    got = plan_batch(episodes, [], SECTIONS, 30, exclude={"run6"}, seed=0)
    assert "run6" not in {p.name for p, _ in got}


def test_control_section_is_never_drawn(episodes):
    got = plan_batch(episodes, [], SECTIONS, 30, seed=0)
    assert "run_control" not in {p.name for p, _ in got}


def test_custom_mix_is_respected(episodes):
    got = plan_batch(episodes, [], SECTIONS, 20, mix={"clean": 1.0}, seed=0)
    assert {p.name for p, _ in got} == {"run21"}


def test_under_covered_episode_gets_the_bigger_share(episodes):
    labels = _labels(run6=200, run7=5)
    got = plan_batch(episodes, labels, SECTIONS, 30, mix={"dirty": 1.0},
                     holdout={"run20"}, seed=0)
    counts = Counter(p.name for p, _ in got)
    assert counts["run7"] > counts["run6"]


def test_frames_avoid_already_labelled_regions(episodes):
    labels = _labels(run21=400)          # first fifth of run21
    got = plan_batch(episodes, labels, SECTIONS, 10, mix={"clean": 1.0}, seed=0)
    assert all(i >= 400 for _p, i in got)


def test_no_duplicate_frames(episodes):
    got = plan_batch(episodes, [], SECTIONS, 60, seed=0)
    assert len(set(got)) == len(got)
