#!/usr/bin/env python3
"""InstructionsLoaded hook: append a line for every instruction file that
actually loaded, so a rule that never fires is visible instead of silent.

WHY THIS EXISTS
---------------
The 2026-09-09 CLAUDE.md rewrite moved most of the content out of the always-
resident file into `.claude/rules/`. Three of those rules carry `paths:`
frontmatter and load only when a matching file is read. That is the whole point
-- but it introduces a failure mode the old single-file layout could not have:
a rule whose glob matches nothing loads never, silently, and reads exactly like
a rule that is being followed.

So every load is logged. `.claude/instructions.log` answers "did `python.md`
fire this session" without guessing, and a rule that never appears across
several sessions is a broken glob, not a quiet one.

The log is append-only, one line per load, and is trimmed to the last
MAX_LINES so it cannot grow without bound. It is gitignored: it describes this
machine's sessions, not the project.

Never blocks. A logging hook that can fail a tool call is worse than no log.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

MAX_LINES = 2000


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0

    root = Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
    log = root / ".claude" / "instructions.log"

    # The payload shape is not contractual across versions, so take whatever
    # list-of-paths-ish thing is there rather than insisting on one key.
    files: list[str] = []
    for key in ("files", "instructionFiles", "paths", "loaded"):
        val = payload.get(key)
        if isinstance(val, list):
            files.extend(str(v.get("path", v)) if isinstance(v, dict) else str(v)
                         for v in val)
    if not files:
        # Unknown shape: record it once, whole, so the shape can be read off
        # the log instead of guessed at again.
        files = [f"(unparsed payload) {json.dumps(payload)[:400]}"]

    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    reason = payload.get("reason") or payload.get("trigger") or ""
    lines = [f"{stamp}  {f}{('  <- ' + reason) if reason else ''}" for f in files]

    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        existing = log.read_text(encoding="utf-8").splitlines()
        if len(existing) > MAX_LINES:
            log.write_text("\n".join(existing[-MAX_LINES:]) + "\n",
                           encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
