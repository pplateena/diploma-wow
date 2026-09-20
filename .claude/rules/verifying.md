---
paths:
  - "src/**/*.py"
  - "scripts/**/*.py"
  - "tests/**/*.py"
  - "data/**/*.json"
  - "PROJECT.md"
---
# Checking a number from this tree

Reading the code and the artifacts is the whole point of working inside the
repository rather than in a folder of prose. But this tree writes documents.

- **Read, do not edit.** `src/`, `scripts/` and `tests/` are the development
  tree's material. If something in them is wrong, report it in one line; the
  fix belongs on `main`.
- **`data/`, `runs/` and `.venv/` are symlinks** into
  `~/Projects/git-cloned/diploma-wow`. Anything written through them lands in
  the development tree's real files. Read-only, without exception.
- **This checkout is `HEAD` of `main` at branch time.** The development tree may
  have uncommitted work; its `docs/` in particular is often ahead. Before
  reporting that a document contradicts the code, check whether you are simply
  looking at an older copy.
- **`.venv` is shared.** Use it to run a check (`.venv/bin/python -u ...`);
  never install into it, never upgrade it.
- **Do not run the recorder, the live control, or anything that opens a Tk
  window.** The game runs on this machine, often while you work; a posted Tk
  popdown takes a display-wide grab and has already cost the owner control
  mid-flight. Nothing a document needs requires either.

## Long checks go in the background

A sweep over `data/` is slow and a blocked shell is a blocked session.
Background it, and follow the launch rules the hook enforces
(`.claude/hooks/guard_bg_task.py`): `run_in_background: true`, never a `&`
inside, never a redirect of stdout to a file, always `python -u`.

`START <name>` / `DONE <name> exit=<code>` around each step, so silence means
dead and never busy. Report the number you saw, never the number you expect.
