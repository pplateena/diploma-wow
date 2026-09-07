"""Small, widget-agnostic Tk helpers shared across the viewer's screens -
kept separate from any one screen so `canvas.py` (deliberately dependency-
light) doesn't need to pull them in, and so the fixes below apply
identically everywhere the same underlying Tk behavior bites.
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable

#: The one dark palette every viewer screen already hardcodes its own copy
#: of (picker.py, timeline_screen.py, random_batch_screen.py, ...) - not
#: worth threading a theme object through every call site for, but a
#: widget-agnostic helper like `collapsible_panel` below needs *some*
#: default rather than depending on whichever screen happens to import it.
_BG = "#101014"
_FG_DIM = "#7a7a88"


def repaint_now(widget) -> None:
    """Forces Tk to fully process pending events - paint included - right
    now. `update_idletasks()` only runs pending *geometry-management*
    callbacks, never real X/Wayland Expose events, so a widget that was
    just shown (`pack()` after a `pack_forget()`, e.g. `DetectorConfigPanel
    ._show_fields()` toggling which kind's fields are visible, or a
    collapsible panel's body reappearing) can stay visually unpainted -
    solid black - until something else, e.g. a mouse hover, happens to
    force a redraw of that region (root-caused 2026-08-23, docs/devlog.md -
    first found and fixed in `ViewerApp._fit_to_content`; this is the same
    fix applied at every other pack_forget()/pack() site, since resizing
    the window isn't the only thing that triggers it).

    **No-op while the widget is unmapped** (2026-08-24). An unmapped widget
    has no painted region to be left stale, so the repaint buys nothing - but
    `update()` is a full event-loop pass, measured at ~1s each under XWayland
    on this machine. `TimelineScreen` builds three `DetectorConfigPanel`s, so
    it was paying ~3.1s of its 3.2s construction for repaints of things that
    were not on screen yet."""
    if not widget.winfo_ismapped():
        return
    widget.winfo_toplevel().update()


#: Tk widget classes that own the keyboard while they have focus, by
#: `winfo_class()` name (both the classic and the themed `ttk` spellings).
#: Matched on the class string rather than by `isinstance` so the check can
#: be exercised without building real widgets.
TEXT_INPUT_CLASSES = frozenset({
    "Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox", "Listbox",
})


def text_input_focused(root) -> bool:
    """True when a text-entry widget currently holds the keyboard focus.

    Screens bind single-letter shortcuts on the **toplevel** (`root.bind("n",
    ...)`), and Tk propagates a key event from the focused widget *upward*
    through its ancestors - so a shortcut bound that way fires even while the
    keystroke is being typed into an `Entry`. In `TimelineScreen` that meant
    typing a weights path or a threshold into the side panel silently wrote
    label records: `n` an explicit "no ring visible" negative, `u` an undo,
    `c` a trim mark. Shipped behaviour until 2026-09-08.

    Guard every toplevel-bound letter shortcut with this. Tolerant by
    design - focus queries can raise while a widget is being destroyed, and a
    failed check must not swallow the keystroke."""
    try:
        widget = root.focus_get()
    except Exception:                             # torn-down widget, no display
        return False
    if widget is None:
        return False
    try:
        return widget.winfo_class() in TEXT_INPUT_CLASSES
    except Exception:
        return False


def bind_mousewheel(canvas) -> None:
    """Scrolls `canvas` on the mouse wheel, but only while the pointer is
    actually over it - binds/unbinds globally (`bind_all`) on Enter/Leave
    rather than binding directly on the canvas, which is the standard Tk
    recipe for this: individual child widgets (an Entry, a Label) receive
    wheel events themselves rather than letting them bubble to the
    canvas, so a plain `canvas.bind("<MouseWheel>", ...)` alone would only
    fire when the cursor is over empty canvas space, not over its content.
    Covers `<MouseWheel>` (Windows/Mac-style, `event.delta` in units of
    120) and `<Button-4>`/`<Button-5>` (the X11/Wayland wheel-as-buttons
    convention Linux Tk builds use instead)."""
    def _on_wheel(event) -> None:
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_enter(_event=None) -> None:
        canvas.bind_all("<MouseWheel>", _on_wheel)
        canvas.bind_all("<Button-4>", lambda _e: canvas.yview_scroll(-1, "units"))
        canvas.bind_all("<Button-5>", lambda _e: canvas.yview_scroll(1, "units"))

    def _on_leave(_event=None) -> None:
        canvas.unbind_all("<MouseWheel>")
        canvas.unbind_all("<Button-4>")
        canvas.unbind_all("<Button-5>")

    canvas.bind("<Enter>", _on_enter)
    canvas.bind("<Leave>", _on_leave)


def collapsible_panel(parent, title: str, bg: str = _BG, fg_dim: str = _FG_DIM,
                      initial_open: bool = True,
                      on_toggle: Callable[[bool], None] | None = None) -> tk.Frame:
    """A `tk.LabelFrame`-alike whose header is clickable to collapse/expand
    its body down to just the title (2026-08-23 UI report: "panels are
    taking too much space") - `tk.LabelFrame`'s own title isn't
    interactive, so this builds the header/body split by hand. Shared by
    `TimelineScreen`, `LabelReviewScreen` and `PickerScreen` so every
    screen's panels read and behave identically rather than carrying
    separate copies of this.

    `initial_open` sets the starting state (default expanded, matching the
    original behavior); `on_toggle(is_open)` fires on every click, letting a
    caller persist the panel's open/closed state without this helper
    needing to know anything about preferences storage itself.

    Returns the body frame; pack children into it exactly like the
    `tk.LabelFrame` it replaces."""
    outer = tk.Frame(parent, bg=bg, highlightbackground="#3a3a48", highlightthickness=1)
    outer.pack(fill="x", pady=(0, 8))
    header = tk.Label(outer, text=f"{'▾' if initial_open else '▸'} {title}",
                       font=("monospace", 9, "bold"),
                       fg=fg_dim, bg=bg, anchor="w", cursor="hand2", padx=4, pady=2)
    header.pack(fill="x")
    body = tk.Frame(outer, bg=bg)
    if initial_open:
        body.pack(fill="x")

    def _toggle(_event=None) -> None:
        opening = not body.winfo_ismapped()
        if opening:
            body.pack(fill="x")
            header.configure(text=f"▾ {title}")
            repaint_now(body)  # same pack_forget()/pack() black-box risk as _show_fields()
        else:
            body.pack_forget()
            header.configure(text=f"▸ {title}")
        if on_toggle is not None:
            on_toggle(opening)

    header.bind("<Button-1>", _toggle)
    return body


def release_variables(owner) -> None:
    """Unregister every `tk.Variable` held by `owner` (an object or a dict).

    A `tk.Variable` registers a Tcl variable that survives its widget being
    destroyed, and its traces survive with it. Screens that create one per row
    therefore leak per swap - measured at ~88 variables and ~51 commands each,
    with layout time rising in step (2026-08-24, docs/deprecated/sessions/UI_PERFORMANCE.md).

    Safe to call twice, and safe on a partially-built screen: anything that
    cannot be released is skipped rather than raising during teardown."""
    import tkinter as _tk

    values = owner.values() if isinstance(owner, dict) else vars(owner).values()
    for v in list(values):
        if not isinstance(v, _tk.Variable):
            continue
        try:
            for info in v.trace_info():
                v.trace_remove(*info)
        except Exception:
            pass
        try:
            v._tk.globalunsetvar(v._name)      # what Variable.__del__ does
        except Exception:
            pass
    if isinstance(owner, dict):
        owner.clear()
