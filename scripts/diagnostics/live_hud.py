#!/usr/bin/env python3
"""Live external HUD — decodes the telemetry strip from the captured frame in
real time and shows it in its own window, so it can be eyeballed side by side
against the addon's own in-game debug HUD (bottom-left of the game window,
outside the capture crop — PROJECT.md §3.3). This is the empirical check
behind Phase 0's exit criterion: "decoded position/facing/speed matching the
debug HUD to within quantization error" (PROJECT.md §6).

Keep the game visible on screen the whole time this runs — capture only
delivers new frames while the captured window/monitor is actually being
redrawn (PROJECT.md §7 V5); switching away or fully occluding it stalls this
window too, which is shown as STALE rather than silently freezing.

    python scripts/diagnostics/live_hud.py
    python scripts/diagnostics/live_hud.py --backend mss --region 1920,0,1920,1080
"""
from __future__ import annotations

import argparse
import tkinter as tk
from time import perf_counter

from mountnav.capture.factory import make_grabber
from mountnav.telemetry.decoder import DecodedStrip, decode_strip

_FG_OK = "#39ff6a"
_FG_STALE = "#ffb020"
_FG_FAIL = "#ff4040"
_BG = "#101014"
_STALE_AFTER_S = 1.0
_FPS_WINDOW_S = 2.0


class LiveHud:
    def __init__(self, grabber, poll_ms: int = 50) -> None:
        self.grabber = grabber
        self.poll_ms = poll_ms

        self.last_t: float | None = None
        self.last_new_frame_at = perf_counter()
        self.recent_frame_times: list[float] = []
        self.last_result: DecodedStrip | None = None
        self.decode_ok = 0
        self.decode_fail = 0

        self.root = tk.Tk()
        self.root.title("MountNav — live decoded telemetry")
        self.root.configure(bg=_BG)
        self.root.geometry("560x260")
        self.root.attributes("-topmost", True)
        self.label = tk.Label(
            self.root, text="waiting for first frame ...", font=("monospace", 13),
            fg=_FG_OK, bg=_BG, justify="left", anchor="nw", padx=14, pady=12,
        )
        self.label.pack(fill="both", expand=True)
        self.root.after(self.poll_ms, self._tick)

    def _tick(self) -> None:
        now = perf_counter()
        try:
            frame, t = self.grabber.grab()
        except Exception as exc:  # noqa: BLE001 - keep the UI loop alive, show the error
            self._draw(f"grab() failed:\n{exc}", _FG_FAIL)
            self.root.after(self.poll_ms, self._tick)
            return

        if t != self.last_t:
            self.last_t = t
            self.last_new_frame_at = now
            self.recent_frame_times.append(now)
            self.recent_frame_times = [
                ft for ft in self.recent_frame_times if now - ft < _FPS_WINDOW_S
            ]
            result = decode_strip(frame)
            if result is None:
                self.decode_fail += 1
            else:
                self.decode_ok += 1
                self.last_result = result

        self._redraw(now)
        self.root.after(self.poll_ms, self._tick)

    def _redraw(self, now: float) -> None:
        stale_for = now - self.last_new_frame_at
        stale = stale_for > _STALE_AFTER_S

        if self.last_t is None:
            self._draw("waiting for first frame ...", _FG_OK)
            return

        fps = len(self.recent_frame_times) / _FPS_WINDOW_S

        if self.last_result is None:
            body = "no telemetry strip decoded yet —\ncheck the addon is loaded and " \
                   "MAGIC is inside the capture region"
            color = _FG_FAIL
        else:
            t = self.last_result.telem
            body = (
                f"seq={self.last_result.seq}\n"
                f"x {t.x:10.2f}   y {t.y:10.2f}\n"
                f"facing {t.facing:6.1f}°\n"
                f"glide {t.glide_speed:6.2f}   ground {t.ground_speed:6.2f}\n"
                f"charges {t.charges:.2f}\n"
                f"gliding={t.is_gliding} canGlide={t.can_glide} "
                f"flying={t.is_flying} falling={t.is_falling}\n"
                f"inRace={t.in_race} raceTime={t.race_time:.2f} ring={t.ring_index}"
            )
            color = _FG_OK

        header = f"MountNav live decode   ~{fps:.1f} fps   " \
                 f"decode: {self.decode_ok} ok, {self.decode_fail} failed"
        text = f"{header}\n\n{body}"
        if stale:
            text += f"\n\n[STALE — no new frame for {stale_for:.1f}s. " \
                    "Is the captured window/monitor visible on screen?]"
            color = _FG_STALE
        self._draw(text, color)

    def _draw(self, text: str, color: str) -> None:
        self.label.configure(text=text, fg=color)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--backend", choices=["portal", "mss"], default="portal")
    ap.add_argument("--region", default=None, metavar="LEFT,TOP,WIDTH,HEIGHT",
                     help="mss only: capture region (default: full primary monitor)")
    ap.add_argument("--poll-ms", type=int, default=50,
                     help="UI poll interval; decode only runs on genuinely new frames")
    args = ap.parse_args()

    region = None
    if args.region:
        region = tuple(int(v) for v in args.region.split(","))

    grabber = make_grabber(args.backend, region)
    hud = LiveHud(grabber, poll_ms=args.poll_ms)
    try:
        hud.run()
    finally:
        grabber.close()


if __name__ == "__main__":
    main()
