"""Sticky form state for `live_control_ui.py` (2026-08-26).

The UI is relaunched constantly during a flight evening - a portal session
dies, a model is swapped, the app is restarted between races - and every
knob had to be retyped each time. Same friction, same fix and deliberately
the same shape as `mountnav.viewer.prefs`, which does this for the labeller:
a flat JSON file of scratch UI state, best-effort, never able to stop the app
from opening.

Separate file from the labeller's (`data/live_control_prefs.json`) rather
than shared keys in one: the two apps have no field in common, and a single
store would make one app's malformed write break the other's form.

## What persists, and what deliberately does not

Persisted: the backend, the steering mode, every numeric tuning knob
(`plan_tick_s`, pursuit gains, ensemble settings), the pitch sign, every
checkbox, and the policy checkpoint name.

**Not persisted, on purpose:**

- **The recording name.** It is generated FROM the policy name ("gen"), so a
  remembered one plus a changed policy gives an episode called
  `live_policy_A_1` containing a flight of policy B. This project already
  spent a day on a run named for a model it did not load; the recording name
  is the one field where a stale value writes a lie to disk instead of just
  costing a retype. Blank also makes the UI say "NOT RECORDING" loudly, so
  the failure mode of forgetting is visible, which the reverse is not.
- **The detector panels.** They belong to `viewer.detector_config`, they are
  only shown in pursuit mode (the non-flying path), and their weights fields
  are re-pointed from the stage on every stage change anyway - so a
  remembered path would be a stale model identity with no upside.
- **The stage.** Already persisted, by `stages.set_active_stage`, in
  `data/stages.json` where it is project structure rather than scratch UI
  state. Storing it twice invites the two copies to disagree.

The policy name IS persisted but is **validated on restore**: a checkpoint
that no longer resolves is dropped rather than restored, so a renamed or
deleted model becomes an empty field (the UI's own "not found" path) instead
of a name that looks chosen. Everything persisted is visible on screen and
echoed into the start log line, which is what makes remembering it safe.
"""
from __future__ import annotations

import json
from pathlib import Path

PREFS_PATH = Path("data/live_control_prefs.json")

#: Every key this app is allowed to store. An unknown key in the file is
#: dropped rather than applied - the store is scratch state, so a stale key
#: from an older build must never reach a form field by name alone.
#: Keys the form itself writes on every save. Kept separate from the rest so
#: the two cannot drift: a key here that `_save_prefs` never writes is dead,
#: and one it writes that is missing here is silently discarded on every save.
FORM_KEYS: tuple[str, ...] = (
    "backend", "steering", "policy",
    "plan_tick_s", "k_p", "k_lead", "pitch_sign",
    "ensemble_decay", "ensemble_max",
    "dry_run", "fresh_only", "latency_compensate", "ensemble", "execution",
    "speed_rule",
    # Plan registration of a live recording (2026-09-16). Remembered because a
    # DAgger session flies the same course many times in a row and retyping
    # them is how a run ends up registered under the wrong course.
    "course", "mount", "mode", "section", "regime",
)

#: Read on restore, never written again. `chunked` was the boolean that
#: `execution` replaced when execution became a named mode (2026-08-26); a
#: store written before that change still restores through it.
LEGACY_KEYS: tuple[str, ...] = ("chunked",)

#: Written by the start path rather than by the form, because half of a
#: flight's configuration is only knowable once the checkpoint is open.
#: `last_flight` is the previous flight's full config, for the diff that
#: would have caught the ev4 `ensemble_decay` confound at the moment it was
#: introduced (devlog 2026-08-26 03:00).
DERIVED_KEYS: tuple[str, ...] = ("last_flight",)

PERSISTED: tuple[str, ...] = FORM_KEYS + LEGACY_KEYS + DERIVED_KEYS

#: Keys that are refused even if something writes them. Documented as a list
#: rather than a comment so the exclusion is testable: these are the fields
#: where a remembered value is actively worse than an empty one.
NEVER_PERSISTED: tuple[str, ...] = ("record_name", "stage",
                                    "detector", "fallback_detector")


def load_prefs(path: Path = PREFS_PATH) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def save_prefs(values: dict, path: Path = PREFS_PATH) -> None:
    """Merges `values` over what is stored, and drops anything not in
    `PERSISTED` on the way in - so a caller cannot widen what is remembered
    by passing an extra key, and the exclusions above hold at the boundary
    rather than at every call site."""
    keep = {k: v for k, v in values.items() if k in PERSISTED}
    merged = {**load_prefs(path), **keep}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(merged, indent=2, sort_keys=True))
    except OSError:
        pass    # a read-only data dir must not break a flight


def restorable(stored: dict, policy_exists=None) -> dict:
    """The subset of `stored` that is safe to put back into the form.

    `policy_exists(ref) -> bool` is injected so the check is the UI's real
    resolver (`stages.model_from_ref`) live and a plain predicate in tests.
    Omitting it skips the check, which is only correct when there is nothing
    to resolve against.
    """
    out = {k: v for k, v in (stored or {}).items() if k in PERSISTED}
    ref = out.get("policy")
    if ref and policy_exists is not None and not policy_exists(str(ref)):
        # A checkpoint that has been renamed, archived or deleted. Dropping
        # it lands the user on the stage default; restoring it would show a
        # name that reads as a deliberate choice and fails at Start.
        out.pop("policy")
    return out
