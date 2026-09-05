# Retired: the `mvp` stage — 2026-09-05

The single-class ring pipeline, frozen 2026-08-23 and **deleted 2026-09-05**.
It produced every number in `docs/devlog.md` from 2026-08-07 to 2026-08-21.

## Why it was deleted rather than kept frozen

`data/stages.json` and `data/models/mvp/README.md` both said the stage was kept
so those numbers stayed **reproducible**. That stopped being true on
2026-09-05, when the same retirement deleted `run1`-`run20` — every episode the
stage was trained and scored on. Frozen artifacts that cannot reach their own
inputs reproduce nothing; they only look like they can, which is the failure
mode this project spent the week clearing out.

The numbers themselves are unaffected. They live in `docs/devlog.md`,
2026-08-07 -> 2026-08-21.

## What was deleted — 13 files, 288 MB

| file | bytes |
|---|---:|
| `heads/dino_linear_full.pt` | 3,669 |
| `heads/dino_linear_smallset.pt` | 3,629 |
| `heads/dino_mlp_full.pt` | 101,579 |
| `policies/policy_frame_h8_clean.pt` | 45,332,003 |
| `policies/policy_hybrid_h8_clean.pt` | 45,402,687 |
| `policies/policy_hybrid_h8_clean_topk3.pt` | 45,406,871 |
| `policies/policy_hybrid_h8_optimal.pt` | 45,402,887 |
| `policies/policy_resnet18_h8_alldata.pt` | 45,331,501 |
| `policies/policy_resnet18_h8_optimal.pt` | 45,332,653 |
| `policies/policy_vector_h8_clean.pt` | 85,961 |
| `policies/policy_vector_h8_clean_topk3.pt` | 311,121 |
| `yolo/yolo_nano_full.pt` | 6,233,770 |
| `yolo/yolo_small_full.pt` | 22,502,954 |

## What was NOT deleted

- **`data/labels/mvp/ring_bboxes.json`** (434 KB,
  1582 records — the single-class label set, 1389 of them carrying a bbox.
  Kept because it is human labelling work and costs almost nothing to hold.

  **Its own README's span is wrong.** That file says `run1`-`run20` only; the
  records actually cover 25 distinct episodes — 19 `run*` (**`run14` is
  absent**) plus `live1`, `live2`, `live3`, `live_dino_linear`,
  `live_yolo_nano_full_dino_linear_full_1` and `run_control`, i.e. **123
  records outside the `runN` set**. Verified against the file 2026-09-05; the
  README below is reproduced as written, error included.

  **It is nonetheless unusable.** Every episode it points at is gone, so all of
  it is orphaned in exactly the way the 23 stray records in the hybrid label
  file are. It is a record of what was labelled, not a dataset. The detector
  training set that *does* survive is `data/vision/` — 1,364 frames lifted out
  of the hybrid two-class set before the deletion.

- `data/policy_cache/mvp/` (2.5 MB) — cached chunks, same status.

## The stage README, verbatim

Deleted with the tree. The only account of what these checkpoints were and what
constraint governed them.

---

# models / mvp — frozen 2026-08-23

Everything trained before the two-class split. **Archived: do not retrain
into this directory.** These are what every number in `docs/devlog.md` up
to 2026-08-23 was measured with; overwriting one makes those numbers
unreproducible.

All of them consume the single-class label set in
`data/labels/mvp/ring_bboxes.json` (1582 labels, 1389 with a bbox, run1–run20
only — **zero on run21–25**), directly or through a detector that did.

## Layout

    yolo/       YOLO detector weights
    heads/      DINOv2 patch heads
    policies/   chunked action policies

Grouped by kind since 2026-08-23 (`mountnav.stages.KIND_DIRS`) - this
directory had reached nine files of three kinds and gains three more per
retrain. Two levels, not three: a policy's architecture is already in its
filename and inside the checkpoint, so a `policies/vector/` level would add
nesting without information and would separate variants that exist to be
compared. `stages.model_path()` routes by filename prefix, so nothing
needs to know the layout.

## Detectors

| file | what it is | known state |
|---|---|---|
| `dino_mlp_full.pt` | MLP head (hidden 64) over frozen DINOv2-small patch embeddings | **The head actually flown.** Retrained 2026-08-21 on 873 labels. Operating point `score_threshold=0.96`, `region_threshold=0.95`, `size_threshold=0.995` — all swept, see `perception/trained_head.py`. Holdout: fp_rate 0.32 at ~74% recall, position 27.5/22.1px, size 21.0px. |
| `dino_linear_full.pt` | Linear probe, same backbone/labels | Underperformed the MLP; kept as the ablation point ("is a linear probe enough?" — no). |
| `dino_linear_smallset.pt` | Linear probe on the earlier 493-label set | Superseded by `dino_linear_full`. Historical only. |
| `yolo_nano_full.pt` | YOLOv-nano fine-tuned on the same labels, single class `ring` | **The YOLO actually flown.** Supervisor-requested comparison. Wins per-frame metrics but fails live: loses the ring across time, prefers the next/blue ring, off-label failures. `conf_threshold=0.25` from the holdout sweep (fp_rate 0.08 at ~74% recall). |
| `yolo_small_full.pt` | Same, small backbone | Marginally better per-frame, ~3x slower. Not flown. |

Measured latency (2026-08-23, 3070, 1920×1072, 200 real frames):
YOLO nano 8.2ms; DINO head 50.9ms as originally written, **8.4ms** with the
GPU-preprocessing + fp16 path that is now the default. The old devlog figure
of "~10ms" for the head was the GPU forward alone.

## Policies

All are chunked action policies (horizon 8, ~21ms/step) predicting
`(dyaw, dpitch)` in degrees. `meta` inside each checkpoint carries its
`feature_config`, normalization stats, and training provenance — read that
rather than trusting the filename.

| file | inputs | known state |
|---|---|---|
| `policy_hybrid_h8_clean.pt` | ResNet18 frame + 13-col detection/telemetry vector | **Best so far — flew a full course** (run21's course, 4 human corrections, "95% capable"). First course completion in the project. Fails on multi-ring frames and degrades when no ring is visible. |
| `policy_vector_h8_clean.pt` | 13-col vector only, no pixels (20,368 params) | "Very precise and snappy, yaw is addressed" live, but blind without a detection. Half of the "both models function as 1 leg" pair. |
| `policy_frame_h8_clean.pt` | ResNet18 frame only | Stable but weak yaw. The other leg. |
| `policy_hybrid_h8_optimal.pt` | hybrid, trained on the `optimal` section | Superseded — `optimal` is the contaminated section. |
| `policy_resnet18_h8_optimal.pt` | frame, `optimal` section | Superseded, same reason. |
| `policy_resnet18_h8_alldata.pt` | frame, all sections | Trained ~75% on deliberately-bad demonstrations; behavioural cloning copied that faithfully. Kept as the data-quality ablation point. |

**Caveat on every holdout number involving `run5`:** run5 is contaminated
(camera rotated via LMB mid-run). Treat those as provisional.

## Known open issues carried into `hybrid`

- Yaw is timid because MSE regression-to-the-mean makes hedging optimal:
  models emit 41–68% of human turn amplitude. Needs L1 or a discretized loss.
- `age_s` is z-scored against a train std of 0.020, so a live detection gap
  >0.33s feeds z=+25..+100 into a linear layer — the likely cause of
  "confusement when no ring available" on vector/hybrid.
- The hybrid is not best-of-both: its yaw statistics match the frame model
  exactly, because the 512-wide image branch drowns the 64-wide vector branch.
- Offline chunk RMSE has failed three times to predict live behaviour.
  Judge closed-loop.
