-- MountNavTelemetry field table — SINGLE SOURCE OF TRUTH for the strip layout.
-- src/mountnav/fields.py is GENERATED from this file. Never edit the two by hand
-- independently (PROJECT.md §3.2).
--
-- Encoding:  q = clamp(round((value - offset) / scale), 0, 2^bits - 1)
-- Decoding:  value = q * scale + offset
--
-- Angles are DEGREES (PROJECT.md §8). `facing` is a compass heading: 0 = north,
-- increasing clockwise. The API returns counterclockwise radians; strip.lua converts.
-- No z / pitch fields: both are unobtainable via the sanctioned API (PROJECT.md §3.1).
--
-- kind:
--   nil / "uint"  scaled unsigned integer (scale/offset as above)
--   "charges"     high nibble = integer charge count, low nibble = recharge
--                 fraction in 1/16ths
--   "flags"       booleans packed LSB-first in the order of the `flags` list

-- Strip geometry, shared by strip.lua and the Python decoder.
MountNavLayout = {
    block_px   = 8,
    cal_blocks = 16,
    magic      = { 15, 0, 15 },   -- nibble levels: magenta
}

MountNavFields = {
    { name = "seq",          bits = 16, scale = 1,           offset = 0 },        -- frame counter, wraps at 65536
    { name = "x",            bits = 24, scale = 0.01,        offset = -83886.08 },-- yd, biased to unsigned
    { name = "y",            bits = 24, scale = 0.01,        offset = -83886.08 },
    { name = "facing",       bits = 16, scale = 360 / 65536, offset = 0 },        -- deg, 0 = north, clockwise
    -- Biased to unsigned like x/y: glide speed is NEGATIVE while stalled and
    -- falling. Measured in game: ~-14 pitched straight up, ~-8 near vertical
    -- descent, then it flips to +8 as forward travel resumes. With offset 0
    -- that whole regime clamped to a single 0.0, and it is exactly the state
    -- recovery happens in -- 3.14% of in-race ticks sat at exactly 0.0 with a
    -- near-empty gap at 1..6, the signature of a clamp rather than a
    -- distribution (measured 2026-08-26 over 80,979 ticks).
    { name = "glide_speed",  bits = 12, scale = 0.05,        offset = -20 },      -- -20..184.75
    { name = "ground_speed", bits = 12, scale = 0.05,        offset = 0 },
    { name = "charges",      bits = 8,  kind = "charges" },
    { name = "flags",        bits = 8,  kind = "flags",
      flags = { "is_gliding", "can_glide", "is_flying", "is_falling", "in_race",
                "race_starting", "spare2", "spare3" } },
    { name = "race_time",    bits = 16, scale = 0.01,        offset = 0 },        -- s, 0..655.35
    { name = "ring_index",   bits = 8,  scale = 1,           offset = 0 },
    { name = "game_time",    bits = 32, scale = 0.001,       offset = 0 },        -- GetTime(), ms precision, ~49.7d range
}