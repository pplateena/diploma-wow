"""The frame-selection screen, driven through the real widget (2026-08-26).

The point of the screen is that the selection criterion is *configuration*.
So what is pinned is the path from form to `TargetSpec` to plan to frame
list, that the three model choices (select / compare / suggest) stay
independent, that a cache run is explicit and cancellable, and that the form
survives the screen being destroyed.

Driven through a withdrawn Tk root, following `test_class_prompt.py` -
nothing appears on screen. Preferences are monkeypatched to a tmp file:
never `PREFS_PATH`, and never the real `data/label_view_prefs.json`, which
is a live labelling session's own state.

Workers are run inline (`_run_worker` replaced) rather than really threaded,
so a test drains the same event queue the UI does without racing it.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from mountnav.viewer import targeting_screen as ts
from mountnav.viewer.targeting_screen import TargetingScreen

tk = pytest.importorskip("tkinter")

#: These build only withdrawn windows, but "withdrawn" is a promise about
#: this code and not about Tk, and the suite gets run while the user is
#: labelling or flying - one stray window is worth an env var.

FP_A, FP_B = "1" * 32, "9" * 32


# `root` - a withdrawn top-level window, one per test - comes from
# `tests/conftest.py`, which shares one Tcl interpreter across the session
# and honours `MOUNTNAV_NO_GUI_TESTS`.


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    """A tmp preferences file, wired in where the screen imported the
    functions - never `PREFS_PATH`, which the real screen would still read
    through its own default argument."""
    path = tmp_path / "prefs.json"

    def _load(*_a, **_k) -> dict:
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(values, *_a, **_k) -> None:
        path.write_text(json.dumps({**_load(), **values}, indent=2))

    monkeypatch.setattr(ts, "load_prefs", _load)
    monkeypatch.setattr(ts, "save_prefs", _save)
    return _load


@pytest.fixture
def world(tmp_path):
    """Two detection roots holding one identically-named variant each - the
    2026-08-26 collision - plus episodes on three courses."""
    det, eps = tmp_path / "detections", tmp_path / "episodes"
    name = "density_p098"
    #: (episode, course origin, whether the rings were detected)
    layout = [("run1", (0.0, 0.0)), ("run2", (10.0, 0.0)),
              ("ev2_far", (9000.0, 0.0))]
    for root_name, md5 in (("hybrid", FP_A), ("hybrid_lab2", FP_B)):
        for ep, _origin in layout:
            d = det / root_name / name / ep
            d.mkdir(parents=True)
            (d / "detections.jsonl").write_text("\n".join(
                json.dumps({"seq": 1000 + i,
                            "classes": [{"cls": "current", "present": False},
                                        {"cls": "next", "present": False}]})
                for i in range(120)) + "\n")
        (det / root_name / name / "meta.json").write_text(json.dumps({
            "written_at": f"2026-08-26 0{1 if md5 == FP_A else 2}:00:00",
            "episodes": [e for e, _o in layout],
            "lineage": {"yolo": {"name": f"yolo_2class{'_lab2' if md5 == FP_B else ''}.pt",
                                 "md5": md5}, "heads": {}}}))
    for ep, origin in layout:
        d = eps / ep
        d.mkdir(parents=True)
        (d / "ticks.jsonl").write_text("\n".join(
            json.dumps({"seq": 1000 + i,
                        "telem": {"x": origin[0] + i * 0.1, "y": origin[1]}})
            for i in range(120)) + "\n")
    labels = tmp_path / "ring_bboxes.json"
    labels.write_text(json.dumps(
        [{"episode": f"{eps / 'run1'}", "frame_idx": i, "boxes": []}
         for i in range(5)]))
    return det, eps, labels


@pytest.fixture
def screen(root, prefs, world):
    det, eps, labels = world
    built: list = []
    scr = TargetingScreen(root, on_back=lambda: built.append("back"),
                          on_start_frames=built.append,
                          episodes_root=eps, labels_path=labels,
                          stage="hybrid", detections_root=det,
                          on_suggest_variant=lambda ref: built.append(("suggest", ref)))
    # workers inline: the queue and every handler are exercised exactly as
    # the UI drains them, without a thread to race
    scr._run_worker = lambda work: work(
        lambda kind, payload=None: scr._events.put((kind, payload)))
    scr.built = built
    yield scr
    scr.destroy()


def _pick(scr, combo_var, root_name: str) -> None:
    """Select the variant belonging to `root_name` in a combobox."""
    label = next(v.label for v in scr._variants if v.root == root_name)
    combo_var.set(label)


def _mix(scr, **weights) -> None:
    for name, var in scr._weight_vars.items():
        var.set(str(weights.get(name, 0)))


# --- model selection --------------------------------------------------------

def test_both_detector_generations_are_offered_with_their_fingerprints(screen):
    """Two variants whose DIRECTORY NAMES are byte-identical - the entries
    have to be told apart by something, and the only something is the
    weights fingerprint out of meta.json."""
    labels = [v.label for v in screen._variants]
    assert len(labels) == 2 and len(set(labels)) == 2
    assert any(FP_B[:8] in lbl and "lab2" in lbl for lbl in labels)


def test_the_name_collision_is_reported_on_the_screen(screen):
    assert list(screen._collisions) == ["density_p098"]


def test_select_compare_and_suggest_are_three_independent_choices(screen):
    """A detector comparison IS labelling frames one detector picked while
    being shown what a second proposes - impossible if they are one
    setting."""
    _pick(screen, screen.select_var, "hybrid")
    _pick(screen, screen.open_var, "hybrid_lab2")
    _pick(screen, screen.suggest_var, "hybrid_lab2")
    _mix(screen, any_frame=1)
    spec, error = screen._build_spec()
    assert not error
    assert spec.variant == "hybrid/density_p098"
    assert spec.open_variant == "hybrid_lab2/density_p098"
    screen._apply_suggest()
    assert ("suggest", "hybrid_lab2/density_p098") in screen.built


def test_suggest_from_defaults_to_whatever_is_being_selected_from(screen):
    _pick(screen, screen.select_var, "hybrid_lab2")
    screen.suggest_var.set(ts._SAME)
    screen._apply_suggest()
    assert ("suggest", "hybrid_lab2/density_p098") in screen.built


def test_applying_a_suggestion_with_nothing_picked_says_so(screen):
    screen.select_var.set("")
    screen.suggest_var.set(ts._SAME)
    screen._apply_suggest()
    assert not screen.built and "pick a variant" in screen.status.cget("text")


# --- the form is the spec ----------------------------------------------------

def test_the_form_becomes_a_spec(screen):
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, blackout=60, marginal=25, flicker=15)
    _pick(screen, screen.open_var, "hybrid_lab2")
    screen.count_var.set("240")
    screen.cap_var.set("12")
    screen.gap_var.set("40")
    screen.exclude_var.set(False)
    screen.backfill_var.set(False)
    spec, error = screen._build_spec()
    assert not error
    # the form takes percentages; the spec stores shares summing to 1
    assert spec.mix == {"blackout": 0.6, "marginal": 0.25, "flicker": 0.15}
    assert (spec.count, spec.max_per_episode, spec.min_gap) == (240, 12, 40)
    assert spec.exclude_labelled is False and spec.backfill is False


def test_a_criterions_own_knobs_are_fields_not_constants(screen):
    """`blackout` reads `long`; a criterion registered tomorrow with a knob
    called something else gets a field with no UI code written for it."""
    assert "blackout.long" in screen._param_vars
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, blackout=1)
    screen._param_vars["blackout.long"].set("45")
    spec, _error = screen._build_spec()
    assert spec.params["blackout"] == {"long": 45}
    assert isinstance(spec.params["blackout"]["long"], int)


def test_the_forms_own_validation_is_the_specs(screen):
    """`marginal` without a second variant, an unparseable weight, an empty
    mix - each names itself rather than falling back to a default."""
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, marginal=1)
    screen.open_var.set(ts._NONE)
    spec, error = screen._build_spec()
    # buildable but not plannable: it is still what the user typed, so it is
    # still what gets remembered
    assert spec is not None and "open" in error

    _mix(screen)
    assert "empty" in screen._build_spec()[1]

    # a field that does not PARSE is different - there is nothing to build
    _mix(screen, any_frame=1)
    screen.count_var.set("many")
    assert screen._build_spec() == (None, "total / max-per-episode / min-gap "
                                          "must be integers")


def test_an_invalid_form_is_refused_for_planning_but_still_remembered(screen, prefs):
    """A form abandoned mid-edit used to come back empty next session: the
    spec was only stored when it validated."""
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, marginal=1)
    screen.open_var.set(ts._NONE)
    screen.cap_var.set("19")
    screen._plan()
    assert screen._planned == [] and "open" in screen.status.cget("text")
    screen._remember()
    assert prefs()[ts.SPEC_KEY]["max_per_episode"] == 19


def test_no_variant_picked_is_refused_rather_than_guessed(screen):
    screen.select_var.set("")
    _mix(screen, any_frame=1)
    assert "pick a variant" in screen._build_spec()[1]


# --- scope -------------------------------------------------------------------

def test_scope_resolves_to_an_explicit_episode_list(screen):
    _pick(screen, screen.select_var, "hybrid")
    screen.scope_var.set("all")
    assert set(screen._scope_episodes()) == {"run1", "run2", "ev2_far"}
    screen.scope_var.set("episode")
    screen.episode_var.set("run2")
    assert screen._scope_episodes() == ["run2"]


def test_how_an_episode_was_flown_filters_the_scope(screen):
    """The clean and policy populations differ by ~20pp in detection rate,
    so which of them a batch is drawn from decides what it is a
    distribution over."""
    _pick(screen, screen.select_var, "hybrid")
    screen.scope_var.set("all")
    screen._group_vars["policy"].set(False)
    screen._group_vars["dagger"].set(False)
    assert set(screen._scope_episodes()) == {"run1", "run2"}
    screen._group_vars["clean"].set(False)
    screen._group_vars["policy"].set(True)
    assert screen._scope_episodes() == ["ev2_far"]


def test_course_scope_needs_grouping_first_and_then_leads_with_coverage(screen):
    """The listing the course round needed: least-labelled course first,
    with its label count in the entry - the fact no episode-level count
    could produce."""
    _pick(screen, screen.select_var, "hybrid")
    screen.scope_var.set("course")
    assert screen._scope_episodes() == []          # nothing grouped yet
    screen._group_courses()
    screen._poll()
    values = list(screen.course_combo.cget("values"))
    assert len(values) == 2
    assert values[0].startswith("ev2_far") and "0 labels" in values[0]
    assert "ZERO labels on ev2_far" in screen.status.cget("text")
    screen.course_var.set(values[1])               # the run1/run2 course
    assert set(screen._scope_episodes()) == {"run1", "run2"}


# --- planning ----------------------------------------------------------------

def test_planning_produces_a_frame_list_the_labeler_can_open(screen):
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, any_frame=1)
    screen.count_var.set("30")
    screen.cap_var.set("10")
    screen.gap_var.set("5")
    screen._plan()
    screen._poll()
    assert len(screen._planned) == 30
    assert screen.start_btn.cget("state") == "normal"
    fl = screen._frame_list()
    assert len(fl) == 30 and all(p.name in {"run1", "run2", "ev2_far"}
                                 for p, _i in fl.frames)
    screen._start()
    assert any(getattr(b, "frames", None) for b in screen.built)


def test_the_report_says_what_was_available_before_quotas(screen):
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, any_frame=1)
    screen.count_var.set("6")
    screen.cap_var.set("2")
    screen.gap_var.set("1")
    screen._plan()
    screen._poll()
    text = screen.report.get("1.0", "end")
    assert "available BEFORE quotas" in text and "360 candidates" in text
    assert FP_A[:8] in text          # which detector this batch is against


def test_already_labelled_frames_are_left_out_when_asked(screen):
    _pick(screen, screen.select_var, "hybrid")
    screen.scope_var.set("episode")
    screen.episode_var.set("run1")
    _mix(screen, any_frame=1)
    screen.count_var.set("200")
    screen.cap_var.set("200")
    screen.gap_var.set("1")
    screen.exclude_var.set(True)
    screen._plan()
    screen._poll()
    picked = {r["frame_idx"] for r in screen._planned}
    assert picked.isdisjoint({0, 1, 2, 3, 4})       # the five labelled ones
    screen.exclude_var.set(False)
    screen._plan()
    screen._poll()
    assert not {r["frame_idx"] for r in screen._planned}.isdisjoint({0, 1, 2})


def test_starting_or_saving_before_planning_says_why(screen):
    """No silent no-ops - every action reports when there is nothing to
    act on."""
    screen._start()
    assert "nothing planned" in screen.status.cget("text") and not screen.built
    screen._save()
    assert "nothing planned" in screen.status.cget("text")


def test_a_saved_list_carries_the_spec_that_produced_it(screen, tmp_path, monkeypatch):
    """"What was this batch selecting for" is the question a label set
    cannot answer about itself six weeks later."""
    monkeypatch.setattr(ts, "FRAME_LISTS_DIR", tmp_path / "frame_lists")
    _pick(screen, screen.select_var, "hybrid_lab2")
    _mix(screen, any_frame=1)
    screen.count_var.set("4")
    screen.cap_var.set("2")
    screen.gap_var.set("1")
    screen.name_var.set("coverage_round")
    screen._plan()
    screen._poll()
    screen._save()
    doc = json.loads((tmp_path / "frame_lists" / "coverage_round.json").read_text())
    assert len(doc["frames"]) == 4
    assert doc["criteria"]["variant"] == "hybrid_lab2/density_p098"
    assert doc["criteria"]["mix"] == {"any_frame": 1.0}
    assert doc["frames"][0]["why"] == "any_frame"


# --- persistence -------------------------------------------------------------

def test_the_spec_and_the_form_survive_the_screen(screen, prefs):
    _pick(screen, screen.select_var, "hybrid_lab2")
    _mix(screen, flicker=70, blackout=30)
    screen.count_var.set("450")
    screen.gap_var.set("33")
    screen.scope_var.set("episode")
    screen.episode_var.set("run2")
    screen.yolo_var.set("yolo/yolo_2class_lab2.pt")
    screen._remember()
    stored = prefs()
    assert stored[ts.SPEC_KEY]["mix"] == {"flicker": 0.7, "blackout": 0.3}
    assert stored[ts.SPEC_KEY]["count"] == 450
    assert stored[ts.SPEC_KEY]["variant"] == "hybrid_lab2/density_p098"
    assert stored[ts.FORM_KEY]["episode"] == "run2"
    assert stored[ts.FORM_KEY]["yolo_weights"] == "yolo/yolo_2class_lab2.pt"


def test_the_resolved_episode_list_is_not_remembered(screen, prefs):
    """It is today's scope. Restoring it would pin a future session to a
    stale episode list while the scope radio says "all episodes"."""
    _pick(screen, screen.select_var, "hybrid")
    _mix(screen, any_frame=1)
    screen.scope_var.set("all")
    spec, _error = screen._build_spec()
    assert spec.episodes                      # resolved for this plan
    screen._remember()
    assert prefs()[ts.SPEC_KEY]["episodes"] == []


def test_a_reopened_screen_restores_the_form(root, prefs, world, screen):
    det, eps, labels = world
    _pick(screen, screen.select_var, "hybrid_lab2")
    _mix(screen, marginal=80, flicker=20)
    screen.cap_var.set("17")
    screen._remember()
    again = TargetingScreen(root, on_back=lambda: None, on_start_frames=lambda _f: None,
                            episodes_root=eps, labels_path=labels, stage="hybrid",
                            detections_root=det)
    try:
        assert again.cap_var.get() == "17"
        assert again._weight_vars["marginal"].get() == "80"
        assert again._weight_vars["blackout"].get() == "0"
        assert again.select_var.get() == screen.select_var.get()
    finally:
        again.destroy()


# --- the cache panel ---------------------------------------------------------

def test_a_cache_run_is_scoped_by_the_same_control_the_plan_is(screen, monkeypatch):
    captured: dict = {}

    class FakeJob:
        steps: list = []
        running = False
        cancelled = False

        def start(self, on_line, on_done) -> None:
            captured["started"] = True

    def fake_build_job(episodes, stage, **kw):
        captured.update(episodes=episodes, stage=stage, **kw)
        return FakeJob()

    monkeypatch.setattr(ts, "build_job", fake_build_job)
    _pick(screen, screen.select_var, "hybrid")
    screen.scope_var.set("episode")
    screen.episode_var.set("run2")
    screen.observe_var.set(True)
    screen.emit_var.set(True)
    screen.floor_cur_var.set("0.2")
    screen._run_cache()
    assert captured["episodes"] == ["run2"] and captured["observe"] is True
    assert captured["floor_current"] == 0.2 and captured["started"]
    assert screen.cancel_btn.cget("state") == "normal"


def test_a_cache_run_over_an_empty_scope_is_refused(screen, monkeypatch):
    monkeypatch.setattr(ts, "build_job",
                        lambda *_a, **_k: pytest.fail("should not build a job"))
    screen.scope_var.set("episode")
    screen.episode_var.set("")
    screen.emit_var.set(True)
    screen._run_cache()
    assert "no episodes" in screen.status.cget("text")

    screen.episode_var.set("run2")
    screen.observe_var.set(False)
    screen.emit_var.set(False)
    screen._run_cache()
    assert "tick observe, emit, or both" in screen.status.cget("text")


def test_cancelling_with_nothing_running_says_so(screen):
    screen._cancel_cache()
    assert "no cache job is running" in screen.status.cget("text")


def test_leaving_while_a_job_runs_is_refused(screen):
    class Running:
        running = True
        cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

    screen._job = Running()
    screen._back()
    assert "back" not in screen.built
    assert "still running" in screen.status.cget("text")
    screen._job = None


def test_teardown_cancels_a_job_rather_than_orphaning_it(root, prefs, world):
    """A GPU pass outliving the screen that started it is a job with no
    cancel button and no output anywhere."""
    det, eps, labels = world
    scr = TargetingScreen(root, on_back=lambda: None, on_start_frames=lambda _f: None,
                          episodes_root=eps, labels_path=labels, stage="hybrid",
                          detections_root=det)

    class Running:
        running = True
        cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

    job = Running()
    scr._job = job
    scr.destroy()
    assert job.cancelled


def test_roots_are_derived_from_the_detector_not_typed(screen):
    """The hole in variant identity: `emit.py` names a variant directory
    from its SelectParams alone, so the ROOT is the only part of the path
    left that can carry which detector produced it."""
    screen.yolo_var.set("yolo/yolo_2class_lab2.pt")
    screen._derive_roots()
    assert screen.obs_root_var.get() == "data/observations/hybrid_lab2"
    assert screen.det_root_var.get() == "data/detections/hybrid_lab2"
    screen.yolo_var.set("yolo/yolo_2class.pt")
    screen._derive_roots()
    assert screen.det_root_var.get() == "data/detections/hybrid"


def test_a_worker_error_lands_on_the_status_line_not_in_a_traceback(screen):
    """The REAL (threaded) worker, not the fixture's inline stand-in - the
    thing being pinned is that a worker raising posts an event instead of
    dying in a thread nobody is watching."""
    def boom(_post) -> None:
        raise ValueError("boom")

    TargetingScreen._run_worker(screen, boom)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and screen._events.empty():
        time.sleep(0.01)
    screen._poll()
    assert "boom" in screen.status.cget("text")


def test_a_failing_handler_does_not_kill_the_poll_loop(screen):
    """The loop dying is a screen that silently stops responding to its own
    worker, which reads as a hung button."""
    screen._events.put(("plan", "not a 4-tuple"))
    screen._events.put(("progress", "still alive"))
    screen._poll()
    assert screen.status.cget("text") == "still alive"


def test_a_first_open_preselects_the_stages_documented_operating_point(root, prefs,
                                                                       world):
    """A blank box on first open is friction; a guess between two detector
    generations is a wrong label set. The one safe preselection is the
    variant the project already names as its operating point, under the
    stage's OWN root - and its fingerprint is rendered beside it."""
    det, eps, labels = world
    for root_name in ("hybrid", "hybrid_lab2"):
        src = det / root_name / "density_p098"
        src.rename(det / root_name / ts.DEFAULT_VARIANT)
    scr = TargetingScreen(root, on_back=lambda: None, on_start_frames=lambda _f: None,
                          episodes_root=eps, labels_path=labels, stage="hybrid",
                          detections_root=det)
    try:
        assert scr._ref_of(scr.select_var.get()) == f"hybrid/{ts.DEFAULT_VARIANT}"
    finally:
        scr.destroy()


def test_no_matching_variant_leaves_the_box_blank_rather_than_guessing(screen):
    """The fixture's variants are not named `DEFAULT_VARIANT`, and neither
    is preselected on that basis."""
    assert screen._default_label() == ""


# --- how the screen is reached -----------------------------------------------

def test_the_app_can_repoint_the_proposal_queue_without_restarting(monkeypatch):
    """`set_suggest_variant` is what the screen's "suggest from / Apply"
    drives. Built with `__new__` so no Tk root and no `data/stages.json`
    rewrite is involved."""
    import mountnav.viewer.app as appmod

    built: list = []

    class FakeSource:
        note = "fake"

    monkeypatch.setattr(appmod.SuggestionSource, "for_stage",
                        classmethod(lambda cls, stage, ref=None, **_k:
                                    built.append((stage, ref)) or FakeSource()))
    app = appmod.ViewerApp.__new__(appmod.ViewerApp)
    app.stage = "hybrid"
    app.set_suggest_variant("hybrid_lab2/density_p098")
    assert app._v2_variant == "hybrid_lab2/density_p098"
    assert built == [("hybrid", "hybrid_lab2/density_p098")]
    assert app._suggest.note == "fake"


def test_the_picker_reaches_the_targeting_screen(root, tmp_path, monkeypatch):
    """And says why rather than no-opping when nothing is wired behind the
    button - the rule every other key on every other screen follows."""
    import mountnav.viewer.picker as pk

    prefs_path = tmp_path / "prefs.json"
    # never PREFS_PATH and never the real data/label_view_prefs.json: this
    # is a live labelling session's own state
    monkeypatch.setattr(pk, "load_prefs", lambda *_a, **_k: {})
    monkeypatch.setattr(pk, "save_prefs", lambda *_v, **_k: prefs_path.write_text("{}"))
    monkeypatch.setattr(pk, "discover_episodes", lambda *_a, **_k: [])
    monkeypatch.setattr(pk, "load_labels", lambda *_a, **_k: [])

    opened: list = []
    scr = pk.PickerScreen(root, on_start_random_batch=lambda *_a: None,
                          on_open_timeline=lambda *_a: None,
                          on_start_label_review=lambda *_a: None,
                          labels_path=tmp_path / "labels.json",
                          on_open_targeting=lambda: opened.append(True))
    try:
        scr._open_targeting()
        assert opened == [True]
        scr._on_open_targeting = None
        scr._open_targeting()
        assert opened == [True]
        assert "not available" in scr.status_label.cget("text")
    finally:
        scr.destroy()


def test_changing_the_selected_variant_re_derives_the_episode_list(screen, tmp_path):
    """Two generations cover different episodes - 86 against 3 while a
    candidate is still being observed - so a stale list is a scope that
    silently includes episodes the chosen detector never saw."""
    det = screen.detections_root
    # take one episode away from the lab2 generation only
    import shutil
    shutil.rmtree(det / "hybrid_lab2" / "density_p098" / "ev2_far")
    screen._variants = ts.discover_variants(det)
    screen._by_label = {v.label: v for v in screen._variants}

    _pick(screen, screen.select_var, "hybrid")
    screen._on_select_variant()
    assert "ev2_far" in screen.episode_combo.cget("values")

    _pick(screen, screen.select_var, "hybrid_lab2")
    screen._on_select_variant()
    assert "ev2_far" not in screen.episode_combo.cget("values")
    assert screen.episode_var.get() in ("run1", "run2")


def test_the_cache_panel_reuses_the_shared_weights_picker(screen, monkeypatch,
                                                          tmp_path):
    """One spelling of a checkpoint reaches the timeline's showcase, this
    panel and `run.py`'s subprocess - so a detector compared on screen can
    be observed into a cache with no translation step. A second copy of the
    globbing here is how the two would come to disagree."""
    from mountnav.viewer import weights as W

    root = tmp_path / "models" / "hybrid"
    monkeypatch.setattr(W, "stage_dir", lambda _k, st: tmp_path / "models" / st)
    for name in ("yolo/yolo_2class.pt", "yolo/yolo_2class_lab2.pt",
                 "heads_lab2/dino_head_current.pt", "heads_lab2/dino_head_next.pt"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(name.encode())

    captured: dict = {}

    class FakeJob:
        steps: list = []
        running = False
        cancelled = False

        def start(self, on_line, on_done) -> None:
            captured["started"] = True

    monkeypatch.setattr(ts, "build_job",
                        lambda episodes, stage, **kw: captured.update(
                            episodes=episodes, **kw) or FakeJob())

    _pick(screen, screen.select_var, "hybrid")
    screen.scope_var.set("episode")
    screen.episode_var.set("run2")
    screen.observe_var.set(True)
    screen.emit_var.set(False)
    # picked from the combobox, annotations and all
    screen.yolo_var.set("yolo/yolo_2class_lab2.pt")
    screen.head_var.set("heads_lab2/dino_head_{cls}.pt   (missing)")
    screen._run_cache()

    assert captured["yolo_weights"] == "yolo/yolo_2class_lab2.pt"
    assert captured["head_template"] == "heads_lab2/dino_head_{cls}.pt"


def test_the_cache_panel_names_the_checkpoints_observe_would_run(screen,
                                                                 monkeypatch,
                                                                 tmp_path):
    from mountnav.viewer import weights as W

    root = tmp_path / "models" / "hybrid"
    monkeypatch.setattr(W, "stage_dir", lambda _k, st: tmp_path / "models" / st)
    (root / "yolo").mkdir(parents=True)
    (root / "yolo" / "yolo_2class_lab2.pt").write_bytes(b"new-detector")

    screen.yolo_var.set("yolo/yolo_2class_lab2.pt")
    screen.head_var.set("heads_gone/dino_head_{cls}.pt")
    screen._render_weights_note()
    note = screen.weights_note.cget("text")
    assert "yolo/yolo_2class_lab2.pt" in note and "MISSING" in note
    assert screen.weights_note.cget("fg") == ts._FAIL


def test_derive_roots_reads_the_picked_ref_not_the_raw_entry(screen):
    screen.yolo_var.set("yolo/yolo_2class_lab2.pt   (missing)")
    screen._derive_roots()
    assert screen.det_root_var.get() == "data/detections/hybrid_lab2"
