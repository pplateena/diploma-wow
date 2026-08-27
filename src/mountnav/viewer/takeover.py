"""Which frames of a policy recording count as a human "takeover"
(2026-08-24) - see docs/TAKEOVER_DATA.md, verified end-to-end there against
`data/episodes/live_policy_hybrid_gated_ts4_1`.

**Two different notions exist; a timeline band wants the narrower one.**
`ticks.jsonl`'s `action.state == "TAKEOVER"` (equivalently `source ==
"human"`) also lights up every disarmed stretch, including the idle period
before arming - not an intervention. The `policy.jsonl` sidecar's own
`takeover` field is the deliberate LMB grab specifically (identical to
`ticks.jsonl`'s `action.mouse_left`), which is the "the human intervened
here" signal a timeline should show.

The sidecar only exists for policy-driven live-control sessions
(`mountnav.policy.live`/`live_chunked`) - a human-demonstration or replay
episode has no `policy.jsonl` at all, so `load_policy_log` returns "nothing
here" for those without needing to know what kind of episode it has.

**Recorder episodes (2026-08-27).** `scripts/record_ui.py` now marks held-LMB
ticks too - the human flies into a mistake on purpose and holds LMB through
the recovery, so a `clean-bad` run says which frames are the recovery. Those
recordings have no sidecar, so `takeover_frames` falls back to `ticks.jsonl`'s
`action.mouse_left`, which this file's own note above says is *identical* to
the sidecar's `takeover` field - the same narrow "the human grabbed the
controls here" signal, from the only file that has it. The fallback is reached
only when there is no sidecar AT ALL: a policy episode's answer still comes
from `policy.jsonl` and is unchanged, including when that sidecar is empty.
Note it is `mouse_left` that is read, never `state == "TAKEOVER"` - the
broader notion this module exists to avoid.

`load_policy_log` also carries `predicted_deg_s`/`commanded_deg_s` per frame
- what the policy wanted vs. what actually got sent (`[0, 0]` during
takeover) - so a caller can show both alongside the recorded action: what
was predicted but not inserted because of takeover, and what was inserted
instead (docs/TAKEOVER_DATA.md "Comparing intent against action").
`human_counts` stays raw (mouse REL counts, not deg/s) - convert with
`DEG_PER_COUNT` per the doc's unit warning before plotting it against the
other two.
"""
from __future__ import annotations

import json
from pathlib import Path

#: One JSON object per line, 1:1 aligned with ticks.jsonl by `frame_idx`
#: (docs/TAKEOVER_DATA.md) - written by mountnav.policy.live/live_chunked.
POLICY_SIDECAR = "policy.jsonl"


def load_policy_log(episode_dir: Path) -> dict[int, dict] | None:
    """Every `policy.jsonl` row keyed by `frame_idx`, or `None` if this
    episode has no sidecar at all (a human-demonstration or replay
    episode). Malformed lines are skipped, not fatal - a broken diagnostics
    sidecar shouldn't stop the episode itself from opening."""
    path = Path(episode_dir) / POLICY_SIDECAR
    if not path.exists():
        return None
    out: dict[int, dict] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        frame_idx = row.get("frame_idx")
        if frame_idx is not None:
            out[frame_idx] = row
    return out


#: One JSON `Tick` per line, one line per frame in capture order
#: (`recorder.writer.EpisodeWriter`), so a line's position IS its frame index.
TICKS = "ticks.jsonl"


def _lmb_frames_from_ticks(episode_dir: Path) -> frozenset[int]:
    """`action.mouse_left` frames from `ticks.jsonl` - the recorder's own
    takeover marker, for episodes with no policy sidecar.

    Indexed by line position, matching `frames.bin`'s flat layout: an
    unparseable line still consumes its index rather than shifting every
    later frame, and is skipped like `load_policy_log` skips a bad row."""
    path = Path(episode_dir) / TICKS
    if not path.exists():
        return frozenset()
    out: set[int] = set()
    for idx, line in enumerate(path.read_text().splitlines()):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (row.get("action") or {}).get("mouse_left"):
            out.add(idx)
    return frozenset(out)


def takeover_frames(episode_dir: Path) -> frozenset[int]:
    """Frame indices where the human held takeover (LMB grab) during this
    recording. Empty if the episode records no such frames.

    A policy episode is answered from `policy.jsonl` exactly as before. An
    episode with no sidecar at all (a human demonstration from
    `scripts/record_ui.py`) is answered from `ticks.jsonl`'s
    `action.mouse_left` - see this module's docstring."""
    log = load_policy_log(episode_dir)
    if log is None:
        return _lmb_frames_from_ticks(episode_dir)
    return frozenset(idx for idx, row in log.items() if row.get("takeover"))
