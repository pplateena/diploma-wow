# Speed rule — the speed-control mechanic

**Source of truth for how the rule-based speed controller works**, for both
**recording** and **live control**. Implementation: `mountnav.actuation.speed_control`.

Telemetry only — no detections, no policy, no pixels. A misfire is always the
rule's fault, which is the entire reason it is built this way.

Verified against the code 2026-09-02. Where this document and
`speed_control.py` disagree, the code is right and this file is a bug.

---

## Where it runs

The same `SpeedController` object drives both paths. Neither reads the policy;
the policy never reads the rule. They share a mount, which is the only coupling.

| | entry point | default | notes |
|---|---|---|---|
| **Recording** | `recorder/session.py` (`speed_controller=`), UI checkbox in `recorder/ui.py` | **on** (`speed_rule_var` defaults to `True`) | Human flies, rule presses abilities alongside |
| **Live control** | `live_control_ui` "speed rule" checkbox | off unless ticked | **Chunked execution required** — with `single-step` the rule is not wired and the log says so |
| **Speed test** | live "Speed test" button | — | Lifts the `in_race` gate so behaviours can be exercised on open ground. Does not steer, does not record |

`dry run` suppresses all injection, rule included — presses are logged, not sent.

## Gating — what must be true before anything fires

In order. Each has its own `state.reason` string, which is the whole diagnostic
value of the status line.

1. **armed** — never consulted while disarmed, or during an LMB takeover.
   Resets on every arm edge. → `disarmed - press F3 in-game to arm`
2. **`in_race`** — on for real flights, off in speed-test mode. Outside a race
   the rule's frame of reference (comfort band, charge budget) is wrong.
   → `not in race`
3. **impact hold** — 1.0 s after a ≥50 drop. → `recovering from impact`
4. **cooldown** — 1.5 s since any press. → `cooldown`
5. **ground cooldown** — 1.5 s since the last GROUNDED ascent, scoped
   separately. → `ground cooldown`
6. **charges** — below `min_charges` nothing fires *except* a recharge.
   → `no charges`

**GROUNDED bypasses the impact hold and the plain cooldown** (via `settled`),
because landing *is* a ≥50 drop and the impact rule otherwise latched on every
touchdown. It is instead limited by its own `ground_cooldown_s`.

## The behaviours

| rule | presses | fires when |
|---|---|---|
| **GROUNDED** | `ascent` (key 2) | on the ground ≥ `ground_hold_s` |
| **FALLING** | `surge` (1) → `whirl` (3) | `is_falling` **or** airborne below `fall_speed`. No hysteresis — a genuine collapse keeps getting help |
| **SLOW** | `surge` (1) → `whirl` (3) | airborne below `slow_speed`, and armed |
| **RECHARGE** | `brake` (4) | charges below `recharge_below` — the vigor-regen key |
| **IMPACT** | *suppresses* | ≥ `impact_loss` lost within `loss_window_s` |

**All four abilities are emitted.** An earlier version of this document said
"no path produces `whirl` or `brake`" — that has been false since escalation
and recharge were added, and it was the most misleading line in the file.

### Escalation

After `escalate_after` (2) rescue presses with no recovery past
`slow_clear_speed`, the rescue ability escalates **`surge` → `whirl`**.
Rationale in the code: surge gives ~43 from freefall, whirl ~65; on
`g3speed_wild2` SLOW fired ~11 times into one 28.6 s slow-glide stretch and
never recovered it. Repeating a 43 that is not working spends the charge budget
for nothing.

### SLOW re-arm — two ways back

Hysteresis alone could disable the rescue rule for a whole flight. Measured on
`g3_pass_split_h4_wild`, median speed 43.6, which never crossed 45: SLOW fired
once and the mount then spent **46.0 s (41.2% of the flight) airborne below 35
with the rescue rule switched off.**

So there are two re-arms: speed reaching `slow_clear_speed` (the intended one),
**or** `slow_rearm_s` elapsing since the press (the floor). `cooldown_s` already
prevents chatter; the absolute timer is what stops self-disablement.

### Charge budget — a band, not a cliff

`min_charges` (2.0) stops spending, `recharge_below` (3.0) starts topping up.
Spend down to 2, top up under 3, never strand at zero. `min_charges` was 1.0,
which is not a reserve — `g3_a005_wild` still reached 0.0 and sat there 8.7 s
on 12 surges.

## Thresholds

Defaults in `SpeedControlConfig`. Every one is overridable per run, and the
whole config is written into the manifest.

| field | default | meaning |
|---|---|---|
| `slow_speed` | 35.0 | SLOW fires below this. Comfort band is 45–50, flick zone starts at 60 |
| `slow_clear_speed` | 45.0 | Re-arm SLOW above this |
| `slow_rearm_s` | 8.0 | Absolute SLOW re-arm. `None` restores speed-only re-arm (one regression test) |
| `fall_speed` | 20.0 | Airborne below this counts as falling |
| `escalate_after` | 2 | Unrecovered rescues before `surge` → `whirl` |
| `recharge_below` | 3.0 | Press the regen key below this many charges |
| `min_charges` | **2.0** | Below this nothing fires but a recharge |
| `impact_loss` | 50.0 | Drop counting as impact. Level-flight decay is ~2/s |
| `loss_window_s` | 0.5 | Window for that drop |
| `ground_hold_s` | 0.5 | Ground contact before "landed". 54% of ground episodes exceed it |
| `impact_hold_s` | 1.0 | No press this long after an impact |
| `cooldown_s` | 1.5 | Minimum gap between any two presses |
| `ground_cooldown_s` | 1.5 | Minimum gap between GROUNDED ascents specifically |

## Status line

```
41.2Hz  armed=True  speed= 12.5  grounded=True  in_race=True
        last=surge 2.0s ago  [ascent:1 surge:3]  slow (12.5)
```

Last field is `state.reason`. Fired: `grounded`, `falling`, `falling (N)`,
`slow (N)`, `recharge (N)`. Blocked: `nothing to do` (normal idle), `cooldown`,
`ground cooldown`, `recovering from impact`, `impact — suppressing`,
`no charges`, `not in race`, `disarmed - press F3 in-game to arm`.

`grounded` is derived, not reported: `not is_gliding and not is_falling`. It is
the fall-through state, so a telemetry glitch clearing both flags reads as "on
the ground".

## Provenance in a recording

- `manifest.json` carries **`speed_rule: true|false`** and **`speed_config`**
  (the full config as written). "Did this flight have a second actor pressing
  abilities, and with what thresholds" is not answerable from anything else.
  Check it before comparing two flights.
- In the tick stream, `Action.source` is **`"speed_rule"`** for the rule and
  `"human"` for yours. *(An earlier version of this file said `"policy"` —
  wrong; see `recorder/session.py:48`, `_RULE_SOURCE = "speed_rule"`.)*
  Before 2026-08-26 abilities were human-only and the distinction did not exist.

Count them in an episode:

```bash
.venv/bin/python - <<'PY'
from mountnav.recorder.writer import read_episode
from collections import Counter
_m, _f, ticks = read_episode("data/episodes/<EPISODE>")
c = Counter((t.action.source, t.action.ability) for t in ticks
            if t.action.ability != "none")
for (src, ab), n in sorted(c.items()): print(f"{src:8s} {ab:8s} {n}")
PY
```

Re-run the offline dry run over any episode set — no GPU, no game:

```bash
.venv/bin/python -u scripts/dry_run_speed_control.py --clean
```

## What good looks like

- **2–10 presses per race.** Above ~15 the rule is fighting the line rather
  than rescuing it. Baseline: 2.4/race over the 31 clean runs, against a human
  mean of 15.3 — the gap is deliberate, low press count *is* best flying, and
  the human mean is inflated by pilots who did not know the route.
- Presses cluster at **recoveries** — after a stall, after terrain contact —
  not on fast open sections.
- **Zero presses while disarmed or during an LMB takeover.** A correctness
  property, not a preference. One press there is a bug.
- **No key stuck down, ever.** The release is deferred and serviced each tick,
  so a stalled loop releases late rather than never; `close()` releases on
  teardown. If the character keeps casting, catch it.
- Nothing fires twice in a row on the same event.

## What is NOT verified

- **The dry-run press counts predate the 2026-08-26 telemetry sign fix**, where
  negative stall speeds were clamped to 0. FALLING and SLOW read exactly that
  part of the range, and the bias has a direction: a fall to −20 read as 0, so
  a drop from 45 measured as 45 rather than 65. **The 50-point impact detector
  is under-triggering on that data**, which makes "don't shoot into the wall"
  the least-validated of the behaviours.
- **The `slow_rearm_s` sweep cannot say whether extra presses help.** Replay
  reads *recorded* telemetry, so the speed a hypothetical extra surge would
  have produced is not simulated, and neither is the charge it would have cost.
  It says how many more presses fire, never whether they helped. That needs a
  flight.
- **Escalation and recharge have no flight evidence in this document.** They
  were added from measured failures (`g3speed_wild2`, `g3_a005_wild`), but no
  flight card here records them being exercised end to end.

---

*The 2026-08-27 flight card that used to live at the top of this file — its
flights and its pre-flight predictions — is at
`docs/deprecated/cards/SPEED_RULE_FLIGHT_CARD_2026-08-27.md`. Its predictions
were never filled in with actual results, and per `docs/FLIGHT_CARD_FORMAT.md`
predictions are never edited after the fact, so it is preserved rather than
rewritten.*
