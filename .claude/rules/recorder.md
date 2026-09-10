---
paths:
  - "src/mountnav/recorder/**/*.py"
  - "src/mountnav/viewer/course_routes.py"
  - "scripts/record*.py"
  - "scripts/ring_map_stats.py"
---
# The recorder format is frozen

`docs/RECORDER_FREEZE.md` is binding for the `atlas` stage. Read it before
changing anything under here. Changing the format invalidates every atlas
episode recorded under it; if a change is genuinely needed it gets a new stage,
not an edit.

The parts that get violated by accident:

- **`game_time` is the join anchor.** 32-bit, ms, strictly monotonic. Never
  `seq` — 16 bit, wraps after ~9 minutes of play, and has already wrapped
  mid-recording in live atlas episodes. Never row position: a positionally
  implied denominator once made `takeover_pct` read 26.44% against a true 1.84%.
- **`seq == -1` is the failed-decode sentinel**, never a key, never confirmation
  of anything.
- **Stored frames are anonymous.** The recorder writes `image[F.BLOCK_PX:]`,
  cropping the telemetry strip, so a frame carries no identity of its own.
  The freeze specifies an explicit `frames_index`, but **it is not built** (nor
  is §3's sparse takeover storage): today every episode is dense and row N is
  tick N by construction. Anything that relies on that must refuse a
  non-dense episode, never guess. See the status table in the freeze.
- **Raw frames are retained.** The owner overruled the freeze's staging-tier
  rule on 2026-09-10: raw is not deleted. Compression is under consideration,
  pending a test of labelling at 960 px.
- **Routes are keyed by (course, mode, episode).** A mode owns its ring list
  outright; nothing derives one mode's route from another's.
