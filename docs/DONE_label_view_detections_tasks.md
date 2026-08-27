# label_view UI tasks, round 2 — raw multi-detection display

Written 2026-08-23 for a fresh session, follow-up to the completed
`docs/label_view_ui_tasks.md` (read its Part 1 glossary first — units,
policy checkpoints, detection cache — it all still applies). Read
`CLAUDE.md`; run `.venv/bin/python -m pytest` before and after (150/150
green as of writing).

## Motivation (user's words, paraphrased)
"It might be useful to run both detections simultaneously and pass both
results if available. For now I want to eyeball them." Today the viewer
shows only each detector's single fused top-1 output — the raw
multi-detection reality (several YOLO boxes, the head's whole score
field) is invisible, and that's exactly where the known failure modes
live (blue/next-ring lock-on, head score saturation). This round makes
the raw outputs visible, color-coded, with several detector setups
displayable at once.

## The three asks
1. **Show ALL YOLO detections** — every box, not the single
   top-confidence one — each with its confidence value.
2. **Show ALL trained-head patches with score metrics** — the per-patch
   score field, not just the final localized circle.
3. **Color-coded, multi-config comparison interface** — same UX shape as
   the already-implemented prediction comparisons: the user can add
   several detector setups at once, each with its own color, and eyeball
   them side by side on the frame.

## How to get the raw data (Part 1 — plumbing)

**Do NOT change the `Detector` protocol** (`detect(Frame) -> Perception`
is single-target by design and shared by the whole online loop). Add
viewer-side "rich detection" helpers instead — a small importable module
(suggest `src/mountnav/viewer/rich_detections.py`) so it's testable
without Tk.

- **All YOLO boxes**: the pattern already exists in
  `scripts/cache_detections.py :: yolo_boxes(model, image, device)` —
  `YoloRingDetector.model.predict(image, conf=<floor>, ...)`, then every
  `result.boxes` row -> normalized (u, v) center + conf (and box size if
  you want to draw true rectangles — fine for *display*; size is only
  excluded from *policy inputs*). Use a low display floor (e.g. 0.10,
  same as the cache) with a slider, so the user can see sub-threshold
  candidates too. Either call the underlying `.model` from the viewer
  helper or add an additive `all_boxes(frame)` method to
  `YoloRingDetector` (`src/mountnav/perception/yolo_head.py`) — additive
  method preferred, with a unit test using a fake model result.
- **All head patches**: `mountnav.perception.dino_head` has the pieces:
  `extract_patch_grid(model, processor, image, DEFAULT_GRID_TARGET)` ->
  (patches[N, dim], gh, gw); score field = `torch.sigmoid(head(patches))`
  (see `TrainedHeadDetector.detect` for the exact call shape). The grid
  maps to the image as gh x gw equal cells (that mapping is exactly what
  `localize_from_scores` uses — reuse its geometry, don't reinvent).
  Display: per-cell overlay with alpha proportional to score above a
  display threshold (slider, default the detector's own
  `DEFAULT_SCORE_THRESHOLD` 0.96 but user-lowerable to see the field's
  structure); show the numeric score on hover or for the top-k cells.
  Remember the score field is SATURATED (median 0.995 on true rims —
  devlog 2026-08-21) — a linear alpha ramp will look binary; map through
  the display threshold (e.g. alpha ~ (score - thr)/(1 - thr)).
- **Perf**: DINOv2 forward is ~10ms GPU but the model load is seconds —
  reuse the existing background-worker + per-epoch cache pattern
  (`_request_detection` / `_launch_detection` in `timeline_screen.py`);
  rich results should be cached per (config epoch, frame_idx) exactly
  like `Perception`s are today. `data/policy_cache/<ep>.jsonl` already
  holds all YOLO boxes (floor 0.10) for cached episodes — a fast path
  for those episodes, but the head's full score grid is NOT cached
  there (too big); compute on demand.

## UI shape (Part 2)

Mirror the prediction-comparison machinery the previous round built —
`src/mountnav/viewer/comparison.py` (pipelines exposing
`.id/.name/.color/.predict`, `next_color(n)`) and `timeline_screen.py`'s
`self._comparisons` list + `_add_comparison` (~line 418+) + per-entry
remove buttons. Add the analogous "detection displays" list:

- Each entry snapshots the current detector panel config (either panel)
  plus a display mode: `boxes` (YOLO-kind configs) or `patch-scores`
  (trained/dino-kind configs), gets `next_color(...)`, renders on the
  main canvas via canvas.py's fit/scale mapping.
- Within one YOLO entry: all boxes in the entry's color, confidence
  printed at each box, visual weight (line width or alpha) proportional
  to confidence, so the top box is obvious but rivals are visible —
  the blue-ring lock-on case is literally two similar boxes; make that
  situation legible.
- Within one head entry: the cell overlay described above, in the
  entry's hue.
- Legend listing entries (name = weights stem + mode), same as the
  comparison legend. The existing single fused-detection overlay stays
  as-is (it shows what the *live loop* would act on — different question).

## Context for why (not to implement now)
This eyeballing feeds a planned decisioner direction: run BOTH detectors
every tick and pass both results (all candidates) into the policy's
input vector, letting it learn disambiguation instead of a hand-written
fusion rule. The viewer work is the exploration step for that — so
favor honest raw display over pre-filtered prettiness.

## Conventions
- Pure logic (box extraction, score-grid computation, color assignment)
  in importable modules with tests; Tk only renders.
- Screen coords [-1,1] origin center; images RGB; `.venv/bin/python`.
- Update `docs/devlog.md` with what was done + any real bugs found.
