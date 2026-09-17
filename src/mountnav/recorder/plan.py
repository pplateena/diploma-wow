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

As of 2026-09-08 (`atlas`) this module also owns the **one** section
vocabulary (`SECTIONS_ATLAS` / `SECTIONS_KNOWN`, imported by the trainer
rather than restated there), the **mode** vocabulary (`MODES` - a course has
one route per race mode, not one per course), and the **run-name convention**
(`run_hint` / `parse_run_hint`), so an episode name is machine-checkable
instead of merely readable.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

# Anchored to the repo root, not the current working directory - a
# cwd-relative default here silently wrote a real recording to
# scripts/data/episodes/ instead of data/episodes/ when scripts/record_ui.py
# was launched from inside scripts/ (found live, 2026-08-17). scripts/
# record.py's own --out remains a plain user-supplied CLI arg, unaffected -
# only the auto-suggested defaults here needed anchoring.
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
#: The atlas plan. Flipped from `course_plan_gen5.json` on 2026-09-08, exactly
#: as that file was flipped from `course_plan.json` on 2026-08-27: **both older
#: files are now historical archives**, read by the gen5 scripts and by nothing
#: the recorder writes. It starts empty and grows - the operator types courses
#: live and `RecorderApp` appends each new course/mount pair when a recording
#: starts.
#:
#: The reason for a new file rather than more rows in the old one is the same
#: reason as last time: `course_plan.json` still carries the `dirty`/`optimal`/
#: `manual` rows whose sections the audit found were doing the opposite of what
#: they claimed (`optimal` was the WORST flying in the set, 30.4 ability
#: presses/race against `clean`'s 4.3), and `course_plan_gen5.json` carries a
#: section vocabulary the atlas round no longer records into.
#:
#: One file, written by the recorder and read by the trainer, so a section
#: cannot disagree with itself.
DEFAULT_PLAN_PATH = REPO_ROOT / "data" / "course_plan_atlas.json"
#: The previous generation's plan. Read-only history now: `scripts/gen5/` and
#: `mountnav.policy.training_gen5` still point at it so their numbers stay
#: reproducible.
GEN5_PLAN_PATH = REPO_ROOT / "data" / "course_plan_gen5.json"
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
#: says which pool it belongs to.
#:
#: **The atlas round records these three and nothing else.** `clean-optimal` is
#: the demonstration pool the round is built on (per course, per mode, one
#: near-optimal run); `dagger` is a correction recording; `eval` is a
#: measurement flight.
#:
#: This tuple and `SECTIONS_KNOWN` below are the ONE definition, imported by
#: both the recorder and the trainer. Until 2026-09-08 there were two
#: disagreeing tuples - this one offered `clean-optimal`, and
#: `scripts/gen5/gen5_common.py` accepted only `("clean", "dagger", "eval",
#: "takeover")` and raised `SystemExit` on anything else. A whole round could
#: have been recorded into a section the trainer refused.
SECTIONS_ATLAS = ("clean-optimal", "dagger", "eval")

#: Sections that exist in recorded episodes and in the archived plans but are
#: no longer offered. Kept so an old plan row still parses and an old episode is
#: still selectable by name - a tidy-up that drops one silently un-offers a
#: section the data already contains.
#:
#: `clean` was the gen5 demonstration pool as recorded; `clean-bad` was the
#: 2026-08-27 "deliberately make mistakes and recover" half of the split;
#: `takeover` named a kind rather than a pool (2026-08-24) and was wrong;
#: `dirty` was recorded deliberately weird for detector-label diversity;
#: `optimal` is the mislabelled legacy pool the audit found was the WORST
#: flying in the set; `manual` is what a hand-typed run used to be tagged.
SECTIONS_HISTORICAL = ("clean", "clean-bad", "takeover", "dirty", "optimal", "manual")

#: Kept on disk and registered, but never a training pool (2026-09-10). The
#: three unchosen g5 duplicates need a plan row so the label view names their
#: course from the plan rather than guessing it from trajectory clustering
#: (which files Stalom under Circuit - the two are 138 yd apart). A
#: `clean-optimal` row, their true content, would let the trainer admit them;
#: one did, and leaked the held-out course. `archived` is never requested.
SECTIONS_ARCHIVE = ("archived",)

#: Every section any plan row or episode may legitimately carry - what a
#: validator checks against. Atlas first, so "the easy pick" is also the first
#: offered. **Never narrow this**: it is what keeps historical plans loading.
SECTIONS_KNOWN = SECTIONS_ATLAS + SECTIONS_HISTORICAL + SECTIONS_ARCHIVE

#: A course's race MODES. Not a label: different modes can have different
#: checkpoint sets, so a course does not have one route - it has one per mode.
#:
#:   default   - the course as it is flown by default.
#:   reverse   - the same checkpoint locations, traversed in reverse order.
#:   advanced  - a harder variant; may add or move checkpoints.
#:   challenge - harder still.
#:   reverse_challenge - the challenge route, reversed.
#:
#: Names are the in-game ones ("I'd like to try the Reverse course."), so a
#: recording's mode is what the operator actually clicked. `advanced`,
#: `challenge` and `reverse_challenge` are declared but not recorded this
#: round. `default` and `reverse` are. **Do not assume `reverse` is exactly `default` read
#: backwards** - the owner: "it might not be 1 to 1 on all courses" - so
#: everything here is keyed per mode and any index pairing between two modes is
#: an opportunistic cross-check, never an assumption.
MODES = ("default", "advanced", "reverse", "challenge", "reverse_challenge")

#: What a recording with no declared mode is. Used ONLY for a plan row or a
#: manifest written before `mode` existed; the recorder always writes an
#: explicit one, and the run name always spells it out.
DEFAULT_MODE = "default"

#: The generation token every atlas-round episode name starts with.
#:
#: A GENERATION, not a stage: the taxonomy is version = major code change,
#: generation = major model/data change, stage = project phase. `atlas` is the
#: stage; `g6` is the generation recorded under it, and `g5` was the previous
#: one. Which generation is current is stated in `docs/ACTIVE_STAGE.md`, not
#: here - this is the one constant that spells the prefix out so a change is a
#: single edit.
RUN_GENERATION = "g6"

_GENERATION_RE = re.compile(r"^(g\d+)_")


def generation_of(name: str) -> str:
    """The generation token an episode name starts with (`g6`, `g5`, ...), or
    `"unknown"` for a name that carries none (`run21`, `dag_river_rapids`,
    synthetic test episodes).

    Provenance, not routing: observation stores, detection variants and
    checkpoints record it so a cache or a policy says which generation's
    recordings it was built from. It replaced a literal `"gen5"` stamped by all
    three, which made every atlas artifact claim gen5.
    """
    m = _GENERATION_RE.match(str(name))
    return m.group(1) if m else "unknown"


#: Section -> the token that stands for it in a run name. Only the sections the
#: round actually records have one; `run_hint` refuses anything else rather than
#: inventing an abbreviation nobody agreed on.
SECTION_ABBREV = {"clean-optimal": "opt", "dagger": "dag", "eval": "eval"}
_ABBREV_SECTION = {v: k for k, v in SECTION_ABBREV.items()}

#: `{generation}_{course}_{mode}_{section-abbrev}{n}`, e.g.
#: `g6_vakthros_default_opt1`. Every field is a single token, so the name parses
#: back (`parse_run_hint`) instead of being a string only a human can read.
#: Built FROM `MODES`, longest alternative first: `reverse_challenge` contains
#: the separator, so a bare `[a-z]+` group would stop at `reverse` and a naive
#: alternation would match `reverse` before `reverse_challenge`.
#:
#: `{course}` is the course's FIRST WORD, lowercase -- except when two courses
#: share it, in which case a second word is appended in camelCase to
#: disambiguate: `azure` for Azure Span Sprint but `azureStalom` for Azure Span
#: Stalom. That collision was hit live during the 2026-09-09 recording round.
#: camelCase rather than a second underscore because `_` is the field
#: separator here -- `g6_azure_stalom_reverse_opt2` has six tokens and no
#: parser can tell which two are the course.
#:
#: So the course group is `[a-zA-Z0-9-]+`, not `[a-z0-9]+`. It was the latter
#: until 2026-09-09, which silently made `g6_azureStalom_reverse_opt2` -- an
#: episode already on disk -- unparseable: `parse_run_hint` returned None and
#: the row's course, mode and section were recoverable only by hand.
#:
#: The `-` is tolerated rather than endorsed. `g6_ravine-river-rum_default_opt1`
#: was recorded from a course typed with hyphens where every other row uses
#: underscores, and a parser that rejects an episode already on disk helps
#: nobody. Whether that course should be renamed is the owner's call; the
#: hyphen is not the field separator, so accepting it costs nothing either way.
_MODE_ALT = "|".join(sorted((re.escape(m) for m in MODES), key=len, reverse=True))
_RUN_NAME_RE = re.compile(
    r"^(?P<generation>[a-z0-9]+)_(?P<course>[a-zA-Z0-9-]+)_(?P<mode>" + _MODE_ALT + r")_"
    r"(?P<abbrev>[a-z]+)(?P<n>\d+)$")


@dataclass(frozen=True)
class PlanEntry:
    course: str
    mount: str
    run_hint: str
    section: str = "main"
    #: Which race mode of `course` was flown (`MODES`). First-class, not a
    #: label: `default` and `reverse` are different routes over the same
    #: world, and `medium`/`hard` add checkpoints, so the ring map, the plan
    #: row and the run name all key on it. Like `section`, it CANNOT be
    #: recovered from a finished recording - nothing in the frames or the
    #: telemetry says which mode the race was.
    mode: str = DEFAULT_MODE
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
EDITABLE_FIELDS = ("course", "mount", "section", "mode", "kind", "policy",
                   "compacted", "note")


def distinct_values(plan: list[PlanEntry], field: str) -> list[str]:
    """Values already in use for `field`, for a pick-or-type control.

    Offering what is already there is what keeps `course`/`mount`/`section`
    from sprouting three spellings of the same thing - the reason
    `normalize_name` exists at all."""
    seen = {str(getattr(e, field)) for e in plan if str(getattr(e, field, "")).strip()}
    return sorted(seen, key=str.lower)


#: A name carrying this is an evaluation flight and does NOT belong in the
#: course plan (owner, 2026-09-18). The plan is the recording registry - what
#: was flown to be trained on, and what still has to be flown. An eval flight
#: is a measurement of a policy: it is named after the course it was flown on,
#: but it is not a course the plan is asking anyone to record, it is never
#: training data, and letting it in makes "how much of the plan is recorded"
#: answer a question nobody asked. They were registered up to eval6, then
#: stopped by leaving the course field blank; this makes the rule the code's
#: rather than the operator's memory.
PLAN_EXCLUDED = ("eval",)


def plannable(run_hint: str) -> bool:
    """Whether `run_hint` may be registered in the course plan at all."""
    return not any(marker in run_hint.lower() for marker in PLAN_EXCLUDED)


class NotPlannable(ValueError):
    """Raised when something tries to register an eval flight in the plan."""


def refuse_unplannable(run_hint: str) -> None:
    if not plannable(run_hint):
        raise NotPlannable(
            f"{run_hint!r} is an evaluation flight and does not belong in the "
            f"course plan - eval flights are measurements of a policy, not "
            f"recordings the plan tracks. Record it with the plan course field "
            f"blank.")


def upsert_entry(entry: PlanEntry, path: Path = DEFAULT_PLAN_PATH) -> list[PlanEntry]:
    """Replace the entry for `entry.run_hint`, or append it. Reloads from disk
    first so a concurrent hand-edit is not clobbered - the same care
    `recorder.ui._add_to_plan_if_new` takes.

    Refuses an eval flight (`refuse_unplannable`)."""
    refuse_unplannable(entry.run_hint)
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
    `data/episodes/*/manifest.json`.

    Hyphens are NOT folded here, deliberately: SECTIONS run through this too
    and `clean-optimal` has to survive it. A hyphen inside a course name is
    handled where it actually matters, in `_words`.
    """
    return raw.strip().replace(" ", "_")


# --------------------------------------------------------------------------
# run names (2026-09-08, atlas)
# --------------------------------------------------------------------------
# `{generation}_{course-first-word}_{mode}_{section-abbrev}{n}`
#
#     g6_vakthros_default_opt1     g6_vakthros_reverse_opt1
#     g6_wild_default_opt1         g6_wild_reverse_opt1
#
# Four single tokens, so the name parses back into the four facts it claims.
# The rules that make it work:
#
# * **The course key is DERIVED, never a hand-maintained abbreviation map** -
#   a second place to spell a course name is a second place for it to be
#   spelled differently.
# * **The mode is always spelled out and never implicit.** An omitted default
#   is the convention-that-nothing-enforces shape that has already cost this
#   project real errors.
# * **`{n}` is a repeat counter** for the same course+mode+section (a second
#   attempt after a bad flight). It is NOT a direction marker: `reverse` is
#   in the name, not in the number.


@dataclass(frozen=True)
class RunName:
    """A parsed run name. `section` is the full section, not the abbreviation."""
    generation: str
    course_key: str
    mode: str
    section: str
    n: int

    def __str__(self) -> str:
        """Rebuild the name from the parsed fields.

        Formats directly rather than calling `run_hint`, which would re-run
        `course_key` over a token that IS already a key - and lowercase a
        camelCase disambiguator away, so `parse_run_hint` would not round-trip.
        """
        return (f"{self.generation}_{self.course_key}_{self.mode}_"
                f"{SECTION_ABBREV[self.section]}{self.n}")


def _words(course: str) -> list[str]:
    """A course name's words, split on either separator.

    `-` as well as `_` because `ravine-river-rum` was typed with hyphens during
    the 2026-09-09 recording round, and splitting on `_` alone made the whole
    string one word -- so the key became `ravine-river-rum` instead of
    `ravine`. Splitting here rather than folding in `normalize_name` keeps
    sections like `clean-optimal` intact, which that fold broke.
    """
    return [w for w in re.split(r"[_-]", normalize_name(course)) if w]


def course_key(course: str, among: Iterable[str] | None = None) -> str:
    """The token that stands for `course` in a run name: its first word,
    lowercased, plus a disambiguating word in camelCase when another course in
    `among` claims the same first word.

    `azure_span_sprint` -> `azure`, alone. Against `azure_span_stalom` the two
    become `azureSprint` and `azureStalom`: the first word they do NOT share,
    appended camelCase. camelCase and not a second underscore because `_` is
    the run name's field separator - `g6_azure_stalom_reverse_opt2` has six
    tokens and nothing can tell which two are the course.

    `among=None` keeps the bare first word. That is the honest answer when the
    caller has no course set to compare against, not a claim of uniqueness.

    This collision was documented here as a known risk before it happened, and
    then happened, on 2026-09-09, mid-recording: the operator typed
    `azureStalom` by hand while the key still returned `azurestalom`, and the
    resulting episode name did not parse back. Deriving the disambiguation is
    what closes that gap - a warning did not.
    """
    words = _words(course)
    if not words:
        raise ValueError(f"course {course!r} has no name to key on")
    first = words[0].lower()
    if among is None:
        return first

    rivals = [_words(c) for c in among
              if str(c).strip()
              and _words(c)[:1] and _words(c)[0].lower() == first
              and normalize_name(str(c)) != normalize_name(course)]
    if not rivals:
        return first

    # The first position at which this course differs from EVERY rival. Their
    # shared second word ("span") disambiguates nothing, so skip past it.
    for i in range(1, len(words)):
        mine = words[i].lower()
        if all(i >= len(r) or r[i].lower() != mine for r in rivals):
            return first + words[i][:1].upper() + words[i][1:].lower()

    # A course that is a strict prefix of another ("azure_span" vs
    # "azure_span_stalom") has no distinguishing word of its own. The bare
    # first word is still the truthful key; the UI's collision warning is what
    # surfaces it.
    return first


def course_key_collisions(courses) -> dict[str, list[str]]:
    """`{key: [course, ...]}` for every first word claimed by more than one
    course - the check that keeps a derived key honest instead of assumed."""
    by_key: dict[str, list[str]] = {}
    for c in courses:
        if not str(c).strip():
            continue
        by_key.setdefault(course_key(c), []).append(str(c))
    return {k: sorted(set(v)) for k, v in by_key.items() if len(set(v)) > 1}


def run_hint(course: str, mode: str, section: str, n: int = 1,
             generation: str = RUN_GENERATION,
             among: Iterable[str] | None = None) -> str:
    """Build the episode name for one planned flight.

    Refuses a mode outside `MODES` and a section with no declared abbreviation
    (`SECTION_ABBREV`) - a name nothing can parse back is worse than no
    suggestion at all.

    `among` is the other course names in play; pass it and a first-word
    collision resolves into a camelCase key instead of two courses sharing a
    prefix. See `course_key`.
    """
    key = course_key(course, among)
    mode = str(mode).strip().lower()
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; known: {list(MODES)}")
    if section not in SECTION_ABBREV:
        raise ValueError(
            f"section {section!r} has no run-name abbreviation; the atlas round "
            f"records {list(SECTION_ABBREV)}")
    if int(n) < 1:
        raise ValueError(f"run counter must be 1 or more, got {n}")
    return f"{generation}_{key}_{mode}_{SECTION_ABBREV[section]}{int(n)}"


def parse_run_hint(name: str) -> RunName | None:
    """The inverse of `run_hint`, or `None` when `name` is not one.

    `None` rather than an exception: every older episode name (`run21`,
    `g5_wild_opt2`, `evalrr40_facing_vec256_wild_preserve`) reaches this from
    listings that must keep working, and "not an atlas name" is an ordinary
    answer there, not a failure.
    """
    m = _RUN_NAME_RE.match(str(name).strip())
    if m is None:
        return None
    if m["mode"] not in MODES or m["abbrev"] not in _ABBREV_SECTION:
        return None
    return RunName(generation=m["generation"], course_key=m["course"],
                   mode=m["mode"], section=_ABBREV_SECTION[m["abbrev"]],
                   n=int(m["n"]))


def next_run_hint(course: str, mode: str, section: str,
                  plan: list[PlanEntry] | None = None,
                  recorded: set[str] | None = None,
                  episodes_root: Path = DEFAULT_EPISODES_ROOT,
                  generation: str = RUN_GENERATION,
                  among: Iterable[str] | None = None) -> str:
    """The next free name for this course+mode+section: `{n}` one past the
    highest already claimed by the plan or by a directory on disk.

    Both sources, for the reason `next_run_out_dir` reads both: a row added
    ahead of flying it still reserves its number, and a recording that landed
    without a plan row still blocks its own name.
    """
    if plan is None:
        plan = load_plan()
    if recorded is None:
        recorded = recorded_runs(episodes_root)
    if among is None:
        among = [e.course for e in plan if e.course]
    key, mode = course_key(course, among), str(mode).strip().lower()
    taken = [0]
    for name in [e.run_hint for e in plan] + sorted(recorded):
        parsed = parse_run_hint(name)
        if (parsed is not None and parsed.generation == generation
                and parsed.course_key == key and parsed.mode == mode
                and parsed.section == section):
            taken.append(parsed.n)
    return run_hint(course, mode, section, max(taken) + 1,
                    generation=generation, among=among)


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
