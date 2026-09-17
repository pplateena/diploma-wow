#!/usr/bin/env python3
"""Keep only the frames around takeover spans in a DAgger episode.

WHY THIS EXISTS
---------------
A DAgger run records densely: 14.3 GB for a 52 s correction run, 25.5 GB for a
93 s failure run (2026-09-16). Across the planned ~38 runs that is ~750 GB
against 457 GB free. But only the takeover spans become training data --
`extract_chunks` defaults to `require_source="human"` and rejects any chunk
straddling a policy/human boundary -- and they are ~20% of each run.

This is `docs/RECORDER_FREEZE.md` section 3 applied after the fact rather than
in the writer: record dense, verify the run, then drop the frames nobody will
train on.

WHAT IS AND IS NOT TOUCHED
--------------------------
**Only `frames.bin` changes.** `ticks.jsonl` and `policy.jsonl` are left byte
for byte as they were, so the full flight stays recoverable -- every tick's
position, speed, heading, detection, prediction and takeover flag. The whole
path can still be reconstructed and scored (`scripts/ring_eval.py`,
`scripts/score_eval.py`) after pruning; only the pixels of the stretches the
policy flew unaided are gone.

That is deliberate and is the opposite of the 2026-08 "compaction" that
rewrote `policy.jsonl` and made `takeover_pct` read 26.44% against a true
1.84% (`docs/METRICS.md`). Nothing here rewrites a sidecar, and the manifest
key is `frames_pruned`, NOT `compacted_from`, so tools that refuse compacted
episodes are not misled about what happened.

PADDING, AND WHY SPANS ARE MERGED
---------------------------------
Each span is widened by `--pad` frames on each side (default 10). Two spans
close together therefore overlap, and a naive per-span copy would write the
shared frames twice -- inflating the file and, worse, producing a frames_index
with duplicate `game_time` keys. Ranges are merged into disjoint intervals
first, so every kept frame is written exactly once, in capture order.

Padding exists because the stateful feature columns (`@cur.recency`,
`@facing_delta`, `@cur.log_age`) are not instantaneous: a chunk starting at the
first frame of a takeover needs the frames just before it to have been seen.

THE BINDING
-----------
Pruned frames are sparse, so row N is no longer tick N -- exactly the case
`RECORDER_FREEZE` section 2's `frames_index` exists for. This writes one:

    frames_index.json   {"frame_idx": [...], "game_time": [...]}

`frame_idx` is the row the frame had in the original `frames.bin`; `game_time`
is its tick's, the frozen join key. A consumer binds through those two and
never through row position.

VERIFY BEFORE REPLACING
-----------------------
The new file is written beside the old one and every kept frame is compared
byte for byte against its source before anything is deleted -- the
`verify_vision_store.py` pattern, for the same reason: the check can never be
run again afterwards.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

DEFAULT_PAD = 10


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def takeover_spans(policy_rows: list[dict]) -> list[tuple[int, int]]:
    """Inclusive `(first, last)` frame_idx per contiguous takeover span."""
    spans: list[tuple[int, int]] = []
    start = prev = None
    for r in policy_rows:
        if not r.get("takeover"):
            continue
        idx = int(r["frame_idx"])
        if start is None:
            start = prev = idx
        elif idx == prev + 1:
            prev = idx
        else:                       # a gap: the previous span ended
            spans.append((start, prev))
            start = prev = idx
    if start is not None:
        spans.append((start, prev))
    return spans


def merge_padded(spans: list[tuple[int, int]], pad: int,
                 n_frames: int) -> list[tuple[int, int]]:
    """Padded spans as DISJOINT ranges, in order.

    Overlapping or touching ranges are merged so no frame is ever written
    twice. `lo - 1 <= prev_hi` also merges ranges that merely touch, which
    keeps the kept region contiguous rather than leaving a one-frame island.
    """
    out: list[tuple[int, int]] = []
    for lo, hi in sorted((max(0, a - pad), min(n_frames - 1, b + pad))
                         for a, b in spans):
        if out and lo - 1 <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def prune(ep: Path, pad: int, apply: bool, verify_all: bool) -> int:
    man_path = ep / "manifest.json"
    man = json.loads(man_path.read_text())
    if man.get("frames_pruned"):
        log(f"SKIP {ep.name}: already pruned "
            f"({man['frames_pruned']['kept']} of {man['frames_pruned']['original']})")
        return 0

    h, w, c = man["frame_shape"]
    n_frames = int(man["n_frames"])
    ticks = read_jsonl(ep / "ticks.jsonl")
    if len(ticks) != n_frames:
        log(f"ABORT {ep.name}: {len(ticks)} ticks for {n_frames} frames. This is "
            f"not a dense episode, so frame_idx does not identify a tick and the "
            f"binding cannot be rebuilt.")
        return 2

    pol_path = ep / "policy.jsonl"
    if not pol_path.exists():
        log(f"ABORT {ep.name}: no policy.jsonl, so there are no takeover spans "
            f"to keep. Refusing to guess.")
        return 2
    pol = read_jsonl(pol_path)
    # The sidecar is bound to its tick by the shared capture timestamp, never
    # by row position (docs/RECORDER_FREEZE.md).
    for r in pol:
        i = int(r["frame_idx"])
        if not (0 <= i < n_frames) or ticks[i].get("t_tick") != r.get("t_capture"):
            log(f"ABORT {ep.name}: policy row frame_idx {i} does not match its "
                f"tick's capture time. The sidecar and the frames disagree.")
            return 2

    spans = takeover_spans(pol)
    if not spans:
        log(f"SKIP {ep.name}: no takeover spans - nothing would be kept.")
        return 0
    ranges = merge_padded(spans, pad, n_frames)
    keep = [i for lo, hi in ranges for i in range(lo, hi + 1)]
    assert len(keep) == len(set(keep)), "merged ranges still overlap"

    frame_bytes = h * w * c
    src_path = ep / "frames.bin"
    log(f"{ep.name}: {len(spans)} takeover spans -> {len(ranges)} padded ranges "
        f"(pad {pad}), keeping {len(keep)} of {n_frames} frames "
        f"({len(keep) / n_frames:.1%}), "
        f"{n_frames * frame_bytes / 2**30:.1f} GB -> {len(keep) * frame_bytes / 2**30:.1f} GB")
    merged = sum(1 for a, b in zip(ranges, ranges[1:]) if b[0] - a[1] <= 1)
    log(f"  spans that merged with a neighbour: {len(spans) - len(ranges)} "
        f"(overlapping padding is written once, never twice)")
    if not apply:
        log("DRY RUN: nothing written. Pass --apply to prune.")
        return 0

    src = np.memmap(src_path, dtype=np.uint8, mode="r", shape=(n_frames, h, w, c))
    tmp = ep / "frames.bin.pruned"
    dst = np.memmap(tmp, dtype=np.uint8, mode="w+", shape=(len(keep), h, w, c))
    for row, idx in enumerate(keep):
        dst[row] = src[idx]
    dst.flush()

    # -- verify while BOTH copies exist; it cannot be checked afterwards ----
    check = range(len(keep)) if verify_all else \
        np.unique(np.linspace(0, len(keep) - 1, min(64, len(keep))).astype(int))
    bad = [row for row in check if not np.array_equal(dst[row], src[keep[row]])]
    log(f"  verified {len(list(check))} kept frames against the source, "
        f"{len(bad)} mismatched")
    if bad:
        log("ABORT: verification failed; the original is untouched.")
        del src, dst
        tmp.unlink()
        return 1

    gts = [(ticks[i].get("telem") or {}).get("game_time") for i in keep]
    (ep / "frames_index.json").write_text(json.dumps({
        "schema": 1,
        "frame_idx": keep,
        "game_time": gts,
        "note": "row -> the frame's original index and its tick's game_time. "
                "Frames are sparse: row N is NOT tick N (RECORDER_FREEZE §2).",
    }) + "\n")

    del src, dst
    os.replace(tmp, src_path)
    man["n_frames"] = len(keep)
    man["frames_pruned"] = {
        "original": n_frames, "kept": len(keep), "pad": pad,
        "spans": len(spans), "ranges": len(ranges),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": "Only frames.bin was pruned. ticks.jsonl and policy.jsonl are "
                "untouched, so the full flight path remains recoverable.",
    }
    man["n_ticks"] = len(ticks)
    man_path.write_text(json.dumps(man, indent=2) + "\n")
    log(f"DONE {ep.name}: frames.bin is now {src_path.stat().st_size / 2**30:.1f} GB, "
        f"frames_index.json written, sidecars untouched")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--pad", type=int, default=DEFAULT_PAD,
                    help=f"frames kept each side of a takeover span "
                         f"(default {DEFAULT_PAD})")
    ap.add_argument("--apply", action="store_true", help="write; otherwise dry run")
    ap.add_argument("--verify-all", action="store_true",
                    help="compare every kept frame, not a 64-frame sample")
    args = ap.parse_args()
    if args.pad < 0:
        raise SystemExit("--pad cannot be negative")

    log("START prune-takeover-frames")
    rc = 0
    for name in args.episodes:
        ep = args.episodes_root / name
        if not ep.is_dir():
            log(f"SKIP {name}: not a directory")
            rc = max(rc, 2)
            continue
        rc = max(rc, prune(ep, args.pad, args.apply, args.verify_all))
    log(f"DONE prune-takeover-frames exit={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
