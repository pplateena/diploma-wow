"""Running the perception cache from the UI - explicitly, and cancellably
(2026-08-26).

Filling the cache is two steps the user has been running by hand before any
frame can be picked:

    scripts/perception/run.py    stage 1->2, THE GPU PASS (observe)
    scripts/perception/emit.py   stage 2->4, pure, cheap (select + emit)

## Subprocess, not import

Deliberate. Three reasons, in order of weight:

1. **It is GPU work and the user may be flying.** A subprocess can be
   *killed*; an import cannot. Cancellation is the whole safety property
   here, and it has to be real rather than a flag the loop might check.
2. Importing `perception_v2` into the labeler would load torch into the UI
   process - the labeler's one durable advantage is that a targeted session
   never constructs a detector, which is what makes it safe to label while
   training holds the card.
3. `scripts/perception/*` is owned elsewhere. Calling it keeps one
   implementation of the pipeline instead of a second that drifts.

The selection LOGIC went the other way - lifted into `viewer/targeting.py`
rather than shelled out - because that is pure JSON reading with no device,
and shelling out to a fixed CLI is precisely the hardcoding this round
exists to remove. GPU work: subprocess. Pure logic: lift.

## Never implicit

There is no autostart, no "cache on demand when a frame is missing", and no
retry. A job starts because someone pressed a button, and the button says
what it will run. A cache that fills itself is a GPU allocation nobody
agreed to.
"""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

#: Interpreter every step runs under. The project's venv, never a bare
#: `python3` - GPU torch and the exact dependency set exist only there.
VENV_PYTHON = ".venv/bin/python"


@dataclass
class Step:
    """One subprocess in a job."""
    name: str
    argv: list[str]

    @property
    def shown(self) -> str:
        return " ".join(shlex.quote(a) for a in self.argv)


def observe_step(episodes: list[str], stage: str = "hybrid",
                 out_root: str | None = None,
                 yolo_weights: str | None = None,
                 head_template: str | None = None,
                 force: bool = False) -> Step:
    """The GPU pass. `--yolo-weights`/`--head-template` are what let a
    candidate detector be observed side by side with the live one instead of
    overwriting it (devlog 2026-08-26 04:39: overwriting would silently
    invalidate the 14 v2 checkpoints that carry its md5)."""
    argv = [VENV_PYTHON, "-u", "scripts/perception/run.py", *episodes,
            "--stage", stage]
    if out_root:
        argv += ["--out-root", out_root]
    if yolo_weights:
        argv += ["--yolo-weights", yolo_weights]
    if head_template:
        argv += ["--head-template", head_template]
    if force:
        argv += ["--force"]
    return Step("observe (GPU)", argv)


def emit_step(episodes: list[str], stage: str = "hybrid",
              obs_root: str | None = None, out_root: str | None = None,
              floor_current: float | None = None,
              floor_next: float | None = None,
              patch_min_score: float | None = None,
              force: bool = False) -> Step:
    """Stage 2->4. No GPU: pure `select()` + `emit()` over stored evidence,
    which is why re-deriving under different params costs minutes rather
    than another observe pass."""
    argv = [VENV_PYTHON, "-u", "scripts/perception/emit.py", "--stage", stage]
    if episodes:
        argv += ["--episodes", *episodes]
    if obs_root:
        argv += ["--obs-root", obs_root]
    if out_root:
        argv += ["--out-root", out_root]
    if floor_current is not None:
        argv += ["--floor-current", str(floor_current)]
    if floor_next is not None:
        argv += ["--floor-next", str(floor_next)]
    if patch_min_score is not None:
        argv += ["--patch-min-score", str(patch_min_score)]
    if force:
        argv += ["--force"]
    return Step("emit (cpu)", argv)


@dataclass
class CacheJob:
    """A sequence of steps, run in a worker thread, killable at any point.

    Output is streamed line by line to `on_line`; the caller marshals those
    onto the UI thread. Nothing here touches Tk.
    """
    steps: list[Step]
    cwd: Path = field(default_factory=Path)
    _proc: subprocess.Popen | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _cancelled: bool = field(default=False, init=False)
    _done: bool = field(default=False, init=False)
    returncode: int | None = field(default=None, init=False)
    current: str = field(default="", init=False)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def start(self, on_line: Callable[[str], None],
              on_done: Callable[[int | None], None]) -> None:
        """Begin. Refuses to start twice - a second GPU pass launched by a
        double-click is exactly the allocation nobody agreed to."""
        if self.running:
            raise RuntimeError("job already running")
        self._cancelled = False
        self._done = False
        self._thread = threading.Thread(
            target=self._run, args=(on_line, on_done), daemon=True)
        self._thread.start()

    def _run(self, on_line, on_done) -> None:
        code: int | None = 0
        for step in self.steps:
            if self._cancelled:
                code = None
                break
            self.current = step.name
            on_line(f"START {step.name}: {step.shown}")
            try:
                code = self._run_step(step, on_line)
            except OSError as exc:
                on_line(f"FAILED to launch {step.name}: {exc}")
                code = -1
            on_line(f"DONE {step.name} exit={code}")
            if code:
                break
        self.returncode = code
        self._done = True
        self.current = ""
        on_done(code)

    def _run_step(self, step: Step, on_line) -> int | None:
        if self._cancelled:
            return None
        # own process group, so cancelling kills the whole tree - a bare
        # terminate() on the launcher leaves the real work running, which is
        # the failure mode that makes a "cancel" button a lie
        self._proc = subprocess.Popen(
            step.argv, cwd=str(self.cwd) or None, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1,
            start_new_session=True)
        # `cancel()` running between the check above and this line found
        # `_proc is None`, had nothing to kill, and returned - so the pass it
        # was cancelling would have started anyway and run to completion.
        # Measured as a 5 s window in test; for an observe pass it is the
        # whole GPU pass, launched by the press meant to stop it.
        if self._cancelled:
            self.cancel()
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            on_line(line.rstrip())
        self._proc.wait()
        code = self._proc.returncode
        self._proc = None
        return code

    def cancel(self) -> None:
        """Kill the running step and skip the rest.

        SIGTERM to the process GROUP, then SIGKILL if it does not go: a
        torch process mid-CUDA-call regularly ignores the first."""
        self._cancelled = True
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()


def build_job(episodes: list[str], stage: str, *, observe: bool, emit: bool,
              out_root: str | None = None, obs_root: str | None = None,
              yolo_weights: str | None = None, head_template: str | None = None,
              floor_current: float | None = None, floor_next: float | None = None,
              patch_min_score: float | None = None,
              force: bool = False, cwd: Path | None = None) -> CacheJob:
    """The job for one scope. `observe` is the GPU half and is opt-in
    separately from `emit`, because re-emitting under new thresholds is the
    common case and must not drag a GPU pass along with it."""
    steps: list[Step] = []
    if observe:
        steps.append(observe_step(episodes, stage, out_root=obs_root,
                                  yolo_weights=yolo_weights,
                                  head_template=head_template, force=force))
    if emit:
        steps.append(emit_step(episodes, stage, obs_root=obs_root,
                               out_root=out_root, floor_current=floor_current,
                               floor_next=floor_next,
                               patch_min_score=patch_min_score, force=force))
    return CacheJob(steps=steps, cwd=cwd or Path.cwd())
