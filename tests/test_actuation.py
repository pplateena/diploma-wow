"""Actuator interface tests (PROJECT.md D5, §6 Phase 3)."""
from __future__ import annotations

from mountnav.actuation.logging import LoggingActuator
from mountnav.actuation.null import NullActuator
from mountnav.schemas import Action

ACTION = Action(dyaw=1.0, dpitch=-1.0, ability="none", source="pursuit_bc",
                 state="VISIBLE", mouse_left=False, mouse_right=False, keys_held=())


def test_null_actuator_does_nothing():
    actuator = NullActuator()
    actuator.send(ACTION)  # must not raise
    actuator.close()


def test_logging_actuator_records_every_action():
    actuator = LoggingActuator()
    actuator.send(ACTION)
    actuator.send(ACTION)
    assert actuator.sent == [ACTION, ACTION]
    actuator.close()
