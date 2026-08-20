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


def sample_pool(pool: list[tuple[Path, int]], n: int, seed: int | None = None,
                 stratified: bool = True) -> list[tuple[Path, int]]:
    """`stratified=True` (default, 2026-08-18): divides `pool` into `n`
    roughly equal contiguous chunks and picks one random element per chunk,
    instead of pure independent-uniform sampling. `pool` is already ordered
    episode-by-episode with frame_idx ascending within each (see
    `build_pool`), so this guarantees even coverage - plain random draws
    can and do clump by chance (the birthday-paradox effect), which at
    ~50fps capture means wasting labeling effort on several near-duplicate
    frames from the same fraction of a second instead of covering more of
    the episode. `stratified=False` keeps the old plain-random behavior."""
    if n <= 0 or not pool:
        return []
    if n >= len(pool):
        return list(pool)
    rng = random.Random(seed)
    if not stratified:
        shuffled = list(pool)
        rng.shuffle(shuffled)
        return shuffled[:n]

    chunk_size = len(pool) / n
    picks = []
    for i in range(n):
        lo = int(i * chunk_size)
        hi = max(lo + 1, min(len(pool), int((i + 1) * chunk_size)))
        picks.append(pool[rng.randrange(lo, hi)])
    return picks
