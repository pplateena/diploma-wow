#!/usr/bin/env python3
"""Claude Code status line.

Two things are always visible, because both have cost this project real work:

**Where the session was launched.** That determines which CLAUDE.md files load
and which files are reachable. The launch dir is rendered relative to the repo
root and marked [ROOT] when they are the same, so a session started from a
subfolder is obvious at a glance.

**How much context is left.** `/context` shows the full breakdown but only when
asked, and by the time someone thinks to ask, the answer is usually "not much".
A round here routinely runs long enough to compact mid-analysis, and a
compaction in the middle of a measurement is how numbers get re-derived wrong.
The bar makes the budget ambient instead of on-demand.

The staged/modified counts are here for the same reason: `git add -A` is
forbidden in this repo, so staging is deliberate and path-by-path, and a commit
prepared by an agent sits staged awaiting review. Seeing `+22 ~5` means the
review step has not happened yet.

**Which tree this is.** This repository is checked out twice -- the development
tree (`diploma-wow`, branch `main`) and this academic worktree
(`diploma-docs`, branch `docs-infra`), which carries a deliberately different
`CLAUDE.md` and `.claude/`. Editing the wrong one is the easy mistake, so the
line opens with a standing `ACADEMIC` tag on top of the repo-root name.

Input is the statusLine JSON on stdin; see
https://code.claude.com/docs/en/statusline for every field. Everything is read
defensively — a missing key drops its segment rather than killing the line,
because a status line that throws leaves no visible trace of why.
"""
import json
import subprocess
import sys
from pathlib import Path

D = "\033[2m"      # dim
B = "\033[1m"      # bold
Y = "\033[33m"
G = "\033[32m"
R = "\033[31m"
C = "\033[36m"
X = "\033[0m"      # reset

BAR_WIDTH = 10
#: Context fill at which the bar turns yellow, then red. Red is deliberately
#: below the auto-compact threshold: the useful moment to notice is while there
#: is still room to finish the current measurement, not once compaction is
#: already queued.
CTX_WARN, CTX_HOT = 60, 80
#: Rate-limit windows are only worth screen space once they are half spent.
LIMIT_FLOOR = 50


def dig(d, *keys):
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def git(cwd, *args, strip=True):
    """`strip=False` for `--porcelain`: its first column is a SPACE for a
    worktree-only change, and a plain `.strip()` eats it off the first line,
    promoting that one file to "staged". Only the trailing newline may go."""
    try:
        out = subprocess.run(["git", "-C", cwd, *args],
                             capture_output=True, text=True, timeout=2)
        if out.returncode != 0:
            return ""
        return out.stdout.strip() if strip else out.stdout.rstrip("\n")
    except Exception:
        return ""


def human(n):
    """15500 -> 15k, 1000000 -> 1m. Token counts, not byte sizes."""
    if not isinstance(n, (int, float)):
        return "?"
    n = int(n)
    if n >= 1_000_000:
        s = f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"{s}m"
    if n >= 1_000:
        return f"{n // 1000}k"
    return str(n)


def context_segment(data):
    """`▓▓░░░░░░░░ 18% 180k/1m` — the bar, the percentage, the raw numbers.

    The percentage comes from `used_percentage` when the client supplies it
    rather than being recomputed, so this never disagrees with `/context`.
    """
    cw = data.get("context_window")
    if not isinstance(cw, dict):
        return None
    pct = cw.get("used_percentage")
    used, size = cw.get("total_input_tokens"), cw.get("context_window_size")
    if not isinstance(pct, (int, float)):
        if not (isinstance(used, (int, float)) and isinstance(size, (int, float)) and size):
            return None
        pct = 100.0 * used / size
    pct = max(0.0, min(100.0, float(pct)))

    col = R if pct >= CTX_HOT else (Y if pct >= CTX_WARN else G)
    filled = int(pct * BAR_WIDTH / 100)
    bar = "▓" * filled + "░" * (BAR_WIDTH - filled)
    seg = f"{col}{bar} {int(pct)}%{X}"
    if isinstance(used, (int, float)) and isinstance(size, (int, float)) and size:
        seg += f" {D}{human(used)}/{human(size)}{X}"
    return seg


def limit_segment(data):
    """The tighter of the two rate-limit windows, once it is worth knowing."""
    worst, label = None, ""
    for key, name in (("five_hour", "5h"), ("seven_day", "7d")):
        p = dig(data, "rate_limits", key, "used_percentage")
        if isinstance(p, (int, float)) and (worst is None or p > worst):
            worst, label = float(p), name
    if worst is None or worst < LIMIT_FLOOR:
        return None
    col = R if worst >= 90 else Y
    return f"{col}{label} {int(worst)}%{X}"


def git_segment(cwd):
    """Branch, then staged/modified counts. Returns `(root, segment)`."""
    rev = git(cwd, "rev-parse", "--show-toplevel", "--abbrev-ref", "HEAD").splitlines()
    root = rev[0] if rev else ""
    branch = rev[1] if len(rev) > 1 else ""
    if not branch:
        return root, None

    seg = f"{G}⎇ {branch}{X}"
    porcelain = git(cwd, "status", "--porcelain", strip=False)
    if porcelain:
        lines = porcelain.splitlines()
        # Column 1 is the index, column 2 the worktree. `??` is untracked and
        # is counted ONCE, under `?` -- its second column is also `?`, so a
        # naive worktree test double-counts every untracked file.
        tracked = [l for l in lines if not l.startswith("??")]
        staged = sum(1 for l in tracked if l[:1] not in (" ", ""))
        dirty = sum(1 for l in tracked if l[1:2] not in (" ", ""))
        untracked = len(lines) - len(tracked)
        marks = [m for m in (f"{C}+{staged}{X}" if staged else "",
                             f"{Y}~{dirty}{X}" if dirty else "",
                             f"{D}?{untracked}{X}" if untracked else "") if m]
        if marks:
            seg += " " + " ".join(marks)
    return root, seg


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(data, dict):
        return

    cwd = dig(data, "workspace", "current_dir") or data.get("cwd") or ""
    root, gitseg = git_segment(cwd) if cwd else ("", None)

    # The part that matters most: where was this launched?
    if root and cwd:
        try:
            rel = Path(cwd).resolve().relative_to(Path(root).resolve())
            loc = f"{B}[ROOT]{X}" if str(rel) == "." else f"{Y}./{rel}{X}"
        except ValueError:
            loc = f"{Y}{cwd}{X}"
    else:
        loc = f"{Y}{cwd or '?'}{X}"

    M = "\033[35m"    # magenta -- the academic-worktree tag, nothing else
    parts = [f"{B}{M}ACADEMIC{X} {D}{Path(root).name if root else 'no-git'}{X} {loc}"]
    if gitseg:
        parts.append(gitseg)

    model = dig(data, "model", "display_name") or "?"
    if data.get("fast_mode"):
        model += " ⚡"
    effort = dig(data, "effort", "level")
    if effort and effort not in ("medium",):
        model += f" {effort}"
    parts.append(f"{D}{model}{X}")

    for seg in (context_segment(data), limit_segment(data)):
        if seg:
            parts.append(seg)

    print(f" {D}│{X} ".join(parts))


if __name__ == "__main__":
    main()
