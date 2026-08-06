"""Frozen schema types (PROJECT.md §4).

These are load-bearing: the recorder format, replay harness, and training code
all depend on them. Do not change without accepting that recorded episodes are
invalidated. Angles are degrees; timestamps are time.perf_counter() seconds;
screen coordinates are normalized to [-1, 1] with origin at screen center;
images are RGB uint8 (PROJECT.md §8).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np


@dataclass(frozen=True)
class Telemetry:
    x: float
    y: float
    facing: float          # deg, 0 = north, clockwise
    glide_speed: float
    ground_speed: float
    charges: float         # integer part + recharge fraction
    is_gliding: bool
    can_glide: bool
    is_flying: bool
    is_falling: bool
    in_race: bool
    race_starting: bool    # countdown phase, before in_race goes true (PROJECT.md §7 V9)
    race_time: float
    ring_index: int
    game_time: float       # GetTime(), the client's own clock (PROJECT.md §7 V8)


@dataclass(frozen=True)
class Frame:
    seq: int
    t_capture: float       # time.perf_counter(), monotonic
    image: np.ndarray      # HxWx3 RGB uint8, strip already cropped out
    telem: Telemetry | None    # None if checksum failed


@dataclass(frozen=True)
class Perception:
    seq: int               # the Frame.seq this came from
    t_infer_end: float
    latency_ms: float
    target_uv: tuple[float, float] | None   # normalized screen coords, origin center
    target_scale: float                      # log apparent radius ≈ inverse range
    target_visible_p: float
    traversability: np.ndarray | None        # patch grid logits


@dataclass(frozen=True)
class NavTarget:
    uv: tuple[float, float]
    uv_rate: tuple[float, float]   # screen-space velocity, from tracker
    range_proxy: float
    confidence: float
    age_ms: float                  # how stale the underlying perception is


@dataclass(frozen=True)
class Action:
    dyaw: float                    # deg/s command
    dpitch: float
    ability: Literal["none", "surge", "ascent", "whirl", "brake"]
    source: str                    # "human" | "cv_baseline" | "pursuit_bc"
    state: str                     # VISIBLE | LOST | STALLED | DISMOUNTED | ABORT
    mouse_left: bool                # LMB held at this tick (from raw host input, not the game)
    mouse_right: bool               # RMB held - determines WoW's mouselook mode: RMB turns
                                     # the character, LMB alone only pans the camera
    keys_held: tuple[str, ...]      # every keyboard key currently down (evdev names), not
                                     # just the 4 mapped to `ability` - see input_capture.py


@dataclass(frozen=True)
class Tick:
    seq: int
    t_tick: float
    telem: Telemetry | None
    perception: Perception | None
    target: NavTarget | None
    action: Action
    stage_latency_ms: dict[str, float]