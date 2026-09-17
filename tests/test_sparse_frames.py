"""Tick-addressed frames for pruned episodes (2026-09-16).

`scripts/prune_takeover_frames.py` keeps only the frames around takeover
spans, so row N of `frames.bin` stops being tick N. Every consumer on the
training path indexed `frames[tick]` regardless - the detection pass, the
frame cache, the chunk dataset - and would have paired ticks with the wrong
images without a single error.

`recorder.writer.read_episode` now binds rows to ticks through
`frames_index.json` (RECORDER_FREEZE section 2), and these tests hold the
three things that matter:

- a stored tick serves ITS OWN frame, on every path that reads frames;
- a tick whose frame was dropped raises, never serves a neighbour's;
- every way the binding could disagree with itself refuses to load.

Synthetic episodes only (feedback_dont-inspect-user-data). Each frame is
filled with its own tick number, so a misbinding shows up as a wrong value
rather than as a shape that happens to match.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from mountnav.policy.chunks import extract_chunks
from mountnav.policy.frame_cache import build, load_frame_cache
from mountnav.recorder.writer import (
    FRAMES_INDEX, EpisodeWriter, FrameNotStored, SparseFrames, bind_frames,
    frame_binding, has_frame, read_episode, stored_ticks,
)
from mountnav.schemas import Action, Telemetry, Tick

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "prune_takeover_frames", _ROOT / "scripts" / "prune_takeover_frames.py")
prune_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(prune_mod)

SHAPE = (4, 6, 3)
N = 40
TAKEOVER = {10, 11, 12, 30}          # two spans; pad 2 keeps 8-14 and 28-32
KEPT = [8, 9, 10, 11, 12, 13, 14, 28, 29, 30, 31, 32]


def _tick(i: int, source: str) -> Tick:
    telem = Telemetry(x=float(i), y=0.0, facing=float(i), glide_speed=1.0,
                      ground_speed=1.0, charges=0.0, is_gliding=True,
                      can_glide=True, is_flying=True, is_falling=False,
                      in_race=True, race_starting=False, race_time=0.0,
                      ring_index=0, game_time=1000.0 + 0.021 * i)
    action = Action(dyaw=float(i), dpitch=0.0, ability="none", source=source,
                    state="VISIBLE", mouse_left=False, mouse_right=True,
                    keys_held=())
    return Tick(seq=500 + i, t_tick=0.021 * i, telem=telem, perception=None,
                target=None, action=action, stage_latency_ms={})


def _frame(i: int) -> np.ndarray:
    return np.full(SHAPE, i, dtype=np.uint8)


def _dagger_episode(tmp_path: Path, name: str = "g6_test_default_dag1") -> Path:
    """A dense DAgger-shaped episode: human-authored on takeover ticks,
    policy-authored elsewhere, with a policy.jsonl bound on t_capture."""
    d = tmp_path / name
    w = EpisodeWriter(d, SHAPE, manifest={"course": "test", "section": "dagger"})
    for i in range(N):
        w.write(_frame(i), _tick(i, "human" if i in TAKEOVER else "policy"))
    w.close()
    (d / "policy.jsonl").write_text("\n".join(
        json.dumps({"frame_idx": i, "t_capture": 0.021 * i,
                    "takeover": i in TAKEOVER}) for i in range(N)) + "\n")
    return d


@pytest.fixture
def pruned(tmp_path) -> Path:
    d = _dagger_episode(tmp_path)
    assert prune_mod.prune(d, pad=2, apply=True, verify_all=True) == 0
    return d


# ---------------------------------------------------------------------------
# 1. the binding
# ---------------------------------------------------------------------------

def test_a_dense_episode_still_reads_as_the_plain_memmap(tmp_path):
    """The 44 dense atlas episodes take exactly the path they always did."""
    d = _dagger_episode(tmp_path)
    _m, frames, ticks = read_episode(d)
    assert isinstance(frames, np.memmap)
    assert not isinstance(frames, SparseFrames)
    assert len(frames) == len(ticks) == N
    assert list(stored_ticks(frames)) == list(range(N))


def test_a_pruned_episode_is_addressed_by_tick_not_by_row(pruned):
    _m, frames, ticks = read_episode(pruned)
    assert isinstance(frames, SparseFrames)
    assert len(frames) == len(ticks) == N           # tick space, not row space
    assert list(frames.stored_ticks) == KEPT
    for t in KEPT:
        assert (frames[t] == t).all(), f"tick {t} served another tick's frame"


def test_the_bug_this_exists_for(pruned):
    """Row 0 of the pruned file is tick 8. Positional reading - what every
    consumer did - gets tick 8's frame when it asks for tick 0."""
    _m, frames, _t = read_episode(pruned)
    assert (frames.store[0] == 8).all()
    with pytest.raises(FrameNotStored):
        frames[0]


@pytest.mark.parametrize("tick", [0, 7, 15, 27, 33, N - 1])
def test_a_dropped_tick_raises_rather_than_serving_a_neighbour(pruned, tick):
    _m, frames, _t = read_episode(pruned)
    assert not frames.has(tick)
    with pytest.raises(FrameNotStored):
        frames[tick]


def test_not_stored_is_a_key_error_as_the_freeze_specifies(pruned):
    """RECORDER_FREEZE section 2: a broken binding 'fails as a missing key'."""
    assert issubclass(FrameNotStored, KeyError)


def test_negative_ticks_count_from_the_end_like_an_array(pruned):
    _m, frames, _t = read_episode(pruned)
    assert (frames[-(N - 32)] == 32).all()
    with pytest.raises(IndexError):
        frames[N]


def test_a_slice_is_refused_not_emulated(pruned):
    """Ticks 8..14 are contiguous; ticks 12..30 are not contiguous rows.
    Half-supporting slices is how one of them silently returns the other."""
    _m, frames, _t = read_episode(pruned)
    with pytest.raises(TypeError):
        frames[8:12]


def test_has_frame_and_stored_ticks_answer_for_both_kinds(tmp_path, pruned):
    _m, sparse, _t = read_episode(pruned)
    _m, dense, _t = read_episode(_dagger_episode(tmp_path, "g6_dense_default_opt1"))
    assert has_frame(dense, 0) and has_frame(dense, N - 1) and not has_frame(dense, N)
    assert has_frame(sparse, 8) and not has_frame(sparse, 0)


# ---------------------------------------------------------------------------
# 2. every disagreement refuses to load
# ---------------------------------------------------------------------------

def _index(d: Path) -> dict:
    return json.loads((d / FRAMES_INDEX).read_text())


def _write_index(d: Path, index: dict) -> None:
    (d / FRAMES_INDEX).write_text(json.dumps(index))


def test_a_manifest_that_says_pruned_needs_its_index(pruned):
    (pruned / FRAMES_INDEX).unlink()
    with pytest.raises(ValueError, match="frames_pruned"):
        read_episode(pruned)


def test_an_index_the_manifest_does_not_declare_is_refused(pruned):
    man = json.loads((pruned / "manifest.json").read_text())
    del man["frames_pruned"]
    (pruned / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(ValueError, match="does not declare"):
        read_episode(pruned)


def test_frame_idx_disagreeing_with_game_time_is_refused(pruned):
    """The two recorded descriptions of the binding have to agree."""
    idx = _index(pruned)
    idx["frame_idx"][3] += 1
    _write_index(pruned, idx)
    with pytest.raises(ValueError, match="frame_idx says"):
        read_episode(pruned)


def test_a_game_time_no_tick_carries_is_refused(pruned):
    idx = _index(pruned)
    idx["game_time"][0] = 99999.0
    _write_index(pruned, idx)
    with pytest.raises(ValueError, match="matches no tick"):
        read_episode(pruned)


def test_a_row_without_game_time_is_refused(pruned):
    idx = _index(pruned)
    idx["game_time"][0] = None
    _write_index(pruned, idx)
    with pytest.raises(ValueError, match="no game_time"):
        read_episode(pruned)


def test_rows_out_of_capture_order_are_refused(pruned):
    idx = _index(pruned)
    for key in ("frame_idx", "game_time"):
        idx[key][0], idx[key][1] = idx[key][1], idx[key][0]
    _write_index(pruned, idx)
    with pytest.raises(ValueError, match="capture order"):
        read_episode(pruned)


def test_an_index_of_the_wrong_length_is_refused(pruned):
    idx = _index(pruned)
    for key in ("frame_idx", "game_time"):
        idx[key].pop()
    _write_index(pruned, idx)
    with pytest.raises(ValueError, match="one game_time"):
        read_episode(pruned)


def test_a_game_time_two_ticks_carry_is_refused(pruned):
    gts = [1000.0 + 0.021 * i for i in range(N)]
    gts[9] = gts[8]                                  # a repeated decode
    man = json.loads((pruned / "manifest.json").read_text())
    with pytest.raises(ValueError, match="more than one tick"):
        frame_binding(pruned, gts, len(KEPT), man)


def test_bind_frames_applies_the_same_binding_to_another_store(pruned):
    """The frame cache holds rows in frames.bin's order and is bound the same way."""
    store = np.stack([np.full((2, 2, 3), t, np.uint8) for t in KEPT])
    bound = bind_frames(store, pruned)
    assert isinstance(bound, SparseFrames)
    assert (bound[30] == 30).all()


# ---------------------------------------------------------------------------
# 3. the consumers
# ---------------------------------------------------------------------------

def test_chunks_observe_only_ticks_that_have_a_frame(pruned):
    _m, frames, ticks = read_episode(pruned)
    with_frames = extract_chunks(pruned, ticks, horizon=2, stride=1,
                                 require_source=None, frames=frames)
    without = extract_chunks(pruned, ticks, horizon=2, stride=1,
                             require_source=None)
    assert {s.frame_idx for s in with_frames} <= set(KEPT)
    assert len(without) > len(with_frames), "the filter changed nothing"


def test_the_chunk_filter_leaves_dense_episodes_alone(tmp_path):
    d = _dagger_episode(tmp_path)
    _m, frames, ticks = read_episode(d)
    a = extract_chunks(d, ticks, horizon=2, stride=1, require_source=None, frames=frames)
    b = extract_chunks(d, ticks, horizon=2, stride=1, require_source=None)
    assert [s.frame_idx for s in a] == [s.frame_idx for s in b]


def test_every_chunk_sample_reads_its_own_frame_through_the_dataset(pruned):
    from mountnav.policy.dataset import ChunkDataset
    _m, frames, ticks = read_episode(pruned)
    samples = extract_chunks(pruned, ticks, horizon=2, stride=1,
                             require_source=None, frames=frames)
    ds = ChunkDataset(samples, input_hw=(4, 6), use_frame_cache=False)
    for i, s in enumerate(samples):
        img = np.asarray(ds._episode_frames(str(pruned))[s.frame_idx])
        assert (img == s.frame_idx).all()
        ds[i]                                        # the real path does not raise


def test_the_frame_cache_of_a_pruned_episode_serves_ticks(pruned, tmp_path):
    root = tmp_path / "cache"
    n, _dt = build(pruned, (4, 6), root=root)
    assert n == len(KEPT), "the cache must mirror frames.bin row for row"
    cache = load_frame_cache(pruned, (4, 6), root=root)
    assert isinstance(cache, SparseFrames)
    for t in KEPT:
        assert (np.asarray(cache[t]) == t).all()
    with pytest.raises(FrameNotStored):
        cache[0]


def test_the_detection_pass_observes_each_stored_tick_with_its_own_frame(pruned, tmp_path):
    """`observe_episode` on a pruned episode, with a fake detector that
    records which pixels it was shown for which tick."""
    sys.path.insert(0, str(_ROOT / "scripts" / "gen5"))
    sys.path.insert(0, str(_ROOT / "scripts" / "perception"))
    import observe_gen5 as og
    from mountnav.perception_v2.types import Observation

    seen: dict[int, int] = {}

    class _Observer:
        grid_shape = (1, 1)

        def observe(self, frame):
            seen[frame.seq - 500] = int(frame.image[0, 0, 0])
            return Observation(seq=frame.seq, t_capture=frame.t_capture,
                               frame_hw=frame.image.shape[:2], boxes=(), grids=())

    class _Fp:
        def as_dict(self):
            return {}

    out = tmp_path / "obs"
    stats = og.observe_episode(_Observer(), pruned, out, _Fp(), {}, prefetch=0)
    assert stats["frames"] == len(KEPT)
    assert sorted(seen) == KEPT
    assert all(pixel == tick for tick, pixel in seen.items())
    index = json.loads((out / "index.json").read_text())
    assert index["frame_idx"] == KEPT
    assert index["game_time"] == [1000.0 + 0.021 * t for t in KEPT]
