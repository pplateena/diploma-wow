"""Round-trip tests: render a synthetic strip exactly the way the addon paints
it, decode it, and compare. Also verifies the calibration LUT absorbs gamma and
that corruption is rejected via checksum — all without the game.
"""
from __future__ import annotations

import numpy as np
import pytest

from mountnav import fields as F
from mountnav.telemetry.decoder import decode_strip, locate_strip

B = F.BLOCK_PX

SAMPLE = {
    "seq": 12345,
    "x": -6435.90,
    "y": 7504.60,
    "facing": 273.4,
    "glide_speed": 64.85,
    "ground_speed": 7.0,
    "charges": 5,
    "charge_frac16": 9,          # 9/16
    "is_gliding": True,
    "can_glide": True,
    "is_flying": True,
    "is_falling": False,
    "in_race": True,
    "race_starting": False,
    "race_time": 93.27,
    "ring_index": 7,
    "game_time": 48213.117,
}


def encode_nibbles(vals: dict) -> list[int]:
    """Reference encoder — mirrors strip.lua EncodePayload."""
    nibs: list[int] = []

    def push(v: int, bits: int) -> None:
        for shift in range(bits - 4, -4, -4):
            nibs.append((v >> shift) & 0xF)

    for f in F.FIELDS:
        if f.kind == "flags":
            raw = sum(1 << i for i, name in enumerate(f.flags) if vals.get(name))
        elif f.kind == "charges":
            raw = (vals["charges"] << 4) | vals["charge_frac16"]
        else:
            raw = round((vals[f.name] - f.offset) / f.scale)
            raw = max(0, min(2**f.bits - 1, raw))
        push(raw, f.bits)
    while len(nibs) % 3:
        nibs.append(0)
    return nibs


def render_strip(nibs: list[int], origin: tuple[int, int] = (0, 0),
                 size: tuple[int, int] = (48, 400), seed: int = 0) -> np.ndarray:
    """Paint the strip onto a noisy background, as the client would render it."""
    rng = np.random.default_rng(seed)
    img = rng.integers(20, 120, size=(*size, 3), dtype=np.uint8)
    x0, y0 = origin

    def paint(i: int, n1: int, n2: int, n3: int) -> None:
        color = np.array([n1, n2, n3], dtype=np.uint8) * 17
        img[y0 : y0 + B, x0 + i * B : x0 + (i + 1) * B] = color

    paint(0, *F.MAGIC)
    for j in range(F.CAL_BLOCKS):
        paint(1 + j, j, j, j)
    for b in range(F.PAYLOAD_BLOCKS):
        paint(1 + F.CAL_BLOCKS + b, *nibs[b * 3 : b * 3 + 3])
    checksum = sum(nibs) % 4096
    paint(F.TOTAL_BLOCKS - 1, checksum >> 8, (checksum >> 4) & 0xF, checksum & 0xF)
    return img


def apply_gamma(img: np.ndarray, gamma: float) -> np.ndarray:
    return (255 * (img / 255.0) ** gamma).round().astype(np.uint8)


def assert_matches_sample(result) -> None:
    assert result is not None
    t = result.telem
    assert result.seq == SAMPLE["seq"]
    assert t.x == pytest.approx(SAMPLE["x"], abs=0.005)
    assert t.y == pytest.approx(SAMPLE["y"], abs=0.005)
    assert t.facing == pytest.approx(SAMPLE["facing"], abs=0.003)
    assert t.glide_speed == pytest.approx(SAMPLE["glide_speed"], abs=0.025)
    assert t.ground_speed == pytest.approx(SAMPLE["ground_speed"], abs=0.025)
    assert t.charges == pytest.approx(5 + 9 / 16)
    assert t.is_gliding and t.can_glide and t.is_flying and t.in_race
    assert not t.is_falling
    assert not t.race_starting
    assert t.race_time == pytest.approx(SAMPLE["race_time"], abs=0.005)
    assert t.ring_index == SAMPLE["ring_index"]
    assert t.game_time == pytest.approx(SAMPLE["game_time"], abs=0.0005)


def test_round_trip_at_origin():
    img = render_strip(encode_nibbles(SAMPLE))
    assert_matches_sample(decode_strip(img))


def test_round_trip_offset_origin():
    img = render_strip(encode_nibbles(SAMPLE), origin=(24, 3))
    assert locate_strip(img) == (24, 3)
    assert_matches_sample(decode_strip(img))


def test_race_starting_flag_round_trips():
    """The countdown-phase bit (PROJECT.md §7 V9) is independent of in_race."""
    vals = dict(SAMPLE, in_race=False, race_starting=True)
    img = render_strip(encode_nibbles(vals))
    result = decode_strip(img)
    assert result is not None
    assert result.telem.race_starting
    assert not result.telem.in_race


@pytest.mark.parametrize("gamma", [0.8, 1.25])
def test_gamma_absorbed_by_calibration(gamma):
    img = apply_gamma(render_strip(encode_nibbles(SAMPLE)), gamma)
    assert_matches_sample(decode_strip(img))


def test_corrupted_payload_rejected_by_checksum():
    img = render_strip(encode_nibbles(SAMPLE))
    # overwrite one payload block with a wrong color (± two levels)
    bx = (1 + F.CAL_BLOCKS + 5) * B
    img[0:B, bx : bx + B] = np.clip(img[0:B, bx : bx + B].astype(int) + 34, 0, 255)
    assert decode_strip(img) is None


def test_no_strip_returns_none():
    rng = np.random.default_rng(1)
    img = rng.integers(0, 255, size=(48, 400, 3), dtype=np.uint8)
    assert decode_strip(img) is None
