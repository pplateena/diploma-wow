"""Background input monitor for the live control loop (`scripts/
live_control.py`): the toggle-key down-edge that arms/disarms steering,
and RMB's real hold state (a sanity check, not a control - the user is
expected to hold RMB themselves throughout; without it, WoW only pans the
camera and dyaw/dpitch commands do nothing visible).

Same evdev device-discovery pattern as `mountnav.recorder.input_capture.
InputReader` (GNOME Wayland blocks system-wide input hooks by design;
evdev reads /dev/input/event* directly, bypassing the compositor - see
that module's docstring), stripped down to just these two signals since
the live loop doesn't need mouse deltas or the full keys_held set.
"""
from __future__ import annotations

import threading

import evdev
from evdev import ecodes


class LiveInputMonitor:
    def __init__(self, toggle_key_code: int = ecodes.KEY_F3, start_armed: bool = False) -> None:
        self._toggle_key_code = toggle_key_code
        self._lock = threading.Lock()
        self._armed = start_armed
        self._mouse_right = False
        self._stop = threading.Event()
        self._devices: list[evdev.InputDevice] = []
        self._threads: list[threading.Thread] = []

        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
                caps = dev.capabilities()
            except OSError:
                continue  # not readable (permission, or vanished mid-scan)
            if ecodes.EV_KEY not in caps:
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
                if event.type != ecodes.EV_KEY:
                    continue
                if event.code == self._toggle_key_code and event.value == 1:  # key-down edge only
                    with self._lock:
                        self._armed = not self._armed
                elif event.code == ecodes.BTN_RIGHT:
                    with self._lock:
                        self._mouse_right = bool(event.value)
        except OSError:
            return  # device unplugged mid-run; other devices keep going

    @property
    def armed(self) -> bool:
        with self._lock:
            return self._armed

    @property
    def mouse_right(self) -> bool:
        with self._lock:
            return self._mouse_right

    def close(self) -> None:
        self._stop.set()
        for dev in self._devices:
            try:
                dev.close()
            except OSError:
                pass
