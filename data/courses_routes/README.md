# Course routes

Hand-marked ring maps: the ordered world positions of a course's checkpoints,
marked in the episode viewer by scrubbing to the frame where the player passes
through each ring.

    <course>/<mode>/<episode>.json

**Tracked in git, deliberately** (decided 2026-09-09). Everything else under
`data/` is gitignored because it is large and regenerable; these are neither.
A route is a few hundred bytes of hand-marked human judgement that cannot be
recomputed from anything — `Telemetry.ring_index` is a literal 0 on every frame
ever recorded, and no addon API exposes checkpoint progress. Losing one means
re-flying and re-marking the course.

Not stage-scoped: a route describes the world, and the world does not change
when a label generation does.

`src/mountnav/viewer/course_routes.py` is the format's docstring and the only
writer. `scripts/ring_map_stats.py` reports over this tree.
