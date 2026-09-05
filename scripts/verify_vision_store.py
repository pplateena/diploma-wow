#!/usr/bin/env python3
"""Prove `data/vision/` is a faithful copy, while the sources still exist.

This is the gate on the 2026-09-02 retirement: ~971 GB of episodes are to be
deleted, and the labelled frames inside them were lifted into `data/vision/`
first. Once the episodes are gone this check can never be run again, so it
runs BEFORE any deletion and compares actual pixels, not counts.

For every row of the store it re-opens the source episode and asserts:

  - the row's bytes equal the source frame's bytes, exactly (no tolerance --
    this is a memmap copy, not a re-encode, so anything but equality is a bug)
  - the recorded `seq` still matches `Tick.seq` at the recorded `frame_idx`
  - the boxes in `index.jsonl` still match the label file

Exit 0 only if every row passes and every label is accounted for. Anything
else exits non-zero and names the rows, because a partial pass is not a pass
when the next step is irreversible.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

DEFAULT_STORE = Path("data/vision")
DEFAULT_EPISODES = Path("data/episodes")
DEFAULT_LABELS = Path("data/labels/hybrid/ring_bboxes.json")


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", type=Path, default=DEFAULT_STORE)
    ap.add_argument("--episodes-root", type=Path, default=DEFAULT_EPISODES)
    ap.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    args = ap.parse_args()

    man = json.loads((args.store / "manifest.json").read_text())
    h, w, c = man["frame_shape"]
    n = man["n_frames"]
    index = [json.loads(l) for l in
             (args.store / "index.jsonl").read_text().splitlines()]
    _log(f"START verify-vision-store  {n} rows, frame_shape {(h, w, c)}")

    if len(index) != n:
        _log(f"FAIL: manifest says {n} frames, index.jsonl has {len(index)}")
        return 2

    size = (args.store / "frames.bin").stat().st_size
    if size != n * h * w * c:
        _log(f"FAIL: frames.bin is {size} bytes, expected {n * h * w * c}")
        return 2

    store = np.memmap(args.store / "frames.bin", dtype=np.uint8, mode="r",
                      shape=(n, h, w, c))

    # -- every label in the label file must be in the store, or be a known
    #    orphan. A label silently left behind is a frame silently lost.
    labels = json.loads(args.labels.read_text())
    want = {(Path(r["episode"]).name, r["frame_idx"]) for r in labels}
    have = {(r["episode"], r["frame_idx"]) for r in index}
    orphans = set(man.get("orphan_labels", {}))
    unaccounted = {k for k in want - have if k[0] not in orphans}
    if unaccounted:
        _log(f"FAIL: {len(unaccounted)} labels are neither in the store nor a "
             f"known orphan, e.g. {sorted(unaccounted)[:5]}")
        return 2

    by_ep: dict[str, list[dict]] = {}
    for rec in index:
        by_ep.setdefault(rec["episode"], []).append(rec)

    bad_px = bad_seq = bad_box = 0
    boxes_by_key = {(Path(r["episode"]).name, r["frame_idx"]): r.get("boxes", [])
                    for r in labels}

    for name, recs in sorted(by_ep.items()):
        ep = args.episodes_root / name
        if not (ep / "manifest.json").exists():
            _log(f"FAIL: source episode {name} is already gone — verification "
                 "must run BEFORE deletion")
            return 2
        em = json.loads((ep / "manifest.json").read_text())
        src = np.memmap(ep / "frames.bin", dtype=np.uint8, mode="r",
                        shape=(em["n_frames"], h, w, c))
        seqs = [json.loads(l).get("seq")
                for l in (ep / "ticks.jsonl").read_text().splitlines()]
        for rec in recs:
            fi, row = rec["frame_idx"], rec["row"]
            if not np.array_equal(store[row], src[fi]):
                bad_px += 1
                _log(f"  PIXEL MISMATCH row {row} <- {name}[{fi}]")
            if seqs[fi] != rec["seq"]:
                bad_seq += 1
                _log(f"  SEQ MISMATCH   row {row} <- {name}[{fi}]")
            if boxes_by_key.get((name, fi)) != rec["boxes"]:
                bad_box += 1
                _log(f"  BOX MISMATCH   row {row} <- {name}[{fi}]")
        del src
        _log(f"  {name:<34} {len(recs):>4} rows verified")

    _log(f"\n  rows checked      {n}")
    _log(f"  pixel mismatches  {bad_px}")
    _log(f"  seq mismatches    {bad_seq}")
    _log(f"  box mismatches    {bad_box}")
    _log(f"  known orphans     {sum(man.get('orphan_labels', {}).values())} "
         "(episodes already deleted; unrecoverable)")

    if bad_px or bad_seq or bad_box:
        _log("DONE exit=1  — DO NOT DELETE ANY EPISODE")
        return 1
    _log("DONE exit=0  — store is a faithful copy; deletion is safe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
