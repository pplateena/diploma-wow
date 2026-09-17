"""The episode scrubber, redesigned (2026-08-24) to show more than a bare
position: a `ttk.Scale` has no way to paint anything into its trough, so it
could only ever say "where am I", never "what's here". This widget keeps
the same job - click or drag anywhere to jump straight to that frame, size
and position unchanged from the old slider's spot in the bottom bar - and
adds three more: a background strip colored by label status (green = has a
box, dim = labelled-but-no-box/skipped, dark = never labelled), a takeover
marker strip (`mountnav.viewer.takeover`) for live-control recordings, and -
on a PRUNED episode only - a strip saying which ticks still have a frame.

That third strip is why the bar stays in TICK space rather than compressing
to the stored frames: on a pruned episode the gaps are the point (how much
unaided flying sits between takeovers), and compressing them would also put
the bar on a different axis from `policy.jsonl` and from the label strip.

Rendered as one PIL image scaled to the canvas width rather than one Tk
canvas item per frame - `FrameCanvas` already uses PIL for exactly this
reason (canvas.py), and a multi-thousand-frame episode would otherwise mean
thousands of individual rectangle items. The playhead is a separate, cheap-
to-move canvas item on top, so scrubbing during playback never touches the
(more expensive) background rebuild.
"""
from __future__ import annotations

import tkinter as tk
from bisect import bisect_right
from typing import Callable

from PIL import Image, ImageTk

_BG = "#101014"
_TRACK = "#1a1a22"          # never labelled
_BOXED = "#39ff6a"          # has at least one box (a real positive label)
_LABELLED_EMPTY = "#5a5a68"  # labelled with no box - negative or skipped
_TAKEOVER = "#b366ff"        # human takeover (mountnav.viewer.takeover)
_PLAYHEAD = "#e0e0f0"
_RING_MARK = "#ffd24a"       # a marked ring pass (mountnav.viewer.course_routes)
_STORED = "#3f8fd0"          # this tick still has a frame (pruned episodes)

_LABEL_ROW_FRAC = 0.72       # top ~72% of the bar height is the label strip
_TAKEOVER_ROW_FRAC = 1.0 - _LABEL_ROW_FRAC  # rest is the takeover strip

#: With a stored strip (pruned episodes only) the three bands share the
#: height. A dense episode keeps the original two-band layout exactly, so
#: nothing about the bar changes for an episode that has every frame (41 of
#: the 103 on disk; 55 are pruned and 7 are retired with no frames at all).
_LABEL_ROW_FRAC_SPARSE = 0.58
_TAKEOVER_ROW_FRAC_SPARSE = 0.24


class TimelineBar:
    def __init__(self, parent, n: int, on_seek: Callable[[int], None],
                 height: int = 26) -> None:
        self.n = max(1, n)
        self._on_seek = on_seek
        self._height = height
        self._boxed: frozenset[int] = frozenset()
        self._labelled_empty: frozenset[int] = frozenset()
        self._takeover: frozenset[int] = frozenset()
        self._ring_marks: tuple[int, ...] = ()
        #: Merged, inclusive (lo, hi) tick ranges that have a stored frame.
        #: Ranges, not a set of ticks: `_redraw_track` is already an
        #: O(width x frames) Python loop and a pruned episode has ~1500
        #: stored ticks in ~16 runs - a bisect over 16 pairs per column is
        #: cheap where a membership test per frame is not.
        self._stored: tuple[tuple[int, int], ...] = ()
        self._idx = 0
        self._photo = None      # kept alive - PhotoImage has no other referent

        self.canvas = tk.Canvas(parent, height=height, bg=_BG, highlightthickness=0)
        self.canvas.bind("<Configure>", lambda _e: self._redraw_track())
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<B1-Motion>", self._on_click)

        self._playhead_id = self.canvas.create_line(0, 0, 0, height, fill=_PLAYHEAD, width=2)

    def pack(self, **kw) -> None:
        self.canvas.pack(**kw)

    # -- data -----------------------------------------------------------------

    def set_episode(self, n: int) -> None:
        """A new/reloaded episode (also fires after a trim) - resets the
        frame count everything else below is fractioned against."""
        self.n = max(1, n)
        self._idx = min(self._idx, self.n - 1)
        self._redraw_track()

    def set_labels(self, boxed: frozenset[int], labelled_empty: frozenset[int]) -> None:
        """`boxed` = frames with at least one box; `labelled_empty` = frames
        with a label record but no box (an explicit negative, or a skip -
        the timeline doesn't distinguish those two, just "was looked at")."""
        self._boxed = boxed
        self._labelled_empty = labelled_empty
        self._redraw_track()

    def set_takeover(self, takeover: frozenset[int]) -> None:
        self._takeover = takeover
        self._redraw_track()

    def set_stored(self, ranges) -> None:
        """Which ticks have a frame, as merged inclusive `(lo, hi)` ranges.

        Empty (the default) means "every tick has one" - a dense episode -
        and the strip is not drawn at all."""
        self._stored = tuple((int(lo), int(hi)) for lo, hi in ranges)
        self._redraw_track()

    def _any_stored(self, lo: int, hi: int) -> bool:
        """Does [lo, hi) intersect any stored range? Binary search, not a
        scan: called once per output pixel column."""
        i = bisect_right(self._stored, (hi - 1, self.n)) - 1
        return i >= 0 and self._stored[i][1] >= lo

    def set_ring_marks(self, frame_idxs) -> None:
        """Frames marked as a ring pass (`mountnav.viewer.course_routes`).

        Drawn as full-height canvas lines **on top of** the PIL strip rather
        than as a third horizontal band: a mark is a single frame, and one
        pixel of a 26 px-tall band is not findable, while a full-height rule
        is. Canvas items, not pixels, for the same reason the playhead is -
        `_redraw_track` is already an O(width x frames) Python loop and a
        handful of marks must not be paid for inside it."""
        self._ring_marks = tuple(sorted(int(i) for i in frame_idxs))
        self._redraw_ring_marks()

    def _redraw_ring_marks(self) -> None:
        self.canvas.delete("ringmark")
        w = self.canvas.winfo_width()
        if w <= 1:
            return
        for i in self._ring_marks:
            x = max(0, min(self.n - 1, i)) / max(1, self.n - 1) * w
            self.canvas.create_line(x, 0, x, self._height, fill=_RING_MARK, width=1,
                                    tags="ringmark")
        self.canvas.tag_raise("ringmark")
        self.canvas.tag_raise(self._playhead_id)

    def set_position(self, idx: int) -> None:
        """Cheap: moves the playhead line only, never rebuilds the strip -
        called on every `_render()`, including every frame during
        playback."""
        self._idx = max(0, min(self.n - 1, idx))
        w = self.canvas.winfo_width()
        if w <= 1:
            return
        x = self._idx / max(1, self.n - 1) * w
        self.canvas.coords(self._playhead_id, x, 0, x, self._height)

    # -- rendering --------------------------------------------------------------

    def _redraw_track(self) -> None:
        w = self.canvas.winfo_width()
        h = self._height
        if w <= 1 or h <= 1:
            return

        if self._stored:
            label_h = max(1, round(h * _LABEL_ROW_FRAC_SPARSE))
            takeover_h = max(1, round(h * _TAKEOVER_ROW_FRAC_SPARSE))
            stored_h = h - label_h - takeover_h
        else:
            label_h = max(1, round(h * _LABEL_ROW_FRAC))
            takeover_h = h - label_h
            stored_h = 0

        img = Image.new("RGB", (w, h), _TRACK)
        px = img.load()

        # one pixel-column per output pixel, aggregated over the frame
        # range that column covers - `boxed` wins ties (2026-08-24: a bin
        # with any real positive label should never read as empty), then
        # `labelled_empty`, else the bare track color already filled above
        for x in range(w):
            lo = int(x / w * self.n)
            hi = max(lo + 1, int((x + 1) / w * self.n))
            has_box = any(i in self._boxed for i in range(lo, min(hi, self.n)))
            has_empty = not has_box and any(
                i in self._labelled_empty for i in range(lo, min(hi, self.n)))
            has_takeover = any(i in self._takeover for i in range(lo, min(hi, self.n)))

            color = _BOXED if has_box else _LABELLED_EMPTY if has_empty else None
            if color is not None:
                rgb = tuple(int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                for y in range(label_h):
                    px[x, y] = rgb
            if has_takeover and takeover_h > 0:
                rgb = tuple(int(_TAKEOVER.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                for y in range(label_h, label_h + takeover_h):
                    px[x, y] = rgb
            if stored_h > 0 and self._any_stored(lo, min(hi, self.n)):
                rgb = tuple(int(_STORED.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                for y in range(label_h + takeover_h, h):
                    px[x, y] = rgb

        self._photo = ImageTk.PhotoImage(img)
        self.canvas.delete("track")
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo, tags="track")
        self.canvas.tag_lower("track")
        self._redraw_ring_marks()      # mark x depends on the new width too
        self.set_position(self._idx)   # playhead x depends on the new width

    # -- interaction --------------------------------------------------------------

    def _on_click(self, event) -> None:
        w = self.canvas.winfo_width()
        if w <= 1:
            return
        frac = max(0.0, min(1.0, event.x / w))
        idx = round(frac * (self.n - 1))
        self._on_seek(idx)
