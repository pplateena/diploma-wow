# Test suite audit — 2026-08-27

The suite had grown to ~107 s and the judgement was that it carried tests that
were old, unreliable or unusable. This is what was found, what changed, and —
just as important — **what was suspected and deliberately left alone.**

## Headline

| | before | after |
|---|---|---|
| tests | 907 passed | 926 passed, green (see note) |
| wall time | **106.7 s** | **25-59 s**, median ~38 s over ten runs |
| tests retired | — | **0** |

Ten clean runs of the final tree, in order: 25.0, 27.9, 31.7, 34.5, 38.4,
38.6, 41.4, 46.6, 58.7, 37.7 s. That climb is the environment, not the
suite — `docs/UI_PERFORMANCE.md` documents XWayland degrading over a session,
and the machine was also under the owner's own load throughout. Two
consequences: the 106.7 s baseline (taken at 01:05, early and quiet) is the
*flattering* end of the comparison, and the interleaved A/B measurements below
are the trustworthy evidence, not the wall clock.

Where the remaining time now sits, measured back to back:

    the seven Tk-driven modules      229 tests   20.8 s
    everything else                  697 tests   24.2 s

The Tk half is no longer the dominant half. Before this pass,
`test_viewer_course_filter.py` **alone** was 43 s.

One run in the middle of that set reported `1 failed, 916 passed`. It is not a
flake in the suite: `src/mountnav/actuation/ui.py` was rewritten at 01:28:59,
inside that run's 01:28:43-01:29:35 window. Six runs before and after it, with
no source edits in flight, are green.

**Note on the count.** The tree moved under this audit — the owner was editing
it throughout. Nine tests appeared in `tests/test_speed_control.py` at 01:21,
seven more later, and `test_live_control_ui.py` gained one at 01:32, all
measured by mtime and none of them mine. **My own contribution is +1 test and
0 removed**; the rest of the drift from 907 is the owner's own work landing.

**Note on wall time.** `docs/UI_PERFORMANCE.md` measured 3-10x run-to-run
variance on this machine whenever anything else touches the X server, and this
audit reproduced it twice over: the same green tree measured 25.0 s and 42.4 s
minutes apart, and two pytest processes running at once inflated a 43 s file
to 108 s. Every A/B below was therefore interleaved inside one process rather
than compared across runs, nothing was measured while another run was in
flight, and the headline is a spread rather than a single number.

---

## Nothing was retired, and that is the finding

The brief expected dead weight — tests for `scripts/mvp/`, for removed
features, for superseded schemas. **There is none.** Every test module was
checked against a current entry point:

- Every symbol imported by a test was resolved back to its definition and then
  searched for a caller outside its own module. Every detector under test
  (`hsv`, `dino`, `trained`, `yolo`, `v2`, `FallbackDetector`) is selectable
  from `viewer.detector_config.build_detector`, i.e. from the live UI.
- `mvp` is a live *stage* in `data/stages.json`, not dead code; the tests
  naming it (`test_stages.py`) use it as the archived-stage fixture, which is
  the behaviour `stages.py` exists to guarantee.
- No test imports anything from `scripts/mvp/`. The one test that reaches into
  `scripts/` at all (`test_compact_takeover.py`) targets
  `scripts/compact_takeover.py`, which is current and guards a documented
  2026-08-26 data-loss incident.

This suite is roughly three weeks old and its docstrings name real incidents.
Retiring from it would have cost coverage, not bought it. **The time was in
Tk, not in the test list**, and that is where the work went.

---

## What was sped up, and how

### 1. The picker's diagnostic layout pass — the single biggest win

`PickerScreen.refresh()` ended with a forced `self._rows_frame.update_idletasks()`.
Its own comment says why: to pull Tk's realization into a timed block so the
cost is *attributable* rather than happening invisibly on the next event-loop
turn. Under XWayland that pass costs ~95 ms **per widget**.

Measured, interleaved in one process (`tests/` fixture data, 3 episodes,
41 widgets):

    construct + destroy, forced pass ON    3.3 s   (layout 3.75 s, destroy 1.3 s)
    construct + destroy, forced pass OFF   0.014 s (layout   0 s, destroy 1 ms)

The pass now runs only when the instrumentation it feeds is on
(`timing.enabled()`, i.e. `MOUNTNAV_TIMING`). Production is unchanged —
`MOUNTNAV_TIMING` defaults to on, and the real app lays the same widgets out
on its next turn regardless. `tests/conftest.py` sets `MOUNTNAV_TIMING=0`
before any `mountnav` import, so the suite stops realizing widgets that no
window ever shows.

Proof this is the whole effect and not a deleted test:
`MOUNTNAV_TIMING=1 pytest tests/test_viewer_course_filter.py` still takes
**49.8 s** for the same 16 passing tests. The coverage did not move; the X
round-trips did.

Files: `src/mountnav/viewer/timing.py` (new `enabled()`),
`src/mountnav/viewer/picker.py`.

### 2. One Tcl interpreter for the session, one `Toplevel` per test

Five modules — `test_viewer_course_filter`, `test_viewer_targeting_screen`,
`test_label_batch_screen`, `test_live_control_ui`, `test_viewer_v2_models` —
each carried a byte-identical `root` fixture building and destroying its own
`tk.Tk()`.

Isolation is preserved rather than traded away: a test still gets a fresh
widget tree, a fresh bind table and a teardown that destroys it — it is just a
`Toplevel` off a shared, withdrawn interpreter instead of a new interpreter.
A test that destroys `root` itself is tolerated. `MOUNTNAV_NO_GUI_TESTS` and
the headless skip both still work (verified: 807 passed, 110 skipped).

Honest note: `tk.Tk()` was only ~0.11 s here, so this is the *smaller* half of
the win. The brief's profile attributed the course-filter cost to the Tk root
lifecycle; measurement says it was `PickerScreen` (item 1). Both were fixed.

Files: `tests/conftest.py` (new), five modules de-duplicated.

### 3. `LiveControlApp._autosize` stubbed in the fixture, covered once on its own

`test_live_control_ui.py` built the whole real window 16 times. Measured
2026-08-27, `_autosize()` — `update_idletasks()` plus four `winfo_*` reads —
is **1.85 s of a 1.95 s construction**, and nothing in the file asserted on
geometry.

The `app` fixture now stubs `_autosize`, and a new
`test_the_window_sizes_itself_to_its_content` exercises the real one **once**,
asserting what is observable on an unmapped window: that geometry propagation
actually ran (`winfo_reqwidth() >= 720`, not the 200 an unrealized tree
reports) and that the documented floor was applied (`minsize() == (720, 560)`).
Deleting `update_idletasks()` from `_autosize` fails that test — verified by
running it against the stub, which reports `reqwidth 200, minsize (1, 1)`.

    tests/test_live_control_ui.py   36.7 s -> 6.0 s   (91 -> 92 tests)

Measured per-file, standalone, before/after, within minutes of each other:

    the five Tk modules together    67 s -> 10.7 s   (117 tests, all passing)

---

## Unreliable: one real find, fixed rather than deleted

**`test_policy_features.py::test_vector_meta_carries_normalization`** ran
`scripts/train_policy.py` in a subprocess and then did:

```python
if r.returncode != 0:                      # no cache checked out - skip
    import pytest; pytest.skip("needs data/policy_cache/hybrid")
```

This is exactly the "passes for the wrong reason" shape. `train_policy.py`
failing **for any reason at all — including the `KeyError: 'norm_mean'`
regression this test exists to catch** — read as "no cache" and went green.

It guards a documented 2026-08-24 incident ("every vector policy trained in
that window was unloadable"), so it stays. It now decides whether to skip
*before* spawning the subprocess, by checking that `data/policy_cache/hybrid`
is a non-empty directory, and asserts `returncode == 0` with the child's
stderr attached. Same coverage, no longer able to pass vacuously.

Verified against a real run: passes in 7.6 s, and is now the slowest single
test in the suite.

---

## Suspected but NOT removed

This list is the other half of the deliverable. Each of these looked like a
candidate and survived, with the reason.

**`tests/test_viewer_rim_color.py` (3 tests) — the closest thing to dead code
found.** `mountnav/viewer/rim_color.sample_rim_hsv` has **zero callers** in
`src/` or `scripts/`; `scripts/label_frames.py` (the pre-merge labeler) still
carries its own private `_sample_rim_hsv` copy, and `perception/dino_head.py`
only mentions the module in a comment. So the extraction happened and the
caller was never repointed. **Kept** because the module is still in the tree
and the tests describe it correctly — deleting the test while leaving the dead
function is strictly worse than either doing both or neither. The right fix is
to repoint `label_frames.py` at the module or delete both; that is a code
decision, not a test decision, and it costs 0.01 s to keep in the meantime.
Same reasoning for `viewer.courses.course_of` (superseded by
`resolve_courses`) and `viewer.takeover.takeover_frames` (mentioned only in a
docstring) — both are single dead helpers inside otherwise live modules.

**The three `skipif` guards in `test_policy_live_v2.py`** point at real files
under `data/models/hybrid/policies/` and `data/detections/`. That is a
disappearing-coverage hazard by construction. **Kept, untouched**: the file's
own header argues the case explicitly ("a skipif that quietly stops running is
how that class of bug returns") and deliberately follows the surviving
checkpoint rather than skipping. All three run green here — they are not
silently skipping today.

**`test_viewer_detector_config.py`'s `skip("no trained yolo for the hybrid
stage")`.** Same shape, much narrower: it skips only when the checkpoint is
genuinely absent, never on a failure. Fine as-is.

**`test_policy_chunked.py::test_a_slow_tick_that_expires_the_new_plan_does_not_crash_recording`
— now the second-slowest test at 2.7 s**, and it is 2.7 s because it paces six
frames at 0.45 s to exceed the plan's own 0.4 s span. That pacing *is* the
regression (a GPU stall or collision long enough to expire a plan on the tick
it was created). It could be cut to three frames for ~1.3 s, but that is
tuning someone else's guard for a 5% suite saving. **Kept.** Its
`assert logged, "a new plan should still have been logged"` already blocks the
`assert all(...)` below it from passing vacuously.

**The threaded/sleeping tests** in `test_viewer_cache_runner.py`,
`test_viewer_targeting_screen.py` and `test_live_control_ui.py`. Every one of
them polls against a generous deadline (5-15 s) rather than sleeping a fixed
amount and hoping, and each names the wedge it exists for — a Cancel button
that lies, a worker that dies in a thread nobody watches, a poll loop that
stops re-arming. **Kept, unchanged.**

**`picker._EXCLUDED` is process-global mutable state** that a `BooleanVar`
trace writes into, and no test resets it. Today nothing in the suite unchecks
an episode, so it stays empty and the suite is order-independent (verified:
reverse file order runs green). It is a latent order-dependence, not an active
one, and fixing it is a change to production state ownership rather than to a
test. **Flagged, not touched.**

**`viewer.courses._CENTROIDS`** is a module-level cache keyed by root path.
Tests key it by `tmp_path`, so it never collides — it just grows for the life
of the process. Harmless; noted.

**Duplicated coverage.** Looked for and not found. `test_viewer_courses.py`
and `test_viewer_course_filter.py` look like a pair but cover disjoint APIs
(`cluster`/`group_courses`/`label_coverage` versus
`resolve_courses`/`course_rows`/`plan_courses`), both of which have live
callers — `targeting_screen.py` and `picker.py` respectively.
`test_policy_live.py` and `test_policy_chunked.py` share test *names*
(`test_vector_kind_requires_runtime`) across two different runners
(`policy/live.py`, `policy/live_chunked.py`), which is parity, not duplication.

**Files declared off-limits** (`test_speed_control.py`,
`test_uinput_actuator.py`, `test_no_read_before_assign.py`, and the speed/rule
tests in `test_policy_chunked.py`) were not read for removal and not edited.

---

## How to reproduce the numbers

```bash
.venv/bin/python -m pytest -q                       # the suite
MOUNTNAV_TIMING=1 .venv/bin/python -m pytest -q \
    tests/test_viewer_course_filter.py              # the old (slow) layout path
MOUNTNAV_NO_GUI_TESTS=1 .venv/bin/python -m pytest -q   # 807 passed, 110 skipped
```

`MOUNTNAV_TIMING` is set with `setdefault`, so exporting it yourself still
wins — the escape hatch back to the instrumented behaviour is intact.
