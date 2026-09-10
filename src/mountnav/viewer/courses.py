"""Grouping episodes into courses by trajectory centroid (2026-08-26).

Lifted from the clustering `scripts/takeover_map.py` validated, because the
labeler needs the same grouping for a different question and shelling out to
a reporting script to get a dict back would be worse than sharing 40 lines.

**Why centroid and not bookkeeping:** live-policy manifests record
`course: null` and the plan registry does not carry these episode names, so
world position is the only reliable source. Measured 2026-08-25: same-course
centroids sit within 493 yd of each other and different-course centroids at
768 yd or more - a clean gap either side of the 600 yd default, which is why
that number and not a round one.

**Why the labeler cares.** Selection had only ever been per-episode, and
per-episode cannot see coverage: grouping all 95 episodes this way gives 20
courses, of which **two had zero labels** (`run28`; `run29`+`run_control`)
while every other course had 54+. That gap was invisible to every
episode-level count on the picker screen.

Centroids are subsampled (`STRIDE`) rather than read in full - a centroid is
an average over thousands of ticks and does not move meaningfully when nine
of every ten are skipped, while reading all of them for 95 episodes is slow
enough to be felt in a UI.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

#: Centroid distance below which two flights are the same course. Sits in
#: the measured gap (493 same-course / 768 different-course, 2026-08-25).
DEFAULT_COURSE_RADIUS = 600.0

#: Read every Nth tick when averaging a trajectory.
STRIDE = 10


@dataclass(frozen=True)
class Course:
    course_id: int
    episodes: tuple[str, ...]
    centroid: tuple[float, float]

    @property
    def name(self) -> str:
        """Named after its alphabetically first episode - stable across
        re-clustering, unlike the numeric label, which shifts when an
        episode is added."""
        return self.episodes[0] if self.episodes else f"course{self.course_id}"


def episode_centroid(ep_dir: Path, stride: int = STRIDE) -> tuple[float, float] | None:
    """Mean (x, y) of an episode's trajectory in ground-plane yards, or None
    when it carries no telemetry at all."""
    ticks = Path(ep_dir) / "ticks.jsonl"
    if not ticks.exists():
        return None
    xs, ys = [], []
    with ticks.open() as fh:
        for i, line in enumerate(fh):
            if i % stride:
                continue
            try:
                t = json.loads(line)
            except ValueError:
                continue
            telem = t.get("telem")
            if telem and telem.get("x") is not None and telem.get("y") is not None:
                xs.append(float(telem["x"]))
                ys.append(float(telem["y"]))
    if not xs:
        return None
    return float(np.mean(xs)), float(np.mean(ys))


#: `(episode -> centroid)` per episodes-root, memoised for the process.
#: Measured 2026-08-26: 98 episodes / 89.3 MB of `ticks.jsonl` reduce in
#: 0.11 s warm, so a screen can afford this on a refresh - but only once,
#: and a screen is destroyed and rebuilt on every navigation
#: (`ViewerApp._swap`), so instance state would pay it again per visit.
_CENTROIDS: dict[str, dict[str, tuple[float, float]]] = {}


def centroids(root: Path, progress: Callable[[str], None] | None = None,
              stride: int = STRIDE) -> dict[str, tuple[float, float]]:
    """Every episode under `root` that carries telemetry -> its centroid,
    computed once per root per process. `progress` is called with a
    human-readable line per episode on the first (uncached) pass, for a
    screen that wants to say what it is doing."""
    key = str(root)
    cached = _CENTROIDS.get(key)
    if cached is not None:
        return cached
    root = Path(root)
    names = sorted(d.name for d in root.iterdir()
                   if (d / "ticks.jsonl").exists()) if root.is_dir() else []
    out: dict[str, tuple[float, float]] = {}
    for i, name in enumerate(names):
        if progress is not None:
            progress(f"centroid {i + 1}/{len(names)} {name}")
        c = episode_centroid(root / name, stride)
        if c is not None:
            out[name] = c
    _CENTROIDS[key] = out
    return out


def _union_find(n: int, pairs: list[tuple[int, int]]) -> list[int]:
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return [find(i) for i in range(n)]


def cluster(points: np.ndarray, radius: float) -> list[int]:
    """Single-link clustering by euclidean radius; one label per point."""
    n = len(points)
    if n == 0:
        return []
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)
             if float(np.hypot(*(points[i] - points[j]))) <= radius]
    labels = _union_find(n, pairs)
    remap: dict[int, int] = {}
    return [remap.setdefault(lbl, len(remap)) for lbl in labels]


def group_courses(centroids: dict[str, tuple[float, float]],
                  radius: float = DEFAULT_COURSE_RADIUS) -> list[Course]:
    """Episodes grouped into courses, largest first."""
    names = sorted(centroids)
    if not names:
        return []
    pts = np.array([centroids[n] for n in names], dtype=float)
    labels = cluster(pts, radius)
    grouped: dict[int, list[str]] = {}
    for name, lbl in zip(names, labels):
        grouped.setdefault(lbl, []).append(name)
    out = []
    for lbl, eps in grouped.items():
        mid = pts[[names.index(e) for e in eps]].mean(axis=0)
        out.append(Course(course_id=lbl, episodes=tuple(sorted(eps)),
                          centroid=(float(mid[0]), float(mid[1]))))
    return sorted(out, key=lambda c: (-len(c.episodes), c.name))


def course_of(courses: list[Course]) -> dict[str, str]:
    """`episode -> course name`, for annotating a listing."""
    return {ep: c.name for c in courses for ep in c.episodes}


def label_coverage(courses: list[Course],
                   labels: list[dict]) -> list[tuple[Course, int, int]]:
    """`[(course, n_labelled_frames, n_labelled_episodes)]`, least-covered
    first.

    The listing the course-coverage round needed and no episode-level count
    could produce: two courses at zero against a median of 54+ is a fact
    about courses, and it only exists once episodes are grouped.
    """
    per_ep = labels_per_episode(labels)
    out = []
    for c in courses:
        total = sum(per_ep.get(ep, 0) for ep in c.episodes)
        eps = sum(1 for ep in c.episodes if per_ep.get(ep, 0) > 0)
        out.append((c, total, eps))
    return sorted(out, key=lambda t: (t[1], t[0].name))


def labels_per_episode(labels: list[dict]) -> dict[str, int]:
    """`episode name -> label count`. Matched by directory NAME, the way
    every other consumer does, because the label file stores `episode` as a
    relative path string."""
    per_ep: dict[str, int] = {}
    for lbl in labels:
        name = Path(lbl.get("episode", "")).name
        per_ep[name] = per_ep.get(name, 0) + 1
    return per_ep


# --- which course an episode is on, and who says so (2026-08-26) ------------
#
# Two independent sources of course identity exist, and neither covers
# everything:
#
# **`data/course_plan.json`** is curated by hand (and by the recorder UI) and
# is the only thing that knows a course's real NAME. Measured 2026-08-26
# 14:00: 53 entries against **98 episodes on disk, so 45 episodes it did not
# name** - `ev4_*` (12), `eval*` (11), `ev3_*` (10), `ev2_*` (9),
# `eval_policy_*` (3), i.e. every dagger/eval flight. Those 45 also record
# `"course": null` in their own `manifest.json`, so bookkeeping could not
# name them at all: a filter driven only by the plan would have silently
# dropped 46% of the corpus. (By 14:40 the same day the file had grown to 98
# entries, filled in from the same clustering. The gap closes and reopens
# with every recording session - which is the argument for a fallback, not
# against one.)
#
# **Trajectory centroids** (above) cover all 98, and the two sources do not
# contradict each other. Clustering all 98 gives 21 courses, and *every*
# cluster containing plan-named episodes contains only variants of one course
# - `X` together with `X_advanced`, plus the one misspelling pair below. No
# cluster mixes two unrelated curated courses.
#
# But clustering is **coarser** than the plan: it cannot separate
# `sundapple_copse_circuit` from `sundapple_copse_circuit_advanced`, which
# share their geography. That is the whole reason the plan wins where it has
# an answer and the centroid only fills gaps, rather than the other way
# round - and the reason a derived answer is marked as derived in the UI. It
# is a guess with a measured basis, not a curated fact, and the two must not
# look alike.
#
# **Nothing here writes the plan.** A derived name is this module's opinion,
# and promoting an opinion into the curated file changes what other tools do:
# a plan entry also carries `section`, which decides whether an episode is
# drawn at all by `sampling.plan_batch`'s section mix, and a `run_hint` the
# recorder UI reads to decide what still needs flying. Registering an episode
# is a decision with consequences beyond a listing, so it stays a deliberate
# act performed elsewhere - it was performed elsewhere, for all 45, at 14:38
# on 2026-08-26 - and never a side effect of opening the labeller.

#: `CourseId.source` values. `PLAN` is curated; `CENTROID` is inferred from
#: trajectory; `EVAL_NAME` is read off an eval flight's atlas name.
PLAN = "plan"
CENTROID = "centroid"
EVAL_NAME = "eval-name"
NO_SOURCE = "none"

#: Course name for an episode neither source can place (no plan entry and no
#: telemetry). Explicit rather than absent, same as the picker's "?" section:
#: an episode that cannot be filtered *to* is an episode that is invisible.
UNKNOWN_COURSE = "?"


@dataclass(frozen=True)
class CourseId:
    name: str
    source: str

    @property
    def display(self) -> str:
        """`~` marks a guess. One character, in the same column as the
        curated names, because the distinction has to survive being skimmed."""
        return self.name if self.source == PLAN else f"~{self.name}"


def resolve_from_plan(episodes: Iterable[str],
                      plan: dict[str, str]) -> dict[str, CourseId]:
    """`episode name -> CourseId` from the course plan ALONE - what the label
    view uses (owner, 2026-09-10).

    Trajectory clustering is not consulted: it filed `wild_preserve_stalom`
    under `wild_preserve_circuit`, since the two sit 138 yd apart and cluster
    together. The one exception is an **eval flight** with no plan row. Live
    control records those without registering them, and their atlas name
    carries the course key exactly (`g6_wildStalom_default_eval3` ->
    `wildStalom`), so the course is read off the name and matched against
    the plan's courses. Anything else not in the plan is `?`.
    """
    from mountnav.recorder.plan import course_key, parse_run_hint
    known = sorted(set(plan.values()))
    by_key = {course_key(c, known): c for c in known}
    out: dict[str, CourseId] = {}
    for name in episodes:
        if plan.get(name):
            out[name] = CourseId(plan[name], PLAN)
            continue
        parsed = parse_run_hint(name)
        if parsed is not None and parsed.section == "eval" and parsed.course_key in by_key:
            out[name] = CourseId(by_key[parsed.course_key], EVAL_NAME)
        else:
            out[name] = CourseId(UNKNOWN_COURSE, NO_SOURCE)
    return out


def plan_courses(plan_path: Path) -> dict[str, str]:
    """`run_hint -> course` from `data/course_plan.json`, or `{}` if it is
    missing or unreadable - a broken plan must not stop you browsing, the
    same tolerance `episodes.discover_episodes` already has.

    Reads the raw JSON rather than `recorder.plan.load_plan`, and reads only
    the two keys it needs. `load_plan` builds a full `PlanEntry`, so ANY
    required field missing from ANY row takes the whole file down - which is
    the live state of the real file as of 2026-08-26 14:38, where 45
    machine-written entries carry no `mount` and `load_plan` raises
    `TypeError` on all 98. A course filter must not be collateral damage of
    an unrelated missing field, and the section reader
    (`sampling.episode_sections`) already reads the file this way.

    Entries missing a row-level key are skipped individually, which is the
    same degradation one level finer.
    """
    try:
        rows = json.loads(Path(plan_path).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(rows, list):
        return {}
    out: dict[str, str] = {}
    for row in rows:
        if isinstance(row, dict) and row.get("run_hint") and row.get("course"):
            out[str(row["run_hint"])] = str(row["course"])
    return out


def derived_name(course: Course, plan: dict[str, str]) -> str:
    """What to call a cluster that the plan only partly names: the most
    common plan name among its own episodes, ties broken alphabetically so
    the answer is stable across runs.

    Falls back to `Course.name` (its alphabetically-first episode) when the
    plan names none of them - a placeholder, but a stable and locatable one.
    """
    named = Counter(plan[e] for e in course.episodes if e in plan)
    if not named:
        return course.name
    top = max(named.values())
    return sorted(n for n, c in named.items() if c == top)[0]


def resolve_courses(episodes: Iterable[str], plan: dict[str, str],
                    courses: list[Course]) -> dict[str, CourseId]:
    """`episode name -> CourseId` for every episode in `episodes`.

    Plan first, centroid cluster second, `?` last. One function, so the
    episode list, the random-batch sampler and the label review cannot end
    up disagreeing about what course an episode is on."""
    by_cluster = {ep: c for c in courses for ep in c.episodes}
    names = {c: derived_name(c, plan) for c in courses}
    out: dict[str, CourseId] = {}
    for name in episodes:
        if plan.get(name):
            out[name] = CourseId(plan[name], PLAN)
            continue
        cluster_ = by_cluster.get(name)
        out[name] = (CourseId(names[cluster_], CENTROID) if cluster_ is not None
                     else CourseId(UNKNOWN_COURSE, NO_SOURCE))
    return out


def _edit_distance(a: str, b: str) -> int:
    """Plain Levenshtein. Course names are short and there are ~27 of them,
    so the quadratic version is free and a dependency would not be."""
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


#: Two course names this close apart are almost certainly one course typed
#: twice. Measured over the 27 distinct plan names, 2026-08-26: exactly one
#: pair is within edit distance 3 - `vakthros_ascent` (3 episodes) vs
#: `valkthros_ascent` (1, `run8`), distance 1 - and the next-closest pair is
#: further than that. So 2 catches the real case with room to spare and
#: never fires on the `X` / `X_advanced` pairs (distance 9 or more), which
#: ARE separate courses and must stay separate.
NEAR_DUPLICATE_DISTANCE = 2


def near_duplicate_names(names: Iterable[str],
                         max_distance: int = NEAR_DUPLICATE_DISTANCE
                         ) -> list[tuple[str, str]]:
    """Pairs of course names close enough to be a typo of one another.

    **Reported, never merged.** Collapsing two near-identical names is
    exactly the failure a course filter must not commit silently: it would
    make one course's labels appear on another's row, which is the coverage
    question the filter exists to answer. Whether they are the same course is
    the user's call, made in `data/course_plan.json`."""
    ordered = sorted(set(names))
    return [(a, b) for i, a in enumerate(ordered) for b in ordered[i + 1:]
            if _edit_distance(a, b) <= max_distance]


@dataclass(frozen=True)
class CourseRow:
    """One line of the course filter: what it is called, how many episodes
    it holds, how many of those names were guessed, and how well it is
    labelled."""
    name: str
    episodes: tuple[str, ...]
    n_plan: int
    n_derived: int
    n_labels: int
    n_labelled_episodes: int

    @property
    def source(self) -> str:
        if not self.n_derived:
            return PLAN
        if not self.n_plan:
            return CENTROID
        return f"plan+{self.n_derived}~"


def course_rows(resolved: dict[str, CourseId], labels: list[dict]) -> list[CourseRow]:
    """One row per course NAME, least-labelled first.

    Least-labelled first for the same reason `label_coverage` is: the two
    zero-label courses against a median of 54+ are the fact this listing
    exists to surface, and a listing sorted any other way buries them."""
    per_ep = labels_per_episode(labels)
    grouped: dict[str, list[str]] = {}
    sources: dict[str, list[str]] = {}
    for episode, cid in resolved.items():
        grouped.setdefault(cid.name, []).append(episode)
        sources.setdefault(cid.name, []).append(cid.source)
    rows = []
    for name, eps in grouped.items():
        rows.append(CourseRow(
            name=name, episodes=tuple(sorted(eps)),
            n_plan=sum(1 for s in sources[name] if s == PLAN),
            n_derived=sum(1 for s in sources[name] if s == CENTROID),
            n_labels=sum(per_ep.get(e, 0) for e in eps),
            n_labelled_episodes=sum(1 for e in eps if per_ep.get(e, 0) > 0)))
    return sorted(rows, key=lambda r: (r.n_labels, r.name))
