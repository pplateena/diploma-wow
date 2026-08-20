"""Episode picker screen - lists every discovered episode with its labeled/
total frame count, checkboxes to include/exclude it from the random-batch
sampling pool ("select/select all auto and deselect not needed files"),
and a per-row button to open one episode in the timeline screen.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable

from mountnav.viewer.episodes import (
    DEFAULT_EPISODES_ROOT, DEFAULT_LABELS_PATH, discover_episodes, label_count,
)
from mountnav.viewer.labels_io import load_labels
from mountnav.viewer.sampling import build_pool, sample_pool

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"


class _CheckToggle:
    """A plain clickable Label standing in for `tk.Checkbutton` - on Linux,
    GTK theme engines (Fedora's included) frequently draw the native
    indicator glyph in a fixed color the theme controls, which `tk.
    Checkbutton`'s `selectcolor`/`fg` options can't reliably override,
    making the checkmark invisible against a dark background (reported
    live, 2026-08-18: "black on black"). Drawing the glyph ourselves as
    label text sidesteps native theme rendering entirely - full, portable
    control over its color.

    No Tk variable trace is used to stay in sync with external changes
    (e.g. "Select all") - a trace callback would try to `.configure()` a
    since-destroyed Label after the next `refresh()` rebuilds every row,
    since the underlying `BooleanVar`s persist across refreshes but the
    widgets don't. Callers that mutate the variable directly must call
    `.render()` afterward instead (see `PickerScreen._set_all`)."""

    def __init__(self, parent, variable: tk.BooleanVar) -> None:
        self.var = variable
        self.label = tk.Label(parent, font=("monospace", 13), bg=_BG, cursor="hand2")
        self.label.bind("<Button-1>", self._on_click)
        self.render()

    def _on_click(self, _event=None) -> None:
        self.var.set(not self.var.get())
        self.render()

    def render(self) -> None:
        checked = self.var.get()
        self.label.configure(text="[x]" if checked else "[ ]",
                              fg=_ACCENT if checked else _FG_DIM)

    def pack(self, **kw) -> None:
        self.label.pack(**kw)


class PickerScreen:
    def __init__(self, parent, on_start_random_batch: Callable[[list, Path], None],
                 on_open_timeline: Callable[[Path], None],
                 episodes_root: Path = DEFAULT_EPISODES_ROOT,
                 labels_path: Path = DEFAULT_LABELS_PATH) -> None:
        self.episodes_root = episodes_root
        self.labels_path = labels_path
        self._on_start_random_batch = on_start_random_batch
        self._on_open_timeline = on_open_timeline
        self._checked: dict[Path, tk.BooleanVar] = {}
        self._toggles: dict[Path, _CheckToggle] = {}

        self.frame = tk.Frame(parent, bg=_BG)

        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        top.pack(fill="x")
        tk.Label(top, text="MountNav labeler / viewer", font=("monospace", 12, "bold"),
                 fg=_FG, bg=_BG).pack(side="left")
        tk.Button(top, text="Refresh", command=self.refresh, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="right")
        tk.Button(top, text="Select all", command=lambda: self._set_all(True), bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(side="right", padx=4)
        tk.Button(top, text="Deselect all", command=lambda: self._set_all(False), bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(side="right")

        # scrollable episode list - a plain Frame doesn't scroll on its own,
        # this is the standard Canvas+inner-Frame+Scrollbar pattern
        list_area = tk.Frame(self.frame, bg=_BG)
        list_area.pack(fill="both", expand=True, padx=8)
        list_canvas = tk.Canvas(list_area, bg=_BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_area, orient="vertical", command=list_canvas.yview)
        self._rows_frame = tk.Frame(list_canvas, bg=_BG)
        self._rows_frame.bind(
            "<Configure>", lambda _e: list_canvas.configure(scrollregion=list_canvas.bbox("all"))
        )
        list_canvas.create_window((0, 0), window=self._rows_frame, anchor="nw")
        list_canvas.configure(yscrollcommand=scrollbar.set)
        list_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        bottom = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        bottom.pack(fill="x")
        tk.Label(bottom, text="n", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(side="left")
        self.n_var = tk.StringVar(value="30")
        tk.Entry(bottom, textvariable=self.n_var, width=6, bg="#1a1a22", fg=_FG,
                  insertbackground=_FG).pack(side="left", padx=(4, 12))
        tk.Button(bottom, text="Start random batch", command=self._start_random_batch,
                  bg="#204020", fg=_FG, activebackground="#2a5a2a").pack(side="left")
        self.status_label = tk.Label(bottom, text="", font=("monospace", 9), fg=_FG_DIM, bg=_BG)
        self.status_label.pack(side="left", padx=12)

        self.refresh()

    def destroy(self) -> None:
        self.frame.destroy()

    # -- content --------------------------------------------------------------

    def refresh(self) -> None:
        for child in self._rows_frame.winfo_children():
            child.destroy()
        self._toggles = {}
        self._episodes = discover_episodes(self.episodes_root)
        labels = load_labels(self.labels_path)

        header = tk.Frame(self._rows_frame, bg=_BG)
        header.pack(fill="x", pady=(0, 4))
        for text, width in [("", 3), ("episode", 20), ("course", 30), ("mount", 22),
                             ("labeled", 12), ("", 10)]:
            tk.Label(header, text=text, font=("monospace", 9, "bold"), fg=_FG_DIM, bg=_BG,
                     width=width, anchor="w").pack(side="left")

        for ep in self._episodes:
            var = self._checked.get(ep.path, tk.BooleanVar(value=True))
            self._checked[ep.path] = var
            n_labeled = label_count(labels, ep.path)

            row = tk.Frame(self._rows_frame, bg=_BG)
            row.pack(fill="x")
            toggle = _CheckToggle(row, var)
            toggle.pack(side="left", padx=(2, 6))
            self._toggles[ep.path] = toggle
            tk.Label(row, text=ep.path.name, font=("monospace", 9), fg=_FG, bg=_BG,
                     width=20, anchor="w").pack(side="left")
            tk.Label(row, text=ep.course, font=("monospace", 9), fg=_FG, bg=_BG,
                     width=30, anchor="w").pack(side="left")
            tk.Label(row, text=ep.mount, font=("monospace", 9), fg=_FG, bg=_BG,
                     width=22, anchor="w").pack(side="left")
            tk.Label(row, text=f"{n_labeled}/{ep.n_frames}", font=("monospace", 9),
                     fg=_ACCENT if n_labeled else _FG_DIM, bg=_BG, width=12,
                     anchor="w").pack(side="left")
            tk.Button(row, text="Open timeline", command=lambda p=ep.path: self._on_open_timeline(p),
                      bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")

        # drop checkbox state for episodes that no longer exist (stale key)
        self._checked = {p: v for p, v in self._checked.items()
                          if p in {ep.path for ep in self._episodes}}
        self.status_label.configure(text=f"{len(self._episodes)} episode(s)")

    def _set_all(self, value: bool) -> None:
        for var in self._checked.values():
            var.set(value)
        for toggle in self._toggles.values():
            toggle.render()

    def _start_random_batch(self) -> None:
        try:
            n = int(self.n_var.get())
        except ValueError:
            self.status_label.configure(text="n must be an integer")
            return
        selected = [ep for ep in self._episodes if self._checked[ep.path].get()]
        if not selected:
            self.status_label.configure(text="no episodes selected")
            return
        labels = load_labels(self.labels_path)
        pool = build_pool(selected, labels)
        sampled = sample_pool(pool, n)
        if not sampled:
            self.status_label.configure(text="nothing left to label in the selected episodes")
            return
        self._on_start_random_batch(sampled, self.labels_path)
