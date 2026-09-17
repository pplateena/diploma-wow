"""In-place episode trimming - keep only frames [start_idx, end_idx]
(inclusive), discard the rest, permanently. Pure disk-mutation logic, kept
out of Tk callbacks like the rest of this package's non-widget logic
(`comparison.py`, `episodes.py`'s `natural_sort_key`).

Deliberately index/byte-offset based, NOT `numpy`/`read_episode`-based:
the first version went through `mountnav.recorder.writer.read_episode`'s
memmap, sliced it, and called `.tobytes()` on the slice - which forces the
*entire* kept frame range to materialize as one in-memory buffer. On a
several-thousand-frame episode that's many GB, and it OOM-killed the
labeler live (2026-08-23 bug report). This version never opens `frames.bin`
as an array at all: it's plain `open()`/`seek()`/`read()`/`write()` on raw
bytes, copied in small fixed-size chunks (`_CHUNK_BYTES`, default 16 MiB)
regardless of episode size or how much is being kept - peak memory for the
frame copy is bounded by that constant, not by the trim range.
`ticks.jsonl` is handled the same way in spirit: kept LINES are passed
through unparsed (no `Tick`/`Action`/`Telemetry` reconstruction needed,
since trimming never changes a kept tick's content - only `seq`, read via
a cheap per-line `json.loads`, is needed for the frame-drop-accounting
recount below).

Destructive by design (the user explicitly chose in-place overwrite over a
new-directory copy, 2026-08-23) - `frames.bin`/`ticks.jsonl` are rebuilt as
`.tmp` files and only `os.replace()`d onto the originals once both are
fully written, and `manifest.json` (the file every reader trusts for
`n_frames`) is written last, after that swap succeeds - a crash mid-trim
can't leave a manifest claiming a frame count the actual files don't back.

Ground-truth labels for this episode (`data/labels/mvp/ring_bboxes.json`,
keyed by `(episode, frame_idx)`) are frame-idx-keyed the same way the
episode itself is, so trimming without touching them would silently
orphan/misalign every label the same way the gold/blue rim-color bug once
silently corrupted the label set (docs/devlog.md 2026-08-21) - handled
here too: labels outside the kept range are dropped, labels inside it are
reindexed to `frame_idx - start_idx`.

`policy.jsonl`, the in-episode-dir sidecar a policy recording session
writes (`mountnav.policy.live`/`live_chunked`; `takeover`/`predicted_deg_s`/
etc, docs/TAKEOVER_DATA.md), is 1:1 line-aligned with `ticks.jsonl` by
`frame_idx` the same way labels are - trimmed and reindexed here the same
way `_trim_labels` reindexes labels, for the same reason: leaving it
untouched would silently misalign every `frame_idx` in it against the
post-trim frames (2026-08-24 bug report: "takeover doesn't migrate
correctly when trimmed").

NOT handled here (out of scope, flagged instead of silently left broken):
`data/policy_cache/<episode>.jsonl` - a *different* file, the cached-
detections sidecar `mountnav.policy.training.load_cache` zips against
`ticks` by list position, not by an id field - goes stale after a trim.
`scripts/cache_detections.py <episode>` needs rerunning before any policy
training/comparison touches this episode again.

Also NOT handled here: `data/courses_routes/<course>/<mode>/<episode>.json`, the
hand-marked ring positions (`mountnav.viewer.course_routes`). A trim on a
marked episode is **refused outright**, not remapped. The marks are anchored
to `game_time`, and a trim can delete the very frames they name - so
"remapping" would silently have to decide which marks survive and what a
course's ring list means once some of its rings are outside the episode.
That is a decision about the course map, not a mechanical fixup, and it
belongs to whoever marked it: delete the route file first, or trim a
different copy.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from mountnav.recorder.writer import SEQ_WRAP
from mountnav.viewer.course_routes import has_marks, route_files
from mountnav.viewer.labels_io import load_labels, save_labels

_CHUNK_BYTES = 16 * 1024 * 1024  # bounds peak memory regardless of episode size/resolution
POLICY_SIDECAR = "policy.jsonl"


def trim_episode(episode_dir: Path, start_idx: int, end_idx: int,
                  labels_path: Path | None = None,
                  routes_root: Path | None = None) -> dict:
    """Keeps frames/ticks `[start_idx, end_idx]` inclusive. Returns the
    rewritten manifest. Raises `ValueError` on an out-of-range selection or
    a `frames.bin`/`ticks.jsonl` that doesn't match what `manifest.json`
    claims - callers should validate against *current* on-disk state right
    before calling this, since it's the last check before an irreversible
    write.

    `labels_path=None` leaves label files alone. It used to default to a
    hardcoded `data/labels/mvp/ring_bboxes.json`, which named the archived
    stage and would have rewritten the wrong generation's labels; both real
    callers pass the stage's own label file explicitly, so the default is
    now "touch nothing" rather than "touch mvp".

    Raises `ValueError` before touching anything if this episode carries
    course-route marks - see the module docstring. `routes_root` is the
    route tree to check (default `course_routes.ROUTES_ROOT`)."""
    episode_dir = Path(episode_dir)
    if has_marks(episode_dir, routes_root):
        named = ", ".join(str(p) for p in route_files(episode_dir, routes_root))
        raise ValueError(
            f"refusing to trim {episode_dir}: it carries hand-marked course-route "
            f"rings ({named}). Route marks are anchored to game_time and a trim "
            f"can delete the frames they name; deciding which rings survive is "
            f"not a mechanical remap. Delete the route file(s) first if the marks "
            f"are to be redone.")
    manifest = json.loads((episode_dir / "manifest.json").read_text())
    if manifest.get("frames_pruned"):
        raise ValueError(
            f"refusing to trim {episode_dir}: it is PRUNED - `frames.bin` holds "
            f"only the frames around its takeover spans and `frames_index.json` "
            f"binds them to ticks. Trimming rewrites frames and ticks positionally "
            f"and knows nothing about that index, so it would leave the binding "
            f"pointing at the wrong rows. (It already failed here, but on the "
            f"tick-count check and with a misleading message.)")
    n = manifest["n_frames"]
    if not (0 <= start_idx <= end_idx < n):
        raise ValueError(f"trim range [{start_idx}, {end_idx}] invalid for {n} frames")

    h, w, c = manifest["frame_shape"]
    frame_nbytes = h * w * c
    n_kept = end_idx - start_idx + 1

    frames_path = episode_dir / "frames.bin"
    expected_size = n * frame_nbytes
    actual_size = frames_path.stat().st_size
    if actual_size != expected_size:
        raise ValueError(f"frames.bin is {actual_size} bytes, manifest implies {expected_size} "
                          f"({n} frames x {frame_nbytes} bytes/frame) - refusing to trim")

    all_lines = (episode_dir / "ticks.jsonl").read_text().splitlines()
    if len(all_lines) != n:
        raise ValueError(f"ticks.jsonl has {len(all_lines)} lines, manifest says {n} frames - "
                          f"refusing to trim")
    kept_lines = all_lines[start_idx:end_idx + 1]

    # optional - only policy-driven recordings have this sidecar at all -
    # but when present it's held to the same strictness as ticks.jsonl:
    # refuse rather than silently write a misaligned sidecar
    policy_path = episode_dir / POLICY_SIDECAR
    policy_tmp = None
    if policy_path.exists():
        policy_lines = policy_path.read_text().splitlines()
        if len(policy_lines) != n:
            raise ValueError(f"{POLICY_SIDECAR} has {len(policy_lines)} lines, manifest says "
                              f"{n} frames - refusing to trim")
        policy_tmp = episode_dir / f"{POLICY_SIDECAR}.tmp"
        policy_tmp.write_text(_reindex_policy_log(policy_lines[start_idx:end_idx + 1], start_idx))

    frames_tmp = episode_dir / "frames.bin.tmp"
    ticks_tmp = episode_dir / "ticks.jsonl.tmp"
    _copy_byte_range(frames_path, frames_tmp, start_idx * frame_nbytes, n_kept * frame_nbytes)
    ticks_tmp.write_text("\n".join(kept_lines) + "\n")

    os.replace(frames_tmp, frames_path)
    os.replace(ticks_tmp, episode_dir / "ticks.jsonl")
    if policy_tmp is not None:
        os.replace(policy_tmp, policy_path)

    kept_seqs = [json.loads(line)["seq"] for line in kept_lines]
    new_manifest = dict(manifest)
    new_manifest.update(_recount(kept_seqs))
    new_manifest["trim"] = {"original_n_frames": n, "start_idx": start_idx, "end_idx": end_idx}
    (episode_dir / "manifest.json").write_text(json.dumps(new_manifest, indent=2))

    if labels_path is not None:
        _trim_labels(labels_path, str(episode_dir), start_idx, end_idx)

    return new_manifest


def _copy_byte_range(src_path: Path, dst_path: Path, start_byte: int, n_bytes: int) -> None:
    with src_path.open("rb") as src, dst_path.open("wb") as dst:
        src.seek(start_byte)
        remaining = n_bytes
        while remaining > 0:
            chunk = src.read(min(_CHUNK_BYTES, remaining))
            if not chunk:
                raise IOError("frames.bin ended earlier than expected mid-copy")
            dst.write(chunk)
            remaining -= len(chunk)


def _recount(kept_seqs: list[int]) -> dict:
    """Re-derives the frame-drop-accounting fields `EpisodeWriter.close()`
    would have produced had the episode only ever contained the kept
    ticks - same incremental gap logic as `EpisodeWriter.write()`, applied
    after the fact instead of during recording."""
    decode_failures = sum(1 for s in kept_seqs if s == -1)
    addon_seq_gaps: list[tuple[int, int, int]] = []
    last_good_seq: int | None = None
    for s in kept_seqs:
        if s == -1:
            continue
        if last_good_seq is not None:
            gap = (s - last_good_seq) % SEQ_WRAP
            if gap > 1:
                addon_seq_gaps.append((last_good_seq, s, gap - 1))
        last_good_seq = s
    return {
        "n_frames": len(kept_seqs),
        "decode_failures": decode_failures,
        "dropped_tick_fraction": decode_failures / max(len(kept_seqs), 1),
        "addon_seq_gaps": addon_seq_gaps,
        "addon_seq_gaps_missed_total": sum(g[2] for g in addon_seq_gaps),
    }


def _reindex_policy_log(kept_lines: list[str], start_idx: int) -> str:
    """`kept_lines` is already sliced to `[start_idx, end_idx]` - this just
    rewrites each row's own `frame_idx` field to match its new position
    (`_trim_labels`'s reindexing, applied to the sidecar instead of the
    label file). A row with no `frame_idx` at all is passed through
    unchanged rather than dropped - better a slightly-wrong row survives
    than the whole trim aborting on one malformed line in a diagnostics
    file."""
    out_lines = []
    for line in kept_lines:
        row = json.loads(line)
        if "frame_idx" in row:
            row["frame_idx"] -= start_idx
        out_lines.append(json.dumps(row))
    return "\n".join(out_lines) + "\n"


def _trim_labels(labels_path: Path, episode: str, start_idx: int, end_idx: int) -> None:
    labels = load_labels(labels_path)
    kept = []
    for lbl in labels:
        if lbl["episode"] != episode:
            kept.append(lbl)
            continue
        if start_idx <= lbl["frame_idx"] <= end_idx:
            kept.append({**lbl, "frame_idx": lbl["frame_idx"] - start_idx})
        # else: this frame no longer exists in the trimmed episode - drop it
    save_labels(kept, labels_path)
