---
paths:
  - "src/mountnav/**/*.py"
  - "scripts/**/*.py"
  - "tests/**/*.py"
---
# Working in the Python tree

Run everything through `.venv/bin/python`, never a bare `python3`. GPU torch
and the exact dependency set live only there. Full suite: `.venv/bin/python -m
pytest`, ~90s — background it.

**Frozen dataclass schemas (`mountnav.schemas`) are the real contract.**
Changing a field of `Frame`, `Perception`, `NavTarget`, `Action`, `Tick` or
`Telemetry` is a breaking change to the recorded-episode format, not a local
edit. Construct a new instance; never mutate one in place.

**No cross-stage fallback, deliberately.** `data/{labels,models,policy_cache}/
<stage>/` partitions every artifact, and `mountnav.stages` is the only thing
that knows the layout — `default_model(kind, stage)` and `model_path(name,
stage)` resolve paths so no call site hardcodes one. A silent fallback is how
"which labels was this trained on" became unanswerable. Do not add one back.

**A module in the online loop degrades rather than raising.** A failed
telemetry decode yields `telem=None`, not an exception.

**Units and conventions.** Screen coordinates are normalized `[-1, 1]` from
screen centre. Timestamps are `time.perf_counter()`. Angles are degrees past
the telemetry decoder. Images are RGB `uint8` `(H, W, 3)` outside OpenCV call
boundaries. Mouse deltas are raw evdev counts — multiply by `DEG_PER_COUNT`
(0.1253) to get degrees, or the number is ~8× wrong.

**`src/mountnav/fields.py` is generated.** Edit `addon/MountNavTelemetry/
fields.lua` and run `scripts/gen_fields.py`. Never hand-edit the generated file.

**Never test `PickerScreen` against the real `label_view_prefs.json`.**
Monkeypatch `picker.load_prefs` / `picker.save_prefs` to a tmp path — not
`PREFS_PATH`, which is read at import time.
