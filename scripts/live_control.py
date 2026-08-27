#!/usr/bin/env python3
"""Live steering from a trained detector: first real in-game test (PROJECT.md
§6 Phase 7, brought forward early at the user's request once the trained
head was judged "plausible" - docs/devlog.md 2026-08-21).

Wires together the same pieces `scripts/replay.py`/`label_view.py` use
offline - Grabber -> Detector -> Tracker -> PurePursuit - but against a
live capture instead of a recorded episode, and a real actuator
(`mountnav.actuation.uinput_actuator.UInputActuator`) instead of
LoggingActuator. `--detector`/`--weights` pick which perception model
runs, via `mountnav.viewer.detector_config.build_detector` - the exact
same builder `label_view.py`'s detector panel uses, so switching models
here is the same choice as switching them there (see `data/models/` for
every trained checkpoint so far - `dino_linear_full.pt`/`dino_mlp_full.pt`
for `--detector trained`, `yolo_nano_full.pt`/`yolo_small_full.pt` for
`--detector yolo`, 2026-08-21 supervisor-requested comparison). Pass
`--fallback-detector`/`--fallback-weights` to try a second detector each
tick only when the primary finds nothing (`mountnav.perception.fallback.
FallbackDetector`) - e.g. YOLO first (precise, lower recall on hard
frames) falling back to the trained head (worse position/size, catches
more hard cases). Only ever injects relative mouse motion (REL_X/REL_Y) -
never touches any button.
The user manages mount speed/abilities and holds RMB themselves throughout
(steering is fully on the model; RMB is what makes WoW treat mouse motion
as turning the character rather than just panning the camera) -
`LiveInputMonitor` sanity-checks that RMB is actually detected as held
while armed and warns (doesn't block) if not.

Armed/disarmed via a toggle key (default F3, `--toggle-key`) - starts
DISARMED. While disarmed the loop still runs end-to-end (capture, detect,
track, steer) so nothing needs to "warm up" when you arm it, but every
injected delta is forced to zero.

By default (`mountnav.actuation.live_session.run_live_control`'s
`steer_on_fresh_detection_only=True`) only a fresh, same-tick detection
ever produces a steering command - the tracker's extrapolated/stale
targets are still computed and recorded, but not acted on. Pass
`--extrapolate-steering` to restore the old always-steer-from-extrapolation
behavior. See that function's docstring for why this changed.

Simplified vs. PROJECT.md's Phase 7 async design (D2): this is one
synchronous per-frame loop (capture -> detect -> track -> steer -> inject),
not two real threads. D2's async design exists specifically to keep a slow
detector (the original CPU DINOv2 path, ~900-1100ms/frame) from blocking a
live loop - the trained head runs in ~10ms on this machine's GPU
(docs/devlog.md, 2026-08-08), so that concern doesn't apply yet. Revisit
if real testing shows tick rate is actually a problem.

SAFETY:
  - Starts disarmed. Nothing is injected until the toggle key is pressed
    once; press it again to disarm instantly.
  - Only ever sends relative mouse motion - never touches any button, so
    it can't leave RMB "stuck" down independent of what you're physically
    holding.
  - Pitch sign (--pitch-sign) is NOT empirically verified the way yaw is -
    PROJECT.md §7 V7 only confirmed yaw against `facing` telemetry; pitch
    has no telemetry ground truth (`GetUnitPitch` removed client-side in
    7.1) and the default sign is a geometric assumption (un-inverted
    mouse), not a measurement. If the camera pitches the wrong way, hit
    the toggle key immediately and re-run with --pitch-sign -1.
  - Test in a safe, open area first, well clear of terrain, before trying
    it mid-race. Keep a hand near the toggle key.

Usage:
    python scripts/live_control.py --detector trained --weights data/models/mvp/dino_mlp_full.pt
    python scripts/live_control.py --detector yolo --weights data/models/mvp/yolo_nano_full.pt
    python scripts/live_control.py --detector yolo --weights data/models/mvp/yolo_nano_full.pt \\
        --dry-run
    python scripts/live_control.py --detector trained --weights data/models/mvp/dino_mlp_full.pt \\
        --record-dir data/episodes/live1
    python scripts/live_control.py --detector yolo --weights data/models/mvp/yolo_nano_full.pt \\
        --fallback-detector trained --fallback-weights data/models/mvp/dino_mlp_full.pt
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from evdev import ecodes

from mountnav.actuation.live_input import LiveInputMonitor
from mountnav.actuation.live_session import run_live_control
from mountnav.actuation.logging import LoggingActuator
from mountnav.actuation.uinput_actuator import COUNTS_PER_DEGREE, UInputActuator
from mountnav.capture.factory import make_grabber
from mountnav.perception.fallback import FallbackDetector
from mountnav.perception.trained_head import (
    DEFAULT_REGION_THRESHOLD as HEAD_DEFAULT_REGION_THRESHOLD,
    DEFAULT_SCORE_THRESHOLD as HEAD_DEFAULT_SCORE_THRESHOLD,
    DEFAULT_SIZE_THRESHOLD as HEAD_DEFAULT_SIZE_THRESHOLD,
)
from mountnav.perception.yolo_head import DEFAULT_CONF_THRESHOLD as YOLO_DEFAULT_CONF_THRESHOLD
from mountnav.planning.pursuit import PurePursuit
from mountnav.recorder.session import addon_version, git_sha
from mountnav.tracking.tracker import Tracker
from mountnav.viewer.detector_config import build_detector


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--detector", choices=["trained", "yolo"], default="trained",
                     help="perception model kind - 'trained' for the DINOv2+trained-head "
                          "detector (scripts/train_dino_head.py output), 'yolo' for a "
                          "scripts/train_yolo.py checkpoint - see data/models/ for what's "
                          "been trained so far")
    ap.add_argument("--weights", type=Path, required=True,
                     help="model weights matching --detector - a DINO head .pt or a YOLO "
                          "best.pt")
    ap.add_argument("--head-score-threshold", type=float, default=HEAD_DEFAULT_SCORE_THRESHOLD,
                     help="--detector trained only")
    ap.add_argument("--head-region-threshold", type=float, default=HEAD_DEFAULT_REGION_THRESHOLD,
                     help="--detector trained only")
    ap.add_argument("--head-size-threshold", type=float, default=HEAD_DEFAULT_SIZE_THRESHOLD,
                     help="--detector trained only")
    ap.add_argument("--yolo-conf-threshold", type=float, default=YOLO_DEFAULT_CONF_THRESHOLD,
                     help="--detector yolo only")
    ap.add_argument("--fallback-detector", choices=["trained", "yolo"], default=None,
                     help="2026-08-21 user request: run --detector first each tick, and only "
                          "if it finds nothing, try this second detector instead (mountnav."
                          "perception.fallback.FallbackDetector) - e.g. YOLO as --detector "
                          "(precise but lower recall on hard frames) falling back to the "
                          "trained head (worse position/size, catches more hard cases). Omit "
                          "for a single detector, the old behavior.")
    ap.add_argument("--fallback-weights", type=Path, default=None,
                     help="required if --fallback-detector is given")
    ap.add_argument("--fallback-head-score-threshold", type=float,
                     default=HEAD_DEFAULT_SCORE_THRESHOLD, help="--fallback-detector trained only")
    ap.add_argument("--fallback-head-region-threshold", type=float,
                     default=HEAD_DEFAULT_REGION_THRESHOLD, help="--fallback-detector trained only")
    ap.add_argument("--fallback-head-size-threshold", type=float,
                     default=HEAD_DEFAULT_SIZE_THRESHOLD, help="--fallback-detector trained only")
    ap.add_argument("--fallback-yolo-conf-threshold", type=float,
                     default=YOLO_DEFAULT_CONF_THRESHOLD, help="--fallback-detector yolo only")
    ap.add_argument("--backend", choices=["portal", "mss"], default="portal")
    ap.add_argument("--k-p", type=float, default=200.0,
                     help="PurePursuit proportional gain. Live-control-only default, raised "
                          "3x from PurePursuit's own class default (30.0, still the offline-"
                          "scoring baseline replay.py uses against real human runs, "
                          "deliberately not touched) - 2026-08-21 live test: correct steering "
                          "direction but too slow to reach the required angle before passing "
                          "the checkpoint. Still an untuned first guess, not a measured "
                          "value - keep raising if it's still too slow, watch for oscillation/"
                          "overshoot as the sign you've gone too far, and check the periodic "
                          "status line to see whether tick rate is the real bottleneck instead")
    ap.add_argument("--k-lead", type=float, default=3.0, help="PurePursuit lead gain")
    ap.add_argument("--status-interval-s", type=float, default=1.0,
                     help="print a diagnostic status line (tick rate, commanded vs. actually "
                          "injected counts) at this interval - 0 disables it")
    ap.add_argument("--pitch-sign", type=float, choices=[1.0, -1.0], default=1.0,
                     help="flip if the camera pitches the wrong way - see module docstring")
    ap.add_argument("--extrapolate-steering", action="store_true",
                     help="steer from the tracker's extrapolated/stale target too, not just a "
                          "fresh same-tick detection (the old default behavior). Off by default "
                          "(2026-08-21) after a recorded session showed one noisy detection's "
                          "frozen, undecayed extrapolated rate commanding a ~650ms/~210deg/s "
                          "spin with nothing actually detected, followed by a dismount - with "
                          "this off, every tick without a fresh detection commands zero, "
                          "trading gap-bridging for an honest read on detector quality alone")
    ap.add_argument("--counts-per-degree", type=float, default=COUNTS_PER_DEGREE,
                     help="re-measure with scripts/diagnostics/calibrate_input.py if the "
                          "in-game mouse sensitivity has changed since PROJECT.md's V7")
    ap.add_argument("--toggle-key", default="KEY_F3",
                     help="evdev key name (see evdev.ecodes) that arms/disarms steering")
    ap.add_argument("--dry-run", action="store_true",
                     help="use LoggingActuator instead of real mouse injection - prints "
                          "a summary on exit, moves nothing")
    ap.add_argument("--record-dir", type=Path, default=None,
                     help="record this session as an episode (frames + telemetry + perception "
                          "+ tracker target + action, same EpisodeWriter/Tick format "
                          "scripts/record.py and offline replay use) at this directory - "
                          "replayable with scripts/label_view.py like any other episode. "
                          "Recording starts at the first captured frame, independent of "
                          "arm state (disarmed ticks show up as zero commanded/injected "
                          "motion, not as missing data) and runs until the script exits. "
                          "The actual injected integer mouse counts (distinct from Action's "
                          "commanded dyaw/dpitch rate) are stashed under stage_latency_ms's "
                          "'injected_dx'/'injected_dy' keys, since Action's schema is frozen.")
    args = ap.parse_args()

    if args.record_dir is not None and args.record_dir.exists() and any(args.record_dir.iterdir()):
        sys.exit(f"{args.record_dir} already exists and is not empty - refusing to overwrite")
    if args.fallback_detector is not None and args.fallback_weights is None:
        sys.exit("--fallback-weights is required when --fallback-detector is given")

    toggle_key_code = getattr(ecodes, args.toggle_key)

    def detector_config(kind, weights, score_th, region_th, size_th, conf_th) -> dict:
        if kind == "trained":
            return {"kind": "trained", "head_path": weights, "score_threshold": score_th,
                     "region_threshold": region_th, "size_threshold": size_th}
        return {"kind": "yolo", "weights_path": weights, "conf_threshold": conf_th}

    detector = build_detector(detector_config(
        args.detector, args.weights, args.head_score_threshold, args.head_region_threshold,
        args.head_size_threshold, args.yolo_conf_threshold))
    if args.fallback_detector is not None:
        fallback = build_detector(detector_config(
            args.fallback_detector, args.fallback_weights, args.fallback_head_score_threshold,
            args.fallback_head_region_threshold, args.fallback_head_size_threshold,
            args.fallback_yolo_conf_threshold))
        detector = FallbackDetector(detector, fallback)
    tracker = Tracker()
    pursuit = PurePursuit(k_p=args.k_p, k_lead=args.k_lead)
    # abilities=False: this CLI only steers - its Action always carries
    # ability="none" - so the key device would be a hotplug for nothing.
    actuator = (LoggingActuator() if args.dry_run else
                UInputActuator(args.counts_per_degree, abilities=False))
    monitor = LiveInputMonitor(toggle_key_code=toggle_key_code, start_armed=False)
    grabber = make_grabber(args.backend, None)

    print(f"ready - focus WoW and hold RMB, press {args.toggle_key} to arm/disarm steering "
          f"({'DRY RUN, no real input' if args.dry_run else 'REAL mouse injection'})")

    manifest_extra = {
        "kind": "live_control", "detector": args.detector, "weights": str(args.weights),
        "head_score_threshold": args.head_score_threshold,
        "head_region_threshold": args.head_region_threshold,
        "head_size_threshold": args.head_size_threshold,
        "yolo_conf_threshold": args.yolo_conf_threshold,
        "fallback_detector": args.fallback_detector,
        "fallback_weights": str(args.fallback_weights) if args.fallback_weights else None,
        "k_p": args.k_p, "k_lead": args.k_lead,
        "steer_on_fresh_detection_only": not args.extrapolate_steering,
        "backend": args.backend, "dry_run": args.dry_run,
        "addon_version": addon_version(), "git_sha": git_sha(),
    }

    def on_status(s: dict) -> None:
        injected_str = f" injected={s['injected']}" if s["injected"] is not None else ""
        print(f"status: {s['hz']:.1f}Hz armed={s['armed']} state={s['state']} "
              f"dyaw={s['dyaw']:.1f} dpitch={s['dpitch']:.1f}{injected_str}")

    try:
        run_live_control(
            grabber, monitor, detector, tracker, pursuit, actuator,
            pitch_sign=args.pitch_sign,
            steer_on_fresh_detection_only=not args.extrapolate_steering,
            record_dir=args.record_dir, record_manifest_extra=manifest_extra,
            status_interval_s=args.status_interval_s, on_status=on_status, on_log=print,
        )
    finally:
        monitor.close()
        grabber.close()
        if args.dry_run and isinstance(actuator, LoggingActuator):
            print(f"dry run: {len(actuator.sent)} actions computed, nothing injected")
        print("stopped")


if __name__ == "__main__":
    main()
