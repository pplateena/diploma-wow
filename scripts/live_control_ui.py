#!/usr/bin/env python3
"""Persistent-connection live-control UI (2026-08-21) - lets you switch
between all the trained detectors in `data/models/` and try each live
without retyping `scripts/live_control.py`'s CLI every time.

Connect once (Grabber + LiveInputMonitor, built the same way `scripts/
live_control.py` builds them), pick a detector kind/weights in the panel
(same widget `label_view.py` uses), then Start/Stop as many live sessions
as you like against it.

For a single scripted/headless run, scripts/live_control.py's CLI is
still there and unchanged.

    python scripts/live_control_ui.py

Chdirs to the repo root before building the app, regardless of the
caller's own cwd (a desktop launcher, a shortcut, a terminal opened
elsewhere) - every relative path this app touches at runtime
(`data/models/`, `data/episodes/` for the auto-suggested recording name)
is repo-root-relative; `mountnav` itself imports fine from any cwd via
its editable install, so this is the one thing launch location could
otherwise break.
"""
from __future__ import annotations

import os
from pathlib import Path

from mountnav.actuation.ui import LiveControlApp


def main() -> None:
    os.chdir(Path(__file__).resolve().parent.parent)
    LiveControlApp().run()


if __name__ == "__main__":
    main()
