"""Refuse to start a recording that the disk cannot hold.

WHY THIS EXISTS
---------------
A dense flight writes ~6.2 MB per frame at ~43 Hz — 260 MB/s, 20–35 GB for one
race — and `EpisodeWriter.write` is called inline in the control loop
(`policy/live_chunked.py`). When `/home` ran nearly full on 2026-09-16 that
write began blocking: `g6_wildStalom_default_eval17` captured at 35.5 Hz
instead of 41–44, with 55 stalls of 236–488 ms, 21.9 s of the flight spent
waiting on the disk. Two further flights were lost outright and deleted.

Nothing warned. The disk had been drained by episodes recorded earlier the same
evening, and the operator only learned of it when the flights came out wrong.

So the check happens BEFORE the session starts, where refusing costs a few
seconds, rather than mid-race where it costs the flight. It is a floor on free
space, not a prediction of this flight's size: a race is 20–35 GB and the pad
leaves room for the one after it.
"""
from __future__ import annotations

import shutil
from pathlib import Path

#: Free bytes required before a recording may start. Two dense flights' worth
#: (~35 GB each at the high end), so finishing this race and reviewing it does
#: not leave the next one starting from nothing.
MIN_FREE_BYTES = 50 * 1024 ** 3

#: What one dense race costs, for the message. Measured over the g6 eval set.
FLIGHT_BYTES = 25 * 1024 ** 3


def free_bytes(path: Path | str) -> int:
    """Free space on the filesystem holding `path`, or its nearest existing
    parent — the episode directory does not exist yet when this is called."""
    p = Path(path).resolve()
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def check_free(path: Path | str, minimum: int = MIN_FREE_BYTES) -> str | None:
    """`None` when there is room, otherwise the refusal to show the operator."""
    free = free_bytes(path)
    if free >= minimum:
        return None
    return (f"only {free / 1024**3:.1f} GiB free at {path} — a flight needs "
            f"~{FLIGHT_BYTES / 1024**3:.0f} GiB and recording below "
            f"{minimum / 1024**3:.0f} GiB stalls the capture loop "
            f"(eval17: 55 stalls, 21.9 s lost). Free space, then start again.")
