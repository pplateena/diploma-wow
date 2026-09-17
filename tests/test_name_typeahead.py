"""Type-to-search in the pick-a-name comboboxes (2026-09-16).

The operator types `stal` and the dropdown offers the two stalom courses
instead of all thirty. Two halves, tested apart:

- **the rule** (`filter_names`) is a pure function over strings and is tested
  directly, with no Tk at all - that is where every behaviour that matters
  lives, and it has to be covered on a machine with no display;
- **the wiring** needs real widgets and gets the shared withdrawn root,
  skipped where there is no display.

`event_generate` is used only where it dispatches on an unmapped widget:
virtual events (`<<ComboboxSelected>>`) and `<FocusIn>` do, plain key events
do not (the same harness property `test_live_control_ui` documents). So the
keystroke path is asserted by calling the handler on a real widget and the
`<KeyRelease>` wiring is asserted separately.

The constraint every test here exists to protect: these fields are
`state="normal"` on purpose. A course flown for the first time is not in the
plan yet, so filtering narrows the SUGGESTIONS and never what can be entered.
"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

import pytest

from mountnav.actuation import tk_fields
from mountnav.actuation.tk_fields import (
    _on_typeahead_key, apply_name_filter, bind_name_typeahead, bind_text_editing,
    filter_names, set_name_options,
)

#: A slice of the real atlas course pool, including the collision the naming
#: rule exists for - two courses whose names share `stalom`.
COURSES = [
    "azure_span_sprint",
    "azure_span_stalom",
    "wild_preserve_circuit",
    "wild_preserve_stalom",
    "wingrest_roundabout",
]


# ---------------------------------------------------------------------------
# 1. the matching rule, with no Tk
# ---------------------------------------------------------------------------

def test_a_fragment_offers_the_one_course_that_contains_it():
    assert filter_names(COURSES, "wing") == ["wingrest_roundabout"]


def test_a_fragment_two_courses_share_offers_both():
    assert filter_names(COURSES, "stal") == ["azure_span_stalom",
                                             "wild_preserve_stalom"]


def test_a_fragment_from_the_middle_of_a_word_still_matches():
    """Substring, not prefix: half-remembered names are typed from wherever
    the memory starts."""
    assert filter_names(COURSES, "rest") == ["wingrest_roundabout"]


@pytest.mark.parametrize("query", ["STAL", "Stal", "sTaL"])
def test_the_match_ignores_case(query):
    assert filter_names(COURSES, query) == ["azure_span_stalom",
                                            "wild_preserve_stalom"]


def test_the_candidates_case_is_ignored_too():
    """The plan holds both `bronze_courier` and `Bronze_courier` from before
    the naming rule existed - a query must not have to know which."""
    assert filter_names(["Bronze_Courier"], "bronze") == ["Bronze_Courier"]


@pytest.mark.parametrize("query", ["wild stal", "wild_stal", "stal wild",
                                   "wild  stal", "wild-stal"])
def test_two_words_narrow_across_the_separator(query):
    """The point of the word split: `wild_preserve_stalom` contains neither
    `wild stal` nor `wild_stal` as a literal substring, and the operator does
    not necessarily remember the middle word. Order does not matter either."""
    assert filter_names(COURSES, query) == ["wild_preserve_stalom"]


def test_every_word_has_to_match_not_just_one():
    assert filter_names(COURSES, "wing stal") == []


def test_a_query_matching_nothing_offers_nothing():
    """An empty list, deliberately - not a silent fall back to everything,
    which would read as "your query matched all thirty"."""
    assert filter_names(COURSES, "dragonflight") == []


@pytest.mark.parametrize("query", ["", "   ", "_", " _- "])
def test_an_empty_or_separator_only_query_is_not_a_filter(query):
    """This is what restores the full list when the field is cleared."""
    assert filter_names(COURSES, query) == COURSES


def test_the_offered_order_is_the_pools_own():
    """`section` is offered canonical-first and hand-set values after; the
    filter must not resort it into alphabetical order."""
    pool = ["opt1", "opt2", "full", "aopt9"]
    assert filter_names(pool, "opt") == ["opt1", "opt2", "aopt9"]


def test_non_string_values_are_matched_as_their_text():
    """Tk hands `-values` back as strings whatever went in."""
    assert filter_names([1, 12, 23], "2") == ["12", "23"]


# ---------------------------------------------------------------------------
# 2. the wiring, on real widgets
# ---------------------------------------------------------------------------

def _combo(root, values=COURSES):
    return bind_name_typeahead(ttk.Combobox(root), values)


def test_a_fresh_field_offers_everything(root):
    assert list(_combo(root)["values"]) == COURSES


def test_typing_narrows_the_suggestions(root):
    cb = _combo(root)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    assert list(cb["values"]) == ["azure_span_stalom", "wild_preserve_stalom"]


def test_filtering_never_touches_the_text(root):
    """The field is what gets recorded; the dropdown is only a suggestion."""
    cb = _combo(root)
    cb.insert(0, "wing")
    apply_name_filter(cb)
    assert cb.get() == "wing"


def test_a_query_matching_nothing_leaves_typing_unaffected(root):
    """The first-flight case: a course that is not in the plan yet. The
    suggestion list empties, the text stands, and typing continues."""
    cb = _combo(root)
    cb.insert(0, "sundered")
    apply_name_filter(cb)
    assert list(cb["values"]) == []
    assert cb.get() == "sundered"
    cb.insert("end", "_flats")
    apply_name_filter(cb)
    assert cb.get() == "sundered_flats"


def test_a_name_not_in_the_list_can_still_be_committed(root):
    """What `state="normal"` is for: the variable the app reads carries the
    typed name even though nothing in the pool matched it."""
    var = tk.StringVar()
    cb = bind_name_typeahead(ttk.Combobox(root, textvariable=var), COURSES)
    cb.insert(0, "sundered_flats")
    apply_name_filter(cb)
    assert var.get() == "sundered_flats"
    assert "sundered_flats" not in COURSES


def test_clearing_the_field_restores_the_full_list(root):
    cb = _combo(root)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    cb.delete(0, "end")
    apply_name_filter(cb)
    assert list(cb["values"]) == COURSES


def test_picking_from_the_dropdown_restores_the_full_list(root):
    """Once a name is picked the narrowing has done its job - reopening the
    field should not show the leftovers of the last search."""
    cb = _combo(root)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    cb.event_generate("<<ComboboxSelected>>")
    assert list(cb["values"]) == COURSES


def test_coming_back_to_the_field_restores_the_full_list(root):
    cb = _combo(root)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    cb.event_generate("<FocusIn>")
    assert list(cb["values"]) == COURSES


def test_the_keystroke_handler_is_bound(root):
    """`event_generate` does not deliver plain key events to an unmapped
    widget, so the binding is asserted rather than fired."""
    assert _combo(root).bind("<KeyRelease>")


def test_a_keystroke_filters_through_the_real_handler(root):
    cb = _combo(root)
    cb.insert(0, "wing")
    _on_typeahead_key(_Key(cb, "g"))
    assert list(cb["values"]) == ["wingrest_roundabout"]


@pytest.mark.parametrize("keysym", ["Down", "Up", "Return", "Escape", "Tab",
                                    "Control_L"])
def test_navigating_the_dropdown_does_not_refilter(root, keysym):
    """Arrowing through an open popdown rewrites the entry text as a result
    of the navigation; refiltering on that would rewrite `-values` underneath
    the listbox being navigated."""
    cb = _combo(root)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    narrowed = list(cb["values"])
    cb.delete(0, "end")
    cb.insert(0, "azure_span_stalom")             # what <Down> would leave
    _on_typeahead_key(_Key(cb, keysym))
    assert list(cb["values"]) == narrowed


class _Key:
    """The two attributes `_on_typeahead_key` reads off a Tk event."""

    def __init__(self, widget, keysym):
        self.widget, self.keysym = widget, keysym


def test_the_editing_gestures_survive_the_second_binding(root):
    """Composed, not replaced: a field can carry both, and they are separate
    events so neither displaces the other."""
    cb = bind_name_typeahead(bind_text_editing(ttk.Combobox(root)), COURSES)
    assert cb.bind("<<Paste>>") and cb.bind("<Control-a>") and cb.bind("<Control-u>")
    assert cb.bind("<KeyRelease>")


def test_a_clearing_gesture_re_offers_everything(root):
    """`<Control-u>` breaks out of its own KeyPress binding, but the release
    that follows still reaches the filter."""
    from mountnav.actuation.tk_fields import clear_all

    cb = bind_name_typeahead(bind_text_editing(ttk.Combobox(root)), COURSES)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    clear_all(cb)
    _on_typeahead_key(_Key(cb, "u"))
    assert list(cb["values"]) == COURSES


def test_refreshing_the_pool_replaces_what_the_filter_sees(root):
    """A plain `["values"] = ...` would be undone by the next keystroke,
    which re-filters the pool the widget remembers."""
    cb = _combo(root)
    cb.insert(0, "stal")
    apply_name_filter(cb)
    set_name_options(cb, [*COURSES, "emerald_stalom"])
    assert list(cb["values"]) == [*COURSES, "emerald_stalom"]
    apply_name_filter(cb)
    assert "emerald_stalom" in list(cb["values"])


# ---------------------------------------------------------------------------
# 3. it reaches the fields the operator actually types in
# ---------------------------------------------------------------------------
# A helper nothing calls fixes nothing. The live-control plan row is covered
# in `test_live_control_ui.py`, which owns the fixture that builds that window.

def test_the_recorders_pool_refresh_goes_through_the_helper(root):
    """The real `_refresh_combobox_values`, on a stub carrying real widgets
    (`RecorderApp` itself is never built in tests - it writes to the real
    plan). Refreshing must leave the widget filterable, not reset it to a raw
    list the next keystroke would throw away."""
    from mountnav.recorder.plan import PlanEntry
    from mountnav.recorder.ui import RecorderApp

    class _Stub:
        _refresh_combobox_values = RecorderApp._refresh_combobox_values

    stub = _Stub()
    stub._plan = [
        PlanEntry(course="wingrest_roundabout", mount="dragon",
                  run_hint="g6_wingrest_default_opt1", section="opt1"),
        PlanEntry(course="wild_preserve_stalom", mount="dragon",
                  run_hint="g6_wild_default_opt1", section="opt1"),
    ]
    for name in ("course_combo", "mount_combo", "section_combo"):
        setattr(stub, name, bind_name_typeahead(ttk.Combobox(root), ()))
    stub._refresh_combobox_values()

    assert "wingrest_roundabout" in list(stub.course_combo["values"])
    stub.course_combo.insert(0, "stal")
    apply_name_filter(stub.course_combo)
    assert list(stub.course_combo["values"]) == ["wild_preserve_stalom"]


# ---------------------------------------------------------------------------
# 4. searching inside an OPEN dropdown
# ---------------------------------------------------------------------------
# Filtering `-values` is invisible to a posted listbox, and a posted listbox
# has the keyboard focus - so without this, opening the dropdown was the one
# state in which type-to-search did nothing at all.
#
# Split the same way as the rest of the file: the decision logic runs against
# a faked-open popdown and needs no window, and one test posts a real one so
# the ttk calls underneath are covered rather than assumed.

@pytest.fixture
def opened(monkeypatch):
    """Report every popdown as open, and record what would be done to it.

    Nothing is mapped, so these run anywhere the rest of the suite does.
    `_post` and `_unpost` are patched at module level for the same reason
    `popdown_is_open` is: the real ones need a window on a screen.
    """
    calls = []
    monkeypatch.setattr(tk_fields, "popdown_is_open", lambda w: calls != ["unpost"])
    monkeypatch.setattr(tk_fields, "_repost_open_popdown",
                        lambda w: calls.append("repost"))
    monkeypatch.setattr(tk_fields, "_unpost", lambda w: calls.append("unpost"))
    monkeypatch.setattr(tk_fields, "_post", lambda w: calls.append("post"))
    return calls


def test_typing_redraws_the_open_list(root, opened):
    cb = _combo(root)
    cb.set("stal")
    apply_name_filter(cb)
    assert list(cb["values"]) == ["azure_span_stalom", "wild_preserve_stalom"]
    assert opened == ["repost"], "an open listbox has to be reconfigured to change"


def test_a_query_matching_nothing_closes_the_open_list(root, opened):
    """A zero-row listbox is window furniture, not an answer."""
    cb = _combo(root)
    cb.set("zzz")
    apply_name_filter(cb)
    assert opened == ["unpost"]


def test_the_typed_text_survives_that_close(root, opened):
    """These fields take names that are not in the pool yet, so a query that
    matches nothing is still a legal value - closing must not eat it."""
    cb = _combo(root)
    cb.set("emberflow_second_pass")
    apply_name_filter(cb)
    assert cb.get() == "emberflow_second_pass"


def test_matches_coming_back_re_open_the_list(root, opened):
    """The close is not a one-way door: backspacing re-offers the dropdown."""
    cb = _combo(root)
    cb.set("zzz")
    apply_name_filter(cb)
    assert opened == ["unpost"]
    cb.set("stal")
    apply_name_filter(cb)
    assert opened == ["unpost", "post"]


def test_a_dropdown_the_operator_closed_stays_closed(root, monkeypatch):
    """Only a close this module performed is undone by it. Typing into a
    field whose dropdown was never open must not make one appear."""
    calls = []
    monkeypatch.setattr(tk_fields, "popdown_is_open", lambda w: False)
    monkeypatch.setattr(tk_fields, "_post", lambda w: calls.append("post"))
    cb = _combo(root)
    cb.set("stal")
    apply_name_filter(cb)
    assert calls == []
    assert list(cb["values"]) == ["azure_span_stalom", "wild_preserve_stalom"]


def test_taking_focus_back_does_not_restore_the_full_pool(root, opened):
    """Closing the list puts focus in the entry, and <FocusIn> normally
    re-offers everything - which would wipe the query mid-search."""
    cb = _combo(root)
    cb.set("zzz")
    apply_name_filter(cb)
    assert cb._mountnav_skip_focus_restore is True

    tk_fields._on_typeahead_focus_in(_Key(cb, "??"))
    assert list(cb["values"]) == [], "the query was wiped by our own focus grab"
    assert cb._mountnav_skip_focus_restore is False, "the skip must be one-shot"

    # ...and a later, genuine return to the field still re-offers everything.
    tk_fields._on_typeahead_focus_in(_Key(cb, "??"))
    assert list(cb["values"]) == COURSES


# -- the keystroke forwarding ------------------------------------------------

@pytest.mark.parametrize("keysym", sorted(tk_fields._POPDOWN_PASSTHROUGH))
def test_the_listbox_keeps_its_own_navigation_keys(root, keysym):
    """Moving the highlight, committing and cancelling belong to ttk. `None`
    lets its class binding run; `"break"` would swallow it."""
    cb = _combo(root)
    assert tk_fields.popdown_key(cb, keysym, "", 0) is None


@pytest.mark.parametrize("state", [0x0004, 0x0008])
def test_a_modified_key_is_a_command_not_a_search(root, state):
    """Ctrl+U and Ctrl+A have to reach `bind_text_editing`."""
    cb = _combo(root)
    assert tk_fields.popdown_key(cb, "u", "\x15", state) is None
    assert cb.get() == ""


def test_a_printable_key_lands_in_the_entry(root, opened):
    cb = _combo(root)
    for ch in "stal":
        assert tk_fields.popdown_key(cb, ch, ch, 0) == "break"
    assert cb.get() == "stal"
    assert list(cb["values"]) == ["azure_span_stalom", "wild_preserve_stalom"]


def test_backspace_widens_the_search(root, opened):
    cb = _combo(root)
    cb.set("stalo")
    assert tk_fields.popdown_key(cb, "BackSpace", "\x08", 0) == "break"
    assert cb.get() == "stal"


def test_backspace_on_an_empty_field_is_consumed_and_harmless(root, opened):
    cb = _combo(root)
    assert tk_fields.popdown_key(cb, "BackSpace", "\x08", 0) == "break"
    assert cb.get() == ""


def test_a_bare_modifier_keypress_is_not_a_search(root, opened):
    """Holding Shift to type a capital sends its own KeyPress first, with an
    empty `%A`. Appending that would filter on nothing and flicker the list."""
    cb = _combo(root)
    assert tk_fields.popdown_key(cb, "Shift_L", "", 0) is None
    assert cb.get() == ""


def test_a_non_printable_char_is_not_a_search(root, opened):
    cb = _combo(root)
    assert tk_fields.popdown_key(cb, "F5", "", 0) is None
    assert tk_fields.popdown_key(cb, "space", " ", 0) == "break"
    assert cb.get() == " "


# -- the real thing ----------------------------------------------------------

@pytest.mark.skipif(
    not os.environ.get("MOUNTNAV_TK_POPDOWN_TEST"),
    reason="posts a real popdown, which takes a DISPLAY-WIDE input grab "
           "(ttk::combobox::MapPopdown -> ttk::globalGrab). Run it with "
           "MOUNTNAV_TK_POPDOWN_TEST=1, and never while a flight is being "
           "recorded - it steals the keyboard and mouse from the game.",
)
def test_a_real_posted_dropdown_narrows_as_it_is_typed_into(root):
    """One end-to-end pass over ttk's own machinery: post the listbox, send
    real key events to it, and read back the rows it is displaying.

    This is the test that would catch ttk renaming `ConfigureListbox`, moving
    the listbox out of `.popdown.f.l`, or dropping the `<Map>` focus grab -
    none of which the faked-open tests above can see.

    **Opt-in, and off by default.** Posting a ttk popdown calls
    `ttk::globalGrab`: for as long as the list is up, every keystroke and
    mouse event on the display belongs to this process. In a suite that runs
    on every commit, during recording sessions, on the same machine the game
    is being flown on, that is not a test - it is an input outage. Measured
    2026-09-16: six DAgger runs were recorded while popdown windows of mine
    were up, and while every one of them came out structurally clean, the
    operator lost control of the game several times.
    """
    cb = _combo(root)
    cb.pack()                    # PlacePopdown sizes the list from the field
    root.deiconify()
    root.update_idletasks()
    listbox = f"{cb}.popdown.f.l"
    try:
        tk_fields._post(cb)
        for _ in range(4):
            root.update()
        if not tk_fields.popdown_is_open(cb):
            pytest.skip("the window manager did not map the popdown")

        assert root.tk.call("bind", listbox, "<KeyPress>").strip(), \
            "-postcommand did not install the search binding"
        for ch in "stal":
            root.tk.call("event", "generate", listbox, f"<KeyPress-{ch}>")
        for _ in range(4):
            root.update()

        assert cb.get() == "stal"
        rows = [root.tk.call(listbox, "get", i)
                for i in range(int(root.tk.call(listbox, "index", "end")))]
        assert rows == ["azure_span_stalom", "wild_preserve_stalom"]
        assert int(root.tk.call(listbox, "cget", "-height")) == 2
    finally:
        tk_fields._unpost(cb)
        root.withdraw()
