"""Live chunked-policy steering loop (2026-08-22).

The policy counterpart to `mountnav.actuation.live_session.run_live_control`
— deliberately a separate loop, not a retrofit: the policy path has no
detector, no tracker, no pursuit (frame -> ChunkPolicy -> mouse deltas),
so wedging it behind the `Detector` protocol would misrepresent what it
is. The proven pieces are reused as-is: the grab/dedupe/decode/crop tick
shape, the arm/RMB monitor logic, `EpisodeWriter` recording, and the same
`Actuator` interface (so dry-run/LoggingActuator works identically).

MVP execution semantics, chosen deliberately (docs/devlog.md 2026-08-22):
re-plan every tick and execute only the chunk's first step, commanded as a
rate of `chunk[0] / plan_tick_s` deg/s — `plan_tick_s` is the recording
tick period the chunk steps were trained against (~21ms at the recorder's
~47fps). The live loop's own tick rate differs from that and from the
horizon the model planned over; instead of guessing the right execution
policy now, every tick's FULL predicted chunk plus timing is written to a
`policy.jsonl` sidecar in the episode dir (one JSON line per recorded
tick, flushed like ticks.jsonl) so the prediction-vs-actual-movement gap
can be *measured* offline first — telemetry facing deltas in ticks.jsonl
are the ground truth of what actually happened.

Sidecar over schema change: `Tick` is frozen and shared by every recorded
episode; the chunk rides alongside, keyed by frame index, and old tools
never need to know it exists.

Pitch sign note: unlike pursuit mode (geometric guess behind
`--pitch-sign`), the policy predicts the same raw-device-delta units the
human's mouse produced and the actuator replays them through the same V7
constant — sign-consistent by construction. `pitch_sign` is kept anyway
as a safety override, default 1.0.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from time import perf_counter, sleep
from typing import Callable

import numpy as np
import torch

from collections import deque
from mountnav import fields as F
from mountnav.in_race import STOP, InRaceGate
from mountnav.actuation.base import Actuator
from mountnav.actuation.live_input import LiveInputMonitor
from mountnav.policy.dataset import preprocess_frame
from mountnav.policy.features import (
    FeatureConfig, FeatureState, candidate_boxes)
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Frame, Tick
from mountnav.stages import default_model, default_stage, model_path
from mountnav.viewer.labels_io import CLASSES, CURRENT
from mountnav.telemetry.decoder import decode_strip

# The recorder sustains ~47fps (Phase 1 exit criteria) — one chunk step was
# trained to cover one such tick. Overridable per session; the recorded
# sidecar is what will say whether this constant is actually right.
DEFAULT_PLAN_TICK_S = 0.021

# The detector stack the training cache was built with — a vector/hybrid
# policy must see the SAME sensor live that produced its training features,
# so this follows the policy's stage rather than being a UI choice.
CACHE_FLOOR_CONF = 0.10  # matches the cache scripts' floor


#: Seconds of frozen capture before the loop says so out loud.
_STALL_WARN_S = 3.0


def cache_detectors(stage: str, device: str):
    """(yolo, heads) matching `stage`'s cache scripts.

    Two-class stages train one head per ring class and cache both
    (`scripts/hybrid/cache_detections.py`, cache v3); single-class stages
    have one head written to the `head` slot. Resolving by what actually
    exists means one code path serves both, and a policy trained on either
    cache is flown against the detectors that produced it."""
    from mountnav.perception.trained_head import TrainedHeadDetector, load_head
    from mountnav.perception.yolo_head import YoloRingDetector

    yolo_path = default_model("yolo", stage)
    if not yolo_path.exists():
        raise FileNotFoundError(f"no YOLO weights in stage {stage!r} ({yolo_path})")
    # target_class=None: the feature builder wants every class, exactly as
    # the cache stored them; class filtering is the decision path's job
    yolo = YoloRingDetector(yolo_path, device=device, target_class=None)

    heads: dict[str, object] = {}
    for cls in CLASSES:
        path = model_path(f"dino_head_{cls}.pt", stage)
        if path.exists():
            heads[cls] = TrainedHeadDetector(load_head(path), device=device)
    if not heads:                       # single-class stage
        legacy = default_model("head", stage)
        if legacy.exists():
            heads[CURRENT] = TrainedHeadDetector(load_head(legacy), device=device)
    return yolo, heads


class PolicyFeatureRuntime:
    """Live counterpart of the offline feature pipeline for vector/hybrid
    policies: per tick, produce the same cache_row the training cache
    stored (all YOLO boxes + head detection), feed the shared
    `FeatureState`, apply the checkpoint's own normalization, stack
    history. `detection_source(frame) -> cache_row` is injected so tests
    run without real models."""

    def __init__(self, cfg: FeatureConfig, mean, std, detection_source,
                 provenance: dict | None = None) -> None:
        self.cfg = cfg
        #: What sensor this runtime IS, recorded into the episode manifest
        #: alongside the v2 equivalent. Added 2026-08-26: without it a v1
        #: flight's manifest said nothing about its perception at all, so
        #: "was the old policy flown on v1 or v2 detection" was answered by
        #: assumption - and answered wrongly once already (devlog 03:00).
        self.provenance = provenance or {"perception": "v1"}
        self.mean = np.asarray(mean, dtype=np.float32)
        self.std = np.asarray(std, dtype=np.float32)
        self.detection_source = detection_source
        self.state = FeatureState(cfg)
        self._history: deque = deque(maxlen=cfg.history)

    def step(self, frame: Frame) -> np.ndarray:
        """(base_dim * history,) normalized float32 vector for this tick."""
        cache_row = self.detection_source(frame)
        base = (self.state.step(frame.t_capture, frame.telem, cache_row)
                - self.mean) / self.std
        if not self._history:
            self._history.extend([base] * self.cfg.history)  # clamp like stack_history
        else:
            self._history.append(base)
        return np.concatenate(list(self._history)).astype(np.float32)


def build_feature_runtime(policy, device: str, stage: str | None = None,
                          on_log=None, detection_source=None):
    """Detector stack matching the policy's training cache.

    `stage` defaults to the one recorded in the checkpoint, so a policy is
    flown against the detectors that produced its features rather than
    whatever the UI happens to point at - the input distribution has to
    match or the policy is being fed a sensor it never saw.

    Which feature generation to build is decided from the CHECKPOINT's own
    meta (`policy.live_v2.perception_generation`), never from a UI flag:
    a v1 checkpoint carries `feature_config` and takes the path below
    unchanged; a perception_v2 one carries `feature_spec`/`perception: v2`
    and has no `FeatureConfig` at all, so it goes to
    `build_feature_runtime_v2`. Before that split this function raised
    `KeyError: 'feature_config'` on every v2 checkpoint.

    `detection_source(frame) -> row` overrides the detector stack, so the
    rest of the runtime (normalization, history, and for v2 the gate check)
    can be exercised on CPU with no model loaded - the live loop itself has
    no offline equivalent, so this is the only way any of it is verifiable.
    """
    from mountnav.policy.live_v2 import (
        build_feature_runtime_v2, perception_generation)

    if perception_generation(policy.meta) == "v2":
        return build_feature_runtime_v2(policy, device, stage=stage, on_log=on_log,
                                        detection_source=detection_source)

    stage = stage or policy.meta.get("stage") or default_stage()
    cfg = FeatureConfig.from_dict(policy.meta["feature_config"])

    if detection_source is None:
        yolo, heads = cache_detectors(stage, device)

        def head_row(det, frame):
            p = det.detect(frame)
            return (None if p.target_uv is None
                    else [p.target_uv[0], p.target_uv[1], p.target_visible_p,
                          p.target_scale])

        def detection_source(frame: Frame) -> dict:
            # full (u, v, conf, w, h, cls) — extents feed nested-box
            # de-duplication and the class feeds the per-class layout; dropping
            # either would silently disable it live while it stayed on in training
            boxes = [list(b) for b in yolo.all_boxes(frame, conf_floor=CACHE_FLOOR_CONF)]
            row: dict = {"yolo": boxes}
            for cls, det in heads.items():
                # Lazy head: `fuse_detection` only reads a head when no box of
                # that class clears cfg.yolo_conf, so skipping it on hit ticks
                # gives byte-identical features at roughly half the GPU cost.
                #
                # "Which boxes of this class are there" has to be asked of
                # `candidate_boxes` rather than re-derived from the raw list,
                # because the coherence pass *changes classes*: a `current` that
                # loses the arbitration is relabelled `next`, and a `next` on the
                # same ring as a `current` is dropped entirely. Deciding from the
                # raw classes would skip a head the features then need - and
                # silently, on exactly the multi-ring frames this all exists for.
                hit = bool(candidate_boxes(row, cfg.yolo_conf, cfg.dedupe_ios,
                                           cfg.dedupe_mode, cfg.dedupe_max_area_ratio,
                                           cls, cfg.coherence_select))
                row[f"head_{cls}"] = None if hit else head_row(det, frame)
            row["head"] = row.get(f"head_{CURRENT}")     # v2 alias
            return row

    return PolicyFeatureRuntime(cfg, policy.meta["norm_mean"], policy.meta["norm_std"],
                                detection_source,
                                provenance={"perception": "v1", "stage": stage,
                                            "feature_config": cfg.to_dict()})


def run_policy_control(
    grabber, monitor: LiveInputMonitor, policy, actuator: Actuator, *,
    device: str = "cpu",
    pitch_sign: float = 1.0,
    plan_tick_s: float = DEFAULT_PLAN_TICK_S,
    feature_runtime: PolicyFeatureRuntime | None = None,
    record_dir: Path | None = None, record_manifest_extra: dict | None = None,
    record_on_arm: bool = True,
    stop_event: threading.Event | None = None, in_race_gate: bool = True,
    status_interval_s: float = 1.0, on_status: Callable[[dict], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict | None:
    """Runs capture -> policy -> inject until `stop_event` is set (or
    KeyboardInterrupt when None). `policy` must already be `.eval()` and on
    `device` (caller's job, same as detector construction in the UI).
    Returns the closed `EpisodeWriter`'s manifest if recording, else None.
    Duck-typed policy contract: `.kind` in {"frame","vector","hybrid"},
    `.horizon`; frame/hybrid additionally `.input_hw`; callable with
    (images), (vectors), or (images, vectors) respectively, returning
    (B, horizon, 2). vector/hybrid kinds REQUIRE `feature_runtime`
    (`build_feature_runtime(policy, device)` for the real detector stack)."""
    kind = getattr(policy, "kind", "frame")
    if kind in ("vector", "hybrid") and feature_runtime is None:
        raise ValueError(f"policy kind {kind!r} requires a feature_runtime")

    def _log(msg: str) -> None:
        if on_log is not None:
            on_log(msg)

    def _should_stop() -> bool:
        return stop_event is not None and stop_event.is_set()

    last_armed = False
    last_takeover = False
    stop_after_this = False
    last_rmb_warn = False
    last_t: float | None = None
    last_new_frame_t = perf_counter()
    tick_count = 0
    last_status_t = perf_counter()
    writer: EpisodeWriter | None = None
    sidecar = None
    gate = InRaceGate(in_race_gate)
    # Start disarmed, always. The UI reuses one monitor across flights, so a
    # session could otherwise inherit the previous one's arm latch and begin
    # steering the moment it started (owner, 2026-09-16).
    if hasattr(monitor, "disarm"):
        monitor.disarm()
    manifest: dict | None = None
    try:
        while not _should_stop():
            image, t_capture = grabber.grab()
            if t_capture == last_t:
                sleep(0.001)  # no new frame yet, don't busy-spin
                # A frozen capture returns the SAME frame forever, so this
                # branch would spin silently: no ticks, no steering, no
                # error, nothing recorded. That is what a portal session
                # restored onto a closed window looks like (2026-08-24).
                # Say so rather than letting silence mean 'busy'.
                if perf_counter() - last_new_frame_t > _STALL_WARN_S:
                    _log(f"capture STALLED - no new frame for "
                         f"{perf_counter() - last_new_frame_t:.0f}s. The screen-cast"
                         f" source is probably gone (window closed, or a restored"
                         f" session pointing at a dead window). Stop and reconnect.")
                    last_new_frame_t = perf_counter()   # warn once per interval
                continue
            last_t = t_capture
            last_new_frame_t = perf_counter()
            tick_count += 1

            decoded = decode_strip(image)
            telem = decoded.telem if decoded is not None else None
            seq = decoded.seq if decoded is not None else -1
            cropped = image[F.BLOCK_PX:]

            # -- in-race gate (2026-09-16) ---------------------------------
            # The gate only ever takes control AWAY: a race ending stops
            # steering and recording, a race starting does not begin them.
            # Arming stays the operator's (owner).
            if gate.update(telem) == STOP:
                _log("race over - stopping steering and recording")
                break

            t_infer_start = perf_counter()
            frame = Frame(seq=seq, t_capture=t_capture, image=cropped, telem=telem)
            with torch.no_grad():
                if kind == "vector":
                    vec = torch.from_numpy(feature_runtime.step(frame)).unsqueeze(0).to(device)
                    chunk = policy(vec)[0].cpu().numpy().astype(np.float32)
                elif kind == "hybrid":
                    vec = torch.from_numpy(feature_runtime.step(frame)).unsqueeze(0).to(device)
                    x = preprocess_frame(cropped, policy.input_hw).unsqueeze(0).to(device)
                    chunk = policy(x, vec)[0].cpu().numpy().astype(np.float32)
                else:
                    x = preprocess_frame(cropped, policy.input_hw).unsqueeze(0).to(device)
                    chunk = policy(x)[0].cpu().numpy().astype(np.float32)  # (horizon, 2) deg
            latency_ms = (perf_counter() - t_infer_start) * 1000.0

            dyaw = float(chunk[0, 0]) / plan_tick_s
            dpitch = float(chunk[0, 1]) / plan_tick_s * pitch_sign

            armed = monitor.armed
            if armed != last_armed:
                _log(f"{'ARMED' if armed else 'disarmed'} (policy steering)")
                last_armed = armed

            rmb_held = monitor.mouse_right
            if armed and not rmb_held and not last_rmb_warn:
                _log("warning: armed but RMB not detected as held - WoW will only pan the "
                     "camera, dyaw/dpitch won't turn the character")
            last_rmb_warn = armed and not rmb_held

            # Held LMB = the human is taking over (2026-08-24). Injection is
            # suspended, but the policy above has ALREADY predicted for this
            # frame and that prediction is still written to the sidecar - so
            # one frame carries both what the policy wanted and what the human
            # did, which is the comparison takeover exists to produce.
            takeover = monitor.mouse_left
            if takeover != last_takeover:
                _log("TAKEOVER (LMB held) - injection suspended, still predicting"
                     if takeover else "takeover released - policy steering again")
                last_takeover = takeover

            predicted_dyaw, predicted_dpitch = dyaw, dpitch
            if not armed or takeover:
                dyaw, dpitch = 0.0, 0.0

            action = Action(dyaw=dyaw, dpitch=dpitch, ability="none", source="policy",
                             state="TAKEOVER" if takeover else "POLICY",
                             mouse_left=takeover, mouse_right=rmb_held,
                             keys_held=monitor.keys_held)
            actuator.send(action)

            # What gets RECORDED is not always what gets SENT. While disarmed
            # the human is flying, and their correction - in the states the
            # policy just failed in - is the one thing a demonstration set
            # cannot contain. Record it as a human action, in raw counts and
            # tagged `source="human"`, which is exactly what the chunk-target
            # math and `viewer.comparison.recorded_deg_s` already expect per
            # tick. Armed ticks stay `source="policy"` in deg/s. One episode,
            # two sources, each self-describing - and `extract_chunks`
            # skips any chunk that straddles them.
            hx, hy = monitor.sample_motion()
            # abilities are human-only: the policy never presses them, so
            # these count moments it could not cope (2026-08-25)
            presses = monitor.drain_presses()
            keys = monitor.keys_held
            human_flying = takeover or not armed
            rec_action = Action(
                dyaw=hx, dpitch=hy, ability="none", source="human",
                state="TAKEOVER", mouse_left=takeover, mouse_right=rmb_held,
                keys_held=keys) if human_flying else action
            injected = getattr(actuator, "last_injected", None)

            # Recording is gated on ARM (2026-08-24, eval protocol): F3 starts
            # it, F3 stops it and ends the session. An eval run should contain
            # only the flight itself - the pre-arm setup, the race countdown
            # and the post-run idling are not the policy flying, and slicing
            # them off afterwards is guesswork. `docs/EVAL_PROTOCOL.md`.
            if record_dir is not None and record_on_arm:
                if writer is None and armed:
                    pass                                  # opened below
                elif writer is not None and not armed:
                    _log("F3 disarm - recording complete, ending session")
                    stop_after_this = True

            if record_dir is not None and (armed or not record_on_arm) \
                    and not stop_after_this:
                stage_latency_ms = {"policy": latency_ms}
                if injected is not None:
                    stage_latency_ms["injected_dx"] = float(injected[0])
                    stage_latency_ms["injected_dy"] = float(injected[1])
                rec_tick = Tick(seq=seq, t_tick=t_capture, telem=telem, perception=None,
                                 target=None, action=rec_action,
                                 stage_latency_ms=stage_latency_ms)
                if writer is None:
                    writer = EpisodeWriter(
                        record_dir, cropped.shape,
                        manifest={**(record_manifest_extra or {}),
                                  "resolution": [cropped.shape[1], cropped.shape[0]]},
                    )
                    sidecar = open(Path(record_dir) / "policy.jsonl", "w")
                    _log(f"recording -> {record_dir} (+ policy.jsonl chunk sidecar)")
                frame_idx = writer.n_frames  # index of the frame written just below
                writer.write(cropped, rec_tick)
                sidecar.write(json.dumps({
                    "frame_idx": frame_idx, "seq": seq, "t_capture": t_capture,
                    "latency_ms": latency_ms, "armed": armed,
                    "takeover": takeover,
                    # What perception decided on THIS frame, in
                    # `detections.jsonl` shape (perception_v2 runtimes only;
                    # None for a v1 policy, whose decision is made inside the
                    # feature builder and has no such row). `Tick.perception`
                    # is frozen and single-target, so the two-class decision
                    # rides the sidecar - the same reasoning that put the
                    # chunk here. This is the gap `perception_v2/record.py`
                    # names: the v1 live loop recorded nothing, so no flight
                    # could be re-read at the perception level.
                    "detection": getattr(feature_runtime, "last_detection", None),
                    "plan_tick_s": plan_tick_s,
                    "chunk_deg": chunk.tolist(),
                    # what was actually SENT (zeroed while the human has it)
                    "commanded_deg_s": [dyaw, dpitch],
                    # what the policy WANTED, regardless of takeover - the
                    # whole point: one frame, both answers, directly comparable
                    "predicted_deg_s": [predicted_dyaw, predicted_dpitch],
                    # what the human did on this same frame, raw REL counts
                    "human_counts": [hx, hy],
                    "ability_presses": presses,   # {'1': 2, 'space': 5} this tick
                    "keys_held": list(keys),
                }) + "\n")
                sidecar.flush()

            if stop_after_this:
                break

            now = perf_counter()
            if status_interval_s > 0 and now - last_status_t >= status_interval_s:
                if on_status is not None:
                    hz = tick_count / (now - last_status_t)
                    on_status({"hz": hz, "armed": armed,
                               "state": "TAKEOVER" if takeover else "POLICY",
                               "dyaw": dyaw, "dpitch": dpitch, "injected": injected})
                tick_count = 0
                last_status_t = now
    except KeyboardInterrupt:
        pass
    finally:
        actuator.close()
        if sidecar is not None:
            sidecar.close()
        if writer is not None:
            manifest = writer.close()
            _log(f"recorded {manifest['n_frames']} ticks -> {record_dir}")
    return manifest
