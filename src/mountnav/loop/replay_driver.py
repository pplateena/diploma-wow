"""Replay driver: the tick contract (§5.1) run over a recorded episode as a
single deterministic loop, not real OS threads (PROJECT.md §6 Phase 3).

§5.2: the loop body is identical for live and replay; only the frame source
and actuator differ. §5.1's two-thread async design (D2) exists to keep a
*live* 60Hz control loop from blocking on GPU inference - a real-time
concern that doesn't apply to replay, where the clock is explicitly
"simulated, as fast as possible" (§5.2), not wall-clock. So replay runs
perception, tracking, and pursuit inline, per tick, in order - which is
also what makes it deterministic and reproducible for offline
scoring/hyperparameter sweeps (§5.3). Real threads are a live-driver
(Phase 7) concern, not replay's.

`perception_delay_ticks` simulates the staleness a live async perception
thread's size-1 slot would produce (§5.1 step 3) without needing real
concurrency: the Perception computed at tick i is only handed to the
tracker at tick i + perception_delay_ticks. This is exactly what §5.3's
latency-sensitivity sweep needs later (artificially delay Perception by k
ticks, replot steering error vs k) - built in now since it costs nothing
extra here, not because the sweep itself is being run yet.

`detector_stride` runs the detector on only every Nth tick (default 1 =
every tick). Added once a second detector (`DinoRingDetector`, frozen
DINOv2) turned out to cost ~1s/frame on CPU (docs/devlog.md, 2026-08-07) -
a full multi-thousand-tick episode at stride 1 isn't practical to explore
with. Skipped ticks get `perception=None`, which the tracker already
handles via extrapolation - no special-casing needed here.

`always_run_on` forces the detector to run on specific tick indices
regardless of stride - manually-labeled frames (scripts/label_frames.py)
must always get a real detection when scoring against them, or
`ring_center_error` reports a "miss" that's actually just "stride skipped
this exact frame," which is a measurement bug, not a detector result
(caught this live, 2026-08-07: 32/35 labels came back as misses under
stride 15 purely because they landed on skipped ticks).
"""
from __future__ import annotations

from mountnav.actuation.base import Actuator
from mountnav.perception.base import Detector
from mountnav.planning.pursuit import PurePursuit
from mountnav.replay.reader import EpisodeReader
from mountnav.schemas import Action, Perception, Tick
from mountnav.tracking.tracker import Tracker


def run_replay(reader: EpisodeReader, detector: Detector, tracker: Tracker,
                pursuit: PurePursuit, actuator: Actuator,
                perception_delay_ticks: int = 0, detector_stride: int = 1,
                always_run_on: set[int] | None = None) -> list[Tick]:
    always_run_on = always_run_on or set()
    ticks: list[Tick] = []
    pending: list[Perception | None] = []  # perceptions computed but not yet "delivered"

    for i, frame in enumerate(reader):
        run_detector = (i % detector_stride == 0) or (i in always_run_on)
        pending.append(detector.detect(frame) if run_detector else None)
        perception = pending.pop(0) if len(pending) > perception_delay_ticks else None

        target = tracker.update(perception, frame.t_capture, frame.telem)
        dyaw, dpitch = pursuit.steer(target)
        action = Action(dyaw=dyaw, dpitch=dpitch, ability="none", source="pursuit_bc",
                         state=tracker.state, mouse_left=False, mouse_right=False, keys_held=())
        actuator.send(action)

        tick = Tick(seq=frame.seq, t_tick=frame.t_capture, telem=frame.telem,
                    perception=perception, target=target, action=action,
                    stage_latency_ms={"perception": perception.latency_ms if perception else 0.0})
        ticks.append(tick)

    return ticks
