"""Frame selection as a registry of predicates, not a script constant
(2026-08-26).

The criterion changed three times in one night - "label the failure
distribution", then a pilot measuring that premise substantially wrong (in
sustained blackouts the human agreed there was nothing to see 71% of the
time; 324 such labels moved coverage by -0.8pp over 4115 frames), then
course coverage. Each change was an edit to `scripts/perception/
label_targets.py`'s CLI defaults.

So what is pinned here is not any one criterion. It is that a criterion is
**one registered function**, that registering one makes it immediately
mixable and plannable with no other edit, and that a spec naming an unknown
one is a reported error rather than a silent zero.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from mountnav.viewer import targeting
from mountnav.viewer.targeting import (
    Signals, TargetSpec, candidates_for, criteria, criterion, frame_idx_by_seq,
    group_of, load_signals, plan, plan_episode, runs_of_true, spread,
)


@pytest.fixture
def registry():
    """Snapshot/restore the criterion registry - a test that registers one
    must not leak it into the next, or into the screen tests that enumerate
    what is registered."""
    saved = dict(targeting._REGISTRY)
    yield targeting._REGISTRY
    targeting._REGISTRY.clear()
    targeting._REGISTRY.update(saved)


def _write_cache(variant: Path, episode: str, rows: list[tuple[int, bool, bool]]) -> None:
    d = variant / episode
    d.mkdir(parents=True, exist_ok=True)
    (d / "detections.jsonl").write_text("\n".join(
        json.dumps({"seq": seq, "classes": [{"cls": "current", "present": cur},
                                            {"cls": "next", "present": nxt}]})
        for seq, cur, nxt in rows) + "\n")


def _write_ticks(episodes_root: Path, episode: str, seqs: list[int]) -> None:
    d = episodes_root / episode
    d.mkdir(parents=True, exist_ok=True)
    (d / "ticks.jsonl").write_text("\n".join(
        json.dumps({"seq": s}) for s in seqs) + "\n")


def _sig(n: int, *, current=None, next_=None, open_fire=None,
         first_seq: int = 33100) -> Signals:
    seqs = [first_seq + i for i in range(n)]
    zeros = np.zeros(n, dtype=bool)
    return Signals(episode="run1",
                   current=zeros.copy() if current is None else np.array(current),
                   next_=zeros.copy() if next_ is None else np.array(next_),
                   seqs=seqs, frame_idx=list(range(n)),
                   open_fire=None if open_fire is None else np.array(open_fire))


# --- the registry -----------------------------------------------------------

def test_a_new_criterion_needs_one_function_and_nothing_else(registry):
    """The claim the whole module exists for: registering a criterion makes
    it selectable, mixable and plannable with no edit to a UI branch, a
    parser, or a registration list."""
    @criterion("near_miss", "exactly one class fired", pad=3)
    def _near_miss(sig, params):
        return list(np.flatnonzero(sig.current ^ sig.next_))

    assert "near_miss" in criteria()
    assert criteria()["near_miss"].params == {"pad": 3}

    sig = _sig(4, current=[True, False, True, False], next_=[True, False, False, False])
    spec = TargetSpec(mix={"near_miss": 1.0}, min_gap=0)
    assert candidates_for(sig, spec) == {"near_miss": [2]}
    assert spec.validate() == []


def test_a_criterion_reads_its_params_with_the_spec_overriding_the_default(registry):
    seen = {}

    @criterion("probe", "records what it was given", window=10)
    def _probe(sig, params):
        seen.update(params)
        return []

    candidates_for(_sig(2), TargetSpec(mix={"probe": 1.0}))
    assert seen == {"window": 10}
    candidates_for(_sig(2), TargetSpec(mix={"probe": 1.0},
                                       params={"probe": {"window": 3}}))
    assert seen == {"window": 3}


def test_an_unknown_criterion_is_reported_not_silently_zero():
    problems = TargetSpec(mix={"no_such_thing": 1.0}).validate()
    assert problems and "no_such_thing" in problems[0]
    assert TargetSpec(mix={}).validate() == ["the mix is empty - nothing to select"]
    assert "sums to zero" in TargetSpec(mix={"any_frame": 0.0}).validate()[0]


def test_marginal_without_a_second_variant_is_refused():
    """`marginal` is DEFINED as the disagreement between two variants - with
    one it is not a strict criterion, it is an empty one."""
    problems = TargetSpec(mix={"marginal": 1.0}).validate()
    assert any("open" in p for p in problems)
    assert TargetSpec(mix={"marginal": 1.0},
                      open_variant="hybrid/nofloor").validate() == []


# --- the built-ins, as they were measured -----------------------------------

def test_blackout_and_flicker_split_at_the_run_length():
    """A blind run of >= `long` is a blackout (measured 71% genuinely
    empty); 4..long is a flicker (66% contain rings)."""
    blind = [False] + [True] * 5 + [False] * 3 + [True] * 12 + [False]
    sig = _sig(len(blind), current=[not b for b in blind])
    spec = TargetSpec(mix={"blackout": 1.0, "flicker": 1.0},
                      params={"blackout": {"long": 10}, "flicker": {"long": 10}})
    pools = candidates_for(sig, spec)
    assert pools["flicker"] == [3]           # middle of the 5-run at index 1
    assert pools["blackout"] == [15]         # middle of the 12-run at index 9


def test_a_gap_middle_is_taken_not_its_start():
    """The moment of loss is genuinely ambiguous and costs a labelling
    decision without settling anything; the middle is the steady state."""
    assert runs_of_true(np.array([False, True, True, True, False])) == [(1, 3)]
    sig = _sig(5, current=[True, False, False, False, True])
    pools = candidates_for(sig, TargetSpec(mix={"blackout": 1.0},
                                           params={"blackout": {"long": 3}}))
    assert pools["blackout"] == [2]


def test_marginal_is_where_the_open_variant_fires_and_this_one_declines():
    sig = _sig(4, open_fire=[False, True, False, True])
    pools = candidates_for(sig, TargetSpec(mix={"marginal": 1.0},
                                           open_variant="x/y"))
    assert pools["marginal"] == [1, 3]
    # no open variant given -> no candidates, never an exception
    assert candidates_for(_sig(4), TargetSpec(mix={"marginal": 1.0},
                                              open_variant="x/y")) == {"marginal": []}


def test_any_frame_is_the_honest_default_for_a_coverage_criterion():
    """What the course-coverage round needed: the criterion is not failure
    at all, it is "this course has no labels"."""
    assert candidates_for(_sig(3), TargetSpec(mix={"any_frame": 1.0})) == {
        "any_frame": [0, 1, 2]}


def test_detected_and_both_classes_look_at_hits_not_misses():
    sig = _sig(3, current=[True, True, False], next_=[True, False, False])
    pools = candidates_for(sig, TargetSpec(mix={"detected": 1.0,
                                                "both_classes": 1.0}))
    assert pools["detected"] == [0, 1] and pools["both_classes"] == [0]


# --- spacing ----------------------------------------------------------------

def test_spread_honours_the_minimum_gap():
    """At 45 Hz ten consecutive frames are near-duplicates: labelling them
    buys about as much as labelling one and makes the label set look ten
    times larger than the information it holds."""
    picked = spread(list(range(200)), take=5, min_gap=25)
    assert len(picked) == 5
    assert all(b - a >= 25 for a, b in zip(picked, picked[1:]))


def test_spread_covers_the_episode_rather_than_taking_a_prefix():
    """Regression. The inherited implementation laid down `take * 4` probes
    and stopped at the first `take` that survived the gap check - so with
    nothing being rejected, every pick came out of the first QUARTER of the
    episode. It read as an even spread and measured as a prefix."""
    picked = spread(list(range(1000)), take=4, min_gap=1)
    assert picked == [0, 333, 666, 999]


def test_spread_still_fills_the_quota_when_the_gap_rejects_probes():
    """The extra probes the prefix bug came from are real - they exist to
    absorb min-gap rejections, so they still have to be laid down when
    there are any."""
    # an unevenly spaced pool: 5 evenly-spaced probes land such that one is
    # rejected, and only the denser retry finds a fifth pick that is not
    candidates = [2, 29, 64, 96, 120, 214, 261, 388, 399, 443, 456, 460, 483,
                  499, 507, 582]
    picked = spread(candidates, take=5, min_gap=112)
    assert len(picked) == 5
    assert all(b - a >= 112 for a, b in zip(picked, picked[1:]))
    assert set(picked) <= set(candidates)


def test_spread_degrades_rather_than_raising():
    assert spread([], 5, 25) == [] and spread([1, 2, 3], 0, 25) == []
    # a pool tighter than the gap yields fewer than asked, not duplicates
    assert spread([0, 1, 2], take=3, min_gap=25) == [0]


# --- the seq join -----------------------------------------------------------

def test_rows_are_joined_to_frames_by_seq_never_by_position(tmp_path):
    """`Observation.seq` is the CAPTURE counter and does not start at 0 -
    run21's frame 25 is seq 33103 - so a positional join silently misaligns
    the whole episode."""
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    _write_cache(variant, "run1", [(33103, False, False), (33106, False, False)])
    _write_ticks(episodes, "run1", [33100, 33103, 33106])
    assert frame_idx_by_seq(episodes / "run1") == {33100: 0, 33103: 1, 33106: 2}
    sig = load_signals("run1", variant, episodes)
    assert sig.frame_idx == [1, 2]


def test_a_row_whose_tick_is_gone_drops_out_rather_than_becoming_a_target(tmp_path):
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    _write_cache(variant, "run1", [(1, False, False), (999, False, False)])
    _write_ticks(episodes, "run1", [1])
    sig = load_signals("run1", variant, episodes)
    assert sig.frame_idx == [0, None]
    assert candidates_for(sig, TargetSpec(mix={"any_frame": 1.0})) == {"any_frame": [0]}


def test_missing_cache_or_ticks_is_none_not_an_exception(tmp_path):
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    assert load_signals("run1", variant, episodes) is None
    _write_cache(variant, "run1", [(1, False, False)])
    assert load_signals("run1", variant, episodes) is None    # no ticks.jsonl


def test_the_open_variant_is_aligned_on_seq_not_on_row_count(tmp_path):
    """The two variants can hold different row counts when one was emitted
    over fewer episodes or frames."""
    variant, openv, episodes = tmp_path / "det", tmp_path / "open", tmp_path / "eps"
    _write_cache(variant, "run1", [(10, False, False), (11, False, False)])
    _write_cache(openv, "run1", [(9, True, False), (11, True, False)])
    _write_ticks(episodes, "run1", [9, 10, 11])
    sig = load_signals("run1", variant, episodes, open_variant_dir=openv)
    assert list(sig.open_fire) == [False, True]


# --- planning ---------------------------------------------------------------

def test_quotas_follow_the_mix_and_the_per_episode_cap():
    sig = _sig(400, current=[False] * 400)
    spec = TargetSpec(mix={"any_frame": 3.0, "blackout": 1.0},
                      params={"blackout": {"long": 5}},
                      max_per_episode=8, min_gap=5, backfill=False)
    rows = plan_episode(sig, spec, already=set())
    counts = {r["why"]: 0 for r in rows}
    for r in rows:
        counts[r["why"]] += 1
    assert counts["any_frame"] == 6 and counts["blackout"] == 1
    assert len(rows) <= 8


def test_backfill_tops_a_short_category_up_from_the_same_episode():
    """The cap is the user's time budget, not a quota - most episodes hold
    few blackouts and under-filling wastes the session."""
    # one long blind run: `blackout` yields exactly ONE candidate (its
    # middle) however large its quota, which is the shape most episodes have
    sig = _sig(200, current=[False] * 200)
    spec = TargetSpec(mix={"blackout": 9.0, "any_frame": 1.0},
                      params={"blackout": {"long": 5}},
                      max_per_episode=10, min_gap=2, backfill=True)
    rows = plan_episode(sig, spec, already=set())
    assert len(rows) == 10 and sum(r["why"] == "blackout" for r in rows) == 1
    assert any(r["why"] == "extra" for r in rows)
    without = plan_episode(sig, TargetSpec(**{**vars(spec), "backfill": False}),
                           already=set())
    assert len(without) == 2          # one blackout + its one-frame quota


def test_already_labelled_frames_are_excluded_when_asked():
    sig = _sig(6)
    spec = TargetSpec(mix={"any_frame": 1.0}, max_per_episode=6, min_gap=1,
                      backfill=False)
    already = {("run1", 0), ("run1", 1), ("run1", 2)}
    assert [r["frame_idx"] for r in plan_episode(sig, spec, already)] == [3, 4, 5]
    keep = TargetSpec(**{**vars(spec), "exclude_labelled": False})
    assert len(plan_episode(sig, keep, already)) == 6


def test_a_frame_is_never_taken_twice_by_two_criteria():
    sig = _sig(50, current=[False] * 50)
    spec = TargetSpec(mix={"any_frame": 1.0, "blackout": 1.0},
                      params={"blackout": {"long": 5}}, max_per_episode=10,
                      min_gap=1, backfill=True)
    rows = plan_episode(sig, spec, already=set())
    assert len({r["frame_idx"] for r in rows}) == len(rows)


def test_the_global_count_is_spread_across_episodes_not_taken_in_order(tmp_path):
    """One long flight must not own the batch."""
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    for name, n in (("aaa_long", 600), ("zzz_short", 600)):
        _write_cache(variant, name, [(i, False, False) for i in range(n)])
        _write_ticks(episodes, name, list(range(n)))
    spec = TargetSpec(mix={"any_frame": 1.0}, count=10, max_per_episode=20,
                      min_gap=5, backfill=False)
    frames, report = plan(spec, variant, episodes)
    per_ep = {}
    for r in frames:
        per_ep[r["episode"]] = per_ep.get(r["episode"], 0) + 1
    assert len(frames) == 10 and per_ep == {"aaa_long": 5, "zzz_short": 5}
    assert report["selected"] == 10 and report["episodes"] == 2


def test_the_report_says_what_was_available_before_quotas(tmp_path):
    """The question a bare output count cannot answer: is the mix asking for
    300 blackouts from a pool of 12?"""
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    _write_cache(variant, "run1", [(i, False, False) for i in range(100)])
    _write_ticks(episodes, "run1", list(range(100)))
    spec = TargetSpec(mix={"any_frame": 1.0}, count=5, max_per_episode=5, min_gap=1)
    _frames, report = plan(spec, variant, episodes)
    assert report["available"]["any_frame"] == 100
    assert report["by_criterion"]["any_frame"] == 5


def test_an_episode_with_no_cache_is_listed_as_skipped_not_dropped(tmp_path):
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    _write_cache(variant, "run1", [(1, False, False)])
    _write_ticks(episodes, "run1", [1])
    frames, report = plan(TargetSpec(mix={"any_frame": 1.0}, min_gap=1),
                          variant, episodes, episodes=["run1", "run_missing"])
    assert report["skipped"] == ["run_missing"] and len(frames) == 1


def test_the_spec_restricts_to_its_own_episode_list(tmp_path):
    variant, episodes = tmp_path / "det", tmp_path / "eps"
    for name in ("run1", "run2"):
        _write_cache(variant, name, [(1, False, False)])
        _write_ticks(episodes, name, [1])
    spec = TargetSpec(mix={"any_frame": 1.0}, min_gap=1, episodes=("run2",))
    frames, _report = plan(spec, variant, episodes)
    assert {r["episode"] for r in frames} == {"run2"}


# --- the spec is the record --------------------------------------------------

def test_the_spec_round_trips_through_json():
    """It is saved as a preference, written next to the frame list it
    produced, and read back to explain a label set months later."""
    spec = TargetSpec(mix={"marginal": 0.7, "flicker": 0.3},
                      params={"flicker": {"long": 40}},
                      variant="hybrid_lab2/density_p098",
                      open_variant="hybrid/nofloor",
                      episodes=("run1", "run2"), count=300,
                      max_per_episode=12, min_gap=40,
                      exclude_labelled=False, backfill=False)
    assert TargetSpec.from_dict(json.loads(json.dumps(spec.to_dict()))) == spec


def test_a_missing_or_junk_stored_spec_yields_the_defaults():
    """A preferences file must never stop the labeller opening."""
    assert TargetSpec.from_dict({}) == TargetSpec()
    assert TargetSpec.from_dict("not a dict") == TargetSpec()
    assert TargetSpec.from_dict({"count": 5}).mix == TargetSpec().mix


def test_group_of_names_how_an_episode_was_flown():
    """The three populations differ by ~20pp in detection rate, so which of
    them a batch is drawn from decides what the labels are a distribution
    over."""
    assert group_of("run21") == "clean" and group_of("run_control") == "clean"
    assert group_of("dag_vakthros_01") == "dagger"
    assert group_of("ev2_facing_vakthros") == "policy"
