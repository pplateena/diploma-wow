"""Two guards that protect a flight before it starts (2026-09-18).

**Disk space.** The frame write is inline in the control loop, so a full disk
stalls capture mid-race: `g6_wildStalom_default_eval17` recorded at 35.5 Hz
against 41–44, with 55 stalls of 236–488 ms, and two further flights were lost
outright. Nothing warned. `mountnav.disk_guard` refuses to start instead.

**Eval flights stay out of the course plan.** The plan is the recording
registry — what was flown to train on, and what still has to be flown. An eval
flight measures a policy; it is named after a course but is not one the plan
asks anyone to record, and it is never training data. Up to eval6 they were
registered by hand; from eval7 the operator kept the course field blank. This
makes that the code's rule (`plan.PLAN_EXCLUDED`) rather than a habit.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from mountnav import disk_guard
from mountnav.recorder.plan import (
    NotPlannable, PlanEntry, load_plan, plannable, refuse_unplannable, upsert_entry,
)

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


# ---------------------------------------------------------------------------
# disk space
# ---------------------------------------------------------------------------

def test_plenty_of_space_is_not_a_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(disk_guard, "free_bytes", lambda p: 500 * 1024 ** 3)
    assert disk_guard.check_free(tmp_path) is None


def test_a_nearly_full_disk_refuses_and_says_how_much_is_free(tmp_path, monkeypatch):
    monkeypatch.setattr(disk_guard, "free_bytes", lambda p: 4 * 1024 ** 3)
    msg = disk_guard.check_free(tmp_path)
    assert msg and "4.0 GiB free" in msg
    assert "50 GiB" in msg, "the refusal must say what the floor is"


def test_the_floor_is_two_flights_worth():
    """A dense race is 20-35 GB. One flight of headroom is not enough: the
    stalls on eval17 began while the disk still had room for the race."""
    assert disk_guard.MIN_FREE_BYTES >= 2 * disk_guard.FLIGHT_BYTES


def test_exactly_at_the_floor_is_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(disk_guard, "free_bytes", lambda p: disk_guard.MIN_FREE_BYTES)
    assert disk_guard.check_free(tmp_path) is None


def test_free_space_is_read_from_a_directory_that_does_not_exist_yet(tmp_path):
    """The episode directory is created by the recording it guards."""
    unborn = tmp_path / "nope" / "deeper"
    assert disk_guard.free_bytes(unborn) == disk_guard.free_bytes(tmp_path)


def test_the_live_control_start_paths_check_before_starting():
    """Both recording start paths call it, and before the session thread."""
    src = (Path(__file__).resolve().parents[1]
           / "src/mountnav/actuation/ui.py").read_text()
    assert src.count("check_free(record_dir.parent)") == 2
    for chunk in src.split("check_free(record_dir.parent)")[1:]:
        head = chunk[:400]
        assert "REFUSING TO START" in head and "return" in head


# ---------------------------------------------------------------------------
# eval flights are not plan rows
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "g6_wildStalom_default_eval7", "g6_emberflow_default_eval11",
    "g6_uktulut_default_eval19", "EVAL_SHOUTED", "live_eval_scratch",
])
def test_eval_names_are_not_plannable(name):
    assert not plannable(name)


@pytest.mark.parametrize("name", [
    "g6_wildStalom_default_opt1", "g6_apex_default_dag2", "g5_wild_opt1",
    "g6_azureSprint_reverse_opt1",
])
def test_everything_else_still_is(name):
    assert plannable(name)


def test_refusing_names_the_flight_and_says_what_to_do():
    with pytest.raises(NotPlannable, match="blank"):
        refuse_unplannable("g6_wildStalom_default_eval7")


def test_upsert_refuses_an_eval_flight_and_leaves_the_plan_alone(tmp_path):
    path = tmp_path / "plan.json"
    upsert_entry(PlanEntry(course="apex_canopy_river_run", mount="dragon",
                           run_hint="g6_apex_default_opt1",
                           section="clean-optimal", kind="clean-optimal"), path)
    before = path.read_text()
    with pytest.raises(NotPlannable):
        upsert_entry(PlanEntry(course="wild_preserve_stalom", mount="dragon",
                               run_hint="g6_wildStalom_default_eval7",
                               section="eval", kind="eval"), path)
    assert path.read_text() == before
    assert [e.run_hint for e in load_plan(path)] == ["g6_apex_default_opt1"]


def test_live_control_skips_registration_for_an_eval_flight():
    src = (Path(__file__).resolve().parents[1]
           / "src/mountnav/actuation/ui.py").read_text()
    body = src.split("def _register_in_plan")[1].split("def ")[0]
    assert "plannable(run_hint)" in body
    assert body.index("plannable(run_hint)") < body.index("read_text()"), \
        "the check must come before the plan file is touched"


def test_the_real_atlas_plan_has_no_eval_rows():
    rows = json.loads(Path("data/course_plan_atlas.json").read_text())
    assert [r["run_hint"] for r in rows if not plannable(r["run_hint"])] == []


# ---------------------------------------------------------------------------
# the detection pass can still reach eval flights
# ---------------------------------------------------------------------------

def _gen5_common():
    sys.path.insert(0, str(_SCRIPTS / "gen5"))
    import gen5_common
    return gen5_common


def test_a_named_eval_flight_is_selectable_without_a_plan_row():
    """Evals are out of the plan, but their frames still need detections."""
    g5 = _gen5_common()
    rows = g5.select_rows([], episodes=["g6_wildStalom_default_eval7"])
    assert [r.run_hint for r in rows] == ["g6_wildStalom_default_eval7"]
    assert rows[0].section == "eval"
    assert rows[0].course == "wildStalom"
    assert "synthesised" in rows[0].note


def test_a_non_eval_episode_outside_the_plan_is_still_refused():
    """The 40.5% lesson: no general escape hatch."""
    g5 = _gen5_common()
    with pytest.raises(SystemExit, match="not in the gen5 plan"):
        g5.select_rows([], episodes=["g6_apex_default_opt1"])


def test_an_eval_name_that_does_not_parse_is_refused():
    g5 = _gen5_common()
    with pytest.raises(SystemExit):
        g5.select_rows([], episodes=["eval_typo_not_a_run_name"])


def test_discovery_still_cannot_reach_eval_flights():
    """Only an explicitly named eval gets a synthesised row; --section/--course
    go through the plan, which no longer lists any."""
    g5 = _gen5_common()
    assert g5.select_rows([], sections=["eval"]) == []
