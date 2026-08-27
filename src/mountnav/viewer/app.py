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
from tkinter import ttk

from mountnav.stages import (
    active_stage, get_stage, labels_path as stage_labels_path, set_active_stage,
)
from mountnav.viewer.episodes import DEFAULT_EPISODES_ROOT
from mountnav.viewer.frame_list import NEW, FrameList, annotate, counts
from mountnav.viewer.label_review_screen import LabelReviewScreen
from mountnav.viewer.labels_io import load_labels
from mountnav.viewer.prefs import load_prefs
from mountnav.viewer.timing import log, phase
from mountnav.viewer.picker import PickerScreen
from mountnav.viewer.random_batch_screen import RandomBatchScreen
from mountnav.viewer.suggestions import SuggestionSource
from mountnav.viewer.targeting_screen import TargetingScreen
from mountnav.viewer.timeline_screen import TimelineScreen

_BG = "#101014"
_FG = "#d8d8e0"
_PANEL = "#1a1a22"
_ACCENT = "#2a2a34"


class ViewerApp:
    def __init__(self, episodes_root: Path = DEFAULT_EPISODES_ROOT,
                 stage: str | None = None,
                 frame_list: FrameList | None = None,
                 include_labelled: bool = False,
                 v2_variant: str | None = None) -> None:
        self.episodes_root = episodes_root
        # The active stage decides BOTH which label file is read/written and
        # which directory the detector panel's model defaults point into -
        # they move together on purpose (mountnav.stages): a label set and
        # the detectors trained from it are one generation, and mixing them
        # is what made "which labels was this trained on" unanswerable in
        # the first place.
        # reopens on whatever stage was last selected here, so a session
        # can't quietly resume on the wrong (archived) label set
        self.stage = stage or active_stage()
        self.labels_path = stage_labels_path(self.stage)
        self._screen = None
        # perception_v2's emitted detections for this stage, read from disk
        # and offered as suggestions (viewer/suggestions.py). Constructed
        # once per app: it caches one episode's rows the first time that
        # episode is visited, and a batch revisits the same handful.
        #
        # `--v2-variant` wins over the remembered one, and either may be a
        # cross-root `root/name` ref - which is the only way to suggest from
        # a second detector generation, whose emissions live under their own
        # root (`data/detections/hybrid_lab2/`) rather than the stage's.
        self._v2_variant = v2_variant or load_prefs().get("suggest_variant") or None
        self._suggest = SuggestionSource.for_stage(self.stage, self._v2_variant)
        self._include_labelled = include_labelled

        self.root = tk.Tk()
        self.root.title("MountNav viewer / labeler")
        self.root.configure(bg=_BG)
        self.root.minsize(800, 520)
        self._configure_style()

        if frame_list is not None and frame_list.frames:
            self.show_frame_list(frame_list)
        else:
            self.show_picker()

    def _configure_style(self) -> None:
        """ttk widgets (the detector-kind combobox, the timeline sliders)
        delegate their painting to the OS/GTK theme engine by default -
        already the root cause of one rendering bug on this machine
        (`picker.py`'s `_CheckToggle` docstring: GTK drew `tk.Checkbutton`'s
        indicator glyph unreadably black-on-black, 2026-08-18) and, per
        report 2026-08-23, the same class of bug again - flicker/black
        boxes in the detector panel's `ttk.Combobox` on window resize.
        Tk's built-in "clam" theme draws ttk widgets itself instead of
        delegating to GTK, sidestepping the whole bug class rather than
        routing around one widget at a time."""
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=_PANEL, background=_ACCENT,
                         foreground=_FG, arrowcolor=_FG, bordercolor=_BG,
                         darkcolor=_ACCENT, lightcolor=_ACCENT)
        style.map("TCombobox", fieldbackground=[("readonly", _PANEL)],
                   foreground=[("readonly", _FG)])
        style.configure("TScale", background=_BG, troughcolor=_PANEL)
        style.configure("TScrollbar", background=_ACCENT, troughcolor=_BG,
                         arrowcolor=_FG, bordercolor=_BG)
        # the popdown list is a plain tk Listbox, not styled via ttk at all
        self.root.option_add("*TCombobox*Listbox.background", _PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", _FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", _ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", _FG)

    def _swap(self, screen) -> None:
        with phase("app._swap: destroy previous screen"):
            if self._screen is not None:
                self._screen.destroy()
        self._screen = screen
        with phase("app._swap: pack new screen"):
            self._screen.frame.pack(fill="both", expand=True)
        with phase("app._fit_to_content"):
            self._fit_to_content()

    def _fit_to_content(self) -> None:
        """Size the window around the just-swapped-in screen's natural
        (requested) layout size instead of a fixed hardcoded geometry -
        different screens (picker vs. timeline vs. random-batch) want
        different sizes, and a fixed size either wastes space on a large
        display or clips content on a small one. Clamped to the actual
        screen size (minus a margin for window chrome/taskbar) and floored
        at `minsize`; the user can still resize freely afterward.

        Uses `update()`, not `update_idletasks()` - idletasks only runs
        pending geometry-management callbacks, it does NOT process actual
        X/Wayland Expose events, so newly created widgets can still be
        unpainted (solid black) the first time they're shown. This turned
        out to be the real cause of the black-box/flicker report
        (2026-08-23) beyond what the `clam` theme fix above covers - it
        hit plain `tk.Entry`/`tk.Label` widgets too, which aren't ttk and
        were never affected by GTK theming at all. `update()` forces a
        full event-processing pass (paint included) before the window is
        resized, so every widget just packed gets its first real paint
        instead of waiting for e.g. a mouse-hover to force one."""
        # `update_idletasks()`, not `update()`, for the MEASURING pass: only
        # geometry has to be settled before reading reqwidth/reqheight, and a
        # full event-loop pass costs ~1s under XWayland on this machine
        # (measured 2026-08-24). The paint fix the docstring describes is the
        # second call below, after the geometry is applied - that one still
        # needs to be a real `update()`.
        with phase("_fit: update_idletasks (measure)"):
            self.root.update_idletasks()
        margin = 80
        max_w = self.root.winfo_screenwidth() - margin
        max_h = self.root.winfo_screenheight() - margin
        w = min(max(self.root.winfo_reqwidth(), 800), max_w)
        h = min(max(self.root.winfo_reqheight(), 520), max_h)
        self.root.geometry(f"{w}x{h}")
        with phase("_fit: update (paint)"):
            self.root.update()

    def set_stage(self, stage: str) -> None:
        """Switch stage and rebuild the picker so its label counts reflect
        the new stage's label file."""
        get_stage(stage)          # validate against data/stages.json
        self.stage = stage
        self.labels_path = stage_labels_path(stage)
        # the detection cache is partitioned by stage exactly like the labels
        # and the models are - a suggestion from another stage's detector is
        # the same "which generation is this" confusion the layout exists to
        # prevent, so the source is rebuilt rather than kept
        self._suggest = SuggestionSource.for_stage(stage, self._v2_variant)
        set_active_stage(stage)   # remembered for the next launch
        self.show_picker()

    def set_suggest_variant(self, ref: str) -> None:
        """Point the proposal queue at a different emitted variant, live.

        Separate from `set_stage` and from whatever a batch was SELECTED
        from: labelling frames one detector picked while being shown what a
        second one proposes is the whole shape of a detector comparison, and
        it is impossible if the two are one setting."""
        self._v2_variant = ref
        self._suggest = SuggestionSource.for_stage(self.stage, ref)
        log(f"suggestions now from {ref}: {self._suggest.note}")

    def show_picker(self) -> None:
        with phase("build PickerScreen"):
            scr = PickerScreen(
                self.root, on_start_random_batch=self.show_random_batch,
                on_open_timeline=self.show_timeline,
                on_start_label_review=self.show_label_review,
                episodes_root=self.episodes_root, labels_path=self.labels_path,
                stage=self.stage, on_stage_change=self.set_stage,
                on_open_targeting=self.show_targeting,
                v2_variant=self._v2_variant,
            )
        self._swap(scr)

    def show_targeting(self) -> None:
        """The frame-selection screen (viewer/targeting_screen.py) - which
        frames to label, from which detector, over which scope."""
        with phase("build TargetingScreen"):
            scr = TargetingScreen(
                self.root, on_back=self.show_picker,
                on_start_frames=self.show_frame_list,
                episodes_root=self.episodes_root, labels_path=self.labels_path,
                stage=self.stage, on_suggest_variant=self.set_suggest_variant,
                suggest_variant=self._v2_variant or "")
        self._swap(scr)

    def show_random_batch(self, samples: list[tuple[Path, int]], labels_path: Path,
                          title: str = "labeling", assist_config: dict | None = None,
                          ask_classes: bool = True,
                          states: dict[tuple[str, int], str] | None = None) -> None:
        self._swap(RandomBatchScreen(self.root, samples, labels_path,
                                     on_back=self.show_picker, title=title,
                                     assist_config=assist_config,
                                     ask_classes=ask_classes,
                                     suggest_source=self._suggest,
                                     states=states))

    def show_frame_list(self, frames: FrameList) -> None:
        """Label an explicit list of frames (`--frames`, viewer/frame_list.py)
        rather than a sampled batch.

        The same labeling screen: a targeted list differs in *which* frames
        are served, not in how one is labelled, and a second screen would be
        the same code drifting. Already-labelled entries are dropped unless
        `--include-labelled`, and either way their prior state travels with
        them so the header and status say what was already answered."""
        labels = load_labels(self.labels_path)
        annotated = annotate(frames.frames, labels)
        states = {(str(path), idx): state for path, idx, state in annotated}
        samples = [(path, idx) for path, idx, state in annotated
                   if self._include_labelled or state == NEW]
        # Honour the picker's "skip class prompt" preference here too. It was
        # ignored on this path, so a session launched with `--frames` always
        # got the modal prompt - and since the prompt takes the keyboard, the
        # next keypress after accepting a suggestion appeared to do nothing.
        # That is what "v accept doesn't work" turned out to be (2026-08-26).
        ask_classes = not bool(load_prefs().get("skip_traverse", False))
        log(f"frame list {frames.name!r}: {counts(frames.frames, labels)}"
            f" -> {len(samples)} to walk, class prompt "
            f"{'on' if ask_classes else 'OFF (skip_traverse pref)'}")
        if not samples:
            log(f"frame list {frames.name!r}: every frame already labelled - "
                f"pass --include-labelled to walk them anyway")
            self.show_picker()
            return
        self.show_random_batch(samples, self.labels_path, title=frames.name,
                               ask_classes=ask_classes, states=states)

    def show_label_review(self, samples: list[tuple[Path, int]], labels_path: Path,
                          title: str = "review") -> None:
        """Read-only walk through already-labelled frames - the picker's
        "Review" button. Deliberately a different, minimal screen from
        `RandomBatchScreen` rather than a read-only mode bolted onto the
        editor: nothing routes through the labeling keybindings at all, so a
        review pass can never accidentally relabel what it was checking."""
        self._swap(LabelReviewScreen(self.root, samples, labels_path,
                                     on_back=self.show_picker, title=title))

    def show_timeline(self, episode_dir: Path, review_only: bool = False) -> None:
        log(f"OPEN TIMELINE {episode_dir.name} (review_only={review_only})")
        with phase("build TimelineScreen"):
            scr = TimelineScreen(self.root, episode_dir, self.labels_path,
                                 on_back=self.show_picker, stage=self.stage,
                                 review_only=review_only)
        self._swap(scr)
        log("timeline is up")

    def run(self) -> None:
        self.root.mainloop()
