"""Terminal timing for the Tk screens.

The viewer was silent about where its startup time went, and it goes somewhere
surprising: measured 2026-08-24 on this machine (Tk over XWayland), **widget
construction costs ~5-17ms each**, so a 582-widget screen spends ~10s inside
one `update_idletasks` while all the Python - episode discovery, label
loading, filtering - totals ~110ms.

Two things that follow, both measured:

- **`grid` is ~11x slower than `pack` here.** 424 labels: 1.3s packed, 13.8s
  gridded. Prefer `pack` for anything built per-row.
- Reducing widgets *per row* does not help much; the per-row Frame dominates.

`MOUNTNAV_TIMING=0` silences it.
"""
from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager

_ENABLED = os.environ.get("MOUNTNAV_TIMING", "1") not in ("0", "false", "no")
_SLOW_MS = float(os.environ.get("MOUNTNAV_TIMING_SLOW_MS", "50"))


def enabled() -> bool:
    """Whether the instrumentation is on (`MOUNTNAV_TIMING`).

    Callers use this to skip work that exists ONLY to make a cost
    attributable - a forced `update_idletasks()` whose whole purpose is to
    pull Tk's realization into a timed block rather than let it happen
    invisibly on the next event-loop turn. With timing off there is nothing
    to attribute it to, and forcing it buys nothing: the real app lays out
    on its next turn regardless. In the test suite, where no window is ever
    mapped, it never has to happen at all - measured 2026-08-27, that one
    forced pass was ~3.3 s per `PickerScreen` against ~14 ms without it."""
    return _ENABLED


def log(msg: str) -> None:
    if _ENABLED:
        print(f"[ui {time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


@contextmanager
def phase(name: str, detail: str = ""):
    """Logs on ENTRY and on EXIT, always, regardless of duration.

    The point is diagnosing a hang, not profiling: a step that prints its
    arrow and never prints its tick is exactly where the process is stuck.
    `step()` below only prints when something was slow, which is useless if
    the thing never finishes."""
    if not _ENABLED:
        yield
        return
    log(f"-> {name} {detail}")
    t0 = time.perf_counter()
    ok = True
    try:
        yield
    except BaseException:
        ok = False
        log(f"!! {name} RAISED after {(time.perf_counter()-t0)*1000:.0f} ms")
        raise
    finally:
        if ok:
            log(f"   OK {name} {(time.perf_counter()-t0)*1000:8.1f} ms")


@contextmanager
def step(name: str, detail: str = ""):
    """Time a named step and print it if it is slow enough to notice."""
    if not _ENABLED:
        yield
        return
    t0 = time.perf_counter()
    try:
        yield
    finally:
        ms = (time.perf_counter() - t0) * 1000.0
        if ms >= _SLOW_MS:
            mark = "  <-- SLOW" if ms >= 1000 else ""
            log(f"{name:38s} {ms:8.1f} ms {detail}{mark}")


def count_widgets(widget) -> int:
    """Widgets in a subtree - the number that actually predicts render time."""
    try:
        return 1 + sum(count_widgets(c) for c in widget.winfo_children())
    except Exception:
        return 1
