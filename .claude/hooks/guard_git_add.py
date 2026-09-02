#!/usr/bin/env python3
"""PreToolUse/Bash: refuse mass `git add`.

CLAUDE.md: "Never `git add -A` or `git add .` -- this repo has had 1,600+
untracked files and 20 GB of derived data one careless command away from
history." data/episodes alone is ~1.27 TB. Staging must be deliberate.

Heredoc bodies are stripped before matching: writing a document that *mentions*
`git add -A` is not running it, and an early version of this guard blocked its
own documentation.
"""
import json, re, sys

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1\n.*?^\t*\2$",
                     re.MULTILINE | re.DOTALL)

# NOTE on the --dry-run exemption: it must NOT be written `\b--dry-run\b`.
# `\b` before a hyphen never matches after a space -- space and `-` are both
# non-word characters, so there is no boundary between them. Written that way
# the exemption silently never fired and `git add -A --dry-run`, which stages
# nothing, was blocked like a real mass add. Use a lookbehind instead.
MASS = re.compile(r"\bgit\s+(?:-[^\s]+\s+)*add\b(?![^|;&]*(?<![\w-])--dry-run\b)"
                  r"[^|;&]*?(?:\s-A\b|\s--all\b|\s-{1,2}\S*\s+\.(?:\s|$)|\s\.(?:\s|$))")


def strip_heredocs(cmd: str) -> str:
    """Remove heredoc bodies, keeping the surrounding command line."""
    return HEREDOC.sub("<<STRIPPED", cmd)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0                      # never break the session on a bad payload
    cmd = (payload.get("tool_input") or {}).get("command", "")
    if not MASS.search(strip_heredocs(cmd)):
        return 0
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "Blocked: mass `git add`. This repo holds ~1.27 TB of untracked "
                "derived data (data/episodes). Stage named paths explicitly, or "
                "extend .gitignore first. See CLAUDE.md -> Git."
            ),
        }
    }))
    return 0


sys.exit(main())
