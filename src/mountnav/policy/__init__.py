"""Chunked action policy (behavioral cloning) — the thesis's decision module.

New infrastructure by design (2026-08-22, see docs/devlog.md): reuses the
recorded-episode format, the V7 counts-per-degree calibration, and (later)
the capture/actuation stack, but is NOT a retrofit of Tracker/PurePursuit —
the policy predicts a *chunk* of future mouse actions from an observation,
trained on recorded human runs.
"""
