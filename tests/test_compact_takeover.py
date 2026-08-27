"""Compaction must never destroy a hand-made label.

Compaction renumbers frames and a label is keyed by `frame_idx`, so dropping a
labelled frame loses data that cannot be regenerated — and keeping it at a
different index is worse, because the label then silently describes a
different image. That happened on 2026-08-26: a pass dropped 118 of 347
policy-flight labels and moved 196 more, recoverable only because a label also
carries `seq` and the rewritten ticks preserve it.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compact_takeover import _merge, label_segments, takeover_segments  # noqa: E402


def _ticks(sources, seq0=5000):
    return [SimpleNamespace(seq=seq0 + i, action=SimpleNamespace(source=s))
            for i, s in enumerate(sources)]


def test_labelled_frames_are_kept_even_with_no_takeover_near_them():
    ticks = _ticks(["policy"] * 100)
    assert takeover_segments(ticks, 10, 100) == []      # nothing human here
    segs = label_segments(ticks, {5050}, pad=5, n=100)
    assert segs == [(45, 56)]                           # the frame plus 5 each side
    kept = {i for a, b in segs for i in range(a, b)}
    assert 50 in kept


def test_a_label_at_the_edge_clamps_instead_of_running_off():
    ticks = _ticks(["policy"] * 20)
    assert label_segments(ticks, {5000}, pad=5, n=20) == [(0, 6)]
    assert label_segments(ticks, {5019}, pad=5, n=20) == [(14, 20)]


def test_label_windows_merge_with_takeover_segments():
    # human run at 40..50, a label at 55 -> one merged span, not two
    ticks = _ticks(["policy"] * 40 + ["human"] * 10 + ["policy"] * 50)
    tk = takeover_segments(ticks, 5, 100)
    lb = label_segments(ticks, {5055}, pad=5, n=100)
    merged = _merge(tk + lb)
    assert len(merged) == 1
    a, b = merged[0]
    assert a <= 35 and b >= 61


def test_seqs_not_in_the_episode_are_ignored():
    ticks = _ticks(["policy"] * 10)
    assert label_segments(ticks, {999999}, pad=5, n=10) == []
    assert label_segments(ticks, set(), pad=5, n=10) == []


def test_the_2026_08_26_regression_would_now_be_caught():
    """A labelled frame sitting in what was a dropped gap survives."""
    ticks = _ticks(["human"] * 5 + ["policy"] * 90 + ["human"] * 5)
    n = len(ticks)
    tk = takeover_segments(ticks, 10, n)
    gap = {i for i in range(n)} - {i for a, b in tk for i in range(a, b)}
    victim = sorted(gap)[len(gap) // 2]
    assert victim not in {i for a, b in tk for i in range(a, b)}    # was dropped
    both = _merge(tk + label_segments(ticks, {ticks[victim].seq}, 5, n))
    assert victim in {i for a, b in both for i in range(a, b)}      # now kept


# ---------------------------------------------------------------------------
# labels-only mode (2026-08-27): retiring an episode to a bag of labelled
# stills. A human demonstration is 100% source="human", so takeover mode keeps
# every frame of it — correct while it still trains a policy, useless once it
# does not.
# ---------------------------------------------------------------------------

import json  # noqa: E402

from compact_takeover import (  # noqa: E402
    LABELS_ONLY_PAD, load_labelled_seqs, plan_segments, remap_rows,
    seq_index, verify_rows,
)


def test_takeover_mode_frees_nothing_on_a_pure_human_demonstration():
    """The exact reason labels-only had to exist: 2348 -> 2348, 1 segment."""
    ticks = _ticks(["human"] * 100)
    segs = plan_segments(ticks, "takeover", pad=32, label_pad=5,
                         labelled_seqs={5010}, n=100)
    assert segs == [(0, 100)]


def test_labels_only_keeps_the_labelled_frames_and_nothing_else():
    ticks = _ticks(["human"] * 100)
    segs = plan_segments(ticks, "labels-only", pad=32, label_pad=LABELS_ONLY_PAD,
                         labelled_seqs={5010, 5011, 5060}, n=100)
    kept = [i for a, b in segs for i in range(a, b)]
    assert kept == [10, 11, 60]                 # 3 of 100, no padding at all
    assert LABELS_ONLY_PAD == 0


def test_labels_only_ignores_the_takeover_pad_entirely():
    ticks = _ticks(["human"] * 50)
    a = plan_segments(ticks, "labels-only", pad=0, label_pad=0, labelled_seqs={5025}, n=50)
    b = plan_segments(ticks, "labels-only", pad=999, label_pad=0, labelled_seqs={5025}, n=50)
    assert a == b == [(25, 26)]


# ---------------------------------------------------------------------------
# the remap. Compaction renumbers frames; a label is keyed by frame_idx and
# joined back on seq. A label pointing at the wrong frame is worse than a
# deleted one.
# ---------------------------------------------------------------------------

def _write_episode(root, name, seqs):
    d = root / name
    d.mkdir(parents=True)
    with (d / "ticks.jsonl").open("w") as f:
        for s in seqs:
            f.write(json.dumps({"seq": s, "t_tick": 0.0, "telem": None,
                                "perception": None, "target": None,
                                "action": {"source": "human", "keys_held": []},
                                "stage_latency_ms": {}}) + "\n")
    return d


def test_a_label_follows_its_frame_when_the_frame_moves(tmp_path):
    # frames 10, 11, 60 of a 100-frame episode survive -> indices 0, 1, 2
    ep = _write_episode(tmp_path, "run6", [5010, 5011, 5060])
    rows = [{"episode": "data/episodes/run6", "frame_idx": 10, "seq": 5010, "boxes": []},
            {"episode": "data/episodes/run6", "frame_idx": 60, "seq": 5060, "boxes": []}]
    new, moved, same, orphans = remap_rows(rows, {"run6": seq_index(ep)})
    assert [r["frame_idx"] for r in new] == [0, 2]
    assert (moved, same, orphans) == (2, 0, [])
    assert verify_rows(new, {"run6": seq_index(ep)}) == []


def test_the_remap_never_changes_the_label_count(tmp_path):
    ep = _write_episode(tmp_path, "run7", [900, 901, 902])
    rows = [{"episode": "data/episodes/run7", "frame_idx": i, "seq": 900 + i}
            for i in range(3)]
    rows += [{"episode": "data/episodes/run21", "frame_idx": 5, "seq": 77}]
    new, _, _, orphans = remap_rows(rows, {"run7": seq_index(ep)})
    assert len(new) == len(rows) == 4
    assert orphans == []
    # an episode that was NOT compacted is passed through untouched
    assert new[-1] == rows[-1]


def test_the_remap_is_idempotent(tmp_path):
    ep = _write_episode(tmp_path, "run8", [10, 20, 30])
    rows = [{"episode": "data/episodes/run8", "frame_idx": 999, "seq": 20}]
    once, moved1, _, _ = remap_rows(rows, {"run8": seq_index(ep)})
    twice, moved2, same2, _ = remap_rows(once, {"run8": seq_index(ep)})
    assert once == twice and moved1 == 1 and moved2 == 0 and same2 == 1


def test_a_dropped_labelled_frame_is_reported_not_silently_moved(tmp_path):
    """seq 20 is gone from the episode. Its row must NOT be re-pointed at
    whatever now sits at index 20 — that is the 2026-08-26 failure."""
    ep = _write_episode(tmp_path, "run9", [10, 30])
    rows = [{"episode": "data/episodes/run9", "frame_idx": 1, "seq": 20}]
    new, moved, _, orphans = remap_rows(rows, {"run9": seq_index(ep)})
    assert moved == 0 and len(orphans) == 1
    assert new[0]["frame_idx"] == 1              # untouched, not guessed
    assert verify_rows(new, {"run9": seq_index(ep)}) == [new[0]]


def test_a_decode_failure_sentinel_is_never_a_join_key(tmp_path):
    ep = _write_episode(tmp_path, "run10", [-1, -1, 700])
    idx = seq_index(ep)
    assert idx == {700: 2}                       # -1 means "unknown", not a seq


def test_load_labelled_seqs_unions_every_store(tmp_path):
    """mvp/ring_bboxes.json holds 1361 rows for run1-run20 that hybrid's store
    knows nothing about; protecting only the default store discards them."""
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(json.dumps([{"episode": "data/episodes/run6", "seq": 1}]))
    b.write_text(json.dumps([{"episode": "data/episodes/run6", "seq": 2},
                             {"episode": "data/episodes/run7", "seq": 3}]))
    got, unjoinable = load_labelled_seqs([a, b, tmp_path / "missing.json"])
    assert got == {"run6": {1, 2}, "run7": {3}}
    assert unjoinable == []


def test_the_decode_failure_sentinel_is_refused_as_a_join_key_not_used(tmp_path):
    """`seq = -1` means "this frame's telemetry did not decode" and several
    ticks in one episode carry it (11 in evalrr40_facing_vec256_wild_preserve,
    9 in g3_h4_rearm_wild, measured 2026-08-27). Joining on it would let those
    frames collide and take each other's labels."""
    store = tmp_path / "s.json"
    store.write_text(json.dumps([
        {"episode": "data/episodes/run6", "frame_idx": 1, "seq": -1},
        {"episode": "data/episodes/run6", "frame_idx": 2, "seq": None},
        {"episode": "data/episodes/run6", "frame_idx": 3, "seq": 77},
    ]))
    by_ep, unjoinable = load_labelled_seqs([store])
    assert by_ep == {"run6": {77}}          # -1 never becomes a key
    assert len(unjoinable) == 2


def test_end_to_end_labels_only_compaction_moves_the_store_with_the_frames(tmp_path):
    """The whole contract in one go: a 20-frame human demonstration with 3
    labels becomes a 3-frame episode, and both stores still point at the same
    images they did before."""
    import numpy as np

    from mountnav.recorder.writer import EpisodeWriter, read_episode
    from mountnav.schemas import Action, Tick

    import compact_takeover as ct

    root = tmp_path / "episodes"
    ep = root / "run6"
    w = EpisodeWriter(ep, (2, 2, 3), manifest={"course": "x"})
    for i in range(20):
        img = np.full((2, 2, 3), i, dtype=np.uint8)
        w.write(img, Tick(seq=5000 + i, t_tick=float(i), telem=None,
                          perception=None, target=None,
                          action=Action(dyaw=0.0, dpitch=0.0, ability="none",
                                        source="human", state="VISIBLE",
                                        mouse_left=False, mouse_right=False,
                                        keys_held=()),
                          stage_latency_ms={}))
    w.close()

    store_a = tmp_path / "hybrid.json"
    store_b = tmp_path / "mvp.json"
    store_a.write_text(json.dumps([
        {"episode": "data/episodes/run6", "frame_idx": 3, "seq": 5003, "boxes": []},
        {"episode": "data/episodes/run6", "frame_idx": 17, "seq": 5017, "boxes": []},
        {"episode": "data/episodes/run21", "frame_idx": 1, "seq": 42, "boxes": []},
    ]))
    store_b.write_text(json.dumps([
        {"episode": "data/episodes/run6", "frame_idx": 9, "seq": 5009, "uv": [0, 0]},
    ]))

    by_ep, unjoinable = ct.load_labelled_seqs([store_a, store_b])
    assert unjoinable == []
    assert by_ep["run6"] == {5003, 5009, 5017}

    info = ct.compact(ep, pad=32, dry_run=False, in_place=True,
                      labelled_seqs=by_ep["run6"], label_pad=ct.LABELS_ONLY_PAD,
                      mode="labels-only")
    assert (info["frames"], info["kept"]) == (20, 3)

    reps = ct.remap_stores([store_a, store_b], {"run6": ct.seq_index(ep)},
                           dry_run=False, allow_orphans=False)
    assert [r["rows"] for r in reps] == [3, 1]        # counts unchanged

    _m, frames, ticks = read_episode(ep)
    assert [t.seq for t in ticks] == [5003, 5009, 5017]
    rows = json.loads(store_a.read_text()) + json.loads(store_b.read_text())
    assert ct.verify_rows(rows, {"run6": ct.seq_index(ep)}) == []
    for r in rows:
        if r["episode"].endswith("run6"):
            # the pixel value IS the original frame index — the label must
            # still land on the image it was drawn on
            assert frames[r["frame_idx"]][0, 0, 0] == r["seq"] - 5000
    assert not (root / "run6_old").exists() and not (root / "run6_compact").exists()


def test_labels_only_refuses_to_empty_an_unlabelled_episode(tmp_path):
    import subprocess
    import sys as _sys
    out = subprocess.run(
        [_sys.executable, str(Path(__file__).resolve().parents[1] / "scripts"
                              / "compact_takeover.py"),
         "--mode", "labels-only", "nosuchlabels", "--in-place",
         "--episodes-root", str(tmp_path), "--labels", str(tmp_path / "none.json")],
        capture_output=True, text=True)
    assert out.returncode != 0
    assert "no labels" in out.stderr or "Refusing" in out.stderr
