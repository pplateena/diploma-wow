#!/usr/bin/env python3
"""Merged episode labeler + viewer (2026-08-17) - one app, two ways to
label plus browsing predictions live.

Home screen: every episode under --episodes-root, with a labeled/total
count and a checkbox for whether it's included in the next random batch
("select all"/"deselect all" + individual checkboxes).

Random batch: pick N, samples that many not-yet-labeled frames across the
checked episodes, steps through them one at a time - same 2-click bbox /
'n' (not visible) / 'u' (undo) flow as the original scripts/
label_frames.py.

Timeline (per-episode "Open timeline"): full scrubber (slider, play/pause,
speed, telemetry/action panels) with a live detector config panel ("none"/
HSV/DINOv2 + its parameters, applied without restarting) - this is also
where relabeling any specific frame happens, at any time, not just once.

scripts/label_frames.py and scripts/view_episode.py are both still here,
unchanged, for a transition period - not deleted yet.

Usage (run from the repo root - matches the older two scripts):
.venv/bin/python scripts/label_view.py
"""
from __future__ import annotations

from mountnav.viewer.app import ViewerApp


def main() -> None:
    ViewerApp().run()


if __name__ == "__main__":
    main()
