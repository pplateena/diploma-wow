# scripts / mvp — frozen 2026-08-23

The **single-class** perception pipeline. Archived alongside
`data/labels/mvp/` and `data/models/mvp/`, for the same reason: these
scripts, those labels and those checkpoints are one generation, and every
number in `docs/devlog.md` up to 2026-08-23 was produced by exactly this
code.

**Do not modify these to support two classes.** That is what
`scripts/hybrid/` is for. Changing them in place would make the archived
results unreproducible while leaving nothing that reproduces them.

| script | what it does | why it is stage-specific |
|---|---|---|
| `prepare_yolo_dataset.py` | labels → Ultralytics dataset | single class `ring`; hardcoded `HOLDOUT_EPISODES` |
| `train_yolo.py` | fine-tune + holdout table | one confidence axis, best-box-wins, compares against one bbox per frame |
| `train_dino_head.py` | linear/MLP head over frozen DINOv2 | one head, one positive class |
| `fit_dino_centroids.py` | nearest-centroid detector fit | pre-trained-head baseline |
| `sweep_dino_thresholds.py` | threshold sweep for the centroid detector | same baseline |

All of them read `data/labels/mvp/ring_bboxes.json` and write into
`data/models/mvp/`. They still run: the archived label file is now stored in
schema v2, and `labels_io.load_labels` upgrades v1 records in memory while
leaving a derived `bbox` key, which is what these scripts read.

Holdout episodes here are `run5`, `run10`, `run15`, `run20`, hardcoded in
two places that had already drifted apart — which is why the hybrid stage
declares holdouts once, in `data/stages.json`.
