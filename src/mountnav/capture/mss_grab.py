"""mss (X11/XWayland) capture backend.

Design notes vs. the legacy reference implementation:
- one persistent mss instance, not a fresh context per grab (context setup is
  milliseconds — it dominated the old per-call cost);
- capture only: no input injection, no sleeps, no per-mode hardcoded regions;
- mss is not thread-safe: construct the grabber inside the thread that uses it
  (the capture thread owns it, PROJECT.md §5.1).
"""
from __future__ import annotations

from time import perf_counter

import numpy as np


class MssGrabber:
    def __init__(self, region: tuple[int, int, int, int] | None = None,
                 monitor: int = 1) -> None:
        import mss

        self._sct = mss.mss()
        if region is not None:
            left, top, width, height = region
            self._region = {"left": left, "top": top, "width": width, "height": height}
        else:
            self._region = self._sct.monitors[monitor]

    @property
    def region(self) -> dict:
        return dict(self._region)

    def grab(self) -> tuple[np.ndarray, float]:
        t = perf_counter()
        shot = self._sct.grab(self._region)
        # mss delivers BGRA; canonical frame format is RGB uint8 (PROJECT.md §8)
        rgb = np.ascontiguousarray(np.asarray(shot)[:, :, 2::-1])
        return rgb, t

    def close(self) -> None:
        self._sct.close()
