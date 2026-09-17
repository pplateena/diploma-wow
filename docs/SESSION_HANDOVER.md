# Where we are — read this first after a compaction

**Stage `atlas`, generation `g6`. The first DAgger round is complete and evaluated.**
Last updated 2026-09-18.

## State
- **DAgger data**: 36 g6 DAgger episodes over 18 courses, a `correction` and a
  `failure` run each, pruned at pad 10. The 7 pre-g6 `dag_*` episodes were retired
  on 2026-09-18: never trained on, never observed, no labels — their frames were
  deleted (51.6 GiB), `ticks.jsonl` / `policy.jsonl` kept, `frames_deleted` in each
  manifest.
- **Policies** (`data/models/atlas/policies/`): `g6_baseline` (clean only; bit-identical
  to `g6_clean_retrain`), `g6_clean_dag` (9.7% DAgger), `g6_clean_dag_w30` (DAgger
  oversampled to 30%), `g6_clean_dag_w50` (50%).
  **`g6_clean_dag_w30` is the current reference** (owner, 2026-09-17). `w50` is
  unproven: one clean holdout flight, rated "very unstable".
- **Eval flights**: all 19 pruned at pad 30, detections emitted (the variant now
  covers 93 episodes). They are **not in the course plan** — `plan.plannable()`
  refuses any name containing `eval`, and the six rows for eval1–6 were removed.
  The gen5 selection synthesises a row from the name for a *named* eval flight so
  observe/emit can still reach them; discovery cannot.

## Next, as proposed (not yet decided)
Fix the capture stall, then a second DAgger round flown by `w30` and pruned at pad
30 (PROJECT.md §7 V15). Other experiments are in §7 V13–V19.

## Known problems
- **Capture stalls on a nearly full disk.** The frame write is synchronous in the
  live loop (`policy/live_chunked.py:615`) and blocked for up to 488 ms on eval17.
  The loop is unchanged; `mountnav.disk_guard` now refuses to START a recording
  below 50 GB free, which is the case that hurt. A background writer thread
  remains the real fix.
- **The label view on pruned episodes** (fixed 2026-09-18, needs a live test):
  it opens on the first stored tick, shows a blank placeholder where a frame
  was pruned away — never a neighbour's pixels — and **refuses to create a
  label on a tick with no frame** (deleting one is still allowed anywhere).
  Arrows walk stored ticks, `[` / `]` step raw ticks, scrubbing snaps to a
  stored tick, and playback runs takeover span to takeover span. Trim refuses
  on a pruned episode, and the timeline bar grows a third strip showing which
  ticks still have a frame (dense episodes keep the old two-strip layout).
  Open: whether the random-batch labeller should sample DAgger/eval flights at
  all — a data-composition decision.

## Sources of truth
| what | where |
|---|---|
| stage, generation, holdout, policies | `docs/ACTIVE_STAGE.md` |
| metric definitions, and the ring-map research | `docs/METRICS.md` — §12 ideas, §12.1 findings |
| flight cards and their results | `docs/FLIGHT_CARDS.md` (append-only; the `flight-card` skill writes it) |
| the episode format, and what of it is built | `docs/RECORDER_FREEZE.md` (status table at the top) |
| what happened, with numbers | `docs/devlog.md` (append-only) |
| scope, phase plan, open experiments | `PROJECT.md` (Phase 14; §7 Open) |

## Tools
- `scripts/prune_takeover_frames.py` keeps only the frames around takeover spans,
  verified byte for byte; only `frames.bin` changes. DAgger runs use the default
  pad 10, eval flights `--pad 30`. **It needs free space equal to the kept size**, so
  on a full disk run it smallest-kept first.
- Pruned episodes bind frames to ticks through `frames_index.json`, and
  `read_episode` serves them by tick (`SparseFrames`). The detection pass, frame
  cache, chunk extraction and the gen5 trainer all read through it.
- `scripts/score_eval.py` scores flights from ticks and policy rows, so pruning
  changes nothing. `scripts/ring_eval.py` gives per-ring metrics against a marked
  route; only `wild_preserve_stalom` default is marked.
- Training: `scripts/gen5/train_policy_gen5.py`. Its default roots are still gen5 —
  see `docs/TRIVIA.md` for the atlas flags.
- `scripts/dev/audit_episodes.py` checks every episode against its plan row and
  manifest.
