"""Episode writer + minimal round-trip reader (PROJECT.md §4, §6 Phase 1).

Layout on disk, one directory per episode:

    <episode_dir>/
        frames.bin      # concatenated HxWx3 uint8 frames, capture order
        ticks.jsonl     # one JSON object per Tick, same order/index as frames.bin
        manifest.json   # run metadata + frame-drop accounting, written at close()

JSONL over Parquet (§4 offers either): zero extra dependency, and every tick
is durably appended as it's recorded rather than buffered for one write at
close — a crash mid-recording still leaves a loadable prefix (PROJECT.md D7:
log every tick). `frames.bin` is a flat memmap-able shard: fixed per-frame
byte size, so `read_episode` opens it with `np.memmap` for array-like random
access with no decode step.

Frame-drop accounting (§6 Phase 1 exit criteria) tracks two *different*
things, and only one of them is a "dropped tick":

- **`decode_failures` / `dropped_tick_fraction`** — a captured image whose
  telemetry strip failed to decode gets `Tick.seq = -1` (an explicit
  "unknown" sentinel, never a guessed/interpolated seq). This is real data
  loss and is what the exit criterion's "<1% dropped ticks" means.
- **`addon_seq_gaps`** — gaps in the *decoded* seq stream, i.e. the addon's
  own per-rendered-frame counter advancing by more than 1 between our
  samples. This is expected and benign under PROJECT.md D2's two-clock
  design: WoW renders well over 100fps in open sky while the recorder
  samples at its own fixed ~50fps ceiling (§7 V5), so the addon's counter
  routinely races ahead — no telemetry or frame data is lost, we simply
  didn't sample every engine-rendered frame (nor is that the goal; the exit
  criterion is ≥30fps *sustained*, not native game fps). Recorded as
  `(before, after, missed)` triples for provenance, not counted as a drop.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from mountnav.fields import FIELDS_SHA

from mountnav.schemas import Action, Telemetry, Tick

SEQ_WRAP = 65536  # matches strip.lua's `seq = (seq + 1) % 65536`


class EpisodeWriter:
    def __init__(self, episode_dir: Path, frame_shape: tuple[int, int, int],
                 manifest: dict) -> None:
        self.dir = Path(episode_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.frame_shape = frame_shape
        self._frames_f = open(self.dir / "frames.bin", "wb")
        self._ticks_f = open(self.dir / "ticks.jsonl", "w")
        self.n_frames = 0
        self.decode_failures = 0
        self.addon_seq_gaps: list[tuple[int, int, int]] = []
        self._last_good_seq: int | None = None
        # Which strip layout decoded this episode. Content-derived, so it
        # cannot be forgotten when a field changes. An episode WITHOUT this
        # key predates 2026-08-26 and has `glide_speed` clamped at 0 for the
        # whole negative stall regime — `0.0` there means "at most zero",
        # not "zero", and mixing the two encodings in one training set
        # silently blends them.
        self._manifest = {"fields_sha": FIELDS_SHA, **dict(manifest)}
        self._closed = False

    def write(self, image: np.ndarray, tick: Tick) -> None:
        if image.shape != self.frame_shape:
            raise ValueError(f"frame shape {image.shape} != episode shape {self.frame_shape}")
        if image.dtype != np.uint8:
            raise ValueError(f"frame dtype {image.dtype} != uint8")

        self._frames_f.write(np.ascontiguousarray(image).tobytes())
        self.n_frames += 1

        if tick.seq == -1:
            self.decode_failures += 1
        else:
            if self._last_good_seq is not None:
                gap = (tick.seq - self._last_good_seq) % SEQ_WRAP
                if gap > 1:
                    self.addon_seq_gaps.append((self._last_good_seq, tick.seq, gap - 1))
            self._last_good_seq = tick.seq

        self._ticks_f.write(json.dumps(asdict(tick)) + "\n")
        self._ticks_f.flush()

    def close(self) -> dict:
        if self._closed:
            return self._manifest
        self._frames_f.close()
        self._ticks_f.close()
        self._manifest.update({
            "n_frames": self.n_frames,
            "frame_shape": list(self.frame_shape),
            "decode_failures": self.decode_failures,
            "dropped_tick_fraction": self.decode_failures / max(self.n_frames, 1),
            "addon_seq_gaps": self.addon_seq_gaps,
            "addon_seq_gaps_missed_total": sum(g[2] for g in self.addon_seq_gaps),
        })
        (self.dir / "manifest.json").write_text(json.dumps(self._manifest, indent=2))
        self._closed = True
        return self._manifest

    @property
    def manifest(self) -> dict:
        return self._manifest


def _tick_from_dict(row: dict) -> Tick:
    telem = Telemetry(**row["telem"]) if row["telem"] is not None else None
    # keys_held round-trips through JSON as a list; Action declares a tuple
    # (hashable, matches the rest of the schema's tuple-typed fields) - cast
    # back so loaded ticks compare equal to what was written.
    action_row = {**row["action"], "keys_held": tuple(row["action"]["keys_held"])}
    action = Action(**action_row)
    return Tick(
        seq=row["seq"], t_tick=row["t_tick"], telem=telem,
        perception=row["perception"], target=row["target"],
        action=action, stage_latency_ms=row["stage_latency_ms"],
    )


def read_episode(episode_dir: Path) -> tuple[dict, np.memmap, list[Tick]]:
    """Minimal round-trip loader (Phase 1 exit criteria: 'loadable back into
    memory with identical values'). Not the streaming replay-driver
    interface — that's `src/mountnav/replay/` (Phase 2, PROJECT.md §2.2)."""
    d = Path(episode_dir)
    manifest = json.loads((d / "manifest.json").read_text())
    h, w, c = manifest["frame_shape"]
    n = manifest["n_frames"]
    frames = np.memmap(d / "frames.bin", dtype=np.uint8, mode="r", shape=(n, h, w, c))
    ticks = [_tick_from_dict(json.loads(line))
             for line in (d / "ticks.jsonl").read_text().splitlines()]
    return manifest, frames, ticks
