# Takeover recordings — data layout

How to tell which frames the human took over, and how to compare the policy's
intent against what the human actually did on the same frame.

Verified end-to-end on `data/episodes/live_policy_hybrid_gated_ts4_1`
(3918 frames, 2026-08-24).

## Files

A policy session writes the normal episode plus one sidecar. At **write time**
both have exactly one line per frame and are 1:1 aligned — line index ==
`frame_idx` — so no join key is needed beyond position.

    frames.bin        the usual flat frame array
    ticks.jsonl       one Tick per line  (what was RECORDED as the label)
    policy.jsonl      one row per line   (what the POLICY did/wanted)
    policy_full.jsonl the pre-compaction policy stream, where it exists
    manifest.json     run metadata: execution mode, ensemble settings, etc.

### ⚠ That alignment does NOT survive compaction

**Compaction rewrites both `policy.jsonl` and `ticks.jsonl`**, dropping frames.
On a compacted episode the 1:1 line/`frame_idx` correspondence above is gone,
and any rate computed by counting rows in `policy.jsonl` is measured against a
denominator that no longer represents the flight.

This is not hypothetical. `takeover_pct` read from `policy.jsonl` on
`g3_h4_rearm_wild` gave **26.44% against a true 1.84%** — a 14x error, and it
stood unnoticed until 2026-08-28. **114 of 151 episodes are compacted.**

Use **`policy_full.jsonl`** for any rate or count. It survives compaction
intact, but carries no position, so it cannot be joined against the map. A
manifest with a `compacted_from` key marks a compacted episode.

See `docs/METRICS.md` §3. This section was written 2026-08-24, before
compaction existed; the sections below it were verified then and still hold.

Relevant fields:

    policy.jsonl  {"frame_idx", "takeover", "armed",
                   "commanded_deg_s", "predicted_deg_s", "human_counts", ...}
    ticks.jsonl   {"action": {"source", "state", "mouse_left", "dyaw", "dpitch"}, ...}

## Which frames are a takeover

**There are two different notions. Pick deliberately.**

| you want | use | count in the reference episode |
|---|---|---|
| **LMB held** — the deliberate grab | `policy.jsonl` → `takeover == true`<br>(identical to `ticks.jsonl` → `action.mouse_left`) | 729 |
| **human was flying** — LMB held *or* disarmed | `ticks.jsonl` → `action.state == "TAKEOVER"`<br>(identical to `action.source == "human"`) | 930 |

In the reference episode `930 = 729 LMB + 201 disarmed-without-LMB`, with 4
frames both at once.

For a "the human intervened here" band on a timeline, **`takeover` is the one
you want** — `state` also lights up every disarmed stretch, including the idle
period before arming, which is not an intervention.

## Comparing intent against action

Every frame carries all three, which is the whole reason takeover exists:

    predicted_deg_s   what the policy wanted     — always present, even mid-takeover
    commanded_deg_s   what was actually sent     — [0, 0] while the human has control
    human_counts      what the human did         — raw mouse counts

Invariants (all hold on the reference episode):

- during takeover: `commanded_deg_s == [0, 0]`, `predicted_deg_s` still populated
- while the policy drives: `commanded_deg_s == predicted_deg_s`
- always: `ticks.jsonl` `action.dyaw == policy.jsonl` `human_counts[0]` on
  human frames

## ⚠ Units — the one real trap

`predicted_deg_s` and `commanded_deg_s` are **degrees per second**.
`human_counts` are **raw mouse REL counts**. They are not the same quantity and
must not share an axis untransformed:

```python
from mountnav.actuation.uinput_actuator import DEG_PER_COUNT   # 0.1253

human_deg_s = counts * DEG_PER_COUNT / dt      # dt from consecutive t_capture
```

Skipping this makes the human trace look roughly 8x too large, which reads as
"the human is wildly more aggressive than the policy" — an artifact, not a
finding.

## Why the split exists

`ticks.jsonl` is the **training label**: human frames are stored in raw counts
tagged `source="human"`, which is the unit `policy.chunks` multiplies by
`DEG_PER_COUNT`. `extract_chunks` rejects any chunk straddling a
policy/human boundary, so the two unit systems can never mix inside one
training sample.

`policy.jsonl` is **diagnostics**: it keeps the policy's opinion for frames
where the policy was not in control, which is exactly the set of frames worth
studying.
