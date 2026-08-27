"""Read-only walk through a fixed list of already-labeled frames - no
editing, no class prompts, no assist. This is what the picker's "Review"
button opens (2026-08-24): pooled `(episode, frame_idx)` matches across
whichever episodes are checked, the same list shape `RandomBatchScreen`
walks for labeling, but purely for looking, never for changing anything -
so a review pass can never accidentally relabel the thing it was checking.

Layout mirrors `TimelineScreen` (canvas + scrollable side panel) rather than
the original one-line status bar, so a reviewer has the same telemetry/
action context available while checking a box, not just the image
(2026-08-24 UI report). `format_telem_text`/`format_action_text` are shared
with `TimelineScreen` so the two panels read identically rather than
drifting into two copies of the same formatting.

Space/-> advances, backspace/<- goes back - the whole interaction.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable

from mountnav.recorder.writer import read_episode
from mountnav.viewer.canvas import FrameCanvas
from mountnav.viewer.label_colors import box_overlay
from mountnav.viewer.labels_io import CURRENT, boxes_of, is_skipped, load_labels
from mountnav.viewer.timeline_screen import format_action_text, format_telem_text
from mountnav.viewer.tk_utils import bind_mousewheel, collapsible_panel

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_FAIL = "#ff4040"


class LabelReviewScreen:
    def __init__(self, parent, samples: list[tuple[Path, int]], labels_path: Path,
                 on_back: Callable[[], None], title: str = "review") -> None:
        self.samples = samples
        self.title = title
        self.labels_path = labels_path
        self.idx = 0
        self._episode_cache: dict[Path, tuple] = {}
        # Read once, not per-render (2026-08-24 perf pass): this screen
        # never writes labels - it's read-only by construction, nothing
        # here can ever invalidate it - so re-reading + re-parsing the
        # whole label file on every space/arrow press was pure waste.
        self._labels = load_labels(self.labels_path)

        self.frame = tk.Frame(parent, bg=_BG)
        self.frame.rowconfigure(1, weight=1)
        self.frame.columnconfigure(0, weight=1)

        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=4)
        top.grid(row=0, column=0, sticky="ew")
        tk.Button(top, text="< Back", command=on_back,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")
        self.header = tk.Label(top, font=("monospace", 10), fg=_FG_DIM, bg=_BG)
        self.header.pack(side="left", padx=12)

        body = tk.Frame(self.frame, bg=_BG)
        body.grid(row=1, column=0, sticky="nsew", padx=8)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1, minsize=280)

        self.canvas = FrameCanvas(body)
        self.canvas.grid(row=0, column=0, sticky="nsew")

        # scrollable side panel, same Canvas+inner-Frame+Scrollbar pattern
        # as TimelineScreen's - see its "side" comment for why it scrolls
        side_outer = tk.Frame(body, bg=_BG)
        side_outer.grid(row=0, column=1, sticky="nsew")
        side_outer.rowconfigure(0, weight=1)
        side_outer.columnconfigure(0, weight=1)

        side_canvas = tk.Canvas(side_outer, bg=_BG, highlightthickness=0)
        side_scrollbar = ttk.Scrollbar(side_outer, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scrollbar.set)
        side_canvas.grid(row=0, column=0, sticky="nsew")
        side_scrollbar.grid(row=0, column=1, sticky="ns")
        bind_mousewheel(side_canvas)

        side = tk.Frame(side_canvas, bg=_BG, padx=14)
        side.columnconfigure(0, weight=1)
        side_window = side_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>",
                  lambda _e: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>",
                         lambda e: side_canvas.itemconfig(side_window, width=e.width))

        self.pos_label = tk.Label(side, font=("monospace", 9), fg=_FG_DIM, bg=_BG, anchor="w")
        self.pos_label.pack(fill="x", pady=(0, 8))

        # split into the same clickable collapsible panels as TimelineScreen's
        # side panel (2026-08-24 UI report), so a reviewer can fold away
        # whichever section isn't relevant to what they're checking
        telem_frame = collapsible_panel(side, "telemetry")
        self.telem_label = tk.Label(telem_frame, font=("monospace", 11), fg=_FG, bg=_BG,
                                     justify="left", anchor="nw")
        self.telem_label.pack(fill="x", padx=6, pady=4)

        action_frame = collapsible_panel(side, "action")
        self.action_label = tk.Label(action_frame, font=("monospace", 11), fg=_FG, bg=_BG,
                                      justify="left", anchor="nw")
        self.action_label.pack(fill="x", padx=6, pady=4)

        label_frame = collapsible_panel(side, "labels")
        self.status = tk.Label(label_frame, font=("monospace", 9), fg=_FG, bg=_BG,
                                anchor="w", justify="left", wraplength=230)
        self.status.pack(fill="x", padx=6, pady=4)

        bottom = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        bottom.grid(row=2, column=0, sticky="ew")
        tk.Label(bottom, text="space/-> = next   backspace/<- = previous   (read-only)",
                 font=("monospace", 9), fg=_FG_DIM, bg=_BG).pack(side="left")

        self._root = self.frame.winfo_toplevel()
        self._root.bind("<space>", self._advance)
        self._root.bind("<Right>", self._advance)
        self._root.bind("<Left>", self._back)
        self._root.bind("<BackSpace>", self._back)

        self._render()

    def destroy(self) -> None:
        """Called by `ViewerApp._swap()` when navigating away."""
        for key in ("<space>", "<Right>", "<Left>", "<BackSpace>"):
            self._root.unbind(key)
        self.frame.destroy()

    # -- episode access (lazy, cached) ---------------------------------------

    def _episode(self, path: Path) -> tuple:
        if path not in self._episode_cache:
            self._episode_cache[path] = read_episode(path)
        return self._episode_cache[path]

    # -- rendering --------------------------------------------------------------

    def _render(self) -> None:
        if not self.samples:
            self.header.configure(text=f"{self.title}: nothing to review")
            self.canvas.set_gt_boxes([])
            self.pos_label.configure(text="")
            self.telem_label.configure(text="")
            self.action_label.configure(text="")
            self.status.configure(text="no frames matched", fg=_FG)
            return
        self.idx = max(0, min(self.idx, len(self.samples) - 1))
        path, frame_idx = self.samples[self.idx]
        self.header.configure(
            text=f"{self.title}: frame {self.idx + 1}/{len(self.samples)}   [read-only]")
        _manifest, frames, ticks = self._episode(path)
        tick = ticks[frame_idx]
        self.canvas.show_image(frames[frame_idx])

        self.pos_label.configure(text=f"{path.name}  frame {frame_idx + 1}/{len(ticks)}  "
                                       f"seq={tick.seq}")
        self.telem_label.configure(text=format_telem_text(tick.telem),
                                    fg=_FAIL if tick.telem is None else _FG)
        self.action_label.configure(text=format_action_text(tick.action))

        record = next((l for l in self._labels
                       if l["episode"] == str(path) and l["frame_idx"] == frame_idx), None)
        boxes = boxes_of(self._labels, str(path), frame_idx)
        self.canvas.set_gt_boxes([
            box_overlay(b["bbox"], b.get("cls", CURRENT), b.get("occlusion"),
                        b.get("traversable"))
            for b in boxes])
        drawn = ", ".join(
            f"{b.get('cls', CURRENT)}/{b.get('occlusion', '?')}"
            + (f"/{b['traversable']}" if b.get("traversable") else "")
            for b in boxes)
        if not drawn:
            drawn = ("SKIPPED - not a negative" if record and is_skipped(record)
                     else "no ring visible" if record else "unlabeled")
        self.status.configure(text=f"labels: [{drawn}]", fg=_FG)

    def _advance(self, _event=None) -> None:
        if self.idx + 1 < len(self.samples):
            self.idx += 1
            self._render()

    def _back(self, _event=None) -> None:
        if self.idx > 0:
            self.idx -= 1
            self._render()
