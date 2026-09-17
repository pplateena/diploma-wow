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


FRAMES_INDEX = "frames_index.json"


class FrameNotStored(KeyError):
    """The tick exists, but its frame was not kept (a pruned episode).

    A `KeyError` on purpose: docs/RECORDER_FREEZE.md section 2 requires that a
    broken or absent binding "fails as a missing key instead of returning the
    wrong frame".
    """


class SparseFrames:
    """An episode's frames, addressed by TICK index, when not every tick has one.

    `scripts/prune_takeover_frames.py` keeps only the frames around takeover
    spans, so row N of `frames.bin` is no longer tick N. Every consumer on the
    training path indexed `frames[tick]` all the same - `cache_detections`,
    `frame_cache.build`, `ChunkDataset.__getitem__`, `observe_gen5` - and on a
    pruned episode each would have paired ticks with the wrong images, silently,
    until it ran off the end of the file.

    So the correction lives HERE, under the one call they all make, rather than
    in each of them: `frames[t]` means tick `t` for a dense and a sparse episode
    alike, and a tick without a stored frame raises `FrameNotStored`. A consumer
    that was never taught about sparseness therefore fails loudly on its first
    missing tick instead of training on a neighbour's pixels.

    What it supports is exactly what those consumers use: integer indexing,
    `len`, `shape` and `dtype`. A slice is refused rather than half-emulated -
    a contiguous range of ticks is not a contiguous range of rows here, and the
    one slicing consumer (`frame_cache.build`) reads `.store` row by row instead.
    """

    def __init__(self, store, tick_rows: np.ndarray) -> None:
        self.store = store                      # rows as stored, capture order
        self.tick_rows = tick_rows              # tick -> row, -1 = not stored
        self.stored_ticks = np.flatnonzero(tick_rows >= 0)
        self.shape = (len(tick_rows), *store.shape[1:])
        self.dtype = store.dtype

    def __len__(self) -> int:
        return len(self.tick_rows)

    def has(self, tick: int) -> bool:
        return 0 <= tick < len(self.tick_rows) and self.tick_rows[tick] >= 0

    def __getitem__(self, tick):
        if isinstance(tick, slice) or not isinstance(tick, (int, np.integer)):
            raise TypeError(
                "SparseFrames is indexed by one tick at a time; iterate "
                "`stored_ticks`, or read `.store` for rows in capture order")
        t = int(tick)
        if t < 0:
            t += len(self.tick_rows)
        if not 0 <= t < len(self.tick_rows):
            raise IndexError(f"tick {tick} out of range for {len(self.tick_rows)} ticks")
        row = int(self.tick_rows[t])
        if row < 0:
            raise FrameNotStored(t)
        return self.store[row]


def stored_ticks(frames) -> np.ndarray:
    """Every tick that has a frame, in order - all of them for a dense episode."""
    if isinstance(frames, SparseFrames):
        return frames.stored_ticks
    return np.arange(len(frames))


def has_frame(frames, tick: int) -> bool:
    if isinstance(frames, SparseFrames):
        return frames.has(tick)
    return 0 <= tick < len(frames)


def frame_binding(episode_dir: Path, tick_game_times: list, n_rows: int,
                  manifest: dict | None = None) -> np.ndarray | None:
    """`tick -> row` for a sparse episode, or None for a dense one.

    Bound through `game_time`, the frozen join key (RECORDER_FREEZE section 1),
    and CHECKED against the index's own `frame_idx`, so both recorded
    descriptions of the binding have to agree before a single frame is served.
    Everything that could make a frame land on the wrong tick raises instead:

    - an index whose length is not the manifest's `n_frames`;
    - a row with no `game_time`, or a `game_time` no tick carries, or one that
      more than one tick carries;
    - a `frame_idx` that disagrees with the tick its `game_time` names;
    - rows out of capture order;
    - a manifest that says it was pruned with no index to bind it - and an
      index with no manifest declaration, because sparseness is declared, not
      inferred.

    `game_time` is compared exactly. Both copies are the same float written by
    the same `json.dumps` and parsed by the same `json.loads`, so they
    round-trip bit-for-bit; a tolerance here would only hide a real mismatch.
    """
    d = Path(episode_dir)
    man = manifest if manifest is not None else json.loads((d / "manifest.json").read_text())
    declared = bool(man.get("frames_pruned"))
    path = d / FRAMES_INDEX
    if not path.exists():
        if declared:
            raise ValueError(f"{d.name}: manifest declares frames_pruned but "
                             f"{FRAMES_INDEX} is missing - frames cannot be bound")
        return None
    if not declared:
        raise ValueError(f"{d.name}: {FRAMES_INDEX} exists but the manifest does "
                         f"not declare the episode sparse (frames_pruned)")

    index = json.loads(path.read_text())
    gts, fidx = index.get("game_time"), index.get("frame_idx")
    if gts is None or fidx is None or not (len(gts) == len(fidx) == n_rows):
        raise ValueError(f"{d.name}: {FRAMES_INDEX} does not have one game_time and "
                         f"one frame_idx per stored frame ({n_rows} rows)")

    by_gt: dict[float, int] = {}
    doubled: set[float] = set()
    for t, g in enumerate(tick_game_times):
        if g is None:
            continue
        if g in by_gt:
            doubled.add(g)
        by_gt[g] = t

    tick_rows = np.full(len(tick_game_times), -1, dtype=np.int64)
    prev = -1
    for row, (g, fi) in enumerate(zip(gts, fidx)):
        if g is None:
            raise ValueError(f"{d.name}: row {row} has no game_time to bind by")
        if g in doubled:
            raise ValueError(f"{d.name}: row {row} game_time {g} is carried by "
                             f"more than one tick")
        t = by_gt.get(g)
        if t is None:
            raise ValueError(f"{d.name}: row {row} game_time {g} matches no tick")
        if t != int(fi):
            raise ValueError(f"{d.name}: row {row} binds to tick {t} by game_time "
                             f"but its frame_idx says {fi}")
        if t <= prev:
            raise ValueError(f"{d.name}: row {row} is out of capture order")
        tick_rows[t], prev = row, t
    return tick_rows


def tick_game_times(episode_dir: Path) -> list:
    """Every tick's `game_time`, without building `Tick` objects."""
    out = []
    for line in (Path(episode_dir) / "ticks.jsonl").read_text().splitlines():
        if line.strip():
            out.append((json.loads(line).get("telem") or {}).get("game_time"))
    return out


def bind_frames(store, episode_dir: Path, tick_gts: list | None = None,
                manifest: dict | None = None):
    """`store` as-is for a dense episode, wrapped in `SparseFrames` for a
    sparse one. For stores other than `frames.bin` that hold the same rows in
    the same order - the 144x256 frame cache."""
    gts = tick_gts if tick_gts is not None else tick_game_times(episode_dir)
    rows = frame_binding(episode_dir, gts, len(store), manifest)
    return store if rows is None else SparseFrames(store, rows)


def read_episode(episode_dir: Path) -> tuple[dict, np.memmap, list[Tick]]:
    """Minimal round-trip loader (Phase 1 exit criteria: 'loadable back into
    memory with identical values'). Not the streaming replay-driver
    interface — that's `src/mountnav/replay/` (Phase 2, PROJECT.md §2.2).

    `frames` is indexed by tick. For a dense episode it is the raw memmap,
    exactly as before; for a pruned one it is a `SparseFrames` over that memmap
    (see `frame_binding`)."""
    d = Path(episode_dir)
    manifest = json.loads((d / "manifest.json").read_text())
    h, w, c = manifest["frame_shape"]
    n = manifest["n_frames"]
    frames = np.memmap(d / "frames.bin", dtype=np.uint8, mode="r", shape=(n, h, w, c))
    ticks = [_tick_from_dict(json.loads(line))
             for line in (d / "ticks.jsonl").read_text().splitlines()]
    gts = [t.telem.game_time if t.telem is not None else None for t in ticks]
    frames = bind_frames(frames, d, gts, manifest)
    return manifest, frames, ticks
