# Running things

**Background is the default, not the exception.** If it can be backgrounded and
backgrounding does not hurt, background it. The main thread's job is thinking
about the numbers; every minute blocked on a shell is a minute of the scarce
thing spent on the cheap thing.

Background: the full test suite, every sweep, every analysis that reads
`data/`, anything touching every episode or checkpoint, all devlog and docs
work. Foreground only what the next edit genuinely blocks on — one targeted
test, a one-line grep, a syntax check.

**Never batch background work behind a foreground command.** Launch the bg task
first, then do the foreground thing. Two independent bg tasks go out in the
same response.

**Launch rules** — `run_in_background: true` (never `&` inside), never redirect
stdout to a file, always `python -u`. Enforced by
`.claude/hooks/guard_bg_task.py`; a blocked launch names the rule it broke.

**Progress**: `START <name>` / `DONE <name> exit=<code>` around every step, and
a heartbeat on a fixed interval, so silence always means dead and never busy.

**Reporting**: wait for the notification, then state the real count. Never
report a number you did not see; never say "should pass". While it runs,
acknowledge briefly and stop — no speculating about results that do not exist
yet, no re-deriving the plan on every ping. Analysis happens when it finishes.

**Never open a Tk popup without asking first.** A ttk dropdown, a modal
dialog, any transient toplevel: posting one calls `ttk::globalGrab`, and for
as long as it is up the whole display's keyboard and mouse belong to that
process. The game runs on this machine, often while you work. On 2026-09-16
this took the operator's controls mid-flight several times and put 16
unresponsive human ticks into two DAgger episodes, which were then deleted.
Test the logic headless; ask before exercising a real posted popdown, and say
why. The one suite test that does is gated behind `MOUNTNAV_TK_POPDOWN_TEST`
— leave it gated.

**Editing while a batch runs**: a queued step re-reads its script at launch, so
editing a file that later steps import breaks them mid-batch. This has happened.
`.claude/hooks/check_py_syntax.py` catches the syntax case; the ordering case is
yours to avoid.
