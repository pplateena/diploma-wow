#!/usr/bin/env python3
"""Record a human demonstration episode (PROJECT.md §6 Phase 1).

One-shot CLI over `mountnav.recorder.session.record_episode` - the same
capture -> decode -> write loop `scripts/record_ui.py` uses for repeated
sessions against one persistent grabber. This script still creates and
tears down its own `Grabber`/`InputReader` every invocation (fine for a
single recording; use the UI instead when flying several runs back to
back, so the portal window-picker and GStreamer setup only happen once).

The strip's fixed top row-band (`fields.BLOCK_PX` rows, full width) is
cropped out before storage — Frame.image is documented as "strip already
cropped out" (PROJECT.md §4), and a fixed-height crop keeps every frame the
same shape, which `frames.bin`'s flat memmap layout requires.

Planned course/mount pairs live in `data/course_plan.json`
(`mountnav.recorder.plan`), not in this file - see that module's docstring.

    python scripts/record.py --course crystalsong --mount "Windborne Velocity" \\
        --fov 90 --seconds 90 --out data/episodes/run1
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from time import perf_counter, sleep

from mountnav.capture.factory import make_grabber
from mountnav.recorder.input_capture import InputReader
from mountnav.recorder.session import addon_version, git_sha, record_episode


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--course", required=True)
    ap.add_argument("--mount", required=True)
    ap.add_argument("--fov", type=float, required=True,
                     help="camera FOV from WoW's Camera options (not queryable via API)")
    ap.add_argument("--seconds", type=float, default=90.0)
    ap.add_argument("--out", required=True, help="episode output directory")
    ap.add_argument("--backend", choices=["portal", "mss"], default="portal")
    args = ap.parse_args()

    out_dir = Path(args.out)
    if out_dir.exists() and any(out_dir.iterdir()):
        sys.exit(f"{out_dir} already exists and is not empty — refusing to overwrite")

    grabber = make_grabber(args.backend, None)
    try:
        input_reader = InputReader()
    except RuntimeError as e:
        grabber.close()
        sys.exit(str(e))

    # Mutter only emits a new PipeWire frame when the captured content visibly
    # changes (see docs/devlog.md, "Frame-rate ceiling investigation") - if WoW
    # is still backgrounded behind this terminal when the loop starts, capture
    # nearly freezes until you tab back. Same grace period as
    # scripts/diagnostics/capture_probe.py.
    print("switch to WoW now - recording starts in 3s ...")
    sleep(3)

    t_start = perf_counter()
    print(f"recording for {args.seconds:.0f}s -> {out_dir}  (ctrl-c to stop early)")
    try:
        manifest = record_episode(
            grabber, input_reader, out_dir,
            manifest_extra={
                "course": args.course, "mount": args.mount, "fov": args.fov,
                "addon_version": addon_version(), "git_sha": git_sha(),
                "backend": args.backend,
            },
            deadline=t_start + args.seconds,
        )
    except (FileExistsError, RuntimeError) as e:  # bad --out, or "no frames captured"
        sys.exit(str(e))
    finally:
        input_reader.close()
        grabber.close()

    dt = perf_counter() - t_start
    print(f"wrote {manifest['n_frames']} ticks over {dt:.1f}s "
          f"({manifest['n_frames'] / dt:.1f} fps sustained) to {out_dir}")
    print(f"decode failures: {manifest['decode_failures']}  "
          f"dropped fraction: {manifest['dropped_tick_fraction']:.2%}  "
          f"(addon-render seq gaps, expected/benign: "
          f"{len(manifest['addon_seq_gaps'])} events, "
          f"{manifest['addon_seq_gaps_missed_total']} frames not sampled)")


if __name__ == "__main__":
    main()
