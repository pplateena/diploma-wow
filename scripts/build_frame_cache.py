#!/usr/bin/env python3
"""Build the pre-resized frame cache (see mountnav.policy.frame_cache).

    .venv/bin/python scripts/build_frame_cache.py run21 run22 ...
    .venv/bin/python scripts/build_frame_cache.py --all-clean
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from mountnav.policy.dataset import DEFAULT_INPUT_HW
from mountnav.policy.frame_cache import (
    DEFAULT_CACHE_ROOT, build, cache_paths, load_frame_cache,
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--all-clean", action="store_true",
                    help="every `clean`-section episode in data/course_plan.json")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--course-plan", type=Path, default=Path("data/course_plan.json"))
    ap.add_argument("--input-hw", type=int, nargs=2, default=list(DEFAULT_INPUT_HW))
    ap.add_argument("--root", type=Path, default=DEFAULT_CACHE_ROOT)
    ap.add_argument("--force", action="store_true", help="rebuild even if current")
    args = ap.parse_args()

    names = list(args.episodes)
    if args.all_clean:
        plan = json.loads(args.course_plan.read_text())
        names += [e["run_hint"] for e in plan
                  if e.get("section") == "clean"
                  and (args.episodes_root / e["run_hint"]).is_dir()]
    names = sorted(set(names), key=lambda r: (len(r), r))
    if not names:
        raise SystemExit("no episodes selected")

    hw = tuple(args.input_hw)
    total_src = total_dst = 0
    for name in names:
        d = args.episodes_root / name
        if not d.is_dir():
            print(f"{name}: no such episode, skipping")
            continue
        if not args.force and load_frame_cache(d, hw, args.root) is not None:
            print(f"{name}: already current, skipping")
            continue
        n, dt = build(d, hw, args.root)
        npy, _ = cache_paths(name, hw, args.root)
        src = (d / "frames.bin").stat().st_size
        dst = npy.stat().st_size
        total_src += src
        total_dst += dst
        print(f"{name}: {n} frames  {src/1e9:.1f} GB -> {dst/1e9:.2f} GB "
              f"({src/max(dst,1):.0f}x)  in {dt:.1f}s")
    if total_dst:
        print(f"\ntotal: {total_src/1e9:.0f} GB -> {total_dst/1e9:.1f} GB "
              f"({total_src/total_dst:.0f}x less to read per epoch)")


if __name__ == "__main__":
    main()
