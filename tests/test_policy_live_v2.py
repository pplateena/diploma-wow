"""Live path for a perception_v2 policy (2026-08-26).

Three things are being pinned here, all of which the live loop cannot be
asked about directly (there is no offline flight):

1. **Dispatch comes from the checkpoint**, so a v1 baseline keeps its own
   path and a v2 checkpoint takes the new one with nothing to remember.
2. **v1 checkpoints still load.** `policy_r40_facing` / `policy_fac_gateany`
   are the flying baselines and a persistent-buffer change already broke
   exactly these once (`policy/model.py`'s `vec_keep` note).
3. **Train/live feature parity.** The live runtime must produce, row for
   row, what `training_v2` produces from a `detections.jsonl` — the split
   that this project keeps getting bitten by, so it is asserted against the
   real writer rather than against a hand-built dict.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pytest

from mountnav.actuation.logging import LoggingActuator
from mountnav.perception_v2.record import write_detections
from mountnav.perception_v2.types import ClassDetection, Detection
from mountnav.policy import features_v2
from mountnav.policy.features_v2 import (
    FeatureSpec, build_matrix, read_detection_rows, stack_history,
)
from mountnav.policy.live_v2 import (
    FeatureRuntimeV2, detection_row, load_detection_set, perception_generation,
    plan_v2, resolve_gate_cols,
)
from mountnav.schemas import Frame, Telemetry

POLICIES = Path("data/models/hybrid/policies")
# The v2 model of record. Was `v2_pass_slide_mid` until 2026-08-26 23:10, when
# the whole pre-fold `v2_*` round was retired to `retired_v2_prefold/` — a
# skipif pointed at a retired file stops running without ever going red, which
# is exactly how the `vec_keep` bug this file guards would come back.
V2_CHECKPOINT = POLICIES / "g3_pass_split.pt"
# `policy_fac_gateany_a01` is the ONLY v1 checkpoint left in `policies/` — the
# rest of the generation was retired to `retired_v1_generation/` on 2026-08-26.
# The guard follows the survivor rather than skipping: it exists because the
# `vec_keep` persistent-buffer bug broke v1 loading on 2026-08-25, and a
# skipif that quietly stops running is how that class of bug returns.
V1_CHECKPOINTS = (POLICIES / "policy_fac_gateany_a01.pt",)
DETECTIONS_ROOT = Path("data/detections")


def _telem(facing: float, speed: float = 40.0) -> Telemetry:
    return Telemetry(x=0.0, y=0.0, facing=facing, glide_speed=speed,
                     ground_speed=0.0, charges=3.0, is_gliding=True,
                     can_glide=True, is_flying=True, is_falling=False,
                     in_race=True, race_starting=False, race_time=1.0,
                     ring_index=0, game_time=1.0)


def _detection(seq: int, t: float, *, cur=(0.1, -0.2), nxt=None) -> Detection:
    """One stage-4 detection; `None` for a class means it was not found."""
    def block(cls, uv):
        if uv is None:
            return ClassDetection(cls=cls, uv=None, extent=None,
                                  confidence=0.0, present=False)
        return ClassDetection(cls=cls, uv=uv, extent=(0.3, 0.25),
                              confidence=0.42, present=True)
    return Detection(seq=seq, t_capture=t,
                     classes=(block("current", cur), block("next", nxt)))


# --- dispatch ---------------------------------------------------------------

def test_dispatch_is_decided_by_the_checkpoints_own_meta():
    assert perception_generation({"perception": "v2", "feature_spec": {}}) == "v2"
    # a hand-assembled checkpoint carrying the vector but not the label
    assert perception_generation({"feature_spec": {"columns": []}}) == "v2"
    assert perception_generation({"feature_config": {}}) == "v1"


def test_a_checkpoint_with_neither_is_an_error_not_a_guess():
    with pytest.raises(ValueError, match="neither 'feature_spec'"):
        perception_generation({"model": "hybrid"})


# --- gate columns re-resolved BY NAME ---------------------------------------

SPEC = FeatureSpec(columns=("cur.uv.0", "cur.uv.1", "cur.present",
                            "nxt.uv.0", "nxt.uv.1", "nxt.present",
                            "@facing_rate"))


def test_gate_columns_are_reresolved_from_names():
    meta = {"gate": "any", "gate_tau": 0.30,
            "gate_col_names": ["cur.present", "nxt.present"]}
    assert resolve_gate_cols(SPEC, meta, (2, 5)) == (2, 5)


def test_stale_gate_indices_are_an_error_not_a_warning():
    """The failure `training_v2.gate_columns` documents, one step on: the
    saved indices point into a DIFFERENT column list, so the gate would
    multiply the image branch by a ring's v-coordinate with no symptom."""
    meta = {"gate": "any", "gate_tau": 0.30,
            "gate_col_names": ["cur.present", "nxt.present"]}
    with pytest.raises(ValueError, match="gate columns disagree"):
        resolve_gate_cols(SPEC, meta, (1, 4))


def test_a_gate_column_missing_from_the_spec_is_an_error():
    spec = FeatureSpec(columns=("cur.uv.0", "cur.uv.1", "cur.present"))
    with pytest.raises(ValueError, match="not in the spec"):
        resolve_gate_cols(spec, {"gate": "any", "gate_tau": 0.3}, (2,))


def test_gate_names_and_indices_must_agree_with_each_other():
    meta = {"gate_col_names": ["cur.present", "nxt.present"]}   # no gate name
    assert resolve_gate_cols(SPEC, meta, (2, 5)) == (2, 5)
    with pytest.raises(ValueError, match="gate columns disagree"):
        resolve_gate_cols(SPEC, meta, (2, 6))


def test_gating_with_no_recorded_names_at_all_is_an_error():
    with pytest.raises(ValueError, match="records neither"):
        resolve_gate_cols(SPEC, {}, (2, 5))
    assert resolve_gate_cols(SPEC, {}, ()) == ()          # ungated is fine


def test_a_zscored_gate_column_is_rejected_by_the_saved_statistics():
    """Third, independent guard: `gate_columns` checks the spec says flag,
    this checks the checkpoint's own norm stats agree. The gate reads the
    column raw out of the normalized tensor, so a nonzero mean there means
    it multiplies pixels by whatever the training mix produced."""
    meta = {
        "feature_spec": SPEC.to_dict(),
        "norm_mean": [0.0] * 7, "norm_std": [1.0] * 7,
        "gate": "any", "gate_tau": 0.30,
        "gate_col_names": ["cur.present", "nxt.present"],
        "detections": "unused", "stage": "hybrid",
    }
    meta["norm_mean"] = [0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0]   # cur.present z-scored
    with pytest.raises(ValueError, match="carries normalization"):
        plan_v2(meta, stored_gate_cols=(2, 5))


# --- Detection -> the row the trainer reads ---------------------------------

def test_detection_row_is_the_same_shape_the_trainer_reads(tmp_path):
    """The bridge, pinned against the real writer rather than a literal: a
    live row and a `detections.jsonl` row must be interchangeable inputs to
    `FeatureBuilder`, or train and live have silently diverged again."""
    dets = [_detection(10, 0.0, cur=(0.1, -0.2), nxt=(0.4, 0.5)),
            _detection(11, 0.02, cur=None, nxt=(0.4, 0.5))]
    write_detections(tmp_path, dets)
    on_disk = read_detection_rows(tmp_path / "detections.jsonl")

    for det in dets:
        live = detection_row(det)
        stored = on_disk[det.seq]
        assert set(live) == set(stored)
        assert live["seq"] == stored["seq"]
        for a, b in zip(live["classes"], stored["classes"]):
            assert a["cls"] == b["cls"] and a["present"] == b["present"]
            # tuple live, list from JSON - `read_path` indexes both the same
            assert list(a["uv"] or []) == list(b["uv"] or [])
            assert list(a["extent"] or []) == list(b["extent"] or [])


# --- train/live parity ------------------------------------------------------

PARITY_SPEC = FeatureSpec(columns=features_v2.WITH_PASSAGE
                          + ("@cur.recency:0.30", "@nxt.recency:0.30"))


def _sequence(n: int = 12):
    """Detections with real gaps and a turning character, so the stateful
    columns (`@cur.log_age`, `@cur.last_size`, `@*.recency`, `@facing_rate`,
    `@facing_delta`) all actually move."""
    dets, telems, ts = [], [], []
    for i in range(n):
        t = 0.021 * i
        cur = (0.05 * i - 0.2, 0.1) if i % 4 != 3 else None    # drops out 1 in 4
        nxt = (0.6, -0.1) if i > 5 else None
        dets.append(_detection(100 + i, t, cur=cur, nxt=nxt))
        # facing repeats on some ticks: telemetry runs ~20Hz against ~47Hz
        # capture, which is the case `@facing_fresh` exists for
        telems.append(_telem(facing=(10.0 * (i // 2)) % 360.0))
        ts.append(t)
    return ts, dets, telems


def test_live_runtime_reproduces_the_training_matrix_row_for_row(tmp_path):
    ts, dets, telems = _sequence()
    write_detections(tmp_path, dets)
    rows = read_detection_rows(tmp_path / "detections.jsonl")
    offline = build_matrix(ts, [rows[d.seq] for d in dets], telems, PARITY_SPEC)

    it = iter(dets)
    runtime = FeatureRuntimeV2(PARITY_SPEC, np.zeros(PARITY_SPEC.base_dim, np.float32),
                               np.ones(PARITY_SPEC.base_dim, np.float32),
                               lambda _frame: detection_row(next(it)))
    live = np.stack([runtime.step(Frame(seq=d.seq, t_capture=t,
                                        image=np.zeros((40, 20, 3), np.uint8),
                                        telem=m))
                     for t, d, m in zip(ts, dets, telems)])
    np.testing.assert_allclose(live, offline, rtol=1e-6)


def test_history_stacking_matches_the_offline_clamp(tmp_path):
    """`stack_history` repeats row 0 before the episode starts; the live
    runtime has no rows to look back at on tick 0 and must do the same, or
    the first ticks of every flight are a shape the policy never saw."""
    spec = FeatureSpec(columns=features_v2.MINIMAL, history=3)
    ts, dets, telems = _sequence(6)
    write_detections(tmp_path, dets)
    rows = read_detection_rows(tmp_path / "detections.jsonl")
    offline = build_matrix(ts, [rows[d.seq] for d in dets], telems, spec)

    it = iter(dets)
    runtime = FeatureRuntimeV2(spec, np.zeros(spec.base_dim, np.float32),
                               np.ones(spec.base_dim, np.float32),
                               lambda _frame: detection_row(next(it)))
    live = [runtime.step(Frame(seq=d.seq, t_capture=t,
                               image=np.zeros((40, 20, 3), np.uint8), telem=m))
            for t, d, m in zip(ts, dets, telems)]
    for i in range(len(ts)):
        np.testing.assert_allclose(live[i], stack_history(offline, i, 3), rtol=1e-6)


def test_normalization_is_applied_before_stacking():
    spec = FeatureSpec(columns=("telem.glide_speed", "cur.present"), history=2)
    mean = np.array([40.0, 0.0], np.float32)
    std = np.array([10.0, 1.0], np.float32)
    det = _detection(1, 0.0)
    runtime = FeatureRuntimeV2(spec, mean, std, lambda _f: detection_row(det))
    v = runtime.step(Frame(seq=1, t_capture=0.0,
                           image=np.zeros((40, 20, 3), np.uint8),
                           telem=_telem(0.0, speed=50.0)))
    np.testing.assert_allclose(v, [1.0, 1.0, 1.0, 1.0], rtol=1e-6)


def test_reset_clears_the_stateful_columns():
    """Derived columns hold real per-episode state. Carrying `@cur.age` from
    one flight into the next reports a gap that never happened."""
    spec = FeatureSpec(columns=("cur.present", "@cur.log_age", "@cur.seen"))
    dets = [_detection(1, 0.0, cur=(0.0, 0.0)), _detection(2, 5.0, cur=None)]
    it = iter(dets)
    runtime = FeatureRuntimeV2(spec, np.zeros(3, np.float32), np.ones(3, np.float32),
                               lambda _f: detection_row(next(it)))
    frames = [Frame(seq=d.seq, t_capture=d.t_capture,
                    image=np.zeros((40, 20, 3), np.uint8), telem=_telem(0.0))
              for d in dets]
    runtime.step(frames[0])
    aged = runtime.step(frames[1])
    assert aged[1] > 0.0 and aged[2] == 1.0        # 5s since seen, and seen once

    runtime.reset()
    it = iter([dets[1]])
    fresh = runtime.step(frames[1])
    assert fresh[1] == 0.0 and fresh[2] == 0.0     # never seen this episode


# --- the detection set is the checkpoint's, not a default -------------------

def test_a_missing_variant_meta_is_an_error_not_default_params(tmp_path):
    """`SelectParams()`'s own defaults are NOT what `emit.py` ran
    (label_bonus 0.0 vs 0.05, no admission floors), so falling back to them
    would fly the policy against a different sensor under the same name."""
    (tmp_path / "hybrid" / "some_variant").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="cannot be reconstructed"):
        load_detection_set("some_variant", "hybrid", tmp_path)


def test_select_params_are_read_back_verbatim(tmp_path):
    import json
    d = tmp_path / "hybrid" / "v"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({
        "select_params": {"yolo_min_conf": 0.0, "patch_min_score": 0.98,
                          "mass": "density", "label_bonus": 0.05,
                          "peak_frac": 0.5,
                          "min_mass": [["current", 0.2], ["next", 0.4]]},
        "lineage": {"observe_config": {"yolo_conf": 0.1, "yolo_iou": 1.0,
                                       "yolo_max_det": 1000}},
    }))
    got = load_detection_set("v", "hybrid", tmp_path)
    assert got.params.label_bonus == 0.05
    assert dict(got.params.min_mass) == {"current": 0.2, "next": 0.4}
    assert got.config.yolo_iou == 1.0          # NMS off, as observed


def test_an_unnamed_stage_resolves_to_the_active_one_not_a_frozen_default(
        tmp_path, monkeypatch):
    """The 2026-08-27 flight blocker. `stage` defaulted to a hardcoded
    `"mvp"` while `data/stages.json` had declared `hybrid` active for
    generations, so a checkpoint that recorded no stage of its own sent the
    lookup into `data/detections/mvp/<variant>/`. The variant is in the
    hybrid tree; the mvp one does not exist, and the (correct) refusal to
    fall back to `SelectParams`' own defaults then blocked the flight."""
    import json

    from mountnav import stages
    monkeypatch.setattr(stages, "STAGES_FILE", tmp_path / "stages.json")
    (tmp_path / "stages.json").write_text(json.dumps({
        "active": "hybrid",
        "stages": [{"name": "mvp", "status": "archived"},
                   {"name": "hybrid", "status": "active"}]}))

    root = tmp_path / "detections"
    (root / "mvp" / "v").mkdir(parents=True)   # present but empty: no meta
    d = root / "hybrid" / "v"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({
        "select_params": {"yolo_min_conf": 0.0, "patch_min_score": 0.98,
                          "mass": "density", "label_bonus": 0.05,
                          "peak_frac": 0.5,
                          "min_mass": [["current", 0.2], ["next", 0.4]]},
        "lineage": {"observe_config": {"yolo_conf": 0.1, "yolo_iou": 1.0,
                                       "yolo_max_det": 1000}}}))

    got = load_detection_set("v", root=root)   # no stage named
    assert got.directory == d
    assert got.params.label_bonus == 0.05
    assert dict(got.params.min_mass) == {"current": 0.2, "next": 0.4}

    # and the guard it was tripping is untouched: a genuinely missing
    # meta.json is still an error, never SelectParams' own defaults.
    with pytest.raises(FileNotFoundError, match="cannot be reconstructed"):
        load_detection_set("v", "mvp", root)


# --- the loop takes the v2 runtime ------------------------------------------

class _FakeGrabber:
    def __init__(self, n, stop_event, pace_s: float = 0.0):
        self._frames = [(np.zeros((40, 20, 3), np.uint8), 0.021 * (i + 1))
                        for i in range(n)]
        self._i, self._stop, self._pace = 0, stop_event, pace_s

    def grab(self):
        if self._pace:
            time.sleep(self._pace)      # give the inference thread room to run
        image, t = self._frames[self._i]
        self._i += 1
        if self._i >= len(self._frames):
            self._stop.set()
        return image, t


class _FakeMonitor:
    armed = True
    mouse_right = True
    mouse_left = False
    keys_held = ()

    def drain_presses(self):
        return {}

    def sample_motion(self):
        return (0.0, 0.0)


class _FakeHybrid:
    """Duck-typed HybridPolicy that asserts the vector width it is handed."""
    kind = "vector"
    horizon = 2

    def __init__(self, dim):
        self.dim = dim
        self.seen = []

    def __call__(self, vec):
        import torch
        self.seen.append(tuple(vec.shape))
        assert vec.shape == (1, self.dim)
        return torch.tensor([[[1.0, 0.0], [0.0, 0.0]]], dtype=torch.float32)


def _v2_runtime(det=None):
    spec = FeatureSpec(columns=features_v2.MINIMAL)
    det = det or _detection(1, 0.0)
    return spec, FeatureRuntimeV2(spec, np.zeros(spec.base_dim, np.float32),
                                  np.ones(spec.base_dim, np.float32),
                                  lambda _f: detection_row(det))


def test_run_policy_control_accepts_a_v2_feature_runtime():
    from mountnav.policy.live import run_policy_control

    spec, runtime = _v2_runtime()
    policy = _FakeHybrid(spec.dim)
    stop = threading.Event()
    actuator = LoggingActuator()
    run_policy_control(_FakeGrabber(3, stop), _FakeMonitor(), policy, actuator,
                       feature_runtime=runtime, plan_tick_s=0.02,
                       stop_event=stop, status_interval_s=0)
    assert len(actuator.sent) == 3
    assert policy.seen == [(1, spec.dim)] * 3


def test_the_decision_is_recorded_with_the_flight(tmp_path):
    """`perception_v2/record.py` names the gap this closes: the v1 live loop
    wrote `perception=None`, so no flight could be re-read at the perception
    level. With a real `Perceiver` running live there is a decision to keep,
    and it rides the sidecar because `Tick` is frozen and single-target."""
    import json

    from mountnav.policy.live import run_policy_control

    spec, runtime = _v2_runtime(_detection(7, 0.0, cur=(0.25, -0.1), nxt=None))
    stop = threading.Event()
    run_policy_control(_FakeGrabber(2, stop), _FakeMonitor(), _FakeHybrid(spec.dim),
                       LoggingActuator(), feature_runtime=runtime, plan_tick_s=0.02,
                       record_dir=tmp_path / "ep",
                       record_manifest_extra={"kind": "live_policy"},
                       stop_event=stop, status_interval_s=0)

    rows = [json.loads(l) for l in
            (tmp_path / "ep" / "policy.jsonl").read_text().splitlines()]
    assert len(rows) == 2
    blocks = {c["cls"]: c for c in rows[0]["detection"]["classes"]}
    assert blocks["current"]["present"] is True
    assert blocks["current"]["uv"] == [0.25, -0.1]
    assert blocks["next"]["present"] is False


def test_chunked_records_the_decision_against_the_frame_it_was_planned_from(tmp_path):
    """In chunked mode inference runs on its own thread, so the decision
    belongs to the frame THAT thread saw, not to whichever control tick
    adopts the plan. It is therefore written only on new-plan rows, with its
    own `detection_seq`."""
    import json

    from mountnav.policy.live_chunked import run_chunked_policy_control

    spec, runtime = _v2_runtime(_detection(7, 0.0, cur=(0.25, -0.1)))
    stop = threading.Event()
    run_chunked_policy_control(
        _FakeGrabber(30, stop, pace_s=0.005), _FakeMonitor(), _FakeHybrid(spec.dim),
        LoggingActuator(), feature_runtime=runtime, plan_tick_s=0.02,
        record_dir=tmp_path / "ep", record_manifest_extra={"kind": "live_policy"},
        stop_event=stop, status_interval_s=0)

    rows = [json.loads(l) for l in
            (tmp_path / "ep" / "policy.jsonl").read_text().splitlines()]
    planned = [r for r in rows if r.get("new_plan")]
    assert planned, "the inference thread never published a plan"
    assert all("detection" in r and "detection_seq" in r for r in planned)
    blocks = {c["cls"]: c for c in planned[0]["detection"]["classes"]}
    assert blocks["current"]["uv"] == [0.25, -0.1]
    # rows that adopted no new plan carry no stale copy of it
    assert all("detection" not in r for r in rows if not r.get("new_plan"))


def test_a_v1_policy_records_no_decision(tmp_path):
    """v1 makes its perception decision inside the feature builder and has no
    such row; the key is present and null rather than absent, so a reader
    never has to guess whether it was a v1 flight or a lost field."""
    import json

    from mountnav.policy.features import FeatureConfig, base_dim
    from mountnav.policy.live import PolicyFeatureRuntime, run_policy_control

    cfg = FeatureConfig()
    d = base_dim(cfg)
    runtime = PolicyFeatureRuntime(cfg, np.zeros(d, np.float32), np.ones(d, np.float32),
                                   lambda _f: {"yolo": [], "head": None})
    stop = threading.Event()
    run_policy_control(_FakeGrabber(2, stop), _FakeMonitor(), _FakeHybrid(d * cfg.history),
                       LoggingActuator(), feature_runtime=runtime, plan_tick_s=0.02,
                       record_dir=tmp_path / "ep",
                       record_manifest_extra={"kind": "live_policy"},
                       stop_event=stop, status_interval_s=0)
    rows = [json.loads(l) for l in
            (tmp_path / "ep" / "policy.jsonl").read_text().splitlines()]
    assert all(r["detection"] is None for r in rows)


# --- real checkpoints -------------------------------------------------------
# data/models is gitignored and regenerable, so these skip rather than fail on
# a fresh checkout. They are the only place the actual trained artifacts are
# checked, which is exactly what broke last time (`vec_keep`).

@pytest.mark.skipif(not all(p.exists() for p in V1_CHECKPOINTS),
                    reason="v1 baseline checkpoints not present")
def test_v1_baselines_still_load_and_still_take_the_v1_path():
    from mountnav.policy.features import FeatureConfig, base_dim
    from mountnav.policy.model import load_policy

    for path in V1_CHECKPOINTS:
        policy = load_policy(path)
        assert perception_generation(policy.meta) == "v1"
        cfg = FeatureConfig.from_dict(policy.meta["feature_config"])
        assert policy.input_dim == base_dim(cfg) * cfg.history
        assert len(policy.meta["norm_mean"]) == base_dim(cfg)


@pytest.mark.skipif(not V2_CHECKPOINT.exists() or not DETECTIONS_ROOT.exists(),
                    reason="v2 checkpoint / detection sets not present")
def test_a_real_v2_checkpoint_plans_against_its_own_detection_set():
    from mountnav.policy.model import load_policy

    policy = load_policy(V2_CHECKPOINT)
    assert perception_generation(policy.meta) == "v2"
    plan = plan_v2(policy.meta, stored_gate_cols=policy.gate_cols,
                   input_dim=policy.input_dim)

    assert plan.spec.dim == policy.input_dim
    assert plan.gate_cols == tuple(policy.gate_cols)
    assert [plan.spec.columns[i] for i in plan.gate_cols] == \
        policy.meta["gate_col_names"]
    # the params come from the variant's own meta, not SelectParams' defaults
    assert plan.detections.variant == policy.meta["detections"]
    assert plan.detections.params.label_bonus == 0.05
    assert plan.yolo_path.exists()
    assert set(plan.head_paths) == {"current", "next"}
    assert plan.mismatches == (), "\n".join(plan.mismatches)


@pytest.mark.skipif(not V2_CHECKPOINT.exists() or not DETECTIONS_ROOT.exists(),
                    reason="v2 checkpoint / detection sets not present")
def test_a_real_v2_checkpoint_builds_a_runtime_without_a_gpu():
    """Everything but the detectors themselves, driven by a fake detection
    source: the spec, the checkpoint's own normalization, the history clamp
    and the gate check all run on CPU."""
    from mountnav.policy.live import build_feature_runtime
    from mountnav.policy.model import load_policy

    policy = load_policy(V2_CHECKPOINT)
    det = _detection(1, 0.0, cur=(0.1, -0.2), nxt=(0.5, 0.3))
    logs: list[str] = []
    runtime = build_feature_runtime(policy, "cpu", on_log=logs.append,
                                    detection_source=lambda _f: detection_row(det))
    vec = runtime.step(Frame(seq=1, t_capture=0.0,
                             image=np.zeros((40, 20, 3), np.uint8),
                             telem=_telem(12.0)))
    assert vec.shape == (policy.input_dim,)
    # the gate reads these straight out of the vector and multiplies by them
    for i in policy.gate_cols:
        assert 0.0 <= float(vec[i]) <= 1.0
    assert any("perception_v2" in line for line in logs)
    assert runtime.provenance["detections"] == policy.meta["detections"]
