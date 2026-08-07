"""Episode reader producing `Frame` objects (PROJECT.md §4, §6 Phase 2).

Wraps `mountnav.recorder.writer.read_episode` to reconstruct the exact
`Frame` shape the live capture/control thread builds (§5.1 step 1: grab ->
locate strip -> decode telemetry -> crop strip out -> build Frame), so a
recorded episode can be fed through the same loop code a live driver will
use (Phase 3), with no separate replay-mode branch. `Tick.t_tick` *is* the
capture timestamp (`record.py` sets it directly from `t_capture` at grab
time), so `Frame.t_capture` below is a faithful reconstruction, not an
approximation. Decode failures (`Tick.seq == -1`, `telem is None`) are
passed through unchanged, matching what live capture itself would produce.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame, Tick


class EpisodeReader:
    def __init__(self, episode_dir: Path) -> None:
        self.manifest, self._frames, self._ticks = read_episode(episode_dir)

    def __len__(self) -> int:
        return len(self._ticks)

    def __getitem__(self, i: int) -> Frame:
        tick = self._ticks[i]
        return Frame(seq=tick.seq, t_capture=tick.t_tick,
                     image=self._frames[i], telem=tick.telem)

    def __iter__(self) -> Iterator[Frame]:
        for i in range(len(self)):
            yield self[i]

    @property
    def image_size(self) -> tuple[int, int]:
        """(width, height) in pixels - for converting normalized uv error
        (e.g. from offline scoring) back to pixels."""
        h, w = self._frames.shape[1:3]
        return w, h

    def human_ticks(self) -> list[Tick]:
        """The original recorded Ticks (with the human's Action), in the
        same order as frames/iteration - offline scoring (§5.3) needs these
        to compare a replayed run's actions against, and `Frame` alone
        never carries an Action (live capture doesn't know the future)."""
        return self._ticks
