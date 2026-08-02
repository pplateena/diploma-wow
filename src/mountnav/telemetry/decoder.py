"""Pixel-strip telemetry decoder (PROJECT.md §3.2).

Strip layout, left to right, BLOCK_PX-square blocks:

    [MAGIC] [CAL x16] [PAYLOAD x12] [CHECKSUM]

The decoder locates MAGIC, builds a per-channel nearest-neighbor LUT from the
calibration ramp (absorbing gamma/color grading), unpacks 4-bit-per-channel
payload nibbles, and verifies the checksum. Any failure degrades to None —
never an exception (PROJECT.md §8).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from mountnav import fields as F
from mountnav.schemas import Telemetry

log = logging.getLogger(__name__)

_B = F.BLOCK_PX
# uncalibrated magenta gate used only to find MAGIC (calibration comes after)
_MAGENTA_LO_R, _MAGENTA_HI_G, _MAGENTA_LO_B = 128, 96, 128


@dataclass(frozen=True)
class DecodedStrip:
    seq: int
    telem: Telemetry


def locate_strip(image: np.ndarray) -> tuple[int, int] | None:
    """Return (x0, y0) of the strip's top-left corner, or None.

    Fast path: strip at (0, 0). Fallback: scan the top rows for a horizontal
    run of magenta-ish pixels (the MAGIC block).
    """
    h, w = image.shape[:2]
    if h < _B or w < F.STRIP_WIDTH_PX:
        return None

    if _looks_magenta(image[_B // 2, _B // 2]):
        return (0, 0)

    search = image[: 4 * _B].astype(np.int16)
    mask = (
        (search[:, :, 0] > _MAGENTA_LO_R)
        & (search[:, :, 1] < _MAGENTA_HI_G)
        & (search[:, :, 2] > _MAGENTA_LO_B)
    )
    for y in range(mask.shape[0]):
        row = mask[y]
        if not row.any():
            continue
        # first run of >= BLOCK_PX - 2 consecutive magenta pixels
        idx = np.flatnonzero(row)
        runs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
        for run in runs:
            if len(run) >= _B - 2:
                return (int(run[0]), y)
    return None


def _looks_magenta(px: np.ndarray) -> bool:
    r, g, b = (int(v) for v in px[:3])
    return r > _MAGENTA_LO_R and g < _MAGENTA_HI_G and b > _MAGENTA_LO_B


def _sample_blocks(image: np.ndarray, x0: int, y0: int) -> np.ndarray | None:
    """Mean color of the central patch of every block; (TOTAL_BLOCKS, 3) float."""
    if y0 + _B > image.shape[0] or x0 + F.STRIP_WIDTH_PX > image.shape[1]:
        return None
    row = image[y0 + 2 : y0 + _B - 2, x0 : x0 + F.STRIP_WIDTH_PX].astype(np.float32)
    blocks = row.reshape(row.shape[0], F.TOTAL_BLOCKS, _B, 3)
    return blocks[:, :, 2 : _B - 2].mean(axis=(0, 2))


def build_lut(cal: np.ndarray) -> np.ndarray:
    """(CAL_BLOCKS, 3) observed ramp -> (3, 256) byte-to-nibble lookup."""
    lut = np.empty((3, 256), dtype=np.uint8)
    values = np.arange(256, dtype=np.float32)
    for c in range(3):
        lut[c] = np.abs(values[:, None] - cal[:, c][None, :]).argmin(axis=1)
    return lut


def cal_collisions(cal: np.ndarray, min_separation: float = 4.0) -> list[str]:
    """Ramp levels closer than min_separation per channel (calibrate.py uses this)."""
    problems = []
    for c, name in enumerate("RGB"):
        levels = np.sort(cal[:, c])
        gaps = np.diff(levels)
        for i in np.flatnonzero(gaps < min_separation):
            problems.append(
                f"{name}: levels {i} and {i + 1} only {gaps[i]:.1f} apart "
                f"({levels[i]:.1f} vs {levels[i + 1]:.1f})"
            )
    return problems


def _unpack(nibbles: list[int]) -> tuple[int, Telemetry]:
    pos = 0

    def take(bits: int) -> int:
        nonlocal pos
        v = 0
        for _ in range(bits // 4):
            v = (v << 4) | nibbles[pos]
            pos += 1
        return v

    values: dict[str, float | int | bool] = {}
    for f in F.FIELDS:
        raw = take(f.bits)
        if f.kind == "flags":
            for i, flag in enumerate(f.flags):
                if not flag.startswith("spare"):
                    values[flag] = bool(raw & (1 << i))
        elif f.kind == "charges":
            values[f.name] = (raw >> 4) + (raw & 0xF) / 16.0
        else:
            values[f.name] = raw * f.scale + f.offset

    seq = int(values.pop("seq"))
    values["ring_index"] = int(values["ring_index"])
    return seq, Telemetry(**values)  # type: ignore[arg-type]


def decode_strip(image: np.ndarray) -> DecodedStrip | None:
    """Decode the telemetry strip from an RGB uint8 frame. None on any failure."""
    origin = locate_strip(image)
    if origin is None:
        log.debug("strip: MAGIC not found")
        return None

    samples = _sample_blocks(image, *origin)
    if samples is None:
        log.debug("strip: image too small for full strip at %s", origin)
        return None

    cal = samples[1 : 1 + F.CAL_BLOCKS]
    lut = build_lut(cal)

    def to_nibbles(block_colors: np.ndarray) -> list[int]:
        bytes_ = np.clip(block_colors.round(), 0, 255).astype(np.uint8)
        return [int(lut[c, bytes_[i, c]]) for i in range(len(bytes_)) for c in range(3)]

    if tuple(to_nibbles(samples[0:1])) != F.MAGIC:
        log.debug("strip: MAGIC failed calibrated re-check")
        return None

    payload_start = 1 + F.CAL_BLOCKS
    payload = to_nibbles(samples[payload_start : payload_start + F.PAYLOAD_BLOCKS])
    ck = to_nibbles(samples[-1:])
    checksum = (ck[0] << 8) | (ck[1] << 4) | ck[2]
    if sum(payload) % 4096 != checksum:
        log.debug("strip: checksum mismatch")
        return None

    seq, telem = _unpack(payload[: F.PAYLOAD_NIBBLES])
    return DecodedStrip(seq=seq, telem=telem)
