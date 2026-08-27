"""Every constant perception_v2 uses, in one place, each with its provenance.

The rule, from `docs/PERCEPTION_V2.md`: a constant may exist only if a
recorded measurement set it. "Derived, not guessed" — because the previous
design accumulated ~15 thresholds of which several were provably inert
(`region_threshold` moved the hit rate by 1.4pp and left every false-positive
column completely unchanged) or actively harmful (`rate_clip` pinned du/dv on
19-24% of frames, turning a ring SWITCH into a maximal velocity reading).

`tests/test_perception_v2.py` fails if any field lacks a `Provenance`
entry, so an undocumented constant cannot be added.

**Capture settings are recording floors, not decision thresholds.** The conf
floor stays at v1's value, which produced workable detections and is adequate
for what the solution needs. NMS is the one v1 loss removed outright: it
suppresses by IoU and so merges a near ring seen THROUGH a far one, which is
precisely the pair the two-class split exists to provide. Patch grids are
stored whole and unthresholded, so every later threshold stays sweepable
offline forever without re-running a detector.
"""
from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Provenance:
    """Why a constant has the value it has."""
    measured: str        # the measurement that set it
    on: str              # what data
    date: str
    sensitivity: str     # what goes wrong when it is wrong
    curve: str = ""      # where the full curve is recorded


@dataclass(frozen=True)
class PerceptionConfig:
    # ---- capture: v1's conf floor, NMS off
    yolo_conf: float = 0.10
    yolo_iou: float = 1.00
    yolo_max_det: int = 1000
    # ---- decision-stage constants
    # DELIBERATELY EMPTY. Every threshold the selection needs is added here
    # only once `scripts/perception/derive.py` has produced its curve. The old
    # design's constants are NOT carried over; see docs/PERCEPTION_V2.md
    # "Retire" for what was deleted and why.

    def describe(self) -> str:
        out = []
        for f in fields(self):
            p = PROVENANCE[f.name]
            out.append(f"{f.name} = {getattr(self, f.name)}\n"
                       f"    measured: {p.measured}\n"
                       f"    on:       {p.on} ({p.date})\n"
                       f"    if wrong: {p.sensitivity}")
        return "\n".join(out)


PROVENANCE: dict[str, Provenance] = {
    "yolo_conf": Provenance(
        measured="Kept at v1's value: the previous pipeline produced workable "
                 "detections with this floor, so it is adequate for the data "
                 "the solution needs. Lower floors were measured (0.001 -> "
                 "12.3 boxes/frame, 0.0 -> 10710, the entire anchor grid) and "
                 "rejected as scope the decision does not need.",
        on="v1 cache_detections CACHE_FLOOR_CONF, in use through 2026-08-25",
        date="2026-08-25",
        sensitivity="A RECORDING floor, not a decision threshold. Raising it "
                    "deletes candidates upstream of the decision, which cannot "
                    "be recovered without re-running the detector."),
    "yolo_iou": Provenance(
        measured="1.0 disables NMS entirely - the one v1 loss worth removing. "
                 "NMS suppresses by IoU, which merges genuinely distinct rings "
                 "when a near one is seen THROUGH a far one, and that pair is "
                 "exactly what the two-class split exists to provide. Box "
                 "count kept climbing all the way to iou=0.99 (12.3 @0.70 -> "
                 "38.2 @0.99), i.e. suppression was still active at every "
                 "setting short of 1.0.",
        on="eval_r40_facing_wild_preserve, 60 frames",
        date="2026-08-25",
        sensitivity="Below 1.0, an unknown number of real rings are merged "
                    "away before the decision sees them."),
    "yolo_max_det": Provenance(
        measured="Sized so the cap never binds at conf=0.10 with NMS off.",
        on="eval_r40_facing_wild_preserve, 60 frames",
        date="2026-08-25",
        sensitivity="If it binds, the dropped boxes are the low-confidence "
                    "tail - silently, and with no record that it happened."),
}


def missing_provenance() -> list[str]:
    """Config fields with no recorded provenance. Must always be empty."""
    return [f.name for f in fields(PerceptionConfig) if f.name not in PROVENANCE]
