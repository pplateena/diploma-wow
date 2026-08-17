#!/usr/bin/env python3
"""Empirical capture test (PROJECT.md §7 V5).

Run with the game visible. Reports sustained *new-frame* rate and interval
jitter (the number that matters for the 60 Hz control loop), detects
black/uniform frames (backend cannot see the window), and optionally decodes
the telemetry strip from every frame.

Default backend is `portal` (PipeWire via xdg-desktop-portal) — required on
GNOME Wayland, where `mss`'s X11 grab returns black frames (confirmed on this
machine; GNOME 49 also removed the Xorg session entirely, so there is no
X11 fallback here). `--backend mss` is kept for other machines/sessions.

    python scripts/diagnostics/capture_probe.py --seconds 10 --decode --save probe.png
    python scripts/diagnostics/capture_probe.py --backend mss --region 1920,0,1920,1080
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import tempfile
from time import perf_counter, sleep

import numpy as np

from mountnav.capture.factory import make_grabber
from mountnav.telemetry.decoder import decode_strip


def parse_region(s: str) -> tuple[int, int, int, int]:
    left, top, width, height = (int(v) for v in s.split(","))
    return left, top, width, height


def main() -> None:
    sleep(3)
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--backend", choices=["portal", "mss"], default="portal")
    ap.add_argument("--region", type=parse_region, default=None,
                    metavar="LEFT,TOP,WIDTH,HEIGHT",
                    help="mss only: capture region (default: full primary monitor)")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--decode", action="store_true",
                    help="attempt telemetry strip decode on every new frame")
    ap.add_argument("--save", metavar="PNG",
                    help="save the first captured frame for inspection")
    ap.add_argument("--video", metavar="MP4",
                    help="write every distinct captured frame to a video file, "
                         "encoded at the measured real capture rate")
    ap.add_argument("--video-fps", type=float, default=None,
                    help="override the video's playback fps instead of auto-detecting "
                         "it from measured frame intervals (e.g. for a deliberate "
                         "slow-motion/fast-motion debug clip)")
    args = ap.parse_args()

    grabber = make_grabber(args.backend, args.region)
    print(f"capturing via {args.backend} for {args.seconds:.0f}s ...")

    # Frames are written raw to a scratch file during capture, and only encoded
    # into the final video afterward, once the *real* capture fps is known —
    # writing at a guessed fps produces a video that plays at the wrong speed
    # (a fixed 30fps default against ~48fps real capture played 1.6x too slow).
    raw_path = None
    raw_file = None
    frame_shape = None

    since_capture_ms: list[float] = []
    frame_intervals_ms: list[float] = []
    decode_ms: list[float] = []
    decode_ok = decode_fail = 0
    last_decoded = None
    uniform_frames = 0
    first_frame = None
    last_t = None
    n_frames = 0

    t_end = perf_counter() + args.seconds
    while perf_counter() < t_end:
        frame, t = grabber.grab()
        since_capture_ms.append((perf_counter() - t) * 1e3)

        if t == last_t:
            sleep(0.001)   # portal: no new frame yet, don't busy-spin
            continue
        if last_t is not None:
            frame_intervals_ms.append((t - last_t) * 1e3)
        last_t = t
        n_frames += 1

        if first_frame is None:
            first_frame = frame
            frame_shape = frame.shape

        if args.video and raw_file is None:
            raw_file = tempfile.NamedTemporaryFile(suffix=".rawframes", delete=False)
            raw_path = raw_file.name
        if raw_file is not None:
            import cv2

            raw_file.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR).tobytes())

        # uniform frame = backend sees nothing (black screen)
        if frame[::16, ::16].std() < 1.0:
            uniform_frames += 1

        if args.decode:
            t_dec = perf_counter()
            result = decode_strip(frame)
            dt_ms = (perf_counter() - t_dec) * 1e3
            decode_ms.append(dt_ms)
            if result is None:
                decode_fail += 1
            else:
                decode_ok += 1
                last_decoded = (result, dt_ms)

    caps_str = getattr(grabber, "negotiated_caps", lambda: None)()
    grabber.close()
    if raw_file is not None:
        raw_file.close()

    if n_frames == 0:
        sys.exit("no frames captured")

    since_capture_ms.sort()
    n = len(since_capture_ms)
    print(f"\ndistinct frames: {n_frames}  ({n_frames / args.seconds:.1f} fps sustained)")
    if frame_intervals_ms:
        fi = sorted(frame_intervals_ms)
        m = len(fi)
        print(f"frame interval ms: mean {statistics.fmean(fi):.2f}  "
              f"p50 {fi[m // 2]:.2f}  p95 {fi[int(m * 0.95)]:.2f}  max {fi[-1]:.2f}")
    print(f"since-capture ms (poll staleness): mean {statistics.fmean(since_capture_ms):.2f}  "
          f"p50 {since_capture_ms[n // 2]:.2f}  p95 {since_capture_ms[int(n * 0.95)]:.2f}")
    if uniform_frames:
        print(f"WARNING: {uniform_frames}/{n_frames} frames were uniform — "
              "the backend likely cannot see the game window")
    if caps_str:
        print(f"negotiated caps: {caps_str}")
    if args.decode:
        print(f"decode: {decode_ok} ok, {decode_fail} failed "
              f"({decode_fail / n_frames:.1%} of frames)")
        if decode_ms:
            dm = sorted(decode_ms)
            m = len(dm)
            budget_ok = dm[int(m * 0.95)] < 5.0
            print(f"decode time ms: mean {statistics.fmean(dm):.2f}  "
                  f"p50 {dm[m // 2]:.2f}  p95 {dm[int(m * 0.95)]:.2f}  max {dm[-1]:.2f}  "
                  f"[{'OK' if budget_ok else 'OVER'} vs <5ms/frame exit criterion]")
        if last_decoded:
            result, dec_ms = last_decoded
            print(f"last decode ({dec_ms:.2f} ms): seq={result.seq} {result.telem}")
    if args.save and first_frame is not None:
        from PIL import Image

        Image.fromarray(first_frame).save(args.save)
        print(f"saved first frame to {args.save}")

    if raw_file is not None:
        _encode_video(args.video, raw_path, frame_shape, n_frames,
                      args.video_fps, frame_intervals_ms)


def _encode_video(out_path: str, raw_path: str, frame_shape: tuple,
                   n_frames: int, fps_override: float | None,
                   frame_intervals_ms: list[float]) -> None:
    """Encode the scratch raw-frame file, using the MEASURED capture rate
    unless the caller explicitly overrode it — a fixed guessed fps here is
    exactly what produced slow-motion playback previously."""
    import cv2

    if fps_override is not None:
        fps = fps_override
    elif frame_intervals_ms:
        fps = 1000.0 / statistics.fmean(frame_intervals_ms)
    else:
        fps = 30.0   # single-frame video; fps is meaningless, pick anything
        print("WARNING: only one frame captured, cannot measure real fps; "
              f"video encoded at a placeholder {fps} fps")

    h, w = frame_shape[:2]
    frame_nbytes = h * w * 3
    writer = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    if not writer.isOpened():
        os.remove(raw_path)
        sys.exit(f"could not open video writer for {out_path}")

    with open(raw_path, "rb") as f:
        for _ in range(n_frames):
            chunk = f.read(frame_nbytes)
            if len(chunk) < frame_nbytes:
                break
            frame = np.frombuffer(chunk, dtype=np.uint8).reshape(h, w, 3)
            writer.write(frame)
    writer.release()
    os.remove(raw_path)
    print(f"wrote video to {out_path} at measured {fps:.1f} fps ({n_frames} frames)")


if __name__ == "__main__":
    main()
