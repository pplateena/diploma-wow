#!/usr/bin/env python3
"""PostToolUse/Write|Edit: parse every edited .py immediately.

CLAUDE.md: "a queued step re-reads its script at launch, so editing a file that
later steps import will break them mid-batch (this has happened: a syntax error
killed three queued runs while the already-loaded first run survived)."
The rule said to verify with ast.parse after every such edit. This does it.
"""
import ast, json, sys
from pathlib import Path

def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    ti = payload.get("tool_input") or {}
    tr = payload.get("tool_response") or {}
    raw = tr.get("filePath") or ti.get("file_path") or ""
    if not raw.endswith(".py"):
        return 0
    p = Path(raw)
    if not p.is_file():
        return 0
    try:
        ast.parse(p.read_text(encoding="utf-8", errors="replace"), filename=str(p))
    except SyntaxError as e:
        print(json.dumps({
            "decision": "block",
            "reason": (f"SyntaxError in {p}:{e.lineno}: {e.msg}\n"
                       "Fix before anything imports it -- a queued background "
                       "step re-reads its script at launch."),
        }))
    return 0

sys.exit(main())
