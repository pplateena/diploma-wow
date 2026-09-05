#!/usr/bin/env python3
"""Extract every labelled frame into `data/vision/`, so the detector training
set survives the retirement of the episodes it currently lives inside.

WHY THIS EXISTS
---------------
As of 2026-09-02 there are 1,364 labelled frames in the whole project, spread
across 34 episodes totalling ~164 GB. They are the ONLY training data the YOLO
and DINO detectors have. The retirement plan deletes most of those episodes,
so the frames have to be lifted out first -- and verified out, while the
originals still exist to compare against.

A preview of the failure this prevents already happened: three episodes were
deleted at some point without their labels, leaving 23 label records pointing
at pixels nobody can recover.

FORMAT
------
The same flat-memmap shape the recorder writes, because that is what the
training scripts already read and what `np.memmap` maps without a per-frame
decode:

    data/vision/frames.bin     (N, H, W, 3) uint8, row-major
    data/vision/index.jsonl    one JSON record per row, in row order
    data/vision/manifest.json  n_frames, frame_shape, provenance summary

Each index record carries where the frame came from, so a row can always be
traced back even after the source episode is gone:

    {"row", "episode", "frame_idx", "seq", "section", "course", "mount",
     "fov", "boxes"}

`occlusion` and `traversable` are kept inside `boxes` even though axis B is
parked (docs/LABELING.md) -- they cost nothing as text and dropping them is
irreversible.

THE SEQ GATE
------------
`frame_idx` is a row index into the source `frames.bin`, and compaction
reindexes both frames and labels. A label whose `frame_idx` had drifted would
silently extract the WRONG pixels, and the source would then be deleted. So
every frame is checked against `Tick.seq` before it is copied, and a mismatch
aborts the whole run rather than skipping one row.

`seq == -1` is the documented failed-telemetry-decode sentinel (PROJECT.md
S7) and can never be used to confirm a match; such frames are reported and
skipped, never silently trusted.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

DEFAULT_LABELS = Path("data/labels/hybrid/ring_bboxes.json")
DEFAULT_EPISODES = Path("data/episodes")
DEFAULT_OUT = Path("data/vision")
DEFAULT_PLAN = Path("data/course_plan.json")


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_plan(path: Path) -> dict:
    try:
        rows = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return {r["run_hint"]: r for r in rows if r.get("run_hint")}


def episode_seqs(ep_dir: Path) -> list[int | None]:
    """`Tick.seq` per row of ticks.jsonl, positionally aligned to frames."""
    out: list[int | None] = []
    for line in (ep_dir / "ticks.jsonl").read_text().splitlines():
        try:
            out.append(json.loads(line).get("seq"))
        except ValueError:
            out.append(None)
    return out


def plan_rows(labels_path: Path, episodes_root: Path, plan: dict):
    """(episode, [label records]) for every episode that still exists,
    plus the orphans, which are reported rather than silently dropped."""
    labels = json.loads(labels_path.read_text())
    by_ep: dict[str, list[dict]] = {}
    for rec in labels:
        by_ep.setdefault(Path(rec["episode"]).name, []).append(rec)
    live, orphan = {}, {}
    for name, recs in sorted(by_ep.items()):
        if (episodes_root / name / "manifest.json").exists():
            live[name] = sorted(recs, key=lambda r: r["frame_idx"])
        else:
            orphan[name] = recs
    return live, orphan


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    ap.add_argument("--episodes-root", type=Path, default=DEFAULT_EPISODES)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    ap.add_argument("--dry-run", action="store_true",
                    help="verify the seq gate and report, write nothing")
    args = ap.parse_args()

    plan = load_plan(args.plan)
    live, orphan = plan_rows(args.labels, args.episodes_root, plan)
    n_total = sum(len(v) for v in live.values())
    _log(f"START extract-vision-store  {len(live)} episodes, {n_total} frames")
    if orphan:
        _log(f"  {sum(len(v) for v in orphan.values())} ORPHAN labels in "
             f"{len(orphan)} deleted episodes (unrecoverable, skipped):")
        for name, recs in orphan.items():
            _log(f"    {name}  {len(recs)} labels")

    # -- shape agreement, checked before a byte is written -------------------
    shapes = set()
    for name in live:
        m = json.loads((args.episodes_root / name / "manifest.json").read_text())
        shapes.add(tuple(m["frame_shape"]))
    if len(shapes) != 1:
        _log(f"ABORT: frame shapes disagree {sorted(shapes)}; a flat memmap "
             "cannot hold them. Extract per shape, or resize deliberately.")
        return 2
    h, w, c = shapes.pop()
    _log(f"  frame_shape {(h, w, c)}  -> {n_total * h * w * c / 2**30:.2f} GB")

    out_frames = args.out / "frames.bin"
    if not args.dry_run:
        args.out.mkdir(parents=True, exist_ok=True)
        dst = np.memmap(out_frames, dtype=np.uint8, mode="w+",
                        shape=(n_total, h, w, c))
    index: list[dict] = []
    row = 0
    skipped_sentinel = 0

    for name, recs in live.items():
        ep = args.episodes_root / name
        man = json.loads((ep / "manifest.json").read_text())
        seqs = episode_seqs(ep)
        n_frames = man["n_frames"]
        src = np.memmap(ep / "frames.bin", dtype=np.uint8, mode="r",
                        shape=(n_frames, h, w, c))
        prow = plan.get(name, {})
        kept = 0
        for rec in recs:
            fi = rec["frame_idx"]
            if not (0 <= fi < n_frames) or fi >= len(seqs):
                _log(f"ABORT: {name} frame_idx {fi} out of range "
                     f"(n_frames={n_frames}, ticks={len(seqs)})")
                return 2
            got = seqs[fi]
            if got == -1:
                skipped_sentinel += 1
                _log(f"  SKIP {name}[{fi}]: tick seq is the -1 failed-decode "
                     "sentinel; cannot confirm this is the labelled frame")
                continue
            if got != rec.get("seq"):
                _log(f"ABORT: {name}[{fi}] seq mismatch — label says "
                     f"{rec.get('seq')}, tick says {got}. The label/frame "
                     "mapping is broken; extracting would take wrong pixels.")
                return 2
            if not args.dry_run:
                dst[row] = src[fi]
            index.append({
                "row": row, "episode": name, "frame_idx": fi,
                "seq": rec.get("seq"),
                "section": man.get("section") or prow.get("section") or "",
                "course": man.get("course") or prow.get("course") or "",
                "mount": man.get("mount") or prow.get("mount") or "",
                "fov": man.get("fov"),
                "boxes": rec.get("boxes", []),
            })
            row += 1
            kept += 1
        del src
        _log(f"  {name:<34} {kept:>4}/{len(recs)} frames  -> rows "
             f"{row - kept}..{row - 1}")

    if args.dry_run:
        _log(f"DRY RUN: {row} frames would be written, "
             f"{skipped_sentinel} skipped on the -1 sentinel. Nothing written.")
        _log("DONE exit=0")
        return 0

    dst.flush()
    del dst
    if row != n_total:
        # Sentinel skips leave the tail unused; truncate so the file's length
        # always equals its row count and no reader can walk into zeros.
        with open(out_frames, "r+b") as fh:
            fh.truncate(row * h * w * c)

    (args.out / "index.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in index))
    n_boxed = sum(1 for r in index if r["boxes"])
    (args.out / "manifest.json").write_text(json.dumps({
        "n_frames": row,
        # A row with an empty `boxes` list is an explicit "no ring visible"
        # negative (labels_io: `n` records one), NOT an unlabelled frame.
        # Recorded because `n_frames` alone reads as a positive count, and on
        # the 2026-09-05 store 262 of 1364 rows -- 19% -- are negatives.
        "n_with_boxes": n_boxed,
        "n_negatives": row - n_boxed,
        "frame_shape": [h, w, c],
        "dtype": "uint8",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": "labelled frames lifted out of data/episodes before retirement",
        "source_episodes": sorted(live),
        "orphan_labels": {k: len(v) for k, v in orphan.items()},
        "skipped_sentinel": skipped_sentinel,
        "labels_file": str(args.labels),
    }, indent=2) + "\n")

    _log(f"wrote {row} frames to {out_frames} "
         f"({out_frames.stat().st_size / 2**30:.2f} GB)")
    _log("DONE exit=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
