"""Pure pursuit tests (PROJECT.md D3, §6 Phase 3)."""
from __future__ import annotations

from mountnav.planning.pursuit import PurePursuit
from mountnav.schemas import NavTarget


def make_target(uv, uv_rate=(0.0, 0.0)) -> NavTarget:
    return NavTarget(uv=uv, uv_rate=uv_rate, range_proxy=1.0, confidence=1.0, age_ms=0.0)


def test_no_target_no_command():
    pursuit = PurePursuit()
    assert pursuit.steer(None) == (0.0, 0.0)


def test_centered_target_no_command():
    pursuit = PurePursuit()
    assert pursuit.steer(make_target((0.0, 0.0))) == (0.0, 0.0)


def test_off_center_target_steers_toward_it():
    pursuit = PurePursuit(k_p=10.0, k_lead=0.0)
    dyaw, dpitch = pursuit.steer(make_target((0.5, -0.5)))

    assert dyaw == 5.0
    assert dpitch == -5.0


def test_lead_adds_proportional_to_closing_rate():
    pursuit = PurePursuit(k_p=0.0, k_lead=2.0)
    dyaw, dpitch = pursuit.steer(make_target((0.0, 0.0), uv_rate=(1.0, -1.0)))

    assert dyaw == 2.0
    assert dpitch == -2.0
