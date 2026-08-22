"""Real live actuator (PROJECT.md D5/D8, first live test of the trained
head - docs/devlog.md 2026-08-21+): converts `Action.dyaw`/`dpitch`
(deg/s) into synthetic relative mouse motion via a virtual `evdev` device,
same mechanism `scripts/diagnostics/calibrate_input.py` already validated
against the live game (Wine/Proton, GNOME Wayland - see that module's
docstring for why `evdev.UInput` is the right tool here and the Warden/
detection-risk discussion this was weighed against).

Deliberately only ever *writes* `REL_X`/`REL_Y` events - never touches any
mouse button, even though the virtual device also *declares* BTN_LEFT/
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

from mountnav.schemas import Action

DEG_PER_COUNT = 0.1253
COUNTS_PER_DEGREE = 1.0 / DEG_PER_COUNT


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

    def __init__(self, counts_per_degree: float = COUNTS_PER_DEGREE) -> None:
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
        sleep(0.5)  # let udev/the compositor notice the new device before use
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

    def send(self, action: Action) -> None:
        t = perf_counter()
        if self._last_t is None:
            self._last_t = t
            return  # no dt yet on the very first tick - nothing to inject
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
        self._ui.close()
