"""The frozen failure metric: score a selection rule against ground truth.

Scored on three **disjoint** frame sets, because pooling them is what hid
detector precision until 2026-08-25 — every earlier comparison used frames
that contained a ring, so a detector that fires constantly scored well:

    both classes labelled   can the rule pick the RIGHT ring
    one class labelled      does it invent the missing one
    no rings labelled       does it fire at all

**There are no magic numbers in this file.** "On the ring" means the chosen
point falls inside the labelled bounding box — the label already carries the
extent, so no distance threshold has to be invented. That is deliberate: a
tolerance constant here would silently set how good every future rule looks.

A rule is any callable `(Observation, cls) -> (u, v) | None`. It gets the raw
observation and nothing else, so a rule cannot quietly depend on state the
metric does not know about.

Unfreeze rule (docs/PERCEPTION_V2.md): improving this metric makes a change a
CANDIDATE, not a win. It has disagreed with live outcomes in both directions —
`no_next` scored 7th of 12 offline and won live; `consensus` cut wrong-ring
picks 33% here and was worse everywhere live. When a flight contradicts the
metric, the metric gets amended and the amendment is dated and recorded.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from mountnav.perception_v2.types import Observation

Rule = Callable[[Observation, str], "tuple[float, float] | None"]


@dataclass(frozen=True)
class LabelledFrame:
    """One labelled frame: the observation and the boxes a human drew.

    `boxes` maps a class to `(x0, y0, x1, y1)` in the same normalized screen
    coordinates the detectors use. A class absent from the map means the
    labeller saw no such ring — which is evidence, not missing data, and is
    what the second and third frame sets are built on.
    """
    obs: Observation
    boxes: dict[str, tuple[float, float, float, float]]

    def inside(self, cls: str, uv: tuple[float, float]) -> bool:
        b = self.boxes.get(cls)
        if b is None:
            return False
        x0, y0, x1, y1 = b
        return min(x0, x1) <= uv[0] <= max(x0, x1) and min(y0, y1) <= uv[1] <= max(y0, y1)


@dataclass(frozen=True)
class ClassScore:
    """How a rule did on one class, over frames where BOTH rings are labelled."""
    cls: str
    n: int = 0
    hit: int = 0          # inside this class's box
    wrong_ring: int = 0   # inside the OTHER class's box
    off: int = 0          # inside neither
    miss: int = 0         # emitted nothing

    def rate(self, field_name: str) -> float:
        return getattr(self, field_name) / self.n if self.n else 0.0


@dataclass(frozen=True)
class FalsePositive:
    """Firings where the label says there is nothing to find."""
    cls: str
    n: int = 0
    fired: int = 0

    @property
    def rate(self) -> float:
        return self.fired / self.n if self.n else 0.0


@dataclass(frozen=True)
class MetricResult:
    both: tuple[ClassScore, ...] = ()
    invented: tuple[FalsePositive, ...] = ()     # class absent, rule fired anyway
    on_empty: tuple[FalsePositive, ...] = ()     # no rings at all, rule fired

    def cls(self, name: str) -> ClassScore | None:
        return next((c for c in self.both if c.cls == name), None)

    def table(self) -> str:
        lines = ["  both classes labelled",
                 f"    {'class':9s}{'n':>5s}{'hit':>13s}{'wrong ring':>14s}"
                 f"{'off':>11s}{'miss':>11s}"]
        for c in self.both:
            lines.append(
                f"    {c.cls:9s}{c.n:5d}{c.hit:7d} {c.rate('hit'):5.1%}"
                f"{c.wrong_ring:8d} {c.rate('wrong_ring'):5.1%}"
                f"{c.off:5d} {c.rate('off'):5.1%}{c.miss:5d} {c.rate('miss'):5.1%}")
        lines.append("  class absent from the label, rule fired anyway")
        for f in self.invented:
            lines.append(f"    {f.cls:9s}{f.n:5d}{f.fired:7d} {f.rate:5.1%}")
        lines.append("  no rings labelled at all, rule fired anyway")
        for f in self.on_empty:
            lines.append(f"    {f.cls:9s}{f.n:5d}{f.fired:7d} {f.rate:5.1%}")
        return "\n".join(lines)


def score(rule: Rule, frames: Iterable[LabelledFrame],
          classes: tuple[str, ...] = ("current", "next")) -> MetricResult:
    both = {c: dict(n=0, hit=0, wrong_ring=0, off=0, miss=0) for c in classes}
    invented = {c: dict(n=0, fired=0) for c in classes}
    empty = {c: dict(n=0, fired=0) for c in classes}

    for f in frames:
        present = {c for c in classes if c in f.boxes}
        all_present = present == set(classes)
        for cls in classes:
            uv = rule(f.obs, cls)
            if not present:
                empty[cls]["n"] += 1
                empty[cls]["fired"] += uv is not None
            elif cls not in present:
                invented[cls]["n"] += 1
                invented[cls]["fired"] += uv is not None
            elif all_present:
                s = both[cls]
                s["n"] += 1
                if uv is None:
                    s["miss"] += 1
                elif f.inside(cls, uv):
                    s["hit"] += 1
                elif any(f.inside(o, uv) for o in classes if o != cls):
                    s["wrong_ring"] += 1
                else:
                    s["off"] += 1
            # a frame with only THIS class labelled contributes nothing to
            # `both` (there is no other ring to confuse it with) and nothing
            # to the false-positive sets (the ring really is there)

    return MetricResult(
        both=tuple(ClassScore(cls=c, **both[c]) for c in classes),
        invented=tuple(FalsePositive(cls=c, **invented[c]) for c in classes),
        on_empty=tuple(FalsePositive(cls=c, **empty[c]) for c in classes))
