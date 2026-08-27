"""`mountnav.viewer.takeover` tests - the `policy.jsonl` sidecar's own
`takeover` field (docs/TAKEOVER_DATA.md), not `ticks.jsonl`'s broader
`action.state == "TAKEOVER"`."""
from __future__ import annotations

import json

from mountnav.viewer.takeover import takeover_frames


def _write_sidecar(episode_dir, rows: list[dict]) -> None:
    episode_dir.mkdir(parents=True, exist_ok=True)
    (episode_dir / "policy.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")


def test_no_sidecar_yields_empty_set(tmp_path):
    assert takeover_frames(tmp_path / "no_policy_here") == frozenset()


def test_marks_only_frames_with_takeover_true(tmp_path):
    ep = tmp_path / "ep"
    _write_sidecar(ep, [
        {"frame_idx": 0, "takeover": False},
        {"frame_idx": 1, "takeover": True},
        {"frame_idx": 2, "takeover": True},
        {"frame_idx": 3, "takeover": False},
    ])
    assert takeover_frames(ep) == frozenset({1, 2})


def test_disarmed_without_lmb_is_not_takeover(tmp_path):
    """The doc's explicit distinction: `action.state == "TAKEOVER"` also
    covers disarmed-without-LMB frames, but `policy.jsonl`'s `takeover`
    field (LMB held specifically) does not - this is the one a timeline
    band should use."""
    ep = tmp_path / "ep"
    _write_sidecar(ep, [{"frame_idx": 0, "armed": False, "takeover": False}])
    assert takeover_frames(ep) == frozenset()


def test_malformed_line_is_skipped_not_fatal(tmp_path):
    ep = tmp_path / "ep"
    ep.mkdir()
    (ep / "policy.jsonl").write_text(
        '{"frame_idx": 0, "takeover": true}\nnot json\n{"frame_idx": 2, "takeover": true}\n')
    assert takeover_frames(ep) == frozenset({0, 2})


def test_empty_sidecar(tmp_path):
    ep = tmp_path / "ep"
    _write_sidecar(ep, [])
    assert takeover_frames(ep) == frozenset()


# -- recorder episodes, which have no sidecar (2026-08-27) ----------------


def _write_ticks(episode_dir, mouse_left: list[bool]) -> None:
    episode_dir.mkdir(parents=True, exist_ok=True)
    rows = [{"seq": i, "t_tick": float(i), "telem": None, "perception": None,
             "target": None, "stage_latency_ms": {},
             "action": {"dyaw": 0.0, "dpitch": 0.0, "ability": "none",
                        "source": "human",
                        "state": "TAKEOVER" if held else "VISIBLE",
                        "mouse_left": held, "mouse_right": True, "keys_held": []}}
            for i, held in enumerate(mouse_left)]
    (episode_dir / "ticks.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")


def test_a_recorder_episode_is_read_from_its_ticks(tmp_path):
    """A human demonstration has no `policy.jsonl`, but since 2026-08-27 it
    does mark held-LMB ticks - the recovery frames of a `clean-bad` run."""
    ep = tmp_path / "run99"
    _write_ticks(ep, [False, True, True, False, True])
    assert takeover_frames(ep) == frozenset({1, 2, 4})


def test_a_recorder_episode_with_no_lmb_holds_is_empty(tmp_path):
    ep = tmp_path / "run98"
    _write_ticks(ep, [False, False])
    assert takeover_frames(ep) == frozenset()


def test_the_sidecar_still_wins_where_there_is_one(tmp_path):
    """The fallback must not change a policy episode's answer - not even an
    empty sidecar's, which is a real state (`record_on_arm` with no takeover)
    and not a missing one."""
    ep = tmp_path / "policy_ep"
    _write_sidecar(ep, [])
    _write_ticks(ep, [True, True])
    assert takeover_frames(ep) == frozenset()
