"""Running the perception cache from the UI (2026-08-26).

Filling the cache is a GPU pass, and the user may be flying while the
labeler is open. Three properties make that safe, and all three are pinned
here:

1. **Nothing is implicit.** A job runs because someone pressed a button; a
   `CacheJob` that has not been started has done nothing.
2. **The GPU half is opt-in separately from the cheap half.** Re-emitting
   under new thresholds is the common case (`select()` + `emit()` are pure
   functions over stored evidence) and must not drag an observe pass along.
3. **Cancel kills the real work**, not just the launcher - SIGTERM to the
   process GROUP, then SIGKILL, since a torch process mid-CUDA-call
   regularly ignores the first.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from mountnav.viewer.cache_runner import (
    VENV_PYTHON, CacheJob, Step, build_job, emit_step, observe_step,
)


def _run(job: CacheJob, timeout: float = 20.0) -> tuple[list[str], list]:
    lines: list[str] = []
    done: list = []
    finished = threading.Event()

    def on_done(code) -> None:
        done.append(code)
        finished.set()

    job.start(on_line=lines.append, on_done=on_done)
    assert finished.wait(timeout), "job never finished"
    return lines, done


# --- what gets run ----------------------------------------------------------

def test_the_gpu_half_is_opt_in_separately_from_the_cheap_half():
    assert [s.name for s in build_job(["run1"], "hybrid", observe=True,
                                      emit=True).steps] == ["observe (GPU)",
                                                            "emit (cpu)"]
    assert [s.name for s in build_job(["run1"], "hybrid", observe=False,
                                      emit=True).steps] == ["emit (cpu)"]
    # nothing ticked is nothing to run, not a default pass
    assert build_job(["run1"], "hybrid", observe=False, emit=False).steps == []


def test_every_step_runs_under_the_projects_own_interpreter():
    """GPU torch and the exact dependency set exist only in the venv - a
    bare `python3` would either fail or, worse, run a different stack."""
    for step in build_job(["run1"], "hybrid", observe=True, emit=True).steps:
        assert step.argv[:2] == [VENV_PYTHON, "-u"]


def test_the_scope_reaches_both_scripts_in_the_shape_each_takes():
    """`run.py` takes episodes positionally, `emit.py` behind `--episodes` -
    getting that wrong silently runs over EVERY episode."""
    observe, emit = build_job(["run21", "run22"], "hybrid", observe=True,
                              emit=True).steps
    assert observe.argv[3:5] == ["run21", "run22"]
    assert "--episodes" in emit.argv
    i = emit.argv.index("--episodes")
    assert emit.argv[i + 1:i + 3] == ["run21", "run22"]


def test_optional_flags_appear_only_when_given():
    plain = emit_step([], "hybrid")
    assert "--floor-current" not in plain.argv and "--force" not in plain.argv
    tuned = emit_step(["run1"], "hybrid", floor_current=0.2, floor_next=0.4,
                      patch_min_score=0.9, out_root="data/detections/hybrid_lab2",
                      force=True)
    for flag, value in (("--floor-current", "0.2"), ("--floor-next", "0.4"),
                        ("--patch-min-score", "0.9"),
                        ("--out-root", "data/detections/hybrid_lab2")):
        assert tuned.argv[tuned.argv.index(flag) + 1] == value
    assert "--force" in tuned.argv


def test_a_candidate_detector_is_observed_beside_the_live_one():
    """Overwriting the live weights would silently invalidate the 14 v2
    checkpoints that carry their md5 (devlog 2026-08-26 04:39), so a
    candidate gets its own weights AND its own root."""
    step = observe_step(["run1"], "hybrid", yolo_weights="yolo/yolo_2class_lab2.pt",
                        head_template="heads_lab2/dino_head_{cls}.pt",
                        out_root="data/observations/hybrid_lab2")
    assert step.argv[step.argv.index("--yolo-weights") + 1] == "yolo/yolo_2class_lab2.pt"
    assert step.argv[step.argv.index("--head-template") + 1] == \
        "heads_lab2/dino_head_{cls}.pt"
    assert step.argv[step.argv.index("--out-root") + 1] == "data/observations/hybrid_lab2"


def test_the_shown_command_is_the_command():
    """The button says what it will run; a display that drifts from argv is
    worse than none."""
    step = Step("x", ["a", "b c", "d"])
    assert step.shown == "a 'b c' d"


# --- running ----------------------------------------------------------------

def test_a_job_that_was_never_started_has_done_nothing():
    job = CacheJob(steps=[Step("never", ["false"])])
    assert not job.running and not job.cancelled and job.returncode is None


def test_output_is_streamed_and_the_exit_code_reported():
    job = CacheJob(steps=[Step("echo", ["sh", "-c", "echo one; echo two"])])
    lines, done = _run(job)
    assert "one" in lines and "two" in lines
    assert done == [0] and job.returncode == 0
    assert lines[0].startswith("START echo:") and lines[-1] == "DONE echo exit=0"


def test_a_failing_step_stops_the_ones_after_it():
    """Emitting from observations a failed observe never wrote would produce
    a variant directory that looks complete and is not."""
    job = CacheJob(steps=[Step("fails", ["sh", "-c", "exit 3"]),
                          Step("never", ["sh", "-c", "echo SHOULD_NOT_RUN"])])
    lines, done = _run(job)
    assert done == [3] and not any("SHOULD_NOT_RUN" in ln for ln in lines)


def test_a_step_that_cannot_launch_is_reported_not_raised():
    job = CacheJob(steps=[Step("missing", ["./no_such_binary_at_all"])])
    lines, done = _run(job)
    assert done == [-1] and any("FAILED to launch" in ln for ln in lines)


def test_starting_a_running_job_twice_is_refused():
    """A second GPU pass launched by a double-click is exactly the
    allocation nobody agreed to."""
    job = CacheJob(steps=[Step("slow", ["sh", "-c", "sleep 2"])])
    job.start(on_line=lambda _l: None, on_done=lambda _c: None)
    try:
        with pytest.raises(RuntimeError):
            job.start(on_line=lambda _l: None, on_done=lambda _c: None)
    finally:
        job.cancel()


def test_cancel_kills_the_whole_tree_not_just_the_launcher(tmp_path):
    """The failure mode that makes a Cancel button a lie: `terminate()` on
    the launcher returns instantly while the real work keeps holding the
    GPU. The step here backgrounds a child exactly as a shell wrapper
    would, and the child has to be dead afterwards."""
    pidfile = tmp_path / "child.pid"
    job = CacheJob(steps=[Step(
        "tree", ["sh", "-c", f"sleep 30 & echo $! > {pidfile}; wait"])])
    lines: list[str] = []
    finished = threading.Event()
    job.start(on_line=lines.append, on_done=lambda _c: finished.set())

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not pidfile.exists():
        time.sleep(0.02)
    assert pidfile.exists(), "the child never started"
    child = int(pidfile.read_text().strip())
    os.kill(child, 0)                       # alive before the cancel

    job.cancel()
    assert finished.wait(15), "cancel did not end the job"
    assert job.cancelled

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except (ProcessLookupError, PermissionError):
            break
        time.sleep(0.05)
    else:
        pytest.fail(f"grandchild {child} survived the cancel")


def test_cancelling_stops_the_running_step_and_skips_the_rest():
    job = CacheJob(steps=[Step("first", ["sh", "-c", "echo GOING; sleep 30"]),
                          Step("second", ["sh", "-c", "echo SHOULD_NOT_RUN"])])
    lines: list[str] = []
    finished = threading.Event()
    job.start(on_line=lines.append, on_done=lambda _c: finished.set())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and "GOING" not in lines:
        time.sleep(0.02)
    assert "GOING" in lines, "the first step never started"
    job.cancel()
    assert finished.wait(15)
    assert not any("SHOULD_NOT_RUN" in ln for ln in lines)


def test_cancelling_before_a_step_spawns_does_not_let_it_run_anyway():
    """Regression, and the expensive one. `cancel()` arriving in the window
    between "about to launch" and Popen found `_proc is None`, had nothing
    to kill, and returned - so the step started regardless and ran to
    completion. Measured at a 5 s window here; for an observe pass that is
    the entire GPU pass, launched by the press meant to stop it."""
    job = CacheJob(steps=[Step("first", ["sh", "-c", "sleep 30"]),
                          Step("second", ["sh", "-c", "echo SHOULD_NOT_RUN"])])
    lines: list[str] = []
    finished = threading.Event()
    t0 = time.monotonic()
    job.start(on_line=lines.append, on_done=lambda _c: finished.set())
    job.cancel()                     # immediately, racing the spawn
    assert finished.wait(15)
    assert time.monotonic() - t0 < 10, "the cancelled step ran to completion"
    assert not any("SHOULD_NOT_RUN" in ln for ln in lines)


def test_cancelling_an_idle_job_is_harmless():
    job = CacheJob(steps=[Step("never", ["true"])])
    job.cancel()
    assert job.cancelled and not job.running


def test_the_job_runs_where_it_is_told(tmp_path):
    """Every path the two scripts take is repo-relative, so the cwd is the
    whole of their addressing."""
    job = CacheJob(steps=[Step("pwd", ["sh", "-c", "pwd"])], cwd=Path(tmp_path))
    lines, _done = _run(job)
    assert str(tmp_path) in "\n".join(lines)
