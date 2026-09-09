#!/usr/bin/env python3
"""Persistent-grabber recording UI (PROJECT.md §6 Phase 1, 2026-08-16).

Connect once (creates one Grabber + one InputReader - the portal window-
picker, if it appears at all, only needs answering once per machine, see
capture/portal_grab.py's restore-token note), then Start/Stop as many
recording sessions as you like without repaying that setup or retyping the
whole command each time. "Fill next from plan" fills the form from a planned
run that has no episode directory yet (data/course_plan_atlas.json - the gen5
and pre-gen5 plans are archives now); pressing it again offers the NEXT
outstanding one, cycling in plan order and wrapping at the end, so every
planned run is reachable without hand-editing the fields. The atlas plan
starts empty and grows: courses are typed in live and appended as they are
flown.

`section` and `mode` are both chosen rather than typed, and both are required:
they are the two things a finished recording cannot tell you. `out` is offered
as `{generation}_{course}_{mode}_{section}{n}` (g6_vakthros_default_opt1) for
the operator to confirm.

Two toggles, both ON by default (2026-08-27): **speed rule** runs
`SpeedController` alongside the human and injects its ability presses, so a
demonstration matches the system that will fly it (`Action.source` says who
pressed each one), and **start/stop on in_race** bounds the episode to the
race itself - Start then queue up, and the recording begins on the in_race
edge and finalises when the race ends.

For a single scripted/headless recording, scripts/record.py's CLI still
defaults to the old behaviour; both features are opt-in there
(--speed-rule, --in-race-gate).

    python scripts/record_ui.py

Chdirs to the repo root before building the app (see scripts/
live_control_ui.py's docstring) so it works launched from anywhere -
every relative path it touches (data/course_plan_atlas.json, data/episodes/)
is repo-root-relative.
"""
from __future__ import annotations

import os
from pathlib import Path

from mountnav.recorder.ui import RecorderApp


def main() -> None:
    os.chdir(Path(__file__).resolve().parent.parent)
    RecorderApp().run()


if __name__ == "__main__":
    main()
