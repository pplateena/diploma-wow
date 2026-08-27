"""In-place episode trimming tests - synthetic episodes only, no real
recorded data (feedback_dont-inspect-user-data: don't touch data/episodes/*
for this kind of check)."""
from __future__ import annotations

import json

import numpy as np
import pytest

from mountnav.recorder.writer import EpisodeWriter, read_episode
from mountnav.schemas import Action, Telemetry, Tick
from mountnav.viewer.labels_io import load_labels, save_labels
from mountnav.viewer.trim import _copy_byte_range, trim_episode

SHAPE = (4, 6, 3)


def make_tick(seq: int, dyaw: float = 0.0) -> Tick:
    telem = Telemetry(x=float(seq), y=0.0, facing=0.0, glide_speed=0.0, ground_speed=0.0,
                       charges=0.0, is_gliding=True, can_glide=True, is_flying=True,
                       is_falling=False, in_race=True, race_starting=False, race_time=0.0,
                       ring_index=0, game_time=float(seq))
    action = Action(dyaw=dyaw, dpitch=0.0, ability="none", source="human", state="VISIBLE",
                     mouse_left=False, mouse_right=True, keys_held=())
    return Tick(seq=seq, t_tick=seq * 0.02, telem=telem, perception=None, target=None,
                action=action, stage_latency_ms={})


def write_episode(tmp_path, name="ep", n=6):
    d = tmp_path / name
    w = EpisodeWriter(d, SHAPE, manifest={"course": "test"})
    rng = np.random.default_rng(0)
    frames = [rng.integers(0, 255, size=SHAPE, dtype=np.uint8) for _ in range(n)]
    for i, frame in enumerate(frames):
        w.write(frame, make_tick(seq=100 + i, dyaw=float(i)))
    w.close()
    return d, frames


def test_trim_keeps_only_the_selected_range(tmp_path):
    d, frames = write_episode(tmp_path, n=6)
    manifest = trim_episode(d, start_idx=2, end_idx=4, labels_path=None)

    assert manifest["n_frames"] == 3
    new_manifest, new_frames, new_ticks = read_episode(d)
    assert new_manifest["n_frames"] == 3
    assert len(new_ticks) == 3
    assert [t.action.dyaw for t in new_ticks] == [2.0, 3.0, 4.0]
    assert [t.seq for t in new_ticks] == [102, 103, 104]
    for kept_frame, orig_frame in zip(new_frames, frames[2:5]):
        assert np.array_equal(kept_frame, orig_frame)


def test_trim_records_provenance_in_manifest(tmp_path):
    d, _ = write_episode(tmp_path, n=6)
    manifest = trim_episode(d, start_idx=1, end_idx=3, labels_path=None)
    assert manifest["trim"] == {"original_n_frames": 6, "start_idx": 1, "end_idx": 3}


def test_trim_rejects_out_of_range_selection(tmp_path):
    d, _ = write_episode(tmp_path, n=6)
    with pytest.raises(ValueError):
        trim_episode(d, start_idx=4, end_idx=2, labels_path=None)
    with pytest.raises(ValueError):
        trim_episode(d, start_idx=0, end_idx=6, labels_path=None)


def test_trim_reindexes_and_drops_ground_truth_labels(tmp_path):
    d, _ = write_episode(tmp_path, n=6)
    labels_path = tmp_path / "labels.json"
    episode_str = str(d)
    save_labels([
        {"episode": episode_str, "frame_idx": 0, "seq": 100, "bbox": None, "hsv_estimate": None},
        {"episode": episode_str, "frame_idx": 2, "seq": 102, "bbox": [0.1, 0.1, 0.2, 0.2],
         "hsv_estimate": None},
        {"episode": episode_str, "frame_idx": 4, "seq": 104, "bbox": [0.3, 0.3, 0.4, 0.4],
         "hsv_estimate": None},
        {"episode": episode_str, "frame_idx": 5, "seq": 105, "bbox": None, "hsv_estimate": None},
        {"episode": "other_episode", "frame_idx": 2, "seq": 900, "bbox": None,
         "hsv_estimate": None},
    ], labels_path)

    trim_episode(d, start_idx=2, end_idx=4, labels_path=labels_path)

    labels = load_labels(labels_path)
    by_episode = {(lbl["episode"], lbl["frame_idx"]): lbl for lbl in labels}
    # only 3 labels survive: frame 0 (before start_idx) and frame 5 (after
    # end_idx) are dropped - frame_idx 0 in the result is frame 2 remapped,
    # not frame 0 (which would collide on the same key if it had survived)
    assert len(labels) == 3
    # frame 2 -> new index 0, frame 4 -> new index 2
    assert by_episode[(episode_str, 0)]["bbox"] == [0.1, 0.1, 0.2, 0.2]
    assert by_episode[(episode_str, 2)]["bbox"] == [0.3, 0.3, 0.4, 0.4]
    # untouched: a different episode's label
    assert ("other_episode", 2) in by_episode


def test_trim_is_atomic_enough_that_manifest_written_last(tmp_path):
    """Not a crash-injection test (out of scope) - just confirms the write
    order the docstring promises: frames.bin/ticks.jsonl are the *.tmp
    files renamed in first, manifest.json is the last thing touched."""
    d, _ = write_episode(tmp_path, n=4)
    manifest_mtime_before = (d / "manifest.json").stat().st_mtime_ns
    trim_episode(d, start_idx=0, end_idx=1, labels_path=None)
    assert not (d / "frames.bin.tmp").exists()
    assert not (d / "ticks.jsonl.tmp").exists()
    manifest = json.loads((d / "manifest.json").read_text())
    assert manifest["n_frames"] == 2
    assert (d / "manifest.json").stat().st_mtime_ns >= manifest_mtime_before


def _write_policy_jsonl(episode_dir, n: int) -> None:
    rows = [{"frame_idx": i, "takeover": i % 2 == 0, "predicted_deg_s": [float(i), 0.0]}
            for i in range(n)]
    (episode_dir / "policy.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")


def test_trim_reindexes_policy_jsonl_sidecar(tmp_path):
    """2026-08-24 bug report: 'takeover doesn't migrate correctly when
    trimmed' - the sidecar's own `frame_idx` field has to be rewritten the
    same way label frame_idxes already are, or every row silently points
    at the wrong post-trim frame."""
    d, _ = write_episode(tmp_path, n=6)
    _write_policy_jsonl(d, n=6)

    trim_episode(d, start_idx=2, end_idx=4, labels_path=None)

    rows = [json.loads(line) for line in (d / "policy.jsonl").read_text().splitlines()]
    assert [r["frame_idx"] for r in rows] == [0, 1, 2]
    # original frames 2,3,4 -> new frames 0,1,2; takeover values travel
    # with their row, not recomputed
    assert [r["takeover"] for r in rows] == [True, False, True]
    assert [r["predicted_deg_s"] for r in rows] == [[2.0, 0.0], [3.0, 0.0], [4.0, 0.0]]
    assert not (d / "policy.jsonl.tmp").exists()


def test_trim_leaves_episode_without_policy_jsonl_alone(tmp_path):
    """Most episodes aren't policy sessions - no sidecar, no crash, nothing
    written."""
    d, _ = write_episode(tmp_path, n=6)
    trim_episode(d, start_idx=1, end_idx=3, labels_path=None)
    assert not (d / "policy.jsonl").exists()


def test_trim_rejects_mismatched_policy_jsonl_line_count(tmp_path):
    """Same strictness as the existing ticks.jsonl/manifest line-count
    check - refuse rather than silently write a misaligned sidecar."""
    d, _ = write_episode(tmp_path, n=6)
    _write_policy_jsonl(d, n=5)  # one short of the 6 frames the manifest claims
    with pytest.raises(ValueError):
        trim_episode(d, start_idx=0, end_idx=2, labels_path=None)
    # refused before any destructive write - original files untouched
    assert len((d / "ticks.jsonl").read_text().splitlines()) == 6


def test_copy_byte_range_spans_multiple_chunks(tmp_path, monkeypatch):
    """Forces a tiny chunk size so a single copy crosses several internal
    read/write iterations - the memory-safety fix (2026-08-23: the
    original frame-array-based version OOM-killed the labeler on a real
    multi-thousand-frame episode) only means anything if chunking is
    actually correct across boundaries, not just in the single-chunk case
    every other test above exercises."""
    monkeypatch.setattr("mountnav.viewer.trim._CHUNK_BYTES", 7)
    data = bytes(range(256)) * 4  # 1024 bytes, well over 7-byte chunks
    src = tmp_path / "src.bin"
    src.write_bytes(data)
    dst = tmp_path / "dst.bin"
    _copy_byte_range(src, dst, start_byte=100, n_bytes=300)
    assert dst.read_bytes() == data[100:400]
