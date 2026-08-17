"""Merged labeler/viewer app - one Tk root, three screens swapped in and
out of a single container: the episode picker (home), the random-batch
labeler, and the manual timeline (viewer + relabel merged - see
timeline_screen.py's docstring for why they're one screen, not two).

Screens are fully destroyed (not just hidden) when navigated away from -
`_swap()` is the *only* place `.destroy()` is called, never the screens'
own back-button handlers, so a big memmapped episode in the timeline
screen actually gets released on the way out instead of accumulating
across visits, and there's no risk of double-destroying an already-torn-
down Tk frame.
"""
from __future__ import annotations

from pathlib import Path
import tkinter as tk

from mountnav.viewer.episodes import DEFAULT_EPISODES_ROOT, DEFAULT_LABELS_PATH
from mountnav.viewer.picker import PickerScreen
from mountnav.viewer.random_batch_screen import RandomBatchScreen
from mountnav.viewer.timeline_screen import TimelineScreen

_BG = "#101014"


class ViewerApp:
    def __init__(self, episodes_root: Path = DEFAULT_EPISODES_ROOT,
                 labels_path: Path = DEFAULT_LABELS_PATH) -> None:
        self.episodes_root = episodes_root
        self.labels_path = labels_path
        self._screen = None

        self.root = tk.Tk()
        self.root.title("MountNav viewer / labeler")
        self.root.configure(bg=_BG)
        self.root.geometry("1200x760")
        self.root.minsize(800, 520)

        self.show_picker()

    def _swap(self, screen) -> None:
        if self._screen is not None:
            self._screen.destroy()
        self._screen = screen
        self._screen.frame.pack(fill="both", expand=True)

    def show_picker(self) -> None:
        self._swap(PickerScreen(
            self.root, on_start_random_batch=self.show_random_batch,
            on_open_timeline=self.show_timeline,
            episodes_root=self.episodes_root, labels_path=self.labels_path,
        ))

    def show_random_batch(self, samples: list[tuple[Path, int]], labels_path: Path) -> None:
        self._swap(RandomBatchScreen(self.root, samples, labels_path, on_back=self.show_picker))

    def show_timeline(self, episode_dir: Path) -> None:
        self._swap(
            TimelineScreen(self.root, episode_dir, self.labels_path, on_back=self.show_picker)
        )

    def run(self) -> None:
        self.root.mainloop()
