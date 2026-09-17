"""Chunk extraction: recorded human episodes -> (frame, future-action-chunk) pairs.

Why chunks and not per-tick actions (docs/devlog.md 2026-08-22): the human's
per-tick mouse deltas are slices of one ongoing motor program set by an
earlier frame, not independent per-frame decisions — regressing "frame at
tick t -> delta at tick t" gives phase-dependent, inconsistent targets. The
supervision target for the frame at tick t is therefore the *sequence* of
deltas recorded at ticks t+1 .. t+horizon: `Action.dyaw`/`dpitch` at tick k
are the raw counts drained since tick k-1 (`input_capture.py`), so the
actions *caused by* seeing frame t start landing at tick t+1.

Units: raw evdev counts are converted to degrees via the measured,
rate-independent V7 constant (`DEG_PER_COUNT`, 0.1253 deg/count) — per-tick
degree deltas, not deg/s (tick dt varies; the chunk is "what the human did
over the next H ticks", which is also exactly what a chunk-executing
actuator would replay).

Gating (all default-on, each individually disableable for tests/sweeps):
- `require_rmb`: every tick in the chunk must have RMB held — without RMB,
  WoW pans the camera instead of turning the character, so the deltas are
  not control input (same ambiguity `Action.mouse_right` was added for).
- `require_in_race`: the observation tick must be inside an active race —
  pre-race idling/positioning is not demonstration data. A tick whose
  telemetry failed to decode (`telem is None`) is treated as not-in-race.
- `require_source`: only ticks whose `Action.source` matches (default
  "human") supervise — guards against ever feeding a live agent episode's
  own commands back in as demonstrations.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from mountnav.actuation.uinput_actuator import DEG_PER_COUNT
from mountnav.recorder.writer import has_frame
from mountnav.schemas import Tick


@dataclass(frozen=True)
class ChunkSample:
    episode_dir: str
    frame_idx: int           # index into the episode's frames.bin
    target: np.ndarray       # (horizon, 2) float32 — (dyaw, dpitch) degrees per tick
    prev_action: np.ndarray  # (2,) float32 — degrees at the observation tick itself
                             # (input drained during the interval ending at t);
                             # baseline material, deliberately NOT a model input
                             # (the inertia trap — see docs/devlog.md 2026-08-22)


def extract_chunks(episode_dir: str | Path, ticks: list[Tick], horizon: int,
                   stride: int = 1, require_rmb: bool = True,
                   require_in_race: bool = True,
                   require_source: str | None = "human",
                   target_shift: int = 1,
                   max_gap_s: float = 0.5,
                   frames=None) -> list[ChunkSample]:
    """One sample per eligible observation tick t (stepped by `stride`):
    target = actions at ticks t+target_shift .. t+target_shift+horizon-1,
    in degrees. `target_shift=1` (default) is the causal minimum — the
    action recorded AT tick t predates frame t (input_capture drains the
    preceding interval). Larger shifts probe how far after the frame the
    human's response actually lands (reaction latency embedded in the
    demonstrations) — the timing-program sweep axis, docs/devlog.md
    2026-08-23.

    `frames` (the episode's frames as `read_episode` returns them) makes the
    OBSERVATION tick require a stored frame. A pruned DAgger episode keeps
    frames only around takeover spans; a sample observing a tick whose frame
    was dropped has no image to train on, and without this it would surface
    as a `FrameNotStored` mid-epoch rather than as a smaller sample count.
    Only the observation tick needs one - targets are actions, read from
    ticks, which are all still there."""
    if horizon < 1:
        raise ValueError(f"horizon must be >= 1, got {horizon}")
    if target_shift < 1:
        raise ValueError(f"target_shift must be >= 1 (causality), got {target_shift}")
    episode_dir = str(episode_dir)
    samples: list[ChunkSample] = []

    for t in range(0, len(ticks) - horizon - (target_shift - 1), stride):
        if frames is not None and not has_frame(frames, t):
            continue
        obs = ticks[t]
        if require_source is not None and obs.action.source != require_source:
            continue
        if require_in_race and (obs.telem is None or not obs.telem.in_race):
            continue

        chunk_ticks = ticks[t + target_shift: t + target_shift + horizon]
        if require_source is not None and any(
                ct.action.source != require_source for ct in chunk_ticks):
            continue
        # Time continuity (2026-08-24). Extraction is positional, so a chunk
        # is assumed to be consecutive in time. That holds for a recording but
        # NOT for a compacted episode, where dropped stretches leave the
        # surviving frames adjacent by index and seconds apart by clock. A
        # chunk spanning such a cut is silently wrong - it would treat a jump
        # across the course as one 8-tick action. Reject it instead.
        span = [obs, *chunk_ticks]
        if any(b.t_tick - a.t_tick > max_gap_s
               for a, b in zip(span, span[1:])):
            continue
        if require_rmb and not all(ct.action.mouse_right for ct in chunk_ticks):
            continue

        target = np.array(
            [(ct.action.dyaw * DEG_PER_COUNT, ct.action.dpitch * DEG_PER_COUNT)
             for ct in chunk_ticks], dtype=np.float32)
        prev_action = np.array(
            (obs.action.dyaw * DEG_PER_COUNT, obs.action.dpitch * DEG_PER_COUNT),
            dtype=np.float32)
        samples.append(ChunkSample(episode_dir=episode_dir, frame_idx=t,
                                   target=target, prev_action=prev_action))
    return samples
