"""Random-batch labeling screen - sequential stepping through a pre-sampled
pool of (episode, frame_idx) pairs, 2-click bbox / 'n' (no ring) / undo,
same interaction as the original scripts/label_frames.py, now built on the
shared `FrameCanvas` instead of its own copy of the scale/offset/click
logic. Each episode's frames are memmapped lazily and cached per screen
instance (`mountnav.recorder.writer.read_episode`), not preloaded for the
whole pool up front - only frames the pool actually visits ever get opened.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Callable

from mountnav.recorder.writer import read_episode
from mountnav.viewer.canvas import FrameCanvas, to_uv
from mountnav.viewer.labels_io import remove_label, upsert_label
from mountnav.viewer.rim_color import sample_rim_hsv

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"


class RandomBatchScreen:
    def __init__(self, parent, samples: list[tuple[Path, int]], labels_path: Path,
                 on_back: Callable[[], None]) -> None:
        self.samples = samples
        self.labels_path = labels_path
        self.idx = 0
        self._episode_cache: dict[Path, tuple] = {}
        self._session_labeled: list[tuple[str, int]] = []  # this screen's own undo history

        self.frame = tk.Frame(parent, bg=_BG)
        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=6)
        top.pack(fill="x")
        tk.Button(top, text="< Back", command=on_back,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")
        self.header = tk.Label(top, font=("monospace", 10), fg=_FG_DIM, bg=_BG)
        self.header.pack(side="left", padx=12)

        self.canvas = FrameCanvas(self.frame)
        self.canvas.pack(fill="both", expand=True, padx=8)
        self.canvas.bind_click(self._on_click)
        self.canvas.bind_motion(self._on_motion)

        self.status = tk.Label(self.frame, font=("monospace", 9), fg=_FG, bg=_BG,
                                anchor="w", padx=8, pady=6)
        self.status.pack(fill="x")

        self._root = self.frame.winfo_toplevel()
        self._root.bind("n", self._on_key_none)
        self._root.bind("u", self._on_key_undo)
        self._root.bind("<BackSpace>", self._on_key_undo)

        self._render()

    def destroy(self) -> None:
        """Called by `ViewerApp._swap()` when navigating away - never call
        this from within the screen's own "< Back" handler too, or the
        app's swap would destroy an already-destroyed Tk frame."""
        self._root.unbind("n")
        self._root.unbind("u")
        self._root.unbind("<BackSpace>")
        self.frame.destroy()

    # -- episode access (lazy, cached) ---------------------------------------

    def _episode(self, path: Path) -> tuple:
        if path not in self._episode_cache:
            self._episode_cache[path] = read_episode(path)
        return self._episode_cache[path]

    def _current(self) -> tuple[Path, int] | None:
        return self.samples[self.idx] if self.idx < len(self.samples) else None

    # -- rendering --------------------------------------------------------------

    def _render(self) -> None:
        cur = self._current()
        n_done = len(self._session_labeled)
        self.header.configure(text=f"{n_done}/{len(self.samples)} labeled this session")
        if cur is None:
            self.status.configure(text="all sampled frames labeled - press < Back")
            return
        path, frame_idx = cur
        _manifest, frames, ticks = self._episode(path)
        self.canvas.show_image(frames[frame_idx])
        self.status.configure(
            text=f"{path}  frame_idx={frame_idx} seq={ticks[frame_idx].seq}  "
                 f"| click 2 opposite corners of the ring's full extent, 'n' = not visible, "
                 f"'u'/backspace = cancel/undo"
        )

    # -- interaction --------------------------------------------------------------

    def _on_motion(self, event) -> None:
        self.canvas.update_preview(event)

    def _on_click(self, event) -> None:
        cur = self._current()
        if cur is None:
            return
        px_py = self.canvas.image_coords(event)
        if px_py is None:
            return
        px, py = px_py

        if not self.canvas.has_pending_corner:
            self.canvas.start_pending_corner(event, px, py)
            return

        x0p, y0p = self.canvas.pop_pending_corner()
        path, frame_idx = cur
        _manifest, frames, _ticks = self._episode(path)
        image = frames[frame_idx]
        h, w = image.shape[:2]
        x0, x1 = sorted((x0p, px))
        y0, y1 = sorted((y0p, py))
        x0i, y0i = int(x0), int(y0)
        x1i, y1i = min(w, max(x0i + 1, int(x1))), min(h, max(y0i + 1, int(y1)))

        hsv_estimate = sample_rim_hsv(image, x0i, y0i, x1i, y1i)
        u0, v0 = to_uv(x0, y0, w, h)
        u1, v1 = to_uv(x1, y1, w, h)
        self._save([u0, v0, u1, v1], hsv_estimate)

    def _on_key_none(self, _event=None) -> None:
        self._save(None, None)

    def _on_key_undo(self, _event=None) -> None:
        if self.canvas.has_pending_corner:
            self.canvas.clear_pending()
            return
        if not self._session_labeled:
            return
        episode_str, frame_idx = self._session_labeled.pop()
        remove_label(self.labels_path, episode_str, frame_idx)
        self.idx = max(0, self.idx - 1)
        self._render()

    def _save(self, bbox: list[float] | None, hsv_estimate: list[float] | None) -> None:
        cur = self._current()
        if cur is None:
            return
        self.canvas.clear_pending()
        path, frame_idx = cur
        _manifest, _frames, ticks = self._episode(path)
        upsert_label(self.labels_path, str(path), frame_idx, ticks[frame_idx].seq,
                     bbox, hsv_estimate)
        self._session_labeled.append((str(path), frame_idx))
        self.idx += 1
        self._render()
