"""Choosing which frames to label, as configuration rather than code
(2026-08-26).

## Why this is a registry and not a script

The selection criterion changed three times in one night, and each change
meant editing `scripts/perception/label_targets.py`:

1. "Label the failure distribution" - blackout/marginal/flicker at a fixed
   0.60/0.25/0.15 mix baked into a CLI default.
2. A pilot (devlog 04:39) measured that premise substantially wrong: in
   sustained blackouts the human agreed there was **nothing to see 71%** of
   the time, so the detector was right to decline, and 324 such labels moved
   detection coverage by -0.8pp over 4115 frames - a reliable null. Only
   `marginal` (52% ring-present, a genuine coin flip) kept its value.
3. The criterion became course COVERAGE instead: 20 courses by trajectory
   centroid, two of them with zero labels while every other has 54+.

None of those three was predictable from the one before it. So the lesson is
not "implement course selection", it is that **the criterion is research
state that changes weekly** - and research state belongs in configuration
the user drives, not in a constant a script owns.

## Adding a criterion

One function, one decorator, nothing else:

    @criterion("near_miss", "frames where exactly one class fired")
    def _near_miss(sig: Signals, params: dict) -> list[int]:
        return list(np.flatnonzero(sig.current ^ sig.next_))

It is then immediately selectable in the UI, mixable with the others, and
persisted by name. No registration list to update, no UI branch, no parser.
Returned values are **row indices** into the cached detection file; mapping
those to frame indices (via `seq`, never positionally) is done once, here.

## What a criterion is NOT allowed to be

Criteria read only cached detections and telemetry-derived signals. No model
is constructed and no GPU is touched, so a selection can be re-planned while
training holds the card - which is the property that makes this usable at
all during a real session.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

#: Minimum frames between two picks in one episode. At 45 Hz ten consecutive
#: frames are near-duplicates: labelling them buys about as much as labelling
#: one and quietly makes the label set look ten times larger than the
#: information it holds (devlog 2026-08-26 02:15).
DEFAULT_MIN_GAP = 25

#: A blind run of at least this many frames is a "blackout" rather than a
#: "flicker". 30 frames ~ 0.67 s at 45 Hz.
DEFAULT_LONG = 30

#: How an episode was flown, from its name. The three populations differ in
#: detection rate by ~20pp (66.1% current-ring on clean demos vs 46.5% on
#: policy flights, 181,613 frames, 2026-08-26), so which of them a batch is
#: drawn from decides what the label set is a distribution OVER.
GROUPS = ("clean", "dagger", "policy")


def group_of(name: str) -> str:
    """Lifted from `scripts/perception/label_targets.py` rather than shelled
    out to: it is four lines of naming convention, and a UI that has to
    launch a subprocess to answer "which of these is a policy flight" cannot
    filter a list as you type."""
    if re.fullmatch(r"run\d+|run_control", name):
        return "clean"
    if name.startswith("dag_"):
        return "dagger"
    return "policy"


@dataclass(frozen=True)
class Signals:
    """Everything a criterion may look at, for one episode.

    Built once per (episode, variant) and reused across criteria, because
    the expensive part is parsing the detection file and every criterion
    would otherwise re-parse it.
    """
    episode: str
    current: np.ndarray          # bool, one per cached row
    next_: np.ndarray            # bool, one per cached row
    seqs: list[int]
    #: Row -> frame index, resolved through the episode's own ticks.jsonl.
    #: `seq` is the CAPTURE counter and does not start at 0, so anything
    #: joining detections to frames positionally is silently wrong.
    frame_idx: list[int | None]
    #: An "open" (no-floor) variant firing where the operating one does not -
    #: the evidence an admission threshold is actually deciding between.
    #: None when no open variant was given.
    open_fire: np.ndarray | None = None

    @property
    def blind(self) -> np.ndarray:
        return ~self.current & ~self.next_

    @property
    def n(self) -> int:
        return len(self.seqs)


Predicate = Callable[[Signals, dict], list[int]]
_REGISTRY: dict[str, "Criterion"] = {}


@dataclass(frozen=True)
class Criterion:
    name: str
    doc: str
    fn: Predicate
    #: Tunables this criterion reads out of the spec's `params`, with their
    #: defaults - the UI renders one field per entry, so a new knob needs no
    #: UI code either.
    params: dict = field(default_factory=dict)


def criterion(name: str, doc: str, **params):
    """Register a selection criterion. See the module docstring."""
    def wrap(fn: Predicate) -> Predicate:
        _REGISTRY[name] = Criterion(name=name, doc=doc, fn=fn, params=params)
        return fn
    return wrap


def criteria() -> dict[str, Criterion]:
    """Every registered criterion, for the UI to enumerate."""
    return dict(_REGISTRY)


def runs_of_true(mask: np.ndarray) -> list[tuple[int, int]]:
    """[(start, length)] for each maximal run of True."""
    out, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i - start))
            start = None
    if start is not None:
        out.append((start, len(mask) - start))
    return out


def _gap_middles(sig: Signals, lo: int, hi: int | None) -> list[int]:
    """Middle frame of each blind run whose length is in [lo, hi).

    The middle, not the start: the moment of loss is often genuinely
    ambiguous while the middle is the steady state, and an ambiguous frame
    costs a labelling decision without settling anything.
    """
    out = []
    for start, length in runs_of_true(sig.blind):
        if length >= lo and (hi is None or length < hi):
            out.append(start + length // 2)
    return out


# --- the built-ins ---------------------------------------------------------
# Each is one function. None of them is privileged over a criterion added
# later - the UI reads this registry, it does not know these names.

@criterion("blackout", "inside sustained blind runs (no ring of either class). "
                       "MEASURED 71% genuinely empty - low value, kept because "
                       "it is the population the claim was made about",
           long=DEFAULT_LONG)
def _blackout(sig: Signals, params: dict) -> list[int]:
    return _gap_middles(sig, int(params.get("long", DEFAULT_LONG)), None)


@criterion("flicker", "inside SHORT blind runs. 66% contain rings - the real "
                      "misses - but 1-3 frames each, largely absorbed by "
                      "history stacking",
           short_min=4, long=DEFAULT_LONG)
def _flicker(sig: Signals, params: dict) -> list[int]:
    return _gap_middles(sig, int(params.get("short_min", 4)),
                        int(params.get("long", DEFAULT_LONG)))


@criterion("marginal", "the open variant fires where the operating one declines "
                       "- the evidence the admission floor decides between. "
                       "52% ring-present: a genuine coin flip, and the one "
                       "category the 04:39 pilot left standing")
def _marginal(sig: Signals, params: dict) -> list[int]:
    if sig.open_fire is None:
        return []
    return list(np.flatnonzero(sig.open_fire))


@criterion("detected", "frames where the operating point DID fire - for "
                       "auditing false positives rather than misses")
def _detected(sig: Signals, params: dict) -> list[int]:
    return list(np.flatnonzero(sig.current | sig.next_))


@criterion("both_classes", "frames where current AND next both fired - the "
                           "population the two-class split exists for")
def _both(sig: Signals, params: dict) -> list[int]:
    return list(np.flatnonzero(sig.current & sig.next_))


@criterion("any_frame", "every observed frame. The honest default when the "
                        "criterion is coverage rather than failure - which is "
                        "what the course-coverage round needed")
def _any(sig: Signals, params: dict) -> list[int]:
    return list(range(sig.n))


# --- reading the cache -----------------------------------------------------

def _presence(det_file: Path) -> tuple[np.ndarray, np.ndarray, list[int]]:
    cur, nxt, seqs = [], [], []
    with det_file.open() as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            m = {c.get("cls"): c.get("present") for c in r.get("classes", ())}
            cur.append(bool(m.get("current")))
            nxt.append(bool(m.get("next")))
            seqs.append(int(r["seq"]))
    return np.array(cur, dtype=bool), np.array(nxt, dtype=bool), seqs


def frame_idx_by_seq(ep_dir: Path) -> dict[int, int]:
    """`seq` -> frame index, from the episode's own ticks.jsonl."""
    out: dict[int, int] = {}
    ticks = Path(ep_dir) / "ticks.jsonl"
    if not ticks.exists():
        return out
    with ticks.open() as fh:
        for i, line in enumerate(fh):
            try:
                out[int(json.loads(line)["seq"])] = i
            except (ValueError, KeyError, TypeError):
                continue
    return out


def load_signals(episode: str, variant_dir: Path, episodes_root: Path,
                 open_variant_dir: Path | None = None) -> Signals | None:
    """All signals for one episode, or None when it has no usable cache."""
    det = Path(variant_dir) / episode / "detections.jsonl"
    if not det.exists():
        return None
    cur, nxt, seqs = _presence(det)
    if not seqs:
        return None
    by_seq = frame_idx_by_seq(Path(episodes_root) / episode)
    if not by_seq:
        return None
    open_fire = None
    if open_variant_dir is not None:
        odet = Path(open_variant_dir) / episode / "detections.jsonl"
        if odet.exists():
            ocur, onxt, oseqs = _presence(odet)
            # aligned on seq, never on position: the two variants can hold
            # different row counts if one was emitted over fewer episodes
            fire_by_seq = {s: bool(a or b) for s, a, b in zip(oseqs, ocur, onxt)}
            open_fire = np.array(
                [fire_by_seq.get(s, False) for s in seqs], dtype=bool
            ) & (~cur & ~nxt)
    return Signals(episode=episode, current=cur, next_=nxt, seqs=seqs,
                   frame_idx=[by_seq.get(s) for s in seqs], open_fire=open_fire)


# --- the spec --------------------------------------------------------------

@dataclass(frozen=True)
class TargetSpec:
    """A complete, serialisable statement of which frames to label.

    Everything the three rounds of criterion-churn had to edit code for is a
    field here, and the whole thing round-trips through JSON so it can be
    saved as a preference, written next to the frame list it produced, and
    read back to explain a label set months later.
    """
    #: criterion name -> share of the batch. Names are looked up in the
    #: registry at plan time, so a spec naming an unknown criterion is a
    #: reportable error rather than a silent zero.
    mix: dict[str, float] = field(default_factory=lambda: {"marginal": 1.0})
    #: per-criterion tunables, `{criterion: {param: value}}`.
    params: dict = field(default_factory=dict)
    variant: str = ""            # `root/name`, the operating point
    open_variant: str = ""       # `root/name`, the no-floor comparison
    episodes: tuple[str, ...] = ()      # empty = every episode in the variant
    count: int = 600
    max_per_episode: int = 30
    min_gap: int = DEFAULT_MIN_GAP
    exclude_labelled: bool = True
    #: Backfill a short category from the episode's other candidates rather
    #: than under-filling: the cap is the user's time budget, not a quota.
    backfill: bool = True

    def to_dict(self) -> dict:
        return {"mix": dict(self.mix), "params": dict(self.params),
                "variant": self.variant, "open_variant": self.open_variant,
                "episodes": list(self.episodes), "count": self.count,
                "max_per_episode": self.max_per_episode,
                "min_gap": self.min_gap,
                "exclude_labelled": self.exclude_labelled,
                "backfill": self.backfill}

    @staticmethod
    def from_dict(d: dict) -> "TargetSpec":
        base = TargetSpec()
        if not isinstance(d, dict):
            return base
        return replace(
            base,
            mix={str(k): float(v) for k, v in (d.get("mix") or base.mix).items()},
            params=dict(d.get("params") or {}),
            variant=str(d.get("variant", "")),
            open_variant=str(d.get("open_variant", "")),
            episodes=tuple(d.get("episodes") or ()),
            count=int(d.get("count", base.count)),
            max_per_episode=int(d.get("max_per_episode", base.max_per_episode)),
            min_gap=int(d.get("min_gap", base.min_gap)),
            exclude_labelled=bool(d.get("exclude_labelled", base.exclude_labelled)),
            backfill=bool(d.get("backfill", base.backfill)))

    def validate(self) -> list[str]:
        """Problems worth refusing to plan on, in the user's words."""
        out = []
        known = criteria()
        for name in self.mix:
            if name not in known:
                out.append(f"unknown criterion {name!r}; "
                           f"registered: {', '.join(sorted(known))}")
        if not self.mix:
            out.append("the mix is empty - nothing to select")
        elif sum(self.mix.values()) <= 0:
            out.append("the mix sums to zero")
        if "marginal" in self.mix and not self.open_variant:
            out.append("`marginal` needs an open (no-floor) variant to compare "
                       "against - it is defined as the disagreement between two")
        if self.min_gap < 0:
            out.append("min_gap must be >= 0")
        return out


def spread(candidates: list[int], take: int, min_gap: int) -> list[int]:
    """Up to `take` indices, at least `min_gap` apart.

    Walks the candidate list evenly rather than taking a prefix, so picks
    cover the whole episode instead of clustering at its start.

    **Probe count starts at `take`, and only grows when `min_gap` rejects
    something.** The inherited version (still in `scripts/perception/
    label_targets.py`) always laid down `take * 4` evenly spaced probes and
    stopped at the first `take` that survived - so when nothing was
    rejected, which is the normal case for a large candidate pool, all four
    picks came out of the first QUARTER of the episode. It read as an even
    spread and measured as a prefix. The extra probes exist to absorb
    min-gap rejections, so they are only laid down once there are any.
    """
    if take <= 0 or not candidates:
        return []
    best: list[int] = []
    for factor in (1, 2, 4):
        picked: list[int] = []
        n = min(max(take * factor, 1), len(candidates))
        for i in np.linspace(0, len(candidates) - 1, num=n):
            c = candidates[int(round(i))]
            if all(abs(c - p) >= min_gap for p in picked):
                picked.append(c)
            if len(picked) >= take:
                break
        if len(picked) > len(best):
            best = picked
        if len(best) >= take:
            break
    return sorted(best)


def candidates_for(sig: Signals, spec: TargetSpec) -> dict[str, list[int]]:
    """`{criterion: [frame_idx]}` for one episode - the registry doing its
    job. Rows with no frame index (observed but the tick is gone) drop out
    here rather than becoming a bad label target."""
    out: dict[str, list[int]] = {}
    for name in spec.mix:
        crit = _REGISTRY.get(name)
        if crit is None:
            continue
        params = {**crit.params, **(spec.params.get(name) or {})}
        rows = crit.fn(sig, params)
        seen: set[int] = set()
        idxs = []
        for r in rows:
            fi = sig.frame_idx[r] if 0 <= r < len(sig.frame_idx) else None
            if fi is not None and fi not in seen:
                seen.add(fi)
                idxs.append(fi)
        out[name] = sorted(idxs)
    return out


def plan_episode(sig: Signals, spec: TargetSpec, already: set[tuple[str, int]],
                 cap: int | None = None) -> list[dict]:
    """Frames to label in ONE episode, as `{episode, frame_idx, why}`."""
    cap = spec.max_per_episode if cap is None else cap
    pools = candidates_for(sig, spec)
    if spec.exclude_labelled:
        pools = {k: [i for i in v if (sig.episode, i) not in already]
                 for k, v in pools.items()}
    total = sum(spec.mix.values()) or 1.0
    rows: list[dict] = []
    taken: set[int] = set()
    for name, weight in spec.mix.items():
        quota = int(round(cap * weight / total))
        pool = [i for i in pools.get(name, ()) if i not in taken]
        for i in spread(pool, quota, spec.min_gap):
            taken.add(i)
            rows.append({"episode": sig.episode, "frame_idx": int(i), "why": name})
    if spec.backfill and len(rows) < cap:
        spare = sorted({i for v in pools.values() for i in v} - taken)
        for i in spread(spare, cap - len(rows), spec.min_gap):
            rows.append({"episode": sig.episode, "frame_idx": int(i), "why": "extra"})
    rows.sort(key=lambda r: r["frame_idx"])
    return rows[:cap]


def plan(spec: TargetSpec, variant_dir: Path, episodes_root: Path,
         already: set[tuple[str, int]] | None = None,
         open_variant_dir: Path | None = None,
         episodes: list[str] | None = None,
         on_progress=None) -> tuple[list[dict], dict]:
    """`(frames, report)` for a whole spec.

    `report` carries the per-criterion availability BEFORE quotas, which is
    what tells a user their mix is asking for 300 blackouts from a pool of
    12 - the question a bare output count cannot answer.
    """
    already = already or set()
    names = episodes if episodes is not None else sorted(
        d.name for d in Path(variant_dir).iterdir()
        if (d / "detections.jsonl").exists()) if Path(variant_dir).is_dir() else []
    if spec.episodes:
        wanted = set(spec.episodes)
        names = [n for n in names if n in wanted]

    frames: list[dict] = []
    available: dict[str, int] = {name: 0 for name in spec.mix}
    skipped: list[str] = []
    for i, ep in enumerate(names):
        if on_progress is not None:
            on_progress(i, len(names), ep)
        sig = load_signals(ep, variant_dir, episodes_root, open_variant_dir)
        if sig is None:
            skipped.append(ep)
            continue
        for name, idxs in candidates_for(sig, spec).items():
            available[name] = available.get(name, 0) + len(idxs)
        frames += plan_episode(sig, spec, already)

    # the global count is a second cap on top of the per-episode one, applied
    # evenly across episodes so one long flight cannot own the batch
    if spec.count and len(frames) > spec.count:
        by_ep: dict[str, list[dict]] = {}
        for r in frames:
            by_ep.setdefault(r["episode"], []).append(r)
        trimmed: list[dict] = []
        while len(trimmed) < spec.count and any(by_ep.values()):
            for ep in sorted(by_ep):
                if by_ep[ep] and len(trimmed) < spec.count:
                    trimmed.append(by_ep[ep].pop(0))
        frames = trimmed
    frames.sort(key=lambda r: (r["episode"], r["frame_idx"]))
    report = {"episodes": len(names), "skipped": skipped,
              "available": available, "selected": len(frames),
              "by_criterion": {n: sum(1 for r in frames if r["why"] == n)
                               for n in list(spec.mix) + ["extra"]}}
    return frames, report
