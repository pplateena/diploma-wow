"""What is about to be flown, in one place (2026-08-26).

Written after a real analysis failure. Seven `ev4_*` flights were compared
against the previous `ev2`/`ev3` generation and two model-side changes were
credited with halving yaw oscillation. `ensemble_decay` had silently differed
between the two generations - 1.0 everywhere in ev2/ev3, 0.3 everywhere in
ev4 - and it was found hours later by diffing manifests by hand. Weights are
`exp(-decay * i)` over plan age, so 0.3 averages many more plans than 1.0.
Then a single-step flight of an unchanged checkpoint measured **2.80 -> 1.02
yaw reversals per second** against chunked+ensemble, larger than every
model-side effect measured that week. The setting nobody was watching turned
out to dominate the metric the whole comparison rested on (devlog 2026-08-26
03:00 and 03:20).

The fix is not another comment. It is that **one list defines what changes
behaviour**, and the pre-flight summary, the changed-since-last-flight diff
and the episode manifest are all derived from it. A setting that is added to
the app and not to `FIELDS` is invisible in all three at once, which is a
failure loud enough to notice; a setting in `FIELDS` cannot be in the log and
missing from the manifest, which is the shape of the failure that happened.

Deliberately free of Tk and of the app: it takes a plain dict of values and
returns strings, so what a flight WAS is testable without flying one.
"""
from __future__ import annotations

from dataclasses import dataclass

#: Marker lines around the summary. Fixed strings, because the point is that
#: a flight's configuration can be recovered from a transcript with `grep -A`
#: and nothing else.
HEADER = "======== FLIGHT CONFIG ========"
FOOTER = "==============================="


@dataclass(frozen=True)
class Field:
    """One behaviour-affecting setting.

    `key` is the manifest key as well as the summary label's source, so the
    two cannot drift: `verify_manifest` checks a manifest against this list.
    """
    key: str
    label: str
    group: str
    #: Executor settings. Marked in the diff because they are the ones that
    #: change without anyone deciding to change them - they live in the form,
    #: not in the checkpoint, so nothing about the model records them.
    volatile: bool = False


#: Groups in print order. `execution` is deliberately not last.
GROUPS = ("policy", "perception", "execution", "steering", "io")

FIELDS: tuple[Field, ...] = (
    Field("policy", "policy", "policy"),
    Field("policy_kind", "kind", "policy"),
    Field("horizon", "horizon", "policy"),
    Field("perception", "perception", "perception"),
    Field("detections", "detections", "perception"),
    Field("gate", "gate", "perception"),
    Field("gate_alpha", "gate alpha", "perception"),
    Field("gate_tau", "gate tau", "perception"),
    Field("sensor_mismatches", "SENSOR DRIFT", "perception"),
    Field("execution", "execution", "execution", volatile=True),
    Field("temporal_ensemble", "ensemble", "execution", volatile=True),
    Field("ensemble_decay", "ensemble decay", "execution", volatile=True),
    Field("ensemble_max_plans", "ensemble max plans", "execution", volatile=True),
    Field("latency_compensate", "latency compensate", "execution", volatile=True),
    Field("plan_tick_s", "plan tick s", "execution", volatile=True),
    # pursuit-mode steering; absent from a policy flight's values
    Field("detector", "detector", "steering"),
    Field("weights", "detector weights", "steering"),
    Field("fallback_detector", "fallback detector", "steering"),
    Field("k_p", "k_p", "steering", volatile=True),
    Field("k_lead", "k_lead", "steering", volatile=True),
    Field("steer_on_fresh_detection_only", "fresh detections only", "steering",
          volatile=True),
    Field("pitch_sign", "pitch sign", "io", volatile=True),
    Field("counts_per_degree", "counts per degree", "io"),
    Field("backend", "capture backend", "io"),
    Field("toggle_key", "arm key", "io"),
    Field("record_on_arm", "record from arm", "io"),
    Field("recording", "recording", "io"),
    Field("dry_run", "INJECTION", "io", volatile=True),
)

_BY_KEY = {f.key: f for f in FIELDS}

#: Keys a policy flight must carry. Checked against a built manifest so a
#: setting cannot be shown in the log and then missing from the only durable
#: record of the flight - which is what made the ev4 confound take hours to
#: find rather than minutes.
REQUIRED_POLICY_KEYS: tuple[str, ...] = (
    "policy", "policy_kind", "horizon", "perception",
    "execution", "temporal_ensemble", "ensemble_decay", "ensemble_max_plans",
    "latency_compensate", "plan_tick_s",
    "pitch_sign", "counts_per_degree", "backend", "toggle_key",
    "record_on_arm", "dry_run",
)


def _render(key: str, value) -> str:
    """One value, rendered so a reader cannot mistake it.

    `dry_run` is inverted into `INJECTION: REAL / NONE (dry run)` on purpose:
    "dry_run: False" is a double negative in the one place where misreading
    it means an evening of flights that steered nothing.
    """
    if key == "dry_run":
        return "NONE (DRY RUN)" if value else "REAL"
    if key == "recording":
        return str(value) if value else "NOT RECORDING"
    if key == "sensor_mismatches":
        return "; ".join(value) if value else "none"
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None:
        return "-"
    return str(value)


def summary_lines(values: dict) -> list[str]:
    """The whole flown configuration as a greppable block.

    Only keys present in `values` are shown, so a policy flight and a pursuit
    flight each print their own settings without either carrying the other's
    as blanks.
    """
    out = [HEADER]
    for group in GROUPS:
        rows = [(f, values[f.key]) for f in FIELDS
                if f.group == group and f.key in values]
        if not rows:
            continue
        for field, value in rows:
            out.append(f"  {field.label:<22}{_render(field.key, value)}")
    out.append(FOOTER)
    return out


def snapshot(values: dict) -> dict:
    """The subset worth remembering for the next flight's comparison."""
    return {f.key: values[f.key] for f in FIELDS if f.key in values}


def changed_lines(previous: dict, current: dict) -> list[str]:
    """What differs from the last flight, executor settings marked.

    The line that would have caught the ev4 confound at the moment it was
    introduced rather than hours after the conclusions were drawn. It reports
    EVERY change, not only surprising ones: a changed policy legitimately
    drags perception and gate with it, and seeing that whole set is what makes
    an unexpected extra line stand out.

    A key present in one snapshot and not the other counts as a change - a
    field that appears or disappears is a mode switch, which is exactly the
    kind of difference worth seeing.
    """
    if not previous:
        return []
    out = []
    for field in FIELDS:
        was, now = previous.get(field.key, ...), current.get(field.key, ...)
        if was == now:
            continue
        if was is ... and now is ...:
            continue
        mark = "!" if field.volatile else " "
        out.append(f"  {mark} {field.label:<22}"
                   f"{_render(field.key, None if was is ... else was)} -> "
                   f"{_render(field.key, None if now is ... else now)}")
    if not out:
        return []
    return ["changed since the last flight "
            "(! = executor/form setting, not from the checkpoint):", *out]


def warnings(values: dict) -> list[str]:
    """Loud, never blocking. Every number here is measured, not guessed."""
    out = []
    if values.get("dry_run"):
        out.append("DRY RUN - the policy will steer NOTHING. Nothing is "
                   "injected, and the recorded episode will show zero "
                   "commanded motion.")
    if values.get("execution") == "single_step" \
            and values.get("perception") == "v2":
        out.append("single-step execution with v2 perception measured 32.5 Hz "
                   "against 45.6 Hz chunked on the identical checkpoint, and "
                   "2.80 vs 1.02 yaw reversals/s (devlog 2026-08-26 03:20). "
                   "v2 runs YOLO with NMS off plus both heads inline; chunked "
                   "mode hides that on the inference thread.")
    if values.get("execution") == "chunked" \
            and values.get("temporal_ensemble") is False:
        out.append("chunked WITHOUT the temporal ensemble: the 2.80 -> 1.02 "
                   "yaw-reversal measurement compared single-step+no-ensemble "
                   "against chunked+ensemble, so this combination is the one "
                   "cell of that comparison never flown.")
    if values.get("sensor_mismatches"):
        out.append("SENSOR DRIFT - the detector weights are not the ones that "
                   "produced this policy's training detections; see the lines "
                   "above.")
    return out


def form_banner(values: dict) -> tuple[str, bool]:
    """The always-visible "about to fly" line, and whether it is a warning.

    Only the settings the FORM owns - the checkpoint-derived half is not
    known until the policy loads, and a banner that went blank while a model
    loaded would be worse than one that never claimed to know. These are also
    exactly the settings that drift, since nothing about the checkpoint
    records them.
    """
    if values.get("steering") == "pursuit":
        body = (f"pursuit  k_p={_render('k_p', values.get('k_p'))}  "
                f"k_lead={_render('k_lead', values.get('k_lead'))}")
    else:
        execution = values.get("execution", "single_step")
        if execution == "chunked" and values.get("temporal_ensemble"):
            execution += (f" + ensemble(decay "
                          f"{_render('ensemble_decay', values.get('ensemble_decay'))}"
                          f", max "
                          f"{_render('ensemble_max_plans', values.get('ensemble_max_plans'))})")
        elif execution == "chunked":
            execution += " (no ensemble)"
        body = (f"{values.get('policy') or 'no policy chosen'}  |  {execution}"
                f"  |  plan_tick {_render('plan_tick_s', values.get('plan_tick_s'))}")
    if values.get("dry_run"):
        return f"DRY RUN - NOTHING WILL BE INJECTED   |   {body}", True
    return f"about to fly:  {body}", False


def verify_manifest(manifest: dict,
                    required: tuple[str, ...] = REQUIRED_POLICY_KEYS) -> list[str]:
    """Required keys the manifest does not carry.

    The manifest is the only durable record of what a flight actually was -
    every conclusion drawn later is re-derived from it - so "shown in the log"
    is not good enough on its own. Returned rather than raised: refusing to
    fly over a missing provenance key would be the wrong trade at the moment
    somebody is standing at a race start.
    """
    return [k for k in required if k not in manifest]
