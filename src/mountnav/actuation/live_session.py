"""Shared live-control loop, extracted from scripts/live_control.py
(2026-08-21) so the CLI and a persistent-connection UI
(scripts/live_control_ui.py) can share exactly one loop instead of two
copies - same duplication concern that motivated
`mountnav.recorder.session.record_episode`'s extraction from
scripts/record.py (2026-08-16).

Ownership split: this function owns *one live-control session's* loop
only. `grabber`/`monitor` construction and final `.close()` are always the
caller's responsibility, deliberately not touched here - the whole point
of a persistent-connection UI is keeping both alive (the portal picker,
evdev device enumeration) across many Start/Stop sessions, paying that
setup cost once. `detector`/`tracker`/`pursuit`/`actuator` are one
session's worth and this function closes `actuator` itself when it's done
(matching the CLI's original behavior) - construct a fresh one per call.
"""
from __future__ import annotations

import threading
from pathlib import Path
from time import perf_counter, sleep
from typing import Callable

from mountnav import fields as F
from mountnav.in_race import STOP, InRaceGate
from mountnav.actuation.base import Actuator
from mountnav.actuation.live_input import LiveInputMonitor
from mountnav.perception.base import Detector
from mountnav.planning.pursuit import PurePursuit
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Frame, Tick
from mountnav.telemetry.decoder import decode_strip
from mountnav.tracking.tracker import Tracker


#: Seconds of frozen capture before the loop says so out loud.
_STALL_WARN_S = 3.0


def run_live_control(
    grabber, monitor: LiveInputMonitor, detector: Detector, tracker: Tracker,
    pursuit: PurePursuit, actuator: Actuator, *,
    pitch_sign: float = 1.0,
    steer_on_fresh_detection_only: bool = True,
    record_dir: Path | None = None, record_manifest_extra: dict | None = None,
    stop_event: threading.Event | None = None, in_race_gate: bool = True,
    status_interval_s: float = 1.0, on_status: Callable[[dict], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict | None:
    """Runs capture -> detect -> track -> steer -> inject until `stop_event`
    is set, or KeyboardInterrupt if `stop_event` is None (CLI usage,
    Ctrl-C). Returns the closed `EpisodeWriter`'s manifest if `record_dir`
    was given, else None. `on_status(dict)` fires at most once per
    `status_interval_s` with `{hz, armed, state, dyaw, dpitch, injected}`;
    `on_log(str)` fires for one-off events (armed/disarmed transitions,
    RMB warning, recording start/finish) - both optional, a caller not
    interested in either just leaves it None.

    `steer_on_fresh_detection_only` (2026-08-21, default True): a real bug
    found from a recorded live session - `Tracker`'s extrapolation reuses
    whatever screen-space rate it last computed from a real detection,
    unchanged and undecayed, for as long as it keeps extrapolating: one
    noisy detection (a single bad frame producing an implausible one-step
    rate estimate) can leave `PurePursuit` commanding a large, frozen
    steering rate for hundreds of ms with nothing actually detected -
    "spinning off" (confirmed in a recorded episode: one bad detection ->
    ~650ms at ~210deg/s -> dismount shortly after). Not fixed at the
    Tracker/PurePursuit level yet (both are shared with offline replay/
    scoring, and there's more than one reasonable fix - decay the rate,
    cap pursuit's output, reject implausible one-step jumps - not decided
    yet). For now, per the user's explicit request while evaluating
    detector quality in isolation: only ever steer from a NavTarget that
    came from *this exact tick's* real detection (`age_ms == 0.0`) -
    every extrapolated/stale tick commands zero, so a spin like the one
    above can't happen, at the cost of not bridging brief real gaps
    either (a detector that flickers will visibly stutter rather than
    coast) - which is the honest picture of detector quality this is
    for. Pass False to restore full extrapolation-based steering."""

    def _log(msg: str) -> None:
        if on_log is not None:
            on_log(msg)

    def _should_stop() -> bool:
        return stop_event is not None and stop_event.is_set()

    last_armed = False
    last_rmb_warn = False
    last_t: float | None = None
    last_new_frame_t = perf_counter()
    tick_count = 0
    last_status_t = perf_counter()
    writer: EpisodeWriter | None = None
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

            frame = Frame(seq=seq, t_capture=t_capture, image=cropped, telem=telem)
            perception = detector.detect(frame)
            target = tracker.update(perception, t_capture, telem)
            steer_target = target
            if steer_on_fresh_detection_only and (target is None or target.age_ms != 0.0):
                steer_target = None
            dyaw, dpitch = pursuit.steer(steer_target)

            armed = monitor.armed
            if armed != last_armed:
                _log(f"{'ARMED' if armed else 'disarmed'} (tracker state={tracker.state})")
                last_armed = armed

            rmb_held = monitor.mouse_right
            if armed and not rmb_held and not last_rmb_warn:
                _log("warning: armed but RMB not detected as held - WoW will only pan the "
                     "camera, dyaw/dpitch won't turn the character")
            last_rmb_warn = armed and not rmb_held

            if not armed:
                dyaw, dpitch = 0.0, 0.0
            dpitch *= pitch_sign

            action = Action(dyaw=dyaw, dpitch=dpitch, ability="none", source="cv_baseline",
                             state=tracker.state, mouse_left=False, mouse_right=rmb_held,
                             keys_held=())
            actuator.send(action)
            injected = getattr(actuator, "last_injected", None)

            if record_dir is not None:
                stage_latency_ms = {
                    "perception": perception.latency_ms if perception is not None else 0.0,
                }
                if injected is not None:
                    stage_latency_ms["injected_dx"] = float(injected[0])
                    stage_latency_ms["injected_dy"] = float(injected[1])
                rec_tick = Tick(seq=seq, t_tick=t_capture, telem=telem, perception=perception,
                                 target=target, action=action, stage_latency_ms=stage_latency_ms)
                if writer is None:
                    writer = EpisodeWriter(
                        record_dir, cropped.shape,
                        manifest={**(record_manifest_extra or {}),
                                  "resolution": [cropped.shape[1], cropped.shape[0]]},
                    )
                    _log(f"recording -> {record_dir}")
                writer.write(cropped, rec_tick)

            now = perf_counter()
            if status_interval_s > 0 and now - last_status_t >= status_interval_s:
                if on_status is not None:
                    hz = tick_count / (now - last_status_t)
                    on_status({"hz": hz, "armed": armed, "state": tracker.state,
                               "dyaw": dyaw, "dpitch": dpitch, "injected": injected})
                tick_count = 0
                last_status_t = now
    except KeyboardInterrupt:
        pass
    finally:
        actuator.close()
        if writer is not None:
            manifest = writer.close()
            _log(f"recorded {manifest['n_frames']} ticks -> {record_dir}")
    return manifest
