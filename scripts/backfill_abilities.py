#!/usr/bin/env python3
"""Recover ability labels that live recording dropped into the sidecar.

Until 2026-08-26 `live_chunked.py` hardcoded `ability="none"` on both the
policy and the human `Action`, so every live/takeover recording carries the
presses ONLY in `policy.jsonl` as `ability_presses` — raw display key names.
Training reads `Action.ability` from `ticks.jsonl`, so those flights
contributed **45,394 human in-race ticks with the ability field zeroed**:
exactly the flights where speed management matters most, and the ones an
ability head would need.

Both files key on `seq`, so the labels are recoverable exactly.

    .venv/bin/python -u scripts/backfill_abilities.py --all --dry-run
    .venv/bin/python -u scripts/backfill_abilities.py ev4_pass_wild

Rewrites `ticks.jsonl` in place (after a `.bak`), touching only the
`action.ability` field of ticks whose seq recorded a press.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from mountnav.policy.live_chunked import _ability_name


def backfill(ep: Path, dry_run: bool) -> dict:
    ticks_p, pol_p = ep / "ticks.jsonl", ep / "policy.jsonl"
    if not (ticks_p.exists() and pol_p.exists()):
        return {"skipped": "no policy.jsonl"}

    by_seq: dict[int, str] = {}
    for line in pol_p.open():
        r = json.loads(line)
        name = _ability_name(r.get("ability_presses") or {})
        if name != "none" and r.get("seq") is not None:
            by_seq[int(r["seq"])] = name
    if not by_seq:
        return {"presses": 0, "written": 0}

    rows, written, already = [], 0, 0
    for line in ticks_p.open():
        r = json.loads(line)
        name = by_seq.get(int(r.get("seq", -1)))
        act = r.get("action")
        if name and isinstance(act, dict):
            if act.get("ability") not in (None, "none"):
                already += 1
            else:
                act["ability"] = name
                written += 1
        rows.append(r)

    if not dry_run and written:
        shutil.copy2(ticks_p, ticks_p.with_suffix(".jsonl.bak"))
        with ticks_p.open("w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    return {"presses": len(by_seq), "written": written, "already": already}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--all", action="store_true",
                    help="every episode carrying a policy.jsonl")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    names = list(args.episodes)
    if args.all:
        names += sorted(p.name for p in args.episodes_root.iterdir()
                        if (p / "policy.jsonl").exists())
    if not names:
        raise SystemExit("no episodes given")

    tot_p = tot_w = 0
    for name in sorted(set(names)):
        info = backfill(args.episodes_root / name, args.dry_run)
        if "skipped" in info:
            continue
        if info["presses"]:
            tot_p += info["presses"]
            tot_w += info["written"]
            print(f"  {name:36s} {info['presses']:4d} presses -> "
                  f"{info['written']:4d} ticks labelled"
                  + (f"  ({info['already']} already had one)" if info.get("already") else "")
                  + ("  [dry run]" if args.dry_run else ""))
    print(f"\n{tot_p} presses, {tot_w} ticks"
          + (" would be labelled [dry run]" if args.dry_run else " labelled"))


if __name__ == "__main__":
    main()
