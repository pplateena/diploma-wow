"""`mountnav.viewer.frame_list` - targeted labeling sessions (2026-08-26).

The list is written by a separate process, so a malformed entry is a bug in
that generator worth an exact message, and an already-labelled entry is
information worth keeping rather than a frame worth silently dropping.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mountnav.viewer.frame_list import (
    LABELLED, NEW, SKIPPED, annotate, counts, load_frame_list, parse_frame_list,
    unlabelled,
)
from mountnav.viewer.labels_io import CURRENT, SKIP_KEY

EP = "data/episodes/run21"


def _doc(*pairs, name="targeted") -> dict:
    return {"name": name,
            "frames": [{"episode": ep, "frame_idx": i} for ep, i in pairs]}


def test_parses_name_and_order():
    fl = parse_frame_list(_doc((EP, 25), (EP, 4), (EP, 900), name="v2-disagrees"))
    assert fl.name == "v2-disagrees"
    # order is preserved: a generator that sorted by how badly the detector
    # missed is making a statement, and re-sorting would discard it
    assert fl.frames == ((Path(EP), 25), (Path(EP), 4), (Path(EP), 900))
    assert len(fl) == 3


def test_duplicates_collapse_to_the_first_occurrence():
    fl = parse_frame_list(_doc((EP, 5), (EP, 5), (EP, 6)))
    assert fl.frames == ((Path(EP), 5), (Path(EP), 6))


def test_missing_name_falls_back_to_the_hint(tmp_path):
    p = tmp_path / "hard_frames.json"
    p.write_text(json.dumps({"frames": [{"episode": EP, "frame_idx": 1}]}))
    assert load_frame_list(p).name == "hard_frames"


@pytest.mark.parametrize("doc, message", [
    ([], "JSON object"),
    ({"name": "x"}, '"frames"'),
    ({"frames": [3]}, "frames[0]"),
    ({"frames": [{"frame_idx": 1}]}, '"episode"'),
    ({"frames": [{"episode": EP, "frame_idx": "1"}]}, "non-negative int"),
    ({"frames": [{"episode": EP, "frame_idx": -1}]}, "non-negative int"),
    ({"frames": [{"episode": EP, "frame_idx": True}]}, "non-negative int"),
])
def test_malformed_lists_say_exactly_what_is_wrong(doc, message):
    with pytest.raises(ValueError, match=r".*" + message.replace("[", r"\[")):
        parse_frame_list(doc)


def test_bad_json_names_the_file(tmp_path):
    p = tmp_path / "broken.json"
    p.write_text("{not json")
    with pytest.raises(ValueError, match="broken.json"):
        load_frame_list(p)


# --- already-labelled entries ----------------------------------------------

LABELS = [
    {"episode": EP, "frame_idx": 4, "seq": 1, "boxes": [{"bbox": [0, 0, 1, 1],
                                                          "cls": CURRENT}]},
    {"episode": EP, "frame_idx": 6, "seq": 2, "boxes": [], SKIP_KEY: "deferred"},
]


def test_annotate_tags_each_entry_with_its_prior_state():
    fl = parse_frame_list(_doc((EP, 4), (EP, 5), (EP, 6)))
    assert annotate(fl.frames, LABELS) == [
        (Path(EP), 4, LABELLED), (Path(EP), 5, NEW), (Path(EP), 6, SKIPPED)]


def test_an_empty_box_list_still_counts_as_labelled():
    """`boxes: []` is a deliberate "no ring visible" negative, not an
    unanswered frame."""
    labels = [{"episode": EP, "frame_idx": 9, "seq": 1, "boxes": []}]
    assert annotate([(Path(EP), 9)], labels) == [(Path(EP), 9, LABELLED)]


def test_unlabelled_drops_both_labelled_and_skipped():
    fl = parse_frame_list(_doc((EP, 4), (EP, 5), (EP, 6)))
    assert unlabelled(fl.frames, LABELS) == [(Path(EP), 5)]


def test_counts_report_a_list_that_is_mostly_already_done():
    fl = parse_frame_list(_doc((EP, 4), (EP, 5), (EP, 6)))
    assert counts(fl.frames, LABELS) == {NEW: 1, LABELLED: 1, SKIPPED: 1}


def test_matching_is_by_the_exact_stored_episode_string():
    """The label file stores `data/episodes/run21`; a resolved or absolute
    path here would match nothing and report a finished list as untouched."""
    absolute = Path(EP).resolve()
    assert annotate([(absolute, 4)], LABELS) == [(absolute, 4, NEW)]


# --- the app wiring for a targeted session ---------------------------------

def test_show_frame_list_resolves_the_class_prompt_from_prefs(tmp_path, monkeypatch):
    """The `--frames` path used to ignore `skip_traverse` and always open the
    modal class prompt - and since the prompt takes the keyboard, the next
    keypress after accepting a proposal appeared to do nothing (2026-08-26).

    Prefs are monkeypatched at the app's own import site, never the real
    `label_view_prefs.json`."""
    tk = pytest.importorskip("tkinter")
    import mountnav.viewer.app as appmod

    captured = {}

    class StubScreen:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)
            self.frame = None

        def destroy(self):
            pass

    monkeypatch.setattr(appmod, "RandomBatchScreen", StubScreen)
    monkeypatch.setattr(appmod, "load_labels", lambda *_a, **_k: [])
    monkeypatch.setattr(appmod.ViewerApp, "_swap", lambda self, screen: None)

    try:
        app = appmod.ViewerApp.__new__(appmod.ViewerApp)
    except tk.TclError:                              # pragma: no cover
        pytest.skip("no X display")
    app.labels_path = tmp_path / "labels.json"
    app._include_labelled = False
    app._suggest = None
    app.root = None

    fl = parse_frame_list(_doc((EP, 1), (EP, 2)))

    monkeypatch.setattr(appmod, "load_prefs", lambda *_a, **_k: {"skip_traverse": True})
    app.show_frame_list(fl)
    assert captured["ask_classes"] is False

    captured.clear()
    monkeypatch.setattr(appmod, "load_prefs", lambda *_a, **_k: {"skip_traverse": False})
    app.show_frame_list(fl)
    assert captured["ask_classes"] is True


def test_show_frame_list_passes_prior_state_for_every_entry(tmp_path, monkeypatch):
    """Already-answered entries are dropped from the walk but their state
    still travels, so the header can say how much of the list was done."""
    import mountnav.viewer.app as appmod
    pytest.importorskip("tkinter")
    captured = {}

    class StubScreen:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)
            captured["samples"] = args[1] if len(args) > 1 else kwargs.get("samples")
            self.frame = None

        def destroy(self):
            pass

    monkeypatch.setattr(appmod, "RandomBatchScreen", StubScreen)
    monkeypatch.setattr(appmod, "load_labels", lambda *_a, **_k: LABELS)
    monkeypatch.setattr(appmod, "load_prefs", lambda *_a, **_k: {})
    monkeypatch.setattr(appmod.ViewerApp, "_swap", lambda self, screen: None)

    app = appmod.ViewerApp.__new__(appmod.ViewerApp)
    app.labels_path = tmp_path / "labels.json"
    app._include_labelled = False
    app._suggest = None
    app.root = None

    app.show_frame_list(parse_frame_list(_doc((EP, 4), (EP, 5), (EP, 6))))
    assert captured["samples"] == [(Path(EP), 5)]         # 4 labelled, 6 skipped
    assert captured["states"][(EP, 4)] == LABELLED
    assert captured["states"][(EP, 6)] == SKIPPED
