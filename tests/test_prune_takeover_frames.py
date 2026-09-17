"""Pruning a DAgger episode down to its takeover frames (2026-09-16).

The risky part is the padding: spans close together produce overlapping
ranges, and a naive per-span copy would write the shared frames twice --
inflating the file and giving the frames_index duplicate game_time keys. Real
data hits this on the first run pruned (g6_wildCircuit_default_dag1: 16 spans,
15 ranges).
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "prune_takeover_frames",
    Path(__file__).resolve().parents[1] / "scripts" / "prune_takeover_frames.py")
prune_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(prune_mod)


def test_spans_are_contiguous_runs_of_takeover():
    rows = [{"frame_idx": i, "takeover": t} for i, t in
            enumerate([0, 1, 1, 0, 0, 1, 0, 1, 1, 1])]
    assert prune_mod.takeover_spans(rows) == [(1, 2), (5, 5), (7, 9)]


def test_padding_that_overlaps_is_merged_not_duplicated():
    # two spans 5 frames apart, padded by 10: they must become ONE range
    merged = prune_mod.merge_padded([(20, 25), (30, 35)], pad=10, n_frames=100)
    assert merged == [(10, 45)]
    kept = [i for lo, hi in merged for i in range(lo, hi + 1)]
    assert len(kept) == len(set(kept))


def test_touching_ranges_merge_and_a_real_gap_survives():
    # (0,0)+(21,21) pad 10 -> (0,10) and (11,31): adjacent, so one range
    assert prune_mod.merge_padded([(0, 0), (21, 21)], pad=10, n_frames=100) == [(0, 31)]
    # one frame further apart leaves frame 11 genuinely unwanted; keep it out
    assert prune_mod.merge_padded([(0, 0), (22, 22)], pad=10, n_frames=100) \
        == [(0, 10), (12, 32)]


def test_distant_spans_stay_separate():
    assert prune_mod.merge_padded([(10, 12), (90, 92)], pad=5, n_frames=200) \
        == [(5, 17), (85, 97)]


def test_padding_is_clipped_to_the_episode():
    assert prune_mod.merge_padded([(1, 2), (97, 98)], pad=10, n_frames=100) \
        == [(0, 12), (87, 99)]


def _episode(tmp_path: Path, takeover_at, n=40, pad_shape=(2, 3, 3)):
    h, w, c = pad_shape
    ep = tmp_path / "ep"; ep.mkdir()
    frames = np.arange(n * h * w * c, dtype=np.uint8).reshape(n, h, w, c)
    frames.tofile(ep / "frames.bin")
    (ep / "manifest.json").write_text(json.dumps(
        {"n_frames": n, "frame_shape": [h, w, c]}))
    (ep / "ticks.jsonl").write_text("\n".join(
        json.dumps({"t_tick": 0.1 * i, "telem": {"game_time": 100.0 + 0.02 * i}})
        for i in range(n)))
    (ep / "policy.jsonl").write_text("\n".join(
        json.dumps({"frame_idx": i, "t_capture": 0.1 * i, "takeover": i in takeover_at})
        for i in range(n)))
    return ep, frames


def test_pruning_keeps_the_right_frames_and_leaves_the_sidecars_alone(tmp_path):
    ep, frames = _episode(tmp_path, takeover_at={20, 21, 22})
    ticks_before = (ep / "ticks.jsonl").read_bytes()
    policy_before = (ep / "policy.jsonl").read_bytes()

    assert prune_mod.prune(ep, pad=2, apply=True, verify_all=True) == 0

    man = json.loads((ep / "manifest.json").read_text())
    idx = json.loads((ep / "frames_index.json").read_text())
    assert idx["frame_idx"] == list(range(18, 25))          # 20-22 padded by 2
    assert man["n_frames"] == 7 and man["n_ticks"] == 40
    assert man["frames_pruned"]["original"] == 40

    kept = np.fromfile(ep / "frames.bin", dtype=np.uint8).reshape(7, 2, 3, 3)
    np.testing.assert_array_equal(kept, frames[18:25])      # byte-identical
    # the flight path stays fully recoverable
    assert (ep / "ticks.jsonl").read_bytes() == ticks_before
    assert (ep / "policy.jsonl").read_bytes() == policy_before
    # and the binding is game_time, not row position
    assert idx["game_time"][0] == pytest.approx(100.0 + 0.02 * 18)


def test_overlapping_padding_writes_each_frame_once(tmp_path):
    ep, frames = _episode(tmp_path, takeover_at={10, 11, 15, 16})
    assert prune_mod.prune(ep, pad=3, apply=True, verify_all=True) == 0
    idx = json.loads((ep / "frames_index.json").read_text())
    assert idx["frame_idx"] == list(range(7, 20))           # one merged range
    assert len(idx["frame_idx"]) == len(set(idx["frame_idx"]))
    assert len(idx["game_time"]) == len(set(idx["game_time"]))


def test_pruning_twice_is_refused(tmp_path):
    ep, _ = _episode(tmp_path, takeover_at={10})
    assert prune_mod.prune(ep, pad=1, apply=True, verify_all=True) == 0
    size = (ep / "frames.bin").stat().st_size
    assert prune_mod.prune(ep, pad=1, apply=True, verify_all=True) == 0
    assert (ep / "frames.bin").stat().st_size == size       # untouched


def test_a_non_dense_episode_is_refused(tmp_path):
    ep, _ = _episode(tmp_path, takeover_at={10})
    man = json.loads((ep / "manifest.json").read_text())
    man["n_frames"] = 39                                     # ticks say 40
    (ep / "manifest.json").write_text(json.dumps(man))
    assert prune_mod.prune(ep, pad=1, apply=True, verify_all=True) == 2


def test_an_episode_with_no_takeover_is_left_alone(tmp_path):
    ep, _ = _episode(tmp_path, takeover_at=set())
    size = (ep / "frames.bin").stat().st_size
    assert prune_mod.prune(ep, pad=1, apply=True, verify_all=True) == 0
    assert (ep / "frames.bin").stat().st_size == size
    assert not (ep / "frames_index.json").exists()
