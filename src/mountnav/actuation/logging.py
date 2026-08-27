"""Recording actuator (PROJECT.md D5, §5.2: the replay driver's default
actuator). Unlike NullActuator, keeps every Action it was sent - the replay
loop already logs a Tick (with its Action) per step regardless, so this
exists for callers that want the actuator itself to be inspectable in
isolation (e.g. a human sanity-checking `scripts/replay.py` output)."""
from __future__ import annotations

from time import perf_counter

from mountnav.actuation.uinput_actuator import ABILITY_CODES
from mountnav.schemas import Action


class LoggingActuator:
    def __init__(self) -> None:
        self.sent: list[Action] = []
        #: (name, monotonic t) per out-of-band ability press. Kept separate
        #: from `sent` because `press_ability` carries no Action - it is what a
        #: dry run of the speed controller inspects to see what WOULD have been
        #: injected, which is the only way to exercise that path with no game.
        self.abilities: list[tuple[str, float]] = []

    def send(self, action: Action) -> None:
        self.sent.append(action)
        if action.ability != "none":
            self.press_ability(action.ability)

    def press_ability(self, name: str) -> bool:
        if name == "none" or name not in ABILITY_CODES:
            return False
        self.abilities.append((name, perf_counter()))
        return True

    def service(self) -> None:
        pass

    def close(self) -> None:
        pass
