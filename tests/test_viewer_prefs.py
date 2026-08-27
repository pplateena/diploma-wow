"""Sticky label_view form values (2026-08-24)."""
from __future__ import annotations

from mountnav.viewer.prefs import load_prefs, save_prefs


def test_roundtrip(tmp_path):
    p = tmp_path / "prefs.json"
    save_prefs({"n": "40", "mix": {"dirty": 70}}, p)
    assert load_prefs(p) == {"n": "40", "mix": {"dirty": 70}}


def test_missing_file_is_empty_not_an_error(tmp_path):
    assert load_prefs(tmp_path / "nope.json") == {}


def test_malformed_file_is_empty_not_an_error(tmp_path):
    """A preferences file must never be able to stop the labeller opening."""
    p = tmp_path / "prefs.json"
    p.write_text("{not json")
    assert load_prefs(p) == {}
    p.write_text('["a list, not a dict"]')
    assert load_prefs(p) == {}


def test_saving_merges_rather_than_replacing(tmp_path):
    """One screen writing its own keys must not wipe another's."""
    p = tmp_path / "prefs.json"
    save_prefs({"n": "40", "assist": True}, p)
    save_prefs({"n": "10"}, p)
    assert load_prefs(p) == {"n": "10", "assist": True}


def test_unwritable_target_does_not_raise(tmp_path):
    target = tmp_path / "file"
    target.write_text("x")
    save_prefs({"n": "1"}, target / "prefs.json")   # parent is a file
