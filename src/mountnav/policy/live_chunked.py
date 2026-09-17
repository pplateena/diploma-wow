"""Chunked-execution live policy loop (2026-08-23, user request).

`mountnav.policy.live.run_policy_control` executes only `chunk[0]` and
re-plans every tick — the whole predicted plan past its first step is
thrown away, and because inference is synchronous the control loop stalls
for the entire forward pass (~50-95ms for hybrid). This module executes
the chunk as it was actually predicted: **play the plan out over real
time, and restart from the beginning of a new plan whenever one arrives.**

That requires PROJECT.md D2's two-thread design, finally built: a control
thread at capture rate and a background inference thread publishing to a
size-1 slot (latest chunk wins, older ones dropped). Left as a separate
module rather than a rewrite of `live.py` per the user's explicit call —
the single-step loop stays available, unmodified, for comparison.

Execution model — time-integrated, not index-stepped. `ChunkExecutor`
keeps a cursor into the plan's own timeline (step i covers
`[i*plan_tick_s, (i+1)*plan_tick_s)`) and each control tick delivers
exactly the portion of the plan spanned by that tick's real duration. So
a control loop faster than `plan_tick_s` splits a step across several
ticks, a slower one merges steps, and neither double-counts nor skips —
what gets injected over any interval is what the model planned for that
interval. When the cursor runs past the end of the plan, commands go to
zero rather than freezing on the last value (same reasoning as the
2026-08-21 spin-off fix: never keep acting on an exhausted plan).

`latency_compensate` (default False, which is the behavior asked for)
starts a new plan at cursor 0. Set True to instead start it at the
measured inference latency — i.e. skip the part of the plan that already
elapsed while it was being computed. That is timing-program item #3
(docs/devlog.md 2026-08-23) available as a flag.
"""
from __future__ import annotations

import json
import threading
from collections import Counter
from pathlib import Path
from time import perf_counter, sleep
from typing import Callable

import math

import numpy as np
import torch

from mountnav import fields as F
from mountnav.in_race import STOP, InRaceGate
from mountnav.actuation.base import Actuator
from mountnav.actuation.live_input import (
    PRESS_ABILITY, LiveInputMonitor, ability_name)
from mountnav.policy.dataset import preprocess_frame
from mountnav.policy.live import DEFAULT_PLAN_TICK_S, PolicyFeatureRuntime
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Frame, Tick
from mountnav.telemetry.decoder import decode_strip


#: Seconds of frozen capture before the loop says so out loud.
_STALL_WARN_S = 3.0


#: Re-exported from `actuation.live_input`, which owns the key table these
#: translate. Both names are kept because `scripts/backfill_abilities.py` and
#: this module's tests import them from here.
_ability_name = ability_name


def chunk_window_degrees(chunk: np.ndarray, plan_tick_s: float, t0: float,
                         t1: float) -> np.ndarray:
    """Degrees the plan commands over its own timeline window [t0, t1).

    Pure function — the core of the execution model, unit-tested directly.
    Portions outside the plan's span contribute nothing.
    """
    total = np.zeros(2, dtype=np.float64)
    horizon = len(chunk)
    span_end = horizon * plan_tick_s
    t0 = max(0.0, t0)
    t1 = min(t1, span_end)
    if t1 <= t0:
        return total
    first = int(t0 // plan_tick_s)
    last = int(min(t1 - 1e-12, span_end - 1e-12) // plan_tick_s)
    for i in range(first, last + 1):
        step_start = i * plan_tick_s
        overlap = min(t1, step_start + plan_tick_s) - max(t0, step_start)
        if overlap > 0.0:
            total += np.asarray(chunk[i], dtype=np.float64) * (overlap / plan_tick_s)
    return total


class ChunkExecutor:
    """Holds the current plan and a cursor into it; converts elapsed real
    time into a steering rate. All state lives here so the threaded loop
    stays thin and this stays testable without threads."""

    def __init__(self, plan_tick_s: float = DEFAULT_PLAN_TICK_S) -> None:
        self.plan_tick_s = plan_tick_s
        self.chunk: np.ndarray | None = None
        self.cursor = 0.0
        self.generation = 0        # bumped per accepted plan
        self.step_index = -1       # which plan step the cursor sits in (for logging)

    def set_chunk(self, chunk: np.ndarray, initial_cursor: float = 0.0) -> None:
        self.chunk = np.asarray(chunk, dtype=np.float32)
        self.cursor = max(0.0, initial_cursor)
        self.generation += 1

    @property
    def exhausted(self) -> bool:
        return self.chunk is None or self.cursor >= len(self.chunk) * self.plan_tick_s

    def advance(self, dt: float) -> tuple[float, float]:
        """Consume `dt` seconds of the plan; returns (dyaw, dpitch) in
        deg/s for this tick — zero once the plan is used up."""
        if self.chunk is None or dt <= 0.0:
            return 0.0, 0.0
        degrees = chunk_window_degrees(self.chunk, self.plan_tick_s,
                                       self.cursor, self.cursor + dt)
        self.step_index = min(int(self.cursor // self.plan_tick_s), len(self.chunk) - 1)
        self.cursor += dt
        return float(degrees[0] / dt), float(degrees[1] / dt)


class EnsembleExecutor:
    """Several overlapping plans at once, averaged - ACT's temporal
    ensembling, opt-in (2026-08-24).

    Why it exists: measured on the first live policy flight, inference took
    24.7ms against a ~27ms control tick, so a fresh plan arrived nearly every
    tick and `ChunkExecutor.set_chunk` restarted the cursor at 0. `plan_step`
    was 0 on 84% of ticks - steps 1-7 were computed and thrown away, every
    time. The chunked path was paying for a horizon of 8 and flying a horizon
    of 1, which is single-step control with extra latency.

    The fix is not to commit to a stale plan for K ticks - that flies blind
    while the ring keeps moving, and would trade this policy's one good
    property (reactivity) for smoothness. Instead every plan still alive
    contributes the motion IT planned for this exact real interval, and those
    are averaged with exponential weights favouring the newest. Smoothness
    comes from agreement between successive plans rather than from ignoring
    new observations, and the seven discarded steps finally pay for
    themselves.

    Same interface as `ChunkExecutor` so the control loop is unchanged apart
    from which one it builds, and the same time-integrated contract: what is
    injected over an interval is what was planned for that interval.

    **Averaging is a hedge.** It can push the amplitude ratio back down - the
    number that took this policy from 0.40 to 0.59 - so `amp_yaw` has to be
    re-measured after enabling it, not just eyeballed for smoothness.
    """

    def __init__(self, plan_tick_s: float = DEFAULT_PLAN_TICK_S,
                 decay: float = 0.3, max_plans: int = 8) -> None:
        self.plan_tick_s = plan_tick_s
        self.decay = decay
        self.max_plans = max_plans
        self._plans: list[list] = []      # [[chunk, cursor], ...] newest first
        self.generation = 0
        self.step_index = -1
        self.n_active = 0

    def set_chunk(self, chunk: np.ndarray, initial_cursor: float = 0.0) -> None:
        self._plans.insert(0, [np.asarray(chunk, dtype=np.float32),
                               max(0.0, initial_cursor)])
        del self._plans[self.max_plans:]
        self.generation += 1

    @property
    def chunk(self):
        """The newest plan, for callers that log it."""
        return self._plans[0][0] if self._plans else None

    @property
    def cursor(self) -> float:
        """How far into the NEWEST plan execution has got.

        `ChunkExecutor` exposes this and the recording path reads it off
        whichever executor is in use, so its absence here was an
        AttributeError that only fired in ensemble mode *with recording on* -
        i.e. exactly the configuration a data-gathering flight uses, and never
        the ones used to test ensembling itself (2026-08-24). The two
        executors are meant to be interchangeable; this keeps them so."""
        return self._plans[0][1] if self._plans else 0.0

    @property
    def exhausted(self) -> bool:
        return not self._plans

    def advance(self, dt: float) -> tuple[float, float]:
        if not self._plans or dt <= 0.0:
            self.n_active = 0
            return 0.0, 0.0
        total = np.zeros(2, dtype=np.float64)
        weight_sum = 0.0
        alive: list[list] = []
        for i, (chunk, cursor) in enumerate(self._plans):
            span_end = len(chunk) * self.plan_tick_s
            if cursor < span_end:
                w = math.exp(-self.decay * i)
                total += w * chunk_window_degrees(chunk, self.plan_tick_s,
                                                  cursor, cursor + dt)
                weight_sum += w
                if i == 0:
                    self.step_index = min(int(cursor // self.plan_tick_s),
                                          len(chunk) - 1)
            new_cursor = cursor + dt
            if new_cursor < span_end:
                alive.append([chunk, new_cursor])
        self._plans = alive
        self.n_active = len(alive)
        if weight_sum <= 0.0:
            return 0.0, 0.0
        degrees = total / weight_sum
        return float(degrees[0] / dt), float(degrees[1] / dt)


def speed_rule_status(controller, telem, *, t: float, armed: bool,
                      takeover: bool, last_ability: str | None,
                      since_last_s: float | None, counts: dict) -> dict:
    """A read-only snapshot of the speed rule, for the status line.

    Exists because the rule was observable only in the standalone speed-test
    mode: during a real policy flight the operator could feel it stop helping
    and had nothing on screen to confirm it (live report, 2026-08-27 — "by the
    50% mark speed control seemed to fell off").

    **Reads `controller.state`, never calls `decide()`.** The control loop
    consults the rule exactly once per tick; a second call from here would
    advance its cooldown, ground hold and SLOW re-arm timers for a press that
    never went out — the same lie the arm gate exists to prevent. Reporting
    only, so nothing here can change what the flight does.

    `slow_armed` is the field that matters. SLOW is the RESCUE rule, and once
    it fires it is disabled until speed recovers past `slow_clear_speed` or
    `slow_rearm_s` elapses; on `g3_pass_split_h4_wild` that left the mount 46.0s
    (41.2% of the flight) airborne below 35 with the rescue switched off and
    nothing saying so. `slow_off_s` is how long the current un-armed stretch
    has lasted, against `slow_rearm_s` (None = the speed-only re-arm, i.e. no
    timer floor at all).

    Every read is a `getattr` with a default: a controller stub in a test, or
    a build whose `SpeedControlState` predates a field, must degrade to a less
    informative status line rather than killing the flight from the reporting
    path.
    """
    state = getattr(controller, "state", None)
    config = getattr(controller, "config", None)
    slow_armed = bool(getattr(state, "slow_armed", True))
    slow_press_t = getattr(state, "slow_press_t", None)

    speed = grounded = in_race = None
    if telem is not None:
        raw = getattr(telem, "glide_speed", None)
        speed = None if raw is None else float(raw)
        gliding = getattr(telem, "is_gliding", None)
        if gliding is not None:
            # The RULE's own definition of grounded (`not gliding and not
            # falling`), not the speed-test loop's simpler `not gliding` —
            # this line exists to explain the rule's decisions, so it has to
            # report the input the rule actually used.
            grounded = not bool(gliding) and not bool(getattr(telem, "is_falling", False))
        raced = getattr(telem, "in_race", None)
        in_race = None if raced is None else bool(raced)

    if not armed:
        reason = "disarmed - press F3 in-game to arm"
    elif takeover:
        reason = "takeover - rule paused"
    else:
        reason = getattr(state, "reason", "") or "-"

    return {
        "speed": speed, "grounded": grounded, "in_race": in_race,
        "slow_armed": slow_armed,
        "slow_off_s": (None if slow_armed or slow_press_t is None
                       else max(0.0, t - float(slow_press_t))),
        "slow_rearm_s": getattr(config, "slow_rearm_s", None),
        "last_ability": last_ability, "since_last_s": since_last_s,
        "counts": dict(counts), "reason": reason,
    }


def _predict_chunk(policy, frame: Frame, device: str,
                   feature_runtime: PolicyFeatureRuntime | None) -> np.ndarray:
    kind = getattr(policy, "kind", "frame")
    with torch.no_grad():
        if kind == "vector":
            vec = torch.from_numpy(feature_runtime.step(frame)).unsqueeze(0).to(device)
            return policy(vec)[0].cpu().numpy().astype(np.float32)
        if kind == "hybrid":
            vec = torch.from_numpy(feature_runtime.step(frame)).unsqueeze(0).to(device)
            x = preprocess_frame(frame.image, policy.input_hw).unsqueeze(0).to(device)
            return policy(x, vec)[0].cpu().numpy().astype(np.float32)
        x = preprocess_frame(frame.image, policy.input_hw).unsqueeze(0).to(device)
        return policy(x)[0].cpu().numpy().astype(np.float32)


def run_chunked_policy_control(
    grabber, monitor: LiveInputMonitor, policy, actuator: Actuator, *,
    device: str = "cpu",
    pitch_sign: float = 1.0,
    plan_tick_s: float = DEFAULT_PLAN_TICK_S,
    feature_runtime: PolicyFeatureRuntime | None = None,
    latency_compensate: bool = False,
    ensemble: bool = False, ensemble_decay: float = 0.3,
    ensemble_max_plans: int = 8,
    record_dir: Path | None = None, record_manifest_extra: dict | None = None,
    record_on_arm: bool = True, in_race_gate: bool = True,
    speed_controller=None,
    stop_event: threading.Event | None = None,
    status_interval_s: float = 1.0, on_status: Callable[[dict], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict | None:
    """Control thread runs at capture rate; a background thread re-plans
    continuously. Same contract otherwise as
    `mountnav.policy.live.run_policy_control` (arm gate, RMB warning,
    episode recording + `policy.jsonl` sidecar, returns the manifest).

    `on_status(dict)` carries `{hz, armed, state, dyaw, dpitch, injected,
    plan_hz}`, plus a `"rule"` sub-dict (`speed_rule_status`) **only** when a
    `speed_controller` is attached — a flight without the rule emits exactly
    the dict it always did, so its status line is unchanged."""
    kind = getattr(policy, "kind", "frame")
    if kind in ("vector", "hybrid") and feature_runtime is None:
        raise ValueError(f"policy kind {kind!r} requires a feature_runtime")

    def _log(msg: str) -> None:
        if on_log is not None:
            on_log(msg)

    def _should_stop() -> bool:
        return stop_event is not None and stop_event.is_set()

    frame_lock = threading.Lock()
    latest_frame: dict = {"frame": None}
    chunk_lock = threading.Lock()
    pending: dict = {"chunk": None, "latency_ms": 0.0, "seq": -1,
                     "detection": None}
    infer_stop = threading.Event()
    infer_error: dict = {"exc": None}

    def infer_loop() -> None:
        last_t = None
        while not infer_stop.is_set():
            with frame_lock:
                frame = latest_frame["frame"]
            if frame is None or frame.t_capture == last_t:
                sleep(0.001)
                continue
            last_t = frame.t_capture
            try:
                t0 = perf_counter()
                chunk = _predict_chunk(policy, frame, device, feature_runtime)
                latency_ms = (perf_counter() - t0) * 1000.0
            except Exception as exc:  # noqa: BLE001 - surfaced to the control thread
                infer_error["exc"] = exc
                infer_stop.set()
                return
            with chunk_lock:
                pending["chunk"] = chunk
                pending["latency_ms"] = latency_ms
                pending["seq"] = frame.seq
                # Perception travels WITH the plan, not with the control
                # tick: this thread ran `_predict_chunk` on `frame`, so the
                # decision belongs to `frame.seq` and not to whichever frame
                # the control loop happens to be on when the plan is adopted.
                # Recording it against the control tick would be a lie of
                # exactly the kind perception_v2 exists to remove.
                pending["detection"] = getattr(feature_runtime,
                                               "last_detection", None)

    infer_thread = threading.Thread(target=infer_loop, daemon=True)
    infer_thread.start()

    # Default OFF: this changes what the actuator injects, so leaving it off
    # keeps takeover data-gathering runs comparable with everything recorded
    # before it.
    executor = (EnsembleExecutor(plan_tick_s, decay=ensemble_decay,
                                 max_plans=ensemble_max_plans) if ensemble
                else ChunkExecutor(plan_tick_s))
    last_armed = False
    last_takeover = False
    stop_after_this = False
    last_rmb_warn = False
    last_t: float | None = None
    last_new_frame_t = perf_counter()
    last_tick_t: float | None = None
    tick_count = 0
    n_plans = 0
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
    last_latency_ms = 0.0
    # Speed-rule tallies for the status line. Named `rule_*` because
    # `presses` further down is already the HUMAN's presses this tick, and the
    # whole point of the line is telling the two actors apart.
    rule_presses: Counter = Counter()
    rule_last_ability: str | None = None
    rule_last_press_t: float | None = None

    try:
        while not _should_stop():
            if infer_error["exc"] is not None:
                raise infer_error["exc"]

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

            frame = Frame(seq=seq, t_capture=t_capture, image=cropped, telem=telem)
            with frame_lock:
                latest_frame["frame"] = frame

            # Adopt a freshly planned chunk, restarting execution at its head.
            new_chunk = None
            new_detection = None
            new_detection_seq = -1
            with chunk_lock:
                if pending["chunk"] is not None:
                    new_chunk = pending["chunk"]
                    last_latency_ms = pending["latency_ms"]
                    new_detection = pending["detection"]
                    new_detection_seq = pending["seq"]
                    pending["chunk"] = None
            if new_chunk is not None:
                executor.set_chunk(
                    new_chunk,
                    initial_cursor=last_latency_ms / 1000.0 if latency_compensate else 0.0)
                n_plans += 1

            now = perf_counter()
            dt = (now - last_tick_t) if last_tick_t is not None else plan_tick_s
            last_tick_t = now
            dyaw, dpitch = executor.advance(dt)
            dpitch *= pitch_sign

            armed = monitor.armed
            if armed != last_armed:
                _log(f"{'ARMED' if armed else 'disarmed'} (chunked policy execution)")
                if armed and speed_controller is not None:
                    # Its timers are keyed on perf_counter and the disarmed gap
                    # is invisible to them: without this the first armed tick
                    # inherits a cooldown, an impact hold or a ground timer from
                    # whatever the human was doing minutes ago.
                    speed_controller.reset()
                last_armed = armed

            rmb_held = monitor.mouse_right
            if armed and not rmb_held and not last_rmb_warn:
                _log("warning: armed but RMB not detected as held - WoW will only pan the "
                     "camera, dyaw/dpitch won't turn the character")
            last_rmb_warn = armed and not rmb_held

            # Held LMB = human takeover (2026-08-24), same contract as
            # `live.py`: injection suspended, prediction continues, and the
            # sidecar carries both for the same frame.
            takeover = monitor.mouse_left
            if takeover != last_takeover:
                _log("TAKEOVER (LMB held) - injection suspended, still planning"
                     if takeover else "takeover released - policy steering again")
                last_takeover = takeover

            predicted_dyaw, predicted_dpitch = dyaw, dpitch
            if not armed or takeover:
                dyaw, dpitch = 0.0, 0.0

            # The speed rule rides along with the policy but is independent of
            # it: proprioceptive, telemetry-only, no detections (see
            # `actuation.speed_control`). It is consulted ONLY while the agent
            # is actually flying - a decision taken during a takeover would
            # burn the cooldown and stamp `last_press_t` for a press that never
            # went out, and the human's own presses are what gets recorded then.
            #
            # The ability rides on `action`, so `actuator.send` injects it -
            # there is no second press path to keep in step. That also means it
            # lands in `rec_action` (which IS `action` when the agent is
            # flying), so a recording distinguishes the rule's presses
            # (source="policy") from the human's (source="human").
            rule_ability = "none"
            if speed_controller is not None and armed and not takeover:
                fired = speed_controller.decide(t_capture, telem)
                if fired:
                    rule_ability = fired
                    rule_presses[fired] += 1
                    rule_last_ability, rule_last_press_t = fired, now
                    _log(f"SPEED {fired} - {speed_controller.state.reason}")

            action = Action(dyaw=dyaw, dpitch=dpitch, ability=rule_ability, source="policy",
                            state="TAKEOVER" if takeover else "POLICY_CHUNKED",
                            mouse_left=takeover, mouse_right=rmb_held,
                            keys_held=monitor.keys_held)
            actuator.send(action)

            # What gets RECORDED is not always what gets SENT - see the same
            # block in `live.py`. While disarmed the human is flying, and
            # their correction, in the states the policy just failed in, is
            # the one thing a demonstration set cannot contain. Recorded as
            # raw counts tagged `source="human"`, which is what the
            # chunk-target math already expects per tick.
            hx, hy = monitor.sample_motion()
            # Human presses. Until 2026-08-26 these were the ONLY abilities in
            # a flight ("the policy never presses them, so these count moments
            # it could not cope") - with a `speed_controller` attached that is
            # no longer true, and the two are told apart by `Action.source`.
            presses = monitor.drain_presses()
            # Translate to the semantic name the DATASET uses. Until
            # 2026-08-26 both Action sites below hardcoded ability="none",
            # so every takeover flight recorded 45,394 human in-race ticks
            # with the ability field zeroed while the presses sat in the
            # policy sidecar as raw key names — unusable for training,
            # which reads `Action.ability`. `drain_presses` keys are the
            # display names (`'1'`, `'space'`), not evdev codes, so the
            # mapping is by name rather than through ABILITY_KEYS directly.
            ability = _ability_name(presses)
            keys = monitor.keys_held
            human_flying = takeover or not armed
            rec_action = Action(
                dyaw=hx, dpitch=hy, ability=ability, source="human",
                state="TAKEOVER", mouse_left=takeover, mouse_right=rmb_held,
                keys_held=keys) if human_flying else action
            injected = getattr(actuator, "last_injected", None)

            if record_dir is not None and record_on_arm:
                if writer is not None and not armed:
                    _log("F3 disarm - recording complete, ending session")
                    stop_after_this = True

            if record_dir is not None and (armed or not record_on_arm) \
                    and not stop_after_this:
                stage_latency_ms = {"policy": last_latency_ms}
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
                row = {
                    "frame_idx": writer.n_frames, "seq": seq, "t_capture": t_capture,
                    "latency_ms": last_latency_ms, "armed": armed,
                    "plan_tick_s": plan_tick_s, "execution": "chunked",
                    "plan_generation": executor.generation,
                    "plan_step": executor.step_index,
                    "n_active_plans": getattr(executor, "n_active", 1),
                    "plan_cursor_s": executor.cursor,
                    "new_plan": new_chunk is not None,
                    "takeover": takeover,
                    # sent / wanted / human, all for this one frame
                    "commanded_deg_s": [dyaw, dpitch],
                    "predicted_deg_s": [predicted_dyaw, predicted_dpitch],
                    "human_counts": [hx, hy],
                    "ability_presses": presses,   # {'1': 2, 'space': 5} this tick
                    "keys_held": list(keys),
                }
                if new_chunk is not None:
                    # `new_chunk`, not `executor.chunk`: advance() runs between
                    # set_chunk and here, and it prunes any plan whose cursor
                    # has passed its span. A horizon-8 plan spans 8*0.021 =
                    # 168ms, so a single control tick longer than that expires
                    # the plan on the tick it was created and `executor.chunk`
                    # becomes None -> AttributeError mid-flight (2026-08-24).
                    # A frame hitch is exactly when that happens.
                    row["chunk_deg"] = np.asarray(new_chunk).tolist()
                    # what perception decided on the frame this plan was
                    # computed from, in `detections.jsonl` shape - keyed by
                    # ITS seq, which is not this control tick's (perception_v2
                    # runtimes only; None for a v1 policy)
                    row["detection"] = new_detection
                    row["detection_seq"] = new_detection_seq
                writer.write(cropped, rec_tick)
                sidecar.write(json.dumps(row) + "\n")
                sidecar.flush()

            if stop_after_this:
                break

            if status_interval_s > 0 and now - last_status_t >= status_interval_s:
                if on_status is not None:
                    elapsed = now - last_status_t
                    payload = {"hz": tick_count / elapsed, "armed": armed,
                               "state": f"plan{executor.generation}"
                                        f"[{executor.step_index}]"
                                        f"{'x' if executor.exhausted else ''}",
                               "dyaw": dyaw, "dpitch": dpitch, "injected": injected,
                               "plan_hz": n_plans / elapsed}
                    # ONLY when a controller is attached. A flight with the
                    # rule off must report exactly the dict it always did, so
                    # its status line stays byte-identical rather than growing
                    # an empty suffix that means nothing.
                    if speed_controller is not None:
                        payload["rule"] = speed_rule_status(
                            speed_controller, telem, t=t_capture, armed=armed,
                            takeover=takeover, last_ability=rule_last_ability,
                            since_last_s=(None if rule_last_press_t is None
                                          else now - rule_last_press_t),
                            counts=rule_presses)
                    on_status(payload)
                tick_count = 0
                n_plans = 0
                last_status_t = now
    except KeyboardInterrupt:
        pass
    finally:
        infer_stop.set()
        infer_thread.join(timeout=2.0)
        actuator.close()
        if sidecar is not None:
            sidecar.close()
        if writer is not None:
            manifest = writer.close()
            _log(f"recorded {manifest['n_frames']} ticks -> {record_dir}")
    return manifest
