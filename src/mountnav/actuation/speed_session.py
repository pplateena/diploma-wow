"""Live speed-rule test loop (2026-08-26): the rule-based speed controller
against the real game, with **nothing else in the loop**.

Why this exists as its own session rather than as a flag on
`run_live_control`: the whole value of the mode is what it does NOT do. No
detector is built (so no GPU, no weights, no model identity to get wrong),
no policy is loaded, and `dyaw`/`dpitch` are never commanded - the human
flies the mount by hand and the only thing the machine does is press an
ability key when `SpeedController.decide` says so. That isolation is the
point: a misfire in this mode can only be the rule
(`mountnav.actuation.speed_control`) or the key injection
(`UInputActuator.press_ability`), never a bad detection, a stale tracker
state or a policy's opinion. Same reasoning as `speed_control`'s own
"purely proprioceptive" design, carried one layer out.

Ownership matches `live_session.run_live_control` exactly, so the UI can
drive both the same way: `grabber`/`monitor` are the caller's (a
persistent-connection UI keeps them across many sessions), `controller`/
`actuator` are one session's worth and this function closes the actuator
itself - construct a fresh `SpeedController` per call so its timers cannot
carry across a boundary that cannot occur live.

**Arming.** Identical discipline to every other live path: `monitor.armed`
(the F3 toggle) gates injection, and while disarmed the controller is not
consulted at all - a decision taken while disarmed would burn the cooldown
and stamp `last_press_t` for a press that never happened, which is a lie the
status line would then have to explain. Arming resets the controller, so the
first armed tick starts from a clean state rather than from whatever was
true minutes ago.

**Recording** (2026-08-27). The mode started out writing nothing, which made
every flight flown with the rule on unusable afterwards: the human's own
stick input during it is exactly the clean demonstration data the next policy
generation wants, and it was being thrown away. `record_dir` turns on the
same `EpisodeWriter` format every other recording path writes, with the
human's motion as the action and `Action.source` saying whether the rule or
the human pressed an ability on a given tick.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from time import perf_counter, sleep
from typing import Callable

from mountnav import fields as F
from mountnav.actuation.base import Actuator
from mountnav.actuation.live_input import LiveInputMonitor, ability_name
from mountnav.actuation.live_session import _STALL_WARN_S as STALL_WARN_S
from mountnav.actuation.speed_control import SpeedController
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Tick
from mountnav.telemetry.decoder import decode_strip

#: Every ability the rule can ask for. `press_ability` treats an unknown name
#: as a no-op, but a rule that starts returning something this loop has never
#: heard of should be visible in the log rather than silently doing nothing.
KNOWN_ABILITIES = ("surge", "ascent", "whirl", "brake")

#: What `press_ability` is called with on a tick that fires nothing. The
#: actuator services a pending release on a later call, so the loop must keep
#: calling it every tick - otherwise a key pressed once stays down until the
#: NEXT press, which could be seconds away or never.
_NO_PRESS = "none"

#: `Action.state` for a mode with no tracker in it. `Action` requires the
#: field and naming the mode is more useful than borrowing a tracker state
#: that was never computed - and in a recorded episode it is what marks these
#: ticks as human flying with the rule riding along.
_STATE = "SPEED_TEST"

#: `Action.source` for a tick whose ability the RULE pressed. The human's
#: ticks are `"human"`, exactly as in `policy.live_chunked`, so a recorded
#: episode can always answer "who pressed this" - the question a training set
#: built from these flights has to ask.
_RULE_SOURCE = "speed_rule"


def run_speed_test(
    grabber, monitor: LiveInputMonitor, controller: SpeedController,
    actuator: Actuator, *,
    record_dir: Path | None = None, record_manifest_extra: dict | None = None,
    record_on_arm: bool = True,
    stop_event: threading.Event | None = None,
    status_interval_s: float = 1.0,
    on_status: Callable[[dict], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict | None:
    """Capture -> decode telemetry -> `decide` -> press, until `stop_event`
    is set (or KeyboardInterrupt, for CLI usage).

    `on_status(dict)` fires at most once per `status_interval_s` with
    `{hz, armed, speed, grounded, in_race, last_ability, since_last_s,
    counts, reason}` - `reason` being `controller.state.reason`, the whole
    diagnostic value of the mode. `on_log(str)` fires on arm/disarm
    transitions, every press, and a stalled capture.

    **Recording** (2026-08-27). With `record_dir` set the session writes a
    normal episode (`recorder.writer.EpisodeWriter`: frames.bin +
    ticks.jsonl + manifest.json), so a speed-rule flight is training data
    like any other rather than a thing you can only watch. Same contract as
    `policy.live_chunked.run_chunked_policy_control`: the writer is built
    lazily on the first tick actually recorded, `record_on_arm` records only
    while armed and ends the session on the F3 disarm, and the closed
    manifest is returned.

    The human is the pilot here, so every recorded `Action` carries the
    human's raw `sample_motion()` counts as `dyaw`/`dpitch` - the same
    convention the chunk-target math expects per tick - and the rule is
    visible only in `ability`/`source`.
    """

    def _log(msg: str) -> None:
        if on_log is not None:
            on_log(msg)

    def _should_stop() -> bool:
        return stop_event is not None and stop_event.is_set()

    # `LoggingActuator` (dry run) has none, and so would a build whose
    # `UInputActuator` predates `press_ability` - either way the loop still
    # runs and logs what it WOULD have pressed, which is the whole point of a
    # dry run, but it must say so rather than looking like it injected.
    press_ability = getattr(actuator, "press_ability", None)
    if press_ability is None:
        _log(f"{type(actuator).__name__} has no press_ability - every press "
             f"will be logged only, nothing is injected")

    last_armed = False
    last_t: float | None = None
    last_new_frame_t = perf_counter()
    tick_count = 0
    last_status_t = perf_counter()
    presses: Counter = Counter()
    last_ability: str | None = None
    last_press_t: float | None = None
    reason = "waiting for the first frame"
    speed: float | None = None
    grounded: bool | None = None
    in_race: bool | None = None
    writer: EpisodeWriter | None = None
    manifest: dict | None = None
    stop_after_this = False
    #: A human press that shared a tick with the rule's, carried to the next
    #: tick instead of being dropped - see the `rec_source` block below.
    deferred_human_ability: str | None = None
    try:
        while not _should_stop():
            image, t_capture = grabber.grab()
            if t_capture == last_t:
                sleep(0.001)          # no new frame yet, don't busy-spin
                # A frozen capture returns the same frame forever; say so
                # rather than letting silence mean "busy" (see live_session).
                if perf_counter() - last_new_frame_t > STALL_WARN_S:
                    _log(f"capture STALLED - no new frame for "
                         f"{perf_counter() - last_new_frame_t:.0f}s. The screen-cast"
                         f" source is probably gone (window closed, or a restored"
                         f" session pointing at a dead window). Stop and reconnect.")
                    last_new_frame_t = perf_counter()   # warn once per interval
                continue
            last_t = t_capture
            last_new_frame_t = perf_counter()
            tick_count += 1

            # Telemetry is the ONLY input to the rule: nothing in the control
            # path looks at a pixel. The image is still kept when recording,
            # because the episode this writes is training data for a model
            # that does.
            decoded = decode_strip(image)
            telem = decoded.telem if decoded is not None else None
            seq = decoded.seq if decoded is not None else -1
            speed = None if telem is None else float(telem.glide_speed)
            grounded = None if telem is None else not bool(telem.is_gliding)
            in_race = None if telem is None else bool(telem.in_race)

            armed = monitor.armed
            if armed != last_armed:
                if armed:
                    # Fresh timers on every arm: a `ground_since` or a
                    # cooldown stamped before a disarmed gap describes a
                    # flight that was not being controlled.
                    controller.reset()
                _log("ARMED - the speed rule may now press ability keys "
                     "(nothing steers in this mode)" if armed
                     else "disarmed - no key will be pressed")
                last_armed = armed

            if armed:
                ability = controller.decide(t_capture, telem)
                reason = controller.state.reason or "-"
            else:
                ability = None
                reason = "disarmed - press F3 in-game to arm"

            # Zero motion, always. This is what makes the mode a speed test
            # rather than a flight: `dyaw`/`dpitch` are never anything but
            # 0.0, and the ability is deliberately NOT put on the Action -
            # `send` honours `action.ability`, so passing it here would
            # press the key a second time on top of `press_ability` below.
            actuator.send(Action(
                dyaw=0.0, dpitch=0.0, ability="none", source="speed_rule",
                state=_STATE, mouse_left=False, mouse_right=monitor.mouse_right,
                keys_held=()))

            if ability is not None and ability not in KNOWN_ABILITIES:
                _log(f"rule asked for unknown ability {ability!r} - ignoring")
                ability = None
            if press_ability is not None:
                # Called EVERY tick, firing or not: a press is non-blocking
                # and its release is serviced on a later call. `_NO_PRESS` is
                # a documented no-op, so this is how the release lands.
                press_ability(ability or _NO_PRESS)
            if ability is not None:
                presses[ability] += 1
                last_ability, last_press_t = ability, perf_counter()
                speed_str = "n/a" if speed is None else f"{speed:.1f}"
                _log(f"PRESS {ability:<7s} {reason}  (speed={speed_str}"
                     f"{'' if press_ability is not None else ', NOT injected'})")

            # -- recording ----------------------------------------------------
            # The human is the pilot in this mode, so a recorded tick is a
            # HUMAN demonstration with the rule riding along: raw
            # `sample_motion()` counts as dyaw/dpitch (what the chunk-target
            # math expects per tick), the human's own presses, and `source`
            # naming whoever pressed. Drained on EVERY tick once `record_dir`
            # is set - never only the armed ones - so the first armed tick
            # cannot inherit a pile of counts from the disarmed warm-up.
            if record_dir is not None:
                hx, hy = monitor.sample_motion()
                human_ability = ability_name(monitor.drain_presses())
                if human_ability == "none" and deferred_human_ability is not None:
                    human_ability, deferred_human_ability = deferred_human_ability, None
                if ability is not None:
                    # BOTH actors can press in the same tick, and unlike the
                    # policy loop they are not mutually exclusive here (the
                    # human never stops flying). `Action.ability` is a single
                    # edge by construction, so the RULE's press wins the tick
                    # it happened on - it is the thing under test - and the
                    # human's is carried to the NEXT tick rather than silently
                    # dropped: one tick of skew (~20ms) instead of a lost press.
                    # The one loss left is a deferral on the very last tick of
                    # a session, which is not worth a synthetic tick to keep.
                    rec_ability, rec_source = ability, _RULE_SOURCE
                    if human_ability != "none":
                        deferred_human_ability = human_ability
                else:
                    rec_ability, rec_source = human_ability, "human"

                if record_on_arm and writer is not None and not armed:
                    _log("F3 disarm - recording complete, ending session")
                    stop_after_this = True

                if (armed or not record_on_arm) and not stop_after_this:
                    cropped = image[F.BLOCK_PX:]
                    rec_action = Action(
                        dyaw=hx, dpitch=hy, ability=rec_ability, source=rec_source,
                        state=_STATE, mouse_left=monitor.mouse_left,
                        mouse_right=monitor.mouse_right, keys_held=monitor.keys_held)
                    if writer is None:
                        writer = EpisodeWriter(
                            record_dir, cropped.shape,
                            manifest={
                                "kind": "speed_test",
                                **(record_manifest_extra or {}),
                                # The rule's WHOLE config, via asdict rather
                                # than a hand-listed subset: on 2026-08-27 two
                                # flights either side of a threshold change
                                # were separable only by file timestamp,
                                # because the manifest recorded `speed_rule:
                                # true` and nothing about what the rule was.
                                # A hand-written field list would drift the
                                # same way the moment the config gains a knob.
                                "speed_rule": True,
                                "speed_config": asdict(controller.config),
                                "record_on_arm": record_on_arm,
                                "resolution": [cropped.shape[1], cropped.shape[0]],
                            })
                        _log(f"recording -> {record_dir}")
                    writer.write(cropped, Tick(
                        seq=seq, t_tick=t_capture, telem=telem, perception=None,
                        target=None, action=rec_action, stage_latency_ms={}))

            if stop_after_this:
                break

            now = perf_counter()
            if status_interval_s > 0 and now - last_status_t >= status_interval_s:
                if on_status is not None:
                    on_status({
                        "hz": tick_count / (now - last_status_t),
                        "armed": armed, "speed": speed, "grounded": grounded,
                        "in_race": in_race, "last_ability": last_ability,
                        "since_last_s": (None if last_press_t is None
                                         else now - last_press_t),
                        "counts": dict(presses), "reason": reason,
                    })
                tick_count = 0
                last_status_t = now
    except KeyboardInterrupt:
        pass
    finally:
        # Whatever the loop was doing, do not walk away with a key held
        # down: one last no-op press services any release still pending.
        if press_ability is not None:
            try:
                press_ability(_NO_PRESS)
            except Exception as exc:          # noqa: BLE001 - teardown must not raise
                _log(f"could not release the last ability key: "
                     f"{type(exc).__name__}: {exc}")
        actuator.close()
        if writer is not None:
            manifest = writer.close()
            _log(f"recorded {manifest['n_frames']} ticks -> {record_dir}")
        total = sum(presses.values())
        _log(f"speed test over - {total} press{'' if total == 1 else 'es'}"
             f"{' (' + ', '.join(f'{k}:{v}' for k, v in sorted(presses.items())) + ')' if total else ''}")
    return manifest
