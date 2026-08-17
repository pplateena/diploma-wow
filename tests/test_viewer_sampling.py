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
