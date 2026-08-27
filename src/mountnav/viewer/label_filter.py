"""Filtered re-review of an existing label set (2026-08-23).

Labeling consistency is the whole game (docs/LABELING.md), and the way it
fails is a rule that shifts halfway through - so there has to be a way to
pull up *every frame that matches a condition* and look at them together.
Concretely, the first thing this was needed for: after deciding that
`self` never determines traversability, find the 12 `self` boxes and check
which of them also had terrain in the way.

The result is a plain list of `(episode_path, frame_idx)` - the same shape
the random-batch labeler already walks - so reviewing reuses the labeling
screen instead of growing a second, subtly different editor.

Frame-level conditions (section, episode) and box-level conditions (class,
occlusion, traversability, edge proximity) compose differently on purpose: a
frame matches if **any one of its boxes** satisfies all the box-level
conditions. Filtering for `solid` shows you frames containing a solid box,
not frames where every box is solid.

An empty set means "no constraint on this field", so the default filter
matches everything.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from mountnav.viewer.labels_io import CURRENT, episode_exists, is_skipped

#: Pseudo-class for a frame labelled "no ring visible" (an empty box list).
#: A negative has no boxes, so it can never satisfy a box-level condition -
#: selecting it is the only way to review negatives at all.
NONE_CLASS = "none"

#: Pseudo-class for a frame deliberately passed over (`labels_io.SKIP_KEY`).
#: Its own selector because a skip is neither a labelled frame nor a
#: negative, and finding them again is the entire reason skipping records
#: anything at all.
SKIP_CLASS = "skipped"

#: Selects boxes carrying no answer on that axis - the ones created while
#: "skip class prompt" was on. Deferring a class is only safe if the
#: deferred boxes can be found again.
UNSET_TRAVERSE = "unset"
UNSET_OCCLUSION = "unset"


@dataclass(frozen=True)
class LabelFilter:
    classes: frozenset[str] = field(default_factory=frozenset)
    occlusions: frozenset[str] = field(default_factory=frozenset)
    traversabilities: frozenset[str] = field(default_factory=frozenset)
    sections: frozenset[str] = field(default_factory=frozenset)
    episode_contains: str = ""
    edge: str = "any"          # "any" | "near" | "far"

    def box_constrained(self) -> bool:
        """Whether anything here can only be judged per box."""
        return bool(self.occlusions or self.traversabilities or self.edge != "any"
                    or (self.classes - {NONE_CLASS, SKIP_CLASS}))


def _frame_size(episode: str, cache: dict) -> tuple[int, int]:
    if episode not in cache:
        manifest = json.loads((Path(episode) / "manifest.json").read_text())
        h, w = manifest["frame_shape"][:2]
        cache[episode] = (w, h)
    return cache[episode]


def near_edge(bbox: list[float], w: int, h: int, margin_px: float = 20.0) -> bool:
    """Derived, never stored (docs/LABELING.md). Means *near the border*,
    not *truncated by it*. 20px is asymmetric once converted to normalized
    uv, so it is applied per axis in pixels."""
    u0, v0, u1, v1 = bbox
    mu, mv = margin_px / (w / 2), margin_px / (h / 2)
    return (min(u0, u1) <= -1 + mu or max(u0, u1) >= 1 - mu
            or min(v0, v1) <= -1 + mv or max(v0, v1) >= 1 - mv)


def _box_matches(box: dict, filt: LabelFilter, w: int, h: int, margin_px: float) -> bool:
    if (filt.classes - {NONE_CLASS, SKIP_CLASS}) and box.get("cls", CURRENT) not in filt.classes:
        return False
    if filt.occlusions and (box.get("occlusion") or UNSET_OCCLUSION) not in filt.occlusions:
        return False
    if filt.traversabilities:
        # a `next` box has no axis B by design, so it is not "unanswered" -
        # it can never satisfy a traversability filter at all
        if box.get("cls", CURRENT) != CURRENT:
            return False
        answer = box.get("traversable") or UNSET_TRAVERSE
        if answer not in filt.traversabilities:
            return False
    if filt.edge != "any":
        is_near = near_edge(box["bbox"], w, h, margin_px)
        if (filt.edge == "near") != is_near:
            return False
    return True


def matching_frames(labels: list[dict], filt: LabelFilter,
                    sections: dict[str, str] | None = None,
                    margin_px: float = 20.0) -> list[tuple[Path, int]]:
    """`(episode_path, frame_idx)` for every labelled frame matching `filt`,
    in label-file order."""
    sections = sections or {}
    dims: dict[str, tuple[int, int]] = {}
    out: list[tuple[Path, int]] = []
    for lbl in labels:
        episode = lbl["episode"]
        name = Path(episode).name
        if filt.sections and sections.get(name) not in filt.sections:
            continue
        if filt.episode_contains and filt.episode_contains not in name:
            continue
        if not episode_exists(lbl):
            # a live-control recording labelled and later deleted
            # (labels_io.orphans) - reading its manifest below would crash
            # the whole review pass over one stale record instead of just
            # excluding it, same as every training consumer already does
            # via `trainable()`
            continue

        if is_skipped(lbl):
            # skipped frames surface only when asked for by name - they are
            # not labelled data and must never leak into a content filter
            if SKIP_CLASS in filt.classes and not filt.box_constrained():
                out.append((Path(episode), lbl["frame_idx"]))
            continue
        if not lbl["boxes"]:
            # a negative matches only when explicitly asked for, and never
            # when a box-level condition is set - it has no boxes to satisfy it
            if NONE_CLASS in filt.classes and not filt.box_constrained():
                out.append((Path(episode), lbl["frame_idx"]))
            continue
        if filt.classes and not (filt.classes - {NONE_CLASS, SKIP_CLASS}):
            continue      # asked for negatives and/or skips only

        w, h = _frame_size(episode, dims)
        if any(_box_matches(b, filt, w, h, margin_px) for b in lbl["boxes"]):
            out.append((Path(episode), lbl["frame_idx"]))
    return out
