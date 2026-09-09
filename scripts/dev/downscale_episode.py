#!/usr/bin/env python3
"""Copy an episode to half resolution, for archival rather than training.

WHY THIS EXISTS
---------------
Three g5 courses were flown twice. Only one run of each is wanted for training;
the other is kept because a clean-optimal flight is expensive to produce and
cheap to keep, but not at 1920x1072 -- the duplicates are 42.5 GiB between them.

960 is the resolution to keep them at because it is the largest any machine
consumer reads: `train_yolo.py --imgsz` defaults to 960, DINO uses 252x448, the
policy 144x256 (docs/RECORDER_FREEZE.md section 4). Anything above 960 serves
human labelling and future higher-resolution detectors only, and an archived
duplicate serves neither.

1920x1072 -> 960x536 is an exact halving in both axes, so `INTER_AREA` is a
clean 2x2 box average: no resampling phase, no interpolation artifacts, and the
result is deterministic, which is what makes the verification below meaningful.

WHAT IS AND IS NOT COPIED
-------------------------
`ticks.jsonl` is copied byte for byte -- it is the record of what happened and
it is text. `manifest.json` is copied with `frame_shape` updated and provenance
fields added, so an archived episode can never be mistaken for a recording made
at this resolution.

**This is not a training tier.** The frozen format says raw frames are a
staging tier deletable once labels, detections and the frame cache exist; this
is a different thing -- a permanent low-resolution keepsake of a flight that
will not be trained on. It is not a substitute for any of those derivatives.

VERIFY BEFORE DELETING
----------------------
`--verify` re-derives a sample of frames from the source and compares them to
what was written, while both copies still exist. That is the
`extract_vision_store.py` / `verify_vision_store.py` pattern, and the reason it
exists: the check can never be run again after the source is gone. This script
never deletes anything.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np

CHUNK = 64          # frames held in memory at once
HEARTBEAT_S = 30.0


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def downscale(src: Path, dst: Path, factor: int, verify_n: int) -> int:
    man = json.loads((src / "manifest.json").read_text())
    h, w, c = man["frame_shape"]
    n = man["n_frames"]
    if h % factor or w % factor:
        log(f"ABORT {src.name}: {h}x{w} is not divisible by {factor}; an exact "
            f"box average is the only reason this is lossless-ish")
        return 2
    nh, nw = h // factor, w // factor

    srcbin = src / "frames.bin"
    expect = n * h * w * c
    if srcbin.stat().st_size != expect:
        log(f"ABORT {src.name}: frames.bin is {srcbin.stat().st_size} bytes, "
            f"manifest implies {expect}")
        return 2

    dst.mkdir(parents=True, exist_ok=True)
    a = np.memmap(srcbin, dtype=np.uint8, mode="r", shape=(n, h, w, c))
    out = np.memmap(dst / "frames.bin", dtype=np.uint8, mode="w+",
                    shape=(n, nh, nw, c))

    log(f"START downscale {src.name}  {n} frames  {w}x{h} -> {nw}x{nh}")
    t0 = last = time.time()
    for i in range(0, n, CHUNK):
        j = min(i + CHUNK, n)
        for k in range(i, j):
            out[k] = cv2.resize(a[k], (nw, nh), interpolation=cv2.INTER_AREA)
        if time.time() - last >= HEARTBEAT_S:
            done = j / n
            el = time.time() - t0
            log(f"[HB {time.strftime('%H:%M:%S')}] IN PROGRESS - {src.name} "
                f"{done * 100:.0f}% - {el / 60:.1f}m elapsed - "
                f"eta {(el / max(done, 1e-9) - el) / 60:.1f}m")
            last = time.time()
    out.flush()

    man_out = dict(man)
    man_out["frame_shape"] = [nh, nw, c]
    man_out["archived_from"] = src.name
    man_out["archived_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    man_out["downscale_factor"] = factor
    man_out["archive_note"] = (
        "Half-resolution archive copy. Kept as a record of the flight, NOT for "
        "training: 960 is the largest resolution any machine consumer reads, "
        "and this episode is a duplicate that was not chosen for the training "
        "set. Not a substitute for the frame cache, the detections cache or the "
        "vision store.")
    (dst / "manifest.json").write_text(json.dumps(man_out, indent=2) + "\n")
    shutil.copy2(src / "ticks.jsonl", dst / "ticks.jsonl")
    for extra in ("policy.jsonl", "policy_full.jsonl"):
        if (src / extra).exists():
            shutil.copy2(src / extra, dst / extra)

    ok = True
    if verify_n:
        idxs = np.linspace(0, n - 1, min(verify_n, n)).astype(int)
        bad = 0
        for k in idxs:
            want = cv2.resize(a[k], (nw, nh), interpolation=cv2.INTER_AREA)
            if not np.array_equal(want, out[k]):
                bad += 1
        ok = bad == 0
        log(f"  verify: {len(idxs)} sampled frames re-derived from the source, "
            f"{bad} mismatched")
    del a, out

    size_in = srcbin.stat().st_size
    size_out = (dst / "frames.bin").stat().st_size
    log(f"DONE downscale {src.name} exit={0 if ok else 1}  "
        f"{size_in / 2**30:.1f}G -> {size_out / 2**30:.1f}G "
        f"({size_in / size_out:.1f}x smaller) in {(time.time() - t0) / 60:.1f}m")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+", help="episode directory names")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--out-root", type=Path, default=Path("data/archive"))
    ap.add_argument("--factor", type=int, default=2)
    ap.add_argument("--verify", type=int, default=24,
                    help="frames to re-derive and compare (0 to skip)")
    args = ap.parse_args()

    rc = 0
    for name in args.episodes:
        src = args.episodes_root / name
        if not src.is_dir():
            log(f"SKIP {name}: not a directory")
            rc = max(rc, 2)
            continue
        rc = max(rc, downscale(src, args.out_root / name, args.factor, args.verify))
    log(f"DONE downscale-all exit={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
