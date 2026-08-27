"""No-op actuator (PROJECT.md D5). Used wherever an Actuator is required but
nothing should actually happen - e.g. dry runs, or tests exercising the loop
without caring what actions were emitted."""
from __future__ import annotations

from mountnav.schemas import Action


class NullActuator:
    def send(self, action: Action) -> None:
        pass

    def press_ability(self, name: str) -> bool:
        return False

    def service(self) -> None:
        pass

    def close(self) -> None:
        pass
