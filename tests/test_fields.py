"""`glide_speed` must survive the negative stall regime.

Measured in game (user, 2026-08-26): glide speed is NEGATIVE while stalled and
falling — about -14 pitched straight up, about -8 near vertical descent, then
it flips to +8 as forward travel resumes. With `offset = 0` the field was
unsigned and that whole regime clamped to a single 0.0: 3.14% of in-race ticks
sat at exactly 0.0 with a near-empty gap at 1..6 (3, 2, 3, 1, 2, 2 samples),
which is the signature of a clamp, not a distribution. It is also exactly the
state recovery happens in.
"""
from __future__ import annotations

import hashlib
import math

import pytest

from mountnav.fields import FIELDS, FIELDS_SHA


def _spec(name):
    return next(f for f in FIELDS if f.name == name)


def _quantize(v, f):
    """The addon's `Quantize` from strip.lua, verbatim."""
    q = math.floor((v - f.offset) / f.scale + 0.5)
    maxv = 2 ** f.bits - 1
    return 0 if q < 0 else (maxv if q > maxv else q)


def _decode(q, f):
    """The decoder's inverse: raw * scale + offset."""
    return q * f.scale + f.offset


def test_glide_speed_round_trips_the_negative_stall_regime():
    f = _spec("glide_speed")
    assert f.offset < 0, "unsigned glide_speed clamps the whole stall regime to 0"
    for v in (-14.0, -8.0, -0.05, 0.0, 8.0, 45.0, 65.0, 100.0):
        assert _decode(_quantize(v, f), f) == pytest.approx(v, abs=f.scale)


def test_the_range_covers_the_games_own_limits():
    f = _spec("glide_speed")
    lo, hi = _decode(0, f), _decode(2 ** f.bits - 1, f)
    assert lo <= -20.0, f"floor {lo} leaves no headroom below the measured -14"
    assert hi >= 100.0, f"ceiling {hi} is below the game's 90-100 speed cap"


def test_zero_is_distinguishable_from_slightly_negative():
    """The bug in one line: 0.0 and -0.05 must not encode to the same raw."""
    f = _spec("glide_speed")
    assert _quantize(0.0, f) != _quantize(-0.05, f)


def test_fields_sha_is_derived_from_the_spec_not_hand_maintained():
    """A recording stores this so a decoded episode always says which layout
    produced it; an episode WITHOUT it predates the fix and carries clamped
    speed, where 0.0 means "at most zero" rather than "zero"."""
    assert isinstance(FIELDS_SHA, str) and len(FIELDS_SHA) == 12
    expect = hashlib.sha256("|".join(
        f"{f.name}:{f.bits}:{f.scale}:{f.offset}:{f.kind}" for f in FIELDS
    ).encode()).hexdigest()[:12]
    assert FIELDS_SHA == expect, "fields.py is stale — rerun scripts/gen_fields.py"


def test_x_and_y_use_the_same_bias_trick():
    """Not a new idea: position has been biased-to-unsigned all along, which
    is why the pattern was available for glide_speed."""
    for name in ("x", "y"):
        assert _spec(name).offset < 0
