"""Tracker tests (PROJECT.md D4, §5.1 step 3, §6 Phase 3)."""
from __future__ import annotations

from mountnav.schemas import Perception, Telemetry
from mountnav.tracking.tracker import ABORT, DISMOUNTED, LOST, STALLED, VISIBLE, Tracker


def make_perception(uv, seq=1, target_scale=0.0, target_visible_p=1.0) -> Perception:
    return Perception(seq=seq, t_infer_end=0.0, latency_ms=1.0, target_uv=uv,
                       target_scale=target_scale, target_visible_p=target_visible_p,
                       traversability=None)


def make_telem(is_gliding=True, is_flying=True, is_falling=False) -> Telemetry:
    return Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=50.0, ground_speed=0.0,
                      charges=2.0, is_gliding=is_gliding, can_glide=True,
                      is_flying=is_flying, is_falling=is_falling, in_race=True,
                      race_starting=False, race_time=1.0, ring_index=0, game_time=1.0)


def test_fresh_detection_is_visible_with_zero_age():
    tracker = Tracker()
    target = tracker.update(make_perception((0.2, -0.1)), t_now=0.0, telem=make_telem())

    assert tracker.state == VISIBLE
    assert target.uv == (0.2, -0.1)
    assert target.age_ms == 0.0
    assert target.uv_rate == (0.0, 0.0)  # no prior detection to diff against


def test_uv_rate_computed_from_consecutive_detections():
    tracker = Tracker()
    tracker.update(make_perception((0.0, 0.0)), t_now=0.0, telem=make_telem())
    target = tracker.update(make_perception((0.2, 0.4)), t_now=0.5, telem=make_telem())

    assert target.uv_rate == (0.4, 0.8)  # (0.2/0.5, 0.4/0.5)


def test_brief_gap_still_extrapolates_as_visible():
    tracker = Tracker(lost_after_ms=300.0)
    tracker.update(make_perception((0.0, 0.0)), t_now=0.0, telem=make_telem())
    tracker.update(make_perception((0.1, 0.0)), t_now=0.1, telem=make_telem())  # rate = (1.0, 0.0)

    target = tracker.update(None, t_now=0.2, telem=make_telem())  # 100ms gap

    assert tracker.state == VISIBLE
    assert target.age_ms == 100.0
    assert abs(target.uv[0] - 0.2) < 1e-9  # extrapolated forward at rate 1.0/s


def test_long_gap_progresses_lost_stalled_abort():
    tracker = Tracker(lost_after_ms=100.0, stalled_after_ms=1000.0, abort_after_ms=2000.0)
    tracker.update(make_perception((0.0, 0.0)), t_now=0.0, telem=make_telem())

    tracker.update(None, t_now=0.5, telem=make_telem())
    assert tracker.state == LOST

    tracker.update(None, t_now=1.5, telem=make_telem())
    assert tracker.state == STALLED

    tracker.update(None, t_now=3.0, telem=make_telem())
    assert tracker.state == ABORT


def test_extrapolated_uv_clamped_to_screen_bounds():
    tracker = Tracker(lost_after_ms=100_000.0)  # stay VISIBLE for this test
    tracker.update(make_perception((0.9, 0.0)), t_now=0.0, telem=make_telem())
    tracker.update(make_perception((1.0, 0.0)), t_now=0.1, telem=make_telem())  # rate = 1.0/s

    target = tracker.update(None, t_now=10.0, telem=make_telem())  # would extrapolate way past 1.0

    assert target.uv[0] == 1.0


def test_never_seen_target_reports_lost_not_visible():
    tracker = Tracker()
    target = tracker.update(None, t_now=0.0, telem=make_telem())

    assert tracker.state == LOST
    assert target is None


def test_dismounted_overrides_perception():
    tracker = Tracker()
    tracker.update(make_perception((0.0, 0.0)), t_now=0.0, telem=make_telem())

    target = tracker.update(make_perception((0.1, 0.1)), t_now=0.1,
                             telem=make_telem(is_gliding=False, is_flying=False, is_falling=False))

    assert tracker.state == DISMOUNTED
    assert target is None
