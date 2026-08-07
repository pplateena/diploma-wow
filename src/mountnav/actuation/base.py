"""Actuator interface (PROJECT.md D5: interface from day one).

The loop must not know which is installed. `NullActuator` / `LoggingActuator`
here; `WindowsActuator` is Phase 7 only - no live keystroke exists yet.
"""
from __future__ import annotations

from typing import Protocol

from mountnav.schemas import Action


class Actuator(Protocol):
    def send(self, action: Action) -> None:
        """Apply (or, for Null/Logging, pretend to apply) one Action."""
        ...

    def close(self) -> None: ...
