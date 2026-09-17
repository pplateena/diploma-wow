"""Background input monitor for the live control loop (`scripts/
live_control.py`): the toggle-key down-edge that arms/disarms steering,
and RMB's real hold state (a sanity check, not a control - the user is
expected to hold RMB themselves throughout; without it, WoW only pans the
camera and dyaw/dpitch commands do nothing visible).

Same evdev device-discovery pattern as `mountnav.recorder.input_capture.
InputReader` (GNOME Wayland blocks system-wide input hooks by design;
evdev reads /dev/input/event* directly, bypassing the compositor - see
that module's docstring), stripped down to just the signals the live loop
needs - it never needs the full keys_held set.

**Mouse deltas (2026-08-24).** Originally excluded: while the policy is
steering, the human's mouse is not supposed to mean anything. That stopped
being true once takeover became a data-collection mechanism - fly under the
policy, grab the controls when it goes wrong, and the correction is exactly
the training signal a demonstration set cannot contain, because a human
demonstrating never visits the states a policy fails in. Until now a
takeover recorded `dyaw=0, dpitch=0`: the moment worth learning from was
the one moment thrown away.

Counts are accumulated per event and drained by `sample_motion()`, the same
contract as `InputReader.sample()` - and in the same units, **raw REL_X/
REL_Y counts**, because that is what the chunk-target math
(`policy.chunks`, `dyaw * DEG_PER_COUNT`) expects from a human action.
"""
from __future__ import annotations

import threading

import evdev
from evdev import ecodes


#: Ability keys the human uses, by the user's own account (2026-08-25):
#: 1 = speed-up, 2 / double-tapped space = gain altitude, 3 = major speed-up.
#: Pressed to recover a lost line, restart from the ground, or catch a
#: checkpoint quickly - there is no strategy behind them, which is precisely
#: why their RATE is informative: it counts moments the policy could not cope.
_ABILITY_KEYS = {
    ecodes.KEY_1: "1",
    ecodes.KEY_2: "2",
    ecodes.KEY_3: "3",
    ecodes.KEY_SPACE: "space",
}

#: `drain_presses` reports the DISPLAY key names above; `Action.ability` wants
#: the semantic name `recorder.input_capture.ABILITY_KEYS` defines. Kept as a
#: name->name map so a rebind stays a single-table edit, per that module's own
#: contract. Lives here, next to the table it translates, because every live
#: loop that records a human tick needs it and the chunked-policy loop (where
#: it started) drags torch in with it.
PRESS_ABILITY: dict[str, str] = {
    "1": "surge", "2": "ascent", "3": "whirl", "4": "brake",
}


def ability_name(presses: dict) -> str:
    """One ability name for a tick's `drain_presses` result, or "none".

    `Action.ability` is a single edge by construction, so when more than one
    fires in a tick the highest-count key wins and ties break by the
    ABILITY_KEYS order — deterministic rather than dict-insertion order.
    """
    hits = [(n, PRESS_ABILITY[k]) for k, n in (presses or {}).items()
            if k in PRESS_ABILITY and n]
    if not hits:
        return "none"
    order = list(PRESS_ABILITY.values())
    return max(hits, key=lambda h: (h[0], -order.index(h[1])))[1]


class LiveInputMonitor:
    def __init__(self, toggle_key_code: int = ecodes.KEY_F3, start_armed: bool = False) -> None:
        self._toggle_key_code = toggle_key_code
        self._lock = threading.Lock()
        self._armed = start_armed
        self._mouse_right = False
        self._mouse_left = False
        # Ability keys (2026-08-25). The policy never presses these, so every
        # press is the HUMAN intervening - which makes them a purer
        # intervention signal than takeover: a discrete deliberate act rather
        # than a continuous hold. Reported both as currently-held and as
        # edge-triggered press counts, because what matters is presses (space
        # is double-tapped for altitude, so holds would undercount).
        self._keys_held: set[str] = set()
        self._presses: dict[str, int] = {}
        self._dx = 0.0
        self._dy = 0.0
        self._stop = threading.Event()
        self._devices: list[evdev.InputDevice] = []
        self._threads: list[threading.Thread] = []

        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
                caps = dev.capabilities()
            except OSError:
                continue  # not readable (permission, or vanished mid-scan)
            # EV_REL as well as EV_KEY: a mouse carries both (which is how
            # BTN_RIGHT already worked), but a pointer exposing only motion
            # would otherwise be dropped and its takeover counts lost
            if ecodes.EV_KEY not in caps and ecodes.EV_REL not in caps:
                dev.close()
                continue
            self._devices.append(dev)

        if not self._devices:
            raise RuntimeError(
                "no readable /dev/input keyboard/mouse devices found - is this "
                "account in the 'input' group? (sudo usermod -aG input $USER, "
                "then log out and back in)"
            )

        for dev in self._devices:
            t = threading.Thread(target=self._run, args=(dev,), daemon=True)
            t.start()
            self._threads.append(t)

    def _run(self, dev: evdev.InputDevice) -> None:
        try:
            for event in dev.read_loop():
                if self._stop.is_set():
                    return
                if event.type == ecodes.EV_REL:
                    if event.code == ecodes.REL_X:
                        with self._lock:
                            self._dx += event.value
                    elif event.code == ecodes.REL_Y:
                        with self._lock:
                            self._dy += event.value
                    continue
                if event.type != ecodes.EV_KEY:
                    continue
                if event.code == self._toggle_key_code and event.value == 1:  # key-down edge only
                    with self._lock:
                        self._armed = not self._armed
                elif event.code == ecodes.BTN_RIGHT:
                    with self._lock:
                        self._mouse_right = bool(event.value)
                elif event.code in _ABILITY_KEYS:
                    name = _ABILITY_KEYS[event.code]
                    with self._lock:
                        if event.value == 1:            # key-down edge only
                            self._keys_held.add(name)
                            self._presses[name] = self._presses.get(name, 0) + 1
                        elif event.value == 0:
                            self._keys_held.discard(name)
                elif event.code == ecodes.BTN_LEFT:
                    # the takeover trigger (2026-08-24): held LMB suspends
                    # injection so the human can fly, while the policy keeps
                    # predicting - see `policy.live.run_policy_control`
                    with self._lock:
                        self._mouse_left = bool(event.value)
        except OSError:
            return  # device unplugged mid-run; other devices keep going

    @property
    def armed(self) -> bool:
        with self._lock:
            return self._armed

    def disarm(self) -> None:
        """Drop the arm latch.

        The UI builds ONE monitor when it connects and reuses it for every
        flight (`actuation.ui`), so `armed` survives a session: after a race
        ended the next Start inherited the previous flight's armed state and
        the policy took the stick with no key pressed (owner, 2026-09-16).
        Every live loop calls this before its first tick, so arming is always
        a deliberate press in THIS session.
        """
        with self._lock:
            self._armed = False

    @property
    def mouse_right(self) -> bool:
        with self._lock:
            return self._mouse_right

    @property
    def keys_held(self) -> tuple[str, ...]:
        """Ability keys currently down, e.g. ('1',) or ('space',)."""
        with self._lock:
            return tuple(sorted(self._keys_held))

    def drain_presses(self) -> dict[str, int]:
        """Key-down edges since the previous call, and reset.

        Edges, not holds: `space` is tapped repeatedly for altitude, so a
        held-state sample would count one long press where the human made
        five."""
        with self._lock:
            out, self._presses = self._presses, {}
            return out

    @property
    def mouse_left(self) -> bool:
        """Held left mouse button = the human is taking over."""
        with self._lock:
            return self._mouse_left

    def sample_motion(self) -> tuple[float, float]:
        """Raw REL_X/REL_Y counts since the previous call, and reset.

        Draining rather than peeking: every tick must account for exactly
        the motion that happened during it, so a tick that forgets to read
        would otherwise hand its counts to the next one and smear a
        correction across the tick after it."""
        with self._lock:
            dx, dy = self._dx, self._dy
            self._dx = self._dy = 0.0
        return dx, dy

    def close(self) -> None:
        self._stop.set()
        for dev in self._devices:
            try:
                dev.close()
            except OSError:
                pass
