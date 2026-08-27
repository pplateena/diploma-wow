"""Text fields that behave the way every other application's do (2026-08-26).

Tk's stock `Entry`/`Text` bindings are an X11/emacs inheritance and disagree
with the rest of the desktop in three ways that all cost real time in a live
session, where the same field is retyped dozens of times an evening:

- **Paste does not replace the selection.** Tk's `<<Paste>>` class binding on
  X11 inserts at the insert cursor and leaves the selection alone, so pasting
  over selected text leaves the old text sitting there, still selected, with
  the new text next to it. On Windows and macOS Tk deletes the selection
  first; on X11 it does not, and this app runs on X11/Wayland only. Reported
  by the user after a session of it.
- **Ctrl+A is "go to line start"**, so the universal
  select-all-then-type gesture silently does nothing.
- **Ctrl+U** has no binding at all.

One helper rather than per-widget patches: the app has a text field in the
main form, one in every row of the review dialog, and an editable combobox
per review axis, and a fix applied to whichever one was noticed would leave
the others behaving differently from each other - which is worse than all of
them being wrong in the same way.

`bind_text_editing` works on anything with `delete`/`insert`/`index` taking
Tk index strings: `tk.Entry`, `tk.Text` and `ttk.Combobox` (whose entry IS an
entry) are all covered by the same three bindings, because `sel.first` /
`sel.last` / `insert` mean the same thing in all three.
"""
from __future__ import annotations

import tkinter as tk


def _selection_range(widget) -> tuple[str, str] | None:
    """`(first, last)` of the current selection, or None if there is none.

    Asked of the widget rather than tracked, because a selection can be made
    by mouse, by keyboard or by another binding. `TclError` is how Tk says
    "nothing is selected" for both `Entry` and `Text`; `Entry` additionally
    answers `selection_present()` False, which `Text` does not implement at
    all - so the exception is the one signal common to both.
    """
    try:
        return widget.index("sel.first"), widget.index("sel.last")
    except tk.TclError:
        return None


def _set_insert(widget, index) -> None:
    """Move the insert cursor, whichever kind of widget this is."""
    if isinstance(widget, tk.Text):
        widget.mark_set("insert", index)
    else:
        widget.icursor(index)


def paste_over_selection(widget) -> str:
    """Replace the selection with the clipboard, or insert at the cursor.

    The cursor is moved to where the selection started before inserting.
    Deleting a selection does NOT move the insert cursor to the gap, and a
    selection made by Ctrl+A or by `select_range` leaves it at the end - so
    pasting at the untouched cursor drops the new text after the remains of
    the old line instead of where the selection was. It happens to look right
    when the selection was dragged with the mouse, which is exactly the kind
    of bug that survives a manual check.

    Returns `"break"` unconditionally so Tk's own `<<Paste>>` class binding
    never also runs - letting it through after deleting the selection would
    depend on binding order and on the class binding's insert-point
    behaviour, and doing the whole edit here is what makes it identical on
    every widget type.
    """
    try:
        text = widget.clipboard_get()
    except tk.TclError:
        return "break"          # empty or non-text clipboard: paste nothing
    span = _selection_range(widget)
    if span is not None:
        widget.delete(*span)
        _set_insert(widget, span[0])
    widget.insert("insert", text)
    return "break"


def select_all(widget) -> str:
    """Select everything and put the cursor at the end."""
    if isinstance(widget, tk.Text):
        widget.tag_add("sel", "1.0", "end-1c")
        widget.mark_set("insert", "end-1c")
    else:
        widget.select_range(0, "end")
        widget.icursor("end")
    return "break"


def clear_all(widget) -> str:
    widget.delete("1.0", "end") if isinstance(widget, tk.Text) else widget.delete(0, "end")
    return "break"


def bind_text_editing(widget):
    """Give one widget the editing gestures the rest of the desktop has.

    Idempotent and safe to call on any text-bearing widget; returns the
    widget so it can be used inline at construction.
    """
    widget.bind("<<Paste>>", lambda e: paste_over_selection(e.widget))
    widget.bind("<Control-a>", lambda e: select_all(e.widget))
    widget.bind("<Control-A>", lambda e: select_all(e.widget))
    widget.bind("<Control-u>", lambda e: clear_all(e.widget))
    return widget
