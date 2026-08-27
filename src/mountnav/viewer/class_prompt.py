"""Modal two-axis class prompt shown after every drawn box (2026-08-23).

Modal by decision (docs/LABELING.md): a dismissible prompt is how metadata
fields end up half-populated and useless, so the labeling flow blocks until
both axes are answered. `Enter` accepts the common case (`clear` + `open`)
in one press, which is what keeps the majority of boxes cheap.

Not a `Toplevel` + `grab_set`. A real OS-modal dialog costs a window
create/destroy per box, and this fires ~300 times in a labeling session -
it is an inline panel that owns the keyboard while active instead. Screens
embedding it guard their own key handlers with `if prompt.active: return`,
so there is exactly one place that decides what a keystroke means.

Axis B is skipped entirely for `next` boxes - traversability is not
observable for a ring you are not flying at yet (see `labels_io`).

Undo (`u`/backspace) steps back through the questions rather than being a
separate concept: traversability -> occlusion -> discard the box. That is
the same peel-back-one-step shape the screens use outside the prompt.
"""
from __future__ import annotations

from typing import Callable

import tkinter as tk

from mountnav.viewer.label_colors import OCCLUSION_COLORS, TRAVERSE_COLORS
from mountnav.viewer.labels_io import (
    CURRENT, DEFAULT_OCCLUSION, DEFAULT_TRAVERSABLE, OCCLUSIONS, TRAVERSABILITY,
)

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_PANEL = "#1a1a22"
_ACCENT = "#39ff6a"

#: Key -> value, in the order the guide lists them.
OCCLUSION_KEYS = {str(i + 1): name for i, name in enumerate(OCCLUSIONS)}
TRAVERSE_KEYS = dict(zip("qwer", TRAVERSABILITY))


class ClassPrompt:
    """`ask(cls, on_done, on_cancel)` -> `on_done(occlusion, traversable)`.

    `traversable` is None for `next` boxes. `on_cancel` fires on Escape and
    means "throw the box away", not "save it unclassified"."""

    def __init__(self, parent, root) -> None:
        self._root = root
        self._cls: str | None = None
        self._stage: str | None = None      # None | "occlusion" | "traversable"
        self._occlusion: str | None = None
        self._on_done: Callable[[str, str | None], None] | None = None
        self._on_cancel: Callable[[], None] | None = None
        self._on_change: Callable[[str | None, str | None], None] | None = None
        self._prev_binds: dict[str, str] = {}

        self.frame = tk.Frame(parent, bg=_PANEL, padx=8, pady=6,
                              highlightthickness=1, highlightbackground=_ACCENT)
        self._title = tk.Label(self.frame, font=("monospace", 10, "bold"), fg=_FG, bg=_PANEL,
                                anchor="w")
        self._title.pack(fill="x")
        # one Label per option so each can carry its own overlay colour -
        # the key mapping is learned by seeing it next to the tint it produces
        self._options = tk.Frame(self.frame, bg=_PANEL)
        self._options.pack(fill="x")
        self._hint = tk.Label(self.frame, font=("monospace", 8), fg=_FG_DIM, bg=_PANEL,
                               anchor="w")
        self._hint.pack(fill="x")

    @property
    def active(self) -> bool:
        return self._stage is not None

    # -- lifecycle -------------------------------------------------------------

    def ask(self, cls: str, on_done, on_cancel, on_change=None,
            ask_traversable: bool = True) -> None:
        """`on_change(occlusion, traversable)` fires as answers come in, so
        the caller can re-tint the box being classified while the prompt is
        still open - the box is on screen throughout, and its halves fill in
        as you press."""
        self._cls = cls
        # traversability can be deferred wholesale (a labelling-speed choice,
        # see docs/LABELING.md) - the box is still fully valid, it just has no
        # axis-B answer, and `review labels` can pull those up later
        self._wants_traverse = ask_traversable and cls == CURRENT
        self._occlusion = None
        self._on_done = on_done
        self._on_cancel = on_cancel
        self._on_change = on_change
        self._stage = "occlusion"
        self._bind()
        self._render()
        self.frame.pack(fill="x", padx=8, pady=(0, 4))

    def _finish(self, occlusion: str, traversable: str | None) -> None:
        on_done = self._on_done
        self._close()
        if on_done is not None:
            on_done(occlusion, traversable)

    def _cancel(self, _event=None) -> None:
        on_cancel = self._on_cancel
        self._close()
        if on_cancel is not None:
            on_cancel()

    def _close(self) -> None:
        self._stage = None
        self._on_done = self._on_cancel = self._on_change = None
        self._unbind()
        self.frame.pack_forget()

    def destroy(self) -> None:
        if self.active:
            self._close()
        self.frame.destroy()

    # -- keys ------------------------------------------------------------------

    def _handlers(self) -> dict:
        return {**{k: self._on_occlusion_key for k in OCCLUSION_KEYS},
                **{k: self._on_traverse_key for k in TRAVERSE_KEYS},
                "<Return>": self._on_accept_default,
                "<Escape>": self._cancel,
                "u": self._on_undo,
                "<BackSpace>": self._on_undo}

    def _bind(self) -> None:
        """Takes the keyboard, **saving whatever was bound before**.

        `u`/backspace overlap the screens' own undo binding, and a plain
        `unbind` on close removes *every* handler for a key, not just this
        one - which would silently leave the screen without its undo for the
        rest of the session. Saving and restoring is the only version that
        composes."""
        self._prev_binds = {}
        for key, handler in self._handlers().items():
            self._prev_binds[key] = self._root.bind(key)
            self._root.bind(key, handler)

    def _unbind(self) -> None:
        for key, previous in getattr(self, "_prev_binds", {}).items():
            if previous:
                self._root.bind(key, previous)
            else:
                self._root.unbind(key)
        self._prev_binds = {}

    def _on_accept_default(self, _event=None) -> None:
        """`Enter` at either stage takes the common answer for whatever is
        still unanswered, so one press finishes a `clear`/`open` box."""
        if not self.active:
            return
        occlusion = self._occlusion or DEFAULT_OCCLUSION
        traversable = DEFAULT_TRAVERSABLE if self._wants_traverse else None
        self._finish(occlusion, traversable)

    def _on_occlusion_key(self, event) -> None:
        if self._stage != "occlusion":
            return          # wrong stage: ignore rather than write the wrong axis
        self._occlusion = OCCLUSION_KEYS[event.keysym]
        if not self._wants_traverse:
            self._finish(self._occlusion, None)
            return
        self._stage = "traversable"
        self._notify()
        self._render()

    def _on_traverse_key(self, event) -> None:
        if self._stage != "traversable":
            return
        self._finish(self._occlusion or DEFAULT_OCCLUSION, TRAVERSE_KEYS[event.keysym])

    def _on_undo(self, _event=None) -> str | None:
        """Steps back one answer, mirroring the screens' step-wise undo: from
        the traversability question back to the occlusion question (dropping
        the occlusion, and the tint with it); from the occlusion question
        back out of the box entirely, which is the same as discarding it."""
        if not self.active:
            return None
        if self._stage == "traversable":
            self._stage = "occlusion"
            self._occlusion = None
            self._notify()
            self._render()
            return "break"
        self._cancel()
        return "break"

    def _notify(self) -> None:
        if self._on_change is not None:
            self._on_change(self._occlusion, None)

    # -- rendering -------------------------------------------------------------

    def _render(self) -> None:
        for child in self._options.winfo_children():
            child.destroy()
        if self._stage == "occlusion":
            self._title.configure(text=f"{self._cls} box - occlusion?  (tints the LEFT half)")
            keys, colors = OCCLUSION_KEYS, OCCLUSION_COLORS
            default = (f"{DEFAULT_OCCLUSION} + {DEFAULT_TRAVERSABLE}"
                       if self._wants_traverse else DEFAULT_OCCLUSION)
        else:
            self._title.configure(
                text=f"{self._cls} box - occlusion: {self._occlusion} - "
                     f"traversable?  (tints the RIGHT half)")
            keys, colors = TRAVERSE_KEYS, TRAVERSE_COLORS
            default = DEFAULT_TRAVERSABLE
        for key, value in keys.items():
            tk.Label(self._options, text=f"[{key}] {value}", font=("monospace", 10),
                     fg=colors[value], bg=_PANEL).pack(side="left", padx=(0, 10))
        self._hint.configure(text=f"Enter = {default}     Esc = discard this box")
