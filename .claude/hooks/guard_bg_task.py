#!/usr/bin/env python3
"""PreToolUse/Bash: enforce the CLAUDE.md background-task launch rules.

Only fires when run_in_background is true. Each check below exists because the
rule it enforces was written after the failure it describes:
  - a redirect makes the task invisible in the UI's background-shell view;
  - a `&` inside makes the launcher exit, so "completed" arrives while the real
    work is still running -- the completion notification is a lie;
  - python without -u block-buffers stdout, so a live job looks frozen.
"""
import json, re, sys

#: Heredoc bodies are script text, not shell syntax. Without stripping them a
#: Python format spec (`{'eps':>5}`) reads as a redirect, and an inline script
#: is exactly what a data sweep is. Same fix, same reason, as guard_git_add.
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1\n.*?^\t*\2$",
                     re.MULTILINE | re.DOTALL)

#: A shell redirect is whitespace-preceded (`cmd > f`, `cmd >> f`) or an
#: explicit fd (`2> f`). `2>&1` is not a file redirect and is allowed.
REDIRECT = re.compile(r"(?:(?<=\s)>>?|(?<![0-9<>&])\d>)\s*(?!&[12])[^\s&|;<>]")


def problems(cmd: str) -> list[str]:
    cmd = HEREDOC.sub("<<STRIPPED", cmd)
    out = []
    if REDIRECT.search(cmd):
        out.append("redirects stdout/stderr to a file (the harness shows what "
                   "the command prints; a redirect hides it)")
    if re.search(r"&\s*$", cmd) or re.search(r"&\s*\n", cmd):
        out.append("has a trailing `&` (the launcher exits immediately and the "
                   "completion notification becomes false)")
    for m in re.finditer(r"(?:^|[\s|;&(])((?:\S*/)?python3?)\s+([^\s|;&]*)", cmd):
        rest = cmd[m.end(1):m.end(1) + 40]
        if not re.match(r"\s+-\w*u", rest):
            out.append(f"runs `{m.group(1)}` without -u (block-buffered stdout "
                       "makes a live job look frozen)")
            break
    return out

def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    ti = payload.get("tool_input") or {}
    if not ti.get("run_in_background"):
        return 0
    found = problems(ti.get("command", ""))
    if not found:
        return 0
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "Background-task launch rules (CLAUDE.md -> Background tasks). "
                "This command " + "; and ".join(found) + "."
            ),
        }
    }))
    return 0

sys.exit(main())
