# scripts / hybrid — active

The **two-class** perception pipeline (`current` / `next`). New scripts
rather than edits to `scripts/mvp/`, for the same reason the models and
labels were stashed: those scripts, labels and checkpoints are one frozen
generation, and changing them in place would make every archived number
unreproducible while leaving nothing that reproduces them.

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
