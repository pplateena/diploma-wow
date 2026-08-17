# Ideas backlog — not scoped, not committed

Parking lot for extensions that came up while grounding the design down to the
current Phase 0-3 plan in `PROJECT.md`. These are **not** part of the phased
roadmap (contrast with `PROJECT.md` §6 "Later" — those are already-sequenced
sketches; this file is pre-sequencing, dump-it-before-it's-lost territory).
Nothing here should be built without first deciding where/whether it fits
into a phase, and most would need their own feasibility pass. Revisit after
Phase 3 is real and there's a working baseline to reason against.

Logged 2026-08-06.

## Richer scene/state understanding
- **Text/bool auxiliary state** — additional predicted state beyond
  ring position: enclosed space y/n, obstacle present y/n, etc. Would sit
  next to `Perception`/`NavTarget` as extra signals for the tracker or
  energy policy. Closest existing hook: `perception/dino_head.py`'s
  frozen-DINOv2 approach (superseded the originally-planned `vit.py`,
  never built - see docs/devlog.md 2026-08-07/08), and the deferred
  `traversability` head (Phase 6 sketch).

## Language / VLM-adjacent
- **Route from a screenshot + known coordinate** — given a screenshot and
  the coordinate it was taken at, infer/build a route. Visual localization
  + planning combined.
- **Word-based maps** — represent the map (or parts of it) as text/semantic
  descriptions rather than purely geometric/pixel data.
- **Steer by words** — natural-language-conditioned control ("hug the left
  wall", "cut through the canyon") instead of only geometric pursuit targets.
- **Coordinate guessing from screenshot(s)** — visual geo-localization:
  given one or a short sequence of frames, estimate world coordinates
  without reading them from telemetry. Interesting as a sanity check against
  `Telemetry.x`/`y` ground truth, or as a fallback when telemetry isn't
  trusted.
- **Minimap understanding** — a genuinely different, much lower-noise input
  modality than the main 3D view (small, stable, top-down, no occlusion).
  Could be a cheaper/parallel perception path worth comparing against the
  main-view detector.

## Spatial reasoning / mapping
- **Location-graph pathfinding** — build a graph of interconnected known
  locations and solve movement between them at a level above per-ring
  pursuit (topological/high-level planning vs. the current purely local
  pursuit controller).
- **Camera-angle-independent riding** — steer correctly even when looking
  sideways/away from the direction of travel, instead of assuming forward
  view ≈ direction of travel.
- **Interactive mapping of visited locations** — build up a map
  incrementally from what's been flown through (SLAM-adjacent), rather than
  relying on a fixed known course.

---

Common thread: most of these are either (a) alternate/parallel perception
inputs (minimap, language, coordinate regression) that could be compared
against the baseline CV/ViT ring detector as ablations, or (b) planning
above the current single-target pursuit loop (location graphs, mapping,
view-angle independence). Worth revisiting once Phase 3's baseline gives
something concrete to compare against — see the "hybrid vs. end-to-end" /
ablation discussion from 2026-08-06.