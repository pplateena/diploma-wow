"""Strip layout constants and field specs.

GENERATED from addon/MountNavTelemetry/fields.lua by scripts/gen_fields.py.
DO NOT EDIT BY HAND — edit fields.lua and regenerate (PROJECT.md §3.2).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldSpec:
    name: str
    bits: int
    kind: str            # uint | charges | flags
    scale: float
    offset: float
    flags: tuple[str, ...]


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("seq", 16, "uint", 1.0, 0.0, ()),
    FieldSpec("x", 24, "uint", 0.01, -83886.08, ()),
    FieldSpec("y", 24, "uint", 0.01, -83886.08, ()),
    FieldSpec("facing", 16, "uint", 0.0054931640625, 0.0, ()),
    FieldSpec("glide_speed", 12, "uint", 0.05, -20.0, ()),
    FieldSpec("ground_speed", 12, "uint", 0.05, 0.0, ()),
    FieldSpec("charges", 8, "charges", 1.0, 0.0, ()),
    FieldSpec("flags", 8, "flags", 1.0, 0.0, ('is_gliding', 'can_glide', 'is_flying', 'is_falling', 'in_race', 'race_starting', 'spare2', 'spare3')),
    FieldSpec("race_time", 16, "uint", 0.01, 0.0, ()),
    FieldSpec("ring_index", 8, "uint", 1.0, 0.0, ()),
    FieldSpec("game_time", 32, "uint", 0.001, 0.0, ()),
)

BLOCK_PX = 8
CAL_BLOCKS = 16
MAGIC = (15, 0, 15)
PAYLOAD_BITS = 176
PAYLOAD_NIBBLES = 44
PAYLOAD_BLOCKS = 15
TOTAL_BLOCKS = 33
STRIP_WIDTH_PX = 264
STRIP_HEIGHT_PX = 8

#: Content hash of the field table above. A recording stores this in
#: its manifest so a decoded episode always says which layout produced
#: it. There is no hand-maintained version to forget to bump: change a
#: bits/scale/offset and this changes with it.
#:
#: Why it exists (2026-08-26): `glide_speed` was unsigned with offset 0,
#: so the entire negative stall regime (~-14 pitched up, ~-8 near
#: vertical, flipping to +8) clamped to a single 0.0 -- 3.14% of in-race
#: ticks, with a near-empty gap at 1..6 that is the signature of a clamp.
#: Re-biasing to offset -20 fixes new recordings but makes 0.0 mean two
#: different things across the corpus, and nothing recorded which.
FIELDS_SHA = '2ab4bd9c968b'
