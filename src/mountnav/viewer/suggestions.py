"""perception_v2 detections, read from the cache, offered as label
suggestions (2026-08-26).

The labeler's original assist (`random_batch_screen`'s proposal queue) runs
a YOLO detector live, one inference per displayed frame. That was the only
option when it was built; it is the wrong one now. perception_v2 already
emitted a `Detection` for **every observed frame of all 86 episodes** into

    data/detections/<stage>/<variant>/<episode>/detections.jsonl

so the answer for the frame on screen is a dict lookup, not a GPU pass -
free, identical to what the policy will actually be trained on, and
available while the GPU is busy training something else. This module is the
read side of that; nothing here imports a model or touches a device.

## The `seq` trap

A cache row's `seq` is the **capture counter**, not the frame index - run21's
frame 25 is seq 33103, and rows exist only for frames perception actually
observed. So a row is found by reading the episode's own `ticks.jsonl` (line
N carries frame N's seq) and looking that seq up. A positional join silently
misaligns the whole episode, which is the bug
`policy.features_v2.read_detection_rows` was written to prevent; its
`{seq: row}` reader is reused here rather than re-implemented so the two
cannot drift.

## Degrading

Every failure mode - no variant directory, no cache for this episode, no row
for this frame - returns "no suggestions" plus a human-readable note, never
an exception. A labeling session must always be able to continue by hand.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mountnav.policy.features_v2 import read_detection_rows
from mountnav.viewer.boxes_geom import clamp_box, is_degenerate
from mountnav.viewer.labels_io import CLASSES, CURRENT
from mountnav.viewer.variants import (
    discover_variants, find_variant, variant_from_dir,
)

#: Root of the emitted-detection cache (`scripts/perception/emit.py`).
#: Plain relative path, matching `mountnav.stages` and `viewer.episodes` -
#: every tool here runs from the repo root.
DETECTIONS_ROOT = Path("data/detections")

#: The variant to prefer when several parameter sets have been emitted. The
#: directory name IS the parameter set (emit.py's `variant_name`), so this
#: is a full statement of which rule produced the suggestions rather than a
#: label that can go stale against its contents.
DEFAULT_VARIANT = "density_lb050_p098_pk050_cur020_nex040"


@dataclass(frozen=True)
class Suggestion:
    """One machine-proposed box, in label coordinates.

    `bbox` is already the `[u0, v0, u1, v1]` corner form `labels_io` stores,
    so accepting one is a straight `add_box` - there is deliberately no
    second, "suggested" shape that could be saved by accident."""
    cls: str
    bbox: list[float]
    confidence: float


def box_from_uv_extent(uv, extent) -> list[float]:
    """Centre + size -> `[u0, v0, u1, v1]`.

    `extent` is a (width, height) in the same normalized units as `uv`;
    `abs()` because a mirrored extent is a corner-order question, not a
    negative box."""
    u, v = float(uv[0]), float(uv[1])
    w, h = abs(float(extent[0])) / 2, abs(float(extent[1])) / 2
    return [u - w, v - h, u + w, v + h]


def suggestions_from_row(row: dict | None,
                         classes: tuple[str, ...] = CLASSES) -> list[Suggestion]:
    """The suggestible boxes in one `detections.jsonl` row.

    A class block is skipped unless it is `present` **and** carries both a
    `uv` and an `extent`: `present` with a null extent means perception knows
    where the ring is but not how big it is, and a made-up size drawn as a
    box is a wrong suggestion, which costs more to reject than a missing one
    costs to draw by hand.

    Boxes are **clamped to the frame** with the same helper a hand-drawn box
    uses (`boxes_geom.clamp_box`), so an accepted proposal and a drawn box
    obey one rule rather than two that can disagree. 10.9% of the proposals
    on the current target lists run off an edge (measured 2026-08-26); a
    ring leaving the frame is a real ring, so these are trimmed and offered
    rather than dropped. One that clamps away to nothing was entirely
    off-screen and is dropped - it is the absence of a ring.
    """
    out: list[Suggestion] = []
    for block in (row or {}).get("classes") or ():
        cls = block.get("cls")
        if cls not in classes or not block.get("present"):
            continue
        uv, extent = block.get("uv"), block.get("extent")
        if uv is None or extent is None:
            continue
        bbox = clamp_box(box_from_uv_extent(uv, extent))
        if is_degenerate(bbox):
            continue
        out.append(Suggestion(cls=cls, bbox=bbox,
                              confidence=float(block.get("confidence") or 0.0)))
    return out


def row_for_frame(rows: dict[int, dict], ticks, frame_idx: int) -> dict | None:
    """The cache row for frame `frame_idx`, joined on `seq` - see the module
    docstring for why this is never a positional lookup."""
    if not (0 <= frame_idx < len(ticks)):
        return None
    return rows.get(int(getattr(ticks[frame_idx], "seq", -1)))


def pending_suggestions(suggestions: list[Suggestion],
                        boxes: list[dict]) -> list[Suggestion]:
    """Suggestions for classes this frame has no committed box for yet.

    Per class rather than per frame: a human who drew the `current` ring by
    hand has answered nothing about `next`, and dropping the whole set there
    would throw away the half of the suggestion that is still worth having.
    """
    answered = {b.get("cls", CURRENT) for b in boxes}
    return [s for s in suggestions if s.cls not in answered]


def _opened_note(directory: Path, ref: str) -> str:
    """"which cache is open" as a line, detector fingerprint included.

    The directory name states the SELECTION rule and nothing about the
    detector (`emit.py:variant_name` derives it from `SelectParams` only),
    so two generations can present identical names - which is what happened
    on 2026-08-26 when `yolo_2class_lab2.pt` emitted a byte-identical name
    under a second root. The md5s are in `meta.json`; this puts them where
    they are actually read.
    """
    fp = variant_from_dir(directory, directory.parent.name).fingerprint
    return f"v2 cache: {ref}  [{fp or 'no lineage'}]"


def find_variant_dir(stage: str, variant: str | None = None,
                     root: Path = DETECTIONS_ROOT) -> tuple[Path | None, str]:
    """`(directory, note)` for a stage's detection cache.

    `variant` names one explicitly, either as a bare name under this
    stage's root or as a **cross-root `root/name` ref** (`viewer.variants`).
    The second form is what reaches a *second detector generation*: a
    candidate detector's emissions land under their own root
    (`data/detections/hybrid_lab2/`), and before this the labeler could not
    be pointed at them at all - the only reachable cache was the one whose
    root happened to equal the stage name.

    Otherwise `DEFAULT_VARIANT` wins if it exists, and failing that the most
    recently written variant - a stage with exactly one emitted parameter
    set (the normal case) then works without anybody having to type its
    name, while the note always says which one was actually opened, since
    two variants differ by the selection rule and confusing them silently is
    the whole failure this layout exists to prevent."""
    stage_dir = root / stage
    if variant and "/" in variant:
        found = find_variant(variant, root)
        return (found.path, _opened_note(found.path, found.ref)) if found else \
            (None, f"no v2 cache at {root / variant}")
    if variant:
        cand = stage_dir / variant
        if cand.is_dir():
            return cand, _opened_note(cand, variant)
        # a name that exists under OTHER roots is the interesting failure:
        # it means the cache is there but belongs to a different detector
        # generation, and naming it `root/name` is how to reach it
        elsewhere = sorted({v.ref for v in discover_variants(root)
                            if v.name == variant})
        return None, (f"no v2 cache at {cand}"
                      + (f" - that name exists as {', '.join(elsewhere)}"
                         if elsewhere else ""))
    if not stage_dir.is_dir():
        return None, f"no v2 cache at {stage_dir}"
    preferred = stage_dir / DEFAULT_VARIANT
    if preferred.is_dir():
        return preferred, _opened_note(preferred, DEFAULT_VARIANT)
    variants = sorted((d for d in stage_dir.iterdir() if d.is_dir()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
    if not variants:
        return None, f"no v2 cache under {stage_dir}"
    return variants[0], _opened_note(variants[0], variants[0].name)


class SuggestionSource:
    """Cached v2 detections for a whole labeling session.

    One `{seq: row}` dict per episode, built on first visit and kept: a
    500 KB jsonl parses in a few ms, and a random batch bounces between
    episodes constantly, so re-reading per frame would be the same file
    parsed hundreds of times.
    """

    def __init__(self, variant_dir: Path | None, note: str = "") -> None:
        self.variant_dir = variant_dir
        self.note = note or ("" if variant_dir else "no v2 detection cache")
        self._rows: dict[str, dict[int, dict]] = {}
        self._errors: dict[str, str] = {}

    @classmethod
    def for_stage(cls, stage: str, variant: str | None = None,
                  root: Path = DETECTIONS_ROOT) -> "SuggestionSource":
        directory, note = find_variant_dir(stage, variant, root)
        return cls(directory, note)

    @property
    def available(self) -> bool:
        return self.variant_dir is not None

    def _rows_for(self, episode_dir: Path) -> dict[int, dict]:
        name = Path(episode_dir).name
        if name in self._rows:
            return self._rows[name]
        rows: dict[int, dict] = {}
        path = (self.variant_dir / name / "detections.jsonl") if self.variant_dir else None
        if path is not None and path.exists():
            try:
                rows = read_detection_rows(path)
            except (OSError, ValueError) as exc:
                # a truncated cache for one episode must not stop the other
                # 85 being labelled with assistance. Distinct from a cache
                # that simply is not there: one is an episode nobody has run
                # perception over, the other is a file to go and fix.
                self._errors[name] = f"{type(exc).__name__}: {exc}"[:60]
        self._rows[name] = rows
        return rows

    def for_frame(self, episode_dir: Path, frame_idx: int,
                  ticks) -> tuple[list[Suggestion], str]:
        """`(suggestions, note)` for one frame. The note is what the UI
        shows when the list is empty, so "no cache", "not observed" and
        "observed, found nothing" stay distinguishable - they mean very
        different things about the detector."""
        if self.variant_dir is None:
            return [], self.note
        rows = self._rows_for(episode_dir)
        name = Path(episode_dir).name
        if name in self._errors:
            return [], f"v2 cache unreadable: {self._errors[name]}"
        if not rows:
            return [], f"no v2 cache for {name}"
        row = row_for_frame(rows, ticks, frame_idx)
        if row is None:
            return [], "frame not observed by v2"
        return suggestions_from_row(row), self.note
