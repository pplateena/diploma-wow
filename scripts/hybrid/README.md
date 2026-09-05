# scripts / hybrid — active

The **two-class** perception pipeline (`current` / `next`). Built as new
scripts rather than edits to the single-class `scripts/mvp/` pipeline, so that
one frozen generation stayed reproducible while the next was built beside it.

`scripts/mvp/` was retired on 2026-09-05, once the episodes it was measured on
were deleted and it could no longer reproduce anything. The separation still
stands as the reason this directory exists.

| script | what it does |
|---|---|
| `prepare_yolo_dataset.py` | labels → 2-class Ultralytics dataset, split by episode using the stage's declared holdout |
| `train_yolo.py` | fine-tune + **per-class** holdout metrics |
| `train_dino_heads.py` | one DINOv2 patch head **per class**, sharing one backbone forward |

Everything is `--stage`-aware and reads holdouts from `data/stages.json`,
never a constant in the file — the two mvp scripts each carried their own
copy and had already drifted apart.

## Two heads, not one two-output head

The DINOv2 backbone forward (5.2ms) is shared; an extra MLP over the same
patch grid costs ~0.05ms, so the second head is nearly free. Separate heads
also carry independent thresholds, which `current` and `next` will need —
their precision/recall tradeoffs are nothing alike.

Each head's negatives include **the other class's boxes**, so the `current`
head is explicitly taught to reject `next` rings instead of never having
seen one. That is the multi-ring lock-on failure the two-class split exists
to fix, and this is where it gets fixed.

## Usage

    .venv/bin/python scripts/hybrid/train_dino_heads.py
    .venv/bin/python scripts/hybrid/prepare_yolo_dataset.py
    .venv/bin/python scripts/hybrid/train_yolo.py --epochs 150

Outputs land in `data/models/hybrid/` as `dino_head_current.pt`,
`dino_head_next.pt`, `yolo_2class.pt`.
