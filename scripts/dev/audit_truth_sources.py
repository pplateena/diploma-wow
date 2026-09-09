#!/usr/bin/env python3
"""Mechanically check every live document against the tree it describes.

WHY THIS EXISTS
---------------
The 2026-09-09 CLAUDE.md rewrite moved facts out of the always-resident
instructions and into documents that Claude is now told to trust. That trade is
only sound if the documents are true. `docs/README.md` already states the rule
-- "a document is a claim until verified against the code" -- and a manual pass
on 2026-09-02 found six material errors in one file. This does the mechanical
half of that pass so a human only reads the judgement half.

It checks what can be checked without opinion:

  paths      every backticked or linked path resolves to a real file. Docs here
             refer to files by SUFFIX -- `policy/live_chunked.py` for
             `src/mountnav/policy/live_chunked.py`, or a bare `ticks.jsonl` --
             so a token counts as resolved when any file in the tree ends with
             it. The first version of this script compared tokens against the
             repo root and reported 230 findings, almost all of them prose
             shorthand it had misread; a noisy audit is worse than none.
  lines      every `file.py:123` reference points at a line that exists
  stage      no live document claims a stage other than the one
             data/stages.json declares active
  markers    phase/status markers that go stale silently ("CURRENT PHASE",
             "current phase is")

It does NOT check whether a number is right. A count can only be re-derived by
re-measuring, which is the reader's job, not a linter's. It also does not check
model names: the 2026-09-05 retirement deleted 107 checkpoints on purpose, so
every citation of one is expected to be a name with no file behind it.

`docs/devlog.md` and `docs/deprecated/` are skipped by default: the devlog is
append-only and deliberately refers to documents at their old paths, and
deprecated documents are supposed to be stale. Pass --include-record to see
them anyway.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

#: A backticked or linked token that plausibly names a file in this repo.
PATH_RE = re.compile(r"`([A-Za-z0-9_./<>{}*-]+\.(?:py|md|json|lua|jsonl|bin|txt|toml|sh))`")
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#][^)]*)\)")
LINE_RE = re.compile(r"`?([A-Za-z0-9_./-]+\.py):(\d+)`?")
MARKER_RE = re.compile(r"(CURRENT PHASE|current phase is|currently the active|for now,? the active)",
                       re.IGNORECASE)

#: Placeholders and globs that are not meant to resolve to a real file.
UNRESOLVABLE = ("<", ">", "{", "}", "*")

#: Directories whose contents are not documentation targets.
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "runs",
             "data/episodes", "data/vision", "data/models", "data/yolo"}

#: `data/episodes` is skipped above (hundreds of GB, and its contents are not
#: to be walked), but documents legitimately name the files INSIDE an episode
#: -- `ticks.jsonl`, `frames.bin`, `manifest.json`. So the layout is sampled
#: from the file NAMES of a single episode directory: no file is opened, and
#: without it every correct reference to an episode artifact reads as broken.
EPISODE_ROOT = Path("data/episodes")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def live_docs(root: Path, include_record: bool) -> list[Path]:
    out = [root / "PROJECT.md", root / "CLAUDE.md"]
    out += sorted((root / "docs").glob("*.md"))
    out += sorted((root / ".claude" / "rules").glob("*.md"))
    out += sorted((root / ".claude" / "agents").glob("*.md"))
    if include_record:
        out += sorted((root / "docs" / "deprecated").rglob("*.md"))
    else:
        out = [p for p in out if p.name != "devlog.md"]
    return [p for p in out if p.exists()]


def path_suffixes(root: Path) -> set[str]:
    """Every path suffix of every file in the tree, so a document may name a
    file by as much or as little of its path as reads well."""
    out: set[str] = set()
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if any(rel.startswith(d) or f"/{d}/" in f"/{rel}" for d in SKIP_DIRS):
            continue
        parts = rel.split("/")
        for i in range(len(parts)):
            out.add("/".join(parts[i:]))

    eps = root / EPISODE_ROOT
    if eps.is_dir():
        for ep in sorted(p for p in eps.iterdir() if p.is_dir())[:1]:
            for f in ep.iterdir():          # names only; nothing is opened
                out.add(f.name)
                out.add(f"{ep.name}/{f.name}")
                out.add(f"data/episodes/{ep.name}/{f.name}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--include-record", action="store_true")
    args = ap.parse_args()
    root = args.root.resolve()

    log("START audit-truth-sources")
    docs = live_docs(root, args.include_record)
    log(f"  {len(docs)} live documents")

    stages = json.loads((root / "data" / "stages.json").read_text())
    active = stages["active"]
    archived = {s["name"] for s in stages["stages"] if s["name"] != active}
    suffixes = path_suffixes(root)
    log(f"  active stage: {active}   archived: {sorted(archived)}")
    log(f"  {len(suffixes)} resolvable path suffixes in the tree")

    findings: dict[str, list[str]] = {}

    def add(doc: Path, kind: str, line_no: int, msg: str) -> None:
        findings.setdefault(str(doc.relative_to(root)), []).append(
            f"    L{line_no:<5} [{kind}] {msg}")

    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        in_fence = False
        for i, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue

            for m in LINE_RE.finditer(line):
                rel, num = m.group(1), int(m.group(2))
                target = root / rel
                if not target.exists():
                    # covered by the path check below; do not double-report
                    continue
                n = len(target.read_text(errors="replace").splitlines())
                if num > n:
                    add(doc, "line", i,
                        f"{rel}:{num} but the file has {n} lines")

            for m in list(PATH_RE.finditer(line)) + list(LINK_RE.finditer(line)):
                rel = m.group(1)
                # `.lstrip("./")` would eat the leading dot of `.claude/...`
                # and turn every rule reference into a phantom finding.
                if rel.startswith("./"):
                    rel = rel[2:]
                if any(c in rel for c in UNRESOLVABLE) or rel.startswith("http"):
                    continue
                if rel in suffixes or (doc.parent / rel).exists():
                    continue
                add(doc, "path", i, f"{rel} resolves to nothing in the tree")

            # `current` is also a perception CLASS NAME here, so only an
            # unbackticked "current"/"active" near a stage name counts.
            bare = re.sub(r"`[^`]*`", "", line)
            for st in archived:
                if re.search(rf"\b{st}\b.{{0,40}}\b(current|active)\b", bare, re.I):
                    add(doc, "stage", i,
                        f"reads as though '{st}' were current; active is '{active}'")

            if MARKER_RE.search(line) and doc.name != "audit_truth_sources.py":
                add(doc, "marker", i, line.strip()[:100])

    total = sum(len(v) for v in findings.values())
    print()
    for name in sorted(findings):
        print(f"  {name}   ({len(findings[name])})")
        for f in findings[name]:
            print(f)
        print()
    log(f"DONE audit-truth-sources  {total} findings across {len(findings)} documents  exit=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
