# Setup brief — academic worktree

**For the session that executes this.** Written 2026-09-20 in a session whose
shell was dead (see "Why this file exists" at the bottom). Everything here was
decided with the owner; nothing in it is a suggestion to re-litigate. What it
could not do is verify git state — **check that first.**

## Goal

A second working tree for the written deliverables — demo3, the practice
review, and the opening diploma sections — with its own Claude configuration,
so document work and development work stop sharing rules that only fit one of
them.

The reasoning, so it is not re-derived: `.claude/` and `CLAUDE.md` are tracked,
so a branch can carry different ones. But Claude Code reads config from the
working tree on disk, and one directory holds one branch at a time — so a
branch alone would mean a dev session and a doc session in the same folder
still share config, and switching branches would change the rules under a
running session. A worktree is what makes the branch idea actually work: two
directories, two branches, both open at once.

## What this buys, concretely

Beyond keeping the two sets of rules apart, the separate path fixes three
things structurally that would otherwise need constant discipline:

- **Separate project memory.** `~/.claude/projects/` keys on the directory
  path, so the 17-entry development `MEMORY.md` does not load into doc
  sessions, and doc memories never land in it.
- **Separate `.claude/round-ledger.md`.** The `SubagentStop` / `TaskCompleted`
  hooks append per-directory, so subagents become safe in doc work — and doc
  work wants them.
- **Rules that fit the job.** The important one: `.claude/rules/scope.md` says
  older generations are "history, not material" and forbids pulling them into
  comparisons. For a thesis chapter or a practice report **history is exactly
  the material** — what was tried, what failed, what it taught. That rule is
  not an inconvenience in the document context, it is wrong, and lifting it
  per-session every session is not a fix.

## Steps

### 1. Check state first

```bash
git -C ~/Projects/git-cloned/diploma-wow status && git -C ~/Projects/git-cloned/diploma-wow branch --show-current && git -C ~/Projects/git-cloned/diploma-wow worktree list
```

`docs/academic/` (this file and `README.md`) was created **uncommitted on
whatever branch was checked out**. It must not be committed there — see step 3.

If the working tree has other uncommitted changes, stop and report them. Do not
stash or commit anyone else's work in progress.

### 2. Create the worktree

```bash
git -C ~/Projects/git-cloned/diploma-wow worktree add ~/Projects/diploma-docs -b docs-infra
```

Branches from current `HEAD`. Path and branch name are both the owner's to
change — confirm before running if they have not said.

### 3. Move `docs/academic/` across

The worktree checks out `HEAD`, so these two uncommitted files will not be in
it. Copy them over, then remove them from the main checkout so nothing about
the academic work is ever committed on the development branch:

```bash
cp -r ~/Projects/git-cloned/diploma-wow/docs/academic ~/Projects/diploma-docs/docs/ && rm -rf ~/Projects/git-cloned/diploma-wow/docs/academic
```

Verify both sides afterwards before moving on.

### 4. Symlink the untracked heavy directories

A worktree carries tracked files only. `data/`, `runs/` and `.venv/` are
untracked and are **what the numbers get verified against** — without them this
whole arrangement loses the thing that justified working in the repo at all.

```bash
cd ~/Projects/diploma-docs && ln -s ../git-cloned/diploma-wow/data data && ln -s ../git-cloned/diploma-wow/runs runs && ln -s ../git-cloned/diploma-wow/.venv .venv
```

Then add `/data`, `/runs`, `/.venv` to the docs branch `.gitignore` if they are
not already covered, and confirm `git status` in the worktree is clean of them.

`.claude/settings.local.json` is gitignored and will not have carried — copy it
from the main checkout to keep the permission allowlist.

### 5. Rewrite the config on the docs branch

**Only in `~/Projects/diploma-docs`. The main checkout's `.claude/` and
`CLAUDE.md` must not be touched by any of this.**

Read the existing rules properly before cutting them — they encode real
incidents and some of that carries over.

Remove or replace:

- `rules/scope.md` — the current-generation restriction. History is material
  here.
- `rules/python.md`, `rules/recorder.md` — no code work happens in this tree.
- `rules/execution.md` — background-by-default and the Tk-popup rule are about
  training runs and a live game. Keep nothing but what applies to writing.
- `rules/collaboration.md` — "one conversation drives this project" is right
  for research and wrong for three documents written in parallel.
- The `devlog-writer` / `commit-preparer` / `handover-writer` triggers in
  `CLAUDE.md`, and the agents themselves.
- Hooks: `check_py_syntax.py`, `round_ledger.py`. Keep `guard_git_add.py` —
  the `git add -A` ban still matters, this is the same repo.

Write instead:

- The `[?]` confidence convention (unmarked = verified against code or
  artifacts at time of writing; `[?]` = taken from a project document and not
  re-checked; everything `[?]` must be resolved before a reviewer sees it).
- Facts flow one way: from code, `PROJECT.md`, `docs/ACTIVE_STAGE.md` and
  `docs/devlog.md` **into** this tree. A document here is never the source of
  truth for anything about the system.
- Ukrainian terminology and document conventions — carry forward whatever
  `docs/registration/` established, it is the working precedent.
- **The standing constraint below.**

### 6. The one-way merge rule

Put this in the docs branch `CLAUDE.md` as a standing constraint, because a
future session will otherwise try to be helpful about it:

> **Never merge `docs-infra` into `main`.** This branch deliberately carries a
> different `CLAUDE.md` and `.claude/`; merging would overwrite the development
> configuration with the document one. Merges go `main` → `docs-infra` only. If
> document content ever needs to reach `main`, cherry-pick `docs/academic/**`
> paths alone, never the config.

### 7. Mark the window

`statusline.py` is tracked, so edit the docs-branch copy to identify the tree.
Two checkouts of one repo are easy to confuse, and confusing them is how the
wrong `CLAUDE.md` gets edited.

### 8. Hand back

Report what was done and stop. The owner then opens a session in
`~/Projects/diploma-docs` and sends the requirements for demo3, the practice
review and the diploma sections. Do not start on those here.

## Open, for the owner

- Worktree path `~/Projects/diploma-docs` and branch name `docs-infra`.
- The folder name `academic` — nothing references it yet, free to rename.
- Whether demo3 really shares source material with the written deliverables. If
  it turns out not to, it may want its own folder rather than this one.

## Why this file exists

It was written in a session that had moved its working directory mid-session,
which left `CLAUDE_PROJECT_DIR` frozen at the old path. Every hook then
resolved to a missing file, and since `guard_git_add` and `guard_bg_task` are
`PreToolUse` on `Bash`, the hook error blocked every shell command before it
ran. The variable cannot be unset from inside the process.

Worth knowing generally: **moving a session into a project with hooks breaks
that session's hooks.** Start the session in the folder instead.
