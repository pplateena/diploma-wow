#!/usr/bin/env python3
"""Shared plumbing for the gen5 observe/emit pass: plan resolution, episode
completeness, the seq index, and the `--status` view.

Written fresh for gen5 rather than extended out of `scripts/hybrid/` because
the audit of 2026-08-27 found 40.5% of the previous training set was data the
rules said to exclude — it entered through `--add-episodes`/`--holdout`, which
bypassed the `--sections` filter. There is deliberately **one** way to name
episodes here (the plan, or an explicit list that is checked against the plan),
and no flag that adds an episode behind the filter's back.

Three facts drive the rest of this module.

**`manifest.json` is the completeness signal.** `EpisodeWriter` writes
`frames.bin` and `ticks.jsonl` incrementally and `manifest.json` only in
`close()`, so an episode still being recorded has no manifest. That is what
makes this safe to run while the owner is recording the next course: an
in-flight episode is simply invisible, never half-read. `frames.bin` is then
checked against the manifest's own `n_frames`/`frame_shape` as well, because a
manifest can also land while the OS still has frame bytes in flight, and a
short `frames.bin` would memmap as zero-filled frames rather than fail.

**`Observation.seq` is the capture counter, NOT `frame_idx`.** run21's frame 25
is seq 33103. Every join downstream must go through the episode's own
`frame_idx -> seq` table, which is why each observation directory carries an
`index.json` recording both for every row.

**`seq == -1` is a sentinel, not a number.** `EpisodeWriter.write` stamps it on
any frame whose telemetry strip failed to decode, so several frames in one
episode share it (`evalrr40_facing_vec256_wild_preserve` has 11,
`g3_h4_rearm_wild` has 9). The rule adopted here:

    Every frame is observed and emitted, sentinel included — the detector
    evidence is real and nothing is thrown away. Row identity in the store is
    the episode-relative `frame_idx`. `seq_index()` builds the seq-keyed map
    from the non-sentinel rows only, and raises if a real seq repeats (seq
    wraps at 65536), so a collision can never silently overwrite a row.

The alternative — dropping sentinel frames at observe time — was rejected: it
loses evidence that cost GPU time to produce, and it makes `frame_idx`
non-contiguous in the store for no gain, since the map that must exclude them
has to exist either way.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from mountnav.recorder.plan import SECTIONS_KNOWN, parse_run_hint, plannable

#: Read-only here. Another process owns this file; gen5 never writes it. It is
#: the ARCHIVED plan as of 2026-09-08 - the recorder writes
#: `data/course_plan_atlas.json` now (`mountnav.recorder.plan`).
PLAN_PATH = Path("data/course_plan_gen5.json")
EPISODES_ROOT = Path("data/episodes")

#: gen5 aliases. Per-episode directory layout is unchanged, so
#: `mountnav.perception_v2.record.read_observations/read_detections` open these
#: exactly as they open the hybrid ones.
OBS_ROOT = Path("data/observations_gen5")
DET_ROOT = Path("data/detections_gen5")

#: `EpisodeWriter` stamps this on a frame whose telemetry strip failed to
#: decode. Never a valid seq; never a map key.
SEQ_SENTINEL = -1
#: `strip.lua`: `seq = (seq + 1) % 65536`. A real seq therefore repeats on a
#: long enough episode, which `seq_index` refuses rather than silently drops.
SEQ_WRAP = 65536

#: **Imported, not redeclared** (2026-09-08). This module used to carry its own
#: `("clean", "dagger", "eval", "takeover")` while the recorder offered
#: `clean-optimal`, `clean-bad`, `dirty` and `optimal` - so `--section
#: clean-optimal`, the section the atlas round is built on, was a `SystemExit`
#: here. A dataset could have been recorded that this could not select.
#:
#: `SECTIONS_KNOWN` is deliberately the WIDE list (every section any plan row or
#: episode may carry), not the narrow atlas list: this is a *validator* for
#: `--section`, and gen5 reads the archived gen5 plan whose rows are historical.
#: Narrowing it would un-select data that already exists.
SECTIONS = SECTIONS_KNOWN


# --------------------------------------------------------------------------
# plan
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class PlanRow:
    course: str
    run_hint: str
    section: str
    kind: str
    mount: str = ""
    n_frames: int = 0
    compacted: bool = False
    policy: str = ""
    note: str = ""


def load_plan(path: Path = PLAN_PATH) -> list[PlanRow]:
    """The gen5 plan, in file order. Read-only: this never writes `path`."""
    path = Path(path)
    if not path.exists():
        raise SystemExit(f"no gen5 plan at {path}")
    rows = json.loads(path.read_text())
    return [PlanRow(course=r["course"], run_hint=r["run_hint"],
                    section=r.get("section", ""), kind=r.get("kind", ""),
                    mount=r.get("mount", ""), n_frames=int(r.get("n_frames", 0)),
                    compacted=bool(r.get("compacted", False)),
                    policy=r.get("policy", ""), note=r.get("note", ""))
            for r in rows]


def plan_courses(plan: list[PlanRow]) -> list[str]:
    """Course names in plan order, deduplicated."""
    seen: list[str] = []
    for r in plan:
        if r.course not in seen:
            seen.append(r.course)
    return seen


def resolve_course(name: str, plan: list[PlanRow]) -> str:
    """`wild` -> `wild_preserve_stalom`. A prefix or substring is accepted so
    the owner can type a short name between flights, but an ambiguous or
    unknown one is an error — never a silent empty selection, which is how a
    "nothing to do" run looks identical to a finished one."""
    courses = plan_courses(plan)
    if name in courses:
        return name
    hits = [c for c in courses if c.startswith(name)]
    if not hits:
        hits = [c for c in courses if name in c]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"unknown course {name!r}; plan has: {', '.join(courses)}")
    raise SystemExit(f"ambiguous course {name!r}: matches {', '.join(hits)}")


def _eval_row(name: str) -> PlanRow | None:
    """A PlanRow for an eval flight, from its name alone. `None` if the name
    does not parse, so a typo is refused rather than silently observed."""
    parsed = parse_run_hint(name)
    if parsed is None:
        return None
    return PlanRow(course=parsed.course_key, run_hint=name,
                   section=parsed.section, kind=parsed.section,
                   note="not in the plan: eval flight, row synthesised from the name")


def select_rows(plan: list[PlanRow], courses: list[str] | None = None,
                episodes: list[str] | None = None,
                sections: list[str] | None = None) -> list[PlanRow]:
    """Plan rows for the requested courses/episodes/sections.

    An explicitly named episode still has to be in the plan. That is the whole
    point: `--add-episodes` is what let 40.5% of gen4's training set in past
    the section filter, so there is no escape hatch here.

    **One exception, and only for named episodes: eval flights** (owner,
    2026-09-18). They are deliberately absent from the plan
    (`plan.PLAN_EXCLUDED`) because they measure a policy rather than being
    recordings the plan tracks - but their frames still have to be observed to
    produce detections. A row is synthesised from the name for those, and for
    nothing else: discovery by `--course`/`--section` still cannot reach them,
    and a non-eval name absent from the plan is still refused.
    """
    rows = plan
    if courses:
        wanted = {resolve_course(c, plan) for c in courses}
        rows = [r for r in rows if r.course in wanted]
    if sections:
        bad = sorted(set(sections) - set(SECTIONS))
        if bad:
            raise SystemExit(f"unknown section(s) {bad}; known: {list(SECTIONS)}")
        rows = [r for r in rows if r.section in set(sections)]
    if episodes:
        by_name = {r.run_hint: r for r in rows}
        missing = [e for e in episodes if e not in by_name]
        synthetic = {e: _eval_row(e) for e in missing if not plannable(e)}
        by_name.update({k: v for k, v in synthetic.items() if v is not None})
        missing = [e for e in missing if e not in by_name]
        if missing:
            in_plan = {r.run_hint for r in plan}
            why = ["not in the gen5 plan" if e not in in_plan
                   else "filtered out by --course/--section" for e in missing]
            raise SystemExit("refusing to process episodes outside the "
                             "selection:\n" + "\n".join(
                                 f"  {e}: {w}" for e, w in zip(missing, why)))
        rows = [by_name[e] for e in episodes]
    return rows


# --------------------------------------------------------------------------
# episode completeness
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Fingerprint:
    """What an episode's frames are, cheaply. Recorded into the observation
    store so a compaction or a trim (which rewrites `manifest.json` and
    `frames.bin`) invalidates the observations instead of leaving them silently
    misaligned — the same guard `mountnav.policy.frame_cache` keys on."""
    n_frames: int
    frame_bytes: int
    seq_first: int
    seq_last: int

    def as_dict(self) -> dict:
        return {"n_frames": self.n_frames, "frame_bytes": self.frame_bytes,
                "seq_first": self.seq_first, "seq_last": self.seq_last}


def read_seqs(ep_dir: Path) -> list[int]:
    """Every tick's `seq`, in frame order. `ticks.jsonl` is append-durable, so
    a partial line at the end of a recording in flight is dropped rather than
    raising."""
    out: list[int] = []
    with (Path(ep_dir) / "ticks.jsonl").open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(int(json.loads(line)["seq"]))
            except (ValueError, KeyError):
                break                    # torn tail of a live recording
    return out


def fingerprint(ep_dir: Path) -> Fingerprint | None:
    """`None` when the episode is not finished or not internally consistent.

    `manifest.json` exists only after `EpisodeWriter.close()`, so its absence
    means "still recording" and the episode is skipped rather than half-read.
    """
    d = Path(ep_dir)
    man_p, frames_p, ticks_p = (d / "manifest.json", d / "frames.bin",
                                d / "ticks.jsonl")
    if not (man_p.exists() and frames_p.exists() and ticks_p.exists()):
        return None
    try:
        man = json.loads(man_p.read_text())
        n = int(man["n_frames"])
        h, w, c = man["frame_shape"]
    except (ValueError, KeyError, TypeError):
        return None                      # manifest itself still being written
    size = frames_p.stat().st_size
    if n <= 0 or size != n * int(h) * int(w) * int(c):
        return None                      # short/torn frames.bin
    seqs = read_seqs(d)
    if len(seqs) < n:
        return None                      # ticks lagging frames
    return Fingerprint(n_frames=n, frame_bytes=size,
                       seq_first=seqs[0], seq_last=seqs[n - 1])


# --------------------------------------------------------------------------
# the seq index
# --------------------------------------------------------------------------
def write_index(out_dir: Path, frame_idx: list[int], seqs: list[int],
                game_times: list[float | None] | None = None) -> Path:
    """Row order -> (`frame_idx`, `seq`, `game_time`) for one episode.

    `game_time` is the join key (docs/RECORDER_FREEZE.md section 1); `seq` stays
    as the diagnostic it is. Optional so an index written before 2026-09-10,
    which lacks it, is still read - `emit_gen5` derives it from the episode's
    ticks in that case.

    Written as a sidecar rather than as extra keys on `observations.jsonl` so
    that `read_observations` keeps reading these directories unchanged.
    """
    p = Path(out_dir) / "index.json"
    sentinel = [i for i, s in zip(frame_idx, seqs) if s == SEQ_SENTINEL]
    p.write_text(json.dumps({
        "n_rows": len(frame_idx),
        "frame_idx": list(map(int, frame_idx)),
        "seq": list(map(int, seqs)),
        "sentinel_frames": sentinel,
        "n_sentinel": len(sentinel),
        **({"game_time": list(game_times)} if game_times is not None else {}),
    }))
    return p


def read_index(out_dir: Path) -> dict:
    return json.loads((Path(out_dir) / "index.json").read_text())


def seq_index(index: dict) -> dict[int, int]:
    """`seq -> row`, sentinels excluded.

    Raises on a repeated real seq (seq wraps at 65536) instead of letting the
    later row win. A silent overwrite here is the positional-misalignment bug
    in a different costume, and it has already cost this project real data.
    """
    out: dict[int, int] = {}
    for row, s in enumerate(index["seq"]):
        if s == SEQ_SENTINEL:
            continue
        if s in out:
            raise ValueError(
                f"seq {s} appears at rows {out[s]} and {row}: the counter "
                f"wrapped ({SEQ_WRAP}) inside this episode, so seq is not a "
                f"key here. Join on frame_idx for this episode.")
        out[s] = row
    return out


def frame_index(index: dict) -> dict[int, int]:
    """`frame_idx -> row`. Always total and always unique — the fallback join
    for an episode whose seq wrapped, and the only join for sentinel rows."""
    return {int(f): row for row, f in enumerate(index["frame_idx"])}


# --------------------------------------------------------------------------
# store state
# --------------------------------------------------------------------------
#: `done` = usable. `partial` = present but truncated/inconsistent, redo it.
#: `stale` = the episode changed under it (compaction), redo it.
#: `missing` = never run.
DONE, PARTIAL, STALE, MISSING = "done", "partial", "stale", "missing"


def _lines(path: Path) -> int:
    n = 0
    with path.open("rb") as f:
        for _ in f:
            n += 1
    return n


def obs_state(out_dir: Path, fp: Fingerprint | None) -> str:
    """Is this observation directory complete, and does it still match the
    episode? `meta.json` is written last, so its absence alone means the run
    died mid-episode; the size checks catch a meta that landed on a short
    `grids.f32`."""
    d = Path(out_dir)
    if not d.exists() or not (d / "meta.json").exists():
        return MISSING if not d.exists() else PARTIAL
    try:
        meta = json.loads((d / "meta.json").read_text())
        grids = json.loads((d / "grids.json").read_text())
        idx = read_index(d)
    except (OSError, ValueError):
        return PARTIAL
    n_rows, gh, gw = grids["n_rows"], grids["gh"], grids["gw"]
    if (d / "grids.f32").stat().st_size != n_rows * gh * gw * 4:
        return PARTIAL
    if _lines(d / "observations.jsonl") != int(meta.get("frames", -1)):
        return PARTIAL
    if idx["n_rows"] != int(meta.get("frames", -1)):
        return PARTIAL
    if fp is None:
        return DONE                     # episode gone; nothing to check against
    if meta.get("source") != fp.as_dict():
        return STALE                    # compacted/trimmed under it
    if int(meta.get("frames", -1)) != fp.n_frames:
        # same episode, fewer rows: a --limit benchmark run, or a kill that
        # landed meta.json anyway. Never counted as done.
        return PARTIAL
    return DONE


def det_state(out_dir: Path, obs_dir: Path) -> str:
    """`emitted.json` is this stage's done-marker, holding the row count and
    the observation identity the rows came from. `detections.jsonl` alone is
    not proof: it is written in one streaming pass and a kill leaves a
    truncated file that reads back fine."""
    d = Path(out_dir)
    if not d.exists() or not (d / "emitted.json").exists():
        return MISSING if not d.exists() else PARTIAL
    try:
        done = json.loads((d / "emitted.json").read_text())
    except (OSError, ValueError):
        return PARTIAL
    det = d / "detections.jsonl"
    if not det.exists() or _lines(det) != int(done.get("n_rows", -1)):
        return PARTIAL
    obs_meta = Path(obs_dir) / "meta.json"
    if not obs_meta.exists():
        return STALE                    # observations went away or were redone
    try:
        src = json.loads(obs_meta.read_text()).get("source")
    except (OSError, ValueError):
        return STALE
    return DONE if done.get("source") == src else STALE


# --------------------------------------------------------------------------
# status
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class EpisodeStatus:
    row: PlanRow
    present: bool          # directory exists at all
    complete: bool         # manifest.json present and consistent
    obs: str
    det: str

    @property
    def outstanding(self) -> bool:
        return self.complete and not (self.obs == DONE and self.det == DONE)


def episode_status(row: PlanRow, episodes_root: Path, obs_root: Path,
                   det_root: Path) -> EpisodeStatus:
    ep = Path(episodes_root) / row.run_hint
    fp = fingerprint(ep) if ep.is_dir() else None
    o = obs_state(Path(obs_root) / row.run_hint, fp)
    return EpisodeStatus(
        row=row, present=ep.is_dir(), complete=fp is not None, obs=o,
        det=det_state(Path(det_root) / row.run_hint,
                      Path(obs_root) / row.run_hint))


def status_report(rows: list[PlanRow], episodes_root: Path = EPISODES_ROOT,
                  obs_root: Path = OBS_ROOT, det_root: Path = DET_ROOT,
                  detail: bool = False) -> list[str]:
    """The owner's progress view while recording: per course, how many
    episodes the plan wants, how many have landed, how many are finished
    recording, how many are observed, emitted, and still outstanding."""
    per: dict[str, list[EpisodeStatus]] = {}
    for r in rows:
        per.setdefault(r.course, []).append(
            episode_status(r, episodes_root, obs_root, det_root))

    width = max([len(c) for c in per] + [6])
    out = [f"{'course':<{width}}  plan  disk  rec  obs  emit  todo",
           "-" * (width + 32)]
    tot = [0, 0, 0, 0, 0, 0]
    for course in per:
        st = per[course]
        cells = [len(st),
                 sum(1 for s in st if s.present),
                 sum(1 for s in st if s.complete),
                 sum(1 for s in st if s.obs == DONE),
                 sum(1 for s in st if s.det == DONE),
                 sum(1 for s in st if s.outstanding)]
        tot = [a + b for a, b in zip(tot, cells)]
        out.append(f"{course:<{width}}  " + "  ".join(
            f"{v:>{len(h)}}" for v, h in zip(cells, ("plan", "disk", "rec",
                                                     "obs", "emit", "todo"))))
    out.append("-" * (width + 32))
    out.append(f"{'TOTAL':<{width}}  " + "  ".join(
        f"{v:>{len(h)}}" for v, h in zip(tot, ("plan", "disk", "rec", "obs",
                                               "emit", "todo"))))

    stalled = [s for st in per.values() for s in st
               if s.obs in (PARTIAL, STALE) or s.det in (PARTIAL, STALE)]
    if stalled:
        out.append("")
        out.append("needs redo (partial or stale — will be redone automatically):")
        for s in stalled:
            out.append(f"  {s.row.run_hint:<40} obs={s.obs} emit={s.det}")

    recording = [s for st in per.values() for s in st
                 if s.present and not s.complete]
    if recording:
        out.append("")
        out.append("in flight (no manifest.json yet — skipped, not half-read):")
        for s in recording:
            out.append(f"  {s.row.run_hint}")

    if detail:
        out.append("")
        for course in per:
            out.append(course)
            for s in per[course]:
                mark = "-" if not s.present else ("R" if not s.complete else " ")
                out.append(f"  {mark} {s.row.run_hint:<40} "
                           f"{s.row.section:<9} obs={s.obs:<7} emit={s.det}")
    return out


def add_selection_args(ap) -> None:
    """The one selection vocabulary, shared by both gen5 scripts."""
    ap.add_argument("--course", action="append", default=[], metavar="NAME",
                    help="process only this course (prefix ok: `wild`). "
                         "Repeatable. Resolved through the gen5 plan.")
    ap.add_argument("--section", action="append", default=[], metavar="NAME",
                    choices=SECTIONS,
                    help="restrict to a plan section. Repeatable.")
    ap.add_argument("--episodes", nargs="*", default=None, metavar="NAME",
                    help="explicit episode names. They must still appear in "
                         "the plan and survive --course/--section — there is "
                         "no flag here that adds an episode past the filter.")
    ap.add_argument("--plan", type=Path, default=PLAN_PATH,
                    help="read-only; gen5 never writes it")
    ap.add_argument("--episodes-root", type=Path, default=EPISODES_ROOT)
    ap.add_argument("--status", action="store_true",
                    help="report what is present/observed/emitted/outstanding "
                         "per course and exit")
    ap.add_argument("--detail", action="store_true",
                    help="with --status, list every episode")


def cpu_default(cap: int = 8) -> int:
    return max(1, min(cap, (os.cpu_count() or 2) - 1))
