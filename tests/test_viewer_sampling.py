"""mountnav.viewer.sampling tests (2026-08-17) - random-batch pool
construction, built from manifest n_frames rather than loaded ticks."""
from __future__ import annotations

from pathlib import Path

from mountnav.viewer.episodes import EpisodeInfo
from mountnav.viewer.sampling import build_pool, sample_pool


def test_build_pool_covers_every_frame_of_every_episode():
    episodes = [
        EpisodeInfo(path=Path("data/episodes/run1"), course="a", mount="m", n_frames=3),
        EpisodeInfo(path=Path("data/episodes/run2"), course="b", mount="m", n_frames=2),
    ]

    pool = build_pool(episodes, labels=[])

    assert pool == [
        (Path("data/episodes/run1"), 0), (Path("data/episodes/run1"), 1),
        (Path("data/episodes/run1"), 2),
        (Path("data/episodes/run2"), 0), (Path("data/episodes/run2"), 1),
    ]


def test_build_pool_excludes_already_labeled_frames():
    episodes = [EpisodeInfo(path=Path("data/episodes/run1"), course="a", mount="m", n_frames=3)]
    labels = [{"episode": "data/episodes/run1", "frame_idx": 1}]

    pool = build_pool(episodes, labels)

    assert pool == [(Path("data/episodes/run1"), 0), (Path("data/episodes/run1"), 2)]


def test_sample_pool_respects_seed_and_size():
    pool = [(Path("data/episodes/run1"), i) for i in range(10)]

    a = sample_pool(pool, n=4, seed=42)
    b = sample_pool(pool, n=4, seed=42)

    assert a == b
    assert len(a) == 4
    assert len(set(a)) == 4  # no duplicates


def test_sample_pool_n_larger_than_pool_returns_whole_pool():
    pool = [(Path("data/episodes/run1"), i) for i in range(3)]

    sampled = sample_pool(pool, n=100, seed=0)

    assert len(sampled) == 3
    assert set(sampled) == set(pool)


def test_sample_pool_n_zero_or_negative_returns_empty():
    pool = [(Path("data/episodes/run1"), i) for i in range(10)]

    assert sample_pool(pool, n=0, seed=0) == []
    assert sample_pool(pool, n=-5, seed=0) == []


def test_sample_pool_stratified_spreads_picks_across_the_whole_pool():
    # 1000 frames, 10 picks - stratified must land one in each contiguous
    # 100-wide chunk, never letting several picks clump into one narrow
    # region the way plain random draws sometimes do by chance
    pool = [(Path("data/episodes/run1"), i) for i in range(1000)]

    sampled = sample_pool(pool, n=10, seed=7, stratified=True)
    frame_idxs = sorted(f for _, f in sampled)

    assert len(frame_idxs) == 10
    for i, idx in enumerate(frame_idxs):
        assert 100 * i <= idx < 100 * (i + 1)


def test_sample_pool_stratified_is_default():
    pool = [(Path("data/episodes/run1"), i) for i in range(1000)]

    assert sample_pool(pool, n=10, seed=7) == sample_pool(pool, n=10, seed=7, stratified=True)


def test_sample_pool_non_stratified_still_available():
    pool = [(Path("data/episodes/run1"), i) for i in range(10)]

    a = sample_pool(pool, n=4, seed=42, stratified=False)
    b = sample_pool(pool, n=4, seed=42, stratified=False)

    assert a == b
    assert len(a) == 4
    assert len(set(a)) == 4
