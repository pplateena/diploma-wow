"""Recording actuator (PROJECT.md D5, §5.2: the replay driver's default
actuator). Unlike NullActuator, keeps every Action it was sent - the replay
loop already logs a Tick (with its Action) per step regardless, so this
exists for callers that want the actuator itself to be inspectable in
isolation (e.g. a human sanity-checking `scripts/replay.py` output)."""
from __future__ import annotations

from mountnav.schemas import Action


class LoggingActuator:
    def __init__(self) -> None:
        self.sent: list[Action] = []

    def send(self, action: Action) -> None:
        self.sent.append(action)

    def close(self) -> None:
        pass
