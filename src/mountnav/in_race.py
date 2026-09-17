"""The in-race gate, shared by the recorder and both live loops.

`recorder.session` has gated RECORDING on `in_race` since 2026-08-27: start on
the False->True edge, stop on True->False. The live loops use it differently,
and the difference is the point (owner, 2026-09-16):

**In a live session the gate can only turn policy control OFF, never on.**
Arming is the operator's, always. A race starting must not begin steering by
itself — the operator decides when the policy takes the stick — but a race
ENDING stops steering and recording without being asked. A policy still flying
after the finish line is inventing states nobody asked for, and those are the
frames that produced the `@facing_rate` spikes in `docs/METRICS.md` §12.1.

Kept in its own module, and imported by `recorder.session` rather than defined
there, because `recorder.session` already imports from `actuation` — a gate
living in either package would make that import cycle.

**A failed decode is not a False.** `decode_strip` verifies a checksum and
degrades to `None`, so `None` carries no information and moves neither edge; a
single dropped frame can therefore never end a good run.
"""
from __future__ import annotations

#: Consecutive *decoded* `in_race == False` ticks required to end a run.
#:
#: Sized off what the decoder actually does (see the module docstring). At the
#: ~47 fps sustained in PROJECT.md §6's Phase 1 table, 5 ticks is ~0.1 s: far
#: shorter than any real race end, and comfortably longer than a single-frame
#: blip in the addon's own flag.
IN_RACE_STOP_TICKS = 5

#: What `InRaceGate.update` returns. There is deliberately no "wait": the gate
#: never withholds control that the operator has armed, it only takes it away
#: when a race ends.
RUN = "run"      # carry on: arming decides whether anything is steered
STOP = "stop"    # the race ended: finish the session


class InRaceGate:
    """`update(telem)` -> `RUN` / `STOP`.

    `in_race_seen` latches the first True so the stop edge can never fire
    before the start edge — otherwise a session armed outside a race would end
    itself immediately, and a session that never enters a race would never end
    on its own at all. `false_run` counts CONSECUTIVE decoded Falses, and the
    gate keeps returning `RUN` through the debounce, so the last ticks of a
    race are recorded rather than trimmed.
    """

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.in_race_seen = not enabled
        self.false_run = 0
        self.started = False        # True once the start edge has fired

    def update(self, telem) -> str:
        if not self.enabled:
            return RUN
        in_race = None if telem is None else bool(getattr(telem, "in_race", False))
        if in_race is True:
            self.started = not self.in_race_seen
            self.in_race_seen, self.false_run = True, 0
            return RUN
        if in_race is False and self.in_race_seen:
            self.false_run += 1
            return STOP if self.false_run >= IN_RACE_STOP_TICKS else RUN
        # Before the first race tick, and on a failed decode (`None`, which
        # carries no information), the gate stands aside.
        return RUN
