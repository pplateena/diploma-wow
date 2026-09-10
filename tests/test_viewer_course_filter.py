"""Course identity and the course filter (2026-08-26).

Label coverage is lumpy by course and the episode list could not show it:
measured 2026-08-26, the 98 recorded episodes resolve to 26 courses of which
**six carry zero labels** - `wild_preserve_stalom` alone is 26 episodes with
none, while its `_advanced` variant (1 episode) holds 52. No episode-level
count can produce that fact.

Two things are pinned here. First, how course identity is RESOLVED: the plan
where it has an answer, the trajectory centroid where it does not, and never
silently one dressed as the other. Second, that the resolved answer reaches
all three consumers through one predicate - the episode list, the random
batch and the label review - because three copies could disagree about which
course an episode is on and the disagreement would be invisible.

The picker is driven through the real widget, following
`test_viewer_targeting_screen.py`: a withdrawn root, and preferences AND the
course plan monkeypatched to tmp files. Never `PREFS_PATH`, never the real
`data/label_view_prefs.json`, and never the real `data/course_plan.json` -
all three are a live labelling session's own state.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mountnav.viewer.courses import (
    CENTROID, NO_SOURCE, PLAN, Course, CourseId, course_rows, derived_name,
    near_duplicate_names, plan_courses, resolve_courses,
)

tk = pytest.importorskip("tkinter")


# -- resolution ------------------------------------------------------------


def test_the_plan_wins_where_it_has_an_answer():
    """Clustering is COARSER than the plan - it cannot separate
    `sundapple_copse_circuit` from `sundapple_copse_circuit_advanced`, which
    share their geography (measured 2026-08-26: every centroid cluster
    holding plan-named episodes holds only variants of one course). So the
    curated name wins and the centroid only fills gaps."""
    cluster = Course(0, ("run1", "run2"), (0.0, 0.0))
    resolved = resolve_courses(["run1", "run2"],
                               {"run1": "sundapple_copse_circuit",
                                "run2": "sundapple_copse_circuit_advanced"},
                               [cluster])
    assert resolved["run1"] == CourseId("sundapple_copse_circuit", PLAN)
    assert resolved["run2"] == CourseId("sundapple_copse_circuit_advanced", PLAN)


def test_an_unplanned_episode_takes_its_clusters_name_and_is_marked_derived():
    """45 of 98 episodes had no plan entry and `"course": null` in their own
    manifest, so the centroid is the only thing that can place them - but a
    guess must not read as a curated fact."""
    cluster = Course(0, ("ev4_a", "ev4_b", "run8"), (0.0, 0.0))
    resolved = resolve_courses(["ev4_a", "ev4_b", "run8"],
                               {"run8": "vakthros_ascent"}, [cluster])
    assert resolved["ev4_a"] == CourseId("vakthros_ascent", CENTROID)
    assert resolved["ev4_a"].display == "~vakthros_ascent"
    assert resolved["run8"].display == "vakthros_ascent"


def test_the_derived_name_is_the_majority_plan_name_ties_broken_alphabetically():
    """Stable across runs: a name that reshuffles is a remembered filter
    selection that silently means something else next session."""
    cluster = Course(0, ("a", "b", "c", "d"), (0.0, 0.0))
    assert derived_name(cluster, {"a": "wild", "b": "wild", "c": "wild_adv"}) == "wild"
    assert derived_name(cluster, {"a": "zulu", "b": "alpha"}) == "alpha"


def test_a_cluster_the_plan_names_nothing_in_falls_back_to_an_episode_name():
    cluster = Course(0, ("ev9_x", "ev9_y"), (0.0, 0.0))
    resolved = resolve_courses(["ev9_x", "ev9_y"], {}, [cluster])
    assert resolved["ev9_x"] == CourseId("ev9_x", CENTROID)


def test_an_episode_neither_source_places_is_explicit_not_absent():
    """An episode that cannot be filtered *to* is an episode that is
    invisible - same reason the section row carries a "?"."""
    resolved = resolve_courses(["no_telemetry"], {}, [])
    assert resolved["no_telemetry"] == CourseId("?", NO_SOURCE)


def test_the_plan_reader_survives_a_row_missing_an_unrelated_field(tmp_path):
    """Observed live, 2026-08-26 14:38-14:49: 45 machine-written entries
    carried no `mount`, so `recorder.plan.load_plan` raised TypeError on ALL
    98 rows until they were filled in. A course filter must not be
    collateral damage of a field it never reads."""
    path = tmp_path / "course_plan.json"
    path.write_text(json.dumps([
        {"course": "river_rapids", "mount": "m", "run_hint": "run1", "section": "dirty"},
        {"course": "wild_preserve_stalom", "run_hint": "ev4_x", "section": "eval"},
        {"section": "eval"},                       # no run_hint, no course
    ]))
    assert plan_courses(path) == {"run1": "river_rapids",
                                  "ev4_x": "wild_preserve_stalom"}
    assert plan_courses(tmp_path / "missing.json") == {}


# -- the near-duplicate report ---------------------------------------------


def test_a_one_character_typo_is_reported_and_a_real_variant_is_not():
    """`vakthros_ascent` (3 episodes) vs `valkthros_ascent` (1, `run8`) was
    one course spelled two ways, and a filter that quietly merged them would
    move one course's labels onto the other's count. `X` vs `X_advanced` is
    9 or more edits apart and IS two courses."""
    names = ["vakthros_ascent", "valkthros_ascent", "wild_preserve_stalom",
             "wild_preserve_stalom_advanced"]
    assert near_duplicate_names(names) == [("vakthros_ascent", "valkthros_ascent")]


def test_nothing_is_merged_by_the_report():
    """Reported, never merged: the two names stay two courses until a human
    edits `data/course_plan.json`."""
    resolved = resolve_courses(["run8", "run9"],
                               {"run8": "valkthros_ascent",
                                "run9": "vakthros_ascent"}, [])
    assert {r.name for r in course_rows(resolved, [])} == {"valkthros_ascent",
                                                           "vakthros_ascent"}


# -- the coverage listing --------------------------------------------------


def test_course_rows_lead_with_the_uncovered_courses():
    resolved = resolve_courses(["run1", "run2", "ev4_x"],
                               {"run1": "wild", "run2": "wild"},
                               [Course(0, ("run1", "run2", "ev4_x"), (0.0, 0.0))])
    rows = course_rows(resolved, [{"episode": "data/episodes/run1", "frame_idx": i}
                                  for i in range(7)])
    assert [r.name for r in rows] == ["wild"]
    row = rows[0]
    assert row.n_labels == 7 and row.n_labelled_episodes == 1
    # two curated names + one guessed, said out loud rather than averaged away
    assert row.n_plan == 2 and row.n_derived == 1 and row.source == "plan+1~"


def test_a_fully_derived_course_says_so():
    resolved = resolve_courses(["ev4_x"], {}, [Course(0, ("ev4_x",), (0.0, 0.0))])
    assert course_rows(resolved, [])[0].source == CENTROID


# -- the filter, through the real picker -----------------------------------


# `root` - a withdrawn top-level window, one per test - comes from
# `tests/conftest.py`, which shares one Tcl interpreter across the session
# and honours `MOUNTNAV_NO_GUI_TESTS`.


@pytest.fixture
def world(tmp_path):
    """Three episodes on two courses. `run1`/`run2` are named by the plan;
    `ev4_x` is not, and its trajectory sits on top of `run2`'s - the real
    shape of the corpus, where every eval flight is unplanned."""
    eps = tmp_path / "episodes"
    origins = {"run1": (0.0, 0.0), "run2": (9000.0, 0.0), "ev4_x": (9001.0, 0.0)}
    for name, (x, y) in origins.items():
        d = eps / name
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps(
            {"n_frames": 40, "course": None, "mount": "m",
             "frame_shape": [720, 1280, 3]}))
        (d / "ticks.jsonl").write_text("\n".join(
            json.dumps({"seq": i, "telem": {"x": x + i * 0.1, "y": y}})
            for i in range(40)) + "\n")
    plan = tmp_path / "course_plan.json"
    plan.write_text(json.dumps([
        {"course": "river_rapids", "mount": "m", "run_hint": "run1", "section": "dirty"},
        {"course": "wild_preserve_stalom", "mount": "m", "run_hint": "run2",
         "section": "dirty"},
    ]))
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps(
        [{"episode": str(eps / name), "frame_idx": i,
          "boxes": [{"bbox": [0.0, 0.0, 0.2, 0.2], "cls": "current"}]}
         for name in ("run1", "run2", "ev4_x") for i in range(3)]))
    return eps, plan, labels


@pytest.fixture
def screen(root, world, tmp_path, monkeypatch):
    import mountnav.viewer.picker as pk

    eps, plan, labels = world
    store: dict = {}
    monkeypatch.setattr(pk, "load_prefs", lambda *_a, **_k: dict(store))
    monkeypatch.setattr(pk, "save_prefs",
                        lambda values, *_a, **_k: store.update(values))
    started: list = []
    scr = pk.PickerScreen(root, on_start_random_batch=lambda *a: started.append(a),
                          on_open_timeline=lambda *_a: None,
                          on_start_label_review=lambda *a: started.append(a),
                          episodes_root=eps, labels_path=labels, plan_path=plan)
    scr._started = started
    scr._store = store
    try:
        yield scr
    finally:
        scr.destroy()


def _shown(scr) -> set[str]:
    return {ep.path.name for ep in scr._episodes
            if ep.path.name not in scr._episode_filter_excluded(scr._labels_cache)}


def test_an_unplanned_episode_is_unknown_not_clustered(screen):
    # Since 2026-09-10 the view reads the plan alone: an unplanned, non-eval
    # episode is `?`, not guessed from trajectory (which filed Stalom under
    # Circuit).
    assert screen._course_of["run1"] == CourseId("river_rapids", PLAN)
    assert screen._course_of["ev4_x"] == CourseId("?", NO_SOURCE)
    # the coverage listing leads with the least-labelled course, which is now
    # the `?` row: an unplaced episode is surfaced, never hidden
    assert [r.name for r in screen._course_rows][0] == "?"


def test_selecting_a_course_filters_the_list_the_batch_and_the_review(screen):
    """One predicate, three consumers. `_episode_filter_excluded` is what
    `refresh()`, `_start_random_batch` and `_review_matches` all go through,
    so a course cannot be shown in one and sampled from another."""
    assert _shown(screen) == {"run1", "run2", "ev4_x"}
    assert len(screen._review_matches()) == 9

    screen._ef_course["wild_preserve_stalom"].set(True)
    screen._on_episode_filter_change()

    # the episode list: only the planned Stalom episode - the unplanned
    # flight is `?` now, not pulled in by trajectory
    assert _shown(screen) == {"run2"}
    # the review: only frames from that episode
    assert {p.name for p, _i in screen._review_matches()} == {"run2"}
    # the random batch: same, and drawn without touching the other course
    screen.n_var.set("6")
    screen.section_mix_var.set(False)
    screen._start_random_batch()
    sampled = screen._started[-1][0]
    assert sampled and {p.name for p, _i in sampled} <= {"run2"}


def test_the_selection_survives_the_screen_being_destroyed(screen, root, world,
                                                           monkeypatch):
    import mountnav.viewer.picker as pk

    eps, plan, labels = world
    screen._ef_course["river_rapids"].set(True)
    screen._on_episode_filter_change()
    assert screen._store["episode_filter"]["course"] == ["river_rapids"]

    store = screen._store
    monkeypatch.setattr(pk, "load_prefs", lambda *_a, **_k: dict(store))
    monkeypatch.setattr(pk, "save_prefs", lambda values, *_a, **_k: store.update(values))
    again = pk.PickerScreen(root, on_start_random_batch=lambda *_a: None,
                            on_open_timeline=lambda *_a: None,
                            on_start_label_review=lambda *_a: None,
                            episodes_root=eps, labels_path=labels, plan_path=plan)
    try:
        assert again._ef_course["river_rapids"].get() is True
        assert _shown(again) == {"run1"}
    finally:
        again.destroy()


def test_the_typo_pair_is_surfaced_under_the_row_and_both_stay_selectable(
        root, world, tmp_path, monkeypatch):
    """The filter says so and offers both; it does not quietly merge them.
    Checked against the PLAN's names, not the row names - a cluster the plan
    names nothing in falls back to an episode name, and `run12`/`run13` are
    one edit apart, so every pair would be reported as a typo."""
    import mountnav.viewer.picker as pk

    eps, plan, labels = world
    plan.write_text(json.dumps([
        {"course": "vakthros_ascent", "mount": "m", "run_hint": "run1",
         "section": "dirty"},
        {"course": "valkthros_ascent", "mount": "m", "run_hint": "run2",
         "section": "dirty"},
    ]))
    store: dict = {}
    monkeypatch.setattr(pk, "load_prefs", lambda *_a, **_k: dict(store))
    monkeypatch.setattr(pk, "save_prefs", lambda values, *_a, **_k: store.update(values))
    scr = pk.PickerScreen(root, on_start_random_batch=lambda *_a: None,
                          on_open_timeline=lambda *_a: None,
                          on_start_label_review=lambda *_a: None,
                          episodes_root=eps, labels_path=labels, plan_path=plan)
    try:
        note = scr._course_note.cget("text")
        assert "vakthros_ascent" in note and "valkthros_ascent" in note
        assert "typo" in note
        assert {"vakthros_ascent", "valkthros_ascent"} <= set(scr._ef_course)
    finally:
        scr.destroy()


def test_no_course_selected_is_no_constraint(screen):
    """All-unchecked means "no filter on that row", the same convention every
    other group on this screen follows - not "nothing matches"."""
    screen._set_all_courses(True)
    assert _shown(screen) == {"run1", "run2", "ev4_x"}
    screen._set_all_courses(False)
    assert _shown(screen) == {"run1", "run2", "ev4_x"}


def test_the_course_filter_composes_with_the_section_filter(screen):
    """Course is a different axis from section (`sampling.episode_sections`),
    and both constrain at once rather than one replacing the other."""
    screen._ef_course["?"].set(True)       # course unknown: not in the plan
    screen._ef_section["?"].set(True)      # only episodes with no plan section
    screen._on_episode_filter_change()
    assert _shown(screen) == {"ev4_x"}


# --- the label view reads the plan alone (2026-09-10) ----------------------
# Trajectory clustering filed wild_preserve_stalom under wild_preserve_circuit
# (138 yd apart, one cluster). The view now names a course from the plan, and
# infers only for eval flights, from their atlas name.

from mountnav.viewer.courses import EVAL_NAME, UNKNOWN_COURSE, resolve_from_plan

_PLAN = {"g6_wildStalom_default_opt1": "wild_preserve_stalom",
         "g6_wildCircuit_default_opt1": "wild_preserve_circuit",
         "g6_river_default_opt1": "river_rapids"}


def test_plan_rows_resolve_from_the_plan():
    r = resolve_from_plan(["g6_wildStalom_default_opt1"], _PLAN)
    assert r["g6_wildStalom_default_opt1"] == CourseId("wild_preserve_stalom", PLAN)


def test_an_unplanned_eval_flight_is_read_off_its_name():
    # The exact case clustering got wrong: Stalom, not Circuit.
    r = resolve_from_plan(["g6_wildStalom_default_eval9"], _PLAN)
    assert r["g6_wildStalom_default_eval9"] == CourseId("wild_preserve_stalom", EVAL_NAME)


def test_anything_else_unplanned_is_unknown_never_guessed():
    for name in ("g6_wildStalom_default_opt7",   # an unregistered clean run
                 "g6_nowhere_default_eval1",      # eval, but an unknown course
                 "live_policy_g6_baseline_1"):    # no atlas name at all
        assert resolve_from_plan([name], _PLAN)[name] == CourseId(UNKNOWN_COURSE, NO_SOURCE)
