# live_control_ui — fields and what they mean

Reference for `scripts/live_control_ui.py` after the 2026-08-24 pass.

## Path fields are short forms now

**policy** — `<stage>/<kind>/<name>`, e.g.

    hybrid/policies/policy_hybrid_gated

resolved by `mountnav.stages.model_from_ref`. A full path still works if
pasted, `.pt` is optional, and a bare name routes through the active stage.
The `...` browse button fills in the short form.

**record name** — just a name, e.g. `live_gated_1`, which becomes
`data/episodes/live_gated_1`. Blank means don't record. `gen` suggests an
unused name; `clear` empties it. An explicit path is still honoured.

## Text fields

Standard editing works: **Ctrl+A** selects all (Tk's default binding was
"cursor to line start"), **Ctrl+U** clears the line.

## Steering: policy

| field | meaning |
|---|---|
| plan tick s | seconds one chunk step covers (default 0.021) |
| ensemble decay | higher = trust the newest plan more; sets the smoothing window |
| ensemble max plans | how many overlapping plans get averaged |

Checkboxes:

- **chunked execution** — play the whole chunk, re-plan asynchronously
- **latency-compensate** — start a chunk at its already-elapsed step
- **temporal ensemble** — average overlapping plans (chunked only)
- **dry run** — no real mouse injection

`steer only on fresh detection` applies to **pursuit only** and is ignored in
policy mode.

## Arming and takeover

- **F3** toggles armed. Nothing is injected while disarmed.
- **Hold LMB** while armed = takeover: injection stops, the policy keeps
  predicting, and both are recorded for the same frame. Release to hand
  control back.

The status line shows `state=TAKEOVER` while LMB is held, and the log prints
each transition. See [TAKEOVER_DATA.md](TAKEOVER_DATA.md) for the recorded
format.

## Screen capture

`persist_mode` is `NONE` since 2026-08-24, so the GNOME picker appears every
run and never offers "remember". That is deliberate: a remembered grant to a
*window* silently rots — WoW gets a new window id on every relaunch, and the
restored session composites nothing, reporting "connected" while every frame is
black.

If capture freezes mid-session the loop now says so after 3 seconds
(`capture STALLED — ...`) instead of spinning silently. A session that dies
surfaces its exception in the log rather than leaving the UI stuck in
"recording".
