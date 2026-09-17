#!/usr/bin/env python3
"""Cross-check every recorded episode against the plan, its manifest and itself.

WHY THIS EXISTS
---------------
On 2026-09-09 seven of 21 atlas episodes disagreed with their own run name --
three keyed a course by a first word another course also claimed, one had a
name saying `reverse` over a manifest saying `default`, two carried a course
spelling the manifest did not share. Every one was written by the recorder, so
nothing downstream would have noticed; they were found by hand.

This is that check, run over everything rather than over what someone thought
to look at. Three groups:

  registry   name <-> plan row <-> manifest agreement, orphans both ways,
             unresolved course-key collisions, numbering holes
  integrity  frames.bin length against n_frames, tick count, telemetry decode
             rate, and the join anchor's monotonicity (docs/RECORDER_FREEZE.md
             section 1: `game_time`, never `seq`)
  coverage   which course+mode pairs exist, so a missing half is visible

Reports. Decides nothing, renames nothing, writes nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

from mountnav.recorder import plan as P

FRAME_BYTES = None      # derived per episode from manifest frame_shape


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def read_manifest(d: Path) -> dict:
    f = d / "manifest.json"
    return json.loads(f.read_text()) if f.exists() else {}


def tick_stats(d: Path) -> dict:
    """game_time monotonicity, decode failures, seq wraps. One pass, no frames."""
    f = d / "ticks.jsonl"
    if not f.exists():
        return {}
    n = decode_fail = gt_back = gt_dup = seq_wraps = 0
    prev_gt = prev_seq = None
    gt_min = gt_max = None
    for line in f.read_text().splitlines():
        if not line.strip():
            continue
        try:
            t = json.loads(line)
        except ValueError:
            decode_fail += 1
            continue
        n += 1
        telem = t.get("telem") or {}
        seq = telem.get("seq", t.get("seq"))
        gt = telem.get("game_time", t.get("game_time"))
        if seq == -1:
            decode_fail += 1
        if seq is not None and prev_seq is not None and seq < prev_seq and seq != -1:
            seq_wraps += 1
        if seq != -1:
            prev_seq = seq
        if gt is not None:
            if prev_gt is not None:
                if gt < prev_gt:
                    gt_back += 1
                elif gt == prev_gt:
                    gt_dup += 1
            prev_gt = gt
            gt_min = gt if gt_min is None else min(gt_min, gt)
            gt_max = gt if gt_max is None else max(gt_max, gt)
    return {"n_ticks": n, "decode_fail": decode_fail, "gt_back": gt_back,
            "gt_dup": gt_dup, "seq_wraps": seq_wraps,
            "gt_span_s": (gt_max - gt_min) / 1000.0 if gt_min is not None else None}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--plan", type=Path, default=Path("data/course_plan_atlas.json"))
    ap.add_argument("--prefix", default=P.RUN_GENERATION + "_",
                    help="only audit episodes starting with this (default: the "
                         "current generation; pass '' for everything)")
    ap.add_argument("--skip-ticks", action="store_true")
    args = ap.parse_args()

    log("START audit-episodes")
    rows = json.loads(args.plan.read_text()) if args.plan.exists() else []
    by_hint = {r["run_hint"]: r for r in rows}
    courses = sorted({r["course"] for r in rows if r.get("course")})

    dirs = sorted(p for p in args.episodes_root.iterdir()
                  if p.is_dir() and p.name.startswith(args.prefix))
    log(f"  {len(dirs)} episodes matching {args.prefix!r}, "
        f"{len(rows)} plan rows, {len(courses)} distinct courses")

    conflicts: list[str] = []
    coverage: dict[tuple[str, str], list[str]] = defaultdict(list)
    numbering: dict[tuple[str, str, str], list[int]] = defaultdict(list)

    # -- unresolved collisions ----------------------------------------------
    for key, cs in P.course_key_collisions(courses).items():
        resolved = {c: P.course_key(c, courses) for c in cs}
        if len(set(resolved.values())) != len(cs):
            conflicts.append(f"[collision] {key!r} claimed by {cs} and NOT "
                             f"resolved: {resolved}")

    print()
    print(f"  {'episode':<34}{'course':<24}{'mode':<9}{'sect':<14}{'ticks':>7}"
          f"{'gt_back':>8}{'nodecode':>9}{'wraps':>6}")
    print("  " + "-" * 112)

    for d in dirs:
        name = d.name
        man = read_manifest(d)
        row = by_hint.get(name)
        parsed = P.parse_run_hint(name)
        probs: list[str] = []

        if parsed is None:
            probs.append("name does not parse back")
        # An eval flight is deliberately absent from the plan
        # (`plan.PLAN_EXCLUDED`): it measures a policy, it is not a recording
        # the plan tracks. Having a row is the finding, not lacking one.
        is_eval = not P.plannable(name)
        if row is None and not is_eval:
            probs.append("no plan row")
        if row is not None and is_eval:
            probs.append("eval flight registered in the plan - remove the row")
        if not man:
            probs.append("no manifest.json")

        if parsed and row:
            if parsed.mode != row.get("mode"):
                probs.append(f"name mode {parsed.mode!r} != row {row.get('mode')!r}")
            if row.get("course"):
                want = P.course_key(row["course"], courses)
                if parsed.course_key != want:
                    probs.append(f"name key {parsed.course_key!r} != "
                                 f"{row['course']!r} -> {want!r}")
            if parsed.section != row.get("section"):
                probs.append(f"name section {parsed.section!r} != "
                             f"row {row.get('section')!r}")
        if parsed and man:
            if man.get("mode") and man["mode"] != parsed.mode:
                probs.append(f"manifest mode {man['mode']!r} != name {parsed.mode!r}")
            if man.get("section") and man["section"] != parsed.section:
                probs.append(f"manifest section {man['section']!r} != "
                             f"name {parsed.section!r}")
        if row and man and man.get("course") and man["course"] != row.get("course"):
            probs.append(f"manifest course {man['course']!r} != "
                         f"row {row.get('course')!r}")

        # -- integrity -------------------------------------------------------
        shape = man.get("frame_shape")
        n_frames = man.get("n_frames")
        fb = d / "frames.bin"
        if shape and n_frames is not None and fb.exists():
            expect = int(n_frames) * shape[0] * shape[1] * shape[2]
            actual = fb.stat().st_size
            if actual != expect:
                probs.append(f"frames.bin is {actual} bytes, manifest implies "
                             f"{expect} ({n_frames} x {shape}) - "
                             f"{'short' if actual < expect else 'long'} by "
                             f"{abs(actual - expect)}")

        st = {} if args.skip_ticks else tick_stats(d)
        if st:
            if st["gt_back"]:
                probs.append(f"game_time goes BACKWARDS {st['gt_back']}x - the "
                             f"join anchor is not monotonic in this episode")
            if st["gt_dup"]:
                probs.append(f"game_time has {st['gt_dup']} duplicate values - "
                             f"a join on it is ambiguous")
            if n_frames is not None and st["n_ticks"] < n_frames:
                probs.append(f"{st['n_ticks']} ticks < {n_frames} frames")

        print(f"  {name:<34}{str(man.get('course', '?')):<24}"
              f"{str(man.get('mode', '?')):<9}{str(man.get('section', '?')):<14}"
              f"{st.get('n_ticks', '-'):>7}{st.get('gt_back', '-'):>8}"
              f"{st.get('decode_fail', '-'):>9}{st.get('seq_wraps', '-'):>6}")
        for p in probs:
            print(f"       ^ {p}")
            conflicts.append(f"[{name}] {p}")

        if parsed:
            coverage[(parsed.course_key, parsed.section)].append(parsed.mode)
            # Eval flights are not plan-managed (plan.PLAN_EXCLUDED): they are
            # numbered in one global sequence across every course, so a hole in
            # a course's eval numbers is the normal state, not a finding.
            if parsed.section != "eval":
                numbering[(parsed.course_key, parsed.mode, parsed.section)].append(parsed.n)

    # -- orphan plan rows ----------------------------------------------------
    on_disk = {d.name for d in dirs}
    for h in sorted(by_hint):
        if h.startswith(args.prefix) and h not in on_disk:
            conflicts.append(f"[orphan] plan row {h!r} has no directory")

    # -- numbering holes -----------------------------------------------------
    for (key, mode, sect), ns in sorted(numbering.items()):
        ns = sorted(ns)
        if ns != list(range(1, len(ns) + 1)):
            conflicts.append(f"[numbering] {key}/{mode}/{sect} has runs {ns}, "
                             f"expected 1..{len(ns)}")

    print()
    print("  coverage by course and section")
    print("  " + "-" * 60)
    for (key, sect), modes in sorted(coverage.items()):
        missing = [m for m in ("default", "reverse") if m not in modes]
        note = f"   MISSING: {', '.join(missing)}" if missing else ""
        print(f"  {key:<18}{sect:<16}{', '.join(sorted(set(modes))):<22}{note}")

    print()
    if conflicts:
        log(f"{len(conflicts)} CONFLICTS")
        for c in conflicts:
            print(f"  {c}")
    else:
        log("no conflicts: every episode agrees with its plan row and its manifest")
    code = 1 if conflicts else 0
    log(f"DONE audit-episodes exit={code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
