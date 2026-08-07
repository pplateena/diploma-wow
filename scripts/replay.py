#!/usr/bin/env python3
"""Run the Stage-0 replay loop over a recorded episode and score it against
the human run it came from (PROJECT.md §6 Phase 3, §5.3 offline scoring).

Wires together: EpisodeReader -> HsvRingDetector -> Tracker -> PurePursuit ->
LoggingActuator, via mountnav.loop.replay_driver.run_replay - the same tick
contract (§5.1) a live driver will use later (Phase 7), run as a single
deterministic loop (see replay_driver.py's docstring for why replay doesn't
need real threads). No keystroke is ever sent - LoggingActuator only records.

Always prints steering agreement (RMSE/correlation of dyaw/dpitch vs. the
human) and ability-timing precision/recall, since both come for free from
the episode's own recorded human actions. Ring-center error additionally
needs manually labeled ground truth (scripts/label_frames.py) - pass
--labels once some exist for this episode; skipped otherwise. The latency-
sensitivity sweep (--latency-sweep-ks) is opt-in since it reruns the whole
loop once per k.

The ring's HSV color has not been empirically measured yet (see
baseline_cv.py's module docstring) - --hsv-lower/--hsv-upper have no
default and must be supplied once that calibration exists.

    python scripts/replay.py --episode data/episodes/run5 \\
        --hsv-lower 50 100 100 --hsv-upper 70 255 255 \\
        --labels data/labels/ring_labels.json --latency-sweep-ks 0 1 2 4 8
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from mountnav.actuation.logging import LoggingActuator
from mountnav.loop.replay_driver import run_replay
from mountnav.perception.baseline_cv import HsvRingDetector
from mountnav.planning.pursuit import PurePursuit
from mountnav.replay.reader import EpisodeReader
from mountnav.replay.scoring import (
    ability_timing, latency_sensitivity_sweep, ring_center_error, steering_agreement,
)
from mountnav.tracking.tracker import Tracker


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--episode", required=True, help="recorded episode directory")
    ap.add_argument("--hsv-lower", type=int, nargs=3, required=True, metavar=("H", "S", "V"))
    ap.add_argument("--hsv-upper", type=int, nargs=3, required=True, metavar=("H", "S", "V"))
    ap.add_argument("--perception-delay-ticks", type=int, default=0,
                     help="simulate async perception staleness")
    ap.add_argument("--k-p", type=float, default=30.0, help="pure pursuit proportional gain")
    ap.add_argument("--k-lead", type=float, default=1.0, help="pure pursuit lead gain")
    ap.add_argument("--labels", type=Path, default=None,
                     help="scripts/label_frames.py output, for ring-center error")
    ap.add_argument("--latency-sweep-ks", type=int, nargs="+", default=None,
                     help="also run the steering-error-vs-latency sweep at these k values")
    args = ap.parse_args()

    reader = EpisodeReader(Path(args.episode))
    detector = HsvRingDetector(tuple(args.hsv_lower), tuple(args.hsv_upper))
    tracker = Tracker()
    pursuit = PurePursuit(k_p=args.k_p, k_lead=args.k_lead)
    actuator = LoggingActuator()

    ticks = run_replay(reader, detector, tracker, pursuit, actuator,
                        perception_delay_ticks=args.perception_delay_ticks)
    human_ticks = reader.human_ticks()

    states = Counter(t.action.state for t in ticks)
    mean_dyaw = sum(t.action.dyaw for t in ticks) / len(ticks)
    mean_dpitch = sum(t.action.dpitch for t in ticks) / len(ticks)

    print(f"replayed {len(ticks)} ticks from {args.episode}")
    print(f"states: {dict(states)}")
    print(f"mean dyaw: {mean_dyaw:.3f} deg/s   mean dpitch: {mean_dpitch:.3f} deg/s")

    print(f"steering agreement vs. human: {steering_agreement(ticks, human_ticks)}")
    print(f"ability timing vs. human: {ability_timing(ticks, human_ticks)}")

    if args.labels is not None:
        all_labels = json.loads(args.labels.read_text())
        episode_str = str(Path(args.episode))  # normalize the same way label_frames.py stored it
        my_labels = [lbl for lbl in all_labels if lbl["episode"] == episode_str]
        if my_labels:
            print(f"ring center error ({len(my_labels)} labels for this episode): "
                  f"{ring_center_error(ticks, my_labels, reader.image_size)}")
        else:
            print(f"no labels in {args.labels} match episode {episode_str} - skipping")

    if args.latency_sweep_ks is not None:
        sweep = latency_sensitivity_sweep(reader, detector, pursuit, human_ticks,
                                           args.latency_sweep_ks)
        print("latency sensitivity sweep:")
        for row in sweep:
            print(f"  {row}")


if __name__ == "__main__":
    main()
