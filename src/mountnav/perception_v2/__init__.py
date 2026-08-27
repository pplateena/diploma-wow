"""perception_v2 — detection with no data loss before the decision.

See `docs/PERCEPTION_V2.md` for the contract. Public surface is the stage
types, the config, and the recorders; the algorithm (`select.py`) and the
runner (`observe.py`) arrive next and are not exported until they exist.
"""
from mountnav.perception_v2.config import PerceptionConfig, PROVENANCE
from mountnav.perception_v2.types import (
    Box, Candidate, ClassDecision, ClassDetection, Decision, Detection,
    Observation, PatchGrid, Preprocess,
)

__all__ = [
    "Box", "Candidate", "ClassDecision", "ClassDetection", "Decision",
    "Detection", "Observation", "PatchGrid", "PerceptionConfig", "PROVENANCE",
    "Preprocess",
]
