"""Three training levers added 2026-09-18, all usable on the data already on disk.

Each targets something the g6 flights measured:

- **turn balance** (`balance_turns`): every model has a default direction it
  turns when the ring is lost, and it flips between runs — `g6_clean_dag_w30`
  right on 68% of stable dropout events, `g6_clean_dag` and `_w50` left (41%,
  26%), none turning toward the true ring more than 69% of the time.
- **`@<cls>.last_u` / `last_v`**: the held screen position of the last sighting.
  Nothing in `LIVE_BASELINE` says which way the ring went, so the policy has
  been guessing a direction.
- **the smoothness penalty**: yaw reversals per second rose from 0.65–0.75 at 0%
  DAgger to 1.05–1.43 at 30%, and instability is the standing complaint.
"""
from __future__ import annotations

import inspect

import numpy as np
import pytest

from mountnav.policy.chunks import ChunkSample
from mountnav.policy.losses import chunk_jerk
from mountnav.policy.features_v2 import (
    FeatureSpec, LIVE_BASELINE, LastUV, build_matrix, make_derived,
)
from mountnav.policy.training_gen5 import (
    TURN_DEADBAND_DEG, balance_turns, memory_requirements,
)


def _chunk(net_yaw: float, net_pitch: float = 0.0, horizon: int = 8) -> ChunkSample:
    target = np.zeros((horizon, 2), dtype=np.float32)
    target[:, 0] = net_yaw / horizon
    target[:, 1] = net_pitch / horizon
    return ChunkSample(episode_dir="ep", frame_idx=0, target=target,
                       prev_action=np.zeros(2, dtype=np.float32))


# ---------------------------------------------------------------------------
# turn balance
# ---------------------------------------------------------------------------

def test_a_lopsided_set_comes_out_even():
    samples = [_chunk(+10.0)] * 30 + [_chunk(-10.0)] * 10
    out, outcome = balance_turns(samples, axes=("yaw",))
    net = np.array([s.target[:, 0].sum() for s in out])
    assert (net > 0).sum() == (net < 0).sum() == 30
    assert outcome.axis_rows[0][:3] == ("yaw", 10, 30)


def test_nothing_is_discarded():
    """With 6,315 unique DAgger chunks, subsampling would cost more than the
    imbalance does."""
    samples = [_chunk(+10.0)] * 30 + [_chunk(-10.0)] * 10
    out, outcome = balance_turns(samples, axes=("yaw",))
    assert len(out) == outcome.after == 60 > outcome.before == 40
    assert all(any(s is o for o in out) for s in samples)


def test_straight_chunks_are_left_alone():
    """Below the deadband a chunk is flying straight and its sign is noise."""
    straight = [_chunk(0.1)] * 50
    out, outcome = balance_turns(straight + [_chunk(+10.0)] * 4 + [_chunk(-10.0)] * 2,
                                 axes=("yaw",))
    assert outcome.axis_rows[0][3] == 50, "straight chunks were counted as turns"
    assert len(out) == 56 + 2


def test_an_already_even_set_is_untouched():
    samples = [_chunk(+10.0)] * 12 + [_chunk(-10.0)] * 12
    out, _ = balance_turns(samples, axes=("yaw",))
    assert len(out) == len(samples)


def test_one_sided_data_cannot_be_balanced_and_says_so():
    """No left turns at all: there is nothing to repeat, so the count stands
    and the report shows the zero rather than pretending."""
    out, outcome = balance_turns([_chunk(+10.0)] * 9, axes=("yaw",))
    assert len(out) == 9
    assert outcome.axis_rows[0][:3] == ("yaw", 0, 9)


def test_both_axes_are_balanced_and_the_result_is_measured_not_assumed():
    rng = np.random.default_rng(0)
    samples = [_chunk(float(rng.normal(3, 5)), float(rng.normal(-2, 4)))
               for _ in range(400)]
    out, outcome = balance_turns(samples, axes=("yaw", "pitch"))
    assert [r[0] for r in outcome.axis_rows] == ["yaw", "pitch"]
    for col, axis in ((0, "yaw"), (1, "pitch")):
        net = np.array([s.target[:, col].sum() for s in out])
        left = int((net <= -TURN_DEADBAND_DEG).sum())
        right = int((net >= TURN_DEADBAND_DEG).sum())
        share = left / max(1, left + right)
        assert 0.35 < share < 0.65, f"{axis} still lopsided: {share:.2f}"


def test_it_is_deterministic_for_a_seed():
    samples = [_chunk(+10.0)] * 30 + [_chunk(-10.0)] * 7
    a, _ = balance_turns(samples, axes=("yaw",), seed=3)
    b, _ = balance_turns(samples, axes=("yaw",), seed=3)
    c, _ = balance_turns(samples, axes=("yaw",), seed=4)
    assert [id(s) for s in a] == [id(s) for s in b]
    assert len(a) == len(c)


def test_the_report_names_the_counts_it_achieved():
    samples = [_chunk(+10.0)] * 5 + [_chunk(-10.0)] * 2
    _, outcome = balance_turns(samples, axes=("yaw",))
    text = outcome.format()
    assert "deadband 1 deg" in text and "yaw" in text and "7 -> 10" in text


# ---------------------------------------------------------------------------
# the held last-seen screen position
# ---------------------------------------------------------------------------

def _det(present: bool, u: float = 0.0, v: float = 0.0) -> dict:
    if not present:
        return {"classes": []}
    return {"classes": [{"cls": "current", "present": True, "uv": [u, v]}]}


def test_the_position_is_held_after_the_ring_disappears():
    col = make_derived("@cur.last_u")
    col.reset()
    assert col.read(0.0, _det(True, -0.7), None) == pytest.approx(-0.7)
    assert col.read(0.1, _det(False), None) == pytest.approx(-0.7), "not held"
    assert col.read(0.2, _det(True, 0.4), None) == pytest.approx(0.4)


def test_it_starts_at_centre_not_at_a_side():
    col = make_derived("@cur.last_v")
    col.reset()
    assert col.read(0.0, _det(False), None) == 0.0


def test_the_sign_survives_normalization():
    """`continuous = False` keeps it out of z-scoring: the whole point is the
    SIGN, and recentring would move 'dead ahead' off zero."""
    assert LastUV("current", 0).continuous is False


def test_the_axes_are_not_swapped():
    u = make_derived("@cur.last_u"); u.reset()
    v = make_derived("@cur.last_v"); v.reset()
    det = _det(True, -0.9, 0.3)
    assert u.read(0.0, det, None) == pytest.approx(-0.9)
    assert v.read(0.0, det, None) == pytest.approx(0.3)


def test_the_column_reaches_the_matrix_through_a_spec():
    spec = FeatureSpec(columns=LIVE_BASELINE + ("@cur.last_u", "@cur.last_v"))
    assert spec.validate() == []
    assert spec.base_dim == len(LIVE_BASELINE) + 2
    mat = build_matrix([0.0, 0.1], [_det(True, -0.5), _det(False)], [None, None], spec)
    assert mat[1, -2] == pytest.approx(-0.5), "held value missing from the row"


def test_the_exact_state_filter_knows_how_to_judge_it():
    """A held position is memory: on a pruned episode it is only exact once
    the class has been seen inside the stored run."""
    reqs = memory_requirements(FeatureSpec(columns=("@cur.last_u", "@cur.last_v")))
    assert reqs["@cur.last_u"] == ("current", None)
    assert reqs["@cur.last_v"] == ("current", None)


# ---------------------------------------------------------------------------
# the smoothness penalty
# ---------------------------------------------------------------------------

def _build_parser_src() -> str:
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "train_policy_gen5",
        Path(__file__).resolve().parents[1] / "scripts" / "gen5" / "train_policy_gen5.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return inspect.getsource(mod.build_parser) + inspect.getsource(mod.main)


def test_a_steady_turn_is_not_penalised():
    """The FIRST difference would punish turning at all; this punishes
    CHANGING the turn, which is what a reversal is."""
    import torch
    ramp = torch.arange(8, dtype=torch.float32).reshape(1, 8, 1).repeat(1, 1, 2)
    assert float(chunk_jerk(ramp)) == pytest.approx(0.0, abs=1e-6)
    assert float(chunk_jerk(torch.zeros(1, 8, 2))) == pytest.approx(0.0)


def test_an_oscillating_chunk_is_penalised():
    import torch
    weave = torch.tensor([[[1.0, 0.0], [-1.0, 0.0]] * 4])
    assert float(chunk_jerk(weave)) > 1.0


def test_a_horizon_too_short_to_have_a_second_difference_is_zero():
    import torch
    assert float(chunk_jerk(torch.ones(1, 2, 2))) == 0.0


def test_the_penalty_is_off_by_default_and_recorded_when_on():
    src = _build_parser_src()
    assert '"--smooth-weight", type=float, default=0.0' in src
    assert "if args.smooth_weight:" in src
    assert "chunk_jerk(out)" in src
    assert '"smooth_weight": args.smooth_weight,' in src


# ---------------------------------------------------------------------------
# eval flights as training data, and the leak that opens
# ---------------------------------------------------------------------------

def test_a_named_eval_flight_resolves_to_its_section_and_course():
    """Eval flights carry no plan row by design, but their HUMAN takeover ticks
    are demonstration data nobody has trained on."""
    from pathlib import Path
    from mountnav.policy.training_gen5 import select_episodes
    sel = select_episodes(
        plan_path=Path("data/course_plan_atlas.json"),
        sections=("clean-optimal",),
        add_episodes=["g6_emberflow_default_eval11"],
        holdout=("g6_wildStalom_default_opt1", "g6_wildStalom_reverse_opt1"))
    ref = next(r for r in sel.train if r.name == "g6_emberflow_default_eval11")
    assert (ref.section, ref.course) == ("eval", "emberflow_flight")


def test_an_unknown_non_eval_episode_is_still_refused():
    """The 40.5% contamination guard: only eval names get a section from the
    name, and everything else the plan does not know stays refused."""
    from pathlib import Path
    from mountnav.policy.training_gen5 import ContaminatedSelection, select_episodes
    with pytest.raises((ContaminatedSelection, SystemExit)):
        select_episodes(
            plan_path=Path("data/course_plan_atlas.json"),
            sections=("clean-optimal",),
            add_episodes=["g5_wild_opt1"],          # section "archived"
            holdout=("g6_wildStalom_default_opt1",))


def test_a_holdout_course_eval_flight_shows_up_as_overlap():
    """It is one typo from the training set now that eval names resolve, so the
    trainer must SEE it. (The refusal itself lives in the trainer.)"""
    from pathlib import Path
    from mountnav.policy.training_gen5 import select_episodes
    sel = select_episodes(
        plan_path=Path("data/course_plan_atlas.json"),
        sections=("clean-optimal",),
        add_episodes=["g6_wildStalom_default_eval7"],
        holdout=("g6_wildStalom_default_opt1", "g6_wildStalom_reverse_opt1"))
    assert sel.course_overlap == ("wild_preserve_stalom",)


def test_the_trainer_refuses_a_holdout_course_overlap_by_default():
    src = _build_parser_src()
    assert "REFUSING TO TRAIN" in src and "--allow-holdout-course" in src
    refusal = src.index("course(s) appear ")
    assert "if not args.allow_holdout_course:" in src[refusal - 600:refusal]
