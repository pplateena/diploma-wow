"""Real live actuator (PROJECT.md D5/D8, first live test of the trained
head - docs/devlog.md 2026-08-21+): converts `Action.dyaw`/`dpitch`
(deg/s) into synthetic relative mouse motion via a virtual `evdev` device,
same mechanism `scripts/diagnostics/calibrate_input.py` already validated
against the live game (Wine/Proton, GNOME Wayland - see that module's
docstring for why `evdev.UInput` is the right tool here and the Warden/
detection-risk discussion this was weighed against).

Ability keys go out on a SECOND, separate uinput device
(`mountnav-live-keys`, EV_KEY only). Keeping them off the mouse device is
deliberate: the mouse's capability set is load-bearing and was arrived at the
hard way (see `__init__` - a device offering only EV_REL gets dropped by
udev's mouse classification), and adding KEY_1..KEY_4 to it risks
re-classifying it as a keyboard-mouse combo. Two devices, two jobs, and the
proven capability set stays byte-identical.

The key codes are not defined here - they are inverted from
`recorder.input_capture.ABILITY_KEYS`, which is the single source of truth for
the user's in-game bindings. That inversion is what guarantees the key we
INJECT for "surge" is the same key we RECORD as "surge"; defining a second
mapping here is how those two silently drift apart.

The mouse device deliberately only ever *writes* `REL_X`/`REL_Y` events -
never touches any mouse button, even though it also *declares* BTN_LEFT/
BTN_RIGHT capabilities (see `__init__`'s comment: a real bug, found live
2026-08-21 - a device offering only EV_REL with zero buttons can fail
udev's mouse classification and get silently ignored by libinput). The
live control loop's design (`scripts/live_control.py`) is built around the
user physically holding RMB themselves throughout, so this actuator has
nothing to do with button *state* and can't leave RMB "stuck" down
independent of what's physically held - the two input streams (real RMB,
synthetic relative motion) combine at the compositor's logical-pointer
level, the same way calibrate_input.py's own synthetic RMB + synthetic
motion did.

`DEG_PER_COUNT = 0.1253` is the measured, rate-independent calibration
constant from PROJECT.md §7 V7 (confirmed at two very different injection
speeds - not an artifact of injection speed). It's specific to the in-game
mouse sensitivity setting used when it was measured; re-measure with
`calibrate_input.py` if that setting changes. Pitch was never measured
separately (no telemetry ground truth - `GetUnitPitch` removed client-side
in 7.1) and uses the same magnitude by the user's own call (V7); its
*sign* is a separate, still-unverified question - see `live_control.py`'s
`--pitch-sign`.
"""
from __future__ import annotations

from time import perf_counter, sleep

import evdev
from evdev import ecodes

from mountnav.recorder.input_capture import ABILITY_KEYS
from mountnav.schemas import Action

DEG_PER_COUNT = 0.1253
COUNTS_PER_DEGREE = 1.0 / DEG_PER_COUNT

#: ability name -> key code, inverted from the recorder's binding table so
#: injection and recording can never disagree about what "surge" means.
ABILITY_CODES: dict[str, int] = {name: code for code, name in ABILITY_KEYS.items()}

#: How long an ability key stays down. A down/up pair inside a single tick can
#: be missed entirely by a game polling input at 60 Hz (~16.7 ms), so the hold
#: has to comfortably exceed one of the game's frames. 40 ms spans two.
KEY_HOLD_S = 0.04


class AbilityKeyer:
    """Press/release scheduling for ability keys, with no device attached.

    Split out from `UInputActuator` for the same reason `_rate_to_counts` is:
    the policy here (how long a key is held, what happens when a press arrives
    while another is still down, what a stall does) is worth testing, and
    testing it should not require `/dev/uinput`.

    The release is DEFERRED rather than slept on. A blocking hold would stall
    the loop for ~2 ticks at the exact moment the rule fires - which is a fall
    or a landing, i.e. the moment steering matters most. Instead `service()`
    is called every tick and releases the key once the hold has elapsed.

    A deferred release cannot leave a key stuck: `close()` releases it, and
    even on a hard crash the kernel destroys the uinput device when the fd
    closes, which releases every key it held.
    """

    def __init__(self, write, hold_s: float = KEY_HOLD_S) -> None:
        self._write = write            # (code, value) -> None, then syn
        self._hold_s = hold_s
        self._pending: tuple[int, float] | None = None
        self.last_ability: str | None = None
        self.last_press_t: float | None = None
        self.counts: dict[str, int] = {}

    def service(self, now: float | None = None) -> None:
        """Release the held key if its hold has elapsed. Safe to call every
        tick, and safe to call when nothing is held."""
        if self._pending is None:
            return
        code, release_at = self._pending
        if (perf_counter() if now is None else now) >= release_at:
            self._write(code, 0)
            self._pending = None

    def press(self, name: str, now: float | None = None) -> bool:
        """Inject one key edge. Returns whether anything was sent.

        `"none"` is the overwhelmingly common value of `Action.ability` - it is
        every tick that is NOT a press - so it must be a cheap no-op, not an
        error.
        """
        t = perf_counter() if now is None else now
        self.service(t)
        code = ABILITY_CODES.get(name)
        if code is None:
            return False
        if self._pending is not None:
            # Still holding the previous key. Release it first so the new press
            # is a clean edge rather than two keys down at once - the game reads
            # edges, and an overlap can register as neither.
            self._write(self._pending[0], 0)
            self._pending = None
        self._write(code, 1)
        self._pending = (code, t + self._hold_s)
        self.last_ability = name
        self.last_press_t = t
        self.counts[name] = self.counts.get(name, 0) + 1
        return True

    def release_now(self) -> None:
        if self._pending is not None:
            self._write(self._pending[0], 0)
            self._pending = None


def _rate_to_counts(rate_deg_s: float, dt_s: float, leftover: float,
                     counts_per_degree: float = COUNTS_PER_DEGREE) -> tuple[int, float]:
    """Convert one tick's angular-rate command into an integer mouse-count
    delta, carrying the fractional remainder forward. Without this, a slow
    but real command (e.g. 2 deg/s at a 60Hz tick, ~0.26 counts/tick) would
    truncate to 0 counts on every single tick and the character would never
    turn at all - the carry ensures small sustained commands still
    accumulate into real movement instead of being silently dropped."""
    exact = rate_deg_s * dt_s * counts_per_degree + leftover
    counts = int(exact)  # truncates toward zero; leftover keeps the sign-correct remainder
    return counts, exact - counts


class UInputActuator:
    """Real `Actuator` (see `mountnav.actuation.base.Actuator`) - moves the
    mouse for real. Tracks wall-clock time between `send()` calls itself
    (the `Action`/`Actuator` interface carries no timestamp) since sends
    happen synchronously right after each tick's capture in
    `live_control.py`'s single-threaded loop, so this introduces no
    meaningful skew."""

    def __init__(self, counts_per_degree: float = COUNTS_PER_DEGREE,
                 key_hold_s: float = KEY_HOLD_S,
                 abilities: bool = True) -> None:
        """`abilities=False` skips creating the key device entirely.

        A virtual KEYBOARD appearing makes the game re-enumerate input, which
        costs a visible hitch at session start (reported live 2026-08-26,
        "freezing a lil bit"). Every steering path — `live_session`,
        `policy.live`, `policy.live_chunked`, `replay_driver` — hardcodes
        `ability="none"`, so for those the device is a hotplug event bought
        for nothing. Only the speed-test session actually presses keys.
        """
        self._counts_per_degree = counts_per_degree
        # EV_KEY capabilities (BTN_LEFT/BTN_RIGHT) are declared but never
        # written to - a device offering *only* EV_REL with zero buttons
        # can fail udev's ID_INPUT_MOUSE classification, so libinput never
        # creates a pointer for it and every REL_X/REL_Y event silently
        # goes nowhere (found live 2026-08-21: clean log, armed fine, zero
        # actual mouse movement, no errors anywhere). Matching
        # calibrate_input.py's exact, already-proven-working capability
        # set fixes it - declaring a capability isn't the same as sending
        # that event, so this doesn't weaken "never touches any button."
        self._ui = evdev.UInput(
            {ecodes.EV_KEY: [ecodes.BTN_LEFT, ecodes.BTN_RIGHT],
             ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y]},
            name="mountnav-live-mouse",
        )
        # Separate device for the ability keys - see the module docstring for
        # why this is not folded into the mouse's capability set.
        self._kb = evdev.UInput(
            {ecodes.EV_KEY: sorted(ABILITY_CODES.values())},
            name="mountnav-live-keys",
        ) if abilities else None
        self.keyer = AbilityKeyer(self._write_key, key_hold_s) if abilities else None
        sleep(0.5)  # let udev/the compositor notice the new devices before use
        self._last_t: float | None = None
        self._leftover_x = 0.0
        self._leftover_y = 0.0
        # Diagnostics only (2026-08-21, "steering too slow to hit the angle
        # before passing cp") - lets a caller (live_control.py's periodic
        # status line) tell "commanded a big turn but few counts actually
        # went out" (tick rate too low, or a real in-game turn-rate cap)
        # apart from "commanded too small a turn" (gain too low) instead of
        # guessing which one it is.
        self.last_dt = 0.0
        self.last_injected = (0, 0)

    def _write_key(self, code: int, value: int) -> None:
        self._kb.write(ecodes.EV_KEY, code, value)
        self._kb.syn()

    def press_ability(self, name: str) -> bool:
        """Inject one ability key edge. `"none"`/unknown names are no-ops."""
        if self.keyer is None:
            # Loud, because the alternative is a controller that believes it is
            # pressing keys and a flight whose ability behaviour is silently
            # absent - indistinguishable from "the rule never fired".
            if name != "none" and name in ABILITY_CODES:
                raise RuntimeError(
                    f"asked to press {name!r} on an actuator built with "
                    f"abilities=False - it has no key device")
            return False
        return self.keyer.press(name)

    def service(self) -> None:
        """Release a held ability key once its hold has elapsed. `send()` calls
        this itself; a loop that presses without sending must call it per tick."""
        if self.keyer is not None:
            self.keyer.service()

    def send(self, action: Action) -> None:
        t = perf_counter()
        # Both of these run BEFORE the first-tick and no-motion early returns
        # below. A held key must still be released on a tick that commands no
        # motion, and an ability on the very first tick is a real press even
        # though there is no dt to steer with.
        if self.keyer is not None:
            self.keyer.service(t)
            if action.ability != "none":
                self.keyer.press(action.ability, t)
        if self._last_t is None:
            self._last_t = t
            return  # no dt yet on the very first tick - nothing to steer with
        dt = t - self._last_t
        self._last_t = t
        self.last_dt = dt

        dx, self._leftover_x = _rate_to_counts(action.dyaw, dt, self._leftover_x,
                                                self._counts_per_degree)
        dy, self._leftover_y = _rate_to_counts(action.dpitch, dt, self._leftover_y,
                                                self._counts_per_degree)
        self.last_injected = (dx, dy)
        if dx == 0 and dy == 0:
            return
        if dx:
            self._ui.write(ecodes.EV_REL, ecodes.REL_X, dx)
        if dy:
            self._ui.write(ecodes.EV_REL, ecodes.REL_Y, dy)
        self._ui.syn()

    def close(self) -> None:
        # Release before closing: a key still down at teardown would be stuck
        # in-game until the kernel tore the device down anyway, and relying on
        # that is not a design.
        try:
            if self.keyer is not None:
                self.keyer.release_now()
        finally:
            if self._kb is not None:
                self._kb.close()
            self._ui.close()
