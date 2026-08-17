"""Shared capture -> decode -> write loop, extracted 2026-08-16 from
scripts/record.py so the original one-shot CLI and a new persistent-grabber
UI (scripts/record_ui.py) can share exactly one recording path instead of
maintaining two copies - the same duplication concern that motivated
merging the labeler/viewer (docs/devlog.md, 2026-08-16).

Ownership split: this module owns *one episode's* capture loop only. The
`Grabber`/`InputReader` lifecycle (construction, the portal window-picker,
final `.close()`) is always the caller's responsibility, deliberately not
touched here - the whole point of the UI this enables is keeping both alive
across many episodes, paying their setup cost (and the portal picker) once.
"""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from time import perf_counter, sleep
from typing import Callable

from mountnav import fields as F
from mountnav.recorder.input_capture import InputReader
from mountnav.recorder.writer import EpisodeWriter
from mountnav.schemas import Action, Tick
from mountnav.telemetry.decoder import decode_strip

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def addon_version() -> str:
    toc = REPO_ROOT / "addon/MountNavTelemetry/MountNavTelemetry.toc"
    for line in toc.read_text().splitlines():
        if line.startswith("## Version:"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT
        ).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def record_episode(
    grabber, input_reader: InputReader, out_dir: Path, manifest_extra: dict,
    *, deadline: float | None = None, stop_event: threading.Event | None = None,
    on_tick: Callable[[int, float], None] | None = None,
) -> dict:
    """Runs the capture loop until `deadline` (a perf_counter() time) passes,
    `stop_event` is set, or KeyboardInterrupt - whichever comes first. At
    least one of `deadline`/`stop_event` should be given or this only stops
    on Ctrl-C. `manifest_extra` is merged with `resolution` (only knowable
    once the first frame arrives) to build the written manifest - same
    fields scripts/record.py always passed (course/mount/fov/addon_version/
    git_sha/backend). `on_tick(n_written, elapsed_s)` fires after every
    written tick so a UI can show live progress without polling a shared
    counter from another thread. Returns the closed manifest dict; raises
    FileExistsError if `out_dir` is already a non-empty directory, or
    RuntimeError if stopped before a single frame was captured.
    """
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} already exists and is not empty")

    def _should_stop() -> bool:
        if deadline is not None and perf_counter() >= deadline:
            return True
        return stop_event is not None and stop_event.is_set()

    writer: EpisodeWriter | None = None
    last_t = None
    n_written = 0
    t_start = perf_counter()

    try:
        while not _should_stop():
            image, t_capture = grabber.grab()
            if t_capture == last_t:
                sleep(0.001)  # no new frame yet, don't busy-spin
                continue
            last_t = t_capture

            decoded = decode_strip(image)
            telem = decoded.telem if decoded is not None else None
            seq = decoded.seq if decoded is not None else -1

            cropped = image[F.BLOCK_PX:]

            sample = input_reader.sample()
            action = Action(
                dyaw=sample.dyaw, dpitch=sample.dpitch, ability=sample.ability,
                source="human",
                # No D4 state machine runs during human recording (that's
                # Phase 3) - a human demonstrator is presumed to always have
                # the target in view, so VISIBLE is the honest default here.
                state="VISIBLE",
                mouse_left=sample.mouse_left, mouse_right=sample.mouse_right,
                keys_held=sample.keys_held,
            )
            tick = Tick(
                seq=seq, t_tick=t_capture, telem=telem,
                perception=None, target=None, action=action,
                stage_latency_ms={},
            )

            if writer is None:
                writer = EpisodeWriter(
                    out_dir, cropped.shape,
                    manifest={**manifest_extra,
                              "resolution": [cropped.shape[1], cropped.shape[0]]},
                )
            writer.write(cropped, tick)
            n_written += 1
            if on_tick is not None:
                on_tick(n_written, perf_counter() - t_start)
    except KeyboardInterrupt:
        pass

    if writer is None:
        raise RuntimeError("no frames captured")
    return writer.close()
