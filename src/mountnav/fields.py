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
    FieldSpec("glide_speed", 12, "uint", 0.05, 0.0, ()),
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
