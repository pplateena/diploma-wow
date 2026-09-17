"""Autoplay overlay alignment in the timeline screen (2026-08-27).

Reported as "yolo predictions when space is pressed are shown with delay,
because during play they look delayed, while on pause they are correct and
precise". Measured headlessly against the real methods before the fix: the
overlay refreshed at 10 Hz against a 30 Hz image and every drawn detection
was ~5 frames old, *independently of detector speed* (mean lag 5.0 frames at
5 ms, 20 ms and 40 ms per detection alike). Two mechanisms, both here:

1. Finished detections reached the canvas only on the `_POLL_MS` (100 ms)
   timer, and the next detection was not launched until then either - so
   playback could never go faster than 10 detections a second no matter how
   cheap the detector was. `_play_tick` now drains the queue itself.
2. Whatever landed was drawn on whatever frame happened to be on screen.
   Playback now asks for a frame *ahead* of the display, sized by the
   detector's own measured cost, and the canvas is drawn from the result for
   the displayed frame when there is one.

Everything below drives the real methods on a duck-typed stand-in - no Tk, no
threads, no sleeps. The bug is about which index gets requested and which
result gets drawn, and that is pure logic over a few dicts.
"""
from __future__ import annotations

import queue
import types

import numpy as np

from mountnav.recorder.writer import SparseFrames

from mountnav.viewer.timeline_screen import TimelineScreen


# ---------------------------------------------------------------------------
# stand-ins
# ---------------------------------------------------------------------------

class _Canvas:
    def __init__(self):
        self.pred = None            # last uv handed to set_pred
        self.rich = None

    def set_pred(self, uv, scale=None):
        self.pred = uv

    def set_rich_detections(self, entries):
        self.rich = entries


class _Root:
    def __init__(self):
        self.after_calls = []

    def after(self, ms, fn):
        self.after_calls.append((ms, fn))
        return f"job{len(self.after_calls)}"


class _Var:
    def __init__(self, value=1.0):
        self.value = value

    def get(self):
        return self.value


class _Widget:
    def configure(self, **kw):
        pass


def _perception(idx):
    """A `Perception` stand-in whose u coordinate *is* its frame index, so
    the number on the canvas says which frame the overlay belongs to."""
    return types.SimpleNamespace(target_uv=(float(idx), 0.0), target_scale=0.1)


class _Pipeline:
    """A `BoxesPipeline` stand-in - only what `_redraw_rich_detections`
    and `_request_rich` touch."""
    mode = "boxes"

    def __init__(self, pid=1, last_ms=None):
        self.id = pid
        self.name = "stub"
        self.color = "#ffffff"
        self.last_ms = last_ms
        self.last_observation = object()
        self.reselected = None

    def visible(self, result):
        return result

    def reselect(self):
        return self.reselected


class _Stub:
    """The real playback/detection methods, bound to the state they use."""
    _drain_queue = TimelineScreen._drain_queue
    _play_tick = TimelineScreen._play_tick
    _frame_delay_ms = TimelineScreen._frame_delay_ms
    _lead_frames = TimelineScreen._lead_frames
    _lead_target = TimelineScreen._lead_target
    _nav = TimelineScreen._nav
    step = TimelineScreen.step
    step_raw = TimelineScreen.step_raw
    _on_timeline_seek = TimelineScreen._on_timeline_seek
    _note_detect_ms = TimelineScreen._note_detect_ms
    _request_detection = TimelineScreen._request_detection
    _chase_detection = TimelineScreen._chase_detection
    _apply_perception = TimelineScreen._apply_perception
    _draw_pred = TimelineScreen._draw_pred
    _request_rich_all = TimelineScreen._request_rich_all
    _request_rich = TimelineScreen._request_rich
    _apply_rich = TimelineScreen._apply_rich
    _rich_display_result = TimelineScreen._rich_display_result
    _redraw_rich_detections = TimelineScreen._redraw_rich_detections
    _rich_stats = TimelineScreen._rich_stats

    _refuse_without_frame = TimelineScreen._refuse_without_frame

    def __init__(self, n=200, fps=30.0, review_only=False, stored=None):
        """`stored`: tick indices that have a frame, for a PRUNED episode.
        `None` means dense, which is what every other test here assumes."""
        self._root = _Root()
        self._q: queue.Queue = queue.Queue()
        self.canvas = _Canvas()
        self.play_btn = _Widget()
        self.speed_mult = _Var(1.0)
        self.idx = 0
        self.n = n
        self.playing = False
        if stored is None:
            self.frames = np.zeros((n, 2, 2, 3), dtype=np.uint8)
        else:
            rows = np.full(n, -1, dtype=np.int64)
            for row, tick in enumerate(stored):
                rows[tick] = row
            self.frames = SparseFrames(np.zeros((len(stored), 2, 2, 3), np.uint8), rows)
        self.sparse = stored is not None
        self._stored = list(stored or [])
        self._stored_pos = {tick: i for i, tick in enumerate(self._stored)}
        if stored:
            self.idx = self._stored[0]
        self._review_only = review_only
        self._base_delay_ms = 1000.0 / fps

        self._detector = object()
        self._detector_epoch = 0
        self._perception_cache: dict = {}
        self._detect_in_flight = False
        self._latest_wanted_idx = None
        self._latest_perception = None
        self._detect_ms = None

        self._labeled_idxs: list[int] = []
        self._labeled_pos: dict[int, int] = {}
        self.gt_boxes: dict = {}

        self._rich_pipelines: list = []
        self._rich_cache: dict = {}
        self._rich_latest: dict = {}
        self._rich_in_flight: set = set()
        self._rich_wanted: dict = {}
        self._rich_stat_labels: dict = {}

        self.launched: list[int] = []           # detection indices launched
        self.rich_launched: list[tuple] = []    # (pipeline id, idx)
        self.rendered: list[int] = []

    # `_launch_detection` / `_launch_rich` really do start a thread; the
    # index they are handed is the whole question, so record it instead.
    def _launch_detection(self, idx):
        self._detect_in_flight = True
        self.launched.append(idx)

    def _launch_rich(self, pipeline, idx):
        self._rich_in_flight.add(pipeline.id)
        self.rich_launched.append((pipeline.id, idx))

    # the two lines of the real `_render` this bug lives in
    def _render(self, idx, update_bar=True, fast=False):
        self.idx = idx
        self.rendered.append(idx)
        self._request_detection(idx)
        self._request_rich_all(idx)

    # -- helpers ------------------------------------------------------------
    def finish_detection(self, idx):
        """What the detection worker thread puts on the queue."""
        self._q.put(("detect_done", (self._detector_epoch, idx), _perception(idx)))

    @property
    def shown_frame(self):
        """Which frame the overlay currently on the canvas belongs to."""
        return None if self.canvas.pred is None else int(self.canvas.pred[0])


# ---------------------------------------------------------------------------
# 1. a late result must not overwrite the frame that is on screen
# ---------------------------------------------------------------------------

def test_a_late_detection_does_not_overwrite_the_displayed_frames_own():
    """The core misalignment. Frame 12 is on screen and its own detection is
    known; the detection for frame 8, still in flight from three frames ago,
    lands. Drawing it puts frame 8's ring on frame 12's image - which is
    exactly what "predictions lag the frame" looks like."""
    app = _Stub()
    app.idx = 12
    app._perception_cache[(0, 12)] = _perception(12)
    app._draw_pred()
    assert app.shown_frame == 12

    app._apply_perception((0, 8), _perception(8))

    assert app.shown_frame == 12, "a stale result was drawn over the current frame"
    assert app._perception_cache[(0, 8)] is not None, "it should still be cached"


def test_the_newest_result_is_still_drawn_when_the_frame_has_none():
    """The fallback the 2026-08-17 fix was for: a detector slower than the
    frame interval has no result for most frames, and a blank overlay
    (`nothing but exact matches`) is worse than a slightly stale one."""
    app = _Stub()
    app.idx = 12
    app._apply_perception((0, 9), _perception(9))
    assert app.shown_frame == 9


def test_a_result_from_a_replaced_detector_is_never_drawn():
    app = _Stub()
    app.idx = 12
    app._apply_perception((0, 12), _perception(12))
    app._detector_epoch = 1
    app._apply_perception((0, 11), _perception(11))
    assert app.shown_frame == 12


# ---------------------------------------------------------------------------
# 2. playback drains the queue on its own tick, not on the 100 ms timer
# ---------------------------------------------------------------------------

def test_the_play_tick_applies_results_that_finished_since_the_last_frame():
    """Without this, a detection finishing 20 ms into a 33 ms frame waited
    up to 100 ms to reach the canvas *and* to free the slot for the next
    one - capping the overlay at 10 Hz however fast the detector was."""
    app = _Stub()
    app.playing = True
    app.idx = 5
    app._detect_in_flight = True
    app.finish_detection(5)

    app._play_tick()

    assert app.shown_frame is not None, "the finished detection never reached the canvas"
    assert app._detect_in_flight is False or app.launched, \
        "the finished detection never freed the slot for the next one"


def test_the_play_tick_still_reschedules_itself():
    app = _Stub()
    app.playing = True
    app._play_tick()
    assert app._root.after_calls, "playback stopped rescheduling"
    assert app.rendered == [1]


def test_playback_stops_at_the_last_frame():
    app = _Stub(n=10)
    app.playing = True
    app.idx = 9
    app._play_tick()
    assert app.playing is False
    assert app._root.after_calls == []


# ---------------------------------------------------------------------------
# 3. playback prefetches ahead; pausing does not
# ---------------------------------------------------------------------------

def test_paused_detection_is_requested_for_the_displayed_frame():
    app = _Stub()
    app._detect_ms = 25.0
    app._request_detection(40)
    assert app.launched == [40], "scrubbing must detect the frame being looked at"


def test_playback_requests_a_frame_ahead_of_the_display():
    """25 ms of detection is most of a 33 ms frame, so by the time the
    result exists the display has moved on - ask for where it will be."""
    app = _Stub()
    app.playing = True
    app._detect_ms = 25.0
    app._request_detection(40)
    assert app.launched and app.launched[0] > 40


def test_a_slower_detector_is_asked_to_look_further_ahead():
    fast, slow = _Stub(), _Stub()
    for app, ms in ((fast, 10.0), (slow, 90.0)):
        app.playing = True
        app._detect_ms = ms
        app._request_detection(40)
    assert slow.launched[0] > fast.launched[0]


def test_the_lead_never_runs_off_the_end_of_the_episode():
    app = _Stub(n=50)
    app.playing = True
    app._detect_ms = 500.0
    app._request_detection(48)
    assert app.launched == [] or 0 <= app.launched[0] <= 49


def test_review_mode_leads_over_labeled_frames_not_raw_ones():
    """Play in review mode steps through `_labeled_idxs`; a raw +N would
    prefetch frames playback never visits."""
    app = _Stub(review_only=True)
    app._labeled_idxs = [10, 60, 110, 160]
    app._labeled_pos = {v: i for i, v in enumerate(app._labeled_idxs)}
    app.playing = True
    app._detect_ms = 25.0
    app._request_detection(10)
    assert app.launched and app.launched[0] in app._labeled_idxs
    assert app.launched[0] > 10


def test_chasing_a_finished_detection_does_not_apply_the_lead_twice():
    """`_latest_wanted_idx` already carries the lead. Re-running the request
    on it would walk the prefetch further ahead on every completed job until
    it hit the clamp and stopped tracking the display at all."""
    app = _Stub()
    app.playing = True
    app._detect_ms = 25.0
    app._request_detection(40)
    first = app.launched[0]

    app._detect_in_flight = False
    app._chase_detection()

    assert app.launched == [first, first] or app.launched == [first]


def test_a_prefetched_frame_is_drawn_exactly_when_playback_reaches_it():
    """End to end over the real request/apply path: the result computed
    ahead of time is the one on the canvas when its frame arrives."""
    app = _Stub()
    app.playing = True
    app._detect_ms = 20.0
    app._render(40)
    ahead = app.launched[0]
    assert ahead > 40

    app._detect_in_flight = False
    app._apply_perception((0, ahead), _perception(ahead))
    app._render(ahead)

    assert app.shown_frame == ahead, "the prefetched detection was not drawn on its frame"


# ---------------------------------------------------------------------------
# 4. the same rules for the rich (multi-box / YOLO) pipelines
# ---------------------------------------------------------------------------

def test_rich_draws_the_result_for_the_frame_on_screen():
    app = _Stub()
    pipe = _Pipeline(pid=7)
    app._rich_pipelines = [pipe]
    app.idx = 12
    app._rich_cache[(7, 12)] = ["boxes-for-12"]
    app._apply_rich(7, ["boxes-for-8"])          # a late result lands
    assert app.canvas.rich[0]["boxes"] == ["boxes-for-12"]


def test_rich_falls_back_to_the_newest_result_when_the_frame_has_none():
    app = _Stub()
    pipe = _Pipeline(pid=7)
    app._rich_pipelines = [pipe]
    app.idx = 12
    app._apply_rich(7, ["boxes-for-8"])
    assert app.canvas.rich[0]["boxes"] == ["boxes-for-8"]


def test_rich_prefetches_while_playing_and_not_while_paused():
    paused, playing = _Stub(), _Stub()
    for app in (paused, playing):
        app._rich_pipelines = [_Pipeline(pid=3, last_ms=30.0)]
    playing.playing = True
    paused._request_rich_all(40)
    playing._request_rich_all(40)
    assert paused.rich_launched == [(3, 40)]
    assert playing.rich_launched and playing.rich_launched[0][1] > 40


def test_rich_redraws_once_per_frame_not_once_per_pipeline():
    """Three pipelines drawing the same canvas three times per frame is
    three times the redraw cost during playback."""
    app = _Stub()
    app._rich_pipelines = [_Pipeline(pid=i) for i in (1, 2, 3)]
    drawn = []
    app.canvas.set_rich_detections = lambda entries: drawn.append(entries)
    app._request_rich_all(40)
    assert len(drawn) == 1


def test_no_rich_pipelines_means_no_redraw_at_all():
    app = _Stub()
    app._request_rich_all(40)
    assert app.canvas.rich is None


def test_pausing_asks_for_the_frame_the_user_stopped_on():
    """The lead only makes sense while frames are moving. Pausing on a frame
    the prefetch skipped would otherwise leave a neighbour's detection on
    screen indefinitely - nothing re-renders until the next navigation."""
    app = _Stub()
    app._rich_pipelines = [_Pipeline(pid=4, last_ms=30.0)]
    app.playing = True
    app._detect_ms = 25.0
    app.idx = 40
    app.launched.clear()
    app.rich_launched.clear()

    TimelineScreen.toggle_play(app)

    assert app.playing is False
    assert app.launched == [40]
    assert app.rich_launched == [(4, 40)]
