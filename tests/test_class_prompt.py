"""Modal class-prompt state machine (2026-08-23).

The prompt is what guarantees no box lands unclassified, so its two-stage
flow, its `Enter` shortcut, and its refusal to write the wrong axis are
worth pinning. Driven through the real widget with synthetic key events -
the Tk root is never mapped, so nothing appears on screen."""
from __future__ import annotations

import tkinter as tk
from types import SimpleNamespace

import pytest

from mountnav.viewer.class_prompt import ClassPrompt
from mountnav.viewer.labels_io import CURRENT, NEXT


@pytest.fixture
def prompt():
    root = tk.Tk()
    root.withdraw()
    yield ClassPrompt(root, root), root
    root.destroy()


def _key(prompt, keysym):
    """Invoke the handler the prompt bound for `keysym`."""
    event = SimpleNamespace(keysym=keysym)
    if keysym in ("Return",):
        prompt._on_accept_default(event)
    elif keysym.isdigit():
        prompt._on_occlusion_key(event)
    else:
        prompt._on_traverse_key(event)


def test_enter_accepts_the_common_case_in_one_press(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append((o, t)), lambda: got.append("cancel"))
    _key(p, "Return")
    assert got == [("clear", "open")]
    assert not p.active


def test_current_box_asks_both_axes_in_order(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append((o, t)), lambda: None)
    _key(p, "3")                    # solid
    assert p.active and got == []   # still open, waiting on axis B
    _key(p, "w")                    # partial
    assert got == [("solid", "partial")]


def test_next_box_finishes_after_one_axis(prompt):
    """Traversability is never asked for `next` - it isn't observable."""
    p, _root = prompt
    got = []
    p.ask(NEXT, lambda o, t: got.append((o, t)), lambda: None)
    _key(p, "2")                    # soft
    assert got == [("soft", None)]
    assert not p.active


def test_enter_after_choosing_occlusion_defaults_only_the_rest(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append((o, t)), lambda: None)
    _key(p, "4")                    # ring
    _key(p, "Return")
    assert got == [("ring", "open")]


def test_traverse_key_at_the_occlusion_stage_is_ignored(prompt):
    """A mis-press must not write the wrong axis."""
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append((o, t)), lambda: None)
    _key(p, "q")
    assert p.active and got == []


def test_occlusion_key_at_the_traverse_stage_is_ignored(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append((o, t)), lambda: None)
    _key(p, "1")
    _key(p, "5")                    # would be an occlusion value
    assert p.active and got == []


def test_escape_discards_the_box(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append(("done", o, t)), lambda: got.append("cancel"))
    p._cancel()
    assert got == ["cancel"]
    assert not p.active


def test_keys_are_released_when_the_prompt_closes(prompt):
    """The prompt owns the keyboard only while active - otherwise its keys
    would shadow the screen's own bindings."""
    p, root = prompt
    p.ask(CURRENT, lambda o, t: None, lambda: None)
    assert root.bind("1") != ""
    _key(p, "Return")
    assert root.bind("1") == ""


# --- undo inside the prompt (2026-08-23) -----------------------------------

def test_undo_steps_back_from_traversability_to_occlusion(prompt):
    p, _root = prompt
    changes = []
    p.ask(CURRENT, lambda o, t: None, lambda: None, on_change=lambda o, t: changes.append(o))
    _key(p, "3")
    assert p._stage == "traversable"
    p._on_undo()
    assert p._stage == "occlusion"
    assert p.active                    # still classifying, not discarded
    assert changes[-1] is None         # the tint is dropped with the answer


def test_undo_at_the_first_question_discards_the_box(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append("done"), lambda: got.append("cancel"))
    p._on_undo()
    assert got == ["cancel"]
    assert not p.active


def test_undo_then_reanswer_records_the_new_value(prompt):
    p, _root = prompt
    got = []
    p.ask(CURRENT, lambda o, t: got.append((o, t)), lambda: None)
    _key(p, "3")            # solid
    p._on_undo()
    _key(p, "2")            # soft instead
    _key(p, "q")
    assert got == [("soft", "open")]


def test_prompt_restores_a_binding_it_shadowed(prompt):
    """The screens bind `u` for their own undo. A blanket unbind on close
    would delete it for the rest of the session."""
    p, root = prompt
    root.bind("u", lambda _e: None)
    before = root.bind("u")
    p.ask(CURRENT, lambda o, t: None, lambda: None)
    assert root.bind("u") != before          # prompt owns it while active
    _key(p, "Return")
    assert root.bind("u") == before          # and hands it back


def test_on_change_fires_as_answers_come_in(prompt):
    p, _root = prompt
    seen = []
    p.ask(CURRENT, lambda o, t: None, lambda: None, on_change=lambda o, t: seen.append(o))
    _key(p, "5")
    assert seen == ["self"]
