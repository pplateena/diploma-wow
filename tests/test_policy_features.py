"""Feature-vector tests (2026-08-23): fusion mirrors FallbackDetector,
last-known + age semantics, presence flags gate zeros, history stacking
clamps at episode start, normalization leaves flag columns untouched, and
the vector/hybrid models round-trip through save/load."""
from __future__ import annotations

import numpy as np
import pytest
import torch

from mountnav.policy.features import (
    FeatureConfig, FeatureState, _continuous_mask, apply_normalization, base_dim,
    build_base_matrix, candidate_boxes, column_names,
    feature_dim, fuse_detection, normalize_stats, stack_history, stream_columns,
)
from mountnav.policy.model import HybridPolicy, VectorPolicy, load_policy, save_policy
from mountnav.viewer.labels_io import CURRENT, NEXT
from mountnav.schemas import Action, Telemetry, Tick


def _telem(glide=50.0):
    return Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=glide, ground_speed=0.0,
                     charges=3.0, is_gliding=True, can_glide=True, is_flying=True,
                     is_falling=False, in_race=True, race_starting=False,
                     race_time=1.0, ring_index=0, game_time=100.0)


def _tick(i, telem=True):
    action = Action(dyaw=0.0, dpitch=0.0, ability="none", source="human",
                    state="VISIBLE", mouse_left=False, mouse_right=True, keys_held=())
    return Tick(seq=i, t_tick=i * 0.1, telem=_telem() if telem else None,
                perception=None, target=None, action=action, stage_latency_ms={})


def test_fusion_yolo_beats_head_and_respects_threshold():
    row = {"yolo": [[0.5, 0.5, 0.9], [0.1, 0.1, 0.3]], "head": [0.0, 0.0, 0.99]}
    uv, conf, source = fuse_detection(row, yolo_conf=0.25)
    assert uv == (0.5, 0.5) and conf == 0.9 and source == "yolo"
    # all yolo boxes below threshold -> head wins
    uv, conf, source = fuse_detection({"yolo": [[0.5, 0.5, 0.2]],
                                       "head": [0.3, -0.3, 0.99]}, yolo_conf=0.25)
    assert source == "head" and uv == (0.3, -0.3)
    assert fuse_detection({"yolo": [], "head": None}, 0.25) is None


def test_last_known_and_age_semantics():
    cfg = FeatureConfig(use_conf=False, use_telemetry=False, use_uv_rate=False)
    ticks = [_tick(i) for i in range(4)]
    cache = [{"yolo": [[0.4, -0.2, 0.9]], "head": None},   # detection
             {"yolo": [], "head": None},                     # miss
             {"yolo": [], "head": None},                     # miss
             {"yolo": [[0.1, 0.1, 0.8]], "head": None}]     # detection again
    mat, cont = build_base_matrix(ticks, cache, cfg)
    assert mat.shape == (4, base_dim(cfg)) == (4, 4)
    np.testing.assert_allclose(mat[0], [0.4, -0.2, 1.0, 0.0], rtol=1e-6)  # fresh
    np.testing.assert_allclose(mat[1], [0.4, -0.2, 0.0, 0.1], atol=1e-6)  # last-known + age
    np.testing.assert_allclose(mat[2], [0.4, -0.2, 0.0, 0.2], atol=1e-6)
    np.testing.assert_allclose(mat[3], [0.1, 0.1, 1.0, 0.0], atol=1e-6)
    assert list(cont) == [True, True, False, True]


def test_age_starts_capped_before_any_detection():
    cfg = FeatureConfig(use_conf=False, use_telemetry=False, use_uv_rate=False,
                        age_cap_s=2.0)
    mat, _ = build_base_matrix([_tick(0)], [{"yolo": [], "head": None}], cfg)
    np.testing.assert_allclose(mat[0], [0.0, 0.0, 0.0, 2.0])


def test_topk_slots_and_source_and_telemetry():
    cfg = FeatureConfig(use_conf=True, topk=2, use_source=True, use_telemetry=True,
                        use_uv_rate=False)
    ticks = [_tick(0), _tick(1, telem=False)]
    cache = [{"yolo": [[0.5, 0.5, 0.9], [-0.5, -0.5, 0.4], [0.0, 0.0, 0.3]], "head": None},
             {"yolo": [], "head": [0.2, 0.2, 0.7]}]
    mat, _ = build_base_matrix(ticks, cache, cfg)
    # tick 0: uv+fresh+age+conf, 2 slots (top-2 of 3 by conf), source=yolo, telem ok
    np.testing.assert_allclose(
        mat[0], [0.5, 0.5, 1.0, 0.0, 0.9,
                 0.5, 0.5, 0.9, 1.0, -0.5, -0.5, 0.4, 1.0,
                 1.0, 0.0,
                 0.5, 1.0, 1.0, 0.0, 1.0], atol=1e-6)
    # tick 1: head detection, empty yolo slots, source=head, telem missing -> zeros
    np.testing.assert_allclose(
        mat[1], [0.2, 0.2, 1.0, 0.0, 0.7,
                 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                 0.0, 1.0,
                 0.0, 0.0, 0.0, 0.0, 0.0], atol=1e-6)


def test_uv_rate_computed_and_clipped():
    cfg = FeatureConfig(use_conf=False, use_uv_rate=True, use_telemetry=False, rate_clip=5.0)
    ticks = [_tick(0), _tick(1), _tick(2)]
    cache = [{"yolo": [[0.0, 0.0, 0.9]], "head": None},
             {"yolo": [[0.2, -0.1, 0.9]], "head": None},   # rate = (2.0, -1.0)/s
             {"yolo": [[0.9, -0.1, 0.9]], "head": None}]   # raw 7.0/s -> clipped to 5.0
    mat, _ = build_base_matrix(ticks, cache, cfg)
    np.testing.assert_allclose(mat[0][4:7], [0.0, 0.0, 0.0], atol=1e-6)  # no rate yet
    np.testing.assert_allclose(mat[1][4:7], [2.0, -1.0, 1.0], atol=1e-5)
    np.testing.assert_allclose(mat[2][4:7], [5.0, 0.0, 1.0], atol=1e-5)


def test_history_stacking_clamps_at_start():
    mat = np.array([[1.0], [2.0], [3.0]], dtype=np.float32)
    np.testing.assert_allclose(stack_history(mat, 2, 3), [1.0, 2.0, 3.0])
    np.testing.assert_allclose(stack_history(mat, 0, 3), [1.0, 1.0, 1.0])  # clamped
    cfg = FeatureConfig(history=4)
    assert feature_dim(cfg) == base_dim(cfg) * 4


def test_normalization_skips_flag_columns():
    cont = np.array([True, False])
    mats = [np.array([[10.0, 1.0], [20.0, 0.0]], dtype=np.float32)]
    mean, std = normalize_stats(mats, cont)
    assert mean[1] == 0.0 and std[1] == 1.0  # flag column untouched
    normed = apply_normalization(mats[0], mean, std)
    np.testing.assert_allclose(normed[:, 1], [1.0, 0.0])  # flags pass through
    np.testing.assert_allclose(normed[:, 0].mean(), 0.0, atol=1e-6)


def test_vector_and_hybrid_models_roundtrip(tmp_path):
    vec = VectorPolicy(input_dim=20, horizon=8, hidden=32)
    x = torch.zeros(3, 20)
    assert vec(x).shape == (3, 8, 2)
    save_policy(vec, tmp_path / "v.pt", meta={"feature_config": {"topk": 0}})
    loaded = load_policy(tmp_path / "v.pt")
    assert loaded.kind == "vector" and loaded.input_dim == 20
    assert loaded.meta["feature_config"] == {"topk": 0}
    with torch.no_grad():
        np.testing.assert_allclose(loaded(x).numpy(), vec(x).detach().numpy(), rtol=1e-6)

    hyb = HybridPolicy(input_dim=20, horizon=4, hidden=32, pretrained=False,
                       input_hw=(16, 24))
    img = torch.zeros(2, 3, 16, 24)
    v = torch.zeros(2, 20)
    assert hyb(img, v).shape == (2, 4, 2)
    save_policy(hyb, tmp_path / "h.pt")
    loaded = load_policy(tmp_path / "h.pt")
    assert loaded.kind == "hybrid" and loaded.input_hw == (16, 24)
    with torch.no_grad():
        np.testing.assert_allclose(loaded(img, v).numpy(), hyb(img, v).detach().numpy(),
                                   rtol=1e-5)


# --- nested-box de-duplication reaching the feature vector (2026-08-23) ---

# One ring seen as three stacked boxes (the user's image #2: conf
# 0.33/0.34/0.46, the smaller two contained in the largest), plus a second,
# genuinely separate ring off to the right.
_STACKED = [[0.0, 0.0, 0.46, 0.40, 0.40],
            [0.05, 0.05, 0.34, 0.16, 0.16],
            [-0.04, -0.02, 0.33, 0.20, 0.20]]
_OTHER_RING = [0.60, 0.0, 0.71, 0.20, 0.20]


def test_topk_slots_collapse_nested_duplicates_but_keep_both_rings():
    cfg = FeatureConfig(topk=3, use_conf=False, use_telemetry=False, use_uv_rate=False)
    row = {"yolo": _STACKED + [_OTHER_RING], "head": None}
    mat, _ = build_base_matrix([_tick(0)], [row], cfg)
    slots = mat[0][4:].reshape(3, 4)          # after u, v, fresh, age
    assert list(slots[:, 3]) == [1.0, 1.0, 0.0]   # exactly two present
    np.testing.assert_allclose(slots[0][:3], _OTHER_RING[:3])       # conf 0.71 first
    np.testing.assert_allclose(slots[1][:3], _STACKED[0][:3])       # cluster's best


def test_dedupe_off_lets_the_duplicates_eat_the_slots():
    """Without de-duplication the same frame fills all three slots with
    one ring and pushes the second ring out entirely - the failure the
    de-dup exists to prevent."""
    cfg = FeatureConfig(topk=3, dedupe_ios=0.0, use_conf=False, use_telemetry=False,
                        use_uv_rate=False)
    row = {"yolo": _STACKED + [_OTHER_RING], "head": None}
    mat, _ = build_base_matrix([_tick(0)], [row], cfg)
    slots = mat[0][4:].reshape(3, 4)
    assert list(slots[:, 3]) == [1.0, 1.0, 1.0]
    assert not any(np.allclose(s[:2], _OTHER_RING[:2]) for s in slots[1:])


def test_v1_cache_rows_without_extents_still_build():
    """3-element boxes (cache v1) can't be de-duplicated; they must pass
    through rather than crash, so an old cache still trains."""
    cfg = FeatureConfig(topk=2, use_conf=False, use_telemetry=False, use_uv_rate=False)
    row = {"yolo": [[0.5, 0.5, 0.9], [0.1, 0.1, 0.3]], "head": None}
    mat, _ = build_base_matrix([_tick(0)], [row], cfg)
    slots = mat[0][4:].reshape(2, 4)
    assert list(slots[:, 3]) == [1.0, 1.0]


def test_fusion_picks_the_deduped_best_not_a_fragment():
    row = {"yolo": _STACKED, "head": None}
    uv, conf, source = fuse_detection(row, 0.25, dedupe_ios=0.70)
    assert source == "yolo" and conf == 0.46
    np.testing.assert_allclose(uv, (0.0, 0.0))


# --- per-class detection blocks, cache v3 (2026-08-23) ---------------------

_V3_ROW = {"yolo": [[0.5, 0.1, 0.9, 0.2, 0.2, "ring_current"],
                    [-0.3, -0.4, 0.7, 0.1, 0.1, "ring_next"]],
           "head_current": [0.48, 0.11, 0.99, 3.1],
           "head_next": [-0.31, -0.39, 0.80, 1.2]}


def test_per_class_gives_each_ring_class_its_own_block():
    """Pooled, a `next` ring competes with the `current` one for the same
    slot - the multi-ring failure reintroduced at the policy input."""
    pooled = FeatureState(FeatureConfig(per_class=False, use_uv_rate=False)).step(
        1.0, None, _V3_ROW)
    split = FeatureState(FeatureConfig(per_class=True, use_uv_rate=False)).step(
        1.0, None, _V3_ROW)
    assert len(split) == len(pooled) + 5              # one extra 5-col block
    np.testing.assert_allclose(split[:2], [0.5, 0.1])     # current ring
    np.testing.assert_allclose(split[5:7], [-0.3, -0.4])  # next ring, its own slot


def test_a_class_with_no_detection_reports_absent_not_the_other_class():
    row = {"yolo": [[0.5, 0.1, 0.9, 0.2, 0.2, "ring_current"]],
           "head_current": None, "head_next": None}
    v = FeatureState(FeatureConfig(per_class=True)).step(1.0, None, row)
    assert v[2] == 1.0                       # current: fresh
    assert v[7] == 0.0                       # next: not fresh
    np.testing.assert_allclose(v[5:7], [0.0, 0.0])   # and no borrowed position


def test_each_class_ages_independently():
    """A `next` sighting must not reset the `current` ring's age - shared
    state would make the policy think it still sees a ring it lost."""
    st = FeatureState(FeatureConfig(per_class=True, use_uv_rate=False))
    st.step(0.0, None, _V3_ROW)
    only_next = {"yolo": [[-0.3, -0.4, 0.7, 0.1, 0.1, "ring_next"]], "head_current": None}
    v = st.step(1.0, None, only_next)
    assert v[3] == pytest.approx(1.0)        # current aged a full second
    assert v[8] == pytest.approx(0.0)        # next is fresh


def test_topk_slots_are_filtered_to_their_own_class():
    row = {"yolo": [[0.5, 0.1, 0.9, 0.2, 0.2, "ring_current"],
                    [0.6, 0.2, 0.8, 0.2, 0.2, "ring_current"],
                    [-0.3, -0.4, 0.7, 0.1, 0.1, "ring_next"]],
           "head_current": None, "head_next": None}
    # coherence off: this row has two `current` boxes, which the coherence
    # pass exists to cull, and this test is about slot *filtering* rather
    # than culling - see the next test for the culled behaviour
    cfg = FeatureConfig(per_class=True, topk=2, use_conf=False, use_uv_rate=False,
                        use_telemetry=False, coherence_select="")
    v = FeatureState(cfg).step(1.0, None, row)
    block = base_dim(cfg) // 2
    cur_slots = v[4:4 + 8].reshape(2, 4)
    nxt_slots = v[block + 4:block + 4 + 8].reshape(2, 4)
    assert list(cur_slots[:, 3]) == [1.0, 1.0]        # two current boxes
    assert list(nxt_slots[:, 3]) == [1.0, 0.0]        # one next box


def test_coherence_reaches_the_policy_input_by_default():
    """The same row, with the default config: the policy must never be handed
    two `current` rings, because that is the state it cannot represent - one
    of them has to occupy the current slot and the other is simply wrong."""
    row = {"yolo": [[0.5, 0.1, 0.9, 0.2, 0.2, "ring_current"],
                    [0.6, 0.2, 0.8, 0.2, 0.2, "ring_current"],
                    [-0.3, -0.4, 0.7, 0.1, 0.1, "ring_next"]],
           "head_current": None, "head_next": None}
    cfg = FeatureConfig(per_class=True, topk=2, use_conf=False, use_uv_rate=False,
                        use_telemetry=False)
    assert cfg.coherence_select == "area"
    v = FeatureState(cfg).step(1.0, None, row)
    block = base_dim(cfg) // 2
    cur_slots = v[4:4 + 8].reshape(2, 4)
    nxt_slots = v[block + 4:block + 4 + 8].reshape(2, 4)
    assert list(cur_slots[:, 3]) == [1.0, 0.0]        # one current survives
    assert list(nxt_slots[:, 3]) == [1.0, 1.0]        # the loser joins `next`


def test_a_v2_cache_row_is_untouched_by_coherence():
    """Class-less boxes carry no class to be incoherent about, so the pass
    must not disturb a v2 cache - it would otherwise silently change what
    every mvp-stage policy was trained on."""
    row = {"yolo": [[0.5, 0.1, 0.9, 0.2, 0.2], [0.6, 0.2, 0.8, 0.2, 0.2]]}
    assert candidate_boxes(row, 0.25, coherence_select="area") == \
        candidate_boxes(row, 0.25, coherence_select="")


def test_a_v2_cache_row_still_works_and_counts_as_current():
    """Class-less boxes are what the single-class detector was trained to
    find, so they are `current` by definition - a v2 cache must not silently
    become an all-`next` dataset."""
    row = {"yolo": [[0.5, 0.1, 0.9, 0.2, 0.2]], "head": [0.48, 0.11, 0.99]}
    cfg = FeatureConfig(per_class=True)
    v = FeatureState(cfg).step(1.0, None, row)
    # by column lookup, not a hardcoded index: this asserted v[7] until the
    # `use_uv_rate` default flipped and moved the `next` block from column 5
    # to column 8, at which point v[7] became `rate_present` in the *current*
    # block - which is also 0.0 on the first step, so the test kept passing
    # while no longer testing anything
    (_, cur_col), (_, next_col) = stream_columns(cfg)
    assert v[cur_col + 2] == 1.0        # current stream is fresh
    assert v[next_col + 2] == 0.0       # next stream never fired
    np.testing.assert_allclose(v[cur_col:cur_col + 2], [0.5, 0.1])


def test_continuous_mask_matches_the_per_class_layout():
    for per_class in (False, True):
        for topk in (0, 2):
            cfg = FeatureConfig(per_class=per_class, topk=topk)
            mat, mask = build_base_matrix([_tick(0)], [_V3_ROW], cfg)
            assert mat.shape[1] == base_dim(cfg) == len(mask)


def test_stream_columns_locates_each_class_block():
    """The viewer reads `u, v, fresh` straight out of these columns to draw
    what the policy steered from - an off-by-one here would draw confident
    dots in the wrong place."""
    from mountnav.policy.features import stream_columns

    cfg = FeatureConfig(per_class=True, topk=0, use_conf=True, use_uv_rate=False)
    cols = stream_columns(cfg)
    assert cols == [("current", 0), ("next", 5)]

    row = np.zeros(base_dim(cfg), dtype=np.float32)
    row[0], row[1] = 0.3, -0.4          # current u, v
    row[5], row[6] = -0.1, 0.2          # next u, v
    assert (row[cols[0][1]], row[cols[0][1] + 1]) == pytest.approx((0.3, -0.4))
    assert (row[cols[1][1]], row[cols[1][1] + 1]) == pytest.approx((-0.1, 0.2))


def test_stream_columns_pooled_has_one_classless_stream():
    from mountnav.policy.features import stream_columns

    assert stream_columns(FeatureConfig(per_class=False)) == [(None, 0)]


def test_stream_columns_accounts_for_topk_slots():
    from mountnav.policy.features import stream_columns

    cfg = FeatureConfig(per_class=True, topk=2, use_uv_rate=False)
    (_, cur), (_, nxt) = stream_columns(cfg)
    # block = u,v,fresh,age + conf + 4 per topk slot = 4 + 1 + 8 = 13
    assert cur == 0 and nxt == 13
    # the two blocks together account for everything except telemetry
    telemetry = 5 if cfg.use_telemetry else 0
    assert 2 * nxt == base_dim(cfg) - telemetry


def test_hybrid_vec_embed_and_freeze_round_trip(tmp_path):
    """Both knobs are architecture, not provenance: `vec_embed` sets a layer
    width, so a checkpoint that lost it would rebuild the wrong network and
    fail to load. `freeze_backbone` decides whether BatchNorm keeps moving,
    which is the difference between a frozen backbone and one that only
    looks frozen."""
    hyb = HybridPolicy(input_dim=12, horizon=4, hidden=32, pretrained=False,
                       input_hw=(16, 24), vec_embed=128, freeze_backbone=True)
    assert hyb.head[0].in_features == 512 + 128
    assert all(not p.requires_grad for p in hyb.backbone.parameters())

    hyb.train()
    assert not hyb.backbone.training, "a frozen backbone must not leave eval mode"
    assert hyb.vec_encoder.training, "the rest of the network still trains"

    save_policy(hyb, tmp_path / "h.pt")
    loaded = load_policy(tmp_path / "h.pt")
    assert loaded.vec_embed == 128 and loaded.freeze_backbone is True
    assert loaded.head[0].in_features == 512 + 128

    img, v = torch.zeros(2, 3, 16, 24), torch.zeros(2, 12)
    with torch.no_grad():
        np.testing.assert_allclose(loaded(img, v).numpy(), hyb(img, v).detach().numpy(),
                                   rtol=1e-5)


def test_hybrid_defaults_match_pre_2026_08_24_checkpoints():
    """Checkpoints saved before the knobs existed carry neither key, and were
    all trained at the old constant with a fine-tuned backbone."""
    hyb = HybridPolicy(input_dim=12, horizon=4, hidden=32, pretrained=False,
                       input_hw=(16, 24))
    assert hyb.vec_embed == HybridPolicy.VEC_EMBED == 64
    assert hyb.freeze_backbone is False
    assert all(p.requires_grad for p in hyb.backbone.parameters())


def test_hybrid_image_bottleneck_round_trips_and_narrows_the_head(tmp_path):
    """The bottleneck changes the head's input width, so a checkpoint that
    dropped it would rebuild a 512-wide head and fail to load."""
    hyb = HybridPolicy(input_dim=12, horizon=4, hidden=32, pretrained=False,
                       input_hw=(16, 24), vec_embed=32, img_embed=48)
    assert hyb.head[0].in_features == 48 + 32
    save_policy(hyb, tmp_path / "h.pt")
    loaded = load_policy(tmp_path / "h.pt")
    assert loaded.img_embed == 48 and loaded.vec_embed == 32
    img, v = torch.zeros(2, 3, 16, 24), torch.zeros(2, 12)
    with torch.no_grad():
        np.testing.assert_allclose(loaded(img, v).numpy(), hyb(img, v).detach().numpy(),
                                   rtol=1e-5)


def test_hybrid_without_bottleneck_is_unchanged():
    """Default stays the raw 512-d concat, so every checkpoint trained before
    the bottleneck existed rebuilds identically."""
    hyb = HybridPolicy(input_dim=12, horizon=4, hidden=32, pretrained=False,
                       input_hw=(16, 24))
    assert hyb.img_embed == 0
    assert isinstance(hyb.img_encoder, torch.nn.Identity)
    assert hyb.head[0].in_features == 512 + HybridPolicy.VEC_EMBED


def test_detection_gating_zeroes_the_image_branch_when_a_ring_is_seen():
    """The gate reads the current stream's `fresh` flag straight out of the
    feature vector. That column is unnormalized by construction (norm_mean 0,
    norm_std 1), which is what makes it usable as a 0/1 multiplier."""
    hyb = HybridPolicy(input_dim=12, horizon=4, hidden=16, pretrained=False,
                       input_hw=(16, 24), vec_embed=8, img_embed=8, gate_col=2)
    img = torch.randn(2, 3, 16, 24)
    seen, unseen = torch.zeros(2, 12), torch.zeros(2, 12)
    seen[:, 2] = 1.0            # a current detection this tick
    with torch.no_grad():
        out_seen, out_unseen = hyb(img, seen), hyb(img, unseen)
    # gated off: the image cannot change the output when a ring is visible
    other = img.roll(1, dims=0)
    with torch.no_grad():
        assert torch.allclose(hyb(other, seen), out_seen, atol=1e-6)
        # ungated: a different image DOES change the output
        assert not torch.allclose(hyb(other, unseen), out_unseen, atol=1e-6)


def test_gate_col_round_trips_and_defaults_off():
    hyb = HybridPolicy(input_dim=12, horizon=4, hidden=16, pretrained=False,
                       input_hw=(16, 24), gate_col=2)
    assert hyb.gate_col == 2
    assert HybridPolicy(input_dim=12, horizon=4, hidden=16, pretrained=False,
                        input_hw=(16, 24)).gate_col == -1


def test_vector_meta_carries_normalization(tmp_path):
    """Normalization stats belong to the feature config, not to one model
    kind. 2026-08-24: they briefly lived in a `model == "hybrid"` branch, so
    every vector policy trained in that window loaded with KeyError
    'norm_mean' - and only failed at flight time, never in training.

    Skipping is decided BEFORE the subprocess runs (2026-08-27) and may only
    ever be decided on missing fixture data. It used to skip on any non-zero
    exit, so `train_policy.py` failing for any reason at all - including the
    one this test is here to catch - read as "no cache" and went green. Do not
    move a skip past the subprocess call to make a failure go away.

    2026-09-05: the holdout episode joined the precondition. `run22` was one
    of 138 episodes retired that day, and `--holdout` validates against
    `data/episodes/`, so the run failed at argument parsing - a missing
    fixture reported as a real failure. Checking it up front keeps the
    "never skip on a subprocess failure" rule intact while making the
    precondition tell the truth about what this test needs.
    """
    import subprocess, sys, pytest, torch
    from pathlib import Path

    cache = Path("data/policy_cache/hybrid")
    if not cache.is_dir() or not any(cache.iterdir()):
        pytest.skip(f"needs {cache}")
    holdout = Path("data/episodes/run22")
    if not holdout.is_dir():
        pytest.skip(f"needs {holdout} (retired 2026-09-05)")
    out = tmp_path / "v.pt"
    r = subprocess.run([sys.executable, "scripts/train_policy.py",
                        "--model", "vector", "--per-class", "--sections", "clean",
                        "--holdout", "run22", "--cache-dir", str(cache),
                        "--epochs", "1", "--out", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"train_policy.py failed:\n{r.stderr[-4000:]}"
    meta = torch.load(out, map_location="cpu", weights_only=False)["meta"]
    assert "norm_mean" in meta and "norm_std" in meta
    assert len(meta["norm_mean"]) == len(meta["norm_std"]) > 0


def test_facing_rate_holds_between_telemetry_updates(tmp_path):
    """`facing` updates at ~20Hz while capture runs at 40-53Hz, so >54% of
    ticks carry a STALE value. Differencing every tick would emit rate=0 there
    - asserting "did not turn" when the truth is "no fresh reading". The rate
    is recomputed on change and zero-order-held between (2026-08-25)."""
    from mountnav.policy.features import FeatureConfig, FeatureState
    from mountnav.schemas import Telemetry

    def telem(facing):
        return Telemetry(x=0.0, y=0.0, facing=facing, glide_speed=50.0,
                         ground_speed=0.0, charges=0.0, is_gliding=True,
                         can_glide=True, is_flying=False, is_falling=False,
                         in_race=True, race_starting=False, race_time=0.0,
                         ring_index=0, game_time=0.0)

    cfg = FeatureConfig(per_class=True, use_facing_rate=True)
    st = FeatureState(cfg)
    row = {"yolo": [], "head_current": None, "head_next": None}

    assert st.step(0.00, telem(350.0), row)[-1] == 0.0   # nothing to difference
    assert st.step(0.02, telem(350.0), row)[-1] == 0.0   # stale, still nothing

    # 350 -> 10 is +20 ACROSS the wrap, not -340, over the real 0.04s interval
    v = st.step(0.04, telem(10.0), row)
    assert v[-1] == 1.0
    assert v[-2] == pytest.approx(20.0 / 0.04 / 180.0, rel=1e-3)
    assert v[-2] > 0, "a wrap read the wrong way would be strongly negative"

    held = st.step(0.06, telem(10.0), row)               # stale sample
    assert held[-2] == pytest.approx(v[-2]), "rate must HOLD, not drop to zero"

    settled = st.step(0.40, telem(10.0), row)            # no change for >0.25s
    assert settled[-2] == 0.0 and settled[-1] == 1.0, "settled = really not turning"

    back = st.step(0.42, telem(350.0), row)              # back across the wrap
    assert back[-2] < 0


def test_facing_rate_off_by_default():
    from mountnav.policy.features import FeatureConfig, base_dim
    assert FeatureConfig().use_facing_rate is False
    assert base_dim(FeatureConfig(per_class=True)) == base_dim(
        FeatureConfig(per_class=True, use_facing_rate=False))


def _scale_cfg(**kw):
    return FeatureConfig(use_conf=False, use_uv_rate=False, use_telemetry=False,
                         use_scale=True, **kw)


def test_tau_is_invariant_to_a_constant_visibility_bias():
    """The whole reason this block may exist while raw size may not.

    A ring clipped to a constant fraction of its true extent reports a
    smaller `scale` — the objection that excluded size from this module. But
    tau divides size by its own rate, so a steady bias cancels exactly and
    the time-to-contact is unchanged."""
    cfg = _scale_cfg()
    # box = [u, v, conf, w, h]; the ring grows 10% per tick (0.1s apart)
    def run(vis: float):
        cache = [{"yolo": [[0.0, 0.0, 0.9, vis * 0.10 * 1.1 ** i,
                            vis * 0.10 * 1.1 ** i]], "head": None}
                 for i in range(4)]
        mat, _ = build_base_matrix([_tick(i) for i in range(4)], cache, cfg)
        return mat

    full, clipped = run(1.0), run(0.6)
    names = column_names(cfg)
    j_scale, j_tau = names.index("det.scale"), names.index("det.tau")
    # the raw sizes genuinely differ — that is the objection, reproduced
    assert clipped[-1][j_scale] < full[-1][j_scale] * 0.7
    # ...and tau does not care
    np.testing.assert_allclose(clipped[-1][j_tau], full[-1][j_tau], rtol=1e-5)
    # sanity: approaching means positive tau, and 10% per 0.1s is ~1.05s out
    assert 0.5 < full[-1][j_tau] < 2.0


def test_implausible_scale_jump_is_rejected_not_clipped():
    """A ring SWITCH is not a closing rate. `uv_rate` clips such jumps, which
    turns nonsense into a confident maximal reading; this block must instead
    drop the present flag and hold the last believable value."""
    cfg = _scale_cfg(scale_implausible=8.0, scale_rate_clip=3.0)
    names = column_names(cfg)
    j_rate, j_tau = names.index("det.scale_rate"), names.index("det.tau")
    j_present = names.index("det.scale_p")
    cache = [
        {"yolo": [[0.0, 0.0, 0.9, 0.10, 0.10]], "head": None},
        {"yolo": [[0.0, 0.0, 0.9, 0.11, 0.11]], "head": None},   # +10%/0.1s, plausible
        {"yolo": [[0.0, 0.0, 0.9, 0.90, 0.90]], "head": None},   # 8x in one tick
    ]
    mat, _ = build_base_matrix([_tick(i) for i in range(3)], cache, cfg)
    assert mat[1][j_present] == 1.0
    held_rate, held_tau = mat[1][j_rate], mat[1][j_tau]
    # the switch tick: flagged absent, and the values are the PREVIOUS ones
    assert mat[2][j_present] == 0.0
    np.testing.assert_allclose(mat[2][j_rate], held_rate, rtol=1e-6)
    np.testing.assert_allclose(mat[2][j_tau], held_tau, rtol=1e-6)
    # and specifically NOT pinned to the clip, which is what clipping would do
    assert abs(mat[2][j_rate]) < cfg.scale_rate_clip


def test_scale_block_widths_and_mask_line_up():
    cfg = _scale_cfg(per_class=True)
    assert len(column_names(cfg)) == base_dim(cfg)
    mask = _continuous_mask(cfg)
    assert len(mask) == base_dim(cfg)
    names = column_names(cfg)
    # scale / rate / tau are continuous; the present flag is not
    for c in ("cur.scale", "cur.scale_rate", "cur.tau"):
        assert mask[names.index(c)]
    assert not mask[names.index("cur.scale_p")]


def test_scale_falls_back_to_the_head_slot_when_yolo_has_nothing():
    """Fusion precedence must hold for size too: the head already reports a
    scale, so a head-only frame is not a size-less frame."""
    cfg = _scale_cfg()
    names = column_names(cfg)
    cache = [{"yolo": [], "head": [0.0, 0.0, 0.5, 0.20]},
             {"yolo": [], "head": [0.0, 0.0, 0.5, 0.22]}]
    mat, _ = build_base_matrix([_tick(i) for i in range(2)], cache, cfg)
    assert mat[1][names.index("det.scale")] == pytest.approx(0.22)
    assert mat[1][names.index("det.scale_p")] == 1.0


def _con_cfg(**kw):
    return FeatureConfig(use_conf=True, use_uv_rate=False, use_telemetry=False,
                         per_class=True, use_consensus=True, agree_uv=0.08, **kw)


def test_consensus_agreement_beats_either_detector_alone():
    """Both detectors on the same ring is the strongest evidence available,
    and it must outrank either firing alone — the raw confidences cannot say
    that, since the head is capped at 0.599 and YOLO's median is 0.895."""
    from mountnav.policy.features import CONSENSUS_CONF, fuse_consensus

    cfg = _con_cfg()
    box = [0.10, 0.20, 0.9, 0.1, 0.1, "ring_current"]
    row = {"yolo": [box], "head_current": [0.11, 0.21, 0.6, 1.0], "head_next": None}
    uv, conf, src, agree = fuse_consensus(row, [box], CURRENT, cfg)
    assert src == "agree" and agree == 1.0
    assert conf == CONSENSUS_CONF["agree"] > CONSENSUS_CONF["yolo"] > CONSENSUS_CONF["head"]
    assert uv == (0.10, 0.20)          # YOLO's centre: it carries extents

    # head alone is a first-class source, not a last resort
    uv2, conf2, src2, agree2 = fuse_consensus(
        {"yolo": [], "head_current": [0.4, 0.5, 0.6, 1.0], "head_next": None},
        [], CURRENT, cfg)
    assert src2 == "head" and agree2 == 0.0 and uv2 == (0.4, 0.5)


def test_consensus_corrects_a_mislabelled_yolo_box_from_the_other_head():
    """The case a fallback can never handle: YOLO is present and confident,
    and simply names the wrong ring. If its box sits on `head_next` rather
    than `head_current`, the `current` stream must use its own head."""
    from mountnav.policy.features import fuse_consensus

    cfg = _con_cfg()
    box = [0.50, 0.50, 0.95, 0.1, 0.1, "ring_current"]   # labelled current...
    row = {"yolo": [box],
           "head_current": [-0.40, -0.30, 0.6, 1.0],     # ...but current is far away
           "head_next": [0.52, 0.49, 0.6, 1.0]}          # ...and next is right there
    uv, conf, src, agree = fuse_consensus(row, [box], CURRENT, cfg)
    assert src == "head_corrected"
    assert uv == (-0.40, -0.30)        # NOT the box
    assert agree == 0.0

    # with no cross-class evidence the box is kept, but flagged as a conflict
    row2 = {"yolo": [box], "head_current": [-0.40, -0.30, 0.6, 1.0], "head_next": None}
    uv2, _c2, src2, agree2 = fuse_consensus(row2, [box], CURRENT, cfg)
    assert src2 == "conflict" and uv2 == (0.50, 0.50) and agree2 == 0.0


def test_consensus_adds_one_flag_column_per_stream():
    from mountnav.policy.features import _continuous_mask, base_dim, column_names

    cfg = _con_cfg()
    names = column_names(cfg)
    assert len(names) == base_dim(cfg) == len(_continuous_mask(cfg))
    assert "cur.agree" in names and "nxt.agree" in names
    assert not _continuous_mask(cfg)[names.index("cur.agree")]   # a flag, not z-scored
    # off by default: existing checkpoints keep their dimensions
    assert "cur.agree" not in column_names(FeatureConfig(per_class=True))
