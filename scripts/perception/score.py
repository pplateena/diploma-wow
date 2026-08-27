#!/usr/bin/env python3
"""Score selection rules against the frozen failure metric.

Runs entirely off recorded stage-2 observations — no GPU, no detector, no
re-caching. That is the whole point of storing raw: every rule and every
threshold is evaluable forever from `data/observations/<stage>/`.

    .venv/bin/python -u scripts/perception/score.py
    .venv/bin/python -u scripts/perception/score.py --rules v1 dino_only

## The regression gate, and its one honest caveat

`v1` reproduces the previous pipeline's decision by calling the ACTUAL v1
functions (`candidate_boxes` + `fuse_detection`, i.e. coherence, de-dupe and
the YOLO-else-head fallback) on a cache row rebuilt from the observation. It
is a port, not a reimplementation, so a large divergence means the port is
wrong.

It CANNOT be bit-identical to v1's published numbers, and pretending otherwise
would hide the reason: v2 records with NMS off (`iou=1.0`) where v1 cached at
`iou=0.7`, so the v1 rule now sees boxes NMS used to suppress. That is a
deliberate change to the input, not a bug in the port. The gate is therefore
"same shape, differences attributable to the extra boxes", not "same digits".
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from mountnav.perception.dino_head import localize_from_scores
from mountnav.perception.trained_head import (
    DEFAULT_REGION_THRESHOLD, DEFAULT_SCORE_THRESHOLD, DEFAULT_SIZE_THRESHOLD,
)
from mountnav.perception_v2.metric import LabelledFrame, score
from mountnav.perception_v2.record import read_observations
from mountnav.perception_v2.types import Observation

CLASSES = ("current", "next")


# --------------------------------------------------------------------------
# rules: (Observation, cls) -> uv | None
# --------------------------------------------------------------------------
def _head_uv(obs: Observation, cls: str, score_t: float, region_t: float,
             size_t: float | None) -> tuple[float, float] | None:
    g = obs.grid(cls)
    if g is None:
        return None
    h, w = obs.frame_hw
    uv, _scale, _p = localize_from_scores(g.scores, g.gh, g.gw, w, h,
                                          score_t, region_t, size_t)
    return uv


def _as_v1_row(obs: Observation, cls: str) -> dict:
    """Rebuild the v1 cache row so the real v1 code can run unmodified."""
    row = {"yolo": [[b.u, b.v, b.conf, b.w, b.h, b.cls] for b in obs.boxes]}
    for c in CLASSES:
        uv = _head_uv(obs, c, DEFAULT_SCORE_THRESHOLD, DEFAULT_REGION_THRESHOLD,
                      DEFAULT_SIZE_THRESHOLD)
        row[f"head_{c}"] = None if uv is None else [uv[0], uv[1], 0.6, 1.0]
    row["head"] = row["head_current"]
    return row


def rule_v1(obs: Observation, cls: str) -> tuple[float, float] | None:
    """The previous pipeline, via its own functions — the regression gate."""
    from mountnav.policy.features import (
        FeatureConfig, candidate_boxes, fuse_detection, head_slot,
    )
    cfg = FeatureConfig(per_class=True, coherence_select="area",
                        coherence_stickiness=0.25, dedupe_ios=0.7)
    row = _as_v1_row(obs, cls)
    bx = candidate_boxes(row, 0.25, cfg.dedupe_ios, cfg.dedupe_mode,
                         cfg.dedupe_max_area_ratio, cls, cfg.coherence_select,
                         0.0, None)
    fused = fuse_detection({"yolo": bx, "head": head_slot(row, cls)}, 0.25)
    return None if fused is None else fused[0]


def rule_yolo_best(obs: Observation, cls: str, conf: float = 0.25):
    """Highest-confidence box of that class. No fusion, no head."""
    best = None
    for b in obs.boxes_of(cls):
        if b.conf >= conf and (best is None or b.conf > best.conf):
            best = b
    return best.uv if best else None


def rule_dino(obs: Observation, cls: str, score_t: float = DEFAULT_SCORE_THRESHOLD):
    """The head alone, localised from the raw grid at `score_t`."""
    return _head_uv(obs, cls, score_t, DEFAULT_REGION_THRESHOLD,
                    DEFAULT_SIZE_THRESHOLD)


def _v2(mass: str, label_bonus: float = 0.0, min_mass=()):
    from mountnav.perception_v2.select import SelectParams, select
    params = SelectParams(mass=mass, label_bonus=label_bonus,
                          min_mass=tuple(min_mass))

    def rule(obs: Observation, cls: str):
        d = select(obs, params).of(cls)
        return d.chosen.uv if d and d.chosen else None
    return rule


RULES = {
    "v1": ("v1 pipeline (coherence + dedupe + yolo-else-head)", rule_v1),
    "yolo_best": ("yolo highest-conf box >=0.25", rule_yolo_best),
    "dino": (f"dino head alone @{DEFAULT_SCORE_THRESHOLD}", rule_dino),
    "v2_density": ("v2 select, mass=density", _v2("density")),
    "v2_share": ("v2 select, mass=share", _v2("share")),
    "v2_density_lb": ("v2 select, density + label_bonus 0.05", _v2("density", 0.05)),
    "v2_adm_lo": ("v2 + admission floor cur 0.60 / nxt 0.31",
                  _v2("density", 0.05, (("current", 0.60), ("next", 0.31)))),
    "v2_adm_mid": ("v2 + admission floor cur 0.84 / nxt 0.44",
                   _v2("density", 0.05, (("current", 0.84), ("next", 0.44)))),
    "v2_adm_hi": ("v2 + admission floor cur 0.95 / nxt 0.81",
                  _v2("density", 0.05, (("current", 0.95), ("next", 0.81)))),
    # floors re-derived at patch_min_score=0.98, where mass is computed over
    # ~8 contributing cells instead of 576
    "v2_p98_none": ("v2 @p0.98, no floor", _v2("density", 0.05, ())),
    "v2_p98_lo": ("v2 @p0.98, floor cur 0.05 / nxt 0.17",
                  _v2("density", 0.05, (("current", 0.05), ("next", 0.17)))),
    "v2_p98_mid": ("v2 @p0.98, floor cur 0.20 / nxt 0.40",
                   _v2("density", 0.05, (("current", 0.20), ("next", 0.40)))),
}


# --------------------------------------------------------------------------
def seq_by_frame_idx(ep_dir: Path) -> dict[int, int]:
    """`frame_idx` -> `Tick.seq` for one episode.

    **`Observation.seq` is the capture sequence counter, not the frame index.**
    They differ by whatever the counter stood at when the recording started —
    run21's frame 25 is seq 33103. Labels are keyed by `frame_idx`,
    observations by `seq`, so the join needs the episode's own tick list to
    translate between them.

    Read straight from `ticks.jsonl` rather than `read_episode` so this costs
    one pass over a text file and does not memmap `frames.bin`.
    """
    out: dict[int, int] = {}
    ticks = ep_dir / "ticks.jsonl"
    if not ticks.exists():
        return out
    with ticks.open() as fh:
        for i, line in enumerate(fh):
            try:
                out[i] = int(json.loads(line)["seq"])
            except (ValueError, KeyError, TypeError):
                continue
    return out


def load_labelled(obs_root: Path, labels_path: Path,
                  episodes_root: Path = Path("data/episodes")) -> list[LabelledFrame]:
    """Every labelled frame that has a recorded observation, joined on `seq`.

    Joined by KEY, never by position. The previous version zipped the sorted
    `frame_idx` list against the observations in file order, which was correct
    only while the cache contained exactly the labelled frames and nothing
    else (`run.py --labelled-frames-only`). On a full-episode cache that pairs
    label 0 with frame 0 and silently misaligns every label in the set —
    scoring the frozen metric against the wrong frames while looking healthy.
    """
    labels = json.loads(labels_path.read_text())
    by_ep: dict[str, dict[int, dict]] = {}
    for r in labels:
        by_ep.setdefault(Path(r["episode"]).name, {})[r["frame_idx"]] = r

    out = []
    for ep_dir in sorted(obs_root.iterdir()):
        if not (ep_dir / "observations.jsonl").exists():
            continue
        recs = by_ep.get(ep_dir.name)
        if not recs:
            continue
        obs_by_seq = {o.seq: o for o in read_observations(ep_dir)}
        seq_of = seq_by_frame_idx(episodes_root / ep_dir.name)
        for i in sorted(recs):
            obs = obs_by_seq.get(seq_of.get(i, -1))
            if obs is None:            # frame not observed (partial cache)
                continue
            boxes = {}
            for b in recs[i]["boxes"]:
                if b["cls"] in CLASSES:
                    boxes[b["cls"]] = tuple(b["bbox"])
            out.append(LabelledFrame(obs=obs, boxes=boxes))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--obs-root", type=Path,
                    default=Path("data/observations/hybrid"))
    ap.add_argument("--labels", type=Path,
                    default=Path("data/labels/hybrid/ring_bboxes.json"))
    ap.add_argument("--rules", nargs="*", default=list(RULES))
    args = ap.parse_args()

    frames = load_labelled(args.obs_root, args.labels)
    both = sum(1 for f in frames if set(CLASSES) <= f.boxes.keys())
    one = sum(1 for f in frames if len(f.boxes) == 1)
    empty = sum(1 for f in frames if not f.boxes)
    print(f"{len(frames)} labelled frames: {both} both-ring, {one} one-ring, "
          f"{empty} empty\n")

    for name in args.rules:
        if name not in RULES:
            raise SystemExit(f"unknown rule {name!r}; have {list(RULES)}")
        desc, fn = RULES[name]
        print(f"=== {name}  —  {desc}")
        print(score(fn, frames).table())
        print()


if __name__ == "__main__":
    main()
