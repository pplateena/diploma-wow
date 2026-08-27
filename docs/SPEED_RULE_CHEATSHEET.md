# Speed rule — flight cheatsheet

The rule-based speed controller: when the agent presses a mount ability.
Telemetry only — no detections, no policy, no pixels. A misfire is always the
rule's fault, which is the entire reason it is built this way.

Written 2026-08-27, after the no-policy live test came out clean.

---

## Flights

| policy | record name | what to look for |
|---|---|---|
| `(none)` | *not recorded* | Does the rule press the right key at the right moment, with nothing else in the loop? **(flown 2026-08-27 — clean)** |
| `g3_pass_split` | `g3speed_<course>_1` | Does the rule help or hurt a policy flight — and does a press ever throw the policy off? |
| `g3_pass_split` | `g3speed_<course>_2` | Second flight of the same config. Session variance is 1.7×; one flight settles nothing. |

Fly a **rule-off** flight of `g3_pass_split` in the same session if there
isn't a recent one — the comparison is worthless against a flight from a
different day. `manifest.json` carries `speed_rule: true|false` to tell them
apart.

## Expected results

Written before flying, 2026-08-27.

- **2–10 presses per race**, `ascent` + `surge` only. The offline dry run says
  2.4/race on clean human runs; a policy flight stalls more, so the honest
  prediction is **higher — 4–12** — and above ~15 the rule is fighting the line
  rather than rescuing it.
- **Presses cluster at recoveries** — after a stall, after terrain contact —
  and **none on fast open sections**.
- **Zero presses while disarmed or during an LMB takeover.** This is a
  correctness property, not a preference. One press there is a bug.
- **No key stuck down.** Ever, once.
- **Takeover % within the rule-off flight's band, or better.** `g3_pass_split`
  is 5.5% takeover with zero losses. I predict the rule **does not improve
  takeover** — it fires 2-3 times a race and the failures are the same 4–6
  places that defeat every model. If takeover moves either way by more than
  ~3pp, something more interesting than the rule is happening.
- **The rule will not fix the mid-section failure.** That is a perception and
  route problem; a surge into the same wrong turn is a faster wrong turn.

The prediction most likely to be wrong is IMPACT — see *What is NOT verified*.

## Actual results

*(fill in after the flights — and do not edit the predictions above)*

## Buttons

| flight | button | checkbox | steers | records |
|---|---|---|---|---|
| speed only | `Speed test` | — | no | no |
| policy + rule | `Start` | **speed rule** | yes | yes |

- **Chunked execution is required.** With `single-step` selected the checkbox
  logs `speed rule is only wired into chunked execution - running WITHOUT it`
  and the flight proceeds with no rule. Read the log line.
- `dry run` suppresses all injection, rule included — the presses are logged,
  not sent.
- F3 arms as always. **The rule is never consulted while disarmed or during an
  LMB takeover**, so nothing fires while you fly. It resets on every arm edge.
- `speed test` mode lifts the `in_race` gate so you can test on open ground.
  A **policy flight keeps it** — outside a race the rule does nothing.

---

## The four behaviours

| rule | presses | when | fires/race |
|---|---|---|---|
| GROUNDED | `ascent` (2) | on the ground ≥0.5 s | 0.84 |
| SLOW | `surge` (1) | speed <35, airborne, re-armed | 1.00 |
| FALLING | `surge` (1) | `is_falling` | 0.58 |
| IMPACT | — suppresses | ≥50 speed lost within 0.5 s | — |

**2.4 presses/race** over the 31 clean runs, against a human mean of 15.3.
That gap is deliberate: low press count is *best* flying, and the human mean is
inflated by pilots who did not know the route.

Only `ascent` and `surge` are ever emitted. **No path produces `whirl` or
`brake`** — they were not among the four behaviours.

Thresholds: slow 35, re-arm 45, impact 50 in 0.5 s, ground hold 0.5 s, impact
hold 1.0 s, cooldown 1.5 s, ground cooldown 1.5 s, min charges 1.

---

## Reading the status line

```
41.2Hz  armed=True  speed= 12.5  grounded=True  in_race=True
        last=surge 2.0s ago  [ascent:1 surge:3]  slow (12.5)
```

The last field is `state.reason` and is the whole diagnostic value of the mode.
Every value it can take:

| reason | meaning |
|---|---|
| `grounded` / `falling` / `slow (N)` | **fired** |
| `nothing to do` | no rule matched — the normal idle state |
| `cooldown` | <1.5 s since any press |
| `ground cooldown` | <1.5 s since the last grounded ascent |
| `recovering from impact` | <1.0 s since a ≥50 drop |
| `impact — suppressing` | a ≥50 drop this tick |
| `no charges` | telemetry says <1 |
| `not in race` | policy flights only |
| `disarmed - press F3 in-game to arm` | not armed |

`grounded` is derived, not reported: `not is_gliding and not is_falling`. It is
the fall-through state, so a telemetry glitch clearing both flags reads as "on
the ground".

---

## What good looks like

- **2–10 presses** across the race. Above ~15 the rule is fighting the line
  rather than rescuing it.
- Presses cluster at *recoveries* — after a stall, after terrain contact — not
  on the fast open sections.
- No press while you are flying it yourself (armed=False or LMB held).
- Nothing fires twice in a row on the same event.

## What to watch for

- **A key sticking down.** The release is deferred and serviced each tick, so
  a stalled loop releases late rather than never; `close()` releases on
  teardown. Still — if the character keeps casting, that is the thing to catch.
  Press once, watch, confirm it is not held.
- **Ascent chattering on the ground.** Capped at 1.5 s cadence; before the
  2026-08-26 fix it was 0.55 s and could spend a whole race's charges on one
  bad landing.
- **Surge into terrain.** IMPACT is supposed to prevent exactly this, and it is
  the behaviour the dry run could *least* validate — see below.
- **A hitch at Start.** Steering flights no longer create the virtual keyboard
  (`abilities=False`); only the speed rule does. If a hitch remains with the
  rule OFF, the keyboard hotplug was not the cause.

---

## What is NOT verified

**Every dry-run number above was measured on runs recorded before the
2026-08-26 telemetry sign fix, where negative stall speeds were clamped to 0.**
FALLING and SLOW read exactly that part of the range, and the bias has a
direction: a fall to −20 read as 0, so a drop from 45 measured as 45 rather
than 65. **The 50-point impact detector is under-triggering on that data.**
"Don't shoot into the wall" is the least-validated of the four rules, and the
first post-fix recording is what settles it.

Flight 2 is also the first time the rule runs with a policy steering. The rule
never reads the policy and the policy never reads the rule, but they share a
mount — a press changes speed, which changes what the policy sees next tick.
Nothing offline can predict that.

---

## After the flight

`manifest.json` carries **`speed_rule: true|false`** for every policy flight —
"did this flight have a second actor pressing abilities" is not answerable
after the fact from anything else. Check it before comparing against a flight
without the rule.

In a recording, the rule's presses and the human's are told apart by
`Action.source`: `"policy"` for the rule, `"human"` for yours. Until
2026-08-26 abilities were human-only and that distinction did not exist.

Count them:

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

Re-run the offline dry run over any set of episodes at any time — no GPU, no
game:

```bash
.venv/bin/python -u scripts/dry_run_speed_control.py --clean
```
