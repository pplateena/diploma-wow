"""State tracker: NavTarget construction, extrapolation, state machine
(PROJECT.md D4, §5.1 step 3, §6 Phase 3).

D4 states: VISIBLE, LOST (rotate toward last known bearing - a pursuit-level
response, not tracker's job), STALLED (no progress for N seconds -> abort),
DISMOUNTED, ABORT. Staleness is a ladder off *time since the last real
detection*: VISIBLE while extrapolation is still young enough to trust,
then LOST, then STALLED, then ABORT if nothing is seen for long enough.
DISMOUNTED comes straight from telemetry and overrides everything else - a
grounded player was never going to have a ring in frame.

Per §5.1's explicit design note, `age_ms` is exposed on every NavTarget
rather than folded into `confidence` - staleness is an input to the policy,
not a hidden failure mode, so `confidence` here is left as the last real
detection's value and not artificially decayed.

Thresholds are Stage-0 placeholders (constructor args, easy to retune once
real perception latency/accuracy numbers exist) - same spirit as pure
pursuit's exposed gains (D3).
"""
from __future__ import annotations

import math

from mountnav.schemas import NavTarget, Perception, Telemetry

VISIBLE = "VISIBLE"
LOST = "LOST"
STALLED = "STALLED"
DISMOUNTED = "DISMOUNTED"
ABORT = "ABORT"


def _range_proxy(target_scale: float) -> float:
    """target_scale is a log apparent radius (~inverse range, PROJECT.md
    §4) - undo the log so range_proxy grows with apparent distance."""
    return math.exp(-target_scale)


class Tracker:
    def __init__(self, visibility_threshold: float = 0.5,
                 lost_after_ms: float = 300.0,
                 stalled_after_ms: float = 2000.0,
                 abort_after_ms: float = 10000.0) -> None:
        self.visibility_threshold = visibility_threshold
        self.lost_after_ms = lost_after_ms
        self.stalled_after_ms = stalled_after_ms
        self.abort_after_ms = abort_after_ms

        self.state = VISIBLE
        self._last_uv: tuple[float, float] | None = None
        self._last_rate: tuple[float, float] = (0.0, 0.0)
        self._last_range_proxy: float = 0.0
        self._last_confidence: float = 0.0
        self._last_detect_t: float | None = None

    def update(self, perception: Perception | None, t_now: float,
               telem: Telemetry | None) -> NavTarget | None:
        if telem is not None and not telem.is_gliding and not telem.is_flying \
                and not telem.is_falling:
            self.state = DISMOUNTED
            return None

        fresh = (perception is not None and perception.target_uv is not None
                  and perception.target_visible_p >= self.visibility_threshold)

        if fresh:
            uv = perception.target_uv
            if self._last_uv is not None and self._last_detect_t is not None:
                dt = t_now - self._last_detect_t
                rate = ((uv[0] - self._last_uv[0]) / dt,
                         (uv[1] - self._last_uv[1]) / dt) if dt > 0 else (0.0, 0.0)
            else:
                rate = (0.0, 0.0)

            self._last_uv = uv
            self._last_rate = rate
            self._last_range_proxy = _range_proxy(perception.target_scale)
            self._last_confidence = perception.target_visible_p
            self._last_detect_t = t_now
            self.state = VISIBLE
            return NavTarget(uv=uv, uv_rate=rate, range_proxy=self._last_range_proxy,
                              confidence=self._last_confidence, age_ms=0.0)

        if self._last_uv is None:
            self.state = LOST
            return None

        age_ms = (t_now - self._last_detect_t) * 1000.0
        extrapolated = (
            max(-1.0, min(1.0, self._last_uv[0] + self._last_rate[0] * (age_ms / 1000.0))),
            max(-1.0, min(1.0, self._last_uv[1] + self._last_rate[1] * (age_ms / 1000.0))),
        )

        if age_ms <= self.lost_after_ms:
            self.state = VISIBLE
        elif age_ms <= self.stalled_after_ms:
            self.state = LOST
        elif age_ms <= self.abort_after_ms:
            self.state = STALLED
        else:
            self.state = ABORT

        return NavTarget(uv=extrapolated, uv_rate=self._last_rate,
                          range_proxy=self._last_range_proxy,
                          confidence=self._last_confidence, age_ms=age_ms)
