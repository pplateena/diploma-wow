"""Sticky UI values for `label_view.py` (2026-08-24).

Labelling is done in long sessions of many small batches, and re-typing the
same batch size, section split and toggles before every one of them is the
kind of friction that quietly changes *what gets labelled* - the path of
least resistance becomes "accept whatever the form defaults to". So the
form remembers what was last used.

Deliberately **not** in `data/stages.json`: that file declares the stages,
their holdouts and which one is active - it is checked-in project structure
that other people's runs depend on. Scratch UI state does not belong in it
and would make every labelling session dirty the git tree.

Flat rather than per-stage. Stage switches are rare next to batch creation,
and a per-stage store would silently hand you a different form after a
switch - a surprise that is worse than the one it prevents.

Best-effort by design: a missing, unreadable or malformed file yields `{}`
and the caller's own defaults. A preferences file must never be able to stop
the labeller from opening.
"""
from __future__ import annotations

import json
from pathlib import Path

PREFS_PATH = Path("data/label_view_prefs.json")


def load_prefs(path: Path = PREFS_PATH) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def save_prefs(values: dict, path: Path = PREFS_PATH) -> None:
    """Merges `values` over what is stored, so one screen writing its own
    keys cannot wipe another's."""
    merged = {**load_prefs(path), **values}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(merged, indent=2, sort_keys=True))
    except OSError:
        pass    # a read-only data dir must not break labelling
