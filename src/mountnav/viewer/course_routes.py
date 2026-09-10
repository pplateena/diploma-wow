"""Course routes - the ordered world positions of a course's checkpoint
rings, marked by hand in the episode viewer (2026-09-08, `atlas`).

The operator scrubs a continuous recording and marks the single frame where
the player passes *through* each ring. The player's world position at that
frame is the ring's position; frame order is ring order. The result is one
JSON file per (course, mode, episode):

    data/courses_routes/<course>/<mode>/<episode>.json

    {"schema": 1,
     "course": "river_rapids",
     "mode": "default",
     "episode": "data/episodes/g5_river_opt1",
     "marked": "2026-09-08T00:41:03",
     "rings": [{"i": 0, "x": 1234.56, "y": -789.01,
                "game_time": 87654.321, "frame_idx": 143}]}

**Keyed by MODE, not just by course** (2026-09-08). A course has several race
modes - `default`, `reverse`, and later `advanced`/`challenge` - and they do not
share a route: `advanced`/`challenge` *add* checkpoints, and while `reverse` is
believed to reuse the default mode's checkpoint locations in reverse order,
the owner's own caveat is "it might not be 1 to 1 on all courses". So a mode
owns its ring list outright and nothing here derives one mode's route from
another's. `scripts/ring_map_stats.py` cross-checks `default` against
`reverse` opportunistically (pairing `i` against `N-1-i`) and reports a
count mismatch plainly rather than assuming the symmetry holds.

**`game_time` is the authority. `frame_idx` is a convenience hint only.**
`docs/RECORDER_FREEZE.md` sections 1-2 are the contract: a join between a
mark and anything else - a tick, a frame, a second run of the same course -
goes through `game_time`, never through row position. `frame_idx` exists so
the viewer can jump back to the marked frame in the episode it was marked
against, and for nothing else. A consumer that joins on `frame_idx`
recreates the exact failure the freeze exists to prevent: `takeover_pct`
read 26.44% against a true 1.84% because compaction broke a 1:1 line/index
correspondence that nothing enforced.

**Not stage-scoped, deliberately.** A route describes the *world*, and the
world does not change when a label generation does; `data/labels/<stage>/`
holds one generation's opinion about pixels, but a ring sits where it sits.
Stage-scoping would force the next stage to re-mark every course by hand or
copy the files across. The precedent is `data/course_plan.json` - a
world-describing registry that is likewise not scoped.

**`i` is derived from frame order on every write**, never carried as mutable
state. Removing the third of five marks leaves four marks numbered 0..3, not
a hole and not a stale tail.

**Nothing here enforces one mark per ring.** Nothing in the data knows what
a ring is, so a duplicate cannot be detected mechanically without inventing
a distance threshold nobody has measured. `spacings()` exists instead: a
~5 yd gap in a column of ~300 yd gaps is a duplicate a human sees at once.
Visible, not impossible.
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

from mountnav.recorder.plan import DEFAULT_MODE, MODES
from mountnav.viewer.courses import NO_SOURCE, PLAN, UNKNOWN_COURSE, CourseId

#: Top level, NOT under `data/<kind>/<stage>/` - see the module docstring.
ROUTES_ROOT = Path("data/courses_routes")

SCHEMA = 1


def _root(root: Path | None) -> Path:
    return Path(root) if root is not None else ROUTES_ROOT


def course_name(course: str | CourseId) -> str:
    """The directory name for `course`, refusing anything unidentifiable.

    A `CourseId` whose source is `NO_SOURCE` is an episode neither the plan
    nor the centroid clustering could place. An unnamed course cannot own a
    file: the name IS the identity here, and `?/g5_river_opt1.json` would be
    a route nothing could ever look up again.
    """
    if isinstance(course, CourseId):
        if course.source == NO_SOURCE:
            raise ValueError(
                "this episode's course could not be identified (no course_plan "
                "entry and no centroid cluster) - a route file is keyed by "
                "course name, so there is nothing to write it under")
        # Only the PLAN names a course. A centroid-derived name is a guess, and
        # when no episode in the cluster is planned it is not even a course
        # name: `derived_name` falls back to the cluster's alphabetically-first
        # EPISODE, so a route would land at
        # `g6_azure_default_opt1/default/g6_azure_reverse_opt1.json` - keyed by
        # an episode, silently, and never found again under the real course.
        # A route is a durable, hand-marked, git-tracked artifact; it is not
        # keyed by a guess. (Accepted until 2026-09-10; see the devlog.)
        if course.source != PLAN:
            raise ValueError(
                f"course {course.name!r} was inferred ({course.source}), not "
                f"read from the course plan - add this episode to the plan "
                f"before marking its route, so the file is keyed by the real "
                f"course name")
        name = course.name
    else:
        name = str(course)
    name = name.strip()
    if not name or name == UNKNOWN_COURSE:
        raise ValueError(f"refusing to write a route for course {name!r}")
    if name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError(f"course name {name!r} is not a usable directory name")
    return name


def mode_name(mode: str | None) -> str:
    """The directory name for a race mode, refusing an unknown one.

    Required everywhere rather than defaulted: a route filed under the wrong
    mode is a route for a different set of rings, and an implicit default is
    exactly the convention-that-nothing-enforces shape this format was frozen
    to avoid. `manifest_mode` is the one place a missing value is resolved,
    and it says why.
    """
    name = str(mode or "").strip().lower()
    if name not in MODES:
        raise ValueError(f"unknown race mode {mode!r}; known: {list(MODES)}")
    return name


def manifest_mode(manifest: dict | None) -> str:
    """Which mode a recorded episode was flown in, from its own manifest.

    A manifest with no `mode` predates the field (2026-09-08) - every such
    recording was made before `reverse` was recordable at all, so `default`
    is what it was, not a guess about what it might have been. Anything
    recorded after the field exists carries it explicitly.
    """
    value = (manifest or {}).get("mode")
    return mode_name(value) if value else DEFAULT_MODE


def episode_key(episode: Path | str) -> str:
    """What goes in the file's `episode` field: the same relative-path string
    the label records already store (`str(Path("data/episodes/runN"))`), so
    the two sets of records can be matched without a second convention."""
    return str(episode)


def episode_file_name(episode: Path | str) -> str:
    """The route file's basename - the episode directory's own name."""
    return Path(episode).name


def route_path(course: str | CourseId, mode: str, episode: Path | str,
               root: Path | None = None) -> Path:
    return (_root(root) / course_name(course) / mode_name(mode)
            / f"{episode_file_name(episode)}.json")


# -- reading ----------------------------------------------------------------

def load(course: str | CourseId, mode: str, episode: Path | str,
         root: Path | None = None) -> dict | None:
    """The stored document, or `None` when this episode has no route file.

    A malformed file reads as `None` rather than raising: this is opened by
    a UI on every episode it shows, and one bad file must not stop the
    viewer, same tolerance `episodes.discover_episodes` already has."""
    path = route_path(course, mode, episode, root)
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("rings"), list):
        return None
    return doc


def marks(course: str | CourseId, mode: str, episode: Path | str,
          root: Path | None = None) -> list[dict]:
    """This episode's ring marks in frame order; `[]` when unmarked."""
    doc = load(course, mode, episode, root)
    return list(doc["rings"]) if doc else []


def courses(root: Path | None = None) -> list[str]:
    """Course names that have at least one route file, in any mode."""
    base = _root(root)
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir()
                  if d.is_dir() and any(d.glob("*/*.json")))


def modes(course: str | CourseId, root: Path | None = None) -> list[str]:
    """Modes of `course` that have at least one route file, in `MODES` order.

    Declaration order, not alphabetical, so `default` leads and a report reads
    in the order the modes were defined rather than in the order their names
    happen to sort."""
    d = _root(root) / course_name(course)
    if not d.is_dir():
        return []
    present = {p.name for p in d.iterdir() if p.is_dir() and any(p.glob("*.json"))}
    return [m for m in MODES if m in present]


def sources(course: str | CourseId, mode: str,
            root: Path | None = None) -> list[str]:
    """Episode names that carry a route for `course` in `mode` - the
    independent runs a cross-check compares (`scripts/ring_map_stats.py`).

    Per mode, never pooled across modes: two modes are two different ring
    lists, so comparing a `default` run against a `reverse` one as if they
    were repeats of the same thing is a category error, not a disagreement."""
    d = _root(root) / course_name(course) / mode_name(mode)
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.json"))


def route_files(episode: Path | str, root: Path | None = None) -> list[Path]:
    """Every route file that marks `episode`, across all courses.

    Searched by file name rather than by course, because the caller that
    needs this (`viewer.trim`) knows only which episode it is about to
    rewrite - and now across every mode too, since one episode is marked
    under exactly one (course, mode) but the caller knows neither."""
    base = _root(root)
    if not base.is_dir():
        return []
    name = f"{episode_file_name(episode)}.json"
    return sorted(p for p in base.glob(f"*/*/{name}") if p.is_file())


def has_marks(episode: Path | str, root: Path | None = None) -> bool:
    """Whether any course's route file records a mark in this episode.

    What `viewer.trim` asks before touching an episode: a route mark is
    anchored to a `game_time` that a trim can delete outright, and remapping
    one is a decision about which marks survive, not a mechanical fixup."""
    for path in route_files(episode, root):
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get("rings"):
            return True
    return False


# -- writing ----------------------------------------------------------------

def _ordered(rings: list[dict]) -> list[dict]:
    """`rings` in frame order with `i` re-derived from that order.

    Ordered by `game_time`, not by `frame_idx` and not by list position:
    `game_time` is the authority (module docstring), it is strictly
    monotonic within an episode over all 23,425 measured ticks, and it is
    the only key that stays meaningful if the frames are ever re-derived."""
    ordered = sorted(rings, key=lambda r: float(r["game_time"]))
    return [{"i": i,
             "x": float(r["x"]), "y": float(r["y"]),
             "game_time": float(r["game_time"]),
             "frame_idx": int(r["frame_idx"])}
            for i, r in enumerate(ordered)]


def save(course: str | CourseId, mode: str, episode: Path | str,
         rings: list[dict], root: Path | None = None,
         marked: str | None = None) -> Path:
    """Writes this episode's route, `i` re-derived from frame order.

    Refuses an unidentifiable course (`course_name`). Writing an empty ring
    list removes the file rather than leaving a route that claims a course
    has no rings - "never marked" and "marked as having zero rings" would
    otherwise be indistinguishable, and only the first is true."""
    path = route_path(course, mode, episode, root)
    ordered = _ordered(rings)
    if not ordered:
        path.unlink(missing_ok=True)
        return path
    doc = {"schema": SCHEMA,
           "course": course_name(course),
           # In the document as well as in the path: a file that is moved,
           # copied or read on its own must still say which route it is.
           "mode": mode_name(mode),
           "episode": episode_key(episode),
           "marked": marked or datetime.now().isoformat(timespec="seconds"),
           "rings": ordered}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n")
    return path


def mark(course: str | CourseId, mode: str, episode: Path | str, x: float,
         y: float, game_time: float, frame_idx: int,
         root: Path | None = None) -> list[dict]:
    """Records a ring pass at this frame; returns the whole ring list.

    A second mark on the *same frame* replaces the first rather than
    stacking - that is one keypress landing twice, not two rings. It is the
    only de-duplication here, and it needs no threshold: `game_time` is
    exact and has zero duplicates within an episode."""
    existing = [r for r in marks(course, mode, episode, root)
                if float(r["game_time"]) != float(game_time)]
    existing.append({"x": x, "y": y, "game_time": game_time, "frame_idx": frame_idx})
    save(course, mode, episode, existing, root)
    return marks(course, mode, episode, root)


def unmark_nearest(course: str | CourseId, mode: str, episode: Path | str,
                   game_time: float, root: Path | None = None) -> list[dict]:
    """Removes the mark closest to `game_time`; returns the remaining list.

    No-op when there is nothing marked. The removal renumbers - `i` is
    derived on every write, so four marks stay 0..3."""
    existing = marks(course, mode, episode, root)
    if not existing:
        return existing
    victim = min(existing, key=lambda r: abs(float(r["game_time"]) - float(game_time)))
    save(course, mode, episode, [r for r in existing if r is not victim], root)
    return marks(course, mode, episode, root)


def unmark_index(course: str | CourseId, mode: str, episode: Path | str, i: int,
                 root: Path | None = None) -> list[dict]:
    """Removes the mark currently numbered `i` - what the panel's per-row
    remove control calls."""
    existing = marks(course, mode, episode, root)
    keep = [r for r in existing if int(r.get("i", -1)) != int(i)]
    if len(keep) == len(existing):
        return existing
    save(course, mode, episode, keep, root)
    return marks(course, mode, episode, root)


# -- geometry (report only) --------------------------------------------------

def distance(a: dict, b: dict) -> float:
    """Ground-plane distance between two marks, in yards. 2D by definition:
    the addon reads only `posY, posX` because `posZ` is always 0 in the open
    world (`docs/RECORDER_FREEZE.md` section 6)."""
    return math.hypot(float(a["x"]) - float(b["x"]), float(a["y"]) - float(b["y"]))


def spacings(rings: list[dict]) -> list[float | None]:
    """Distance from each mark to the one before it; `None` for the first.

    The duplicate detector that is a human eye rather than a threshold: a
    ~5 yd entry in a column of ~300 yd entries is one ring marked twice."""
    return [None if i == 0 else distance(rings[i - 1], r)
            for i, r in enumerate(rings)]
