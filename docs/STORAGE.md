# Storage optimisation — what to do, when the time comes

Notes for a decision nobody has taken yet. Everything below was measured on
2026-09-18; none of it has been applied to the dataset. This file holds the
options and the numbers, not the argument for them.

## Where the space is

| section | episodes | `frames.bin` |
|---|---|---|
| clean-optimal | 38 | **714.9 GiB** — dense, the bulk |
| dagger | 36 | 249.4 GiB — already pruned to ~28% |
| eval | 19 | 103.1 GiB — already pruned to ~22% |
| archived | 3 | 42.5 GiB |
| **total** | 96 | **1,109.8 GiB** |

One frame is 1920×1072×3 = 6.17 MB. The 144×256 cache that policy training
actually reads is **35.3 GiB** for everything — full-resolution frames exist for
labelling, the detector observe pass, and the label view, and for nothing else.

## The three tiers worth having

**1. Detector-facing frames → 960×536 (4×).** 960 is the largest size any
machine consumer reads: `train_yolo.py --imgsz` defaults to 960, DINO takes
252×448, the policy 144×256. Measured with `scripts/dev/downscale_episode.py`:
one clean-optimal episode went 17 G → 4.2 G, and 32 sampled frames re-derived
from the source matched. 1920→960 is an exact halving, so `INTER_AREA` is a 2×2
box average — deterministic, no resampling phase.

**2. Archive → lossless video (4.9×, reversible).** `x264 -qp 0` reached 1.25
MB/frame and **FFV1 decoded back bit-identical to the original** (verified with
`cmp`). An episode is fully reconstructable from a video plus `ticks.jsonl`,
`policy.jsonl`, `manifest.json` and an index mapping video frame → tick —
`frames_index.json` already is that index for pruned episodes.

**3. Cold archive → lossy video (83–293×),** only where re-deriving detections
or labels will never be needed again.

| option | MB/frame | saving |
|---|---|---|
| zlib / PNG lossless, per frame | 3.12 / 2.25 | 2.0× / 2.7× |
| FFV1 lossless video | 1.96 | 3.1× |
| **x264 `-qp 0` lossless video** | **1.25** | **4.9×** |
| JPEG q95 / WebP q95 | 0.50 / 0.38 | 12× / 16× |
| **960w raw** | **1.54** | **4.0×** |
| 960w WebP q95 / JPEG q90 | 0.11 / 0.09 | 56× / 68× |
| H.264 crf18 / crf23 | 0.075 / 0.032 | 83× / 192× |
| H.265 crf24 | 0.021 | 293× |
| 960w H.264 crf20 | 0.013 | 467× |

## What 960 costs

**The detector: nothing measurable.** `scripts/dev/compare_resolution_detections.py`
over 450 frames (clean-optimal + holdout + DAgger), full resolution vs 960 wide,
through the same `select` + `emit` pair `emit_gen5.py` runs:

| class | presence agreement | only full | only 960 | duv mean | duv p95 |
|---|---|---|---|---|---|
| current | 98.9% | 2 | 3 | 0.0016 | 0.0010 |
| next | 99.1% | 4 | 0 | 0.0038 | 0.0153 |

Mean raw YOLO boxes per frame: 13.39 both ways. The handful of large `duv`
values (up to 0.27) are the selector choosing a *different ring*, not a jittered
centre — the known multi-ring ambiguity, tipped by a small score change.

**The labeller: acceptable.** Owner, 2026-09-18, after opening a 960 copy in the
label view: *"960 is plausible next step, it worse quality and bit blocky of
course, but feeling is same pretty much and rings are clear."*

## Keep at full resolution

- **The 1,364 labelled frames** in `data/vision/`. They are the detector's
  ground truth; compressing them compresses what everything else is measured
  against.
- Anything a **future higher-resolution detector** might train on. 960 is a
  ceiling chosen from today's consumers.

## Before converting the dataset

1. Re-run the resolution comparison over more episodes and more frames than the
   450 used here, and include every course — detection rates differ by course
   (vakthros is the known low one, PROJECT.md §7 V11).
2. Decide whether labelling continues at full resolution. If new labels are
   drawn on 960 frames, the label records' `uv` are normalised and portable, but
   the frames they were judged on are not the ones in `data/vision/`.
3. Check the consumers that memmap `frames.bin` directly, and the frame-cache
   staleness key (`frame_cache` rejects a cache whose frame count no longer
   matches the manifest — a resolution change does not alter the count).
4. Convert a course, verify, and keep the source until the verification passes —
   the `extract_vision_store.py` / `verify_vision_store.py` pattern. The check
   cannot be run once the source is gone.
5. Decide what happens to `frame_shape` in the manifest and whether a downscaled
   episode may share a name with its source. `downscale_episode.py` writes
   `archived_from` / `downscale_factor` / `archive_note` so the two can never be
   confused.

## Tools that already exist

| tool | what it does |
|---|---|
| `scripts/dev/downscale_episode.py` | half-resolution copy, with a sampled re-derivation check |
| `scripts/dev/compare_resolution_detections.py` | detector agreement, full vs 960 |
| `scripts/prune_takeover_frames.py` | keep only the frames around takeover spans (already applied to every DAgger and eval flight) |
| `scripts/extract_vision_store.py` / `verify_vision_store.py` | lift labelled frames out before retiring an episode, and verify while both copies exist |

## Scratch left behind

`data/episodes/apex960_default_opt1` — a 960 copy of `g6_apex_default_opt1`
made for the label-view check. Not in the plan, not trainable, safe to delete.
