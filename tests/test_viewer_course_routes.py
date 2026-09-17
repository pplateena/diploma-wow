"""Course-route ring marking (2026-09-08, `atlas`).

Synthetic routes and synthetic episodes only - nothing here reads
`data/courses_routes/` or `data/episodes/` (feedback_dont-inspect-user-data),
and every call passes its own `root=tmp_path`, so a bug in the default path
cannot reach the real tree.

The Tk-facing parts are driven the way `test_timeline_playback_lag.py` drives
them: the real `TimelineScreen` methods, called against a duck-typed stand-in.
The bug under test there is about which keystrokes reach a writer, and that is
pure logic over a focus query.
"""
from __future__ import annotations

import json
import types

import numpy as np
import pytest

from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Telemetry, Tick
from mountnav.viewer import course_routes
from mountnav.viewer.courses import CENTROID, NO_SOURCE, PLAN, CourseId
from mountnav.viewer.timeline_screen import TimelineScreen
from mountnav.viewer.tk_utils import TEXT_INPUT_CLASSES, text_input_focused
from mountnav.viewer.trim import trim_episode

EPISODE = "data/episodes/g5_river_opt1"
COURSE = "river_rapids"
#: Every route call names its mode: a course has one route PER MODE, and an
#: implicit default is the shape this format was frozen to avoid.
MODE = "default"


def ring(x, y, gt, frame):
    return {"x": x, "y": y, "game_time": gt, "frame_idx": frame}


# ---------------------------------------------------------------------------
# file shape
# ---------------------------------------------------------------------------

def test_save_writes_schema_1_with_derived_indices(tmp_path):
    path = course_routes.save(COURSE, MODE, EPISODE,
                              [ring(10.0, 0.0, 200.0, 20), ring(0.0, 0.0, 100.0, 10)],
                              root=tmp_path)
    assert path == tmp_path / COURSE / MODE / "g5_river_opt1.json"
    doc = json.loads(path.read_text())
    assert doc["schema"] == 1
    assert doc["course"] == COURSE
    assert doc["episode"] == EPISODE          # the same string label records store
    assert doc["marked"]
    # ordered by game_time (the authority), i derived from that order
    assert [r["i"] for r in doc["rings"]] == [0, 1]
    assert [r["game_time"] for r in doc["rings"]] == [100.0, 200.0]
    assert [r["frame_idx"] for r in doc["rings"]] == [10, 20]


def test_load_returns_none_for_unmarked_and_for_a_broken_file(tmp_path):
    assert course_routes.load(COURSE, MODE, EPISODE, root=tmp_path) is None
    assert course_routes.marks(COURSE, MODE, EPISODE, root=tmp_path) == []
    bad = tmp_path / COURSE / MODE / "g5_river_opt1.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json")
    assert course_routes.load(COURSE, MODE, EPISODE, root=tmp_path) is None


def test_saving_an_empty_list_removes_the_file(tmp_path):
    """"never marked" and "marked as having zero rings" must not look alike."""
    course_routes.save(COURSE, MODE, EPISODE, [ring(0.0, 0.0, 100.0, 10)], root=tmp_path)
    path = course_routes.save(COURSE, MODE, EPISODE, [], root=tmp_path)
    assert not path.exists()


# ---------------------------------------------------------------------------
# marking
# ---------------------------------------------------------------------------

def test_marks_are_reindexed_with_no_hole_after_a_removal(tmp_path):
    for i in range(5):
        course_routes.mark(COURSE, MODE, EPISODE, x=float(i * 100), y=0.0,
                           game_time=100.0 + i, frame_idx=i * 10, root=tmp_path)
    left = course_routes.unmark_index(COURSE, MODE, EPISODE, 2, root=tmp_path)
    assert [r["i"] for r in left] == [0, 1, 2, 3]
    assert [r["game_time"] for r in left] == [100.0, 101.0, 103.0, 104.0]


def test_unmark_nearest_uses_game_time(tmp_path):
    for gt, f in [(100.0, 0), (200.0, 10), (300.0, 20)]:
        course_routes.mark(COURSE, MODE, EPISODE, x=0.0, y=0.0, game_time=gt, frame_idx=f,
                           root=tmp_path)
    left = course_routes.unmark_nearest(COURSE, MODE, EPISODE, 190.0, root=tmp_path)
    assert [r["game_time"] for r in left] == [100.0, 300.0]
    assert [r["i"] for r in left] == [0, 1]


def test_unmark_nearest_on_an_unmarked_episode_is_a_noop(tmp_path):
    assert course_routes.unmark_nearest(COURSE, MODE, EPISODE, 1.0, root=tmp_path) == []


def test_marking_the_same_frame_twice_replaces_rather_than_stacks(tmp_path):
    course_routes.mark(COURSE, MODE, EPISODE, x=1.0, y=1.0, game_time=100.0, frame_idx=5,
                       root=tmp_path)
    left = course_routes.mark(COURSE, MODE, EPISODE, x=2.0, y=2.0, game_time=100.0, frame_idx=5,
                              root=tmp_path)
    assert len(left) == 1
    assert left[0]["x"] == 2.0


def test_duplicate_marks_are_visible_not_impossible(tmp_path):
    """Nothing enforces one mark per ring - `spacings` is what surfaces one."""
    marks = []
    for i, (x, gt) in enumerate([(0.0, 100.0), (300.0, 200.0), (305.0, 201.0),
                                 (600.0, 300.0)]):
        marks = course_routes.mark(COURSE, MODE, EPISODE, x=x, y=0.0, game_time=gt,
                                   frame_idx=i * 10, root=tmp_path)
    assert len(marks) == 4                      # accepted, not rejected
    gaps = course_routes.spacings(marks)
    assert gaps[0] is None
    assert gaps[2] == pytest.approx(5.0)        # the duplicate, obvious in a column of ~300
    assert gaps[1] == pytest.approx(300.0)


# ---------------------------------------------------------------------------
# course identity
# ---------------------------------------------------------------------------

def test_refuses_to_write_a_course_it_cannot_identify(tmp_path):
    unnamed = CourseId("?", NO_SOURCE)
    with pytest.raises(ValueError):
        course_routes.save(unnamed, MODE, EPISODE, [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)
    with pytest.raises(ValueError):
        course_routes.mark(unnamed, MODE, EPISODE, x=0.0, y=0.0, game_time=1.0, frame_idx=0,
                           root=tmp_path)
    with pytest.raises(ValueError):
        course_routes.save("?", MODE, EPISODE, [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_centroid_derived_course_name_is_refused(tmp_path):
    """Reversed 2026-09-10. A centroid name is a guess, and with no planned
    episode in the cluster it is an EPISODE name standing in for a course - the
    route would be silently keyed by it. Only the plan names a course."""
    with pytest.raises(ValueError, match="inferred"):
        course_routes.save(CourseId(COURSE, CENTROID), MODE, EPISODE,
                           [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_the_episode_name_placeholder_case_is_refused(tmp_path):
    # The exact shape that would have miskeyed: a cluster none of whose
    # episodes is planned, named after its alphabetically-first episode.
    with pytest.raises(ValueError, match="inferred"):
        course_routes.route_path(CourseId("g6_azure_default_opt1", CENTROID),
                                 MODE, "data/episodes/g6_azure_reverse_opt1",
                                 root=tmp_path)


def test_a_plan_sourced_course_name_is_writable(tmp_path):
    course_routes.save(CourseId(COURSE, PLAN), MODE, EPISODE, [ring(0.0, 0.0, 1.0, 0)],
                       root=tmp_path)
    assert (tmp_path / COURSE / MODE / "g5_river_opt1.json").exists()
    assert course_routes.marks(CourseId(COURSE, PLAN), MODE, EPISODE, root=tmp_path)


def test_refuses_a_course_name_that_is_not_a_directory_segment(tmp_path):
    for bad in ("..", "a/b", ""):
        with pytest.raises(ValueError):
            course_routes.save(bad, MODE, EPISODE, [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)


# ---------------------------------------------------------------------------
# listings
# ---------------------------------------------------------------------------

def test_courses_and_sources_list_what_is_on_disk(tmp_path):
    course_routes.save(COURSE, MODE, EPISODE, [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)
    course_routes.save(COURSE, MODE, "data/episodes/g5_river_opt2", [ring(1.0, 0.0, 1.0, 0)],
                       root=tmp_path)
    course_routes.save("vakthros_ascent", MODE, "data/episodes/g5_vak_opt1",
                       [ring(2.0, 0.0, 1.0, 0)], root=tmp_path)
    assert course_routes.courses(tmp_path) == [COURSE, "vakthros_ascent"]
    assert course_routes.sources(COURSE, MODE, tmp_path) == ["g5_river_opt1", "g5_river_opt2"]
    assert course_routes.courses(tmp_path / "nope") == []


def test_has_marks_finds_an_episode_under_any_course(tmp_path):
    assert not course_routes.has_marks("data/episodes/g5_river_opt1", tmp_path)
    course_routes.save(COURSE, MODE, EPISODE, [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)
    assert course_routes.has_marks("data/episodes/g5_river_opt1", tmp_path)
    # matched by episode directory NAME, so any path spelling finds it
    assert course_routes.has_marks(tmp_path / "elsewhere" / "g5_river_opt1", tmp_path)
    assert not course_routes.has_marks("data/episodes/g5_river_opt2", tmp_path)


def test_a_route_file_with_no_rings_is_not_marks(tmp_path):
    path = tmp_path / COURSE / MODE / "g5_river_opt1.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema": 1, "course": COURSE, "episode": EPISODE,
                                "rings": []}))
    assert not course_routes.has_marks(EPISODE, tmp_path)


# ---------------------------------------------------------------------------
# trim refuses a marked episode
# ---------------------------------------------------------------------------

SHAPE = (4, 6, 3)


def _make_tick(seq: int) -> Tick:
    telem = Telemetry(x=float(seq), y=0.0, facing=0.0, glide_speed=0.0, ground_speed=0.0,
                      charges=0.0, is_gliding=True, can_glide=True, is_flying=True,
                      is_falling=False, in_race=True, race_starting=False, race_time=0.0,
                      ring_index=0, game_time=float(seq))
    action = Action(dyaw=0.0, dpitch=0.0, ability="none", source="human", state="VISIBLE",
                    mouse_left=False, mouse_right=True, keys_held=())
    return Tick(seq=seq, t_tick=seq * 0.02, telem=telem, perception=None, target=None,
                action=action, stage_latency_ms={})


def _write_episode(tmp_path, name="g5_river_opt1", n=6):
    d = tmp_path / name
    w = EpisodeWriter(d, SHAPE, manifest={"course": COURSE})
    rng = np.random.default_rng(0)
    for i in range(n):
        w.write(rng.integers(0, 255, size=SHAPE, dtype=np.uint8), _make_tick(100 + i))
    w.close()
    return d


def test_trim_refuses_an_episode_that_has_route_marks(tmp_path):
    episodes, routes = tmp_path / "eps", tmp_path / "routes"
    ep = _write_episode(episodes)
    course_routes.save(COURSE, MODE, str(ep), [ring(0.0, 0.0, 100.0, 2)], root=routes)
    before = (ep / "frames.bin").read_bytes()

    with pytest.raises(ValueError) as exc:
        trim_episode(ep, 1, 3, labels_path=None, routes_root=routes)
    # the message names the file, so the operator knows what to delete
    assert str(routes / COURSE / MODE / "g5_river_opt1.json") in str(exc.value)
    # refused BEFORE any mutation
    assert (ep / "frames.bin").read_bytes() == before
    assert json.loads((ep / "manifest.json").read_text())["n_frames"] == 6


def test_trim_still_works_on_an_unmarked_episode(tmp_path):
    episodes, routes = tmp_path / "eps", tmp_path / "routes"
    ep = _write_episode(episodes)
    manifest = trim_episode(ep, 1, 3, labels_path=None, routes_root=routes)
    assert manifest["n_frames"] == 3


# ---------------------------------------------------------------------------
# the keyboard focus guard
# ---------------------------------------------------------------------------

class _Widget:
    def __init__(self, cls: str) -> None:
        self._cls = cls

    def winfo_class(self) -> str:
        return self._cls


class _Root:
    """A toplevel stand-in whose focus can be pointed at any widget class."""

    def __init__(self, focused: str | None = None, raises: bool = False) -> None:
        self._focused = focused
        self._raises = raises

    def focus_get(self):
        if self._raises:
            raise RuntimeError("widget being destroyed")
        return None if self._focused is None else _Widget(self._focused)


def test_text_input_focused_recognises_entry_like_widgets():
    assert text_input_focused(_Root("Entry"))
    assert text_input_focused(_Root("TEntry"))
    assert text_input_focused(_Root("Text"))
    assert text_input_focused(_Root("TCombobox"))
    assert not text_input_focused(_Root("Canvas"))
    assert not text_input_focused(_Root(None))
    assert not text_input_focused(_Root(raises=True))


def test_real_tk_entry_classes_are_in_the_guard_list(root):
    """Guards the class STRINGS against real Tk, since the check above is
    string-based and a typo would silently disable the guard."""
    import tkinter as tk
    from tkinter import ttk

    assert tk.Entry(root).winfo_class() in TEXT_INPUT_CLASSES
    assert ttk.Entry(root).winfo_class() in TEXT_INPUT_CLASSES
    assert tk.Text(root).winfo_class() in TEXT_INPUT_CLASSES
    assert ttk.Combobox(root).winfo_class() in TEXT_INPUT_CLASSES
    assert tk.Canvas(root).winfo_class() not in TEXT_INPUT_CLASSES


def _screen(tmp_path, focused: str | None, episode_dir, marks=()):
    """A duck-typed `TimelineScreen` carrying only what the key handlers
    touch - the same stand-in shape `test_timeline_playback_lag.py` uses."""
    screen = types.SimpleNamespace(
        prompt=types.SimpleNamespace(active=False),
        _root=_Root(focused),
        canvas=types.SimpleNamespace(clear_pending=lambda: None,
                                     has_pending_corner=False),
        ticks=[_make_tick(100 + i) for i in range(6)],
        idx=2,
        episode_dir=episode_dir,
        labels_path=tmp_path / "labels.json",
        gt_boxes={},
        routes_root=tmp_path / "routes",
        _course_id=CourseId(COURSE, PLAN),
        _mode=MODE,
        _route_marks=list(marks),
        _route_status=types.SimpleNamespace(configure=lambda **kw: None),
        _refresh_gt_overlay=lambda: None,
        label_status=types.SimpleNamespace(configure=lambda **kw: None),
        _rebuild_route_rows=lambda: None,
        # Dense stand-in: every tick has a frame. The real screen refuses to
        # CREATE anything on a tick whose frame was pruned away
        # (`_refuse_without_frame`), which these handlers now go through.
        frames=np.zeros((6, 2, 2, 3), dtype=np.uint8),
    )
    screen._refuse_without_frame = types.MethodType(
        TimelineScreen._refuse_without_frame, screen)
    return screen


def test_typing_in_an_entry_does_not_write_a_no_ring_label(tmp_path):
    """Shipped behaviour until 2026-09-08: `n` is bound on the TOPLEVEL and
    Tk propagates key events upward, so typing a weights path into the side
    panel wrote "no ring visible" label records."""
    scr = _screen(tmp_path, "Entry", tmp_path / "ep")
    TimelineScreen._on_key_none(scr)
    assert not scr.labels_path.exists()
    assert scr.gt_boxes == {}

    scr = _screen(tmp_path, None, tmp_path / "ep")
    TimelineScreen._on_key_none(scr)
    assert scr.gt_boxes == {2: []}              # unfocused: the label IS written


def test_typing_in_an_entry_does_not_clear_a_label(tmp_path):
    scr = _screen(tmp_path, "TCombobox", tmp_path / "ep")
    scr.canvas.has_pending_corner = True
    cleared = []
    scr.canvas.clear_pending = lambda: cleared.append(True)
    TimelineScreen._on_key_clear(scr)
    assert cleared == []


def test_typing_in_an_entry_does_not_start_a_trim(tmp_path):
    scr = _screen(tmp_path, "Entry", tmp_path / "ep")
    scr._trim_start = None
    scr._trim_end = None
    scr._update_trim_ui = lambda: None
    TimelineScreen._on_key_trim(scr)
    assert scr._trim_start is None


def test_typing_in_an_entry_does_not_mark_a_ring(tmp_path):
    ep = tmp_path / "eps" / "g5_river_opt1"
    scr = _screen(tmp_path, "Spinbox", ep)
    TimelineScreen._on_key_mark_ring(scr)
    assert course_routes.marks(COURSE, MODE, str(ep), root=scr.routes_root) == []

    scr = _screen(tmp_path, None, ep)
    TimelineScreen._on_key_mark_ring(scr)
    stored = course_routes.marks(COURSE, MODE, str(ep), root=scr.routes_root)
    assert len(stored) == 1
    # the position and the join anchor come from the frame's own telemetry
    assert stored[0]["x"] == 102.0
    assert stored[0]["game_time"] == 102.0
    assert stored[0]["frame_idx"] == 2


def test_typing_in_an_entry_does_not_unmark_a_ring(tmp_path):
    ep = tmp_path / "eps" / "g5_river_opt1"
    routes = tmp_path / "routes"
    course_routes.save(COURSE, MODE, str(ep), [ring(0.0, 0.0, 102.0, 2)], root=routes)
    marks = course_routes.marks(COURSE, MODE, str(ep), root=routes)

    scr = _screen(tmp_path, "Entry", ep, marks=marks)
    TimelineScreen._on_key_unmark_ring(scr)
    assert course_routes.marks(COURSE, MODE, str(ep), root=routes) == marks

    scr = _screen(tmp_path, None, ep, marks=marks)
    TimelineScreen._on_key_unmark_ring(scr)
    assert course_routes.marks(COURSE, MODE, str(ep), root=routes) == []


def test_marking_a_frame_whose_telemetry_did_not_decode_is_refused(tmp_path):
    ep = tmp_path / "eps" / "g5_river_opt1"
    scr = _screen(tmp_path, None, ep)
    scr.ticks[2] = types.SimpleNamespace(telem=None)
    TimelineScreen._on_key_mark_ring(scr)
    assert course_routes.marks(COURSE, MODE, str(ep), root=scr.routes_root) == []


# ---------------------------------------------------------------------------
# modes (2026-09-08): a course has one route PER MODE
# ---------------------------------------------------------------------------
# `default` and `reverse` traverse the same world differently and `advanced`/
# `challenge` add checkpoints, so a course does not have one ring list. Nothing here
# derives one mode's route from another's.


def test_the_same_episode_name_in_two_modes_is_two_routes(tmp_path):
    course_routes.save(COURSE, "default", EPISODE, [ring(0.0, 0.0, 100.0, 1)],
                       root=tmp_path)
    course_routes.save(COURSE, "reverse", EPISODE,
                       [ring(9.0, 9.0, 100.0, 1), ring(8.0, 8.0, 200.0, 2)],
                       root=tmp_path)

    assert len(course_routes.marks(COURSE, "default", EPISODE, root=tmp_path)) == 1
    assert len(course_routes.marks(COURSE, "reverse", EPISODE, root=tmp_path)) == 2
    assert (tmp_path / COURSE / "default" / "g5_river_opt1.json").exists()
    assert (tmp_path / COURSE / "reverse" / "g5_river_opt1.json").exists()


def test_the_document_names_its_mode_as_well_as_its_path(tmp_path):
    """A file that is moved, copied or read on its own must still say which
    route it is."""
    path = course_routes.save(COURSE, "reverse", EPISODE,
                              [ring(0.0, 0.0, 100.0, 1)], root=tmp_path)
    assert json.loads(path.read_text())["mode"] == "reverse"


def test_sources_are_listed_per_mode_never_pooled(tmp_path):
    course_routes.save(COURSE, "default", EPISODE, [ring(0.0, 0.0, 1.0, 0)],
                       root=tmp_path)
    course_routes.save(COURSE, "reverse", "data/episodes/g6_river_reverse_opt1",
                       [ring(1.0, 0.0, 1.0, 0)], root=tmp_path)

    assert course_routes.sources(COURSE, "default", tmp_path) == ["g5_river_opt1"]
    assert course_routes.sources(COURSE, "reverse", tmp_path) == \
        ["g6_river_reverse_opt1"]
    assert course_routes.sources(COURSE, "advanced", tmp_path) == []
    # declaration order, so `default` leads rather than sorting alphabetically
    assert course_routes.modes(COURSE, tmp_path) == ["default", "reverse"]
    assert course_routes.courses(tmp_path) == [COURSE]


def test_an_unknown_mode_is_refused_rather_than_filed(tmp_path):
    with pytest.raises(ValueError):
        course_routes.save(COURSE, "backwards", EPISODE,
                           [ring(0.0, 0.0, 1.0, 0)], root=tmp_path)
    with pytest.raises(ValueError):
        course_routes.marks(COURSE, "", EPISODE, root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_trim_finds_a_marked_episode_in_any_mode(tmp_path):
    """`viewer.trim` knows the episode, not its course or its mode."""
    episodes, routes = tmp_path / "eps", tmp_path / "routes"
    ep = _write_episode(episodes)
    course_routes.save(COURSE, "reverse", str(ep), [ring(0.0, 0.0, 100.0, 2)],
                       root=routes)

    assert course_routes.has_marks(ep, routes)
    assert course_routes.route_files(ep, routes) == [
        routes / COURSE / "reverse" / "g5_river_opt1.json"]
    with pytest.raises(ValueError):
        trim_episode(ep, 1, 3, labels_path=None, routes_root=routes)


def test_the_mode_comes_from_the_episodes_own_manifest():
    """Not asked of the operator in the viewer: the manifest is the only
    record of which mode was flown, and a mode picked afterwards could
    disagree with it. A manifest without the field predates it."""
    assert course_routes.manifest_mode({"mode": "reverse"}) == "reverse"
    assert course_routes.manifest_mode({"course": COURSE}) == "default"
    assert course_routes.manifest_mode(None) == "default"
    with pytest.raises(ValueError):
        course_routes.manifest_mode({"mode": "sideways"})


# ---------------------------------------------------------------------------
# scripts/ring_map_stats.py - report only, and mode-aware
# ---------------------------------------------------------------------------

def _ring_map_stats():
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
    import ring_map_stats
    return ring_map_stats


def test_ring_map_stats_pairs_default_against_reverse_backwards(tmp_path, capsys):
    """The two modes are believed to share checkpoint locations in reverse
    order, so ring `i` of one is checked against ring `N-1-i` of the other -
    NOT `i` against `i`, which would report a real course as wildly
    inconsistent with itself."""
    stats = _ring_map_stats()
    positions = [(0.0, 0.0), (300.0, 0.0), (600.0, 0.0)]
    course_routes.save(COURSE, "default", EPISODE,
                       [ring(x, y, 100.0 + i, i) for i, (x, y) in enumerate(positions)],
                       root=tmp_path)
    course_routes.save(COURSE, "reverse", "data/episodes/g6_river_reverse_opt1",
                       [ring(x, y, 100.0 + i, i)
                        for i, (x, y) in enumerate(reversed(positions))],
                       root=tmp_path)

    stats.report_course(COURSE, tmp_path)
    out = capsys.readouterr().out

    assert "--- mode default ---" in out and "--- mode reverse ---" in out
    assert "default vs reverse" in out
    # i <-> N-1-i lines up exactly: every pair is 0.0 yd apart
    assert "     0.0      0.0      0.0" in out
    assert "COUNT MISMATCH" not in out


def test_ring_map_stats_reports_a_cross_mode_count_mismatch_and_stops(tmp_path,
                                                                      capsys):
    """"It might not be 1 to 1 on all courses" - so a mismatch is the finding,
    and the pairing is not attempted rather than silently truncated."""
    stats = _ring_map_stats()
    course_routes.save(COURSE, "default", EPISODE,
                       [ring(0.0, 0.0, 100.0, 0), ring(300.0, 0.0, 101.0, 1)],
                       root=tmp_path)
    course_routes.save(COURSE, "reverse", "data/episodes/g6_river_reverse_opt1",
                       [ring(300.0, 0.0, 100.0, 0)], root=tmp_path)

    stats.report_course(COURSE, tmp_path)
    out = capsys.readouterr().out

    assert "COUNT MISMATCH - these two modes do not have the same number" in out
    assert "Not paired" in out


def test_ring_map_stats_never_compares_across_modes_as_repeats(tmp_path, capsys):
    """Within-mode cross-checks stay within their mode: a `default` run and a
    `reverse` run are not two passes over the same ring list."""
    stats = _ring_map_stats()
    course_routes.save(COURSE, "default", EPISODE, [ring(0.0, 0.0, 100.0, 0)],
                       root=tmp_path)
    course_routes.save(COURSE, "reverse", "data/episodes/g6_river_reverse_opt1",
                       [ring(0.0, 0.0, 100.0, 0)], root=tmp_path)

    stats.report_course(COURSE, tmp_path)
    out = capsys.readouterr().out

    assert out.count("only one source in this mode") == 2
    assert "per-index distance between sources" not in out


def test_the_viewer_opens_an_unplanned_episode_without_crashing(tmp_path):
    """`course_routes` refuses an inferred course, and `_load_route_marks` runs
    when an episode is OPENED - so it must read an unplanned episode as "no
    marks" rather than let that refusal crash the timeline."""
    from types import SimpleNamespace
    from mountnav.viewer.timeline_screen import TimelineScreen
    for source in (CENTROID, NO_SOURCE):
        fake = SimpleNamespace(_course_id=CourseId("g6_azure_default_opt1", source),
                               _mode=MODE, episode_dir=EPISODE, routes_root=tmp_path)
        assert TimelineScreen._load_route_marks(fake) == []
    assert list(tmp_path.iterdir()) == []
