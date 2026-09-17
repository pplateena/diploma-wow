#!/usr/bin/env python3
"""Does storing frames at 960 wide change what the detector sees?

WHY THIS EXISTS
---------------
`data/episodes` holds 1,109.8 GiB of frames, 714.9 of it the dense
clean-optimal set. 960x536 is a quarter of the pixels of 1920x1072 and is the
largest size any machine consumer reads: `train_yolo.py --imgsz` defaults to
960, DINO takes 252x448, the policy 144x256. So the only thing a 4x saving can
cost is what a HUMAN labeller or a future higher-resolution detector would have
seen -- and whether today's detector already agrees with itself across the two
resolutions is measurable, not a matter of opinion.

`docs/ACTIVE_STAGE.md` has said since 2026-09-10 that compression "waits on a
test of labelling at 960 px". This is the machine half of that test. The human
half is the owner opening a 960 copy in the label view; this script does not
answer it.

WHAT IS COMPARED
----------------
The same `Observer` the detection pass uses (`scripts/gen5/observe_gen5.py`,
hybrid stage), run twice per frame:

    full    the frame as recorded, 1920x1072
    960w    the frame downscaled to 960x536 with INTER_AREA - an exact 2x2 box
            average, so no resampling phase and no interpolation artifacts

Reported per class (`current`, `next`):

    presence agreement   share of frames where both runs agree the ring is
                         there or agree it is not - the number that decides
                         whether a label set built at 960 would differ
    only-full / only-960 where they disagree, which way
    duv                  distance between the two selected ring centres, in
                         NORMALISED screen units, over frames where both found
                         it. 0.01 is 1% of the screen width
    boxes                mean raw YOLO box count, before selection

Frames are read from `frames.bin` and nothing is written to `data/`.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "scripts" / "gen5"))
sys.path.insert(0, str(_ROOT / "src"))

from mountnav.perception_v2.emit import emit                        # noqa: E402
from mountnav.perception_v2.select import SelectParams, select      # noqa: E402
from mountnav.recorder.writer import read_episode, stored_ticks      # noqa: E402
from mountnav.schemas import Frame                                   # noqa: E402

CLASSES = ("current", "next")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def chosen(observation, params: SelectParams) -> dict:
    """`{cls: (present, uv)}` exactly as `detections.jsonl` would record it.

    `emit(select(...))` is the pair `emit_gen5.py` runs, so this compares the
    values a label set and a policy would actually be built on, not an
    intermediate candidate list."""
    detection = emit(observation, select(observation, params))
    out = {}
    for cls in CLASSES:
        d = next((c for c in detection.classes if c.cls == cls), None)
        uv = tuple(d.uv) if (d is not None and d.uv is not None) else None
        out[cls] = (bool(d and d.present), uv)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--per-episode", type=int, default=150,
                    help="frames sampled per episode, spread evenly")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--stage", default="hybrid")
    ap.add_argument("--yolo-weights", default="yolo/yolo_2class.pt")
    ap.add_argument("--head-template", default="heads/dino_head_{cls}.pt")
    ap.add_argument("--device", default=None)
    args = ap.parse_args(argv)

    from observe_gen5 import build_observer                          # noqa: E402
    log("START compare-resolution-detections")
    observer, provenance = build_observer(args.stage, args.yolo_weights,
                                          args.head_template, args.device)
    params = SelectParams()
    log(f"device={provenance['device']}  select={vars(params)}")

    agree = {c: 0 for c in CLASSES}
    only_full = {c: 0 for c in CLASSES}
    only_small = {c: 0 for c in CLASSES}
    duv = {c: [] for c in CLASSES}
    boxes_full = boxes_small = n = 0

    for name in args.episodes:
        ep = args.episodes_root / name
        _manifest, frames, ticks = read_episode(ep)
        avail = [int(i) for i in stored_ticks(frames)]
        take = avail[:: max(1, len(avail) // args.per_episode)][:args.per_episode]
        log(f"{name}: {len(take)} of {len(avail)} stored frames")
        for k, i in enumerate(take):
            img = np.asarray(frames[i])
            h, w = img.shape[:2]
            small = cv2.resize(img, (args.width, round(h * args.width / w)),
                               interpolation=cv2.INTER_AREA)
            tick = ticks[i]
            o_full = observer.observe(Frame(seq=tick.seq, t_capture=tick.t_tick,
                                            image=img, telem=tick.telem))
            o_small = observer.observe(Frame(seq=tick.seq, t_capture=tick.t_tick,
                                             image=small, telem=tick.telem))
            boxes_full += len(o_full.boxes)
            boxes_small += len(o_small.boxes)
            a, b = chosen(o_full, params), chosen(o_small, params)
            for cls in CLASSES:
                (pa, ua), (pb, ub) = a[cls], b[cls]
                if pa == pb:
                    agree[cls] += 1
                elif pa:
                    only_full[cls] += 1
                else:
                    only_small[cls] += 1
                if pa and pb and ua and ub:
                    duv[cls].append(float(np.hypot(ua[0] - ub[0], ua[1] - ub[1])))
            n += 1
            if k and k % 50 == 0:
                log(f"  {name}: {k}/{len(take)}")

    print()
    print(f"{n} frames compared, full {1920}x{1072} vs {args.width} wide")
    print(f"{'class':8} {'agree':>8} {'only full':>10} {'only 960':>9} "
          f"{'duv mean':>9} {'duv p95':>8} {'duv max':>8}")
    for cls in CLASSES:
        d = np.array(duv[cls]) if duv[cls] else np.zeros(1)
        print(f"{cls:8} {agree[cls] / max(n, 1):7.1%} {only_full[cls]:10d} "
              f"{only_small[cls]:9d} {d.mean():9.4f} {np.percentile(d, 95):8.4f} "
              f"{d.max():8.4f}")
    print(f"\nmean raw YOLO boxes per frame: full {boxes_full / max(n, 1):.2f}, "
          f"960w {boxes_small / max(n, 1):.2f}")
    print("duv is in normalised screen units: 0.01 = 1% of the screen width.")
    log("DONE compare-resolution-detections exit=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
