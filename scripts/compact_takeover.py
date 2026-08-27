#!/usr/bin/env python3
"""Shrink a recording to the parts that are actually still data.

Two modes, because there are two different reasons to keep a frame.

## `--mode takeover` (the default, unchanged)

A DAgger flight is ~4000 frames of which only the takeover stretches become
chunks (`extract_chunks` keeps `source="human"` only). At 6 MB/frame that is
~24 GB on disk to yield a few hundred usable chunks, and every pass over it -
detection caching most of all, at ~21 ms/frame - pays for the whole thing.

Keeping the takeover runs plus a margin typically removes 80-90% of the frames
while changing the extracted chunks not at all. Labelled frames are kept on
top of that, additively.

    .venv/bin/python scripts/compact_takeover.py dagger_1 dagger_2 ...
    .venv/bin/python scripts/compact_takeover.py --all-takeover --dry-run

### Two correctness traps this has to avoid

**Chunk extraction is positional.** `extract_chunks` slices
`ticks[t : t+horizon]` and assumes they are consecutive in time. After
compaction the surviving frames are adjacent by index but seconds apart by
clock, so a chunk spanning a cut would silently describe a jump across the
course as one 8-tick action. `chunks.extract_chunks` now rejects any chunk
whose internal gaps exceed `max_gap_s`, which makes compaction safe. Verified
to drop zero chunks from uncompacted recordings.

**Feature state is sequential.** `build_base_matrix` carries last-known ring
position and `age_s` from tick to tick, so the first frames after a cut would
inherit state from a frame that is no longer adjacent. `--pad` keeps N frames
either side of each takeover run: enough for `age_s` to re-establish on the
next detection, and it also preserves the run-up that shows *why* the takeover
happened.

## `--mode labels-only` (2026-08-27)

For a recording that has been **retired from policy training** and is being
kept only for its labels. A human demonstration is 100% `source="human"`, so
takeover mode sees one segment covering the whole episode and frees nothing -
correct for a demonstration that still trains a policy, useless for one that
no longer does.

Labels-only keeps the labelled frames and nothing else. `--label-pad` defaults
to **0** here, and that is the whole point: the temporal-continuity reasons for
padding above (feature state, `age_s` re-establishment, chunk gap limits) apply
to *chunks*, and a retired episode yields no chunks. It is a bag of labelled
stills now. Measured on run1-run13/run16-run20: 2,327 labelled of 47,114
frames, so pad 0 keeps 4.9% and frees 95% of 291 GB.

    .venv/bin/python scripts/compact_takeover.py --mode labels-only \\
        --in-place run6 run7 ...

## The trap that has already destroyed data once

**Compaction renumbers frames, and a label is keyed by `frame_idx`.** A pass on
2026-08-26 dropped 118 of 347 policy-flight labels and moved 196 more; they
were recoverable only because a label also carries `seq`, the capture counter,
which compaction preserves. `frame_idx` is positional and changes the moment a
frame ahead of it is dropped; `seq` is the stable identity.

So compaction here does not stop at the frames. Every label store listed in
`--labels` is **remapped afterwards, joining on `seq`**, and the join is
verified: the row count per store must be unchanged, and the tick now sitting
at each row's new `frame_idx` must carry that row's `seq`. A label pointing at
the wrong frame is worse than a deleted one, so an unmappable row aborts the
run rather than being silently dropped (`--allow-orphan-labels` overrides).

The remap is a pure function of (compacted episode on disk, row `seq`), so it
is idempotent: `--remap-only` re-runs and re-verifies it at any time, which is
also how an interrupted run is repaired.

The original is never modified - a compacted copy is written to
`<name>_compact` unless `--in-place` is given, and even `--in-place` commits by
two atomic renames through `<name>_old`, never by writing over the original.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import numpy as np

from mountnav.recorder.writer import EpisodeWriter, read_episode

DEFAULT_PAD = 32          # ~0.67s at 21ms/tick

#: Frames kept either side of a LABELLED frame in **takeover** mode. Smaller
#: than the takeover pad because a label needs no run-up to be meaningful — it
#: is the frame itself that is the data — but a couple of neighbours are cheap
#: and keep the frame inspectable in context in the labeler.
DEFAULT_LABEL_PAD = 5

#: ...and 0 in **labels-only** mode. A retired episode produces no chunks, so
#: nothing downstream reads a neighbouring frame; context in the labeler is not
#: worth 4x the bytes when the reason for compacting at all is disk.
LABELS_ONLY_PAD = 0

MODES = ("takeover", "labels-only")

#: Every store keyed on (episode, frame_idx). They have different row shapes -
#: `hsv_estimate`, `uv`/`mean_hsv`, `skip` - but all three carry `episode`,
#: `frame_idx` and `seq`, which is all the remap needs.
DEFAULT_LABEL_STORES = (
    Path("data/labels/hybrid/ring_bboxes.json"),
    Path("data/labels/mvp/ring_bboxes.json"),
    Path("data/labels/mvp/ring_labels.json"),
)

#: Refuse to start an episode unless this much slack remains after it. The
#: compacted copy lives beside the original until the rename, so peak usage is
#: original + output; running out mid-write is the one way to lose both.
FREE_MARGIN_BYTES = 2 * 1024 ** 3


def label_segments(ticks, labelled_seqs: set[int], pad: int,
                   n: int) -> list[tuple[int, int]]:
    """Padded windows around every LABELLED frame.

    Compaction renumbers frames, and a label is keyed by `frame_idx` — so
    dropping a labelled frame destroys hand-made data that cannot be
    regenerated, and *keeping* it at a different index is worse still,
    because the label then silently describes a different image.

    This happened on 2026-08-26: a compaction pass dropped 118 of 347
    policy-flight labels and moved 196 more. They were recoverable only
    because a label also carries `seq` and the rewritten `ticks.jsonl`
    preserves it. Cheaper to never lose them.
    """
    if not labelled_seqs:
        return []
    hits = [i for i, t in enumerate(ticks) if t.seq in labelled_seqs]
    return [(max(0, i - pad), min(n, i + pad + 1)) for i in hits]


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def takeover_segments(ticks, pad: int, n: int) -> list[tuple[int, int]]:
    """Contiguous `source="human"` runs, padded and merged where they touch."""
    flags = [t.action.source == "human" for t in ticks]
    segs, start = [], None
    for i, f in enumerate(flags):
        if f and start is None:
            start = i
        elif not f and start is not None:
            segs.append((start, i)); start = None
    if start is not None:
        segs.append((start, len(flags)))
    return _merge([(max(0, a - pad), min(n, b + pad)) for a, b in segs])


def plan_segments(ticks, mode: str, pad: int, label_pad: int,
                  labelled_seqs: set[int] | None, n: int) -> list[tuple[int, int]]:
    """Which index spans survive, for either mode.

    Split out from `compact` so the decision is testable without an episode on
    disk — it is the part that, got wrong, deletes something irreplaceable.
    """
    labels = label_segments(ticks, labelled_seqs or set(), label_pad, n)
    if mode == "labels-only":
        return _merge(labels)
    return _merge(takeover_segments(ticks, pad, n) + labels)


# --------------------------------------------------------------------------
# label stores: the join on `seq`
# --------------------------------------------------------------------------

def seq_index(episode_dir: Path) -> dict[int, int]:
    """`seq -> frame_idx` for an episode, read from ticks.jsonl alone.

    Deliberately does not touch frames.bin: the remap must be runnable (and
    re-runnable) without paging 17 GB of pixels back off disk.

    A decode failure writes `seq = -1` as an explicit "unknown" sentinel and
    several frames can carry it, so it is never a usable key and is excluded.
    A duplicate seq would make the join ambiguous; first occurrence wins and
    `duplicate_seqs` reports it so the caller can refuse.
    """
    idx: dict[int, int] = {}
    for i, line in enumerate((episode_dir / "ticks.jsonl").read_text().splitlines()):
        seq = json.loads(line)["seq"]
        if seq == -1:
            continue
        idx.setdefault(int(seq), i)
    return idx


def duplicate_seqs(episode_dir: Path) -> list[int]:
    seen: set[int] = set()
    dupes: set[int] = set()
    for line in (episode_dir / "ticks.jsonl").read_text().splitlines():
        seq = json.loads(line)["seq"]
        if seq == -1:
            continue
        (dupes if int(seq) in seen else seen).add(int(seq))
    return sorted(dupes)


def remap_rows(rows: list[dict], index_by_episode: dict[str, dict[int, int]]
               ) -> tuple[list[dict], int, int, list[dict]]:
    """Rewrite `frame_idx` from `seq` for every row of a remapped episode.

    Returns `(new_rows, moved, kept_in_place, orphans)`. Rows belonging to an
    episode not in `index_by_episode` pass through untouched — the stores hold
    37/25/5 episodes and a compaction pass touches a handful.

    The row list is rebuilt element-for-element rather than filtered: losing a
    label is exactly the failure this function exists to prevent, so it is not
    something a caller can opt into by accident. An unmappable row is returned
    in `orphans` *and* left in place for the caller to decide about.
    """
    out: list[dict] = []
    moved = same = 0
    orphans: list[dict] = []
    for row in rows:
        name = Path(row["episode"]).name
        idx = index_by_episode.get(name)
        if idx is None:
            out.append(row)
            continue
        seq = row.get("seq")
        # `-1` is the decode-failure sentinel and can repeat within an episode,
        # so `seq_index` never keys on it and this lookup always misses — by
        # design. Such a row becomes an orphan (the caller aborts) rather than
        # being re-pointed at whatever now sits at its old frame_idx.
        if seq is None or int(seq) not in idx:
            orphans.append(row)
            out.append(row)
            continue
        new = idx[int(seq)]
        if new == row.get("frame_idx"):
            same += 1
            out.append(row)
        else:
            moved += 1
            out.append({**row, "frame_idx": new})
    assert len(out) == len(rows), "remap must never change the row count"
    return out, moved, same, orphans


def verify_rows(rows: list[dict], index_by_episode: dict[str, dict[int, int]]) -> list[dict]:
    """Rows whose `seq` does not match the tick now sitting at `frame_idx`."""
    bad = []
    for row in rows:
        idx = index_by_episode.get(Path(row["episode"]).name)
        if idx is None:
            continue
        seq = row.get("seq")
        if seq is None or idx.get(int(seq)) != row.get("frame_idx"):
            bad.append(row)
    return bad


#: One backup per store per process, not one per episode. A run that touches
#: 18 episodes rewrites each store 18 times; the copy worth keeping is the
#: state before the FIRST of them, so later writes must not overwrite it.
_BACKED_UP: dict[Path, Path] = {}


def _backup(path: Path) -> Path:
    if path in _BACKED_UP:
        return _BACKED_UP[path]
    dst = path.with_suffix(path.suffix + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(path, dst)
    _BACKED_UP[path] = dst
    return dst


def remap_stores(stores: list[Path], index_by_episode: dict[str, dict[int, int]],
                 dry_run: bool, allow_orphans: bool) -> list[dict]:
    """Remap and verify every store. Idempotent: safe to re-run."""
    reports = []
    for store in stores:
        if not store.exists():
            continue
        rows = json.loads(store.read_text())
        new_rows, moved, same, orphans = remap_rows(rows, index_by_episode)
        touched = sum(1 for r in rows
                      if Path(r["episode"]).name in index_by_episode)
        rep = {"store": str(store), "rows": len(rows), "touched": touched,
               "moved": moved, "in_place": same, "orphans": len(orphans)}
        if orphans and not allow_orphans:
            names = sorted({Path(r["episode"]).name for r in orphans})
            raise SystemExit(
                f"{store}: {len(orphans)} label rows have a seq that no longer "
                f"exists in {names} — compaction dropped a labelled frame. "
                f"Refusing to rewrite the store. Restore the episode, or pass "
                f"--allow-orphan-labels to accept the loss knowingly.")
        if not dry_run and new_rows != rows:
            rep["backup"] = str(_backup(store))
            store.write_text(json.dumps(new_rows, indent=1) + "\n")
            after = json.loads(store.read_text())
            assert len(after) == len(rows), "row count changed on write"
            bad = verify_rows(after, index_by_episode)
            if bad and not allow_orphans:
                raise SystemExit(f"{store}: {len(bad)} rows fail seq/frame_idx "
                                 f"verification after write")
            rep["verified_bad"] = len(bad)
        reports.append(rep)
    return reports


def load_labelled_seqs(stores: list[Path]) -> tuple[dict[str, set[int]], list[dict]]:
    """Union of every store's labelled seqs, per episode, plus unjoinable rows.

    **The union is the whole point.** run1-run20 are MVP-era recordings, so
    most of their labels live in `mvp/ring_bboxes.json` — 1,361 rows that
    `hybrid/ring_bboxes.json` knows nothing about, against 945 that it does.
    Reading only the old default store would have protected 945 of 2,327
    labelled frames on exactly these episodes and discarded the other 1,382.
    That is the 2026-08-26 incident at twelve times the scale, so the default
    is all three stores and `--labels` only ever narrows it deliberately.

    A row whose `seq` is missing or `-1` is returned in the second element and
    NOT used as a key: `-1` is the decoder's explicit "unknown" sentinel, and
    several ticks in one episode can carry it (measured 2026-08-27: 11 in
    `evalrr40_facing_vec256_wild_preserve`, 9 in `g3_h4_rearm_wild`). Joining
    on it would let those frames collide and take each other's labels — a
    label silently describing a different image, which is worse than a
    deleted one. The rule here is **refuse, never guess**.
    """
    by_ep: dict[str, set[int]] = {}
    unjoinable: list[dict] = []
    for store in stores:
        if not store.exists():
            continue
        for row in json.loads(store.read_text()):
            seq = row.get("seq")
            if seq is None or int(seq) == -1:
                unjoinable.append({**row, "_store": str(store)})
                continue
            by_ep.setdefault(Path(row["episode"]).name, set()).add(int(seq))
    return by_ep, unjoinable


# --------------------------------------------------------------------------
# compaction
# --------------------------------------------------------------------------

def _recover(episode_dir: Path) -> str | None:
    """Finish or roll back an interrupted `--in-place` commit.

    The commit is `orig -> <name>_old`, `<name>_compact -> orig`, `rmtree
    <name>_old`: two atomic renames, so an interruption leaves exactly one of
    three recoverable states and never a half-written episode.
    """
    old = episode_dir.parent / f"{episode_dir.name}_old"
    tmp = episode_dir.parent / f"{episode_dir.name}_compact"
    note = None
    if old.exists():
        if episode_dir.exists() and (episode_dir / "manifest.json").exists():
            shutil.rmtree(old)                      # rename #2 had landed
            note = "cleaned up interrupted commit"
        else:
            old.rename(episode_dir)                 # rename #2 had not
            note = "rolled back interrupted commit"
    if tmp.exists():
        shutil.rmtree(tmp)                          # never trust a partial copy
        note = (note + "; " if note else "") + "discarded partial copy"
    return note


def _verify_output(out: Path, expect_n: int, shape, labelled_seqs: set[int]) -> None:
    manifest = json.loads((out / "manifest.json").read_text())
    if manifest["n_frames"] != expect_n:
        raise SystemExit(f"{out}: manifest says {manifest['n_frames']} frames, "
                         f"expected {expect_n}")
    h, w, c = shape
    want = expect_n * h * w * c
    got = (out / "frames.bin").stat().st_size
    if got != want:
        raise SystemExit(f"{out}: frames.bin is {got} bytes, expected {want}")
    n_ticks = sum(1 for _ in (out / "ticks.jsonl").open())
    if n_ticks != expect_n:
        raise SystemExit(f"{out}: {n_ticks} ticks, expected {expect_n}")
    idx = seq_index(out)
    missing = sorted(s for s in labelled_seqs if s not in idx)
    if missing:
        raise SystemExit(f"{out}: {len(missing)} labelled seqs are not in the "
                         f"compacted episode, e.g. {missing[:5]}")


def compact(episode_dir: Path, pad: int, dry_run: bool, in_place: bool,
            labelled_seqs: set[int] | None = None,
            label_pad: int = DEFAULT_LABEL_PAD,
            mode: str = "takeover") -> dict:
    recovered = None if dry_run else _recover(episode_dir)
    manifest, frames, ticks = read_episode(episode_dir)
    n = len(ticks)
    labelled_seqs = labelled_seqs or set()
    segs = plan_segments(ticks, mode, pad, label_pad, labelled_seqs, n)
    keep = sum(b - a for a, b in segs)
    src_bytes = (episode_dir / "frames.bin").stat().st_size
    info = {"episode": episode_dir.name, "frames": n, "kept": keep,
            "segments": len(segs),
            "labelled": len(labelled_seqs),
            "recovered": recovered,
            "pct": 100.0 * keep / n if n else 0.0,
            "gb_before": src_bytes / 1e9,
            "gb_after": src_bytes / 1e9 * (keep / n if n else 0)}
    if dry_run or not segs or keep == n:
        return info

    dupes = duplicate_seqs(episode_dir)
    if dupes and labelled_seqs & set(dupes):
        raise SystemExit(f"{episode_dir.name}: labelled seqs {sorted(labelled_seqs & set(dupes))[:5]} "
                         f"occur more than once — the seq join would be ambiguous")

    out = episode_dir.parent / f"{episode_dir.name}_compact"
    if out.exists():
        shutil.rmtree(out)
    need = int(keep * np.prod(frames[0].shape)) + FREE_MARGIN_BYTES
    free = shutil.disk_usage(episode_dir.parent).free
    if free < need:
        raise SystemExit(f"{episode_dir.name}: needs {need/1e9:.1f} GB free "
                         f"(output + {FREE_MARGIN_BYTES/1e9:.0f} GB margin), "
                         f"only {free/1e9:.1f} GB available")
    side = episode_dir / "policy.jsonl"
    rows = [json.loads(l) for l in side.open()] if side.exists() else None

    w = EpisodeWriter(out, frames[0].shape,
                      manifest={**manifest,
                                "compacted_from": episode_dir.name,
                                "compacted_mode": mode,
                                "compacted_segments": [list(s) for s in segs],
                                "compacted_pad": pad if mode == "takeover" else label_pad})
    kept_rows = []
    for a, b in segs:
        for i in range(a, b):
            w.write(np.asarray(frames[i]), ticks[i])
            if rows is not None and i < len(rows):
                kept_rows.append({**rows[i], "frame_idx": len(kept_rows),
                                  "orig_frame_idx": i})
    new_manifest = w.close()
    if kept_rows:
        with (out / "policy.jsonl").open("w") as f:
            for r in kept_rows:
                f.write(json.dumps(r) + "\n")
    if rows is not None:
        # The FULL sidecar is preserved, not just the kept rows. Frames are
        # 99.9% of an episode's bytes; policy.jsonl is a few MB. The dropped
        # rows describe what the POLICY was doing on frames that never become
        # training data - which is where several of this session's findings
        # came from (blind committed-rotation analysis, predicted vs human on
        # the same frame). Compaction should cost disk, not evidence.
        with (out / "policy_full.jsonl").open("w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    for extra in ("review.txt",):
        if (episode_dir / extra).exists():
            shutil.copy2(episode_dir / extra, out / extra)

    # Verify BEFORE the original is unreachable. Nothing below this line can
    # be undone by re-running.
    _verify_output(out, keep, frames[0].shape, labelled_seqs)

    info["out"] = str(out)
    info["written"] = new_manifest["n_frames"]
    if in_place:
        del frames                     # release the memmap before the rename
        old = episode_dir.parent / f"{episode_dir.name}_old"
        episode_dir.rename(old)
        out.rename(episode_dir)
        shutil.rmtree(old)
        info["out"] = str(episode_dir)
    return info


def update_plan(names: list[str], plan_path: Path) -> int:
    """Set `compacted: true` for every episode just compacted."""
    rows = json.loads(plan_path.read_text())
    n = 0
    for row in rows:
        if row.get("run_hint") in names and not row.get("compacted"):
            row["compacted"] = True
            n += 1
    if n:
        _backup(plan_path)
        # `plan.save_plan`'s section-grouped layout, kept by hand here so this
        # script does not depend on constructing PlanEntry objects it would
        # have to keep in sync with.
        lines, prev = ["["], None
        for i, row in enumerate(rows):
            if prev is not None and row.get("section") != prev:
                lines.append("")
            lines.append(f"  {json.dumps(row)}" + ("," if i < len(rows) - 1 else ""))
            prev = row.get("section")
        lines.append("]")
        plan_path.write_text("\n".join(lines) + "\n")
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("episodes", nargs="*")
    ap.add_argument("--mode", choices=MODES, default="takeover",
                    help="takeover: keep human-sourced runs + labelled frames "
                         "(default). labels-only: keep ONLY labelled frames, "
                         "for an episode retired from policy training")
    ap.add_argument("--all-takeover", action="store_true",
                    help="every episode whose ticks contain human-sourced frames")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--pad", type=int, default=DEFAULT_PAD,
                    help=f"frames kept either side of a takeover run "
                         f"(default {DEFAULT_PAD}); needed so feature state "
                         f"re-establishes and the run-up is preserved. "
                         f"Unused in labels-only mode")
    ap.add_argument("--label-pad", type=int, default=None,
                    help=f"frames kept either side of a LABELLED frame "
                         f"(default {DEFAULT_LABEL_PAD} in takeover mode, "
                         f"{LABELS_ONLY_PAD} in labels-only mode — a retired "
                         f"episode yields no chunks, so nothing needs the "
                         f"neighbours). Labels are keyed by frame_idx and "
                         f"cannot be regenerated, so a labelled frame is "
                         f"never dropped")
    ap.add_argument("--labels", type=Path, action="append", default=None,
                    help="label store to protect and remap; repeatable. "
                         "Default: all three "
                         f"({', '.join(str(p) for p in DEFAULT_LABEL_STORES)})")
    ap.add_argument("--drop-labelled", action="store_true",
                    help="compact without protecting labelled frames — the old "
                         "behaviour, which destroyed 118 labels on 2026-08-26")
    ap.add_argument("--allow-orphan-labels", action="store_true",
                    help="write the remapped stores even if some row's seq no "
                         "longer exists in its episode (i.e. a label was lost)")
    ap.add_argument("--no-remap", action="store_true",
                    help="skip the label-store remap. Only safe if nothing "
                         "moved; the stores are then STALE")
    ap.add_argument("--remap-only", action="store_true",
                    help="do not compact anything; just remap and verify the "
                         "label stores against the named episodes as they are "
                         "on disk now. Idempotent — this is how an interrupted "
                         "run is repaired")
    ap.add_argument("--update-plan", action="store_true",
                    help="set compacted:true in data/course_plan.json for "
                         "everything compacted")
    ap.add_argument("--plan", type=Path, default=Path("data/course_plan.json"))
    ap.add_argument("--dry-run", action="store_true", help="report, change nothing")
    ap.add_argument("--in-place", action="store_true",
                    help="replace the original (default: write <name>_compact)")
    args = ap.parse_args()

    stores = list(args.labels) if args.labels else list(DEFAULT_LABEL_STORES)
    label_pad = args.label_pad
    if label_pad is None:
        label_pad = LABELS_ONLY_PAD if args.mode == "labels-only" else DEFAULT_LABEL_PAD

    names = list(args.episodes)
    if args.all_takeover:
        for d in sorted(args.episodes_root.iterdir()):
            if not (d / "manifest.json").exists() or d.name in names:
                continue
            if d.name.endswith(("_compact", "_old")):
                continue                      # already done / mid-commit
            try:
                _m, _f, ticks = read_episode(d)
            except Exception:
                continue
            # A takeover recording is MIXED: the policy flew and the human
            # intervened. A pure human demonstration (run1-31) is entirely
            # human-sourced and must not be touched by THIS mode - takeover
            # compaction would keep every frame of it anyway. Retiring one is
            # --mode labels-only, named explicitly.
            srcs = {t.action.source for t in ticks}
            if {"human", "policy"} <= srcs:
                names.append(d.name)
    if not names:
        raise SystemExit("no episodes selected")

    # seq is the join key that survives renumbering; frame_idx is not
    by_ep: dict[str, set[int]] = {}
    if not args.drop_labelled:
        by_ep, unjoinable = load_labelled_seqs(stores)
        n_lab = sum(len(v) for v in by_ep.values())
        here = sum(len(by_ep.get(n, ())) for n in names)
        print(f"protecting {n_lab} labelled frames across {len(by_ep)} episodes "
              f"({here} of them in the {len(names)} selected here; pad "
              f"{label_pad}); --drop-labelled disables this")
        print(f"stores: {', '.join(str(s) for s in stores)}")
        selected = [r for r in unjoinable if Path(r["episode"]).name in names]
        if selected:
            eps = sorted({Path(r["episode"]).name for r in selected})
            raise SystemExit(
                f"{len(selected)} label rows on {eps} have seq missing or -1 "
                f"(the decode-failure sentinel, which repeats within an "
                f"episode and so cannot be a join key). Compacting would "
                f"leave them pointing at the wrong frame. Refusing — repair "
                f"or delete those rows first, or exclude the episode.")
        if unjoinable:
            print(f"note: {len(unjoinable)} rows elsewhere in the stores have "
                  f"seq missing or -1 and could never be remapped; none is on "
                  f"a selected episode")
        print()
    else:
        print("WARNING --drop-labelled: labelled frames are NOT protected\n")

    if args.remap_only:
        index = {n: seq_index(args.episodes_root / n) for n in names
                 if (args.episodes_root / n / "ticks.jsonl").exists()}
        for rep in remap_stores(stores, index, args.dry_run, args.allow_orphan_labels):
            print(f"{Path(rep['store']).parent.name}/{Path(rep['store']).name:18s} "
                  f"{rep['rows']:5d} rows  {rep['touched']:5d} touched  "
                  f"{rep['moved']:5d} moved  {rep['in_place']:5d} already correct  "
                  f"{rep['orphans']:3d} orphaned"
                  + ("  [dry run]" if args.dry_run else ""))
        return

    if args.mode == "labels-only" and not args.drop_labelled:
        empty = [n for n in names if not by_ep.get(n)]
        if empty:
            raise SystemExit(f"labels-only would delete every frame of {empty} "
                             f"— they have no labels. Refusing.")

    tot_b = tot_a = 0.0
    done: list[str] = []
    for name in names:
        d = args.episodes_root / name
        if not (d / "manifest.json").exists():
            print(f"{name}: no such episode, skipping"); continue
        i = compact(d, args.pad, args.dry_run, args.in_place,
                    labelled_seqs=by_ep.get(name), label_pad=label_pad,
                    mode=args.mode)
        tot_b += i["gb_before"]; tot_a += i["gb_after"]
        if i.get("recovered"):
            print(f"{name:26s} {i['recovered']}")
        print(f"{name:26s} {i['frames']:5d} -> {i['kept']:5d} frames "
              f"({i['pct']:5.1f}%)  {i['segments']:4d} segments  "
              + (f"{i['labelled']:4d} lab  " if i.get('labelled') else "         ")
              + f"{i['gb_before']:5.1f} -> {i['gb_after']:4.1f} GB"
              + ("  [dry run]" if args.dry_run else f"  -> {Path(i.get('out','')).name}"))
        # Remap immediately, per episode, so an interruption leaves at most
        # one episode's stores stale — and --remap-only repairs even that.
        if i.get("out") and not args.no_remap and args.in_place:
            done.append(name)
            index = {name: seq_index(d)}
            for rep in remap_stores(stores, index, False, args.allow_orphan_labels):
                if rep["touched"]:
                    print(f"    {Path(rep['store']).parent.name}/"
                          f"{Path(rep['store']).name}: {rep['touched']} rows, "
                          f"{rep['moved']} moved, {rep['orphans']} orphaned")
    if tot_b:
        print(f"\ntotal {tot_b:.0f} GB -> {tot_a:.0f} GB "
              f"({tot_b/max(tot_a,1e-9):.1f}x smaller, "
              f"same factor off every detection-caching pass)")
    if done and not args.no_remap:
        index = {n: seq_index(args.episodes_root / n) for n in done}
        bad_total = 0
        for store in stores:
            if store.exists():
                bad_total += len(verify_rows(json.loads(store.read_text()), index))
        print(f"label remap verified: {bad_total} rows disagree with their "
              f"episode's ticks (must be 0)")
    if args.update_plan and done and not args.dry_run:
        print(f"course_plan.json: marked {update_plan(done, args.plan)} rows compacted")


if __name__ == "__main__":
    main()
