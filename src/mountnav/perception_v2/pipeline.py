"""The whole of perception_v2 behind one object.

    perceiver = Perceiver(yolo, heads)
    det = perceiver.perceive(frame)          # stage 4
    perceiver.last_observation               # stage 2, raw
    perceiver.last_decision                  # stage 3, with rejected candidates

Holding the intermediate stages is the point: the v1 live loop recorded
`perception=None`, so no flight could be re-examined at the perception level
and every "why did it steer there" was answered by inference.
"""
from __future__ import annotations

from mountnav.perception_v2.config import PerceptionConfig
from mountnav.perception_v2.emit import emit
from mountnav.perception_v2.observe import Observer
from mountnav.perception_v2.select import SelectParams, select
from mountnav.perception_v2.types import Decision, Detection, Observation
from mountnav.schemas import Frame


class Perceiver:
    def __init__(self, yolo, heads, config: PerceptionConfig | None = None,
                 params: SelectParams | None = None) -> None:
        self.observer = Observer(yolo, heads, config)
        self.params = params or SelectParams()
        self.last_observation: Observation | None = None
        self.last_decision: Decision | None = None

    @property
    def config(self) -> PerceptionConfig:
        return self.observer.config

    def perceive(self, frame: Frame) -> Detection:
        obs = self.observer.observe(frame)
        dec = select(obs, self.params)
        self.last_observation, self.last_decision = obs, dec
        return emit(obs, dec)
