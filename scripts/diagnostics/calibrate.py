#!/usr/bin/env python3
"""Dump observed vs nominal calibration-ramp levels; warn on collisions
(PROJECT.md Phase 0, §7 V4). Run at both low and ultra graphics settings.

    python scripts/diagnostics/calibrate.py --grab            # live, full primary monitor
    python scripts/diagnostics/calibrate.py --image shot.png  # from a saved screenshot
"""
from __future__ import annotations

import argparse
import sys

import numpy as np

from mountnav import fields as F
from mountnav.telemetry.decoder import (
    _sample_blocks,
    cal_collisions,
    locate_strip,
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--image", help="path to a saved RGB screenshot")
    src.add_argument("--grab", action="store_true", help="grab the primary monitor")
    args = ap.parse_args()

    if args.image:
        from PIL import Image

        img = np.asarray(Image.open(args.image).convert("RGB"))
    else:
        from mountnav.capture.portal_grab import PortalGrabber

        print("waiting for the screen-capture picker ...")
        grabber = PortalGrabber()
        img, _ = grabber.grab()
        grabber.close()

    origin = locate_strip(img)
    if origin is None:
        sys.exit("strip MAGIC not found — is the addon strip visible in the frame?")
    print(f"strip located at {origin}")

    samples = _sample_blocks(img, *origin)
    if samples is None:
        sys.exit("image too small for the full strip at the located origin")

    cal = samples[1 : 1 + F.CAL_BLOCKS]
    print(f"\n{'level':>5} {'nominal':>8} {'R obs':>7} {'G obs':>7} {'B obs':>7}")
    for i in range(F.CAL_BLOCKS):
        nominal = i * 255 // 15
        r, g, b = cal[i]
        print(f"{i:>5} {nominal:>8} {r:>7.1f} {g:>7.1f} {b:>7.1f}")

    problems = cal_collisions(cal)
    if problems:
        print("\nCOLLISIONS (levels too close — 4 bits/channel may not survive):")
        for p in problems:
            print(f"  {p}")
        sys.exit(1)
    print("\nno collisions: all adjacent levels ≥ 4 apart per channel")


if __name__ == "__main__":
    main()
