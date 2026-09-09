#!/usr/bin/env python3
"""One-shot repository report for the commit agent.

WHY THIS EXISTS
---------------
`commit-preparer` used to rediscover the repository on every spawn: status,
then the staged diff, then the unstaged diff, then what was untracked, then how
big the untracked things were, then whether .gitignore already covered them.
That is a fixed report, not judgement, and it cost most of the agent's round
before it had made a single decision.

This prints all of it in one call. The agent's brief becomes "run this, stage
from it, write the message" -- the tokens go to choosing what belongs in the
commit rather than to finding out what changed.

WHAT IT DELIBERATELY DOES NOT DO
--------------------------------
It never stages, never commits, never writes anything. It does not run the test
suite either: the suite is ~90s and belongs in a background task the agent
launches first, so it is finishing while the agent reads this.

Untracked entries are summarised per top-level directory with a byte total,
because the failure this guards against is size, not count -- 25 MB of PNGs
once reached history through a single directory add, and a plain file list
would not have shown it.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

#: Anything at or above this in a single untracked group gets a loud line.
LOUD_BYTES = 1 * 1024 * 1024


def git(*args: str) -> str:
    return subprocess.run(("git", *args), capture_output=True, text=True,
                          check=False).stdout.rstrip("\n")


def git_z(*args: str) -> list[str]:
    """NUL-separated output. Git C-quotes any path with non-ASCII bytes in its
    normal output, and this repo's untracked set is mostly Cyrillic filenames --
    a quoted name is not a real path, so `Path(name).stat()` reported 0 bytes
    for every one of them."""
    out = subprocess.run(("git", *args), capture_output=True, check=False).stdout
    return [b.decode("utf-8", "surrogateescape")
            for b in out.split(b"\0") if b]


def section(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 68 - len(title)))


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


def tree_size(p: Path) -> int:
    if p.is_file():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    total = 0
    for f in p.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            continue
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--diff-lines", type=int, default=0,
                    help="also print the first N lines of the staged diff "
                         "(0 = stat only, the default)")
    args = ap.parse_args()

    print(f"branch: {git('rev-parse', '--abbrev-ref', 'HEAD')}   "
          f"upstream: {git('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}') or '(none)'}")
    ahead = git("rev-list", "--count", "--left-right", "@{u}...HEAD")
    if ahead:
        behind, forward = (ahead.split() + ["?", "?"])[:2]
        print(f"behind upstream: {behind}   ahead of upstream: {forward}")

    section("recent commits")
    print(git("log", "--oneline", "-8"))

    section("staged (git diff --cached --stat)")
    staged = git("diff", "--cached", "--stat")
    print(staged or "  (nothing staged)")

    section("modified but not staged")
    print(git("diff", "--stat") or "  (none)")

    section("untracked, grouped by top level, with size")
    untracked = git_z("ls-files", "-z", "--others", "--exclude-standard",
                      "--directory")
    groups: dict[str, list[str]] = defaultdict(list)
    for entry in untracked:
        top = entry.split("/", 1)[0] if "/" in entry else "(repo root)"
        groups[top].append(entry)
    if not groups:
        print("  (none)")
    for top in sorted(groups):
        entries = groups[top]
        size = sum(tree_size(Path(e)) for e in entries)
        loud = "  <-- LARGE, do not stage without checking .gitignore" \
            if size >= LOUD_BYTES else ""
        print(f"  {top:<28} {len(entries):>4} entr{'y' if len(entries) == 1 else 'ies'}  "
              f"{human(size):>9}{loud}")
        for e in sorted(entries)[:6]:
            print(f"      {e}")
        if len(entries) > 6:
            print(f"      ... and {len(entries) - 6} more")

    if args.diff_lines and staged:
        section(f"staged diff (first {args.diff_lines} lines)")
        body = git("diff", "--cached").splitlines()
        print("\n".join(body[:args.diff_lines]))
        if len(body) > args.diff_lines:
            print(f"... {len(body) - args.diff_lines} more lines")

    section("reminders")
    print("  never `git add -A` / `git add .` — a PreToolUse hook blocks them")
    print("  no Co-Authored-By / Claude-Session trailer")
    print("  stage, write the message to a file, report — do not commit or push")
    return 0


if __name__ == "__main__":
    sys.exit(main())
