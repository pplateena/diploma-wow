"""Course/mount planning list - what to fly next.

Extracted 2026-08-16 from what had become an ever-growing comment block of
past/planned `scripts/record.py` invocations (see git history on that file
for the pre-extraction form) - the exact pain point the recorder UI
(scripts/record_ui.py) exists to fix. This file is *intent* only ("plan to
fly this course/mount next"); it deliberately does not track whether an
entry has actually been recorded - that's always read live from
`data/episodes/*/manifest.json`'s own `course` field via `recorded_courses`
below, so the plan can never go stale relative to what's actually on disk.

As of 2026-08-17 this file is written by more than just the user's editor:
`RecorderApp` (`recorder/ui.py`) appends any manually-typed course/mount
pair that isn't already in the plan when a recording starts, and reloads
the file live (not just once at startup) since the user edits it directly
too - both directions need to stay consistent, so `save_plan` preserves the
file's hand-edited one-entry-per-line style (blank line between `section`
groups) rather than collapsing it to `json.dumps`'s default single-line
array.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

# Anchored to the repo root, not the current working directory - a
# cwd-relative default here silently wrote a real recording to
# scripts/data/episodes/ instead of data/episodes/ when scripts/record_ui.py
# was launched from inside scripts/ (found live, 2026-08-17). scripts/
# record.py's own --out remains a plain user-supplied CLI arg, unaffected -
# only the auto-suggested defaults here needed anchoring.
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_PLAN_PATH = REPO_ROOT / "data" / "course_plan.json"
DEFAULT_EPISODES_ROOT = REPO_ROOT / "data" / "episodes"

_RUN_NUM_RE = re.compile(r"run(\d+)$")


@dataclass(frozen=True)
class PlanEntry:
    course: str
    mount: str
    run_hint: str
    section: str = "main"


def load_plan(path: Path = DEFAULT_PLAN_PATH) -> list[PlanEntry]:
    if not path.exists():
        return []
    return [PlanEntry(**row) for row in json.loads(path.read_text())]


def save_plan(entries: list[PlanEntry], path: Path = DEFAULT_PLAN_PATH) -> None:
    """One compact JSON object per line, with a blank line wherever
    `section` changes between consecutive entries - matches the file's
    existing hand-edited style (visual grouping by section) instead of
    collapsing it to `json.dumps`'s default single-line array, since the
    user edits this file directly too."""
    lines = ["["]
    prev_section: str | None = None
    for i, entry in enumerate(entries):
        if prev_section is not None and entry.section != prev_section:
            lines.append("")
        comma = "," if i < len(entries) - 1 else ""
        lines.append(f"  {json.dumps(asdict(entry))}{comma}")
        prev_section = entry.section
    lines.append("]")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def normalize_name(raw: str) -> str:
    """Course/mount naming convention every real entry already follows
    (`Bronze_courier`, `sundapple_copse_circuit_advanced`, ...) -
    underscores, not spaces. Applied to manually-typed UI input so a typo
    like "Windborne Velocity" doesn't silently create a course/mount name
    that looks different from everything else in the plan and in
    `data/episodes/*/manifest.json`."""
    return raw.strip().replace(" ", "_")


def recorded_courses(episodes_root: Path = DEFAULT_EPISODES_ROOT) -> set[str]:
    """Course names that already have at least one recorded episode -
    derived live from manifests, not stored, so it can't drift out of sync
    with `data/episodes/`."""
    courses: set[str] = set()
    if not episodes_root.is_dir():
        return courses
    for d in episodes_root.iterdir():
        manifest_path = d / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            course = json.loads(manifest_path.read_text()).get("course")
        except json.JSONDecodeError:
            continue
        if course:
            courses.add(course)
    return courses


def next_run_out_dir(plan: list[PlanEntry],
                      episodes_root: Path = DEFAULT_EPISODES_ROOT) -> Path:
    """Next `runN` to record into: one past the highest run number seen
    *anywhere* - existing `episodes_root` directories, or `run_hint`s
    already in the plan (entries like "run_control" don't parse as
    numbered and are simply ignored, not an error). Taking the max of both
    sources, not just one, means a plan entry added ahead of actually
    recording it (as the user does directly in the JSON) still reserves
    its number - the suggested --out never collides with a planned-but-
    not-yet-recorded run."""
    numbers = [0]
    if episodes_root.is_dir():
        for d in episodes_root.iterdir():
            if m := _RUN_NUM_RE.fullmatch(d.name):
                numbers.append(int(m.group(1)))
    for entry in plan:
        if m := _RUN_NUM_RE.fullmatch(entry.run_hint):
            numbers.append(int(m.group(1)))
    return episodes_root / f"run{max(numbers) + 1}"


def next_unrecorded_entry(plan: list[PlanEntry], recorded: set[str]) -> PlanEntry | None:
    """First plan entry whose course has no recorded episode yet, in plan
    order - what the UI's "fill from plan" button offers next. `None` once
    every planned course has at least one recording."""
    for entry in plan:
        if entry.course not in recorded:
            return entry
    return None
