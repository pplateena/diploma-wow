"""Gen5 policy training support: the composition guard, section mixes,
and seq-joined feature assembly.

Why this module exists (2026-08-27 audit). The g3/g4 policy generation was
trained on a mix that was **40.5% data the project's own rules exclude**:

    clean     14566  28.1%  allowed     dirty     14503  28.0%  NOT allowed
    eval      14233  27.4%  allowed     optimal    4108   7.9%  NOT allowed
    dagger     1597   3.1%  allowed     manual     1250   2.4%  NOT allowed
    takeover    493   1.0%  allowed     control    1130   2.2%  NOT allowed

The mechanism was not a wrong filter, it was an *unfiltered door*.
`--sections clean` governed `discover_episodes` and nothing else; two other
entry points appended episodes with no section check at all:

    for name in args.add_episodes or []:
        if p not in episodes:
            episodes.append(p)          # no section filter

and the identical shape for `--holdout`. Of 98 plan rows only 11 were
reachable through `--sections clean`; 83 arrived via `--add-episodes` and 4
via `--holdout`. That is how `run5` — 30.4 ability presses per race, the
worst flying in the dataset, tagged section `optimal` — became part of the
**holdout** every offline number was scored against. The filter printed
reassuringly the whole time, because it was telling the truth about the one
half it governed.

**The fix here is structural, not another filter.** There is exactly one
function that produces episodes, `select_episodes`, and it validates the
FINAL UNION of every door against the allowed set as its last step. A door
added tomorrow is checked by construction, because the check does not live
in any door — it lives after all of them. `collect_samples` accepts
`EpisodeRef`, which only `select_episodes` hands out, so an unvalidated
`Path` cannot reach chunk extraction by mistake.

Three things are deliberately kept from the previous generation because
they are correct, and losing any of them is silent (no exception, no wrong
shape, just a wrong model):

- **the `require_source="human"` units guard** (`collect_samples`). Chunk
  targets are `dyaw * DEG_PER_COUNT`, i.e. they assume raw evdev counts,
  which only a human recording stores; a live-agent recording stores
  commanded deg/s in the same field. Takeover/dagger/eval episodes contain
  BOTH sources in one file and the human ticks are exactly the ones worth
  training on, so this cannot be delegated to the section filter. It is not
  exposed as a CLI flag anywhere in gen5 — there is no legitimate reason to
  turn it off.
- **gate columns resolved by name** — imported from `training_v2`, not
  recopied, so the two generations cannot drift. See `gate_columns` there.
- **the chunk time-continuity guard** (`extract_chunks(max_gap_s=...)`).
  Chunk extraction is positional and assumes consecutive ticks; a compacted
  episode leaves surviving frames adjacent by index and seconds apart by
  clock. Many gen5 episodes are compacted.

And one thing is deliberately NOT kept: any form of cross-stage or
cross-variant fallback for detections. A missing detection set is an error.
"""
from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from mountnav.policy.chunks import ChunkSample, extract_chunks
from mountnav.policy.features_v2 import (
    CLASS_ALIAS, FeatureSpec, _block, _present, apply_normalization,
    build_matrix, normalize_stats, stack_history,
)
from mountnav.policy.frame_cache import load_frame_cache
from mountnav.recorder.plan import SECTIONS_KNOWN as PLAN_SECTIONS
from mountnav.recorder.plan import course_key, parse_run_hint, plannable
from mountnav.recorder.writer import SparseFrames, read_episode

#: gen5 keeps its own roots (`scripts/gen5/gen5_common.py`), one directory
#: per parameter set: `data/detections_gen5/<variant>/<episode>/`.
DETECTIONS_ROOT = Path("data/detections_gen5")
#: The gen5 plan — the same file the recorder writes, so there is exactly one
#: place a section is recorded and nothing can drift between two copies.
#: `data/course_plan.json` is the historical archive and is read by nothing in
#: the gen5 path.
DEFAULT_PLAN_PATH = Path("data/course_plan_gen5.json")
DEFAULT_EPISODES_ROOT = Path("data/episodes")

#: A recording the plan does not know is not "probably fine" — it is
#: unidentified, and unidentified data is what the audit was about.
UNKNOWN_SECTION = "unknown"

#: The sections policy training may use, and why each is in the list.
#:
#: The owner's rule is "clean and takeover data only", where *takeover data*
#: is the family of recordings whose human ticks are corrections made while
#: a policy was flying — `dagger`, `takeover`, and `eval` flights (an eval
#: episode contributes ONLY its human takeover ticks, because of the
#: `require_source="human"` guard; its policy-driven ticks are invisible to
#: training). `clean`, `clean-optimal` and `clean-bad` are the demonstration
#: family: `clean` is the gen5 demonstration pool as recorded, and the two
#: hyphenated ones are the 2026-08-27 split into "one near-optimal run and
#: one that deliberately makes mistakes and recovers" (see
#: `mountnav.recorder.plan.SECTIONS_KNOWN`).
#:
#: Everything else is excluded on purpose: `dirty` was recorded deliberately
#: weird for detector-label diversity and a BC policy reproduces that
#: weirdness faithfully; `optimal` is the mislabelled legacy pool that put
#: run5 in a holdout; `manual`/`control`/`unknown` are not demonstration
#: data at all.
DEFAULT_ALLOWED_SECTIONS: tuple[str, ...] = (
    "clean", "clean-optimal", "clean-bad", "dagger", "takeover", "eval",
)

#: Ticks whose telemetry failed to decode carry this instead of a real
#: capture counter (`recorder/writer.py`). Several such ticks per episode is
#: normal; they must never be joined to a detection row. See `align_detections`.
SENTINEL_SEQ = -1


class ContaminatedSelection(Exception):
    """An episode outside the allowed sections reached training or holdout."""


class MixUnachievable(Exception):
    """The requested chunk mix cannot be produced from the available data."""


# ---------------------------------------------------------------------------
# the plan
# ---------------------------------------------------------------------------
def load_plan_rows(plan_path: Path = DEFAULT_PLAN_PATH) -> dict[str, dict]:
    """`run_hint -> plan row`.

    A missing plan raises. The v1/v2 loader returned `{}` for a missing
    file, which turns every episode into section "unknown" — under this
    module's rules that refuses everything, but under any looser rule it is
    a silent, total loss of provenance. An absent plan is a broken setup,
    not a default.
    """
    plan_path = Path(plan_path)
    if not plan_path.exists():
        raise FileNotFoundError(
            f"no course plan at {plan_path} — the plan is the only thing that "
            f"says which section an episode belongs to, so training cannot "
            f"verify its own composition without it")
    rows = json.loads(plan_path.read_text())
    return {r["run_hint"]: r for r in rows if "run_hint" in r}


# ---------------------------------------------------------------------------
# episode selection — the one door
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EpisodeRef:
    """One selected episode, carrying how it got in.

    Only `select_episodes` produces these, and everything downstream
    (`collect_samples`, feature assembly, the composition report) takes
    `EpisodeRef` rather than `Path` — so a raw, unvalidated path cannot
    reach chunk extraction through a helper somebody adds later.
    """
    name: str
    path: Path
    section: str
    role: str                      # "train" | "holdout"
    doors: tuple[str, ...]         # "discover" | "add-episodes" | "holdout"
    course: str = ""
    #: Which mechanism put these chunks on this side of the split.
    #: "episode" — the whole episode is train or holdout (`--holdout`).
    #: "segment" — a contiguous tick span carved out of an otherwise
    #: training episode (`--holdout-fraction`). The two coexist, and the
    #: composition print shows which is which.
    split: str = "episode"

    @property
    def door_label(self) -> str:
        return "+".join(self.doors)


@dataclass(frozen=True)
class Selection:
    train: tuple[EpisodeRef, ...]
    holdout: tuple[EpisodeRef, ...]
    allowed_sections: tuple[str, ...]
    requested_sections: tuple[str, ...]
    skipped: tuple[tuple[str, str], ...] = ()   # (name, section) not selected
    course_overlap: tuple[str, ...] = ()        # courses in BOTH train + holdout
    modes: tuple[str, ...] = ()                 # training-set mode filter; () = all

    @property
    def all(self) -> tuple[EpisodeRef, ...]:
        return self.train + self.holdout


def _episode_dirs(episodes_root: Path) -> list[Path]:
    return sorted(p for p in Path(episodes_root).iterdir()
                  if p.is_dir() and (p / "manifest.json").exists())


def _require_episode(episodes_root: Path, name: str, door: str) -> Path:
    p = Path(episodes_root) / name
    if not (p / "manifest.json").exists():
        raise SystemExit(f"--{door}: no episode at {p}")
    return p


def select_episodes(
    episodes_root: Path = DEFAULT_EPISODES_ROOT,
    plan_path: Path = DEFAULT_PLAN_PATH,
    sections: tuple[str, ...] | list[str] = ("clean",),
    add_episodes: tuple[str, ...] | list[str] | None = None,
    holdout: tuple[str, ...] | list[str] = (),
    allowed_sections: tuple[str, ...] | list[str] = DEFAULT_ALLOWED_SECTIONS,
    modes: tuple[str, ...] | list[str] | None = None,
) -> Selection:
    """Every episode that will be trained or scored on, section-checked.

    Three doors feed this, and none of them decides anything:

    1. **discover** — every episode directory whose plan section is in
       `sections`.
    2. **--add-episodes** — named episodes, regardless of `sections`. This
       is the door that let 83 unfiltered episodes in.
    3. **--holdout** — named episodes, which join the holdout even if no
       other door found them. This is the door that put `run5` in the
       holdout.

    The section check is the LAST step and runs over the union of all three,
    so no door can bypass it and a fourth door cannot be added that does.
    Raises `ContaminatedSelection`, naming every offender with its section,
    role and door, if anything falls outside `allowed_sections`.

    `allowed_sections` is the only override: to train on a section outside
    `DEFAULT_ALLOWED_SECTIONS` you must name that section explicitly, which
    is then recorded in the checkpoint meta by the caller.
    """
    episodes_root = Path(episodes_root)
    plan = load_plan_rows(plan_path)
    sections = tuple(sections)
    allowed = tuple(allowed_sections)
    holdout_names = list(dict.fromkeys(holdout))
    add_names = list(dict.fromkeys(add_episodes or ()))

    # A typo in --sections would otherwise select nothing and train happily
    # on whatever the other two doors supplied, which is the audit's failure
    # mode with a different first cause.
    #
    # A section that is declared but not yet recorded is fine (`clean-optimal`
    # / `clean-bad` are being flown now and have no rows yet), so the known
    # set is the plan's sections plus the declared vocabulary.
    plan_sections = {r.get("section", UNKNOWN_SECTION) for r in plan.values()}
    known_sections = plan_sections | set(PLAN_SECTIONS)
    unknown_request = sorted(set(sections) - known_sections)
    if unknown_request:
        raise ValueError(
            f"--sections names {unknown_request}, which is neither a declared "
            f"section nor used by any row of {plan_path}.\n"
            f"  declared: {sorted(PLAN_SECTIONS)}\n"
            f"  in this plan: {sorted(plan_sections)}")

    # Eval flights are deliberately absent from the plan (`plan.PLAN_EXCLUDED`):
    # they measure a policy rather than being recordings the plan tracks. Their
    # HUMAN takeover ticks are still demonstration data - `require_source`
    # keeps only those - so an explicitly named eval flight gets its section and
    # course from its own name. Nothing else does: an episode the plan does not
    # know stays `unknown` and is refused, which is the guard the 40.5%
    # contamination audit put here.
    plan_courses = {r.get("course", "") for r in plan.values() if r.get("course")}
    by_key = {course_key(c, among=plan_courses): c for c in plan_courses}

    def _from_name(name: str) -> dict:
        parsed = parse_run_hint(name)
        if parsed is None or plannable(name):
            return {}
        return {"section": parsed.section,
                "course": by_key.get(parsed.course_key, parsed.course_key),
                "mode": parsed.mode}

    def section_of(name: str) -> str:
        row = plan.get(name) or _from_name(name)
        return row.get("section", UNKNOWN_SECTION)

    def course_of(name: str) -> str:
        row = plan.get(name) or _from_name(name)
        return row.get("course", "")

    doors: dict[str, list[str]] = {}
    paths: dict[str, Path] = {}
    skipped: list[tuple[str, str]] = []

    # door 1 — discovery
    for p in _episode_dirs(episodes_root):
        sec = section_of(p.name)
        if sec in sections:
            doors.setdefault(p.name, []).append("discover")
            paths[p.name] = p
        else:
            skipped.append((p.name, sec))

    # door 2 — --add-episodes
    for name in add_names:
        paths[name] = _require_episode(episodes_root, name, "add-episodes")
        doors.setdefault(name, []).append("add-episodes")

    # door 3 — --holdout
    for name in holdout_names:
        paths[name] = _require_episode(episodes_root, name, "holdout")
        doors.setdefault(name, []).append("holdout")

    holdout_set = set(holdout_names)
    refs = [
        EpisodeRef(name=name, path=paths[name], section=section_of(name),
                   role="holdout" if name in holdout_set else "train",
                   doors=tuple(dict.fromkeys(doors[name])),
                   course=course_of(name))
        for name in sorted(doors)
    ]

    # ---- the guard: one check, over the union of every door
    offenders = [r for r in refs if r.section not in allowed]
    if offenders:
        lines = [
            f"{len(offenders)} episode(s) outside the allowed sections "
            f"reached training or holdout:",
            f"  {'episode':<34} {'section':<14} {'role':<8} door",
        ]
        lines += [f"  {r.name:<34} {r.section:<14} {r.role:<8} {r.door_label}"
                  for r in offenders]
        by_section = Counter(r.section for r in offenders)
        lines.append(f"  by section: "
                     f"{', '.join(f'{s}={n}' for s, n in sorted(by_section.items()))}")
        lines.append(f"  allowed: {list(allowed)}")
        lines.append("  to train on one of these anyway, name it explicitly in "
                     "--allowed-sections (it is recorded in the checkpoint).")
        raise ContaminatedSelection("\n".join(lines))

    train = tuple(r for r in refs if r.role == "train")
    hold = tuple(r for r in refs if r.role == "holdout")
    # Race-mode filter on the TRAINING set only (2026-09-10), for mode-exclusive
    # models: the holdout is left whole so every model is scored on the same
    # episodes. Applied after the section guard, which has already seen all.
    if modes:
        want = {str(m).strip().lower() for m in modes}
        train = tuple(r for r in train
                      if str(plan.get(r.name, {}).get("mode", "")).lower() in want)
    train_courses = {r.course for r in train if r.course}
    overlap = tuple(sorted(train_courses & {r.course for r in hold if r.course}))
    return Selection(train=train, holdout=hold, allowed_sections=allowed,
                     requested_sections=sections, skipped=tuple(skipped),
                     course_overlap=overlap,
                     modes=tuple(sorted(modes)) if modes else ())


# ---------------------------------------------------------------------------
# chunks
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EpisodeChunks:
    ref: EpisodeRef
    samples: tuple[ChunkSample, ...]
    n_ticks: int
    loaded: bool = True
    error: str = ""
    #: The episode's ticks, kept so the feature pass does not re-parse
    #: `ticks.jsonl` for every episode a second time. Frames are never held
    #: (they stay a memmap), so this is a few hundred thousand small objects
    #: across the whole gen5 set, not gigabytes.
    ticks: tuple = field(default=(), repr=False, compare=False)
    #: Which ticks have a stored frame - and therefore a detection row - as a
    #: bool array, for a PRUNED episode; `None` for a dense one, where every
    #: tick does. See `restrict_to_exact_state` and `fit_normalization`.
    observed: object = field(default=None, repr=False, compare=False)


def collect_samples(refs: list[EpisodeRef] | tuple[EpisodeRef, ...],
                    horizon: int, stride: int, require_in_race: bool,
                    target_shift: int = 1, max_gap_s: float = 0.5,
                    require_source: str = "human") -> list[EpisodeChunks]:
    """Chunks per episode, **human-authored actions only**.

    `require_source` is a units guard, not bookkeeping — see the module
    docstring. It has a parameter so tests can build fixtures with another
    source name, and no CLI flag anywhere in gen5.

    `max_gap_s` is passed through to `extract_chunks`, which rejects any
    chunk whose internal tick spacing exceeds it. Compacted episodes (most
    of the gen5 dagger/eval set) have index-adjacent frames that are seconds
    apart on the clock, and a chunk spanning such a cut would be supervised
    as if one 8-tick motor program had crossed half the course.
    """
    out: list[EpisodeChunks] = []
    for ref in refs:
        try:
            _, frames, ticks = read_episode(ref.path)
        except (KeyError, TypeError, ValueError, FileNotFoundError) as exc:
            out.append(EpisodeChunks(ref=ref, samples=(), n_ticks=0,
                                     loaded=False,
                                     error=f"{type(exc).__name__}: {exc}"))
            continue
        samples = extract_chunks(ref.path, ticks, horizon, stride=stride,
                                 require_in_race=require_in_race,
                                 target_shift=target_shift,
                                 require_source=require_source,
                                 max_gap_s=max_gap_s,
                                 frames=frames)
        observed = None
        if isinstance(frames, SparseFrames):
            observed = frames.tick_rows >= 0
        out.append(EpisodeChunks(ref=ref, samples=tuple(samples),
                                 n_ticks=len(ticks), ticks=tuple(ticks),
                                 observed=observed))
    return out


# ---------------------------------------------------------------------------
# composition reporting
# ---------------------------------------------------------------------------
def composition(chunks: list[EpisodeChunks]) -> dict[str, tuple[int, int]]:
    """section -> (n_episodes, n_chunks), episodes counted even at 0 chunks."""
    out: dict[str, list[int]] = {}
    for ec in chunks:
        row = out.setdefault(ec.ref.section, [0, 0])
        row[0] += 1
        row[1] += len(ec.samples)
    return {k: (v[0], v[1]) for k, v in sorted(out.items())}


def format_composition(title: str, chunks: list[EpisodeChunks],
                       per_episode: bool = True) -> str:
    """The table the audit needed and did not have.

    Prints what is in the mix, by section and by episode, with the door each
    episode came through — so `--add-episodes` smuggling in 83 rows is
    visible at a glance instead of being invisible behind a reassuring
    `--sections clean` line.
    """
    total = sum(len(ec.samples) for ec in chunks)
    lines = [f"{title} — {len(chunks)} episodes, {total} chunks",
             f"  {'section':<16} {'episodes':>8} {'chunks':>9} {'share':>8}"]
    for section, (n_eps, n_chunks) in composition(chunks).items():
        share = n_chunks / total if total else 0.0
        lines.append(f"  {section:<16} {n_eps:>8} {n_chunks:>9} {share:>7.1%}")
    lines.append(f"  {'TOTAL':<16} {len(chunks):>8} {total:>9} "
                 f"{1.0 if total else 0.0:>7.1%}")
    if per_episode:
        lines.append(f"  {'episode':<34} {'section':<14} {'chunks':>8} "
                     f"{'ticks':>7}  {'split':<8} door")
        for ec in sorted(chunks, key=lambda e: (e.ref.section, e.ref.name)):
            note = "" if ec.loaded else f"  DID NOT LOAD ({ec.error})"
            lines.append(f"  {ec.ref.name:<34} {ec.ref.section:<14} "
                         f"{len(ec.samples):>8} {ec.n_ticks:>7}  "
                         f"{ec.ref.split:<8} {ec.ref.door_label}{note}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# section mixes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MixRow:
    section: str
    requested: float
    available: int
    delivered: int


@dataclass(frozen=True)
class MixOutcome:
    rows: tuple[MixRow, ...]
    mode: str
    raw: str
    achieved: bool
    total_available: int
    total_delivered: int
    dropped_sections: tuple[tuple[str, int], ...] = ()   # not named in the mix
    notes: tuple[str, ...] = ()

    def format(self) -> str:
        lines = [f"mix {self.raw!r} (mode {self.mode}) — "
                 f"{'ACHIEVED' if self.achieved else 'NOT ACHIEVED'}",
                 f"  {'section':<16} {'requested':>10} {'available':>10} "
                 f"{'delivered':>10} {'actual':>8}"]
        for r in self.rows:
            actual = r.delivered / self.total_delivered if self.total_delivered else 0.0
            lines.append(f"  {r.section:<16} {r.requested:>9.1%} "
                         f"{r.available:>10} {r.delivered:>10} {actual:>7.1%}")
        lines.append(f"  {'TOTAL':<16} {'':>10} {self.total_available:>10} "
                     f"{self.total_delivered:>10} "
                     f"{1.0 if self.total_delivered else 0.0:>7.1%}")
        for section, n in self.dropped_sections:
            lines.append(f"  dropped (not named in the mix): {section} "
                         f"— {n} chunks unused")
        lines += [f"  {n}" for n in self.notes]
        return "\n".join(lines)


def parse_mix(text: str) -> tuple[tuple[str, float], ...]:
    """`"clean-optimal:0.7,clean-bad:0.3"` -> `(("clean-optimal", 0.7), ...)`.

    Weights are shares of the **training chunk count**, not of episodes:
    gen5 episodes run 500-1800 chunks each, so an episode-level ratio would
    not mean what it says. Weights need not sum to 1 — the three-way form
    `a:0.3,b:0.3,c:0.3` is normalised to thirds, and the normalisation is
    reported rather than applied quietly.
    """
    pairs: list[tuple[str, float]] = []
    seen: set[str] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, frac_s = part.rpartition(":")
        if not sep or not name:
            raise ValueError(f"mix term {part!r} is not SECTION:FRACTION")
        try:
            frac = float(frac_s)
        except ValueError:
            raise ValueError(f"mix term {part!r} has a non-numeric fraction") from None
        if frac <= 0:
            raise ValueError(f"mix term {part!r} must have a positive fraction")
        if name in seen:
            raise ValueError(f"mix names {name!r} twice")
        seen.add(name)
        pairs.append((name, frac))
    if not pairs:
        raise ValueError(f"mix {text!r} names no sections")
    return tuple(pairs)


#: A chunk counts as a TURN on an axis when its net commanded rotation over
#: the horizon exceeds this, in degrees. Below it the chunk is flying more or
#: less straight and its sign is noise, not a decision - balancing over those
#: would drown the actual turns.
TURN_DEADBAND_DEG = 1.0


@dataclass(frozen=True)
class BalanceOutcome:
    axis_rows: tuple[tuple[str, int, int, int, int], ...]   # axis, neg, pos, straight, after
    before: int
    after: int
    deadband: float

    def format(self) -> str:
        lines = [f"turn balance (oversample, deadband {self.deadband:g} deg): "
                 f"{self.before} -> {self.after} chunks",
                 f"  {'axis':<6} {'left/down':>10} {'right/up':>10} "
                 f"{'straight':>9} {'after':>8}"]
        for axis, neg, pos, straight, after in self.axis_rows:
            lines.append(f"  {axis:<6} {neg:>10} {pos:>10} {straight:>9} {after:>8}")
        return "\n".join(lines)


def balance_turns(samples: list[ChunkSample], axes=("yaw", "pitch"),
                  deadband: float = TURN_DEADBAND_DEG, seed: int = 0
                  ) -> tuple[list[ChunkSample], BalanceOutcome]:
    """Oversample so each axis turns left as often as it turns right.

    Every g6 model has a default direction it turns when the ring is lost, and
    the direction flips between runs: `g6_clean_dag_w30` went right on 68% of
    stable dropout events, `g6_clean_dag` and `_w50` left (41%, 26%), while all
    of them turn toward the true ring on only 56-69% of losses. A course is
    not symmetric and neither is the set of recordings, so the training mix has
    a handedness the policy is free to absorb - this removes it as an
    explanation before anything else is blamed.

    **Oversampling, not subsampling**: with 6,315 unique DAgger chunks, throwing
    the majority side away would cost more than the imbalance does. Nothing is
    discarded; the minority side is repeated.

    Only chunks whose NET rotation over the horizon exceeds `deadband` are
    counted or repeated - straight flight has no side to balance. The axes are
    balanced one after the other, so the second pass can slightly disturb the
    first; the achieved counts are measured after both and printed, never
    assumed.
    """
    rng = np.random.default_rng(seed)
    out = list(samples)
    rows = []
    for axis in axes:
        col = 0 if axis == "yaw" else 1
        net = np.array([float(s.target[:, col].sum()) for s in out])
        neg = [s for s, v in zip(out, net) if v <= -deadband]
        pos = [s for s, v in zip(out, net) if v >= deadband]
        straight = len(out) - len(neg) - len(pos)
        if neg and pos:
            short, long_n = (neg, len(pos)) if len(neg) < len(pos) else (pos, len(neg))
            need = long_n - len(short)
            if need:
                out = out + [short[i] for i in rng.integers(0, len(short), need)]
        rows.append((axis, len(neg), len(pos), straight, len(out)))
    return out, BalanceOutcome(tuple(rows), len(samples), len(out), deadband)


def apply_mix(chunks: list[EpisodeChunks], mix: tuple[tuple[str, float], ...],
              raw: str, mode: str = "subsample", seed: int = 0,
              allow_partial: bool = False,
              ) -> tuple[list[ChunkSample], MixOutcome]:
    """Resample the training chunks to the requested per-section shares.

    `subsample` (default) holds the mix by discarding from over-represented
    sections; nothing is repeated, so every chunk the model sees is a
    distinct human tick. `oversample` holds it by repeating chunks from
    under-represented sections instead, keeping all available data at the
    cost of duplicate samples.

    A section named in the mix with **zero available chunks** makes the mix
    unachievable. That refuses by default rather than delivering a different
    mix under the requested one's name — `allow_partial=True` renormalises
    over what exists and says so loudly.

    Applies to TRAINING chunks only. Mixing a holdout would change what is
    being measured between two arms that are supposed to be comparable.
    """
    if mode not in ("subsample", "oversample"):
        raise ValueError(f"unknown mix mode {mode!r}")
    pools: dict[str, list[ChunkSample]] = {}
    for ec in chunks:
        pools.setdefault(ec.ref.section, []).extend(ec.samples)
    total_available = sum(len(v) for v in pools.values())

    notes: list[str] = []
    weight_sum = sum(f for _, f in mix)
    if abs(weight_sum - 1.0) > 1e-9:
        notes.append(f"requested weights sum to {weight_sum:.3f}; normalised "
                     f"to {', '.join(f'{n} {f/weight_sum:.3f}' for n, f in mix)}")
    weights = [(n, f / weight_sum) for n, f in mix]

    missing = [n for n, _ in weights if not pools.get(n)]
    if missing:
        rows = tuple(MixRow(n, f, len(pools.get(n, ())), 0) for n, f in weights)
        outcome = MixOutcome(
            rows=rows, mode=mode, raw=raw, achieved=False,
            total_available=total_available, total_delivered=0,
            notes=tuple(notes + [
                f"sections with no chunks available: {missing}",
                f"sections that DO have chunks: "
                f"{sorted(k for k, v in pools.items() if v)}"]))
        if not allow_partial:
            raise MixUnachievable(outcome.format())
        weights = [(n, f) for n, f in weights if pools.get(n)]
        if not weights:
            raise MixUnachievable(outcome.format())
        s = sum(f for _, f in weights)
        weights = [(n, f / s) for n, f in weights]
        notes.append(f"--allow-partial-mix: {missing} dropped, remaining "
                     f"shares renormalised to "
                     f"{', '.join(f'{n} {f:.3f}' for n, f in weights)}")

    # scale so that delivered[s] / total == weight[s], subject to the pools
    ratios = [len(pools[n]) / f for n, f in weights]
    total = min(ratios) if mode == "subsample" else max(ratios)
    rng = np.random.default_rng(seed)
    kept: list[ChunkSample] = []
    rows: list[MixRow] = []
    for n, f in weights:
        pool = pools[n]
        want = max(1, int(round(f * total)))
        if mode == "subsample":
            want = min(want, len(pool))
            take = ([pool[i] for i in rng.permutation(len(pool))[:want]]
                    if want < len(pool) else list(pool))
        else:
            reps, rem = divmod(want, len(pool))
            take = list(pool) * reps
            if rem:
                take += [pool[i] for i in rng.permutation(len(pool))[:rem]]
        kept.extend(take)
        rows.append(MixRow(n, f, len(pool), len(take)))

    named = {n for n, _ in weights}
    dropped = tuple((s, len(v)) for s, v in sorted(pools.items())
                    if s not in named and v)
    delivered = len(kept)
    achieved = all(
        abs(r.delivered / delivered - r.requested) <= max(0.002, 2.0 / delivered)
        for r in rows) if delivered else False
    if not achieved and delivered:
        notes.append("delivered shares differ from requested by more than "
                     "rounding — see the table above")
    if mode == "subsample" and delivered < total_available:
        notes.append(f"{total_available - delivered} of {total_available} "
                     f"available chunks discarded to hold the ratio "
                     f"(use --mix-mode oversample to keep them)")
    return kept, MixOutcome(rows=tuple(rows), mode=mode, raw=raw,
                            achieved=achieved, total_available=total_available,
                            total_delivered=delivered,
                            dropped_sections=dropped, notes=tuple(notes))


def mixed_composition(chunks: list[EpisodeChunks],
                      kept: list[ChunkSample]) -> list[EpisodeChunks]:
    """Re-express a post-mix sample list as per-episode chunk counts, so the
    composition table shown before training is the composition actually
    trained on (duplicates from `oversample` included)."""
    by_ep: dict[str, list[ChunkSample]] = {}
    for s in kept:
        by_ep.setdefault(s.episode_dir, []).append(s)
    return [replace(ec, samples=tuple(by_ep[str(ec.ref.path)]))
            for ec in chunks if by_ep.get(str(ec.ref.path))]


# ---------------------------------------------------------------------------
# detections -> feature matrices  (seq joins, no fallback)
# ---------------------------------------------------------------------------
def detections_dir(variant: str, root: Path = DETECTIONS_ROOT) -> Path:
    return Path(root) / variant


@dataclass(frozen=True)
class DetectionProvenance:
    """Where a detection set's sensor settings came from, read off its own
    `meta.json`.

    The variant NAME is not an identifier: the same
    `density_lb050_p098_pk050_cur020_nex040` exists under
    `data/detections_gen5/`, `data/detections/hybrid/` and
    `data/detections/hybrid_lab2/`, built against different weights. A
    checkpoint that records only the name therefore cannot say which sensor
    it was trained on, and the live loop has to guess - which on 2026-08-27
    it did, guessing the archived `mvp` tree and refusing to fly.
    """
    stage: str | None            # the weights generation, e.g. "hybrid"
    stage_source: str            # which key answered, for the checkpoint meta
    select_params: dict | None   # the sensor, verbatim
    observe_config: dict | None  # the capture floor conf/iou/max_det


def detections_provenance(det_dir: Path) -> DetectionProvenance:
    """Read `<det_dir>/meta.json` for the stage and sensor it records.

    Degrades rather than raising: an unreadable meta yields `stage=None` and
    the caller says so loudly. A missing detection set is already refused
    earlier (`episode_matrix`), and a *dry run* has no set at all.

    `stage` is looked for as the emitter's own `stage` key first (that is
    what `scripts/perception/emit.py` writes, one tree per stage), then as
    `lineage.weights_stage` (what `scripts/gen5/emit_gen5.py` writes, since
    the gen5 tree is not partitioned by stage but its YOLO and heads still
    come out of one).
    """
    path = Path(det_dir) / "meta.json"
    try:
        meta = json.loads(path.read_text())
    except (OSError, ValueError):
        return DetectionProvenance(None, f"unreadable: {path}", None, None)
    lineage = meta.get("lineage") or {}
    if meta.get("stage"):
        stage, source = str(meta["stage"]), f"{path}: stage"
    elif lineage.get("weights_stage"):
        stage = str(lineage["weights_stage"])
        source = f"{path}: lineage.weights_stage"
    else:
        stage, source = None, f"{path}: no stage recorded"
    return DetectionProvenance(stage=stage, stage_source=source,
                               select_params=meta.get("select_params"),
                               observe_config=lineage.get("observe_config"))


@dataclass(frozen=True)
class DetectionRows:
    by_seq: dict[int, dict]
    n_lines: int
    n_sentinel: int
    #: `{game_time in integer ms: row}` when EVERY non-sentinel row carries
    #: `game_time` (detection sets emitted from 2026-09-10), else None. The
    #: frozen join key (docs/RECORDER_FREEZE.md section 1); `seq` is kept only
    #: for sets emitted before it existed.
    by_game_time: dict[int, dict] | None = None

    @property
    def join(self) -> str:
        return "game_time" if self.by_game_time is not None else "seq"


def game_time_key(game_time: float) -> int:
    """`game_time` as an integer millisecond key.

    Never a raw float as a dict key: the value is 1 ms resolution with an 8 ms
    minimum gap between captures, so rounding to the millisecond is exact for
    the data and immune to a float that took a different path to the same
    number.
    """
    return int(round(float(game_time) * 1000.0))


def read_detection_rows(path: str | Path) -> DetectionRows:
    """`detections.jsonl` as `{seq: row}`, sentinel rows dropped.

    **Sentinel rule.** `seq` is the capture counter, and a frame whose
    telemetry checksum failed carries `seq = -1` instead
    (`recorder/writer.py`); real episodes have them (11 in
    `evalrr40_facing_vec256_wild_preserve`, 9 in `g3_h4_rearm_wild`). Keying
    a map on `seq` collapses every one of those onto a single entry, and
    `rows.get(-1)` would then hand whichever line was written last to EVERY
    sentinel tick in the episode — a plausible-looking detection attached to
    frames it has nothing to do with.

    The rule chosen here: **a sentinel seq never participates in the join,
    on either side.** Sentinel rows are dropped at read time and sentinel
    ticks read `None` (see `align_detections`), which is already a
    first-class state — every column reads 0.0 and the `present` flags say
    why. Such ticks also fail `require_in_race` (their telemetry is `None`),
    so they are never observation ticks; the only thing this affects is
    their appearance in a history window, where "no detection" is the honest
    answer.

    A duplicate non-sentinel `seq` is a hard error: the counter is 16-bit
    and wraps, but no gen5 episode is 65536 render frames long, so a repeat
    means the file is corrupt or two episodes' rows were concatenated.
    """
    rows: dict[int, dict] = {}
    dupes: list[int] = []
    n_lines = n_sentinel = 0
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        n_lines += 1
        r = json.loads(line)
        seq = int(r["seq"])
        if seq < 0:
            n_sentinel += 1
            continue                      # sentinel: never joined
        if seq in rows:
            dupes.append(seq)
        rows[seq] = r
    by_gt: dict[int, dict] | None = None
    live = list(rows.values())
    if live and all(r.get("game_time") is not None for r in live):
        by_gt = {}
        gt_dupes = []
        for r in live:
            k = game_time_key(r["game_time"])
            if k in by_gt:
                gt_dupes.append(k)
            by_gt[k] = r
        if gt_dupes:
            raise ValueError(f"{path}: duplicate detection game_time "
                             f"{sorted(set(gt_dupes))[:8]} ms - a game_time join "
                             f"cannot be trusted on this file")
    elif dupes:
        # Only a seq-keyed file is sunk by a repeated seq. With game_time
        # present the counter wrapping is harmless - that is the point of it.
        raise ValueError(f"{path}: duplicate detection seq {sorted(set(dupes))[:8]} "
                         f"({len(dupes)} rows) — a seq-keyed join cannot be "
                         f"trusted on this file")
    return DetectionRows(by_seq=rows, n_lines=n_lines, n_sentinel=n_sentinel,
                         by_game_time=by_gt)


def align_detections(ticks, rows) -> list[dict | None]:
    """One detection row per tick, never joined on position.

    `rows` is a `DetectionRows` or, for older callers, a plain `{seq: row}`.
    With a `game_time` map the join is on `tick.telem.game_time` - the frozen
    key (docs/RECORDER_FREEZE.md section 1), immune to the 16-bit `seq`
    wrapping (it wrapped in 5 of 38 atlas episodes). Otherwise it is on `seq`,
    as every set emitted before 2026-09-10 requires.

    A tick with no telemetry, or a sentinel seq, gets `None` explicitly.
    """
    by_gt = getattr(rows, "by_game_time", None)
    if by_gt is not None:
        out: list[dict | None] = []
        for t in ticks:
            gt = getattr(getattr(t, "telem", None), "game_time", None)
            out.append(None if gt is None else by_gt.get(game_time_key(gt)))
        return out
    by_seq = rows.by_seq if isinstance(rows, DetectionRows) else rows
    out = []
    for t in ticks:
        seq = int(getattr(t, "seq", SENTINEL_SEQ))
        out.append(None if seq < 0 else by_seq.get(seq))
    return out


@dataclass(frozen=True)
class MatrixStat:
    episode: str
    n_ticks: int
    n_matched: int
    n_sentinel: int

    @property
    def coverage(self) -> float:
        return self.n_matched / self.n_ticks if self.n_ticks else 0.0


def episode_matrix(ref: EpisodeRef, spec: FeatureSpec, det_dir: Path,
                   ticks=None) -> tuple[np.ndarray, MatrixStat]:
    """(n_ticks, base_dim) un-normalised rows for one episode.

    No fallback to another variant or stage: a missing detection set is an
    error. Silent cross-generation fallback is exactly how "which detections
    was this trained on" stopped being answerable.
    """
    if ticks is None:
        _manifest, _frames, ticks = read_episode(ref.path)
    dets, _n_lines = aligned_detections(ref, det_dir, ticks)
    n_sentinel = sum(1 for t in ticks if int(getattr(t, "seq", -1)) < 0)
    n_matched = sum(1 for d in dets if d is not None)
    mat = build_matrix([t.t_tick for t in ticks], dets,
                       [t.telem for t in ticks], spec)
    return mat, MatrixStat(ref.name, len(ticks), n_matched, n_sentinel)


def aligned_detections(ref: EpisodeRef, det_dir: Path, ticks=None
                       ) -> tuple[list[dict | None], int]:
    """One detection row (or None) per tick, through every completeness check.

    Factored out of `episode_matrix` so the exact-state filter reads the
    detections through the same guards the feature pass does, rather than a
    second, laxer copy of them.
    """
    ep_dir = Path(det_dir) / ref.name
    path = ep_dir / "detections.jsonl"
    marker = ep_dir / "emitted.json"
    if not path.exists():
        raise FileNotFoundError(
            f"no detections for {ref.name} in {det_dir} — run the gen5 "
            f"observe/emit pass for this episode (no cross-variant fallback)")
    # `emit_gen5.py` writes `emitted.json` LAST and puts the row count in it.
    # `detections.jsonl` on its own is not proof of completion: it is written
    # in one streaming pass and a killed run leaves a truncated file that
    # parses back without error. Training on a truncated set would look like
    # an episode whose detections simply stop halfway.
    if not marker.exists():
        raise FileNotFoundError(
            f"{ref.name}: {path} exists but {marker.name} does not — the "
            f"emit pass did not finish for this episode")
    if ticks is None:
        _manifest, _frames, ticks = read_episode(ref.path)
    det_rows = read_detection_rows(path)
    expected = int(json.loads(marker.read_text()).get("n_rows", -1))
    if expected >= 0 and expected != det_rows.n_lines:
        raise ValueError(
            f"{ref.name}: {path} has {det_rows.n_lines} rows, "
            f"{marker.name} says {expected} — truncated detection set")
    dets = align_detections(ticks, det_rows)
    n_matched = sum(1 for d in dets if d is not None)
    if ticks and n_matched == 0:
        raise ValueError(
            f"{ref.name}: {len(ticks)} ticks, 0 matched by {det_rows.join} against "
            f"{path} — the detection set does not belong to this episode")
    return dets, det_rows.n_lines


def build_episode_matrices(chunks: list[EpisodeChunks], spec: FeatureSpec,
                           det_dir: Path
                           ) -> tuple[dict[str, np.ndarray], list[MatrixStat]]:
    """Matrices for the episodes that actually contribute chunks.

    Takes `EpisodeChunks` rather than refs for two reasons: an episode the
    mix left with no samples is not read at all, and the ticks already
    parsed by `collect_samples` are reused instead of parsing every
    `ticks.jsonl` a second time.
    """
    mats: dict[str, np.ndarray] = {}
    stats: list[MatrixStat] = []
    for ec in chunks:
        if not ec.samples:
            continue
        mat, stat = episode_matrix(ec.ref, spec, det_dir,
                                   ticks=list(ec.ticks) or None)
        mats[str(ec.ref.path)] = mat
        stats.append(stat)
    return mats, stats


# ---------------------------------------------------------------------------
# pruned episodes: which chunks have the features a dense recording would give
# ---------------------------------------------------------------------------
#: Detection-MEMORY columns: their value at tick t depends on when the class
#: was last detected, not only on tick t. Everything else in the vector is
#: either instantaneous (`cur.uv.0`, `.present`) or reads telemetry, which is
#: recorded on every tick of a pruned episode (`@facing_rate`, `@glide_decel`).
STRICT_MEMORY = ("age", "log_age", "last_size", "seen", "last_u", "last_v")

#: A recency column `exp(-age / tau)` has decayed below 1% once `age` exceeds
#: `ln(100) * tau`, so a detection it cannot see that far back cannot move it by
#: more than that. At tau 0.30 that is 1.38 s.
RECENCY_SETTLE_TAUS = math.log(100.0)


def memory_requirements(spec: FeatureSpec) -> dict[str, tuple[str, float | None]]:
    """column -> (detection class, settle seconds or None when exact-only)."""
    out: dict[str, tuple[str, float | None]] = {}
    for col in spec.columns:
        if not col.startswith("@"):
            continue
        head, _, arg = col[1:].partition(":")
        alias, _, kind = head.partition(".")
        if alias not in CLASS_ALIAS:
            continue                                  # telemetry-derived
        cls = CLASS_ALIAS[alias]
        if kind == "recency":
            out[col] = (cls, RECENCY_SETTLE_TAUS * float(arg))
        elif kind in STRICT_MEMORY:
            out[col] = (cls, None)
        else:
            raise ValueError(
                f"{col}: a detection-derived column this filter does not know "
                f"how to judge - classify it in STRICT_MEMORY or give it a "
                f"settle time, rather than letting it through unexamined")
    return out


def exact_state_mask(ts, dets, observed, spec: FeatureSpec) -> np.ndarray:
    """Per tick: would this feature row be the same had the episode been dense?

    Pruning drops the frames between takeover spans, so those ticks have no
    detections. A memory column reaching back across such a gap holds what was
    true before it - `@cur.log_age` counting from a sighting seconds earlier,
    `@cur.recency` near 0 - where the dense recording would have seen the ring
    a moment ago. The row is exact at tick t when, for every memory column:

    - the class was detected at some tick of the stored run up to and
      including t (then its last sighting is inside the run, where both
      recordings agree); or
    - `@<cls>.seen` is already 1 from any earlier stored tick (it is
      monotone, so the dense value is 1 too); or
    - for a recency column, the run has lasted longer than its settle time,
      so no sighting inside the gap could still move it by more than 1%.

    The tick itself must have a frame, and so must every tick of the feature
    history window. Dense episodes are not passed here at all.
    """
    reqs = memory_requirements(spec)
    n = len(ts)
    observed = np.asarray(observed, dtype=bool)
    if not (len(dets) == len(observed) == n):
        raise ValueError(f"{n} ts, {len(dets)} detections, {len(observed)} mask")
    classes = sorted({cls for cls, _ in reqs.values()})
    mask = observed.copy()
    if spec.history > 1:
        for t in range(n):
            lo = max(0, t - spec.history + 1)
            if not observed[lo:t + 1].all():
                mask[t] = False
    run_start = None
    in_run = dict.fromkeys(classes, False)
    sized = dict.fromkeys(classes, False)
    ever = dict.fromkeys(classes, False)
    for t in range(n):
        if not observed[t]:
            run_start = None
            continue
        if run_start is None:
            run_start = t
            in_run = dict.fromkeys(classes, False)
            sized = dict.fromkeys(classes, False)
        for cls in classes:
            if _present(dets[t], cls):
                in_run[cls] = ever[cls] = True
                b = _block(dets[t], cls)
                ext = b.get("extent") if b else None
                if ext and float(ext[0]) > 0 and float(ext[1]) > 0:
                    sized[cls] = True
        elapsed = ts[t] - ts[run_start]
        for col, (cls, settle) in reqs.items():
            kind = col[1:].partition(":")[0].partition(".")[2]
            if kind == "seen":
                ok = ever[cls]
            elif kind == "last_size":
                ok = sized[cls]
            elif kind == "recency":
                ok = in_run[cls] or elapsed >= settle
            else:
                ok = in_run[cls]
            if not ok:
                mask[t] = False
                break
    return mask


@dataclass(frozen=True)
class StateFilterStat:
    episode: str
    before: int
    after: int
    observed_ticks: int
    n_ticks: int


def restrict_to_exact_state(chunks: list[EpisodeChunks], spec: FeatureSpec,
                            det_dir: Path
                            ) -> tuple[list[EpisodeChunks], list[StateFilterStat]]:
    """Drop the chunks of pruned episodes whose features a dense recording
    would not have produced (`exact_state_mask`). Dense episodes pass through
    untouched and unread."""
    out: list[EpisodeChunks] = []
    stats: list[StateFilterStat] = []
    for ec in chunks:
        if ec.observed is None or not ec.samples:
            out.append(ec)
            continue
        ticks = list(ec.ticks)
        dets, _ = aligned_detections(ec.ref, det_dir, ticks)
        mask = exact_state_mask([tk.t_tick for tk in ticks], dets, ec.observed, spec)
        kept = tuple(s for s in ec.samples if mask[s.frame_idx])
        stats.append(StateFilterStat(ec.ref.name, len(ec.samples), len(kept),
                                     int(np.count_nonzero(ec.observed)), len(ticks)))
        out.append(replace(ec, samples=kept))
    return out, stats


def format_state_filter(stats: list[StateFilterStat]) -> str:
    if not stats:
        return "exact-state filter: no pruned episodes selected"
    b = sum(s.before for s in stats)
    a = sum(s.after for s in stats)
    lines = [f"exact-state filter (pruned episodes): kept {a} of {b} chunks "
             f"({a / b:.1%})" if b else "exact-state filter: 0 chunks",
             f"  {'episode':<34} {'before':>7} {'after':>7} {'kept':>6}  "
             f"{'frames':>6}/{'ticks':<6}"]
    for s in stats:
        share = s.after / s.before if s.before else 0.0
        lines.append(f"  {s.episode:<34} {s.before:>7} {s.after:>7} "
                     f"{share:>6.1%}  {s.observed_ticks:>6}/{s.n_ticks:<6}")
    return "\n".join(lines)


def fit_normalization(train_mats: dict[str, np.ndarray], spec: FeatureSpec,
                      exclude: dict[str, tuple[int, int]] | None = None,
                      observed: dict[str, np.ndarray] | None = None):
    """Column mean/std over the training ticks only.

    `exclude` drops each episode's segment-holdout tick span before fitting.
    Without it the z-scoring statistics are computed partly over the ticks
    being scored on — a small leak, but exactly the kind the rest of this
    module exists to make impossible.

    `observed` (per episode path, a bool mask over ticks) keeps only ticks
    that had a frame, for PRUNED episodes. A pruned DAgger episode keeps
    ~30% of its frames; the other ~70% of its ticks were never shown to a
    detector, so every detection column there reads 0.0 with `present` 0 -
    not "no ring", but "nobody looked". Fitting over them would drag the
    uv means toward 0 and shrink their std by exactly the share of the mix
    that is pruned, and the live policy is normalised with these numbers.
    Dense episodes pass no mask and are fit exactly as before.
    """
    mats = []
    for path, mat in train_mats.items():
        keep = np.ones(len(mat), dtype=bool)
        mask = (observed or {}).get(path)
        if mask is not None:
            if len(mask) != len(mat):
                raise ValueError(f"{path}: observed mask has {len(mask)} ticks, "
                                 f"matrix has {len(mat)}")
            keep &= np.asarray(mask, dtype=bool)
        span = (exclude or {}).get(path)
        if span is not None:
            lo, hi = span
            keep[max(0, lo):hi + 1] = False
        mats.append(mat if keep.all() else mat[keep])
    return normalize_stats(mats, spec.continuous_mask())


def normalize_all(mats: dict[str, np.ndarray], mean, std) -> dict[str, np.ndarray]:
    return {ep: apply_normalization(m, mean, std) for ep, m in mats.items()}


def assemble_features(samples: list[ChunkSample], mats: dict[str, np.ndarray],
                      spec: FeatureSpec) -> np.ndarray:
    return np.stack([stack_history(mats[s.episode_dir], s.frame_idx, spec.history)
                     for s in samples])


# ---------------------------------------------------------------------------
# speed
# ---------------------------------------------------------------------------
def frame_cache_report(refs, input_hw: tuple[int, int]) -> tuple[list[str], list[str]]:
    """(cached, uncached) episode names for the pre-resized frame cache.

    `data/frame_cache/144x256` is what took an epoch from 224s to 42s
    (2026-08-24): uncached, every epoch streams full-resolution frames off
    disk to throw 98% of each away, and the GPU sits at ~4%. An episode with
    no cache still trains correctly, just ~5x slower, so this reports rather
    than refuses.
    """
    cached, uncached = [], []
    for ref in refs:
        arr = load_frame_cache(Path(ref.path), tuple(input_hw))
        (cached if arr is not None else uncached).append(ref.name)
    return cached, uncached


# ---------------------------------------------------------------------------
# contiguous-segment holdout with a purge gap (blocked CV)
# ---------------------------------------------------------------------------
#: Sections a segment holdout may be carved out of.
#:
#: `clean-bad` runs are deliberate mistakes flown so the policy can learn the
#: recovery from them. Scoring against part of one asks "did the model
#: reproduce my mistakes", which is not the question any arm here is testing,
#: so the default is the near-optimal runs only.
DEFAULT_SEGMENT_SECTIONS: tuple[str, ...] = ("clean-optimal",)


def chunk_tick_span(frame_idx: int, horizon: int,
                    target_shift: int) -> tuple[int, int]:
    """Inclusive `(lo, hi)` tick range one chunk touches.

    Read straight off `extract_chunks`, not assumed: the observation tick is
    `t`, and the target is `ticks[t + target_shift : t + target_shift +
    horizon]`, so the last tick the sample depends on is
    `t + target_shift + horizon - 1`.  The footprint is therefore
    `horizon + target_shift` ticks wide.
    """
    return frame_idx, frame_idx + target_shift + horizon - 1


def default_purge_ticks(horizon: int, target_shift: int) -> int:
    """The safe purge margin, derived from the footprint width.

    Two chunks share no tick as soon as their starts differ by at least the
    footprint width, so a margin of `horizon + target_shift` on each side of
    the holdout span is sufficient — and it is one tick wider than the
    strict minimum (`width - 1`), deliberately.
    """
    return horizon + target_shift


@dataclass(frozen=True)
class SegmentSplit:
    episode: str
    section: str
    eligible: bool
    n_total: int
    n_holdout: int
    n_train: int
    n_purged: int
    span: tuple[int, int] | None       # inclusive tick range held out
    note: str = ""

    @property
    def delivered(self) -> float:
        return self.n_holdout / self.n_total if self.n_total else 0.0


@dataclass(frozen=True)
class SegmentOutcome:
    splits: tuple[SegmentSplit, ...]
    fraction: float
    position: str
    purge_ticks: int
    footprint: int
    sections: tuple[str, ...]

    @property
    def n_holdout(self) -> int:
        return sum(s.n_holdout for s in self.splits)

    @property
    def n_train(self) -> int:
        return sum(s.n_train for s in self.splits)

    @property
    def n_purged(self) -> int:
        return sum(s.n_purged for s in self.splits)

    @property
    def achieved(self) -> bool:
        """Every eligible episode produced a segment, and each is within a
        chunk of the requested share. An eligible episode that produced
        NOTHING is never "achieved" — that is the case a loose tolerance
        would quietly wave through on a short recording."""
        elig = [s for s in self.splits if s.eligible]
        if not elig or any(s.n_holdout == 0 for s in elig):
            return False
        return all(abs(s.delivered - self.fraction)
                   <= max(0.02, 1.0 / max(s.n_total, 1)) for s in elig)

    def format(self) -> str:
        elig = [s for s in self.splits if s.eligible]
        total = sum(s.n_total for s in elig)
        lines = [
            f"segment holdout — {self.fraction:.0%} of each "
            f"{'/'.join(self.sections)} episode, contiguous, position "
            f"{self.position!r} — "
            f"{'ACHIEVED' if self.achieved else 'NOT ACHIEVED'}",
            f"  chunk footprint {self.footprint} ticks "
            f"(horizon + target_shift, from extract_chunks); purge "
            f"{self.purge_ticks} ticks either side of the span",
            f"  {'episode':<24} {'section':<14} {'span (ticks)':>16} "
            f"{'holdout':>8} {'train':>8} {'purged':>7} {'got':>7}"]
        for s in sorted(self.splits, key=lambda x: (not x.eligible, x.episode)):
            span = f"{s.span[0]}-{s.span[1]}" if s.span else "-"
            lines.append(f"  {s.episode:<24} {s.section:<14} {span:>16} "
                         f"{s.n_holdout:>8} {s.n_train:>8} {s.n_purged:>7} "
                         f"{s.delivered:>6.1%}"
                         + (f"   {s.note}" if s.note else ""))
        lines.append(f"  {'TOTAL':<24} {'':<14} {'':>16} {self.n_holdout:>8} "
                     f"{self.n_train:>8} {self.n_purged:>7} "
                     f"{(self.n_holdout / total if total else 0.0):>6.1%}")
        return "\n".join(lines)


def segment_holdout(chunks: list[EpisodeChunks], fraction: float,
                    horizon: int, target_shift: int,
                    purge_ticks: int | None = None,
                    position: str = "middle",
                    sections: tuple[str, ...] = DEFAULT_SEGMENT_SECTIONS,
                    ) -> tuple[list[EpisodeChunks], list[EpisodeChunks],
                               SegmentOutcome]:
    """Carve a contiguous holdout out of each eligible episode.

    **Why contiguous and not random chunks.** Chunks overlap: at
    `horizon=8, stride=2` a chunk spans 8 ticks and the next starts 2 ticks
    later, so consecutive chunks share 6 of their 8 ticks. A randomly
    held-out chunk therefore has near-identical twins on the training side,
    and the holdout measures memorisation while reading as an excellent
    score — the same way `run5` sitting in the g3/g4 holdout produced
    numbers that meant nothing. Blocked CV with a purge gap is the standard
    treatment for temporally correlated data, and it is what this does.

    **The guarantee.** A holdout chunk's footprint lies wholly inside the
    span; a training chunk's footprint is disjoint from the span widened by
    `purge_ticks` on each side. No tick is therefore shared between the two
    sides — asserted directly in the tests, which is the entire point.

    **Which slice.** `position="middle"` (the default) takes the middle
    block: deterministic with no seed, so a rerun, a rebuild or a different
    machine reproduces the same split exactly, and it avoids the start and
    end of a race (the countdown and the finish), which are the least
    representative flying in an episode. `"start"`/`"end"` exist for
    sensitivity checks.

    The fraction is over **chunks**, matching `--mix`, so what is requested
    is what is measured. Episodes whose section is not in `sections` are
    returned untouched on the training side.
    """
    if not 0.0 < fraction < 1.0:
        raise ValueError(f"holdout fraction must be in (0, 1), got {fraction}")
    if position not in ("middle", "start", "end"):
        raise ValueError(f"unknown holdout position {position!r}")
    footprint = target_shift + horizon
    purge = default_purge_ticks(horizon, target_shift) if purge_ticks is None \
        else int(purge_ticks)
    if purge < 0:
        raise ValueError("purge_ticks must be >= 0")

    train_out: list[EpisodeChunks] = []
    hold_out: list[EpisodeChunks] = []
    splits: list[SegmentSplit] = []

    for ec in chunks:
        n = len(ec.samples)
        if ec.ref.section not in sections:
            train_out.append(ec)
            splits.append(SegmentSplit(
                ec.ref.name, ec.ref.section, False, n, 0, n, 0, None,
                note="not an eligible section"))
            continue
        ordered = sorted(ec.samples, key=lambda s: s.frame_idx)
        n_hold = int(round(fraction * n))
        if n < 2 or n_hold < 1:
            train_out.append(ec)
            splits.append(SegmentSplit(
                ec.ref.name, ec.ref.section, True, n, 0, n, 0, None,
                note=f"too few chunks ({n}) for a {fraction:.0%} segment"))
            continue
        if position == "start":
            start = 0
        elif position == "end":
            start = n - n_hold
        else:
            start = (n - n_hold) // 2
        block = ordered[start:start + n_hold]
        lo = chunk_tick_span(block[0].frame_idx, horizon, target_shift)[0]
        hi = chunk_tick_span(block[-1].frame_idx, horizon, target_shift)[1]
        keep = [s for s in ordered
                if chunk_tick_span(s.frame_idx, horizon,
                                   target_shift)[1] < lo - purge
                or chunk_tick_span(s.frame_idx, horizon,
                                   target_shift)[0] > hi + purge]
        purged = n - len(keep) - len(block)
        train_out.append(replace(ec, samples=tuple(keep)))
        hold_out.append(replace(
            ec, samples=tuple(block),
            ref=replace(ec.ref, role="holdout", split="segment")))
        splits.append(SegmentSplit(ec.ref.name, ec.ref.section, True, n,
                                   len(block), len(keep), purged, (lo, hi)))

    return (train_out, hold_out,
            SegmentOutcome(splits=tuple(splits), fraction=fraction,
                           position=position, purge_ticks=purge,
                           footprint=footprint, sections=tuple(sections)))
