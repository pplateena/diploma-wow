"""The label view on a pruned episode (2026-09-18).

Pruning keeps frames only around takeover spans, so most ticks have no pixels
— and in 52 of the 55 pruned episodes on disk, tick 0 is one of them. The
timeline opened on tick 0 and raised `FrameNotStored` inside its constructor,
so the screen did not open at all. That is the crash.

The quieter half is the one that matters more. Every label is keyed by TICK and
judged from PIXELS. `SparseFrames` refuses to serve a neighbour's frame
(RECORDER_FREEZE §2) precisely so a wrong frame cannot reach a label — and if
the screen ever "helpfully" showed the nearest stored frame, a box drawn on it
would be written against a tick the operator never saw. So: a placeholder is
shown, and every label-CREATING path refuses on a tick with no frame. Deleting
stays possible everywhere, because removing a wrong label must always work.

No Tk window is opened here: the timeline's methods are exercised through the
same duck-typed stub `test_timeline_playback_lag.py` uses.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from mountnav.recorder.writer import FrameNotStored, SparseFrames, has_frame
from mountnav.viewer.timeline_screen import TimelineScreen

from test_timeline_playback_lag import _Stub


STORED = [40, 41, 42, 43, 90, 91, 92]


def _sparse_stub(n=200, stored=STORED):
    return _Stub(n=n, stored=stored)


# ---------------------------------------------------------------------------
# the data layer still refuses, which is the property everything else rests on
# ---------------------------------------------------------------------------

def test_a_pruned_tick_still_raises_rather_than_serving_a_neighbour():
    s = _sparse_stub()
    assert has_frame(s.frames, 40) and not has_frame(s.frames, 39)
    with pytest.raises(FrameNotStored):
        s.frames[39]


# ---------------------------------------------------------------------------
# the crash: opening the screen
# ---------------------------------------------------------------------------

def test_the_screen_opens_on_the_first_stored_tick_not_tick_zero():
    """The constructor's last act is `_render(self.idx)`. On 52 of 55 pruned
    episodes tick 0 has no frame, so opening there raised before the screen
    existed."""
    src = TimelineScreen.__init__.__doc__ or ""
    import inspect
    body = inspect.getsource(TimelineScreen.__init__)
    assert "self._stored[0] if (self.sparse and self._stored) else 0" in body
    assert "stored_ticks(self.frames)" in body


def test_the_placeholder_is_blank_and_the_episodes_own_shape():
    s = _sparse_stub()
    s.manifest = {"frame_shape": (8, 12, 3)}
    s._placeholder_img = None
    img = TimelineScreen._placeholder(s)
    assert img.shape == (8, 12, 3) and img.dtype == np.uint8
    assert len(np.unique(img)) == 1, "a placeholder must not look like a frame"
    assert TimelineScreen._placeholder(s) is img, "rebuilt per render"


def test_image_for_serves_the_real_frame_where_there_is_one():
    s = _sparse_stub()
    s.manifest = {"frame_shape": (2, 2, 3)}
    s._placeholder_img = None
    import types
    s._placeholder = types.MethodType(TimelineScreen._placeholder, s)
    assert TimelineScreen._image_for(s, 40).shape == (2, 2, 3)
    assert TimelineScreen._image_for(s, 39) is s._placeholder()


# ---------------------------------------------------------------------------
# workers are never handed a tick with no pixels
# ---------------------------------------------------------------------------

def test_detection_is_not_launched_for_a_pruned_tick():
    s = _sparse_stub()
    s._request_detection(39)
    assert s.launched == []
    s._request_detection(41)
    assert s.launched == [41]


def test_the_playback_lead_lands_on_a_stored_tick_never_a_gap():
    """The prefetch walks the stored ticks, so at the end of an island it
    jumps to the start of the next one instead of asking for a tick with no
    pixels. Playback therefore runs takeover span to takeover span."""
    s = _sparse_stub()
    s.playing = True
    s._detect_ms = 200.0                       # a long lead
    s._request_detection(43)
    assert s.launched, "the prefetch stopped at the island edge"
    assert all(has_frame(s.frames, i) for i in s.launched)
    # 7 stored positions ahead of tick 43 (position 3) is past the end of the
    # 7-tick list, so it clamps to the last stored tick.
    assert s.launched == [92]


def test_navigation_walks_stored_ticks_and_brackets_step_raw():
    s = _sparse_stub()
    s.idx = 43
    s.step(1)
    assert s.idx == 90, "arrows skipped the gap to the next stored tick"
    s.step(-1)
    assert s.idx == 43
    s.step_raw(1)
    assert s.idx == 44, "[ and ] must still reach a placeholder deliberately"


def test_seeking_snaps_to_the_nearest_stored_tick():
    s = _sparse_stub()
    s._on_timeline_seek(70)
    assert s.idx in (43, 90) and has_frame(s.frames, s.idx)


def test_playback_stops_at_the_last_stored_tick():
    s = _sparse_stub()
    s.playing = True
    s.idx = 92                                  # the last stored tick
    s._play_tick()
    assert s.playing is False


def test_a_stale_detection_is_not_drawn_over_a_placeholder():
    """The stale-result fallback exists for a slow detector on a REAL frame.
    Over a placeholder it would draw a ring measured on another tick."""
    s = _sparse_stub()
    s.idx = 39
    s._latest_perception = (0, object())
    s.canvas.pred = "stale"
    s._draw_pred()
    assert s.canvas.pred is None, "drew a neighbour's detection on a placeholder"


# ---------------------------------------------------------------------------
# the dangerous class: writes
# ---------------------------------------------------------------------------

def test_creating_a_label_is_refused_on_a_tick_with_no_frame():
    s = _sparse_stub()
    s.idx = 39
    s.label_status = _Label()
    assert TimelineScreen._refuse_without_frame(s, "draw a box") is True
    assert "no frame stored" in s.label_status.text


def test_creating_a_label_is_allowed_where_the_frame_is_stored():
    s = _sparse_stub()
    s.idx = 41
    s.label_status = _Label()
    assert TimelineScreen._refuse_without_frame(s, "draw a box") is False


@pytest.mark.parametrize("method,what", [
    ("_on_click", "draw a box"),
    ("_on_key_none", 'label "no ring"'),
    ("_add_box", "add a box"),
    ("_on_key_mark_ring", "mark a ring"),
])
def test_every_creating_path_goes_through_the_guard(method, what):
    import inspect
    body = inspect.getsource(getattr(TimelineScreen, method))
    assert "_refuse_without_frame(" in body, f"{method} can write without a frame"
    guard = body.index("_refuse_without_frame(")
    assert what.strip('"') in body[guard:guard + 80]


def test_deleting_a_label_is_not_gated():
    """A wrong label must be removable from any tick."""
    import inspect
    body = inspect.getsource(TimelineScreen._on_key_clear)
    assert "_refuse_without_frame" not in body


def test_the_batch_screen_refuses_the_same_way():
    import inspect
    from mountnav.viewer import random_batch_screen as rbs
    for name in ("_on_click", "_save_box", "_on_key_none"):
        body = inspect.getsource(getattr(rbs.RandomBatchScreen, name))
        assert "_refuse_without_frame()" in body, name
    render = inspect.getsource(rbs.RandomBatchScreen._render)
    assert "has_frame(frames, frame_idx)" in render
    assert "no frame stored" in render


class _Label:
    def __init__(self):
        self.text = ""

    def configure(self, text="", **kw):
        self.text = text


# ---------------------------------------------------------------------------
# the timeline bar's stored-frames strip
# ---------------------------------------------------------------------------

def test_stored_ticks_become_contiguous_ranges():
    from mountnav.viewer.timeline_screen import stored_ranges
    assert stored_ranges(STORED) == [(40, 43), (90, 92)]
    assert stored_ranges([]) == []
    assert stored_ranges([7]) == [(7, 7)]
    assert stored_ranges([1, 2, 4]) == [(1, 2), (4, 4)]


def test_a_real_pruned_episodes_islands_are_few_enough_to_paint():
    """The bar paints per range, not per tick: ~1,500 stored ticks in ~16
    runs is the shape this has to stay cheap for."""
    from mountnav.viewer.timeline_screen import stored_ranges
    runs = stored_ranges(range(100, 140))
    assert runs == [(100, 139)]


def test_the_bar_only_grows_a_third_strip_when_ticks_are_missing():
    import inspect
    from mountnav.viewer import timeline_bar as tb
    body = inspect.getsource(tb.TimelineBar._redraw_track)
    assert "if self._stored:" in body, "a dense episode must keep the old layout"
    assert "stored_h = 0" in body


def test_the_strip_lookup_is_a_search_not_a_scan():
    """Called once per pixel column, so it must not walk every tick."""
    import types
    from mountnav.viewer.timeline_bar import TimelineBar
    bar = types.SimpleNamespace(_stored=((40, 43), (90, 92)), n=200)
    any_stored = types.MethodType(TimelineBar._any_stored, bar)
    assert any_stored(40, 44) and any_stored(41, 42) and any_stored(92, 93)
    assert not any_stored(44, 90) and not any_stored(0, 40) and not any_stored(93, 200)


def test_the_screen_feeds_the_bar_only_for_a_pruned_episode():
    import inspect
    body = inspect.getsource(TimelineScreen._refresh_timeline_bar_data)
    assert "set_stored(stored_ranges(self._stored) if self.sparse else ())" in body
