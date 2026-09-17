#!/usr/bin/env python3
"""Pre-resized frame cache - the fix for frame/hybrid training being I/O bound.

Measured 2026-08-24 mid-training: a hybrid epoch took 77s at **4% GPU
utilization**, with ~15 btrfs io kworkers busy and `kswapd` at 25%. The cause
is read amplification. `ChunkDataset` memmaps `frames.bin` and resizes each
frame to the model's input on the fly, so every epoch reads

    1920 x 1072 x 3  = 6.2 MB per frame

to produce

    144 x 256 x 3    = 110 KB per frame     (56x smaller)

across ~180 GB of episodes that cannot fit in 30 GB of RAM. So each epoch
streams the full-resolution dataset off disk to throw 98% of it away, and the
GPU idles waiting.

This writes the 110 KB version once. The whole training set then fits in RAM
(~3.6 GB), the page cache stops thrashing, and training becomes GPU-bound -
which is the point, since the GPU is 96% idle today.

The resize here is byte-identical to `dataset.preprocess_frame`'s (same
`cv2.INTER_AREA`, same target), so a cached run and an uncached run see the
same pixels; only the normalization is left for load time.

    .venv/bin/python scripts/build_frame_cache.py run21 run22 ...
    .venv/bin/python scripts/build_frame_cache.py --all-clean

A cache is keyed to the episode's frame COUNT (recorded in the sidecar) and is
rejected if it no longer matches - trimming an episode changes both, and a
stale frame cache would silently train on the wrong frames, which is the same
positional-alignment failure the detection cache already guards against.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np

from mountnav.recorder.writer import bind_frames, read_episode

DEFAULT_CACHE_ROOT = Path("data/frame_cache")


def cache_paths(episode: str, input_hw: tuple[int, int],
                root: Path = DEFAULT_CACHE_ROOT) -> tuple[Path, Path]:
    d = root / f"{input_hw[0]}x{input_hw[1]}"
    return d / f"{episode}.npy", d / f"{episode}.json"


def load_frame_cache(episode_dir: Path, input_hw: tuple[int, int],
                     root: Path = DEFAULT_CACHE_ROOT) -> np.ndarray | None:
    """The cached array for this episode, or None if absent or stale."""
    npy, meta_path = cache_paths(Path(episode_dir).name, input_hw, root)
    if not (npy.exists() and meta_path.exists()):
        return None
    meta = json.loads(meta_path.read_text())
    manifest = json.loads((Path(episode_dir) / "manifest.json").read_text())
    if meta.get("n_frames") != manifest.get("n_frames"):
        return None                      # trimmed since it was built
    # mmap, not a private read: several training runs in parallel then share
    # ONE page-cache copy of the array instead of each holding its own. The
    # cache is small enough (~3.6 GB for the whole clean set) to stay resident,
    # so this reads at RAM speed while making concurrent runs cheap.
    # Rows are stored exactly as `frames.bin` stores them, so a pruned
    # episode's cache is sparse the same way and gets the same tick binding -
    # `cache[t]` is tick t in both cases, never row t.
    return bind_frames(np.load(npy, mmap_mode="r"), Path(episode_dir))


def build(episode_dir: Path, input_hw: tuple[int, int],
          root: Path = DEFAULT_CACHE_ROOT, chunk: int = 256) -> tuple[int, float]:
    name = Path(episode_dir).name
    npy, meta_path = cache_paths(name, input_hw, root)
    npy.parent.mkdir(parents=True, exist_ok=True)
    _manifest, frames, _ticks = read_episode(Path(episode_dir))
    # The cache mirrors frames.bin ROW for row, not tick for tick: for a pruned
    # episode `len(frames)` is the tick count and slicing it is refused, so
    # read the underlying store. `load_frame_cache` re-applies the binding.
    frames = getattr(frames, "store", frames)
    n = len(frames)
    h, w = input_hw
    t0 = time.perf_counter()
    # written straight into a memmap so peak memory is one chunk, not the
    # whole episode - the same lesson viewer/trim.py records
    out = np.lib.format.open_memmap(npy, mode="w+", dtype=np.uint8, shape=(n, h, w, 3))
    for i in range(0, n, chunk):
        block = np.asarray(frames[i:i + chunk])
        for j, img in enumerate(block):
            out[i + j] = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    out.flush()
    del out
    dt = time.perf_counter() - t0
    meta_path.write_text(json.dumps({
        "episode": name, "n_frames": n, "input_hw": list(input_hw),
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_bytes": (Path(episode_dir) / "frames.bin").stat().st_size,
        "cache_bytes": npy.stat().st_size,
    }, indent=2))
    return n, dt
