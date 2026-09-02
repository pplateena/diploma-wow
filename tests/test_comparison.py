"""Pure prediction-logic tests for the timeline's comparison overlay (T2,
docs/deprecated/planning/DONE_label_view_ui_tasks.md) - `recorded_deg_s`/`pursuit_deg_s`/`next_color`
only; `PursuitPipeline`/`PolicyPipeline` need a real detector/GPU model and
are exercised live, not here (project convention: fast suite, no GPU).
"""
from __future__ import annotations

import math

from mountnav.planning.pursuit import PurePursuit
from mountnav.schemas import Action, Perception, Tick
from mountnav.viewer.comparison import next_color, pursuit_deg_s, recorded_deg_s


def make_tick(seq: int, t_tick: float, dyaw: float, dpitch: float, source: str = "human") -> Tick:
    action = Action(dyaw=dyaw, dpitch=dpitch, ability="none", source=source, state="VISIBLE",
                     mouse_left=False, mouse_right=True, keys_held=())
    return Tick(seq=seq, t_tick=t_tick, telem=None, perception=None, target=None,
                action=action, stage_latency_ms={})


def test_recorded_deg_s_human_converts_counts_to_rate():
    ticks = [make_tick(0, 0.00, 0.0, 0.0), make_tick(1, 0.02, 10.0, -5.0)]
    dyaw, dpitch = recorded_deg_s(ticks, 1)
    dt = 0.02
    from mountnav.actuation.uinput_actuator import DEG_PER_COUNT
    assert math.isclose(dyaw, 10.0 * DEG_PER_COUNT / dt)
    assert math.isclose(dpitch, -5.0 * DEG_PER_COUNT / dt)


def test_recorded_deg_s_first_tick_has_no_dt_returns_zero():
    ticks = [make_tick(0, 0.00, 10.0, 10.0)]
    assert recorded_deg_s(ticks, 0) == (0.0, 0.0)


def test_recorded_deg_s_live_agent_already_deg_s_passthrough():
    ticks = [make_tick(0, 0.0, 12.5, -3.5, source="cv_baseline")]
    assert recorded_deg_s(ticks, 0) == (12.5, -3.5)


def test_pursuit_deg_s_none_perception_returns_none():
    assert pursuit_deg_s(None, k_p=30.0, k_lead=1.0) is None


def test_pursuit_deg_s_no_detection_returns_none():
    perception = Perception(seq=0, t_infer_end=0.0, latency_ms=1.0, target_uv=None,
                             target_scale=0.0, target_visible_p=0.0, traversability=None)
    assert pursuit_deg_s(perception, k_p=30.0, k_lead=1.0) is None


def test_pursuit_deg_s_matches_pure_pursuit_on_a_fresh_target():
    perception = Perception(seq=0, t_infer_end=0.0, latency_ms=1.0, target_uv=(0.4, -0.2),
                             target_scale=0.1, target_visible_p=0.9, traversability=None)
    dyaw, dpitch = pursuit_deg_s(perception, k_p=30.0, k_lead=1.0)
    # uv_rate is zeroed (tracker-less), so this reduces to plain k_p * uv
    assert math.isclose(dyaw, 30.0 * 0.4)
    assert math.isclose(dpitch, 30.0 * -0.2)
    # cross-check against PurePursuit itself with the same zero-rate target
    from mountnav.schemas import NavTarget
    target = NavTarget(uv=(0.4, -0.2), uv_rate=(0.0, 0.0), range_proxy=math.exp(-0.1),
                        confidence=0.9, age_ms=0.0)
    assert (dyaw, dpitch) == PurePursuit(30.0, 1.0).steer(target)


def test_next_color_cycles_through_the_palette():
    colors = [next_color(i) for i in range(8)]
    assert colors[0] != colors[1]
    assert colors[0] == colors[6]  # palette has 6 entries, wraps around
