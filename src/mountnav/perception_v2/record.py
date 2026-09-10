"""Serialise all four stages so any frame can be re-examined later.

The v1 live loop wrote `perception=None` (`policy/live.py:334`), so no flight
could ever be re-read at the perception level and every "why did it steer
there" question was answered by inference. That is the gap this closes.

Layout, mirroring the episode format (`frames.bin` + `ticks.jsonl`) rather
than inventing a second convention:

    <dir>/observations.jsonl   one JSON row per frame: boxes, preprocess,
                               latency, losses, and the grid's row index
    <dir>/grids.f32            flat memmap (n_rows, gh*gw) float32, raw scores
    <dir>/grids.json           {gh, gw, order: [[seq, cls], ...]}
    <dir>/decisions.jsonl      one JSON row per frame, when a decision ran

Grids are a binary sidecar because 576 float32 per head per frame is ~2.3 KB
and JSON would multiply that for no benefit. They are stored WHOLE: a
threshold applied at write time can only ever be raised later, never lowered,
which is what made the 0.5/0.7 end of the DINO sweep unreachable from the v1
cache and forced a recompute.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from mountnav.perception_v2.types import (
    Box, Candidate, ClassDecision, ClassDetection, Decision, Detection,
    Observation, PatchGrid, Preprocess,
)


class ObservationWriter:
    """Streaming writer — rows land on disk as they are produced, so a crashed
    run keeps everything up to the crash (same reasoning as `ticks.jsonl`)."""

    def __init__(self, out_dir: Path, gh: int, gw: int) -> None:
        self.dir = Path(out_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.gh, self.gw = int(gh), int(gw)
        self._obs = (self.dir / "observations.jsonl").open("w")
        self._grid = (self.dir / "grids.f32").open("wb")
        self._order: list[tuple[int, str]] = []

    def write(self, obs: Observation) -> None:
        rows = []
        for g in obs.grids:
            if (g.gh, g.gw) != (self.gh, self.gw):
                raise ValueError(f"grid {g.cls} is {g.gh}x{g.gw}, writer is "
                                 f"{self.gh}x{self.gw}")
            self._grid.write(np.ascontiguousarray(g.scores, dtype=np.float32).tobytes())
            rows.append({"cls": g.cls, "detector": g.detector, "row": len(self._order)})
            self._order.append((obs.seq, g.cls))
        self._obs.write(json.dumps({
            "seq": obs.seq,
            "t_capture": obs.t_capture,
            "frame_hw": list(obs.frame_hw),
            "boxes": [[b.u, b.v, b.w, b.h, b.conf, b.cls, b.detector] for b in obs.boxes],
            "grids": rows,
            "preprocess": [[p.detector, list(p.input_hw), list(p.source_hw)]
                           for p in obs.preprocess],
            "latency_ms": [list(x) for x in obs.latency_ms],
            "losses": list(obs.losses),
        }) + "\n")

    def close(self) -> dict:
        self._obs.close()
        self._grid.close()
        meta = {"gh": self.gh, "gw": self.gw, "n_rows": len(self._order),
                "order": [[s, c] for s, c in self._order]}
        (self.dir / "grids.json").write_text(json.dumps(meta))
        return meta


def read_observations(out_dir: Path) -> list[Observation]:
    """Every observation, with grids memmapped rather than loaded."""
    d = Path(out_dir)
    meta = json.loads((d / "grids.json").read_text())
    gh, gw = meta["gh"], meta["gw"]
    grids = np.memmap(d / "grids.f32", dtype=np.float32, mode="r",
                      shape=(meta["n_rows"], gh * gw))
    out = []
    for line in (d / "observations.jsonl").open():
        r = json.loads(line)
        out.append(Observation(
            seq=r["seq"], t_capture=r["t_capture"], frame_hw=tuple(r["frame_hw"]),
            boxes=tuple(Box(*b) for b in r["boxes"]),
            grids=tuple(PatchGrid(cls=g["cls"], detector=g["detector"], gh=gh, gw=gw,
                                  scores=np.asarray(grids[g["row"]]))
                        for g in r["grids"]),
            preprocess=tuple(Preprocess(p[0], tuple(p[1]), tuple(p[2]))
                             for p in r.get("preprocess", [])),
            latency_ms=tuple((k, v) for k, v in r.get("latency_ms", [])),
            losses=tuple(r.get("losses", []))))
    return out


def _cand(c: Candidate) -> dict:
    return {"cls": c.cls, "uv": list(c.uv),
            "extent": list(c.extent) if c.extent else None,
            "evidence": list(c.evidence),
            "scores": [list(s) for s in c.scores],
            "score": c.score, "rule": c.rule}


def _uncand(d: dict) -> Candidate:
    return Candidate(cls=d["cls"], uv=tuple(d["uv"]),
                     extent=tuple(d["extent"]) if d["extent"] else None,
                     evidence=tuple(d["evidence"]),
                     scores=tuple((k, v) for k, v in d["scores"]),
                     score=d["score"], rule=d["rule"])


def write_decisions(out_dir: Path, decisions: list[Decision]) -> Path:
    p = Path(out_dir) / "decisions.jsonl"
    with p.open("w") as f:
        for dec in decisions:
            f.write(json.dumps({"seq": dec.seq, "classes": [
                {"cls": c.cls, "rule": c.rule,
                 "chosen": _cand(c.chosen) if c.chosen else None,
                 "considered": [_cand(x) for x in c.considered]}
                for c in dec.classes]}) + "\n")
    return p


def read_decisions(out_dir: Path) -> list[Decision]:
    p = Path(out_dir) / "decisions.jsonl"
    out = []
    for line in p.open():
        r = json.loads(line)
        out.append(Decision(seq=r["seq"], classes=tuple(
            ClassDecision(cls=c["cls"], rule=c["rule"],
                          chosen=_uncand(c["chosen"]) if c["chosen"] else None,
                          considered=tuple(_uncand(x) for x in c["considered"]))
            for c in r["classes"])))
    return out


def write_detections(out_dir: Path, dets: list[Detection],
                     game_times: list[float | None] | None = None) -> Path:
    """`game_times`, when given, is one value per detection, in row order, and
    is written as each row's `game_time` - the join key the frozen episode
    format specifies (docs/RECORDER_FREEZE.md section 1). Readers that do not
    know the key ignore it, so older consumers keep working."""
    if game_times is not None and len(game_times) != len(dets):
        raise ValueError(f"{len(game_times)} game_times for {len(dets)} detections")
    p = Path(out_dir) / "detections.jsonl"
    with p.open("w") as f:
        for i, d in enumerate(dets):
            row = {"seq": d.seq, "t_capture": d.t_capture}
            if game_times is not None:
                row["game_time"] = game_times[i]
            f.write(json.dumps({**row, "classes": [
                {"cls": c.cls, "uv": list(c.uv) if c.uv else None,
                 "extent": list(c.extent) if c.extent else None,
                 "confidence": c.confidence, "present": c.present}
                for c in d.classes]}) + "\n")
    return p


def read_detections(out_dir: Path) -> list[Detection]:
    p = Path(out_dir) / "detections.jsonl"
    out = []
    for line in p.open():
        r = json.loads(line)
        out.append(Detection(seq=r["seq"], t_capture=r["t_capture"], classes=tuple(
            ClassDetection(cls=c["cls"],
                           uv=tuple(c["uv"]) if c["uv"] else None,
                           extent=tuple(c["extent"]) if c["extent"] else None,
                           confidence=c["confidence"], present=c["present"])
            for c in r["classes"])))
    return out
