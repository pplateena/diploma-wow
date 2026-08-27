#!/usr/bin/env python3
"""Reconcile data/course_plan.json with what is actually in data/episodes/.

`course_plan.json` is the registry: the one place that knows what an episode
IS, so no tool has to re-derive it from a directory name. This fills in the
fields that can be read off disk and leaves everything hand-edited alone.

    .venv/bin/python scripts/sync_plan.py --dry-run
    .venv/bin/python scripts/sync_plan.py

What it sets, per episode:

    kind       demo | dagger | eval        (see plan.KINDS)
    compacted  whether frames outside takeover runs were discarded
    policy     the checkpoint flown, from the manifest
    n_frames   from the manifest

`kind` is inferred once and then respected: an entry that already names a kind
is never overwritten, because the file is hand-edited too and a guess must not
beat a decision. Everything else is refreshed from the manifest each run.

## Why kind matters

The three kinds need different treatment and must never be pooled:

- **demo** - every frame is training data; must never be compacted
- **dagger** - only human-sourced chunks train; compaction is free
- **eval** - a measurement; compaction is LOSSY, because it discards the
  pixels of policy-driven frames and detection state on those frames can
  never be recomputed (learned the hard way, 2026-08-24)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from mountnav.recorder.plan import (
    SECTIONS, DEFAULT_EPISODES_ROOT, DEFAULT_PLAN_PATH, PlanEntry, load_plan, save_plan,
)


def infer_kind(name: str, manifest: dict, ticks_sources: set[str]) -> str:
    """A demonstration is entirely human; a policy flight is mixed. The name
    is only a tiebreak - the tick sources are the evidence."""
    if manifest.get("policy_kind") or manifest.get("steering") == "policy":
        return "eval" if name.startswith(("eval", "live", "test")) else "dagger"
    if ticks_sources == {"human"}:
        return "demo"
    if "human" in ticks_sources and len(ticks_sources) > 1:
        return "eval" if name.startswith(("eval", "live", "test")) else "dagger"
    return "unknown"


def scan(root: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for d in sorted(root.iterdir()):
        mf = d / "manifest.json"
        if not d.is_dir() or not mf.exists():
            continue
        try:
            m = json.loads(mf.read_text())
        except json.JSONDecodeError:
            continue
        srcs: set[str] = set()
        tf = d / "ticks.jsonl"
        if tf.exists():
            with tf.open() as f:
                for i, line in enumerate(f):
                    if i > 4000:
                        break
                    try:
                        srcs.add(json.loads(line)["action"]["source"])
                    except Exception:
                        pass
        out[d.name] = {
            "kind": infer_kind(d.name, m, srcs),
            "compacted": "compacted_from" in m,
            "policy": Path(str(m.get("weights", ""))).stem if m.get("weights") else "",
            "n_frames": int(m.get("n_frames", 0)),
            "course": m.get("course") or "",
            "mount": m.get("mount") or "",
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--episodes-root", type=Path, default=DEFAULT_EPISODES_ROOT)
    ap.add_argument("--plan", type=Path, default=DEFAULT_PLAN_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    found = scan(args.episodes_root)
    plan = load_plan(args.plan)
    by_hint = {e.run_hint: e for e in plan}

    updated, added = [], []
    for name, info in found.items():
        old = by_hint.get(name)
        kind = old.kind if (old and old.kind != "unknown") else info["kind"]
        new = PlanEntry(
            course=(old.course if old and old.course else info["course"]) or "unknown",
            mount=(old.mount if old and old.mount else info["mount"]) or "unknown",
            run_hint=name,
            # section is the pool `--sections` selects on, NOT the kind.
            # "takeover" was briefly used here and was wrong (2026-08-24).
            section=old.section if old else (kind if kind in SECTIONS else "manual"),
            kind=kind, compacted=info["compacted"],
            policy=(old.policy if old and old.policy else info["policy"]),
            n_frames=info["n_frames"],
            note=old.note if old else "",
        )
        if old is None:
            added.append(new)
        elif new != old:
            updated.append((old, new))
        by_hint[name] = new

    for e in plan:
        by_hint.setdefault(e.run_hint, e)

    print(f"episodes on disk: {len(found)}   plan entries: {len(plan)}")
    for e in added:
        print(f"  + {e.run_hint:32s} {e.label()}")
    for old, new in updated:
        diffs = [f"{f}: {getattr(old, f)!r} -> {getattr(new, f)!r}"
                 for f in ("kind", "compacted", "policy", "n_frames")
                 if getattr(old, f) != getattr(new, f)]
        if diffs:
            print(f"  ~ {new.run_hint:32s} " + "; ".join(diffs))
    missing = [e for e in plan if e.run_hint not in found and e.run_hint]
    for e in missing:
        print(f"  ! {e.run_hint:32s} in the plan but not on disk (left alone)")

    if args.dry_run:
        print("\n[dry run] nothing written")
        return
    ordered = sorted(by_hint.values(), key=lambda e: (e.kind, e.run_hint))
    save_plan(ordered, args.plan)
    print(f"\nwrote {len(ordered)} entries -> {args.plan}")


if __name__ == "__main__":
    main()
