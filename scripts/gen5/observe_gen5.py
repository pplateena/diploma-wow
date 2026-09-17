#!/usr/bin/env python3
"""gen5 stage 1 -> 2: run the detectors over an episode, keep everything.

The GPU half. Same contract as `scripts/perception/run.py` — every box the
detector emits at its loosest settings plus the FULL patch grid per head, so
any threshold, selection rule or fusion can be re-derived offline forever
without a GPU — but built for the way gen5 is actually recorded: three courses
x three flights, one course at a time, with this running on course N while the
owner flies course N+1.

    # what is left to do, per course — the progress view while recording
    .venv/bin/python -u scripts/gen5/observe_gen5.py --status

    # cache one course; safe to re-run any number of times
    .venv/bin/python -u scripts/gen5/observe_gen5.py --course wild

    # everything the plan names that is finished recording
    .venv/bin/python -u scripts/gen5/observe_gen5.py

Output, one directory per episode under `data/observations_gen5/`:

    observations.jsonl   boxes, preprocess, latency, losses, grid row indices
    grids.f32            (n_rows, gh*gw) float32 memmap of raw scores
    grids.json           grid shape and row order
    index.json           row -> (frame_idx, seq), and which rows are sentinel
    meta.json            weights identity, config, source fingerprint  [LAST]

The first four files are exactly what `perception_v2.record.read_observations`
already reads, so nothing downstream needs to learn a new format. `index.json`
is new and is the join table: `Observation.seq` is the capture counter, NOT
`frame_idx` (run21's frame 25 is seq 33103), and a positional join silently
misaligns.

## Incremental, resumable, and safe while recording continues

- `manifest.json` is written by `EpisodeWriter.close()`, so an episode still
  being recorded does not have one. **Its presence is the completeness
  signal**, and an episode without it is skipped, never half-read. The
  manifest's `n_frames`/`frame_shape` are then checked against the actual size
  of `frames.bin`, because a short `frames.bin` memmaps as zero-filled frames
  rather than failing.
- `meta.json` is written LAST, after the writer closes. A directory without it
  is a died-mid-episode run and is redone; so is one whose `grids.f32` is
  shorter than `grids.json` says. A truncated file is never reused.
- `meta.json` records a fingerprint of the episode it read (frame count, byte
  size, first/last seq). If the episode is later compacted or trimmed, the
  observations go `stale` and are redone — the same guard
  `mountnav.policy.frame_cache` keys on.

## Why the 144x256 frame cache is NOT used here

`data/frame_cache/144x256` makes policy training 5.3x faster because the
policy's input IS 144x256. Perception's is not: YOLO runs at imgsz 640 and
DINOv2 extracts patches at 252x448 (`DEFAULT_GRID_TARGET`). Feeding upscaled
144x256 frames would change every box and every patch score in the store, i.e.
it would not be the same measurement. The optimisation that transfers is the
*technique*, not the file: read frames in bulk, off the critical path. A
background prefetch thread keeps the next frames' 6 MB memmap reads overlapped
with the GPU work instead of serialised in front of it (`--prefetch 0` to
disable and measure the difference).

The two GPU optimisations already in the codebase are reused unchanged, since
they live inside `Observer`: ONE DINOv2 forward shared by both heads (12.01 ms
-> 5.83 ms for the pair) and ONE GPU->CPU transfer for all boxes rather than
per-box indexing (36.7 ms -> 8.9 ms at 38 boxes/frame).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen5_common import (  # noqa: E402
    DET_ROOT, DONE, MISSING, OBS_ROOT, add_selection_args, fingerprint,
    load_plan, obs_state, select_rows, status_report, write_index,
)

from mountnav.recorder.plan import generation_of  # noqa: E402
from mountnav.perception.dino_head import default_device  # noqa: E402
from mountnav.perception.trained_head import (  # noqa: E402
    TrainedHeadDetector, load_head,
)
from mountnav.perception.yolo_head import YoloRingDetector  # noqa: E402
from mountnav.perception_v2.config import PROVENANCE, PerceptionConfig  # noqa: E402
from mountnav.perception_v2.observe import Observer  # noqa: E402
from mountnav.perception_v2.record import ObservationWriter  # noqa: E402
from mountnav.recorder.writer import read_episode, stored_ticks  # noqa: E402
from mountnav.schemas import Frame  # noqa: E402
from mountnav.stages import model_path  # noqa: E402

CLASSES = ("current", "next")


def weights_id(path: Path) -> dict:
    if not path.exists():
        return {"name": path.name, "md5": None}
    return {"name": path.name, "md5": hashlib.md5(path.read_bytes()).hexdigest()}


def detector_identity(provenance: dict) -> str:
    """The part of the provenance that must not vary inside one store. Two
    detector generations mixed in one directory is what made "which detections
    was this trained on" unanswerable in v1."""
    return json.dumps({k: provenance.get(k) for k in ("yolo", "heads", "config")},
                      sort_keys=True)


def check_store_identity(root: Path, provenance: dict, allow_mixed: bool) -> None:
    """One store, one detector generation. Recorded on the first run and
    enforced on every later one, because the point of caching a course while
    the next is flown is that all nine flights end up comparable."""
    root.mkdir(parents=True, exist_ok=True)
    marker = root / "_store.json"
    want = detector_identity(provenance)
    if not marker.exists():
        marker.write_text(json.dumps(provenance, indent=2))
        return
    have = detector_identity(json.loads(marker.read_text()))
    if have == want or allow_mixed:
        if have != want:
            print("WARNING: --allow-mixed — this store now holds two detector "
                  "generations; every comparison across it is invalid")
        return
    raise SystemExit(
        f"{root} was built with different weights/config than the ones loaded "
        f"now.\n  store: {have}\n  now:   {want}\n"
        f"Use a fresh --out-root for the new detectors (no cross-variant "
        f"fallback), or --allow-mixed if you really mean to mix them.")


class Prefetcher:
    """Reads frames ahead of the detector on a background thread.

    `np.array`, not `np.asarray`: a memmap slice is a VIEW, so without the copy
    the 6 MB disk read happens inside the first detector call and is recorded
    as its latency (measured 2026-08-25: yolo appeared to cost 45 ms instead of
    ~6 ms). Doing that copy HERE, one queue slot ahead, is what takes it off
    the critical path entirely.
    """

    def __init__(self, frames, idx: list[int], depth: int = 4) -> None:
        self._q: queue.Queue = queue.Queue(maxsize=max(1, depth))
        self._stop = threading.Event()
        self._err: BaseException | None = None
        self._t = threading.Thread(
            target=self._run, args=(frames, idx), daemon=True)
        self._t.start()

    def _run(self, frames, idx) -> None:
        try:
            for i in idx:
                if self._stop.is_set():
                    break
                self._q.put((i, np.array(frames[i])))
        except BaseException as exc:      # surfaced on the consumer thread
            self._err = exc
        finally:
            self._q.put(None)

    def __iter__(self):
        while True:
            item = self._q.get()
            if item is None:
                break
            yield item
        if self._err is not None:
            raise self._err

    def close(self) -> None:
        self._stop.set()
        try:
            while self._q.get_nowait() is not None:
                pass
        except queue.Empty:
            pass
        self._t.join(timeout=2.0)


def observe_episode(obs: Observer, ep_dir: Path, out: Path, fp,
                    provenance: dict, limit: int = 0,
                    prefetch: int = 4) -> dict:
    """One episode, start to finish. Returns the stats line's numbers."""
    _manifest, frames, ticks = read_episode(ep_dir)
    # `frames` is tick-addressed (recorder.writer.read_episode). A pruned
    # DAgger episode stores frames for a subset of ticks only, so observe
    # exactly those: `i` below is a TICK index for dense and sparse episodes
    # alike, which is what index.json's `frame_idx` has always meant.
    n_all = min(len(frames), len(ticks))
    idx = [int(i) for i in stored_ticks(frames) if i < n_all][:limit or None]
    gh, gw = obs.grid_shape

    # a half-finished directory from a previous kill is replaced wholesale,
    # never appended to
    writer = ObservationWriter(out, gh=gh, gw=gw)
    rows_frame: list[int] = []
    rows_seq: list[int] = []
    rows_gt: list[float | None] = []
    n_boxes = 0
    t0 = time.perf_counter()
    src = Prefetcher(frames, idx, prefetch) if prefetch else None
    try:
        stream = iter(src) if src else ((i, np.array(frames[i])) for i in idx)
        for k, (i, image) in enumerate(stream):
            tick = ticks[i]
            o = obs.observe(Frame(seq=tick.seq, t_capture=tick.t_tick,
                                  image=image, telem=tick.telem))
            n_boxes += len(o.boxes)
            writer.write(o)
            rows_frame.append(i)
            rows_seq.append(int(tick.seq))
            rows_gt.append(getattr(tick.telem, "game_time", None)
                           if tick.telem is not None else None)
            if k and k % 500 == 0:
                el = time.perf_counter() - t0
                print(f"  {ep_dir.name}: {k}/{len(idx)}  "
                      f"{el / k * 1000:.1f} ms/frame", flush=True)
    finally:
        if src:
            src.close()
        grid_meta = writer.close()
    dt = time.perf_counter() - t0

    # index BEFORE meta: meta.json is the done-marker and must be the last
    # thing that lands, so a kill between the two reads back as `partial`
    write_index(out, rows_frame, rows_seq, rows_gt)
    n = len(rows_frame)
    n_sent = sum(1 for s in rows_seq if s == -1)
    (out / "meta.json").write_text(json.dumps({
        **provenance,
        "episode": ep_dir.name,
        # The generation of the RECORDING, read off its own name - `g6` for an
        # atlas episode, whatever the detectors were trained on.
        "episode_generation": generation_of(ep_dir.name),
        "frames": n,
        "n_rows": grid_meta["n_rows"],
        "n_sentinel_seq": n_sent,
        "mean_boxes_per_frame": n_boxes / max(n, 1),
        "seconds": dt,
        "ms_per_frame": dt / max(n, 1) * 1000.0,
        "source": fp.as_dict(),
    }, indent=2))
    return {"frames": n, "sentinel": n_sent, "boxes": n_boxes, "seconds": dt,
            "bytes": sum(f.stat().st_size for f in out.iterdir())}


def build_observer(stage: str, yolo_weights: str, head_template: str,
                   device: str | None) -> tuple[Observer, dict]:
    device = device or default_device()
    yolo_w = model_path(yolo_weights, stage)
    if not yolo_w.exists():
        raise SystemExit(f"no YOLO weights at {yolo_w} (stage {stage!r}); "
                         f"there is deliberately no cross-stage fallback")
    yolo = YoloRingDetector(yolo_w)
    heads, head_w = {}, {}
    for cls in CLASSES:
        p = model_path(head_template.format(cls=cls), stage)
        if not p.exists():
            raise SystemExit(f"no head for {cls!r} at {p} (stage {stage!r})")
        heads[cls] = TrainedHeadDetector(load_head(p), device=device)
        head_w[cls] = weights_id(p)

    cfg = PerceptionConfig()
    observer = Observer(yolo, heads, cfg)
    provenance = {
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        # WHICH GENERATION'S DETECTORS: this is store-level provenance and must
        # not vary inside one store. It used to be a literal "gen5", which read
        # as the generation of the DATA -- so every atlas (g6) observation store
        # claimed gen5. The episode's own generation is recorded per episode
        # below as `episode_generation`.
        "detector_stage": stage,
        "weights_stage": stage,
        "format": "perception_v2 stage-2 observations (raw boxes + full grids)",
        "yolo": weights_id(yolo_w),
        "heads": head_w,
        "config": {k: getattr(cfg, k) for k in PROVENANCE},
        "config_provenance": {k: vars(v) for k, v in PROVENANCE.items()},
        "device": str(device),
    }
    return observer, provenance


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_selection_args(ap)
    ap.add_argument("--out-root", type=Path, default=OBS_ROOT)
    ap.add_argument("--det-root", type=Path, default=DET_ROOT,
                    help="only read, for the --status `emit` column")
    ap.add_argument("--stage", default="hybrid",
                    help="which stage's detector checkpoints to run. Recorded "
                         "in meta.json; no fallback to another stage.")
    ap.add_argument("--yolo-weights", default="yolo/yolo_2class.pt")
    ap.add_argument("--head-template", default="heads/dino_head_{cls}.pt")
    ap.add_argument("--device", default=None)
    ap.add_argument("--prefetch", type=int, default=4,
                    help="frames read ahead on a background thread "
                         "(0 disables; each slot holds one full frame)")
    ap.add_argument("--limit", type=int, default=0,
                    help="first N frames of each episode — benchmarking only, "
                         "the result is a partial store")
    ap.add_argument("--force", action="store_true",
                    help="redo episodes that are already done")
    ap.add_argument("--allow-mixed", action="store_true",
                    help="permit a store holding two detector generations")
    args = ap.parse_args(argv)

    plan = load_plan(args.plan)
    rows = select_rows(plan, args.course, args.episodes, args.section)
    if not rows:
        raise SystemExit("selection matched no plan rows")

    if args.status:
        for line in status_report(rows, args.episodes_root, args.out_root,
                                  args.det_root, detail=args.detail):
            print(line)
        return 0

    # what actually needs doing, decided BEFORE the models are loaded so a
    # no-op run costs nothing and can be looped from a watch script
    todo, skipped, waiting = [], [], []
    for r in rows:
        ep = Path(args.episodes_root) / r.run_hint
        if not ep.is_dir():
            continue
        fp = fingerprint(ep)
        if fp is None:
            waiting.append(r.run_hint)          # no manifest.json yet
            continue
        state = obs_state(Path(args.out_root) / r.run_hint, fp)
        if state == DONE and not args.force:
            skipped.append(r.run_hint)
            continue
        todo.append((r, ep, fp, state))

    print(f"gen5 observe: {len(rows)} planned, {len(skipped)} already done, "
          f"{len(waiting)} still recording, {len(todo)} to do")
    for r, _ep, _fp, state in todo:
        if state != MISSING:
            print(f"  {r.run_hint}: {state} — redoing")
    for name in waiting:
        print(f"  {name}: no manifest.json yet (recording?) — skipping")
    if not todo:
        return 0

    observer, provenance = build_observer(args.stage, args.yolo_weights,
                                          args.head_template, args.device)
    gh, gw = observer.grid_shape
    print(f"device={provenance['device']}  grid={gh}x{gw}  classes={CLASSES}")
    print(f"config: conf={observer.config.yolo_conf} iou={observer.config.yolo_iou} "
          f"max_det={observer.config.yolo_max_det}")
    check_store_identity(Path(args.out_root), provenance, args.allow_mixed)

    t_all = time.perf_counter()
    n_frames = 0
    for r, ep, fp, _state in todo:
        out = Path(args.out_root) / r.run_hint
        print(f"START {r.run_hint} ({r.course}/{r.section}) "
              f"{time.strftime('%H:%M:%S')}", flush=True)
        s = observe_episode(observer, ep, out, fp, provenance,
                            limit=args.limit, prefetch=args.prefetch)
        n_frames += s["frames"]
        print(f"DONE {r.run_hint} exit=0  {s['frames']} frames "
              f"({s['sentinel']} sentinel seq), "
              f"{s['boxes'] / max(s['frames'], 1):.1f} boxes/frame, "
              f"{s['seconds']:.1f}s, "
              f"{s['seconds'] / max(s['frames'], 1) * 1000:.1f} ms/frame, "
              f"{s['bytes'] / 1e6:.1f} MB", flush=True)
    dt = time.perf_counter() - t_all
    print(f"\n{len(todo)} episodes, {n_frames} frames in {dt:.1f}s "
          f"({dt / max(n_frames, 1) * 1000:.2f} ms/frame overall) -> {args.out_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
