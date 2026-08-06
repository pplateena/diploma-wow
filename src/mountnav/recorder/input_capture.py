"""Raw keyboard/mouse capture via evdev (PROJECT.md §6 Phase 1).

GNOME Wayland blocks system-wide input hooks by design (no keylogger API) —
the same class of restriction that ruled out `mss` for screen capture (see
PROJECT.md §7 V5). `evdev` reads `/dev/input/event*` directly, bypassing the
compositor entirely. Requires the recording user's account to be in the
`input` group (`sudo usermod -aG input $USER`, then re-login) — the device
nodes are `root:input`, not world-readable.

`dyaw`/`dpitch` are raw relative mouse-device counts accumulated since the
last `sample()`, *not* calibrated degrees — the mapping from WoW's mouselook
sensitivity setting to real degrees hasn't been measured yet (PROJECT.md §7
V7). Ability keys are edge-triggered (key-down only) and translated straight
to the semantic `Action.ability` name via `ABILITY_KEYS` — the raw key code
never enters the recorded dataset, so rebinding only requires updating this
table, not re-deriving anything downstream.

`mouse_left`/`mouse_right` are *hold state*, not edges: WoW interprets mouse
movement differently depending on which buttons are down (holding RMB turns
the character as you move the mouse; LMB alone only pans the camera), so
without this, `dyaw`/`dpitch` are ambiguous — the same raw delta can mean
"looked around" or "turned the character." Recorded from raw input on
purpose, not from a WoW API query — see project discussion 2026-08.

`keys_held` is every currently-held *keyboard* key (evdev names like
"KEY_W"), independent of `ability` — `ability` is the curated, edge-
triggered translation of the 4 mapped keys into a semantic name; `keys_held`
is the raw, complete hold-state snapshot of everything else too (movement
keys, modifiers, whatever), so nothing the player actually pressed is lost
just because it isn't a recognized dragonriding action. Mouse buttons are
excluded here (they're `mouse_left`/`mouse_right` already).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

import evdev
from evdev import ecodes

# User's current keybinds -> Action.ability literal (PROJECT.md §4). Update
# here, and only here, if the in-game bindings change.
ABILITY_KEYS: dict[int, str] = {
    ecodes.KEY_1: "surge",   # Surge Forward
    ecodes.KEY_2: "ascent",  # Skyward Ascent
    ecodes.KEY_3: "whirl",   # Whirling Surge ("booster")
    ecodes.KEY_4: "brake",   # vigor regen / brake ("regen")
}


def _key_name(code: int) -> str:
    name = ecodes.keys.get(code, f"KEY_{code}")
    return name[0] if isinstance(name, tuple) else name


@dataclass
class InputSample:
    dyaw: float               # raw REL_X counts since the previous sample()
    dpitch: float             # raw REL_Y counts since the previous sample()
    ability: str              # one ability key-down edge since the previous sample(), else "none"
    mouse_left: bool           # current hold state (not drained by sample())
    mouse_right: bool          # current hold state (not drained by sample())
    keys_held: tuple[str, ...]  # every keyboard key currently down (not drained)


class InputReader:
    """Background-thread reader over every readable keyboard/mouse device.

    `sample()` atomically drains accumulated mouse deltas and the pending
    ability edge, so each call reflects exactly the input since the previous
    call — no double counting, no silently dropped ability presses. Mouse
    button state is a level, not an edge, so it's read directly rather than
    drained: `sample()` always reports whatever is physically held *right
    now*, independent of how long ago it was pressed.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._dx = 0.0
        self._dy = 0.0
        self._pending_ability = "none"
        self._mouse_left = False
        self._mouse_right = False
        self._keys_held: set[str] = set()
        self._stop = threading.Event()
        self._devices: list[evdev.InputDevice] = []
        self._threads: list[threading.Thread] = []

        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
                caps = dev.capabilities()
            except OSError:
                continue  # not readable (permission, or vanished mid-scan)
            has_rel = ecodes.REL_X in caps.get(ecodes.EV_REL, [])
            has_key = ecodes.EV_KEY in caps
            if not (has_rel or has_key):
                dev.close()
                continue
            self._devices.append(dev)

        if not self._devices:
            raise RuntimeError(
                "no readable /dev/input devices found — is this account in "
                "the 'input' group? (sudo usermod -aG input $USER, then "
                "log out and back in)"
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
                    with self._lock:
                        if event.code == ecodes.REL_X:
                            self._dx += event.value
                        elif event.code == ecodes.REL_Y:
                            self._dy += event.value
                elif event.type == ecodes.EV_KEY and event.code == ecodes.BTN_LEFT:
                    with self._lock:
                        self._mouse_left = bool(event.value)
                elif event.type == ecodes.EV_KEY and event.code == ecodes.BTN_RIGHT:
                    with self._lock:
                        self._mouse_right = bool(event.value)
                elif event.type == ecodes.EV_KEY and event.value in (0, 1):  # up/down, not autorepeat
                    name = _key_name(event.code)
                    if name.startswith("KEY_"):  # exclude stray BTN_* (extra mouse buttons)
                        with self._lock:
                            if event.value == 1:
                                self._keys_held.add(name)
                            else:
                                self._keys_held.discard(name)
                    if event.value == 1:
                        ability = ABILITY_KEYS.get(event.code)
                        if ability is not None:
                            with self._lock:
                                self._pending_ability = ability
        except OSError:
            return  # device unplugged mid-recording; other devices keep going

    def sample(self) -> InputSample:
        with self._lock:
            dx, dy, ability = self._dx, self._dy, self._pending_ability
            self._dx = 0.0
            self._dy = 0.0
            self._pending_ability = "none"
            mouse_left, mouse_right = self._mouse_left, self._mouse_right
            keys_held = tuple(sorted(self._keys_held))
        return InputSample(dyaw=dx, dpitch=dy, ability=ability, keys_held=keys_held,
                            mouse_left=mouse_left, mouse_right=mouse_right)

    def close(self) -> None:
        self._stop.set()
        for dev in self._devices:
            try:
                dev.close()
            except OSError:
                pass
