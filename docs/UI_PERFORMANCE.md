# label_view / live UI performance — RESOLVED 2026-08-24

**Status: closed.** Root cause identified as environmental (Xwayland session
degradation), two real code leaks found and fixed along the way, no rewrite
needed. Kept as the record of what was ruled out, so nobody re-runs it.

Investigated 2026-08-24 after "why does the episode browser take so long to
render". Recorded so the next person does not repeat the same dead ends.

## THE ANSWER (found 2026-08-24 23:40)

**Xwayland degrades over a session, shared across every X client.** After a
session restart the same picker laid out in **112 ms** that had taken
**27 860 ms** minutes earlier - a 250x difference with no code change.

Proof it is not our process:

    six identical screen swaps in ONE process:   647 -> 1134 ms
    a FRESH process straight afterwards:         2036 ms, then 2421 ms

A brand-new process inherits the slowness, so the accumulator is the X server,
not the app. And during a 47 s layout the process used **0.08 s of user CPU
(0.2%)** with **142 major page faults** - it is neither computing nor paging,
it is blocked waiting on X.

**Clearing it:** restarting `label_view` does not help. Restarting the session
does. `pkill Xwayland` is the lighter option - GNOME respawns it and only X11
clients die (PyCharm, Tk apps); Wayland-native apps and the session survive.

## Summary

**It is not the data, and it is not our Python.** It is Tk's one-time widget
realization against XWayland, and nothing measured from inside Python moves it
much.

    ALL data work (read_episode, load_labels, policy.jsonl, all JSON)   ~40 ms
    TimelineScreen.__init__  (which contains all of the above)           91 ms
    root.update_idletasks()  — pure Tk layout, zero Python             5270 ms

A clean cProfile agrees: **7.16 of 7.23 s inside `_tkinter.tkapp.call`**, with
`json.raw_decode` at 19 ms across 2731 calls and `read_episode` at 23 ms. The
data path is under 1% of the time and already memmapped.

## The one-time realization cost

    first  update_idletasks   4351 ms
    second update_idletasks      1 ms

Once widgets are mapped, geometry is free. The entire cost is mapping them the
first time, which is X round-trips under XWayland.

## What was ruled out, with numbers

| suspect | verdict |
|---|---|
| file/JSON reading, repeated loops | ~40 ms total, 0.7% |
| the 1920x1072 frame canvas | `show_image` = 0 ms; empty canvas = 99 ms |
| font tuples vs shared `tkfont.Font` | identical: 1079 / 1181 / 1198 / 1182 ms per 200 labels, including *no font at all* |
| widget count | removing 147 of 223 widgets saved 434 ms (~3 ms each) against 4.5-9.3 s run-to-run noise |
| collapsing panels at startup (`initial_open=False`) | *slower*: 1468 ms vs 1094 ms. Unmapped widgets still cost |
| individual Tk operations | fast: create+pack+destroy a Label = **0.012 ms** |

## The one real lever found

**`grid` costs ~11x `pack`.** Same 424 labels, measured back to back:

    424 Labels via pack                 1279 ms
    424 Labels via grid                13822 ms
    53 Frames + 424 Labels, all grid   20430 ms

`timeline_screen.py` has 21 `grid` calls against 63 `pack`; `picker.py` has 7,
all in the filter panel (its 53 rows already use `pack`). Converting the
timeline's gridded containers is the only change with a measured 10x effect
behind it - untested, because it is a real refactor.

## Two corrections to earlier claims in this investigation

Both came from comparing across runs instead of interleaving in one process.

- **"Guarding `repaint_now` on `winfo_ismapped()` is 45x faster"** - wrong.
  Controlled A/B: 6759 ms vs 6877 ms, about **2%**. The work moved out of
  `__init__` and into the layout pass; a re-attribution was reported as a
  speedup. The guard is still *correct* (an unmapped widget has no stale
  painted region) and was kept, but it fixes nothing.
- **"Reduce widget count"** - not supported, see the table above.

**Methodology note:** run-to-run variance is 5x when anything else is using the
X server. An open label_view in another window made the same picker measure
9.8 s, 13.2 s, 21.9 s and 49 s. Never compare across runs; interleave the A and
B conditions inside one process and take medians.

## What was actually changed

- `mountnav/viewer/timing.py` - `step()`, `log()`, `count_widgets()`.
  `MOUNTNAV_TIMING=0` silences; `MOUNTNAV_TIMING_SLOW_MS` sets the threshold.
  The picker logs discovery / label load / filter / build / **layout**
  separately, so this stops being invisible.
- `repaint_now` no-ops while the widget is unmapped (correct, ~2%).
- `ViewerApp._fit_to_content` uses `update_idletasks()` for the *measuring*
  pass and keeps the real `update()` for the paint pass after geometry is
  applied.

## If someone picks this up again

1. **Check whether it is XWayland at all** - a native X session, or a
   different Tk build, would say whether any of this is fixable in our code.
   Free to test, and it decides whether (2) is worth doing.
2. **Convert the timeline's gridded containers to `pack`** - the only measured
   10x effect.
3. **Hide the latency instead of removing it** - show the screen, then build
   the heavy panels after first paint. Same total work, window appears in
   ~200 ms instead of ~6 s.


## A real leak, found and fixed (not the cause)

Chasing the above turned up genuine bugs in `PickerScreen`, worth fixing on
their own merits:

- **`trace_add` ran on every `refresh()`** for variables that persist across
  refreshes, so a checkbox var accumulated N identical callbacks after N
  refreshes and its write handler ran N times per click.
- **`destroy()` freed the frame but not the `tk.Variable`s.** Each screen swap
  leaked ~88 Tcl variables and ~51 commands.

`tk_utils.release_variables()` now unregisters traces and unsets the Tcl
variables; `PickerScreen.destroy()` calls it. Verified: Tcl vars flat at 47 and
commands flat at 166 across six swaps, where they previously grew by ~88 and
~51 each time.

**This did NOT fix the slowdown** - time still climbed 1499 -> 2999 ms with the
counts flat, which is what proved the accumulation was elsewhere. Worth stating
plainly: the leak was real, the fix is correct, and it was not the bug being
hunted.

The same audit is still owed to `TimelineScreen`, which holds many more
variables (detector panels, comparisons, showcase).


## Outcome

| item | status |
|---|---|
| "the UI is unusable / freezes" | **environmental** - Xwayland session degradation, 250x |
| how to clear it | `pkill Xwayland` (X11 clients die, session survives) or re-login |
| duplicate `trace_add` per refresh | **fixed** - trace attached once, at creation |
| leaked Tcl variables per screen swap | **fixed** - `tk_utils.release_variables()` |
| proposed full rewrite of label_view | **not done, and not recommended** - the cause is not in the code |

### Still open, low priority

- `TimelineScreen` owes the same variable-release audit (it holds far more).
- `timeline_screen.py` is 1587 lines in one class; splitting it along the seams
  that already exist (timeline bar / detector panels / comparisons / showcase /
  labeling) is a maintainability win, not a performance one.
- `ViewerApp._fit_to_content` sizes to `screenwidth - 80`, which on a two-monitor
  desktop spans BOTH monitors. A real bug, independent of speed, unfixed.

### The lesson worth keeping

Four hypotheses were reported with more confidence than the measurements
supported - data loading, widget count, `repaint_now`, and swap - and each was
wrong. The error in every case was comparing across runs in an environment with
3-10x variance. Interleave A and B inside one process and take medians, or do
not draw the conclusion.
