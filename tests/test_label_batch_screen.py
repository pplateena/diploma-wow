"""The labeling screen's verdict keys, driven through the real widget
(2026-08-26).

Three things reported from a live labelling session, all pinned here:

1. `v` (accept all v2 suggestions) appeared to do nothing. Two causes - it
   silently no-opped when there was nothing to accept, and on the
   `--frames` path it opened a class prompt the user had turned off, which
   then swallowed every following keypress.
2. Manual labelling has to allow one box PER CLASS, two boxes to a frame.
3. `skip` must survive whatever changes the above - `n` ("no rings here")
   is real training evidence and `s` ("not answering") is excluded, and
   conflating them is the worst label in the set.

Driven through the real screen with a withdrawn Tk root, following
`test_class_prompt.py` - nothing appears on screen. The episode is faked at
the `read_episode` boundary so no frames.bin is touched.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from mountnav.viewer import random_batch_screen as rbs
from mountnav.viewer.random_batch_screen import _box_class, _box_corners
from mountnav.viewer.labels_io import CURRENT, NEXT, is_skipped, load_labels
from mountnav.viewer.suggestions import DEFAULT_VARIANT, SuggestionSource

tk = pytest.importorskip("tkinter")

#: Set to skip everything that touches a real display. These tests build only
#: withdrawn windows, but "withdrawn" is a promise about this code and not
#: about Tk, and the suite gets run while the user is labelling - one stray
#: window over the frame being labelled is worth an env var.


@dataclass(frozen=True)
class FakeTick:
    seq: int
    t_tick: float = 0.0
    telem: object = None


TICKS = [FakeTick(100), FakeTick(103)]


class FakeEvent:
    def __init__(self, x: int, y: int) -> None:
        self.x, self.y = x, y


# `root` - a withdrawn top-level window, one per test - comes from
# `tests/conftest.py`, which shares one Tcl interpreter across the session
# and honours `MOUNTNAV_NO_GUI_TESTS`.


@pytest.fixture
def episode(monkeypatch):
    frames = np.zeros((2, 64, 96, 3), dtype=np.uint8)
    monkeypatch.setattr(rbs, "read_episode", lambda _p: ({}, frames, TICKS))
    return Path("data/episodes/fake_run")


def _cache(tmp_path: Path, classes: list[dict], seq: int = 100) -> SuggestionSource:
    d = tmp_path / "hybrid" / DEFAULT_VARIANT / "fake_run"
    d.mkdir(parents=True)
    (d / "detections.jsonl").write_text(
        json.dumps({"seq": seq, "t_capture": 1.0, "classes": classes}) + "\n")
    return SuggestionSource.for_stage("hybrid", root=tmp_path)


def _block(cls: str, uv=(0.0, 0.0), extent=(0.2, 0.2), conf=0.5) -> dict:
    return {"cls": cls, "uv": list(uv), "extent": list(extent),
            "confidence": conf, "present": True}


def _screen(root, episode, tmp_path, source=None, ask_classes=False):
    return rbs.RandomBatchScreen(
        root, [(episode, 0), (episode, 1)], tmp_path / "labels.json",
        on_back=lambda: None, ask_classes=ask_classes, suggest_source=source)


def _boxes(tmp_path):
    labels = load_labels(tmp_path / "labels.json")
    return labels[0]["boxes"] if labels else []


# --- one proposal at a time, decided with a / f / d -------------------------

def test_only_one_proposal_is_offered_at_a_time(root, episode, tmp_path):
    """A frame proposing both classes is two sequential decisions. Showing
    both at once made "which one does this keypress apply to" unanswerable."""
    src = _cache(tmp_path, [_block(CURRENT, (0.4, -0.2)), _block(NEXT, (-0.1, -0.3))])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    assert len(scr._queue) == 2
    assert scr._pending is not None
    assert _box_class(scr._pending) == CURRENT          # first in, first decided
    # exactly one dashed box on the canvas, never both
    assert len(scr.canvas._suggestion_boxes) == 1


def test_a_accepts_the_pending_proposal_and_the_next_one_appears(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT, (0.4, -0.2)), _block(NEXT, (-0.1, -0.3))])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._decide_proposal("accept")
    root.update()
    assert [b["cls"] for b in _boxes(tmp_path)] == [CURRENT]
    # the second proposal is now the pending one
    assert _box_class(scr._pending) == NEXT
    scr._decide_proposal("accept")
    root.update()
    assert sorted(b["cls"] for b in _boxes(tmp_path)) == [CURRENT, NEXT]
    assert scr._pending is None


def test_f_flips_the_class_and_keeps_the_box_exactly(root, episode, tmp_path):
    """The geometry is what a detector can answer; the class is what it gets
    wrong - so a flip must move nothing."""
    src = _cache(tmp_path, [_block(CURRENT, (0.4, -0.2), (0.2, 0.4))])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    proposed = _box_corners(scr._pending)
    scr._decide_proposal("flip")
    root.update()
    saved = _boxes(tmp_path)
    assert [b["cls"] for b in saved] == [NEXT]          # flipped from current
    assert saved[0]["bbox"] == pytest.approx(proposed)  # position untouched


def test_d_declines_without_saving_and_moves_on(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT), _block(NEXT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._decide_proposal("decline")
    root.update()
    assert _boxes(tmp_path) == []                      # nothing written
    assert _box_class(scr._pending) == NEXT
    scr._decide_proposal("decline")
    root.update()
    assert scr._pending is None and _boxes(tmp_path) == []


def test_x_dismisses_the_rest_and_does_not_re_offer_them(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT), _block(NEXT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._decide_proposal("dismiss")
    root.update()
    assert scr._pending is None and _boxes(tmp_path) == []
    scr._render()                                       # a revisit must not re-arm
    root.update()
    assert scr._pending is None


def test_b_is_the_same_dismissal_as_x(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._on_key_reject_suggestions()
    root.update()
    assert scr._pending is None and _boxes(tmp_path) == []


# --- drawing by hand over a live proposal ----------------------------------

def _click(scr, root, cls, x, y):
    scr.canvas._scale, scr.canvas._offset = 1.0, (0, 0)
    scr._on_click(FakeEvent(x, y), cls)
    root.update()


def test_first_click_does_not_swap_the_proposal_mid_drag(root, episode, tmp_path):
    """The second corner is aimed relative to what is on screen; moving the
    reference between the two clicks is the disorienting part."""
    src = _cache(tmp_path, [_block(CURRENT, (0.4, -0.2)), _block(NEXT, (-0.1, -0.3))])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    first = scr._pending
    _click(scr, root, CURRENT, 10, 10)                  # drag in flight
    assert scr._decline_after_draw is True              # decision recorded...
    assert scr._pending is first                        # ...but NOT applied yet
    assert len(scr.canvas._suggestion_boxes) == 1


def test_finishing_the_hand_drawn_box_declines_that_proposal_only(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT, (0.4, -0.2)), _block(NEXT, (-0.1, -0.3))])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    _click(scr, root, CURRENT, 10, 10)
    _click(scr, root, CURRENT, 30, 30)                  # box committed
    saved = _boxes(tmp_path)
    assert [b["cls"] for b in saved] == [CURRENT]       # the hand-drawn one
    assert scr._decline_after_draw is False
    # the declined proposal is gone and the NEXT one is now up - the rest of
    # the queue survives, only the one drawn over was answered
    assert _box_class(scr._pending) == NEXT


def test_hand_drawing_over_the_last_proposal_leaves_none_pending(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    _click(scr, root, NEXT, 10, 10)
    _click(scr, root, NEXT, 30, 30)
    assert [b["cls"] for b in _boxes(tmp_path)] == [NEXT]
    assert scr._pending is None


# --- `v` bulk accept, and no key is ever a silent no-op ---------------------

def test_v_accepts_every_remaining_proposal(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT, (0.4, -0.2)), _block(NEXT, (-0.1, -0.3))])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._on_key_accept_suggestions()
    root.update()
    assert sorted(b["cls"] for b in _boxes(tmp_path)) == [CURRENT, NEXT]
    assert "accepted 2" in scr.status.cget("text")


@pytest.mark.parametrize("action", ["accept", "flip", "decline"])
def test_proposal_keys_say_why_when_there_is_nothing_to_act_on(root, episode, tmp_path,
                                                                action):
    """A missing or misspelled --v2-variant used to leave a dead key, which
    is indistinguishable from a broken keybinding."""
    scr = _screen(root, episode, tmp_path, SuggestionSource(None, "no v2 detection cache"))
    root.update()
    scr._decide_proposal(action)
    root.update()
    assert f"nothing to {action}" in scr.status.cget("text")
    assert "cache" in scr.status.cget("text")
    assert _boxes(tmp_path) == []


def test_v_with_no_cache_at_all_explains_itself(root, episode, tmp_path):
    scr = _screen(root, episode, tmp_path, SuggestionSource(None, "no v2 detection cache"))
    root.update()
    scr._on_key_accept_suggestions()
    root.update()
    assert "nothing to accept" in scr.status.cget("text")
    assert load_labels(tmp_path / "labels.json") == []


def test_when_the_detector_proposed_nothing_here_the_reason_says_so(root, episode, tmp_path):
    """The default variant declines on exactly the frames a targeted list
    collects, so "no proposal" is the common case, not an error."""
    src = _cache(tmp_path, [{"cls": CURRENT, "uv": None, "extent": None,
                             "confidence": 0.0, "present": False}])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._decide_proposal("accept")
    root.update()
    assert "proposed nothing" in scr.status.cget("text")


def test_a_frame_whose_class_is_already_labelled_is_not_re_offered(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._decide_proposal("accept")
    root.update()
    scr._suggest_frame = None            # force a re-arm, as a revisit would
    scr._render()
    root.update()
    assert scr._pending is None


def test_the_notice_does_not_leak_onto_the_next_frame(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._decide_proposal("accept")
    root.update()
    scr._notice = "something about frame 0"
    scr._on_key_advance()
    root.update()
    assert scr.idx == 1 and scr._notice == ""


# --- one box per class, drawn by hand (survives the rework) ----------------

def _draw(scr, root, cls, x0, y0, x1, y1):
    """Two clicks with the button that means `cls` - the real gesture.

    The 1:1 transform is re-applied per gesture because saving a box
    re-renders the frame, and a real render recomputes scale/offset from
    the canvas geometry."""
    _click(scr, root, cls, x0, y0)
    _click(scr, root, cls, x1, y1)


def test_a_frame_holds_one_current_and_one_next(root, episode, tmp_path):
    scr = _screen(root, episode, tmp_path)
    root.update()
    _draw(scr, root, CURRENT, 10, 10, 30, 30)
    _draw(scr, root, NEXT, 40, 20, 60, 40)
    assert sorted(b["cls"] for b in _boxes(tmp_path)) == [CURRENT, NEXT]


def test_redrawing_a_class_corrects_it_instead_of_stacking(root, episode, tmp_path):
    """Reported live: a second `next` box appended rather than replacing, so
    a mis-drawn one could only be removed by undoing."""
    scr = _screen(root, episode, tmp_path)
    root.update()
    _draw(scr, root, CURRENT, 10, 10, 30, 30)
    _draw(scr, root, NEXT, 40, 20, 60, 40)
    _draw(scr, root, NEXT, 50, 25, 70, 45)
    boxes = _boxes(tmp_path)
    assert len(boxes) == 2
    assert sum(b["cls"] == NEXT for b in boxes) == 1
    assert sum(b["cls"] == CURRENT for b in boxes) == 1


# --- skip survives ----------------------------------------------------------

def test_s_still_records_a_skip_and_n_still_records_a_negative(root, episode, tmp_path):
    """The two must stay distinct: `n` is evidence the frozen metric needs,
    `skip` is excluded from every training consumer."""
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    scr._on_key_skip()                        # frame 0
    root.update()
    scr._on_key_none()                        # frame 1
    root.update()
    records = sorted(load_labels(tmp_path / "labels.json"),
                     key=lambda r: r["frame_idx"])
    assert is_skipped(records[0]) and records[0]["boxes"] == []
    assert not is_skipped(records[1]) and records[1]["boxes"] == []


def test_skip_works_while_a_proposal_is_on_screen(root, episode, tmp_path):
    """The proposal overlay must not shadow the verdict keys - `s` is how
    the multi-active-ring frames get past, and those are exactly the frames
    a detector proposes boxes on."""
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    assert scr._pending is not None           # something is being proposed
    scr._on_key_skip()
    root.update()
    assert is_skipped(load_labels(tmp_path / "labels.json")[0])


def test_n_works_while_a_proposal_is_on_screen(root, episode, tmp_path):
    src = _cache(tmp_path, [_block(CURRENT)])
    scr = _screen(root, episode, tmp_path, src)
    root.update()
    assert scr._pending is not None
    scr._on_key_none()
    root.update()
    record = load_labels(tmp_path / "labels.json")[0]
    assert not is_skipped(record) and record["boxes"] == []


def test_every_verdict_and_proposal_key_is_still_bound(root, episode, tmp_path):
    """`v`/`b` share a root with n/s/u/a/d/f/x - a collision would silently
    replace a verdict key with a proposal key."""
    _screen(root, episode, tmp_path)
    root.update()
    bound = {k: root.bind(k) for k in ("n", "s", "u", "v", "b", "a", "d", "f", "x")}
    assert all(bound.values()), f"unbound: {[k for k, v in bound.items() if not v]}"
    # the verdict keys must still reach their own handlers, not a proposal one
    assert "_on_key_skip" in bound["s"] and "_on_key_none" in bound["n"]
    assert "_on_key_undo" in bound["u"]
    # every proposal key resolves to a distinct binding (they are lambdas, so
    # the behaviour itself is pinned by the a/f/d/x tests above)
    assert len({bound[k] for k in ("a", "f", "d", "x")}) == 4


# --- dragging past the frame edge (2026-08-26) -----------------------------
#
# Rings leave the frame edge constantly in this data, and before this a drag
# simply refused to go past the boundary, so an edge ring could not be boxed
# without under-drawing it. The clamp is applied in NORMALIZED space, which
# is what these assert - a widget-pixel clamp on a letterboxed canvas would
# store a number scaled by the fit factor instead of exactly +/-1.0.

def _letterboxed(scr, scale=0.5, off=(130, 0)):
    """Force a scaled, offset view - the real canvas is letterboxed, and a
    1:1 transform would hide a pixel-space clamp bug entirely.

    Returns the image's size **in widget pixels**, which is what a click
    coordinate is measured in."""
    scr.canvas._scale, scr.canvas._offset = scale, off
    h, w = scr.canvas._image.shape[:2]
    return w * scale, h * scale


def test_a_drag_past_the_edge_is_clamped_to_the_edge(root, episode, tmp_path):
    scr = _screen(root, episode, tmp_path)
    root.update()
    dw, dh = _letterboxed(scr)
    ox, oy = scr.canvas._offset
    scr._on_click(FakeEvent(ox + 5, oy + 5), CURRENT)
    _letterboxed(scr)
    # far past the right and bottom edges of the displayed image
    scr._on_click(FakeEvent(ox + dw + 400, oy + dh + 400), CURRENT)
    root.update()
    bbox = _boxes(tmp_path)[0]["bbox"]
    assert all(-1.0 <= c <= 1.0 for c in bbox), bbox
    assert bbox[2] == pytest.approx(1.0) and bbox[3] == pytest.approx(1.0)


def test_only_the_axis_that_left_the_frame_is_clamped(root, episode, tmp_path):
    """If only x goes out of range, y keeps whatever was dragged."""
    scr = _screen(root, episode, tmp_path)
    root.update()
    dw, dh = _letterboxed(scr)
    ox, oy = scr.canvas._offset
    y_top = oy + dh * 0.25                          # a quarter down the image
    scr._on_click(FakeEvent(ox + 5, y_top), CURRENT)
    _letterboxed(scr)
    # x leaves the frame by a mile, y stays comfortably inside it
    scr._on_click(FakeEvent(ox + dw + 500, y_top + dh * 0.25), CURRENT)
    root.update()
    bbox = _boxes(tmp_path)[0]["bbox"]
    assert bbox[2] == pytest.approx(1.0)            # x hit the edge
    assert abs(bbox[3]) < 1.0                       # y did not
    assert abs(bbox[1]) < 1.0


def test_a_box_drawn_entirely_outside_the_frame_is_refused(root, episode, tmp_path):
    """It clamps onto the edge with zero width - the absence of a ring, not
    a ring. Saving it would put a zero-area label in the training set."""
    scr = _screen(root, episode, tmp_path)
    root.update()
    dw, dh = _letterboxed(scr)
    ox, oy = scr.canvas._offset
    scr._on_click(FakeEvent(ox + dw + 100, oy + 5), CURRENT)
    _letterboxed(scr)
    scr._on_click(FakeEvent(ox + dw + 300, oy + 15), CURRENT)
    root.update()
    assert _boxes(tmp_path) == []
    assert "outside the frame" in scr.status.cget("text")


def test_an_edge_drag_still_obeys_one_box_per_class(root, episode, tmp_path):
    scr = _screen(root, episode, tmp_path)
    root.update()
    for _ in range(2):
        dw, dh = _letterboxed(scr)
        ox, oy = scr.canvas._offset
        scr._on_click(FakeEvent(ox + 5, oy + 5), CURRENT)
        _letterboxed(scr)
        scr._on_click(FakeEvent(ox + dw + 400, oy + dh * 0.5), CURRENT)
        root.update()
    boxes = _boxes(tmp_path)
    assert len(boxes) == 1 and boxes[0]["cls"] == CURRENT
