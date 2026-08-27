"""Targeted frame lists - a labeling session driven by an explicit list of
frames instead of the picker's random/section sampling (2026-08-26).

The sampler answers "give me a representative batch". It cannot answer
"label the 300 frames where v2 and the labels disagree", "label the frames
this policy flew badly", or "label the frames around every ring switch" -
and those are the batches worth labelling once a detector exists, because
they are the ones that change it. Choosing frames is a separate job from
labelling them, so it is a separate process: something writes a list, this
reads it.

## Format

    {"name": "v2-disagrees-2026-08-26",
     "frames": [{"episode": "data/episodes/run21", "frame_idx": 25}, ...]}

`episode` is the same relative path string the label records store
(`str(Path("data/episodes/runN"))`), so a frame in a list and a frame in
`ring_bboxes.json` are the same key with no translation - which is what
lets "already labelled" be answerable without opening an episode.

Order is preserved exactly. A generator that ordered its frames by how
badly the detector missed is making a statement, and re-sorting it here
would discard that; duplicates are dropped (keeping the first occurrence)
because labelling the same frame twice in one pass is never intended.

## Already-labelled frames

Kept and marked, not silently dropped. `annotate` tags every entry
`labelled` / `skipped` / `new`, and `unlabelled` filters to the last of
those. A list that comes back "0 frames" because it was generated against a
label set that has since grown must say so, rather than looking like a bad
query.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from mountnav.viewer.labels_io import is_skipped

#: `annotate` states, in the order a session cares about them.
NEW, LABELLED, SKIPPED = "new", "labelled", "skipped"


@dataclass(frozen=True)
class FrameList:
    name: str
    #: `(episode_dir, frame_idx)` - the exact shape `RandomBatchScreen`
    #: takes, so a targeted list needs no separate screen.
    frames: tuple[tuple[Path, int], ...]

    def __len__(self) -> int:
        return len(self.frames)


def parse_frame_list(doc: dict, name_hint: str = "",
                     episodes_root: Path = Path("data/episodes")) -> FrameList:
    """Validate one loaded document. Raises `ValueError` with what is wrong
    and where - a generator writing a malformed list has a bug worth seeing
    the frame number of, not one worth silently skipping past."""
    if not isinstance(doc, dict):
        raise ValueError("frame list must be a JSON object")
    entries = doc.get("frames")
    if not isinstance(entries, list):
        raise ValueError('frame list needs a "frames" array')
    name = str(doc.get("name") or name_hint or "targeted")
    seen: set[tuple[str, int]] = set()
    frames: list[tuple[Path, int]] = []
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"frames[{i}] is not an object")
        episode, frame_idx = entry.get("episode"), entry.get("frame_idx")
        if not isinstance(episode, str) or not episode:
            raise ValueError(f'frames[{i}] has no "episode"')
        if not isinstance(frame_idx, int) or isinstance(frame_idx, bool) or frame_idx < 0:
            raise ValueError(f"frames[{i}].frame_idx must be a non-negative int")
        # accept a bare episode NAME as well as a path. Generators naturally
        # emit the name (it is what `labels_io` keys on, via
        # `Path(rec["episode"]).name`), while the label file stores the
        # relative path — so requiring one of the two forms would make every
        # hand-written or script-written list wrong in a way that only shows
        # up as "episode not found" at open time.
        path = Path(episode)
        if len(path.parts) == 1:
            path = episodes_root / episode
        key = (str(path), frame_idx)
        if key in seen:
            continue
        seen.add(key)
        frames.append((path, frame_idx))
    return FrameList(name=name, frames=tuple(frames))


def load_frame_list(path: str | Path,
                    episodes_root: Path = Path("data/episodes")) -> FrameList:
    p = Path(path)
    try:
        doc = json.loads(p.read_text())
    except json.JSONDecodeError as exc:
        raise ValueError(f"{p}: not valid JSON ({exc})") from exc
    return parse_frame_list(doc, name_hint=p.stem, episodes_root=episodes_root)


def annotate(frames, labels: list[dict]) -> list[tuple[Path, int, str]]:
    """`(episode, frame_idx, state)` for each entry, state one of
    `new`/`labelled`/`skipped`.

    Matched by exact `(str(episode), frame_idx)`, the same key every other
    label consumer uses (`labels_io.boxes_of`, `sampling.build_pool`) - a
    resolved or absolute path here would match nothing and report a fully
    labelled list as untouched."""
    known = {(lbl["episode"], lbl["frame_idx"]):
             (SKIPPED if is_skipped(lbl) else LABELLED) for lbl in labels}
    return [(path, idx, known.get((str(path), idx), NEW)) for path, idx in frames]


def unlabelled(frames, labels: list[dict]) -> list[tuple[Path, int]]:
    """Just the entries with no record at all. A *skipped* frame counts as
    answered here: `s` means "there is something here I am not labelling
    yet" (`labels_io.SKIP_KEY`), and re-serving it every session is how a
    deferred frame becomes a frame nobody can get past."""
    return [(path, idx) for path, idx, state in annotate(frames, labels)
            if state == NEW]


def counts(frames, labels: list[dict]) -> dict[str, int]:
    """`{new, labelled, skipped}` - what the header shows so a list that is
    mostly already done says so before the session starts."""
    out = {NEW: 0, LABELLED: 0, SKIPPED: 0}
    for _path, _idx, state in annotate(frames, labels):
        out[state] += 1
    return out
