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

`bind_name_typeahead` (2026-09-16) is the second half of the same problem and
composes with the first: an editable `ttk.Combobox` offering 30-odd course or
mount names makes the operator scroll a list to find one they can already
spell. Typing now narrows the SUGGESTIONS; it never narrows what can be
entered, because these fields are `state="normal"` on purpose - a course flown
for the first time is not in the plan yet and still has to be typeable.

**Searching inside an OPEN dropdown** is the rest of it. Filtering `-values`
alone only works while the popdown is shut, for two reasons visible in
`$tk_library/ttk/combobox.tcl`:

- the listbox is filled by `ttk::combobox::ConfigureListbox`, which runs from
  `Post`. Assigning `-values` to a posted combobox changes nothing on screen;
- `bind ComboboxListbox <Map> {focus -force %W}` moves focus to the listbox
  the moment it appears, and `ComboboxListbox` binds only Return, Escape, Tab
  and the motion keys. A printable keystroke lands on the listbox and is
  dropped, so with the list open the operator cannot type at all.

So keys are forwarded from the listbox back into the entry and the posted
listbox is reconfigured in place, which is what every other combobox on the
desktop does. Reconfiguring calls ttk's own `ConfigureListbox` and
`PlacePopdown` rather than reimplementing them, so selection, height,
scrollbar visibility and the above/below-the-field placement stay ttk's
business and keep working if ttk changes them.
"""
from __future__ import annotations

import re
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


# ---------------------------------------------------------------------------
# type-to-search in a pick-a-name combobox
# ---------------------------------------------------------------------------

#: Query and candidate are both cut on these before matching, so a typed `_`
#: or `-` is a word break rather than a literal that has to line up. The names
#: this runs against are `_`-joined (`wild_preserve_stalom`,
#: `azure_span_sprint`), so without it the operator has to know which word
#: comes first: `stal` would find the course but `preserve stal` would not.
_WORD_BREAK = re.compile(r"[\s_\-]+")


def filter_names(values, query: str) -> list[str]:
    """The suggestions of `values` that `query` describes, in `values`' order.

    The rule is **every query word appears somewhere in the candidate**,
    case-insensitively, as a substring and in any order:

    - `wing` -> `wingrest_roundabout`
    - `stal` -> `azure_span_stalom`, `wild_preserve_stalom`
    - `wild stal` -> `wild_preserve_stalom` only

    A one-word query is therefore exactly a case-insensitive substring match,
    which is what a half-remembered name is typed as. The word split is what
    the extra rule buys: a name is `_`-joined and the operator does not
    necessarily remember it left to right, so `preserve stal` and
    `preserve_stal` both have to work where a literal substring match on
    either finds nothing at all.

    An empty query - or one that is nothing but separators - is not a filter
    and returns everything, which is how clearing the field restores the full
    list. **A query that matches nothing returns an empty list, not the full
    one.** The caller only ever narrows a suggestion list with this; what can
    be typed into the field is never narrowed, so an honest "no name here
    looks like that" costs nothing and pretending otherwise would hide it.
    """
    tokens = [t for t in _WORD_BREAK.split(query.casefold()) if t]
    if not tokens:
        return [str(v) for v in values]
    return [str(v) for v in values
            if all(t in str(v).casefold() for t in tokens)]


#: Keysyms whose `<KeyRelease>` must NOT re-filter. Up/Down drive the popdown
#: (`<Down>` is how an editable combobox is opened from the keyboard) and
#: Return commits from it - all three change the entry text as a *result* of
#: navigating, so re-filtering on them would rewrite `-values` underneath an
#: open listbox. The rest neither change the text nor could usefully filter.
_NAV_KEYSYMS = frozenset({
    "Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next",
    "Return", "KP_Enter", "Escape", "Tab", "ISO_Left_Tab",
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
    "Meta_L", "Meta_R", "Super_L", "Super_R", "Caps_Lock",
})


#: X11 modifier bits for Control and Alt on a `<KeyPress>`'s `%s`. A key held
#: with either is a command, not a search: Ctrl+U and Ctrl+A have to reach
#: `bind_text_editing`, and swallowing them here would make the open dropdown
#: the one place in the app where those gestures silently do nothing.
_CTRL_MASK, _ALT_MASK = 0x0004, 0x0008

#: Keysyms an open popdown keeps for itself. These are ttk's own
#: `ComboboxListbox` bindings - moving the highlight, committing, cancelling,
#: leaving - and forwarding them into the entry would break navigating a list
#: the operator can see, which is the whole point of having opened it.
_POPDOWN_PASSTHROUGH = frozenset({
    "Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next",
    "Return", "KP_Enter", "Escape", "Tab", "ISO_Left_Tab",
})


def _typeahead_options(widget) -> tuple[str, ...]:
    return getattr(widget, "_mountnav_name_options", ())


def _popdown_path(widget) -> str:
    """ttk names the popdown toplevel `<combobox>.popdown`, and its listbox
    `<combobox>.popdown.f.l`. Built lazily by `PopdownWindow`, so neither
    exists until the field has been opened once."""
    return f"{widget}.popdown"


def _exists(widget, path: str) -> bool:
    try:
        return bool(widget.tk.getboolean(widget.tk.call("winfo", "exists", path)))
    except tk.TclError:
        return False


def popdown_is_open(widget) -> bool:
    """Is this combobox's dropdown posted right now?

    `winfo ismapped` and not a flag of our own: the popdown is withdrawn by
    ttk from half a dozen places (Escape, a click outside, committing, losing
    the grab), and a flag would have to be right about every one of them.
    """
    path = _popdown_path(widget)
    if not _exists(widget, path):
        return False
    try:
        return bool(widget.tk.getboolean(widget.tk.call("winfo", "ismapped", path)))
    except tk.TclError:
        return False


def _post(widget) -> None:
    """Open the dropdown, exactly as `<Down>` and the arrow button do."""
    widget.tk.call("ttk::combobox::Post", widget)


def _unpost(widget) -> None:
    widget.tk.call("ttk::combobox::Unpost", widget)


def _repost_open_popdown(widget) -> None:
    """Redraw a posted listbox from the widget's current `-values`.

    The two calls are the tail of ttk's own `Post`, in its order:
    `ConfigureListbox` refills the list and recomputes its height and
    scrollbar, then `PlacePopdown` re-sizes and re-places the toplevel around
    it. The `update idletasks` between them is not optional - `PlacePopdown`
    reads `winfo reqheight` to decide whether the list goes above or below the
    field, and without it that is the height the list had before filtering.
    """
    widget.tk.call("ttk::combobox::ConfigureListbox", widget)
    widget.tk.call("update", "idletasks")
    widget.tk.call("ttk::combobox::PlacePopdown", widget, _popdown_path(widget))


def set_name_options(widget, values) -> None:
    """Replace the full suggestion list of a typeahead combobox.

    Call this instead of assigning `widget["values"]` once a widget has
    `bind_name_typeahead` on it: the widget's own `-values` is whatever the
    last keystroke filtered it down to, so a plain assignment would be
    forgotten by the next one. Shows the full list immediately - refreshing
    the pool is not the operator typing, and re-applying a stale filter to a
    field that already holds a committed value would narrow it to that value.
    """
    widget._mountnav_name_options = tuple(str(v) for v in values)
    widget["values"] = list(widget._mountnav_name_options)


def apply_name_filter(widget) -> None:
    """Narrow the widget's suggestions to what its current text describes.

    Also keeps an OPEN dropdown showing those suggestions and nothing else,
    which is three cases rather than one:

    - **open, with matches**: redraw it in place.
    - **open, with none**: close it and put focus back in the entry. A list
      box of zero rows is a sliver of window furniture that reads as a glitch
      rather than as an answer; the dropdown going away as the query stops
      matching is what the rest of the desktop does, and the typed text stays
      put because these fields accept names that are not in the pool yet.
    - **closed because we just did that, and matches are back**: re-open it.
      Without this, one character too many would shut the dropdown for good
      and backspacing would not bring it back - a one-way door, and the kind
      of half-working that is worse than not filtering at all.

    A dropdown the operator closed themselves stays closed: only a close this
    function performed is undone by it.
    """
    matches = filter_names(_typeahead_options(widget), widget.get())
    widget["values"] = matches
    if popdown_is_open(widget):
        if matches:
            _repost_open_popdown(widget)
        else:
            _unpost(widget)
            widget._mountnav_popdown_autoclosed = True
            # Focus is on the listbox that just went away. Take it back
            # without letting <FocusIn> restore the full pool underneath the
            # query the operator is still typing.
            widget._mountnav_skip_focus_restore = True
            widget.focus_set()
    elif matches and getattr(widget, "_mountnav_popdown_autoclosed", False):
        widget._mountnav_popdown_autoclosed = False
        _post(widget)


def _on_typeahead_key(event) -> None:
    if event.keysym in _NAV_KEYSYMS:
        return
    apply_name_filter(event.widget)


def popdown_key(widget, keysym: str, char: str, state) -> str | None:
    """One keystroke that landed on the open listbox, applied to the entry.

    Returns `"break"` when it was consumed, `None` to let ttk's own
    `ComboboxListbox` binding run. Editing the entry rather than keeping a
    separate query buffer is what makes the search survive the dropdown
    closing: the text is already where the operator would have typed it, so
    the entry-level `<KeyRelease>` filter and this one are the same search.

    Takes the three `bind` substitutions as plain strings rather than an
    `Event`, because the listbox is a Tcl-created widget with no Python
    object behind it - `event.widget` would be its path name.
    """
    if keysym in _POPDOWN_PASSTHROUGH:
        return None
    try:
        mods = int(state)
    except (TypeError, ValueError):
        mods = 0
    if mods & (_CTRL_MASK | _ALT_MASK):
        return None

    text = widget.get()
    if keysym == "BackSpace":
        if not text:
            return "break"
        widget.set(text[:-1])
    elif len(char) == 1 and char.isprintable():
        widget.set(text + char)
    else:
        return None                 # a bare modifier, a function key, a dead key
    widget.icursor("end")
    apply_name_filter(widget)
    return "break"


def _install_popdown_search(widget) -> None:
    """Bind `popdown_key` to this combobox's listbox, once it exists.

    An instance binding, so it runs before the `ComboboxListbox` class
    bindings and can decline a key by returning `None` instead of having to
    reimplement what ttk does with it. The Tcl wrapper is needed because
    returning the string `"break"` from a command does not break a binding -
    only the `break` command does.
    """
    if getattr(widget, "_mountnav_popdown_bound", False):
        return
    listbox = f"{_popdown_path(widget)}.f.l"
    if not _exists(widget, listbox):
        return                      # aqua has a menu, not a listbox; X11 only
    cmd = widget._register(lambda k, a, s: popdown_key(widget, k, a, s))
    widget.tk.call("bind", listbox, "<KeyPress>",
                   f'if {{[{cmd} %K %A %s] eq "break"}} {{ break }}')
    widget._mountnav_popdown_bound = True


def _arm_popdown_search(widget, prior: str) -> None:
    """`-postcommand`: runs at the top of every `Post`.

    The popdown is built *by* `Post`, below this, so the binding is installed
    from an idle callback - by then the window exists and is mapped. Any
    `-postcommand` the call site had set runs first and unchanged.
    """
    if prior:
        widget.tk.eval(prior)
    widget._mountnav_popdown_autoclosed = False
    widget.after_idle(lambda: _install_popdown_search(widget))


def _on_typeahead_focus_in(event) -> None:
    widget = event.widget
    if getattr(widget, "_mountnav_skip_focus_restore", False):
        widget._mountnav_skip_focus_restore = False
        return                      # we took focus back mid-search; see above
    set_name_options(widget, _typeahead_options(widget))


def bind_name_typeahead(widget, values=None):
    """Make typing in an editable `ttk.Combobox` narrow its dropdown.

    Composes with `bind_text_editing` rather than replacing it - these are
    separate events, so a field can have either or both. The gestures that
    edit text in bulk keep working *and* filter: `<Control-u>` and `<<Paste>>`
    break out of their own KeyPress binding, but the KeyRelease that follows
    still reaches this one, so a cleared field re-offers everything and a
    pasted name filters like a typed one.

    The dropdown searches too, and takes a `-postcommand` to arrange it: the
    popdown listbox does not exist until the first `Post` builds it, so the
    key forwarding is installed from an idle callback the first time the
    field is opened. A `-postcommand` the call site already set is called
    first and kept; none of them set one today, and this keeps that from
    becoming a silent breakage the day one does.

    The full list is restored on `<<ComboboxSelected>>` and on `<FocusIn>` -
    once a name has been picked the narrowing has done its job, and coming
    back to the field later should show the whole pool rather than the
    leftovers of the last search. Bound with `add="+"` so a call site's own
    `<<ComboboxSelected>>` handler is not displaced.

    Returns the widget, so it can wrap a constructor inline.
    """
    set_name_options(widget, values if values is not None else widget["values"])
    widget.bind("<KeyRelease>", _on_typeahead_key, add="+")
    widget.bind("<<ComboboxSelected>>",
                lambda e: set_name_options(e.widget, _typeahead_options(e.widget)),
                add="+")
    widget.bind("<FocusIn>", _on_typeahead_focus_in, add="+")
    prior = str(widget.cget("postcommand") or "")
    widget.configure(postcommand=lambda: _arm_popdown_search(widget, prior))
    return widget
