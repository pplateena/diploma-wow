#!/usr/bin/env python3
"""Synthetic input calibration probe (PROJECT.md §7 V7, D8).

Validates that `evdev`/`uinput`-synthesized mouse input produces the same
in-game effect as real mouse input, and measures yaw counts-per-degree using
`facing` telemetry as ground truth. This is the project's first synthetic
input sent to the live game, ahead of Phase 7's actuator (PROJECT.md D5 says
no keystroke until then) — a deliberate, narrowly-scoped exception: V7's
degrees-per-count mapping isn't recoverable any other way for pitch (no
telemetry ground truth exists), and needs to be known before real
recording/training starts. See PROJECT.md D8 and docs/devlog.md for the
reasoning this was logged under.

SAFETY:
  - This creates a virtual mouse via /dev/uinput and holds the right mouse
    button while injecting relative movement — exactly what holding RMB and
    moving a real mouse does in WoW (turns the character). Focus the WoW
    window and stand somewhere open before it starts (not mid-flight near
    terrain) — there's a countdown to switch focus, same as scripts/record.py.
  - Don't touch your own mouse while it runs; the two input streams mix.
  - Movement is injected in small chunks with short sleeps between them, to
    look like a real mouse's report rate rather than one giant instant jump.

    python scripts/diagnostics/calibrate_input.py --dyaw-counts 1000
    python scripts/diagnostics/calibrate_input.py --dpitch-counts 500   # no telemetry
                                                              # ground truth
                                                              # for pitch -
                                                              # eyeball it
"""
from __future__ import annotations

import argparse
import sys
from time import perf_counter, sleep

import evdev
from evdev import ecodes

from mountnav import fields as F
from mountnav.capture.factory import make_grabber
from mountnav.telemetry.decoder import DecodedStrip, decode_strip

_CHUNK = 20          # counts per synthetic mouse "report"
_CHUNK_INTERVAL_S = 0.008   # ~125Hz, a common real-mouse polling rate
_SETTLE_S = 0.3      # let the game process the last movement before re-reading


def make_virtual_mouse() -> evdev.UInput:
    caps = {
        ecodes.EV_KEY: [ecodes.BTN_LEFT, ecodes.BTN_RIGHT],
        ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y],
    }
    ui = evdev.UInput(caps, name="mountnav-calibration-mouse")
    sleep(0.5)  # give udev/the compositor a moment to notice the new device
    return ui


def inject_relative_move(ui: evdev.UInput, dx: int, dy: int,
                          chunk: int = _CHUNK, chunk_interval_s: float = _CHUNK_INTERVAL_S) -> None:
    """Break a total (dx, dy) into small chunks sent at a realistic rate,
    rather than one instantaneous jump. `chunk`/`chunk_interval_s` control
    how fast the burst is delivered - vary them to test whether WoW's mouse
    acceleration (if enabled) makes counts-per-degree rate-dependent rather
    than a fixed constant (PROJECT.md §7 V7)."""
    steps = max(abs(dx), abs(dy), 1) // chunk + 1
    remaining_x, remaining_y = dx, dy
    for i in range(steps):
        step_x = remaining_x // (steps - i) if steps - i > 0 else 0
        step_y = remaining_y // (steps - i) if steps - i > 0 else 0
        if step_x:
            ui.write(ecodes.EV_REL, ecodes.REL_X, step_x)
        if step_y:
            ui.write(ecodes.EV_REL, ecodes.REL_Y, step_y)
        ui.syn()
        remaining_x -= step_x
        remaining_y -= step_y
        sleep(chunk_interval_s)


def hold_rmb(ui: evdev.UInput, down: bool) -> None:
    ui.write(ecodes.EV_KEY, ecodes.BTN_RIGHT, 1 if down else 0)
    ui.syn()


def read_telemetry(grabber, timeout_s: float = 2.0) -> DecodedStrip | None:
    """Grab+decode until a fresh, successfully-decoded frame is seen."""
    t_end = perf_counter() + timeout_s
    last_t = None
    while perf_counter() < t_end:
        frame, t = grabber.grab()
        if t != last_t:
            last_t = t
            result = decode_strip(frame)
            if result is not None:
                return result
        sleep(0.005)
    return None


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dyaw-counts", type=int, default=0,
                     help="REL_X counts to inject (signed; measured against facing telemetry)")
    ap.add_argument("--dpitch-counts", type=int, default=0,
                     help="REL_Y counts to inject (signed; no telemetry ground truth exists)")
    ap.add_argument("--chunk-counts", type=int, default=_CHUNK,
                     help="counts per synthetic mouse report (smaller = smoother burst)")
    ap.add_argument("--chunk-interval-ms", type=float, default=_CHUNK_INTERVAL_S * 1000,
                     help="ms between reports - lower = faster/more concentrated burst "
                          "delivering the same total count. Vary this across runs to check "
                          "whether the game applies mouse acceleration (§7 V7): if "
                          "degrees/count changes with speed, it does.")
    ap.add_argument("--backend", choices=["portal", "mss"], default="portal")
    args = ap.parse_args()

    if args.dyaw_counts == 0 and args.dpitch_counts == 0:
        sys.exit("nothing to do: pass --dyaw-counts and/or --dpitch-counts")

    grabber = make_grabber(args.backend, None)
    ui = make_virtual_mouse()

    print("switch to WoW now, stand somewhere open - starting in 3s ...")
    sleep(3)

    try:
        before = read_telemetry(grabber)
        if before is None:
            sys.exit("could not decode telemetry before the test - is the strip visible?")

        hold_rmb(ui, True)
        sleep(0.05)
        inject_relative_move(ui, args.dyaw_counts, args.dpitch_counts,
                              chunk=args.chunk_counts,
                              chunk_interval_s=args.chunk_interval_ms / 1000)
        sleep(_SETTLE_S)
        hold_rmb(ui, False)

        after = read_telemetry(grabber)
        if after is None:
            sys.exit("could not decode telemetry after the test")
    finally:
        hold_rmb(ui, False)  # never leave RMB stuck down
        ui.close()
        grabber.close()

    burst_ms = (max(abs(args.dyaw_counts), abs(args.dpitch_counts), 1) // args.chunk_counts + 1) \
        * args.chunk_interval_ms
    print(f"\ninjection: {args.chunk_counts} counts/report every {args.chunk_interval_ms:.1f}ms "
          f"(~{burst_ms:.0f}ms burst)")
    print(f"facing before: {before.telem.facing:.2f}°   after: {after.telem.facing:.2f}°")

    if args.dyaw_counts:
        # shortest signed angular difference, handling the 0/360 wrap
        delta = (after.telem.facing - before.telem.facing + 180) % 360 - 180
        print(f"dyaw:   injected {args.dyaw_counts:+d} counts -> {delta:+.2f}° turned")
        if abs(delta) > 0.01:
            print(f"        {args.dyaw_counts / delta:.2f} counts/degree "
                  f"({delta / args.dyaw_counts:.4f} degrees/count)")
        else:
            print("        facing didn't change - is RMB actually turning the character "
                  "(not just panning the camera), and was the game window focused?")

    if args.dpitch_counts:
        print(f"dpitch: injected {args.dpitch_counts:+d} counts - no telemetry ground truth "
              "for pitch (GetUnitPitch unavailable, PROJECT.md §3.1); observe/record the "
              "camera manually to estimate degrees/count")


if __name__ == "__main__":
    main()