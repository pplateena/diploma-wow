"""mountnav.recorder.plan tests (2026-08-16) - the course/mount planning
list extracted out of scripts/record.py's old comment block, and the
derived-from-disk "what's already recorded" lookup the recorder UI uses to
skip courses it doesn't need to ask for again."""
from __future__ import annotations

import json
from pathlib import Path

from mountnav.recorder.plan import (
    PlanEntry, load_plan, next_run_out_dir, next_unrecorded_entry, normalize_name,
    recorded_courses, recorded_runs, save_plan, unrecorded_entries,
)


def _write_plan(path: Path, rows: list[dict]) -> None:
    path.write_text(json.dumps(rows))


def test_load_plan_round_trips_entries(tmp_path):
    plan_path = tmp_path / "plan.json"
    _write_plan(plan_path, [
        {"course": "a", "mount": "m1", "run_hint": "run1", "section": "main"},
        {"course": "b", "mount": "m2", "run_hint": "run2", "section": "dirty"},
    ])

    entries = load_plan(plan_path)

    assert entries == [
        PlanEntry(course="a", mount="m1", run_hint="run1", section="main"),
        PlanEntry(course="b", mount="m2", run_hint="run2", section="dirty"),
    ]


def test_load_plan_missing_file_returns_empty(tmp_path):
    assert load_plan(tmp_path / "does_not_exist.json") == []


def test_recorded_courses_reads_manifests_not_the_plan(tmp_path):
    episodes = tmp_path / "episodes"
    (episodes / "run1").mkdir(parents=True)
    (episodes / "run1" / "manifest.json").write_text(json.dumps({"course": "course_a"}))
    (episodes / "run2").mkdir(parents=True)
    (episodes / "run2" / "manifest.json").write_text(json.dumps({"course": "course_b"}))
    (episodes / "not_an_episode").mkdir()  # no manifest.json - must be skipped, not crash

    assert recorded_courses(episodes) == {"course_a", "course_b"}


def test_recorded_courses_missing_root_returns_empty(tmp_path):
    assert recorded_courses(tmp_path / "no_such_dir") == set()


def test_next_run_out_dir_skips_existing_run_directories(tmp_path):
    (tmp_path / "run1").mkdir()
    (tmp_path / "run2").mkdir()

    assert next_run_out_dir([], tmp_path) == tmp_path / "run3"


def test_next_run_out_dir_empty_root_starts_at_one(tmp_path):
    assert next_run_out_dir([], tmp_path) == tmp_path / "run1"


def test_next_run_out_dir_reserves_a_planned_but_unrecorded_run_number(tmp_path):
    # no run3/run4 directories exist yet, but the plan already claims run4 -
    # the suggestion must not collide with it (2026-08-17: the user adds
    # plan entries ahead of recording them, directly in the JSON)
    (tmp_path / "run1").mkdir()
    (tmp_path / "run2").mkdir()
    plan = [PlanEntry(course="a", mount="m1", run_hint="run4")]

    assert next_run_out_dir(plan, tmp_path) == tmp_path / "run5"


def test_next_run_out_dir_ignores_non_numeric_run_hints(tmp_path):
    plan = [PlanEntry(course="a", mount="m1", run_hint="run_control")]

    assert next_run_out_dir(plan, tmp_path) == tmp_path / "run1"


def test_next_unrecorded_entry_skips_recorded_courses_in_plan_order():
    plan = [
        PlanEntry(course="a", mount="m1", run_hint="run1"),
        PlanEntry(course="b", mount="m2", run_hint="run2"),
        PlanEntry(course="c", mount="m3", run_hint="run3"),
    ]

    entry = next_unrecorded_entry(plan, recorded={"run1"})

    assert entry == PlanEntry(course="b", mount="m2", run_hint="run2")


def test_next_unrecorded_entry_none_when_everything_recorded():
    plan = [PlanEntry(course="a", mount="m1", run_hint="run1")]

    assert next_unrecorded_entry(plan, recorded={"run1"}) is None


def test_unrecorded_entries_returns_all_outstanding_runs_in_plan_order():
    """The whole outstanding list, not just its head - what the recorder UI's
    "Fill next from plan" cycles through, and what gives it its (n/total)."""
    plan = [
        PlanEntry(course="a", mount="m1", run_hint="run1"),
        PlanEntry(course="b", mount="m2", run_hint="run2"),
        PlanEntry(course="c", mount="m3", run_hint=""),  # nothing to record into
        PlanEntry(course="d", mount="m4", run_hint="run4"),
    ]

    assert [e.run_hint for e in unrecorded_entries(plan, recorded={"run2"})] == [
        "run1", "run4"]
    assert unrecorded_entries(plan, recorded={"run1", "run2", "run4"}) == []


def test_save_plan_round_trips_through_load_plan(tmp_path):
    plan_path = tmp_path / "plan.json"
    entries = [
        PlanEntry(course="a", mount="m1", run_hint="run1", section="main"),
        PlanEntry(course="b", mount="m2", run_hint="run2", section="manual"),
    ]

    save_plan(entries, plan_path)

    assert load_plan(plan_path) == entries


def test_save_plan_inserts_blank_line_between_section_groups(tmp_path):
    plan_path = tmp_path / "plan.json"
    entries = [
        PlanEntry(course="a", mount="m1", run_hint="run1", section="main"),
        PlanEntry(course="b", mount="m2", run_hint="run2", section="main"),
        PlanEntry(course="c", mount="m3", run_hint="run3", section="manual"),
    ]

    save_plan(entries, plan_path)
    lines = plan_path.read_text().splitlines()

    # one blank line where section changes (main -> manual), none within a group
    assert lines.count("") == 1
    blank_idx = lines.index("")
    assert '"section": "main"' in lines[blank_idx - 1]
    assert '"section": "manual"' in lines[blank_idx + 1]


def test_normalize_name_replaces_spaces_and_strips():
    assert normalize_name("  Windborne Velocity  ") == "Windborne_Velocity"


def test_normalize_name_leaves_already_clean_names_alone():
    assert normalize_name("Bronze_courier") == "Bronze_courier"


def test_repeated_laps_of_one_course_are_each_offered():
    """The point of keying on run_hint: a course-keyed test retires every
    further lap of a course as soon as the first is recorded, which is
    exactly what recording repeated laps for input variance needs."""
    plan = [
        PlanEntry(course="a", mount="m", run_hint="run1", section="clean"),
        PlanEntry(course="a", mount="m", run_hint="run2", section="clean"),
        PlanEntry(course="a", mount="m", run_hint="run3", section="clean"),
    ]
    assert next_unrecorded_entry(plan, recorded={"run1"}).run_hint == "run2"
    assert next_unrecorded_entry(plan, recorded={"run1", "run2"}).run_hint == "run3"
    assert next_unrecorded_entry(plan, recorded={"run1", "run2", "run3"}) is None


def test_recorded_runs_counts_a_directory_without_a_manifest(tmp_path):
    """A half-written run still occupies its number, so it must not be
    offered again - unlike `recorded_courses`, which needs a readable
    manifest to see an episode at all."""
    (tmp_path / "run1").mkdir()
    (tmp_path / "run2").mkdir()
    (tmp_path / "run2" / "manifest.json").write_text('{"course": "a"}')
    assert recorded_runs(tmp_path) == {"run1", "run2"}
    assert recorded_runs(tmp_path / "nope") == set()


def test_entries_without_a_run_hint_are_skipped():
    plan = [PlanEntry(course="a", mount="m", run_hint=""),
            PlanEntry(course="b", mount="m", run_hint="run7")]
    assert next_unrecorded_entry(plan, recorded=set()).run_hint == "run7"


def test_sections_offers_the_two_clean_pools_without_dropping_the_old_ones():
    """`clean-optimal` / `clean-bad` split the 2026-08-27 demonstration set
    (per course: one near-optimal run, one that makes and recovers from
    mistakes) and are what `--sections` selects on at training time. The older
    pools stay in the vocabulary because recorded episodes and the training
    filter still use them - a tidy-up that drops one silently un-offers a
    section the plan already contains."""
    from mountnav.recorder.plan import SECTIONS

    assert SECTIONS[:2] == ("clean-optimal", "clean-bad")   # the easy pick
    assert {"clean", "dirty", "optimal", "dagger", "eval"} <= set(SECTIONS)


def test_normalize_name_leaves_a_hyphenated_section_intact():
    """The recorder UI runs the chosen section through `normalize_name`; it
    must not turn `clean-optimal` into something `--sections` cannot match."""
    assert normalize_name(" clean-optimal ") == "clean-optimal"
