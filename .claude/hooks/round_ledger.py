#!/usr/bin/env python3
"""SubagentStop / TaskCompleted: append one line to the round ledger.

The problem this solves: when a UI edit, a training run and a devlog agent are
all in flight, results land interleaved and the trace lives only in
conversation scrollback. After a live-eval session -- during which the user is
flying, not reading -- "what finished while I was at the keyboard?" should be
one `cat`, not a scroll.

The ledger is a raw index, deliberately NOT the devlog. The devlog is curated
and narrative and answers "what did we learn"; the ledger is append-only and
answers "what ran, and where did its output go". Entries here are leads for a
devlog entry, never a substitute for one.

Payload shapes for these events are not documented stably, so this reads
defensively: it logs whatever identifying fields are present and records the
key set the first time it sees an unfamiliar one, so the format can be
tightened once we have seen real payloads.
"""
import json, os, sys
from datetime import datetime
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
DEFAULT_LEDGER = ".claude/round-ledger.md"

# Fields that might carry a human-meaningful name, best first. Ordered from
# real observed payloads: SubagentStop carries agent_type (e.g. "general-
# purpose") and last_assistant_message; TaskCompleted shapes are still unseen,
# so the speculative keys stay as fallbacks behind the confirmed ones.
NAME_KEYS = ("agent_name", "subagent_type", "agent_type", "name",
             "description", "task_id", "agentId", "agent_id", "id",
             "tool_use_id", "session_id")
STATUS_KEYS = ("status", "outcome", "exit_code", "exitCode", "success")
DETAIL_KEYS = ("summary", "result", "last_assistant_message", "output_file",
               "outputFile", "output")


def resolve_ledger() -> Path:
    try:
        paths = json.loads((ROOT / ".claude/paths.json").read_text())
        rel = paths.get("ledger") or DEFAULT_LEDGER
    except Exception:
        rel = DEFAULT_LEDGER
    return ROOT / rel


def first(payload: dict, keys) -> str:
    for k in keys:
        v = payload.get(k)
        if v not in (None, "", []):
            return str(v).replace("\n", " ")[:160]
    return ""


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0

    event = payload.get("hook_event_name") or payload.get("hookEventName") or "event"
    name = first(payload, NAME_KEYS) or "(unnamed)"
    status = first(payload, STATUS_KEYS)
    if status and status.lstrip("-").isdigit():
        status = f"exit={status}"
    detail = first(payload, DETAIL_KEYS)

    now = datetime.now()
    line = f"- `{now:%H:%M}` **{event}** {name}"
    if status:
        line += f" — {status}"
    if detail:
        line += f" — {detail}"

    ledger = resolve_ledger()
    try:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        existing = ledger.read_text() if ledger.exists() else ""
        if not existing:
            existing = ("# Round ledger\n\nAppend-only index of what ran. Not the "
                        "devlog — see `.claude/paths.json` for that. Entries here "
                        "are leads.\n")
        header = f"\n## {now:%Y-%m-%d}\n"
        if header.strip() not in existing:
            existing += header
        # Record the payload key set once per event type, to tighten this later.
        marker = f"<!-- keys:{event}:"
        if marker not in existing:
            existing += f"{marker}{','.join(sorted(payload))} -->\n"
        ledger.write_text(existing + line + "\n")
    except Exception:
        return 0                       # a ledger failure must never break a run
    return 0


sys.exit(main())
