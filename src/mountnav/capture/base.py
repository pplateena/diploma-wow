"""Capture backend interface.

Backends produce (RGB uint8 frame, perf_counter timestamp) pairs. The rest of
the system must not know which backend is installed — same reasoning as the
actuator interface (PROJECT.md D5). On GNOME Wayland (this machine), `mss`'s
X11 grab returns black frames and there is no Xorg session to fall back to
(GNOME 49 removed it) — use `portal_grab.PortalGrabber` there. `mss_grab.py`
is kept for X11 sessions/other machines. See PROJECT.md §7 V5.
"""
from __future__ import annotations

from typing import Protocol

import numpy as np


class Grabber(Protocol):
    def grab(self) -> tuple[np.ndarray, float]:
        """Return (HxWx3 RGB uint8 frame, time.perf_counter() at grab start)."""
        ...

    def close(self) -> None: ...
