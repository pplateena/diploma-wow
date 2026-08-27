"""Chunked-policy tests (2026-08-22) — synthetic episode through the real
EpisodeWriter, no real model inference beyond a tiny from-scratch ResNet18
forward. Covers the load-bearing details: chunk targets come from ticks
t+1..t+H (not t..t+H-1), counts convert to degrees via the V7 constant,
and the RMB / in-race / source gates each actually gate."""
from __future__ import annotations

import numpy as np
import pytest
import torch

from mountnav.actuation.uinput_actuator import DEG_PER_COUNT
from mountnav.policy.chunks import extract_chunks
from mountnav.policy.dataset import ChunkDataset
from mountnav.policy.eval import (
    baseline_repeat_prev, baseline_train_mean, baseline_zero, chunk_metrics,
)
from mountnav.policy.model import ChunkPolicy, load_policy, save_policy
from mountnav.recorder.writer import EpisodeWriter, read_episode
from mountnav.schemas import Action, Telemetry, Tick

SHAPE = (8, 12, 3)


def _telem(in_race: bool = True) -> Telemetry:
    return Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=50.0, ground_speed=0.0,
                     charges=3.0, is_gliding=True, can_glide=True, is_flying=True,
                     is_falling=False, in_race=in_race, race_starting=False,
                     race_time=1.0, ring_index=0, game_time=100.0)


def _action(dyaw: float, dpitch: float, mouse_right: bool = True,
            source: str = "human") -> Action:
    return Action(dyaw=dyaw, dpitch=dpitch, ability="none", source=source,
                  state="VISIBLE", mouse_left=False, mouse_right=mouse_right,
                  keys_held=())


def _tick(seq: int, action: Action, telem: Telemetry | None) -> Tick:
    return Tick(seq=seq, t_tick=seq * 0.02, telem=telem, perception=None,
                target=None, action=action, stage_latency_ms={})


def _write_episode(tmp_path, ticks):
    writer = EpisodeWriter(tmp_path / "ep", SHAPE, {"course": "test"})
    for i, tick in enumerate(ticks):
        image = np.full(SHAPE, i % 256, dtype=np.uint8)
        writer.write(image, tick)
    writer.close()
    return tmp_path / "ep"


def _uniform_ticks(n: int) -> list[Tick]:
    """Tick k carries counts (k, -k) — distinguishable targets per index."""
    return [_tick(k, _action(dyaw=float(k), dpitch=float(-k)), _telem())
            for k in range(n)]


def test_chunk_targets_are_next_h_ticks_in_degrees(tmp_path):
    ep = _write_episode(tmp_path, _uniform_ticks(10))
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=3, stride=1)
    # last eligible observation tick: t=6 (needs ticks 7,8,9)
    assert [s.frame_idx for s in samples] == [0, 1, 2, 3, 4, 5, 6]
    s0 = samples[0]
    expected = np.array([[1, -1], [2, -2], [3, -3]], dtype=np.float32) * DEG_PER_COUNT
    np.testing.assert_allclose(s0.target, expected, rtol=1e-6)
    np.testing.assert_allclose(s0.prev_action,
                               np.array([0.0, 0.0], dtype=np.float32))
    # prev_action is the observation tick's own action
    np.testing.assert_allclose(samples[4].prev_action,
                               np.array([4, -4], dtype=np.float32) * DEG_PER_COUNT)


def test_stride_steps_observation_ticks(tmp_path):
    ep = _write_episode(tmp_path, _uniform_ticks(10))
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=2, stride=3)
    assert [s.frame_idx for s in samples] == [0, 3, 6]


def test_target_shift_moves_chunk_start(tmp_path):
    ep = _write_episode(tmp_path, _uniform_ticks(10))
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=3, stride=1, target_shift=3)
    # chunk for t=0 is now ticks 3,4,5; last eligible t needs ticks t+3..t+5
    expected = np.array([[3, -3], [4, -4], [5, -5]], dtype=np.float32) * DEG_PER_COUNT
    np.testing.assert_allclose(samples[0].target, expected, rtol=1e-6)
    assert [s.frame_idx for s in samples] == [0, 1, 2, 3, 4]
    # prev_action stays the observation tick's own action, shift-independent
    np.testing.assert_allclose(samples[2].prev_action,
                               np.array([2, -2], dtype=np.float32) * DEG_PER_COUNT)
    with pytest.raises(ValueError):
        extract_chunks(ep, ticks, horizon=3, target_shift=0)


def test_rmb_gate_drops_chunks_containing_released_ticks(tmp_path):
    ticks = _uniform_ticks(8)
    ticks[4] = _tick(4, _action(4.0, -4.0, mouse_right=False), _telem())
    ep = _write_episode(tmp_path, ticks)
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=2, stride=1)
    # chunks covering tick 4 (observations t=2 and t=3) are gone; the
    # observation tick's own RMB state is not gated, so t=4 itself stays.
    assert [s.frame_idx for s in samples] == [0, 1, 4, 5]
    ungated = extract_chunks(ep, ticks, horizon=2, stride=1, require_rmb=False)
    assert [s.frame_idx for s in ungated] == [0, 1, 2, 3, 4, 5]


def test_in_race_gate_uses_observation_tick_telemetry(tmp_path):
    ticks = _uniform_ticks(8)
    ticks[0] = _tick(0, _action(0.0, 0.0), _telem(in_race=False))
    ticks[1] = _tick(1, _action(1.0, -1.0), None)  # decode failure -> not in race
    ep = _write_episode(tmp_path, ticks)
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=2, stride=1)
    assert [s.frame_idx for s in samples] == [2, 3, 4, 5]


def test_source_gate_excludes_non_human_ticks(tmp_path):
    ticks = _uniform_ticks(6)
    ticks[3] = _tick(3, _action(3.0, -3.0, source="pursuit_bc"), _telem())
    ep = _write_episode(tmp_path, ticks)
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=2, stride=1)
    # t=3 fails as observation; chunks from t=1,2 would contain it
    assert [s.frame_idx for s in samples] == [0]


def test_dataset_shapes_and_normalization(tmp_path):
    ep = _write_episode(tmp_path, _uniform_ticks(10))
    _, _, ticks = read_episode(ep)
    samples = extract_chunks(ep, ticks, horizon=3, stride=1)
    ds = ChunkDataset(samples, input_hw=(16, 24))
    image, target = ds[0]
    assert image.shape == (3, 16, 24)
    assert image.dtype == torch.float32
    assert target.shape == (3, 2)
    assert len(ds) == len(samples)


def test_model_forward_shape_and_roundtrip(tmp_path):
    policy = ChunkPolicy(horizon=4, hidden=32, pretrained=False, input_hw=(16, 24))
    policy.eval()
    x = torch.zeros(2, 3, 16, 24)
    with torch.no_grad():
        out = policy(x)
    assert out.shape == (2, 4, 2)

    path = tmp_path / "policy.pt"
    save_policy(policy, path)
    loaded = load_policy(path)
    assert loaded.horizon == 4 and loaded.input_hw == (16, 24)
    with torch.no_grad():
        np.testing.assert_allclose(loaded(x).numpy(), out.numpy(), rtol=1e-6)


def test_baselines_and_metrics():
    targets = np.array([[[1.0, 0.0], [1.0, 0.0]],
                        [[0.0, 2.0], [0.0, 2.0]]], dtype=np.float32)
    zero = baseline_zero(targets)
    assert zero.shape == targets.shape and zero.sum() == 0.0

    prev = np.array([[1.0, 0.0], [0.0, 2.0]], dtype=np.float32)
    repeat = baseline_repeat_prev(prev, horizon=2)
    np.testing.assert_allclose(repeat, targets)  # perfectly persistent data

    m = chunk_metrics(repeat, targets)
    assert m["rmse"] == 0.0 and m["compound_rmse_yaw"] == 0.0

    mean = baseline_train_mean(targets, n=2)
    assert mean.shape == targets.shape
    np.testing.assert_allclose(mean[0], targets.mean(axis=0))

    with pytest.raises(ValueError):
        chunk_metrics(np.zeros((1, 2, 2)), targets)


def test_column_names_match_feature_dim_and_resolve_by_pattern():
    """`column_names` is the source of truth `--drop-cols` resolves against,
    so it must stay exactly as long as the row the builder emits."""
    from mountnav.policy.features import (
        FeatureConfig, base_dim, column_names, resolve_columns)

    cfg = FeatureConfig(per_class=True, use_facing_rate=True)
    names = column_names(cfg)
    assert len(names) == base_dim(cfg)
    # the gate column is defined as block offset + 2; that must BE cur.fresh
    assert names[2] == "cur.fresh"
    assert resolve_columns(cfg, ["cur.fresh"]) == [2]
    assert resolve_columns(cfg, ["nxt.*"]) == [8, 9, 10, 11, 12, 13, 14, 15]
    assert resolve_columns(cfg, ["cur.conf", "nxt.conf"]) == [4, 12]
    # a flag that matches nothing must fail loudly: silently ignoring it would
    # produce a run that looks like the ablation and IS the control
    with pytest.raises(ValueError):
        resolve_columns(cfg, ["nope.column"])

    lean = FeatureConfig(per_class=True, lean_telemetry=True)
    assert len(column_names(lean)) == base_dim(lean)
    pooled = FeatureConfig(per_class=False)
    assert column_names(pooled)[0] == "det.u"


def test_vec_drop_removes_mlp_input_but_keeps_the_gate():
    """Dropping `cur.fresh` must blind the MLP to it while it still gates the
    image branch — otherwise the ablation silently disables gating instead."""
    from mountnav.policy.model import HybridPolicy

    torch.manual_seed(0)
    policy = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                          input_hw=(16, 24), gate_col=2, vec_drop=(2,))
    policy.eval()
    img = torch.rand(2, 3, 16, 24)

    # the gate still sees column 2: fresh=1 zeroes the image branch, fresh=0
    # does not, so the two must give different outputs
    v_fresh = torch.zeros(2, 6); v_fresh[:, 2] = 1.0
    v_lost = torch.zeros(2, 6)
    with torch.no_grad():
        assert not torch.allclose(policy(img, v_fresh), policy(img, v_lost))

    # but the MLP path is blind to it: changing column 2 while holding the
    # gate's effect fixed changes nothing. Compare a non-gated model.
    nogate = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                          input_hw=(16, 24), gate_col=-1, vec_drop=(2,))
    nogate.eval()
    with torch.no_grad():
        torch.testing.assert_close(nogate(img, v_fresh), nogate(img, v_lost))
    # a column that was NOT dropped still moves the output
    v_other = torch.zeros(2, 6); v_other[:, 3] = 1.0
    with torch.no_grad():
        assert not torch.allclose(nogate(img, v_other), nogate(img, v_lost))


def test_vec_drop_round_trips_through_save_load(tmp_path):
    from mountnav.policy.model import HybridPolicy

    torch.manual_seed(0)
    policy = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                          input_hw=(16, 24), gate_col=2, vec_drop=(2, 4))
    policy.eval()
    path = tmp_path / "ablated.pt"
    save_policy(policy, path)
    loaded = load_policy(path)
    assert loaded.vec_drop == (2, 4)
    img = torch.rand(1, 3, 16, 24)
    vec = torch.rand(1, 6)
    with torch.no_grad():
        torch.testing.assert_close(loaded(img, vec), policy(img, vec))


def test_checkpoints_saved_before_vec_drop_still_load(tmp_path):
    """Adding an architecture knob must never invalidate existing checkpoints.

    `vec_keep` is derived from `vec_drop` and must stay OUT of `state_dict`:
    as a persistent buffer it broke every hybrid checkpoint saved before the
    ablation work with `Missing key(s): vec_keep`, including the two models
    live control loads (2026-08-25). Same failure mode as the earlier
    norm_mean/norm_std regression, so it gets the same guard."""
    from mountnav.policy.model import HybridPolicy

    torch.manual_seed(0)
    policy = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                          input_hw=(16, 24), gate_col=2)
    policy.eval()          # BatchNorm rejects a batch of 1 in train mode
    assert "vec_keep" not in policy.state_dict()

    # simulate a pre-feature checkpoint: no `vec_drop` key at all
    path = tmp_path / "old.pt"
    save_policy(policy, path)
    ck = torch.load(path, map_location="cpu", weights_only=False)
    del ck["vec_drop"]
    torch.save(ck, path)

    loaded = load_policy(path)
    assert loaded.vec_drop == ()
    img, vec = torch.rand(1, 3, 16, 24), torch.rand(1, 6)
    with torch.no_grad():
        torch.testing.assert_close(loaded(img, vec), policy(img, vec))


def test_gate_any_uses_the_max_of_its_columns():
    """Gating on `cur.fresh` alone hands 7.4% of frames to the image branch
    while a next-ring detection sits unused (measured 2026-08-25). With
    gate_cols the image must be off when EITHER ring is fresh."""
    from mountnav.policy.model import HybridPolicy

    torch.manual_seed(0)
    p = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                     input_hw=(16, 24), gate_cols=(2, 4))
    p.eval()
    img = torch.rand(2, 3, 16, 24)

    img2 = torch.rand(2, 3, 16, 24)
    blind = torch.zeros(2, 6)                      # neither ring
    cur = torch.zeros(2, 6); cur[:, 2] = 1.0       # current only
    nxt = torch.zeros(2, 6); nxt[:, 4] = 1.0       # next only

    # The claim is about the IMAGE, not the vector: when the gate is closed
    # the image branch is zeroed, so swapping the image changes nothing. The
    # `nxt` row is the new behaviour - previously only `cur` closed the gate.
    with torch.no_grad():
        torch.testing.assert_close(p(img, cur), p(img2, cur))
        torch.testing.assert_close(p(img, nxt), p(img2, nxt))
        # and with neither ring the image very much does matter
        assert not torch.allclose(p(img, blind), p(img2, blind))

    # a single-column gate must NOT close on the next ring - the old behaviour
    old = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                       input_hw=(16, 24), gate_col=2)
    old.eval()
    with torch.no_grad():
        torch.testing.assert_close(old(img, cur), old(img2, cur))
        assert not torch.allclose(old(img, nxt), old(img2, nxt))


def test_vec_scale_attenuates_and_drop_still_wins():
    from mountnav.policy.model import HybridPolicy

    torch.manual_seed(0)
    half = HybridPolicy(input_dim=4, horizon=2, hidden=8, pretrained=False,
                        input_hw=(16, 24), vec_scale=((1, 0.5),))
    half.eval()
    torch.testing.assert_close(half.vec_keep, torch.tensor([1.0, 0.5, 1.0, 1.0]))

    # a column both scaled and dropped is dropped: 0 beats any factor
    both = HybridPolicy(input_dim=4, horizon=2, hidden=8, pretrained=False,
                        input_hw=(16, 24), vec_scale=((1, 0.5),), vec_drop=(1,))
    torch.testing.assert_close(both.vec_keep, torch.tensor([1.0, 0.0, 1.0, 1.0]))

    # scaling a column halves its contribution relative to no scaling
    img, vec = torch.rand(1, 3, 16, 24), torch.zeros(1, 4)
    vec[0, 1] = 2.0
    plain = HybridPolicy(input_dim=4, horizon=2, hidden=8, pretrained=False,
                         input_hw=(16, 24))
    plain.eval(); plain.load_state_dict(half.state_dict())
    scaled_in = vec.clone(); scaled_in[0, 1] = 1.0
    with torch.no_grad():
        torch.testing.assert_close(half(img, vec), plain(img, scaled_in))


def test_vec_scale_and_gate_cols_round_trip(tmp_path):
    from mountnav.policy.model import HybridPolicy

    torch.manual_seed(0)
    p = HybridPolicy(input_dim=6, horizon=2, hidden=8, pretrained=False,
                     input_hw=(16, 24), gate_cols=(2, 4), vec_scale=((3, 0.25),))
    p.eval()
    path = tmp_path / "scaled.pt"
    save_policy(p, path)
    loaded = load_policy(path)
    assert loaded.gate_cols == (2, 4)
    assert loaded.vec_scale == ((3, 0.25),)
    img, vec = torch.rand(1, 3, 16, 24), torch.rand(1, 6)
    with torch.no_grad():
        torch.testing.assert_close(loaded(img, vec), p(img, vec))
