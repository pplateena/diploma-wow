Catch-up snapshot: perception_v2, gen5 policy pipeline, speed rule

Git maintenance lapsed under deadline. Rather than invent a history that
never existed, this is one commit covering everything since ecdfaa2.

Perception
- src/mountnav/perception_v2/: observe -> select -> emit. The GPU pass keeps
  every box and the full patch grid; selection is a pure function over that.
  Storing stage 2 raw is what makes any threshold or rule re-derivable
  offline, without a GPU and without re-observing.
- scripts/perception/ drives it and derives its constants from labels.
  scripts/hybrid/ trains the two-class (current/next) YOLO and DINO heads.
- scripts/mvp/ is the frozen single-class pipeline, moved unmodified so the
  devlog numbers up to 2026-08-23 stay reproducible.

Policy
- src/mountnav/policy/: chunked action policy (behavioural cloning),
  features_v2 as a flat read of an already-decided detection, two-thread
  chunked live execution.
- scripts/gen5/: the current pipeline. train_policy_gen5 runs its composition
  check last, over the union of all three episode doors, so no flag can add
  an episode behind the filter's back.

Actuation
- Rule-based speed controller and its own isolated live session; the
  speed-test mode now records episodes in the standard format.
- live_control_ui.py: one persistent connection, detector and policy
  selection, flight config, prefs.

Dataset
- Audit found 40.5% of the g3/g4 training set was data the rules exclude,
  entering through --add-episodes and --holdout, and that the section labels
  were inverted: the pool named `optimal` was the worst flying in the set.
  19 runs retired from training. course_plan_gen5.json is the live plan;
  course_plan.json is the archive.
- compact_takeover.py --mode labels-only: 257.6 GiB freed, labels remapped on
  seq and verified against the frames they were drawn on.
- stages.py / stages.json: labels, models and caches partitioned per
  generation, with no cross-stage fallback.

Tooling
- label_view.py grew targeting, comparison, label review, variants, trim and
  prefs.
- Tests: 21 files at ecdfaa2 to 67, 1070 passing.

.gitignore extended to cover the derived data trees (frame_cache 18 GiB,
observations, detections), tool-written .bak files, per-machine UI prefs and
the scratch screenshots at the repo root. README rewritten as a map of the
repo rather than a one-line stub.
