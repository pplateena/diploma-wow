"""Shared capture -> decode -> write loop, extracted 2026-08-16 from
scripts/record.py so the original one-shot CLI and a new persistent-grabber
UI (scripts/record_ui.py) can share exactly one recording path instead of
maintaining two copies - the same duplication concern that motivated
merging the labeler/viewer (docs/devlog.md, 2026-08-16).

Ownership split: this module owns *one episode's* capture loop only. The
`Grabber`/`InputReader` lifecycle (construction, the portal window-picker,
final `.close()`) is always the caller's responsibility, deliberately not
touched here - the whole point of the UI this enables is keeping both alive
across many episodes, paying their setup cost (and the portal picker) once.

**The speed rule rides along (2026-08-27).** A demonstration recorded with
the rule switched off is a demonstration of a system that no longer exists:
every live path (`policy.live_chunked`, `speed_session`) now flies with
`SpeedController` pressing ability keys off telemetry, so a human run
recorded without it trains a policy against a different mount. The rule is
therefore run *during* recording, and `Action.source` says who pressed on
each tick — `"human"` or `"speed_rule"`, the same convention (and the same
rule-wins tie-break) as `actuation.speed_session`.

**Recording is gated on `in_race` (2026-08-27).** Start is the False->True
edge and stop is the True->False edge, so an episode is exactly one race
with no menu/queue/loading preamble to trim by hand afterwards. The manual
Stop button and `deadline` still work and still finalise normally.
"""
from __future__ import annotations

import subprocess
import threading
from dataclasses import asdict
from pathlib import Path
from time import perf_counter, sleep
from typing import Callable

from mountnav import fields as F
from mountnav.actuation.speed_control import SpeedController
from mountnav.recorder.input_capture import InputReader
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Tick
from mountnav.telemetry.decoder import decode_strip

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

#: `Action.source` for a tick whose ability the RULE pressed; the human's own
#: ticks stay `"human"`. Same two names `actuation.speed_session` writes, so a
#: training set can ask "who pressed this" of any episode, from any path.
_RULE_SOURCE = "speed_rule"

#: Every ability the rule can ask for (`speed_session.KNOWN_ABILITIES`). An
#: unknown name is dropped rather than injected: `press_ability` would treat it
#: as a no-op anyway, and a rule returning something this loop never heard of
#: should be visible in the manifest's press counts as absent, not silent.
_KNOWN_ABILITIES = ("surge", "ascent", "whirl", "brake")

#: What `press_ability` is called with on a tick that fires nothing. The
#: actuator defers the key RELEASE to a later call, so this must happen every
#: tick or a key pressed once stays down until the next press.
_NO_PRESS = "none"

#: Consecutive *decoded* `in_race == False` ticks required to end a recording.
#:
#: Sized off what the decoder actually does. `decode_strip` verifies a
#: checksum and degrades to `None` on any failure (never a wrong value), so a
#: decoded `False` is trustworthy and the only thing to debounce is a genuine
#: one-or-two-tick gap in the addon's own flag between events — plus the
#: occluded-strip case, which arrives as `None` and is treated as *no
#: information* below rather than as a False. At the ~47 fps sustained in
#: PROJECT.md §6's Phase 1 table, 5 ticks is ~0.1 s: far shorter than any real
#: race end (nothing follows a finish that could re-enter a race that fast) and
#: comfortably longer than any single-frame blip. Recorded runs measure 0
#: decode failures, so this is belt-and-braces, not a routine occurrence.
IN_RACE_STOP_TICKS = 5


def addon_version() -> str:
    toc = REPO_ROOT / "addon/MountNavTelemetry/MountNavTelemetry.toc"
    for line in toc.read_text().splitlines():
        if line.startswith("## Version:"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def git_sha() -> str:
    """HEAD's sha, suffixed `+dirty` when tracked files have uncommitted changes.

    The suffix exists because a bare sha was a false claim: on 2026-09-10
    `g6_baseline` recorded `c5814acc`, a commit that did not contain the
    trainer defaults or the `game_time` join it was trained with, so the
    checkpoint could not be traced to its own source. `+dirty` says "this sha
    plus edits you cannot recover from it". Untracked files do not count - a
    stray file is not a change to the code that ran.
    """
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT
        ).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"
    try:
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        dirty = ""
    return f"{sha}+dirty" if dirty else sha


def record_episode(
    grabber, input_reader: InputReader, out_dir: Path, manifest_extra: dict,
    *, deadline: float | None = None, stop_event: threading.Event | None = None,
    on_tick: Callable[[int, float], None] | None = None,
    speed_controller: SpeedController | None = None,
    actuator=None,
    in_race_gate: bool = True,
    on_wait: Callable[[float], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict:
    """Runs the capture loop until `deadline` (a perf_counter() time) passes,
    `stop_event` is set, the race ends, or KeyboardInterrupt - whichever comes
    first. `manifest_extra` is merged with `resolution` (only knowable once the
    first frame arrives) to build the written manifest - same fields
    scripts/record.py always passed (course/mount/fov/addon_version/git_sha/
    backend), plus `section` and `mode` from the recorder UI, the two that
    cannot be recovered from a finished recording. `on_tick(n_written,
    elapsed_s)` fires after every written tick so a UI can show live progress
    without polling a shared counter from another thread. Returns the closed
    manifest dict; raises FileExistsError if
    `out_dir` is already a non-empty directory, or RuntimeError if stopped
    before a single frame was captured.

    **The speed rule** (`speed_controller`, with `actuator` to inject through)
    runs alongside the human, so the demonstration matches the system that will
    fly it. `decide` is called exactly once per tick - it is a state machine
    with timers, and a second call per tick advances them twice - and the
    result goes out through `actuator.press_ability`, never through
    `Action.ability`/`send`, which would press the key a second time. The
    actuator must be built with `abilities=True`; this function owns its
    teardown (release + close), the grabber/input reader stay the caller's.

    Both actors can press in the same tick and they are not mutually exclusive
    (the human never stops flying). `Action.ability` is a single edge by
    construction, so the RULE's press wins the tick it happened on and the
    human's is carried to the NEXT tick - one tick of skew (~20 ms) instead of
    a lost press. Exactly what `speed_session` does, and `Action.source` names
    whoever pressed.

    **`in_race_gate`** starts writing on the `in_race` False->True edge and
    stops on the True->False edge (debounced, `IN_RACE_STOP_TICKS`), then
    finalises the episode the same way a manual Stop does. `on_wait(elapsed_s)`
    fires about once a second while waiting for the race to start, so a UI can
    say "waiting" rather than showing a frozen frame count.
    """
    if out_dir.exists() and any(out_dir.iterdir()):
        # The actuator becomes this function's to close the moment it is handed
        # over - including on the paths that never reach the loop, or its
        # uinput device outlives the session that opened it.
        if actuator is not None:
            actuator.close()
        raise FileExistsError(f"{out_dir} already exists and is not empty")

    def _log(msg: str) -> None:
        if on_log is not None:
            on_log(msg)

    # `course`, `section` and `mode` all reach the manifest through
    # `manifest_extra` - this loop does not invent any of them. `mode` (which
    # race mode of the course was flown: `default`, `reverse`, `advanced`,
    # `challenge`) is as unrecoverable from a finished recording as `section` is,
    # and the route store keys on it, so its ABSENCE is said out loud rather
    # than filled in with a guess: a recording silently stamped `default`
    # would put a reverse flight in the default mode's ring map.
    if not manifest_extra.get("mode"):
        _log("no `mode` in the manifest - this episode will not say which race "
             "mode it was flown in, and nothing downstream can recover it")

    def _should_stop() -> bool:
        if deadline is not None and perf_counter() >= deadline:
            return True
        return stop_event is not None and stop_event.is_set()

    # `None` for a dry-run/logging actuator, or none at all: the loop still
    # runs and still records what the rule DECIDED, it just injects nothing.
    press_ability = getattr(actuator, "press_ability", None)
    if speed_controller is not None and press_ability is None:
        _log("speed rule is on but the actuator cannot press keys - decisions "
             "will be recorded, nothing is injected")

    writer: EpisodeWriter | None = None
    last_t = None
    n_written = 0
    t_start = perf_counter()
    #: `in_race` gate state. `in_race_seen` latches the first True so the stop
    #: edge can never fire before the start edge; `false_run` counts CONSECUTIVE
    #: decoded Falses (a `None` decode leaves it alone - no information).
    in_race_seen = not in_race_gate
    false_run = 0
    last_wait_log = 0.0
    #: A human press that shared a tick with the rule's, carried to the next
    #: tick instead of being dropped.
    deferred_human_ability: str | None = None

    try:
        while not _should_stop():
            image, t_capture = grabber.grab()
            if t_capture == last_t:
                sleep(0.001)  # no new frame yet, don't busy-spin
                continue
            last_t = t_capture

            decoded = decode_strip(image)
            telem = decoded.telem if decoded is not None else None
            seq = decoded.seq if decoded is not None else -1

            # Drained on EVERY tick, including the pre-race ones thrown away by
            # the gate below: `sample()` accumulates since the previous call,
            # so skipping it while waiting would hand the first recorded tick
            # every mouse count and every ability press of the whole warm-up.
            sample = input_reader.sample()

            # EXACTLY once per tick, before any gate `continue` below: `decide`
            # keeps timers (ground hold, cooldown, the speed window), so a tick
            # that skips it and a tick that runs it twice are both corruption.
            #
            # **Deliberately NOT gated on the LMB hold, unlike every other path
            # in this repo - do not "fix" this to match them.**
            # `policy.live_chunked` skips `decide` during a takeover on purpose:
            # there the human grabbing LMB suspends injection, so a decision
            # taken then would burn the cooldown and stamp `last_press_t` for a
            # press that never went out. Here nothing is suspended. The human is
            # ALWAYS the pilot, and LMB is a marker on the frames (the mistake
            # recovery in a `clean-bad` run), not a mode change - the rule keeps
            # flying the mount exactly as it will when the policy is at the
            # stick. The user's own instruction: "lmb hold doesnt affect speed
            # policy".
            rule_ability = None
            if speed_controller is not None:
                rule_ability = speed_controller.decide(t_capture, telem)
                if rule_ability is not None and rule_ability not in _KNOWN_ABILITIES:
                    _log(f"rule asked for unknown ability {rule_ability!r} - ignoring")
                    rule_ability = None
                if press_ability is not None:
                    # Every tick, firing or not - this is how the deferred
                    # release of the previous press actually lands.
                    press_ability(rule_ability or _NO_PRESS)
                if rule_ability is not None:
                    _log(f"PRESS {rule_ability} - {speed_controller.state.reason}")

            # -- in_race gate -------------------------------------------------
            in_race = None if telem is None else bool(getattr(telem, "in_race", False))
            if in_race_gate:
                if in_race is True:
                    if not in_race_seen:
                        _log("in_race - recording started")
                    in_race_seen, false_run = True, 0
                elif in_race is False and in_race_seen:
                    false_run += 1
                # `in_race is None` is a failed decode: no information, so
                # neither edge moves and a single dropped frame cannot end a
                # good recording.
                if false_run >= IN_RACE_STOP_TICKS:
                    _log("race over - finalising the episode")
                    break
                if not in_race_seen:
                    elapsed = perf_counter() - t_start
                    if on_wait is not None and elapsed - last_wait_log >= 1.0:
                        last_wait_log = elapsed
                        on_wait(elapsed)
                    continue

            cropped = image[F.BLOCK_PX:]

            human_ability = sample.ability
            if human_ability == "none" and deferred_human_ability is not None:
                human_ability, deferred_human_ability = deferred_human_ability, None
            if rule_ability is not None:
                ability, source = rule_ability, _RULE_SOURCE
                if human_ability != "none":
                    deferred_human_ability = human_ability
            else:
                ability, source = human_ability, "human"

            action = Action(
                dyaw=sample.dyaw, dpitch=sample.dpitch, ability=ability,
                source=source,
                # No D4 state machine runs during human recording (that's
                # Phase 3) - a human demonstrator is presumed to always have
                # the target in view, so VISIBLE is the honest default.
                #
                # Held LMB marks the frames that MATTER (2026-08-27): in a
                # `clean-bad` run the pilot flies into a mistake deliberately
                # and then recovers, and only the recovery should be trained
                # on - without a marker the entry into the mistake is learned
                # too. `"TAKEOVER"` + `mouse_left` is the pair
                # `policy.live_chunked` already writes for the same gesture, so
                # anything downstream that filters policy episodes filters
                # these identically instead of needing a second convention.
                state="TAKEOVER" if sample.mouse_left else "VISIBLE",
                mouse_left=sample.mouse_left, mouse_right=sample.mouse_right,
                keys_held=sample.keys_held,
            )
            tick = Tick(
                seq=seq, t_tick=t_capture, telem=telem,
                perception=None, target=None, action=action,
                stage_latency_ms={},
            )

            if writer is None:
                writer = EpisodeWriter(
                    out_dir, cropped.shape,
                    manifest={
                        **manifest_extra,
                        "speed_rule": speed_controller is not None,
                        # The WHOLE config by `asdict`, never a hand-listed
                        # subset - the same key (and the same reason)
                        # `speed_session` and `actuation.ui` write: on
                        # 2026-08-27 two flights either side of a threshold
                        # change were separable only by file timestamp, and a
                        # hand-written field list drifts the moment the config
                        # gains a knob.
                        "speed_config": (asdict(speed_controller.config)
                                         if speed_controller is not None else None),
                        "in_race_gate": in_race_gate,
                        "resolution": [cropped.shape[1], cropped.shape[0]],
                    },
                )
            writer.write(cropped, tick)
            n_written += 1
            if on_tick is not None:
                on_tick(n_written, perf_counter() - t_start)
    except KeyboardInterrupt:
        pass
    finally:
        # Never walk away with a key held down: one last no-op press services
        # any release still pending, then the actuator is this loop's to close.
        if press_ability is not None:
            try:
                press_ability(_NO_PRESS)
            except Exception as exc:  # noqa: BLE001 - teardown must not raise
                _log(f"could not release the last ability key: "
                     f"{type(exc).__name__}: {exc}")
        if actuator is not None:
            actuator.close()

    if writer is None:
        raise RuntimeError("no frames captured")
    return writer.close()
