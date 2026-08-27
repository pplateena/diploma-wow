"""Actuator interface (PROJECT.md D5: interface from day one).

The loop must not know which is installed. `NullActuator` / `LoggingActuator`
here; `WindowsActuator` is Phase 7 only - no live keystroke exists yet.
"""
from __future__ import annotations

from typing import Protocol

from mountnav.schemas import Action


class Actuator(Protocol):
    def send(self, action: Action) -> None:
        """Apply (or, for Null/Logging, pretend to apply) one Action.

        Implementations that actuate abilities honour `action.ability` here as
        well as the steering rates.
        """
        ...

    def press_ability(self, name: str) -> bool:
        """Inject one ability key edge out of band, for a caller that decides
        abilities separately from steering (the rule-based speed controller
        does exactly this - it is proprioceptive and runs with no policy).
        `"none"` and unknown names are no-ops. Returns whether anything went out.
        """
        ...

    def service(self) -> None:
        """Per-tick housekeeping - releasing a held key once its hold elapses.
        `send()` does this itself; a loop that only presses must call it."""
        ...

    def close(self) -> None: ...
