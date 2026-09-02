# live_control_ui — fields and what they mean

Reference for `scripts/live_control_ui.py` (`mountnav.actuation.ui`).
Verified against the code 2026-09-02.

## Connection

**backend** — capture backend, default `portal`.
**stage** — which stage's models the pickers resolve against; defaults to the
active stage from `data/stages.json`.
**detector** — the detector config, built through
`mountnav.viewer.detector_config.build_detector`, the same path the offline
viewer uses, so model selection is identical everywhere.

**Connect** / **Disconnect** hold a persistent capture session across flights,
so the GNOME picker is answered once per connection rather than once per run.

## Path fields

**policy** — `<stage>/<kind>/<name>`, e.g.

    hybrid/policies/policy_hybrid_gated

resolved by `mountnav.stages.model_from_ref`. A full path still works if
pasted, `.pt` is optional, and a bare name routes through the active stage. The
`...` browse button fills in the short form.

**record name** — just a name, which becomes `data/episodes/<name>`. Blank
means don't record. `gen` suggests an unused name; `clear` empties it. An
explicit path is still honoured.

Standard text editing: **Ctrl+A** selects all (Tk's default binding was "cursor
to line start"), **Ctrl+U** clears the line.

## Steering: policy

| field | default | meaning |
|---|---|---|
| plan tick s | `0.021` | seconds one chunk step covers |
| execution | `single_step` | `chunked` plays the whole chunk and re-plans asynchronously; `single_step` does not |
| ensemble decay | `0.3` | higher = trust the newest plan more; sets the smoothing window |
| ensemble max plans | `8` | how many overlapping plans get averaged |

**execution is a dropdown, not a checkbox** — it was a checkbox once, and the
choice mattered by ~45 Hz while sitting in a control nobody looked at. The
default stays `single_step` so no existing habit silently shifts; what changed
is that you cannot miss which one is selected.

**temporal ensemble** — its own checkbox, **chunked mode only**, off by default
so a data-gathering run behaves like every recording made before it.

## Steering: pursuit

`k_p` (200.0), `k_lead` (3.0), `pitch_sign` (1.0).

## Checkboxes

| checkbox | default | applies to |
|---|---|---|
| dry run (no real mouse injection) | off | both |
| steer only on fresh detection | **on** | **pursuit only** — ignored in policy mode |
| latency-compensate (start a chunk at its elapsed step) | off | policy only |
| speed rule (agent presses surge/ascent from telemetry) | off | policy only |

**`dry run` persists across restarts.** It is the one remembered setting that
can make a whole evening's flights steer nothing, which is why the banner
(below) shows it at all times.

**speed rule** is wired into **chunked execution only**. With `single_step`
selected the log says `speed rule is only wired into chunked execution -
running WITHOUT it` and the flight proceeds with no rule. Read that line.
`dry run` suppresses the rule's injection too — presses are logged, not sent.
Full mechanic: `docs/SPEED_RULE_CHEATSHEET.md`.

## The banner

An always-visible summary of the flight config — steering, policy, execution,
speed rule, ensemble settings, plan tick, dry run, pursuit gains. It exists
because the form half of the configuration used to appear only in a log line at
Start.

## Buttons

| button | steers | records |
|---|---|---|
| **Start** | yes | yes, if a record name is set |
| **Speed test** | no | no |
| **Stop** | — | — |

**Speed test** runs the speed rule alone, with the `in_race` gate lifted so the
behaviours can be exercised on open ground.

## Arming and takeover

- **F3** toggles armed. Nothing is injected while disarmed.
- **Hold LMB** while armed = takeover: injection stops, the policy keeps
  predicting, and both are recorded for the same frame. Release to hand back.

The status line shows `state=TAKEOVER` while LMB is held, and the log prints
each transition. See [TAKEOVER_DATA.md](TAKEOVER_DATA.md) for the recorded
format — including the two different definitions of "takeover" and which one
you want.

## Reviews

**Edit review** opens the review dialog for an episode — creating one if it has
none, loading the existing answers if it has. **Save review** writes it,
**Skip** dismisses, **notes** is free text.

A review is written to **both** `<episode>/review.txt` and the shared log
`docs/flight_reviews.md`. The shared entry for an episode is **replaced, not
appended**, so editing does not leave two versions of the same flight.

The fields are fixed (`REVIEW_FIELDS`) and are the rubric in
`docs/EVAL_PROTOCOL.md` — same axes every flight, or the reviews cannot be
lined up.

## Screen capture

`persist_mode` is `NONE`, so the GNOME picker appears every run and never
offers "remember". That is deliberate: a remembered grant to a *window*
silently rots — WoW gets a new window id on every relaunch, and the restored
session composites nothing, reporting "connected" while every frame is black.

If capture freezes mid-session the loop says so after 3 seconds (`capture
STALLED — ...`) instead of spinning silently. A session that dies surfaces its
exception in the log rather than leaving the UI stuck in "recording".
