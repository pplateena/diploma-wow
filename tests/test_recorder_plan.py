"""mountnav.recorder.plan tests (2026-08-16) - the course/mount planning
list extracted out of scripts/record.py's old comment block, and the
derived-from-disk "what's already recorded" lookup the recorder UI uses to
skip courses it doesn't need to ask for again."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mountnav.recorder import plan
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


def test_the_atlas_round_offers_three_sections_and_knows_all_the_old_ones():
    """One vocabulary, two lists: what the recorder OFFERS (`SECTIONS_ATLAS`)
    and what any validator may ACCEPT (`SECTIONS_KNOWN`).

    Until 2026-09-08 there were two disagreeing tuples - this module offered
    `clean-optimal` and `scripts/gen5/gen5_common.py` raised `SystemExit` on
    it - so the section the whole round is built on could have been recorded
    and then been unselectable at training time."""
    from mountnav.recorder.plan import SECTIONS_ATLAS, SECTIONS_KNOWN

    assert SECTIONS_ATLAS == ("clean-optimal", "dagger", "eval")
    # the easy pick is also the first offered
    assert SECTIONS_KNOWN[:3] == SECTIONS_ATLAS
    # nothing already on disk or in an archived plan is un-offered
    assert {"clean", "clean-bad", "takeover", "dirty", "optimal",
            "manual"} <= set(SECTIONS_KNOWN)


def test_the_gen5_validator_accepts_every_known_section():
    """The conflict itself, at the seam it lived on: the recorder's section
    vocabulary and the gen5 trainer's must be the same object, not two tuples
    that happen to look similar."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "gen5"))
    import gen5_common

    from mountnav.recorder.plan import SECTIONS_ATLAS, SECTIONS_KNOWN

    assert gen5_common.SECTIONS is SECTIONS_KNOWN
    assert set(SECTIONS_ATLAS) <= set(gen5_common.SECTIONS)


def test_normalize_name_leaves_a_hyphenated_section_intact():
    """The recorder UI runs the chosen section through `normalize_name`; it
    must not turn `clean-optimal` into something `--sections` cannot match."""
    assert normalize_name(" clean-optimal ") == "clean-optimal"


# ---------------------------------------------------------------------------
# run names (2026-09-08, atlas)
# ---------------------------------------------------------------------------
# `{generation}_{course-first-word}_{mode}_{section-abbrev}{n}`. Every field is
# one token, so the name parses back into the four facts it claims - the point
# of the convention is that it is machine-checkable, not merely readable.


def test_run_hint_builds_the_documented_names():
    from mountnav.recorder.plan import run_hint

    assert run_hint("vakthros_ascent", "default", "clean-optimal") == \
        "g6_vakthros_default_opt1"
    assert run_hint("vakthros_ascent", "reverse", "clean-optimal") == \
        "g6_vakthros_reverse_opt1"
    assert run_hint("wild_preserve_stalom", "default", "clean-optimal") == \
        "g6_wild_default_opt1"
    assert run_hint("river_rapids", "default", "dagger", 2) == "g6_river_default_dag2"
    assert run_hint("river_rapids", "reverse", "eval", 3) == "g6_river_reverse_eval3"


def test_the_generation_prefix_is_one_constant():
    """`atlas` is the STAGE; this token is a GENERATION (the previous one was
    `g5`), and which it should be is the driver conversation's call. It is a
    single constant so that decision is one edit and nothing else spells the
    prefix out."""
    from mountnav.recorder import plan

    assert plan.run_hint("river_rapids", "default", "eval").startswith(
        f"{plan.RUN_GENERATION}_")
    assert plan.run_hint("river_rapids", "default", "eval",
                         generation="atlas") == "atlas_river_default_eval1"


def test_the_mode_is_always_spelled_out():
    """Never implicit, not even for `default` - an omitted default is the
    convention-that-nothing-enforces shape that has already cost this project
    real errors."""
    from mountnav.recorder.plan import DEFAULT_MODE, parse_run_hint, run_hint

    name = run_hint("wild_preserve_stalom", DEFAULT_MODE, "clean-optimal")
    assert "_default_" in name
    assert parse_run_hint(name).mode == "default"


def test_run_hint_refuses_a_name_nothing_could_parse_back():
    import pytest

    from mountnav.recorder.plan import run_hint

    with pytest.raises(ValueError):
        run_hint("wild_preserve_stalom", "backwards", "clean-optimal")
    with pytest.raises(ValueError):          # a historical pool has no abbrev
        run_hint("wild_preserve_stalom", "default", "clean-bad")
    with pytest.raises(ValueError):
        run_hint("wild_preserve_stalom", "default", "clean-optimal", 0)


def test_parse_run_hint_round_trips_every_offered_combination():
    from mountnav.recorder.plan import (
        MODES, SECTIONS_ATLAS, parse_run_hint, run_hint,
    )

    for mode in MODES:
        for section in SECTIONS_ATLAS:
            name = run_hint("vakthros_ascent", mode, section, 4)
            got = parse_run_hint(name)
            assert (got.course_key, got.mode, got.section, got.n) == \
                ("vakthros", mode, section, 4)
            assert str(got) == name


def test_parse_run_hint_says_no_to_names_from_before_the_convention():
    """`None`, not an exception: every listing that walks episode names meets
    these, and "not an atlas name" is an ordinary answer there."""
    from mountnav.recorder.plan import parse_run_hint

    for name in ("run21", "g5_wild_opt2", "g3_h4_rearm_wild", "run_control",
                 "evalrr40_facing_vec256_wild_preserve",
                 "g6_wild_sideways_opt1",       # unknown mode
                 "g6_wild_default_bad1",        # unknown section abbrev
                 "g6_wild_default_opt"):        # no counter
        assert parse_run_hint(name) is None


def test_the_repeat_counter_is_per_course_mode_and_section():
    """`{n}` is a second attempt at the same thing, NOT a direction marker -
    `reverse` is in the name, not in the number."""
    from mountnav.recorder.plan import next_run_hint

    plan = [PlanEntry(course="wild_preserve_stalom", mount="m",
                      run_hint="g6_wild_default_opt1", section="clean-optimal"),
            PlanEntry(course="wild_preserve_stalom", mount="m",
                      run_hint="g6_wild_reverse_opt1", section="clean-optimal",
                      mode="reverse")]

    assert next_run_hint("wild_preserve_stalom", "default", "clean-optimal",
                         plan, recorded=set()) == "g6_wild_default_opt2"
    assert next_run_hint("wild_preserve_stalom", "reverse", "clean-optimal",
                         plan, recorded=set()) == "g6_wild_reverse_opt2"
    # a different course, or a different section, starts at 1 again
    assert next_run_hint("river_rapids", "default", "clean-optimal",
                         plan, recorded=set()) == "g6_river_default_opt1"
    assert next_run_hint("wild_preserve_stalom", "default", "dagger",
                         plan, recorded=set()) == "g6_wild_default_dag1"


def test_a_recorded_directory_reserves_its_number_too(tmp_path):
    """Both sources, for the reason `next_run_out_dir` reads both: a recording
    that landed without a plan row still owns its name."""
    from mountnav.recorder.plan import next_run_hint

    (tmp_path / "g6_wild_default_opt1").mkdir()
    (tmp_path / "g6_wild_default_opt2").mkdir()

    assert next_run_hint("wild_preserve_stalom", "default", "clean-optimal",
                         plan=[], episodes_root=tmp_path) == "g6_wild_default_opt3"


def test_the_course_key_is_derived_and_its_collisions_are_visible():
    """Derived from the course name, never a hand-maintained abbreviation map -
    a second place to spell a course is a second place to spell it differently.
    Unique across the 15 courses the round flies; NOT unique across the 26 of
    the archived plan, which is why the collision check exists."""
    from mountnav.recorder.plan import course_key, course_key_collisions

    assert course_key("wild_preserve_stalom") == "wild"
    assert course_key("Vakthros_Ascent") == "vakthros"
    assert course_key("emerald gardens ascent") == "emerald"

    fifteen = ["archive_ambit", "caverns_criss_cross", "cliffside_circuit",
               "emberflow_flight", "emerald_gardens_ascent",
               "flowing_forest_flight", "frostland_flyover", "garden_gallivant",
               "iskaara_tour", "river_rapids", "sundapple_copse_circuit",
               "uktulut_coaster", "vakthros_ascent", "wild_preserve_stalom",
               "wingrest_roundabout"]
    assert course_key_collisions(fifteen) == {}
    assert course_key_collisions(["azure_span_sprint", "azure_span_stalom"]) == \
        {"azure": ["azure_span_sprint", "azure_span_stalom"]}


def test_a_plan_row_carries_its_mode_and_defaults_to_default(tmp_path):
    """`mode` is a first-class plan field: a course does not have one route,
    it has one per mode. A row written before the field existed loads as
    `default` rather than as nothing."""
    from mountnav.recorder.plan import DEFAULT_MODE, MODES

    plan_path = tmp_path / "plan.json"
    _write_plan(plan_path, [
        {"course": "a", "mount": "m", "run_hint": "g6_a_default_opt1",
         "section": "clean-optimal", "mode": "reverse"},
        {"course": "b", "mount": "m", "run_hint": "run2", "section": "clean"},
    ])

    rows = load_plan(plan_path)

    assert rows[0].mode == "reverse"
    assert rows[1].mode == DEFAULT_MODE == "default"
    # The two modes recorded in the atlas round. Membership, not position:
    # MODES is ordered as the in-game menu lists them (default, Advanced,
    # Reverse, Challenge, Reverse Challenge), which is not recording order.
    assert {"default", "reverse"} <= set(MODES)

    # and it survives a save/load round trip
    save_plan(rows, plan_path)
    assert load_plan(plan_path) == rows


# --- first-word collisions in the course key (2026-09-09) -------------------
# `course_key` documented `azure_span_sprint` / `azure_span_stalom` as a known
# collision before it happened, and then it happened mid-recording: the
# operator typed `azureStalom` by hand, the key still returned `azurestalom`,
# and `g6_azureStalom_reverse_opt2` did not parse back at all.

#: The atlas course set, including the pair that collides.
_COLLIDING = ["azure_span_sprint", "azure_span_stalom", "vakthros_ascent",
              "river_rapids", "wild_preserve_stalom"]


def test_course_key_alone_is_the_bare_first_word():
    # No course set to compare against is not a claim of uniqueness.
    assert plan.course_key("azure_span_stalom") == "azure"
    assert plan.course_key("vakthros_ascent") == "vakthros"


def test_course_key_resolves_a_first_word_collision_in_camel_case():
    assert plan.course_key("azure_span_sprint", _COLLIDING) == "azureSprint"
    assert plan.course_key("azure_span_stalom", _COLLIDING) == "azureStalom"
    # An uncontested course keeps its bare first word even in a colliding set.
    assert plan.course_key("river_rapids", _COLLIDING) == "river"


def test_course_key_skips_the_word_the_rivals_also_share():
    # Both are "azure span ...", so position 1 disambiguates nothing.
    for key in (plan.course_key(c, _COLLIDING)
                for c in ("azure_span_sprint", "azure_span_stalom")):
        assert "span" not in key.lower()


def test_course_key_falls_back_when_a_course_is_a_prefix_of_another():
    # No distinguishing word exists; the bare first word is still truthful.
    assert plan.course_key("azure_span", ["azure_span", "azure_span_stalom"]) \
        == "azure"


def test_camel_case_run_name_round_trips():
    name = plan.run_hint("azure_span_stalom", "reverse", "clean-optimal", 2,
                         among=_COLLIDING)
    assert name == "g6_azureStalom_reverse_opt2"
    parsed = plan.parse_run_hint(name)
    assert parsed is not None
    assert parsed.course_key == "azureStalom"
    assert parsed.mode == "reverse"
    assert parsed.section == "clean-optimal"
    assert parsed.n == 2
    # The round trip must be identity: `RunName.__str__` re-keying through
    # `course_key` would lowercase the disambiguator away.
    assert str(parsed) == name


def test_every_g6_episode_on_disk_parses_back():
    # The regression that motivated all of the above was found this way.
    root = Path("data/episodes")
    if not root.exists():
        pytest.skip("no episodes tree")
    unparsed = [p.name for p in root.iterdir()
                if p.is_dir() and p.name.startswith("g6_")
                and plan.parse_run_hint(p.name) is None]
    assert unparsed == []


def test_course_key_splits_on_a_hyphen_too():
    # A hyphenated course name made the WHOLE string the key, because the
    # split was on `_` alone. Fixed in `_words`, not in `normalize_name` --
    # sections go through that and `clean-optimal` must survive it.
    assert plan.course_key("ravine-river-run") == "ravine"
    assert plan.course_key("ravine_river_run") == "ravine"
    assert normalize_name(" clean-optimal ") == "clean-optimal"


# --- the atlas plan agrees with itself -------------------------------------
# Seven of 21 g6 rows disagreed with their own run name on 2026-09-09: three
# keyed a course by a first word another course also claimed, one had a name
# saying `reverse` over a manifest saying `default`, and two carried a course
# spelling the manifest did not share. Every one of them was written by the
# recorder, so nothing downstream would have noticed.

def test_atlas_plan_names_agree_with_their_rows_and_manifests():
    plan_path = Path("data/course_plan_atlas.json")
    episodes = Path("data/episodes")
    if not plan_path.exists():
        pytest.skip("no atlas plan")
    rows = json.loads(plan_path.read_text())
    courses = sorted({r["course"] for r in rows if r.get("course")})
    problems: list[str] = []
    for r in rows:
        hint = r["run_hint"]
        if not hint.startswith(f"{plan.RUN_GENERATION}_"):
            continue                     # pre-atlas rows are not this format
        parsed = plan.parse_run_hint(hint)
        if parsed is None:
            problems.append(f"{hint}: does not parse back")
            continue
        if parsed.mode != r.get("mode"):
            problems.append(f"{hint}: name says mode {parsed.mode!r}, "
                            f"row says {r.get('mode')!r}")
        want = plan.course_key(r["course"], courses)
        if parsed.course_key != want:
            problems.append(f"{hint}: name keys {parsed.course_key!r}, "
                            f"{r['course']!r} keys {want!r}")
        man = episodes / hint / "manifest.json"
        if man.exists():
            m = json.loads(man.read_text())
            if m.get("mode") and m["mode"] != parsed.mode:
                problems.append(f"{hint}: manifest mode {m['mode']!r} != "
                                f"name {parsed.mode!r}")
            if m.get("course") and m["course"] != r["course"]:
                problems.append(f"{hint}: manifest course {m['course']!r} != "
                                f"row {r['course']!r}")
    assert problems == []


# --- what the atlas trainer would actually train on (2026-09-10) -----------
# The three unchosen g5 duplicates were stored rather than deleted, and their
# plan rows still said `clean-optimal` -- so `select_episodes` admitted all
# three to TRAIN. One of them, `g5_wild_opt1`, is a `wild_preserve_stalom`
# flight: the held-out course was being trained on, and the selector reported
# it (`course_overlap`) without refusing. The plan row is the only thing that
# makes an episode trainable, so the guard belongs on the plan.

def test_atlas_training_selection_is_exactly_the_g6_set():
    from mountnav.policy.training_gen5 import select_episodes
    plan_path = Path("data/course_plan_atlas.json")
    if not plan_path.exists() or not Path("data/episodes").exists():
        pytest.skip("no atlas plan or episodes tree")
    sel = select_episodes(plan_path=plan_path, sections=("clean-optimal",))
    names = [r.name for r in sel.train]
    # Only the current generation is atlas training data. Anything else that
    # reaches TRAIN is a duplicate, a retired run, or a leak.
    assert [n for n in names if not n.startswith(f"{plan.RUN_GENERATION}_")] == []


def test_generation_of_reads_the_leading_token_only():
    assert plan.generation_of("g6_wildCircuit_default_opt1") == "g6"
    assert plan.generation_of("g5_river_opt1") == "g5"
    # names that carry no generation are "unknown", never a guess
    for name in ("dag_river_rapids", "run21", "clean_a", ""):
        assert plan.generation_of(name) == "unknown"


def test_atlas_mode_filter_splits_training_and_keeps_the_holdout_whole():
    from mountnav.policy.training_gen5 import select_episodes
    plan_path = Path("data/course_plan_atlas.json")
    if not plan_path.exists() or not Path("data/episodes").exists():
        pytest.skip("no atlas plan or episodes tree")
    rows = {r["run_hint"]: r for r in json.loads(plan_path.read_text())}
    hold = ("g6_wildStalom_default_opt1", "g6_wildStalom_reverse_opt1")
    for mode in ("default", "reverse"):
        sel = select_episodes(plan_path=plan_path, sections=("clean-optimal",),
                              holdout=hold, modes=(mode,))
        assert sel.train and all(rows[r.name]["mode"] == mode for r in sel.train)
        assert sorted(r.name for r in sel.holdout) == sorted(hold)
