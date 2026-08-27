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

Course filter (2026-08-26, "episode filters" panel): tick one or more
courses to restrict the episode list, the random batch AND the label review
to them at once - one predicate, so the batch can never be drawn from
episodes the list is not showing. Each course carries its own label count,
listed least-labelled first, because coverage is lumpy by course in a way no
per-episode count can show: measured 2026-08-26, six of 26 courses carry
zero labels, one of them 26 episodes deep. A course named `~like_this` was
grouped from the flight's trajectory rather than read out of
`data/course_plan.json` - a guess, and the `src` column says which every row
is. Nothing is ever written back into the plan; near-identical course names
are reported under the row rather than merged, since deciding they are one
course is an edit to the plan, not to a listing.

Timeline (per-episode "Open timeline"): full scrubber (slider, play/pause,
speed, telemetry/action panels) with a live detector config panel ("none"/
HSV/DINOv2 + its parameters, applied without restarting) - this is also
where relabeling any specific frame happens, at any time, not just once.

Its `v2` detector picks its YOLO weights and its head set **separately**
(`decision`, `fallback` and `showcase` each remember their own), so two
detector generations can be put on one frame and flipped between while
scrubbing - which is how "is the new detector actually better" gets
answered when the aggregate numbers come back flat, as `yolo_2class_lab2`
did (38.9% -> 38.1% current-ring over 4115 held-out frames). Each selection
shows the checkpoint's md5, the same fingerprint an emitted detection cache
records, so the models in force are readable rather than assumed. Nothing
loads until Apply / Add showcase: this is GPU work and the screen gets
opened during flights.

scripts/label_frames.py and scripts/view_episode.py are both still here,
unchanged, for a transition period - not deleted yet.

## perception_v2 suggestions (2026-08-26)

Every frame the labeler shows already has a `Detection` on disk, emitted by
`scripts/perception/emit.py` into
`data/detections/<stage>/<variant>/<episode>/detections.jsonl`. The labeling
screen reads it (never a detector - no GPU, nothing to load) and offers it
through the same proposal queue the live-detector assist uses - **one
proposal at a time**, drawn dashed and dimmed so it is never mistakable for
a committed label:

    a   accept it as the class proposed
    f   accept it as the OTHER class, box unchanged
    d   decline it and show the next
    x   dismiss every remaining proposal on this frame (b does the same)
    v   accept every remaining proposal on this frame

Drawing your own box (LMB/RMB) over a proposal declines it - the overlay
stays put until your box is finished, so the second corner click is never
aimed at a moving reference. A frame with no cached row, or a stage with no
cache at all, says which it is and labels by hand exactly as before; no
proposal key is ever a silent no-op.

`--v2-variant` picks a parameter set when several have been emitted;
otherwise the default variant is used, falling back to the newest one. It
takes either a bare directory name under `data/detections/<stage>/` or a
cross-root `root/name` ref (`hybrid_lab2/density_...`) - the second form is
how a SECOND detector generation is reached, since its emissions live under
their own root rather than the stage's. Whatever the "Targeted selection"
screen last applied is remembered and used when the flag is absent.

## Targeted selection (2026-08-26)

The picker's "Targeted selection..." button opens a form over the same
machinery `scripts/perception/label_targets.py` drives from CLI defaults:

- **which detector** frames are selected from, compared against, and
  suggested from - three independent choices, each entry showing the weights
  fingerprint out of the variant's `meta.json` (two detector generations can
  and do produce identical directory names);
- **which criterion**, as weights over a registry of composable predicates
  (`mountnav.viewer.targeting`) - a new one is a decorated function, not an
  edit to a CLI default;
- **which scope** - all episodes, one course (grouped by trajectory
  centroid, listed least-labelled first), or one episode, filtered by how it
  was flown;
- and **filling the cache** for that scope, as an explicitly-started,
  cancellable subprocess.

The whole form persists to `data/label_view_prefs.json`, and "Save list"
writes the same `--frames` document this script already reads.

## Targeted frame lists (2026-08-26)

`--frames LIST.json` drives the session from an explicit list instead of the
picker's sampling - "label these 300 frames", written by whatever process
decided they were the interesting ones:

    {"name": "v2-disagrees-2026-08-26",
     "frames": [{"episode": "data/episodes/run21", "frame_idx": 25}, ...]}

`episode` is the same relative path string the label file stores. Entries
that are already labelled (or skipped) are dropped and counted in the header;
`--include-labelled` walks them anyway, each marked with what it already was.

Usage (works from any cwd - a desktop launcher, a shortcut, a terminal
opened elsewhere - the app chdirs to the repo root itself before touching
any relative path):
.venv/bin/python scripts/label_view.py
.venv/bin/python scripts/label_view.py --frames data/frame_lists/hard.json
"""
from __future__ import annotations

import argparse
import os
import time as _t
_T0 = _t.perf_counter()
from pathlib import Path

from mountnav.viewer.app import ViewerApp


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--frames", type=Path,
                    help="targeted frame list to label instead of sampling "
                         "(see the module docstring for the format)")
    ap.add_argument("--include-labelled", action="store_true",
                    help="with --frames, keep entries that already have a label")
    ap.add_argument("--stage", help="label/model/detection generation to open on "
                                     "(default: the one last used)")
    ap.add_argument("--episodes-root", type=Path, default=None)
    ap.add_argument("--v2-variant",
                    help="perception_v2 detection variant to suggest from - a "
                         "name under data/detections/<stage>/, or a "
                         "cross-root 'root/name' ref for a second detector "
                         "generation. Overrides the remembered one")
    return ap.parse_args(argv)


def main() -> None:
    from mountnav.viewer.timing import log
    args = parse_args()
    log(f"label_view: imports done after {_t.perf_counter()-_T0:.1f} s")
    # Command-line paths are resolved against the cwd the user typed them
    # in, BEFORE the chdir below - everything the app itself opens (the label
    # file, the episodes root, the detection cache) is repo-relative by
    # design, but a `--frames ./list.json` typed in another directory is not.
    frames_path = args.frames.resolve() if args.frames is not None else None
    episodes_root = (args.episodes_root.resolve()
                     if args.episodes_root is not None else None)
    os.chdir(Path(__file__).resolve().parent.parent)

    frame_list = None
    if frames_path is not None:
        from mountnav.viewer.frame_list import load_frame_list
        frame_list = load_frame_list(frames_path)
        log(f"frame list {frame_list.name!r}: {len(frame_list)} frames")

    kwargs = {}
    if episodes_root is not None:
        kwargs["episodes_root"] = episodes_root
    ViewerApp(stage=args.stage, frame_list=frame_list,
              include_labelled=args.include_labelled,
              v2_variant=args.v2_variant, **kwargs).run()


if __name__ == "__main__":
    main()
