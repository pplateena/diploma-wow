"""Pure pursuit steering (PROJECT.md D3, §6 Phase 3).

Closed-form, deterministic - learning this would waste data on something
with an exact solution (D3). Objective: bring the target to screen center
(`uv == (0, 0)`), with lead proportional to closing speed (`uv_rate`).
Gains are exposed/tunable (D3's own wording), not baked in.

Not implemented here: a turn-rate cap. D3 notes skyriding has a real max
turn-rate (orientation can't change instantly) that should eventually bound
this controller's output - explicitly flagged as "nothing to do about it
now" until `planning/pursuit.py` was actually built. It's built now, and
still nothing is done about it - revisit once real data shows it matters.

Tracker's LOST state already produces this controller's "rotate toward last
known bearing" behavior (D4) for free: LOST still returns an extrapolated
NavTarget toward the last real detection, so steering toward it is exactly
that rotation. No special-casing needed here.
"""
from __future__ import annotations

from mountnav.schemas import NavTarget


class PurePursuit:
    def __init__(self, k_p: float = 30.0, k_lead: float = 1.0) -> None:
        self.k_p = k_p
        self.k_lead = k_lead

    def steer(self, target: NavTarget | None) -> tuple[float, float]:
        """Returns (dyaw, dpitch) in deg/s. No target -> no command."""
        if target is None:
            return 0.0, 0.0
        u, v = target.uv
        rate_u, rate_v = target.uv_rate
        dyaw = self.k_p * u + self.k_lead * rate_u
        dpitch = self.k_p * v + self.k_lead * rate_v
        return dyaw, dpitch
