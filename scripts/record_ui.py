#!/usr/bin/env python3
"""Persistent-grabber recording UI (PROJECT.md §6 Phase 1, 2026-08-16).

Connect once (creates one Grabber + one InputReader - the portal window-
picker, if it appears at all, only needs answering once per machine, see
capture/portal_grab.py's restore-token note), then Start/Stop as many
recording sessions as you like without repaying that setup or retyping the
whole command each time. "Fill next from plan" pulls the next not-yet-
recorded course/mount pair from data/course_plan.json.

For a single scripted/headless recording, scripts/record.py's CLI is still
there and unchanged.

    python scripts/record_ui.py
"""
from __future__ import annotations

from mountnav.recorder.ui import RecorderApp


def main() -> None:
    RecorderApp().run()


if __name__ == "__main__":
    main()
