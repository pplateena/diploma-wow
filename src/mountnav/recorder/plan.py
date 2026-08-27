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
#: The gen5 plan. Flipped from `course_plan.json` on 2026-08-27: that file is
#: now the historical archive, and it still carries the `dirty`/`optimal`/
#: `manual` rows whose sections the audit found were doing the opposite of what
#: they claimed (`optimal` was the WORST flying in the set, 30.4 ability
#: presses/race against `clean`'s 4.3). Recording into it would keep growing a
#: file the training guard has to defend against.
#:
#: One file, written by the recorder and read by the gen5 trainer, so a section
#: cannot disagree with itself.
DEFAULT_PLAN_PATH = REPO_ROOT / "data" / "course_plan_gen5.json"
DEFAULT_EPISODES_ROOT = REPO_ROOT / "data" / "episodes"

_RUN_NUM_RE = re.compile(r"run(\d+)$")


#: What a recording is FOR. The three kinds get different treatment and must
#: never be pooled in one analysis (2026-08-24):
#:   demo    - a human demonstration of a course. Every frame is training data;
#:             must never be compacted.
#:   dagger  - a takeover recording made to collect corrections. Only its
#:             human-sourced chunks train; compaction is free.
#:   eval    - a measurement flight. Compaction is LOSSY here: it discards the
#:             pixels of policy-driven frames, so detection state on those
#:             frames can never be recomputed.
KINDS = ("demo", "dagger", "eval", "unknown")

#: What a recording is a section OF - the axis `--sections` selects on when
#: training. Distinct from KINDS: `kind` says what the recording is, `section`
#: says which pool it belongs to. `takeover` was briefly used here (2026-08-24)
#: and was wrong - it named a kind, not a pool.
#:
#: `clean-optimal` / `clean-bad` (2026-08-27) split the fresh demonstration set
#: being recorded now: per course, one near-optimal run and one that
#: deliberately makes mistakes and recovers from them. They are two different
#: things to learn from and must be selectable apart at training time
#: (`train_policy_v2.py --sections`), which is only possible if the tag is set
#: WHEN RECORDING - nothing about a finished episode says which of the two it
#: was. Listed first because they are what the recorder UI should default to
#: reaching for; the older pools stay selectable because old recordings and the
#: training filter still use them.
SECTIONS = ("clean-optimal", "clean-bad", "clean", "dirty", "optimal", "dagger", "eval")


@dataclass(frozen=True)
class PlanEntry:
    course: str
    mount: str
    run_hint: str
    section: str = "main"
    # --- registry fields (2026-08-24) -----------------------------------
    # `course_plan.json` is the single place that knows what an episode IS,
    # rather than each tool re-deriving it from the directory name.
    kind: str = "unknown"          # one of KINDS
    compacted: bool = False        # frames outside takeover runs discarded
    policy: str = ""               # checkpoint flown, for dagger/eval runs
    n_frames: int = 0              # as recorded in the manifest
    note: str = ""

    def label(self) -> str:
        """One-line summary for a browser row."""
        bits = [self.kind] if self.kind != "unknown" else []
        if self.compacted:
            bits.append("compacted")
        if self.policy:
            bits.append(self.policy.replace("policy_", ""))
        return " · ".join(bits)


def load_plan(path: Path = DEFAULT_PLAN_PATH) -> list[PlanEntry]:
    """Unknown keys in the file are ignored rather than fatal, so a plan
    written by a newer version still loads here."""
    if not path.exists():
        return []
    fields = {f for f in PlanEntry.__dataclass_fields__}
    return [PlanEntry(**{k: v for k, v in row.items() if k in fields})
            for row in json.loads(path.read_text())]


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


#: Registry fields an editor should offer, and whether each is free text.
#: `compacted` is deliberately included: it is a fact about the episode that a
#: human sometimes has to correct, e.g. after a manual copy.
EDITABLE_FIELDS = ("course", "mount", "section", "kind", "policy", "compacted", "note")


def distinct_values(plan: list[PlanEntry], field: str) -> list[str]:
    """Values already in use for `field`, for a pick-or-type control.

    Offering what is already there is what keeps `course`/`mount`/`section`
    from sprouting three spellings of the same thing - the reason
    `normalize_name` exists at all."""
    seen = {str(getattr(e, field)) for e in plan if str(getattr(e, field, "")).strip()}
    return sorted(seen, key=str.lower)


def upsert_entry(entry: PlanEntry, path: Path = DEFAULT_PLAN_PATH) -> list[PlanEntry]:
    """Replace the entry for `entry.run_hint`, or append it. Reloads from disk
    first so a concurrent hand-edit is not clobbered - the same care
    `recorder.ui._add_to_plan_if_new` takes."""
    plan = [e for e in load_plan(path) if e.run_hint != entry.run_hint]
    plan.append(entry)
    plan.sort(key=lambda e: (e.kind, e.run_hint))
    save_plan(plan, path)
    return plan


def entry_for(run_hint: str, path: Path = DEFAULT_PLAN_PATH) -> PlanEntry | None:
    return next((e for e in load_plan(path) if e.run_hint == run_hint), None)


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


def recorded_runs(episodes_root: Path = DEFAULT_EPISODES_ROOT) -> set[str]:
    """Episode directory names that exist on disk.

    The recorded/not-recorded test since 2026-08-24. It used to key on the
    *course* name (`recorded_courses`), which treats a course as done the
    moment it has one recording - so a plan listing several laps of the same
    course could only ever offer the first. Keying on `run_hint` makes each
    planned lap its own unit of work, which is what recording repeated laps
    for input variance needs. A directory counts as recorded whether or not
    it carries a readable manifest: a half-written run is still occupied."""
    if not episodes_root.is_dir():
        return set()
    return {d.name for d in episodes_root.iterdir() if d.is_dir()}


def unrecorded_entries(plan: list[PlanEntry],
                       recorded: set[str] | None = None,
                       episodes_root: Path = DEFAULT_EPISODES_ROOT) -> list[PlanEntry]:
    """Every plan entry whose `run_hint` has no episode directory yet, in plan
    order - the work still outstanding.

    The whole list rather than just the head (2026-08-27): "Fill next from
    plan" cycles through these, and filling a form creates no directory, so
    the head alone is the same row forever. It is also the list that gives the
    button its "(2/7)" position. `recorded` is the set of already-recorded run
    hints; it defaults to reading `episodes_root`. Entries with no `run_hint`
    are skipped rather than offered, since there is nothing to record them
    into."""
    if recorded is None:
        recorded = recorded_runs(episodes_root)
    return [e for e in plan if e.run_hint and e.run_hint not in recorded]


def next_unrecorded_entry(plan: list[PlanEntry],
                          recorded: set[str] | None = None,
                          episodes_root: Path = DEFAULT_EPISODES_ROOT) -> PlanEntry | None:
    """First plan entry whose `run_hint` has no episode directory yet, in
    plan order. `None` once every planned run has been recorded."""
    pending = unrecorded_entries(plan, recorded, episodes_root)
    return pending[0] if pending else None
