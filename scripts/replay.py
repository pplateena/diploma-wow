#!/usr/bin/env python3
"""Run the Stage-0 replay loop over a recorded episode and score it against
the human run it came from (PROJECT.md §6 Phase 3, §5.3 offline scoring).

Wires together: EpisodeReader -> a Detector (HsvRingDetector or, since
2026-08-07, DinoRingDetector) -> Tracker -> PurePursuit -> LoggingActuator,
via mountnav.loop.replay_driver.run_replay - the same tick contract (§5.1)
a live driver will use later (Phase 7), run as a single deterministic loop
(see replay_driver.py's docstring for why replay doesn't need real
threads). No keystroke is ever sent - LoggingActuator only records.

Always prints steering agreement (RMSE/correlation of dyaw/dpitch vs. the
human) and ability-timing precision/recall, since both come for free from
the episode's own recorded human actions. Ring-center error additionally
needs manually labeled ground truth (scripts/label_frames.py) - pass
--labels once some exist for this episode; skipped otherwise. The latency-
sensitivity sweep (--latency-sweep-ks) is opt-in since it reruns the whole
loop once per k.

Pick exactly one detector:
  --hsv-lower/--hsv-upper   HsvRingDetector - classical CV, hit a real
                             ceiling in practice (docs/devlog.md,
                             2026-08-07) - deprioritized, kept working.
  --dino-centroids          DinoRingDetector - frozen DINOv2 + nearest-
                             centroid (see dino_head.py). ~1s/frame on CPU
                             - use --detector-stride on anything but a
                             short episode.
  --dino-head               TrainedHeadDetector - frozen DINOv2 + a trained
                             linear/MLP probe (scripts/train_dino_head.py),
                             2026-08-18 - beats nearest-centroid on both
                             false-positive rate and position accuracy at
                             matched recall, see trained_head.py's module
                             docstring.

    python scripts/replay.py --episode data/episodes/run5 \\
        --hsv-lower 50 100 100 --hsv-upper 70 255 255 \\
        --labels data/labels/ring_bboxes.json --latency-sweep-ks 0 1 2 4 8

    python scripts/replay.py --episode data/episodes/run5 \\
        --dino-centroids data/labels/dino_centroids.npz --detector-stride 15 \\
        --labels data/labels/ring_bboxes.json

    python scripts/replay.py --episode data/episodes/run5 \\
        --dino-head data/labels/dino_head_linear.pt \\
        --labels data/labels/ring_bboxes.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from mountnav.actuation.logging import LoggingActuator
from mountnav.loop.replay_driver import run_replay
from mountnav.perception.base import Detector
from mountnav.perception.baseline_cv import HsvRingDetector
from mountnav.perception.dino_head import (
    DEFAULT_REGION_THRESHOLD, DEFAULT_SCORE_THRESHOLD, DinoRingDetector, gold_only_labels,
    load_centroids,
)
from mountnav.perception.trained_head import (
    DEFAULT_REGION_THRESHOLD as HEAD_DEFAULT_REGION_THRESHOLD,
    DEFAULT_SCORE_THRESHOLD as HEAD_DEFAULT_SCORE_THRESHOLD,
    DEFAULT_SIZE_THRESHOLD as HEAD_DEFAULT_SIZE_THRESHOLD,
    TrainedHeadDetector, load_head,
)
from mountnav.planning.pursuit import PurePursuit
from mountnav.replay.reader import EpisodeReader
from mountnav.replay.scoring import (
    ability_timing, latency_sensitivity_sweep, ring_center_error, steering_agreement,
)
from mountnav.tracking.tracker import Tracker


def _build_detector(args) -> Detector:
    if args.dino_head is not None:
        return TrainedHeadDetector(load_head(args.dino_head),
                                    score_threshold=args.head_score_threshold,
                                    region_threshold=args.head_region_threshold,
                                    size_threshold=args.head_size_threshold)
    if args.dino_centroids is not None:
        positive_centroid, negative_centroid = load_centroids(args.dino_centroids)
        return DinoRingDetector(positive_centroid, negative_centroid,
                                 score_threshold=args.dino_score_threshold,
                                 region_threshold=args.dino_region_threshold)
    if args.hsv_lower is not None and args.hsv_upper is not None:
        return HsvRingDetector(tuple(args.hsv_lower), tuple(args.hsv_upper),
                                close_kernel_px=args.close_kernel_px,
                                min_circularity=args.min_circularity)
    raise SystemExit("pass one of --hsv-lower/--hsv-upper, --dino-centroids, --dino-head")


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--episode", required=True, help="recorded episode directory")
    ap.add_argument("--hsv-lower", type=int, nargs=3, default=None, metavar=("H", "S", "V"))
    ap.add_argument("--hsv-upper", type=int, nargs=3, default=None, metavar=("H", "S", "V"))
    ap.add_argument("--close-kernel-px", type=int, default=0,
                     help="morphological close kernel size - bridges gaps between fragmented "
                          "rim contours before picking the largest one (0 = disabled)")
    ap.add_argument("--min-circularity", type=float, default=0.0,
                     help="reject color-plausible blobs that aren't circular enough "
                          "(1.0 = perfect circle, 0.0 = disabled)")
    ap.add_argument("--dino-centroids", type=Path, default=None,
                     help="scripts/fit_dino_centroids.py output - uses DinoRingDetector instead")
    ap.add_argument("--dino-score-threshold", type=float, default=DEFAULT_SCORE_THRESHOLD,
                     help="DinoRingDetector: min (sim_pos - sim_neg) to report a detection - "
                          f"default {DEFAULT_SCORE_THRESHOLD}, see dino_head.py's "
                          "DEFAULT_SCORE_THRESHOLD comment (docs/devlog.md, 2026-08-16)")
    ap.add_argument("--dino-region-threshold", type=float, default=DEFAULT_REGION_THRESHOLD,
                     help="DinoRingDetector: separate, usually stricter threshold for which "
                          "neighboring patches join the detected region (size estimate) - "
                          f"default {DEFAULT_REGION_THRESHOLD} from a real sweep against run1's "
                          "labels (docs/devlog.md, 2026-08-08)")
    ap.add_argument("--dino-head", type=Path, default=None,
                     help="scripts/train_dino_head.py output - uses TrainedHeadDetector instead")
    ap.add_argument("--head-score-threshold", type=float, default=HEAD_DEFAULT_SCORE_THRESHOLD,
                     help="TrainedHeadDetector: min sigmoid(head(patch)) to report a detection - "
                          f"default {HEAD_DEFAULT_SCORE_THRESHOLD}, probability space (0,1), not "
                          "comparable to --dino-score-threshold's cosine-difference range")
    ap.add_argument("--head-region-threshold", type=float, default=HEAD_DEFAULT_REGION_THRESHOLD,
                     help="TrainedHeadDetector: region-growth threshold, probability space - "
                          f"default {HEAD_DEFAULT_REGION_THRESHOLD}")
    ap.add_argument("--head-size-threshold", type=float, default=HEAD_DEFAULT_SIZE_THRESHOLD,
                     help="TrainedHeadDetector: separate, stricter threshold restricting which "
                          "of the region's patches count toward the size extent - decouples "
                          "size from position since the sigmoid score field is saturated "
                          f"(default {HEAD_DEFAULT_SIZE_THRESHOLD}, docs/devlog.md 2026-08-21)")
    ap.add_argument("--detector-stride", type=int, default=1,
                     help="run the detector every Nth tick only (skipped ticks extrapolate) - "
                          "DinoRingDetector needs this on anything but a short episode")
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
    detector = _build_detector(args)
    tracker = Tracker()
    pursuit = PurePursuit(k_p=args.k_p, k_lead=args.k_lead)
    actuator = LoggingActuator()

    # Load labels before running the loop, not after: a labeled frame_idx
    # must always get a real detection, regardless of --detector-stride, or
    # ring_center_error below reports "miss" for frames the detector was
    # simply never asked to look at - a measurement bug, not a result
    # (caught live, 2026-08-07).
    my_labels = []
    if args.labels is not None:
        all_labels = json.loads(args.labels.read_text())
        episode_str = str(Path(args.episode))  # normalize the same way label_frames.py stored it
        my_labels = [lbl for lbl in all_labels if lbl["episode"] == episode_str]
        # Every detector here only tracks the gold/current-checkpoint ring, but
        # label_frames.py boxes whichever ring was on screen - an unfiltered
        # blue-ring label would score as a wrong answer for a correct gold-only
        # prediction (caught 2026-08-16: 70/98 real labels are blue).
        n_before = len(my_labels)
        my_labels = gold_only_labels(my_labels)
        n_dropped = n_before - len(my_labels)
        if n_dropped:
            print(f"dropped {n_dropped} blue-ring labels (gold-only scoring) - "
                  f"{len(my_labels)} remain")

    ticks = run_replay(reader, detector, tracker, pursuit, actuator,
                        perception_delay_ticks=args.perception_delay_ticks,
                        detector_stride=args.detector_stride,
                        always_run_on={lbl["frame_idx"] for lbl in my_labels})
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
        if my_labels:
            print(f"ring center error ({len(my_labels)} labels for this episode): "
                  f"{ring_center_error(ticks, my_labels, reader.image_size)}")
        else:
            print(f"no labels in {args.labels} match episode {args.episode} - skipping")

    if args.latency_sweep_ks is not None:
        sweep = latency_sensitivity_sweep(reader, detector, pursuit, human_ticks,
                                           args.latency_sweep_ks)
        print("latency sensitivity sweep:")
        for row in sweep:
            print(f"  {row}")


if __name__ == "__main__":
    main()
