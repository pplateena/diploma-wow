"""Torch dataset over ChunkSamples — lazy per-episode frame memmaps.

Frames are read straight from each episode's `frames.bin` memmap (opened
lazily per episode, so DataLoader worker processes each hold their own
handles after fork), resized with OpenCV, and normalized with ImageNet
statistics (the backbone is ImageNet-initialized — `policy.model`).
Frames on disk are already RGB (project convention: BGR exists only inside
OpenCV call boundaries, and `cv2.resize` is colorspace-agnostic).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset

from mountnav.policy.chunks import ChunkSample
from mountnav.policy.frame_cache import load_frame_cache
from mountnav.recorder.writer import read_episode

# Standard ImageNet normalization, matching the pretrained backbone.
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

# ~1.78 aspect, matching the recorded frames' shape; small enough that a
# ResNet18 forward is a rounding error on this machine's GPU.
DEFAULT_INPUT_HW = (144, 256)


def preprocess_frame(image: np.ndarray, input_hw: tuple[int, int]) -> torch.Tensor:
    """HxWx3 RGB uint8 -> normalized float32 CHW tensor at input_hw."""
    h, w = input_hw
    resized = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)
    x = (resized.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
    return torch.from_numpy(x.transpose(2, 0, 1))


class ChunkDataset(Dataset):
    """Frames + action chunks.

    `use_frame_cache` (default on) reads the pre-resized cache built by
    `scripts/build_frame_cache.py` when one exists for an episode, and falls
    back to the full-resolution `frames.bin` when it does not. The cache is
    the difference between reading 6.2 MB and 110 KB per sample: measured
    2026-08-24, the uncached path ran a hybrid epoch at **4% GPU utilization**
    because it was streaming ~180 GB of full-resolution frames off disk per
    epoch to use 2% of each one. `load_frame_cache` returns None for a cache
    whose frame count no longer matches the episode manifest, so a trimmed
    episode falls back to the (correct) slow path rather than silently
    training on frames that have shifted."""

    def __init__(self, samples: list[ChunkSample],
                 input_hw: tuple[int, int] = DEFAULT_INPUT_HW,
                 use_frame_cache: bool = True) -> None:
        self.samples = samples
        self.input_hw = input_hw
        self.use_frame_cache = use_frame_cache
        self._frames: dict[str, np.ndarray] = {}
        self._cached: dict[str, bool] = {}

    def _episode_frames(self, episode_dir: str) -> np.ndarray:
        if episode_dir not in self._frames:
            arr = None
            if self.use_frame_cache:
                arr = load_frame_cache(Path(episode_dir), self.input_hw)
            self._cached[episode_dir] = arr is not None
            if arr is None:
                _, arr, _ = read_episode(Path(episode_dir))
            self._frames[episode_dir] = arr
        return self._frames[episode_dir]

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, i: int) -> tuple[torch.Tensor, torch.Tensor]:
        s = self.samples[i]
        frames = self._episode_frames(s.episode_dir)
        img = np.asarray(frames[s.frame_idx])
        if self._cached[s.episode_dir]:
            # already at input_hw - only the normalization is left, and it is
            # on a 110 KB array rather than a 6 MB one
            x = (img.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
            image = torch.from_numpy(x.transpose(2, 0, 1))
        else:
            image = preprocess_frame(img, self.input_hw)
        return image, torch.from_numpy(s.target)


class HybridChunkDataset(ChunkDataset):
    """Frame + per-sample feature vector (variant C). `features` rows must
    be aligned 1:1 with `samples` (assembled by
    mountnav.policy.training.assemble_features)."""

    def __init__(self, samples, features: np.ndarray,
                 input_hw: tuple[int, int] = DEFAULT_INPUT_HW) -> None:
        super().__init__(samples, input_hw)
        if len(features) != len(samples):
            raise ValueError(f"{len(features)} feature rows vs {len(samples)} samples")
        self.features = features.astype(np.float32)

    def __getitem__(self, i: int) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        image, target = super().__getitem__(i)
        return image, torch.from_numpy(self.features[i]), target
