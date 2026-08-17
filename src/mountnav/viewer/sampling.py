"""Random-sampling pool construction for the "random batch" labeling mode.

Builds (episode_path, frame_idx) pairs directly from each episode's
manifest.json `n_frames` (via `mountnav.viewer.episodes.EpisodeInfo`) -
deliberately does not load frame images or tick data up front the way
scripts/label_frames.py's original `_load_pool` did (memmapping frames.bin
and parsing every line of ticks.jsonl for every candidate episode doesn't
scale as the number of recorded episodes grows). The chosen frames' actual
images are only loaded lazily when about to be displayed.
"""
from __future__ import annotations

import random
from pathlib import Path

from mountnav.viewer.episodes import EpisodeInfo


def build_pool(episodes: list[EpisodeInfo], labels: list[dict]) -> list[tuple[Path, int]]:
    """Every (episode.path, frame_idx) pair across `episodes` that doesn't
    already have a label in `labels` - matched the same way every consumer
    does, by exact (str(episode_path), frame_idx)."""
    already_labeled = {(lbl["episode"], lbl["frame_idx"]) for lbl in labels}
    pool: list[tuple[Path, int]] = []
    for ep in episodes:
        ep_str = str(ep.path)
        for frame_idx in range(ep.n_frames):
            if (ep_str, frame_idx) not in already_labeled:
                pool.append((ep.path, frame_idx))
    return pool


def sample_pool(pool: list[tuple[Path, int]], n: int, seed: int | None = None
                 ) -> list[tuple[Path, int]]:
    rng = random.Random(seed)
    shuffled = list(pool)
    rng.shuffle(shuffled)
    return shuffled[:n]
