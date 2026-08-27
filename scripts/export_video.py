"""Render an mp4 from a recorded episode — no screen recorder needed.

Recording a live run with OBS while the portal grabber is also capturing means
two consumers on one Mutter ScreenCast source, and the observed result is
frames alternating with stale ones (2026-08-25). Nothing in `portal_grab` can
fix that: it already copies out of the mapped buffer before unmapping and runs
`max-buffers=1 drop=true`, so it never holds a PipeWire buffer.

It is also unnecessary. Every frame the policy saw is already in `frames.bin`,
so the video can be rendered from the episode afterwards — which is strictly
better evidence than a screen recording, because it shows exactly the pixels
the model was given rather than whatever the compositor happened to present.

    .venv/bin/python -u scripts/export_video.py ev3_gateany_vakthros
    .venv/bin/python -u scripts/export_video.py ep --overlay --out demo.mp4

`--overlay` draws the commanded yaw/pitch, who was flying, and the running
ability count from the policy sidecar. Frame rate is measured from the tick
timestamps rather than assumed.

On a COMPACTED episode the frames are the kept takeover segments only, so the
video jumps at each cut; the overlay marks those boundaries.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from mountnav.recorder.writer import read_episode


def _sidecar(ep: Path) -> dict[int, dict]:
    for name in ("policy.jsonl", "ticks_policy.jsonl"):
        f = ep / name
        if f.exists():
            return {r["seq"]: r for r in map(json.loads, f.open())}
    return {}


def _measured_fps(ticks) -> float:
    t = np.array([tk.t_tick for tk in ticks], dtype=float)
    if len(t) < 2:
        return 30.0
    dt = np.diff(t)
    dt = dt[(dt > 0) & (dt < 1.0)]          # ignore compaction cuts
    return float(1.0 / np.median(dt)) if len(dt) else 30.0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episode")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--overlay", action="store_true",
                    help="draw commanded yaw/pitch, controller and ability count")
    ap.add_argument("--fps", type=float, default=0.0,
                    help="override; 0 (default) measures it from tick timestamps")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--max-frames", type=int, default=0)
    args = ap.parse_args()

    ep = Path(args.episode)
    if not ep.exists():
        ep = args.episodes_root / args.episode
    manifest, frames, ticks = read_episode(ep)
    side = _sidecar(ep)
    fps = args.fps or _measured_fps(ticks)

    n = len(ticks) if not args.max_frames else min(args.max_frames, len(ticks))
    h, w = frames.shape[1:3]
    ow, oh = int(w * args.scale), int(h * args.scale)
    out = args.out or ep / f"{ep.name}.mp4"

    writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (ow, oh))
    if not writer.isOpened():
        raise SystemExit(f"could not open video writer for {out}")

    model = Path(manifest.get("policy_weights", "")).stem or manifest.get("kind", "?")
    abil = 0
    prev_t = None
    try:
        for i in range(n):
            img = np.asarray(frames[i])
            bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)       # frames are RGB
            if args.scale != 1.0:
                bgr = cv2.resize(bgr, (ow, oh), interpolation=cv2.INTER_AREA)

            if args.overlay:
                tk = ticks[i]
                row = side.get(tk.seq, {})
                cmd = row.get("commanded_deg_s") or [0.0, 0.0]
                human = bool(row.get("takeover")) or (
                    tk.action is not None and tk.action.source == "human")
                abil += sum(int(v) for v in (row.get("ability_presses") or {}).values())
                cut = prev_t is not None and (tk.t_tick - prev_t) > 1.0
                prev_t = tk.t_tick

                lines = [f"{model}   frame {i}/{n}",
                         f"yaw {cmd[0]:+7.1f}  pitch {cmd[1]:+7.1f} deg/s",
                         f"{'HUMAN' if human else 'policy'}   abilities {abil}"]
                if cut:
                    lines.append("--- compaction cut ---")
                colour = (0, 165, 255) if human else (0, 255, 0)
                for k, text in enumerate(lines):
                    y = 28 + k * 26
                    cv2.putText(bgr, text, (14, y), cv2.FONT_HERSHEY_SIMPLEX,
                                0.6, (0, 0, 0), 4, cv2.LINE_AA)
                    cv2.putText(bgr, text, (14, y), cv2.FONT_HERSHEY_SIMPLEX,
                                0.6, colour, 1, cv2.LINE_AA)
            writer.write(bgr)
            if i % 500 == 0:
                print(f"  {i}/{n}", flush=True)
    finally:
        writer.release()

    size_mb = out.stat().st_size / 1e6 if out.exists() else 0.0
    print(f"{ep.name}: {n} frames @ {fps:.1f} fps -> {out}  ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
