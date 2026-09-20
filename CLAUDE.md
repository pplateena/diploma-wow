# CLAUDE.md — academic worktree

This is **`~/Projects/diploma-docs`, branch `docs-infra`**: the working tree
for the written deliverables of the MountNav diploma — **demo3**, the
**practice review**, and the **opening diploma sections**. It is the same
repository as the development checkout at
`~/Projects/git-cloned/diploma-wow` (branch `main`), checked out twice.

**No code is written here.** Scripts may be *run* here to verify a number; they
are not edited here. Development happens in the other tree.

`docs/academic/README.md` says how the folder is meant to work: shared source
material, separate outputs. Read it before starting a deliverable.

## Standing constraints

- **Never merge `docs-infra` into `main`.** This branch deliberately carries a
  different `CLAUDE.md` and `.claude/`; merging would overwrite the development
  configuration with the document one. Merges go `main` → `docs-infra` only. If
  document content ever needs to reach `main`, cherry-pick `docs/academic/**`
  paths alone, never the config.
- **Never touch the other tree's configuration.**
  `~/Projects/git-cloned/diploma-wow/.claude/` and its `CLAUDE.md` are the
  development rules and are not this tree's business. Two checkouts of one repo
  are easy to confuse — the status line says which one you are in, and the
  branch name is in it.
- **Never `git add -A`, `git add .`, or `git add --all`.** Same repository, same
  reason: ~1.27 TB of untracked derived data sits one careless command away from
  history. Enforced by `.claude/hooks/guard_git_add.py`.
- **`data/`, `runs/` and `.venv/` here are symlinks** into the development
  checkout — the real files. Read them; never write, move or delete through
  them. They are gitignored on this branch; keep them that way.
- **Do not open anything under `data/episodes/*` unprompted.** If a claim needs
  an episode, say which one and why, and ask.
- **Do not commit or push without the owner's authorisation.**
- **Never add a `Co-Authored-By: Claude` trailer or a `Claude-Session:` line.**
- **The `.docx` files at the repo root are the owner's registration paperwork.**
  Do not stage them, do not open them.

## Where facts come from

Facts flow **one way**: from the code and the development documents **into**
this tree. A document here is never the source of truth for anything about the
system, and nothing here is cited by the development side.

| what | where (read-only, from this tree) |
|---|---|
| scope, architecture, phase plan | `PROJECT.md` |
| what stage and generation are active now | `docs/ACTIVE_STAGE.md` |
| what was tried, the numbers, what was decided | `docs/devlog.md` |
| the project's own document index | `docs/README.md` |
| commands, scripts, where artifacts live | `docs/TRIVIA.md` |
| the Ukrainian precedent for a written deliverable | `docs/registration/` |
| the system itself | `src/`, `scripts/`, and the artifacts under `data/` |

These are this branch's checkout of `HEAD`. Uncommitted work in the development
tree is **not** visible here — when a number looks stale, check
`~/Projects/git-cloned/diploma-wow` before concluding anything, and `git merge
main` (that direction only) to bring this tree up to date.

## The `[?]` convention

Carried over from `docs/registration/`, which is the working precedent.

- **Unmarked** = verified against the code or against artifacts on disk at the
  time of writing.
- **`[?]`** = taken from a project document and not re-checked.
- **Every `[?]` must be resolved before a reviewer sees it.** A marker is a
  debt, not a disclaimer.

Marking is cheap and unmarking is the work. When in doubt, mark it.

## Rules

`.claude/rules/` holds the rest, split by when it has to apply:

- `sources.md` — resident every session: how a fact gets established here.
- `writing.md` — loads when a file under `docs/academic/` is opened: document
  conventions, Ukrainian terminology, the shape of a deliverable.
- `verifying.md` — loads when a script or data file is opened: how to run a
  check from this tree without disturbing the development side.

Keep this file under 200 lines. When it grows, the answer is a new rule file or
a better pointer, not another section here.
