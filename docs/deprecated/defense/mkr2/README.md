# МКР2 — 2026-08-28

Mid-term qualification presentation. 4 min hard limit, 3 min recommended;
delivered script came in at 3:12. Committee Q&A followed, then supervisor
feedback.

## Contents

| File | What it is |
|---|---|
| `deck_final.pdf` | The deck as presented (copy of `final_mkr2.pdf`) |
| `SPEECH_MKR2.md` | Speech script, Ukrainian, per-slide with timings |
| `QNA_MKR2.md` | Anticipated questions in three tiers, traps table, numbers reference |
| `HANDOVER_BRIDGE.md` | Project handover written ahead of the defense |
| `SHOWCASE_EVAL_CARD.md` | Flight card for the footage flown for the demo |
| `figures/` | Deck figures and the exploration variants behind them |
| `tools/` | The scripts that produced the figures |

## figures/

`vakthros_map_clean.png` + `vakthros_map_colorbar.png` are the pair used in the
deck (slide 7) — the map is undecorated so the colorbar can be placed
separately without distorting the aspect ratio. `azure_span_full_map.png` is the
in-game map screenshot everything is drawn over; Vakthros sits at map fraction
(0.713, 0.247). The remaining `vakthros_*` files are the exploration variants
kept for provenance, not for reuse.

## tools/ — recovered, not maintained

These ran from a scratchpad during the prep session and were recovered from the
session transcript afterwards; the scratchpad itself was gone. They are archived
as evidence of how the figures were made, **not** as maintained scripts:

- `ms.py` — mean-shift clustering over takeover onsets, plus `load_vak()`
- `render5.py` — path rendering, imported by `render6`
- `render6.py` — the final figure set; also emits `docs/VAKTHROS_FAILURE_MAP.md`
  from the same computation, so document and picture cannot drift
- `cbar.py` — the horizontal colorbar

Run from the repo root with `tools/` importable, e.g.
`PYTHONPATH=docs/deprecated/defense/mkr2/tools .venv/bin/python -u docs/deprecated/defense/mkr2/tools/render6.py`.
Output paths were updated to this folder when the scripts were archived; that
edit has **not** been re-run and verified. They also read `data/episodes/`, so
they only work where those episodes still exist.

The clustering proper lives in `scripts/takeover_map.py`, which is a real
maintained script — prefer it for any new analysis.
