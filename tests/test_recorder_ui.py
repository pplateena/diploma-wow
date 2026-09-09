"""Recorder-UI identity guard (2026-08-27).

The incident: "Fill next from plan" offered `g5_wild_opt2`
(clean-optimal / sandstone_drake) and set `out` to
`data/episodes/g5_wild_opt2`. The operator actually wanted `g5_wild_bad1`, so
they changed `section` to `clean-bad` and `mount` to `obsidian_worldbreaker`
in the form - and did not change `out`. A 22 GiB recording landed in
`data/episodes/g5_wild_opt2` with a manifest saying `clean-bad`, and
`_add_to_plan_if_new` then rewrote the PLAN row for `g5_wild_opt2` to
`clean-bad` too, so the plan described a run that was never flown under that
name. Nothing warned.

`section` is what the gen5 training guard admits or refuses on, so a run
recorded under the wrong one is silently excluded from training or silently
mixed into the wrong pool. Getting it right at record time is the root of that.

Tested at the logic level: `reconcile_form_with_plan` is a pure function, and
`_on_start` / `_add_to_plan_if_new` are exercised as the REAL methods bound to
a duck-typed stand-in (the same pattern as test_live_control_ui.py) - no
display, and crucially no `RecorderApp`, which would write to the real
`DEFAULT_PLAN_PATH`.
"""
from __future__ import annotations

import os
import queue
from pathlib import Path

import pytest

from mountnav.recorder.plan import PlanEntry, load_plan, save_plan
from mountnav.recorder.ui import RecorderApp, reconcile_form_with_plan

OPT2 = PlanEntry(course="wild_preserve_stalom", mount="sandstone_drake",
                 run_hint="g5_wild_opt2", section="clean-optimal")
BAD1 = PlanEntry(course="wild_preserve_stalom", mount="obsidian_worldbreaker",
                 run_hint="g5_wild_bad1", section="clean-bad")
OPT1 = PlanEntry(course="wild_preserve_stalom", mount="quilan",
                 run_hint="g5_wild_opt1", section="clean-optimal")

GEN5 = [OPT1, OPT2, BAD1]


def _reconcile(plan, entry_fields: dict, out_name: str, root: Path,
               recorded=frozenset()):
    return reconcile_form_with_plan(
        plan, entry_fields["course"], entry_fields["mount"],
        entry_fields["section"], entry_fields.get("mode", "default"),
        root / out_name, recorded=recorded,
    )


def _form(entry: PlanEntry, **overrides) -> dict:
    return {"course": entry.course, "mount": entry.mount,
            "section": entry.section, "mode": entry.mode, **overrides}


# ---------------------------------------------------------------------------
# 1. reconcile_form_with_plan
# ---------------------------------------------------------------------------

def test_untouched_fill_from_plan_records_unchanged(tmp_path):
    v = _reconcile(GEN5, _form(OPT2), "g5_wild_opt2", tmp_path)

    assert (v.ok, v.moved) == (True, False)
    assert v.out_dir == tmp_path / "g5_wild_opt2"
    assert v.messages == ()


def test_a_run_the_plan_has_never_heard_of_is_not_second_guessed(tmp_path):
    # a hand-typed run: no plan row for `out`, so the form is trivially the
    # truth and `_add_to_plan_if_new` will append it
    v = _reconcile(GEN5, {"course": "river_rapids", "mount": "quilan",
                          "section": "clean-bad", "mode": "default"},
                   "run99", tmp_path)

    assert (v.ok, v.moved, v.out_dir) == (True, False, tmp_path / "run99")


def test_the_incident_moves_out_to_the_run_the_fields_name(tmp_path):
    """THE incident, exactly: filled from plan as g5_wild_opt2, then section
    and mount changed to fly g5_wild_bad1, `out` left alone."""
    v = _reconcile(GEN5, _form(OPT2, section="clean-bad",
                               mount="obsidian_worldbreaker"),
                   "g5_wild_opt2", tmp_path)

    assert v.ok is True
    assert v.moved is True
    assert v.out_dir == tmp_path / "g5_wild_bad1"
    joined = "\n".join(v.messages)
    assert "g5_wild_opt2 -> g5_wild_bad1" in joined
    # both sides of both disagreeing fields are named
    assert "'clean-bad'" in joined and "'clean-optimal'" in joined
    assert "'obsidian_worldbreaker'" in joined and "'sandstone_drake'" in joined


def test_it_refuses_rather_than_writing_into_an_already_recorded_run(tmp_path):
    v = _reconcile(GEN5, _form(OPT2, section="clean-bad",
                               mount="obsidian_worldbreaker"),
                   "g5_wild_opt2", tmp_path, recorded={"g5_wild_bad1"})

    assert v.ok is False
    assert v.moved is False
    assert v.out_dir == tmp_path / "g5_wild_opt2"  # untouched
    assert "REFUSED" in v.messages[0]
    assert "already has an episode directory" in "\n".join(v.messages)


def test_fields_matching_no_planned_run_are_refused_not_guessed(tmp_path):
    v = _reconcile(GEN5, _form(OPT2, section="clean-bad"),
                   "g5_wild_opt2", tmp_path)

    assert v.ok is False
    joined = "\n".join(v.messages)
    assert "REFUSED" in joined
    assert "section: form says 'clean-bad', plan row 'g5_wild_opt2' says " \
           "'clean-optimal'" in joined
    assert "no planned run matches" in joined


def test_ambiguous_fields_are_refused_and_the_candidates_named(tmp_path):
    dup = PlanEntry(course=BAD1.course, mount=BAD1.mount,
                    run_hint="g5_wild_bad2", section=BAD1.section)
    v = _reconcile([*GEN5, dup], _form(BAD1), "g5_wild_opt2", tmp_path)

    assert v.ok is False
    joined = "\n".join(v.messages)
    assert "2 planned runs match" in joined
    assert "g5_wild_bad1" in joined and "g5_wild_bad2" in joined


def test_a_wrong_course_alone_is_caught_too(tmp_path):
    v = _reconcile(GEN5, _form(OPT2, course="river_rapids"),
                   "g5_wild_opt2", tmp_path)

    assert v.ok is False
    assert "course: form says 'river_rapids'" in "\n".join(v.messages)


# ---------------------------------------------------------------------------
# 2. the real methods, on a stand-in
# ---------------------------------------------------------------------------

class _Var:
    def __init__(self, value=""):
        self._v = value

    def get(self):
        return self._v

    def set(self, value):
        self._v = value


class _Widget:
    def configure(self, **kwargs):
        self.kwargs = kwargs


class _StubApp:
    """Duck-typed stand-in carrying the REAL methods under test."""

    _on_start = RecorderApp._on_start
    _on_fill_plan = RecorderApp._on_fill_plan
    _on_identity_changed = RecorderApp._on_identity_changed
    _set_suggested_out = RecorderApp._set_suggested_out
    _warn_on_course_key_collision = RecorderApp._warn_on_course_key_collision
    _known_courses = RecorderApp._known_courses
    _add_to_plan_if_new = RecorderApp._add_to_plan_if_new
    _refresh_plan_if_changed = RecorderApp._refresh_plan_if_changed
    _load_plan_now = RecorderApp._load_plan_now

    def __init__(self, plan_path: Path, out_dir: Path):
        self._plan_path = plan_path
        # never the real data/episodes/ - `_on_fill_plan` reads this root
        self._episodes_root = out_dir.parent
        self._plan_mtime = None
        self._plan = []
        self._fill_cursor = None
        self._suggested_out = None
        self._warned_course_keys = set()
        self._load_plan_now()
        self.grabber = object()
        self.input_reader = object()
        self._record_thread = None
        self._stop_event = None
        self._t_session_start = 0.0
        self._q: queue.Queue = queue.Queue()
        self.logs: list[tuple[str, bool]] = []
        self.course_var = _Var()
        self.mount_var = _Var()
        self.section_var = _Var()
        self.mode_var = _Var("default")
        self.out_var = _Var(str(out_dir))
        self.fov_var = _Var("90")
        self.seconds_var = _Var("")
        self.backend_var = _Var("portal")
        self.speed_rule_var = _Var(False)
        self.in_race_var = _Var(False)
        self.start_btn = _Widget()
        self.stop_btn = _Widget()
        self.fill_btn = _Widget()
        self.session_status = _Widget()

    def _refresh_combobox_values(self):
        pass

    def _log(self, msg, error=False):
        self.logs.append((msg, error))

    # -- helpers for the tests -------------------------------------------
    def fill_from_plan(self, entry: PlanEntry, episodes_root: Path):
        """What `_on_fill_plan` does to the form, without the Tk widgets."""
        self._suggested_out = None
        self.course_var.set(entry.course)
        self.mount_var.set(entry.mount)
        self.section_var.set(entry.section)
        self.mode_var.set(entry.mode)
        self.out_var.set(str(episodes_root / entry.run_hint))

    #: `_warn_on_course_key_collision` only speaks when there is a log to
    #: speak into (on the real app that is the Tk text widget, which does not
    #: exist yet while the form is being built).
    log = True

    @property
    def log_text(self) -> str:
        return "\n".join(m for m, _ in self.logs)


@pytest.fixture
def app(tmp_path, monkeypatch):
    plan_path = tmp_path / "course_plan_gen5.json"
    save_plan(list(GEN5), plan_path)
    episodes = tmp_path / "episodes"
    episodes.mkdir()
    recorded_calls: list[tuple] = []

    def fake_record_episode(grabber, input_reader, out_dir, manifest_extra, **kw):
        recorded_calls.append((Path(out_dir), dict(manifest_extra)))
        return {"n_frames": 1, "decode_failures": 0, "dropped_tick_fraction": 0.0}

    monkeypatch.setattr("mountnav.recorder.ui.record_episode", fake_record_episode)
    stub = _StubApp(plan_path, episodes / "unused")
    stub.recorded_calls = recorded_calls
    stub.episodes = episodes
    stub.plan_path = plan_path
    return stub


def _drain(app):
    if app._record_thread is not None:
        app._record_thread.join(timeout=5.0)
        assert not app._record_thread.is_alive()


def test_incident_start_does_not_record_under_the_wrong_identity(app):
    """Fill from plan (g5_wild_opt2), change section+mount, press Start.

    The recording must NOT land in `g5_wild_opt2` carrying a `clean-bad`
    manifest, and the plan row for `g5_wild_opt2` must still say what it said.
    """
    app.fill_from_plan(OPT2, app.episodes)
    app.section_var.set("clean-bad")
    app.mount_var.set("obsidian_worldbreaker")

    app._on_start()
    _drain(app)

    assert len(app.recorded_calls) == 1
    out_dir, manifest = app.recorded_calls[0]
    # the run recorded is the one the FIELDS name, never opt2-with-bad1's tags
    assert out_dir == app.episodes / "g5_wild_bad1"
    assert manifest["section"] == "clean-bad"
    assert manifest["mount"] == "obsidian_worldbreaker"
    assert app.out_var.get() == str(app.episodes / "g5_wild_bad1")
    assert "out moved: g5_wild_opt2 -> g5_wild_bad1" in app.log_text
    # and the plan is untouched - no row rewritten, none appended
    assert load_plan(app.plan_path) == list(GEN5)


def test_start_refuses_when_the_fields_name_no_planned_run(app):
    app.fill_from_plan(OPT2, app.episodes)
    app.section_var.set("clean-bad")  # opt2's mount kept -> matches nothing

    app._on_start()
    _drain(app)

    assert app.recorded_calls == []
    assert app._record_thread is None
    assert "REFUSED" in app.log_text
    assert "plan row 'g5_wild_opt2' says 'clean-optimal'" in app.log_text
    assert load_plan(app.plan_path) == list(GEN5)


def test_start_refuses_when_the_target_run_is_already_recorded(app):
    (app.episodes / "g5_wild_bad1").mkdir()
    app.fill_from_plan(OPT2, app.episodes)
    app.section_var.set("clean-bad")
    app.mount_var.set("obsidian_worldbreaker")

    app._on_start()
    _drain(app)

    assert app.recorded_calls == []
    assert "already has an episode directory" in app.log_text
    assert app.out_var.get() == str(app.episodes / "g5_wild_opt2")  # untouched


def test_untouched_fill_from_plan_still_records_where_it_said(app):
    app.fill_from_plan(BAD1, app.episodes)

    app._on_start()
    _drain(app)

    out_dir, manifest = app.recorded_calls[0]
    assert out_dir == app.episodes / "g5_wild_bad1"
    assert manifest["section"] == "clean-bad"
    assert load_plan(app.plan_path) == list(GEN5)


def test_a_hand_typed_run_is_still_appended_to_the_plan(app):
    app.course_var.set("river_rapids")
    app.mount_var.set("quilan")
    app.section_var.set("clean-bad")
    app.out_var.set(str(app.episodes / "run99"))

    app._on_start()
    _drain(app)

    assert app.recorded_calls[0][0] == app.episodes / "run99"
    plan = load_plan(app.plan_path)
    assert plan[:3] == list(GEN5)
    assert plan[3] == PlanEntry(course="river_rapids", mount="quilan",
                                run_hint="run99", section="clean-bad")


def test_add_to_plan_if_new_refuses_instead_of_rewriting_a_row(app):
    """The plan corruption itself: the old code UPDATED the existing row's
    section from the form, which is how `g5_wild_opt2` came to be described as
    a `clean-bad` run it was never flown as."""
    ok = app._add_to_plan_if_new("wild_preserve_stalom", "sandstone_drake",
                                 "g5_wild_opt2", "clean-bad", "default")

    assert ok is False
    assert load_plan(app.plan_path) == list(GEN5)
    assert "REFUSED" in app.log_text
    assert "section: form says 'clean-bad', plan says 'clean-optimal'" in app.log_text


def test_add_to_plan_if_new_is_a_no_op_when_the_row_agrees(app):
    assert app._add_to_plan_if_new(OPT2.course, OPT2.mount, OPT2.run_hint,
                                   OPT2.section, OPT2.mode) is True
    assert load_plan(app.plan_path) == list(GEN5)


# ---------------------------------------------------------------------------
# 3. "Fill next from plan" cycles (2026-08-27)
# ---------------------------------------------------------------------------
# The button used to offer `next_unrecorded_entry`, i.e. the FIRST plan row
# with no episode directory. Filling the form creates no directory, so every
# press returned the identical row and the only way to reach any other planned
# run was to hand-edit the fields - the hand-edit that produced the incident
# tested above. Repeated presses must walk the outstanding runs instead.


def _press(app) -> str:
    """One press of "Fill next from plan"; returns the run_hint it offered."""
    app._on_fill_plan()
    return Path(app.out_var.get()).name


def _rewrite_plan(app, entries) -> None:
    """Change the plan on disk the way the user's own editor would, with an
    mtime the UI's mtime check is guaranteed to notice."""
    save_plan(list(entries), app.plan_path)
    st = app.plan_path.stat()
    os.utime(app.plan_path, (st.st_atime, st.st_mtime + 10))


def test_repeated_presses_walk_the_unrecorded_entries(app):
    (app.episodes / "g5_wild_opt1").mkdir()  # as in the real gen5 plan

    assert [_press(app) for _ in range(3)] == [
        "g5_wild_opt2", "g5_wild_bad1", "g5_wild_opt2"]
    # the whole form follows the row, not just `out`
    assert app.course_var.get() == OPT2.course
    assert app.mount_var.get() == OPT2.mount
    assert app.section_var.get() == OPT2.section
    assert "filled from plan (1/2):" in app.log_text
    assert "filled from plan (2/2):" in app.log_text
    assert str(app.plan_path) in app.log_text


def test_the_cycle_wraps_at_the_end_of_the_plan(app):
    assert [_press(app) for _ in range(4)] == [
        "g5_wild_opt1", "g5_wild_opt2", "g5_wild_bad1", "g5_wild_opt1"]
    assert "filled from plan (3/3):" in app.log_text


def test_one_outstanding_entry_keeps_being_offered(app):
    (app.episodes / "g5_wild_opt1").mkdir()
    (app.episodes / "g5_wild_bad1").mkdir()

    assert [_press(app) for _ in range(3)] == ["g5_wild_opt2"] * 3
    # a one-item cycle is not a complaint: it reads as 1/1, and nothing is
    # logged as an error
    assert app.log_text.count("filled from plan (1/1):") == 3
    assert not any(is_err for _, is_err in app.logs)


def test_nothing_outstanding_leaves_the_form_alone(app):
    for entry in GEN5:
        (app.episodes / entry.run_hint).mkdir()
    app.course_var.set("typed_by_hand")
    app.out_var.set(str(app.episodes / "run99"))

    app._on_fill_plan()

    assert app.log_text == "every planned run already has a recording"
    assert app.course_var.get() == "typed_by_hand"
    assert app.out_var.get() == str(app.episodes / "run99")
    assert app._fill_cursor is None


def test_the_cursor_survives_a_plan_reload(app):
    assert [_press(app), _press(app)] == ["g5_wild_opt1", "g5_wild_opt2"]

    _rewrite_plan(app, GEN5)  # same rows, new mtime -> reloaded from disk

    assert _press(app) == "g5_wild_bad1"  # continues, does not restart
    assert "filled from plan (3/3):" in app.log_text


def test_a_new_recording_landing_on_disk_restarts_the_cycle(app):
    assert [_press(app), _press(app)] == ["g5_wild_opt1", "g5_wild_opt2"]

    (app.episodes / "g5_wild_opt2").mkdir()  # the run just got recorded

    # opt2 is no longer outstanding, so the cursor has nothing to advance
    # from: the cycle restarts at the first run still to fly, rather than
    # skipping to bad1 and leaving opt1 unreachable
    assert _press(app) == "g5_wild_opt1"
    assert "filled from plan (1/2):" in app.log_text


def test_a_shrinking_plan_does_not_leave_the_cursor_past_the_end(app):
    assert [_press(app) for _ in range(3)][-1] == "g5_wild_bad1"

    _rewrite_plan(app, [OPT1])  # the other two rows deleted by hand

    assert _press(app) == "g5_wild_opt1"
    assert "filled from plan (1/1):" in app.log_text
    assert _press(app) == "g5_wild_opt1"


# ---------------------------------------------------------------------------
# 4. mode, and the suggested run name (2026-09-08, atlas)
# ---------------------------------------------------------------------------
# `mode` has exactly the property `section` has: nothing in a finished
# recording says which race mode was flown, and `default` / `reverse` are
# different routes over the same world. So it is an identity field, it is
# written into the manifest, and it is part of the generated name.


def test_mode_is_an_identity_field_like_section(tmp_path):
    """A form that says `reverse` against a plan row that says `default` is
    the same disagreement as a wrong section - refused, not recorded."""
    v = _reconcile(GEN5, _form(OPT2, mode="reverse"), "g5_wild_opt2", tmp_path)

    assert v.ok is False
    assert "mode: form says 'reverse', plan row 'g5_wild_opt2' says 'default'" \
        in "\n".join(v.messages)


def test_the_fields_can_move_out_to_the_other_mode_of_the_same_course(tmp_path):
    """The two modes of one course are two planned runs. Changing only `mode`
    must land in the run the fields name, exactly as changing only `section`
    does."""
    rev = PlanEntry(course=OPT2.course, mount=OPT2.mount,
                    run_hint="g6_wild_reverse_opt1", section=OPT2.section,
                    mode="reverse")

    v = _reconcile([*GEN5, rev], _form(OPT2, mode="reverse"), "g5_wild_opt2",
                   tmp_path)

    assert (v.ok, v.moved) == (True, True)
    assert v.out_dir == tmp_path / "g6_wild_reverse_opt1"


def test_the_manifest_records_the_mode(app):
    app.course_var.set("river_rapids")
    app.mount_var.set("quilan")
    app.section_var.set("clean-optimal")
    app.mode_var.set("reverse")
    app.out_var.set(str(app.episodes / "g6_river_reverse_opt1"))

    app._on_start()
    _drain(app)

    _, manifest = app.recorded_calls[0]
    assert manifest["mode"] == "reverse"
    assert manifest["section"] == "clean-optimal"
    # and the plan row it appended says the same
    row = next(e for e in load_plan(app.plan_path)
               if e.run_hint == "g6_river_reverse_opt1")
    assert (row.mode, row.section) == ("reverse", "clean-optimal")


def test_an_unknown_mode_is_refused_before_anything_is_recorded(app):
    app.course_var.set("river_rapids")
    app.mount_var.set("quilan")
    app.section_var.set("clean-optimal")
    app.mode_var.set("backwards")
    app.out_var.set(str(app.episodes / "run99"))

    app._on_start()
    _drain(app)

    assert app.recorded_calls == []
    assert "mode must be one of" in app.log_text
    assert load_plan(app.plan_path) == list(GEN5)


def test_out_is_offered_as_the_generated_name(app):
    """The operator confirms a name rather than typing one."""
    app.out_var.set("")
    app.course_var.set("vakthros_ascent")
    app.section_var.set("clean-optimal")
    app.mode_var.set("default")
    app._on_identity_changed()

    assert app.out_var.get() == str(app.episodes / "g6_vakthros_default_opt1")

    app.mode_var.set("reverse")
    app._on_identity_changed()

    assert app.out_var.get() == str(app.episodes / "g6_vakthros_reverse_opt1")


def test_the_suggestion_never_overwrites_a_name_the_operator_chose(app):
    app.course_var.set("vakthros_ascent")
    app.section_var.set("clean-optimal")
    app.out_var.set(str(app.episodes / "typed_by_hand"))

    app._on_identity_changed()

    assert app.out_var.get() == str(app.episodes / "typed_by_hand")


def test_filling_from_plan_keeps_the_plans_own_name(app):
    """`_on_fill_plan` asserts which run this is; the generator must not
    then rewrite `out` when the fields it watches change underneath it."""
    app.fill_from_plan(OPT2, app.episodes)
    app._on_identity_changed()

    assert app.out_var.get() == str(app.episodes / "g5_wild_opt2")


def test_a_historical_section_leaves_out_alone_rather_than_inventing_a_token(app):
    """`clean-bad` is still selectable (the plan uses it) but has no run-name
    abbreviation, so there is no name to suggest - and no made-up one."""
    app.out_var.set("")
    app.course_var.set("vakthros_ascent")
    app.section_var.set("clean-bad")

    app._on_identity_changed()

    assert app.out_var.get() == ""


def test_the_runN_fallback_is_replaced_by_the_generated_name(app):
    """`out` starts as the plain `runN` suggestion (no course is typed yet, so
    no name can be generated). That fallback is still OURS, so the first
    course typed replaces it rather than leaving a name that says nothing."""
    app._set_suggested_out(app.episodes / "run42")
    app.course_var.set("wild_preserve_stalom")
    app.section_var.set("clean-optimal")
    app.mode_var.set("default")

    app._on_identity_changed()

    assert app.out_var.get() == str(app.episodes / "g6_wild_default_opt1")
