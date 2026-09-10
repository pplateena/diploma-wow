"""gen5 observe/emit: the incremental contract, the seq sentinel, and --status.

These pin the four behaviours the gen5 rebuild exists for, after the audit of
2026-08-27 found 40.5% of the previous training set was data the rules said to
exclude:

- work already done is skipped, and work only PARTLY done is redone;
- an episode still being recorded is skipped, never half-read;
- `seq == -1` (the telemetry-decode sentinel) never collides in a seq-keyed map;
- `--status` reports what is actually on disk.

Everything here is synthetic — no frames, no models, no GPU.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(_SCRIPTS / "gen5"))
sys.path.insert(0, str(_SCRIPTS / "perception"))

import gen5_common as g5                                        # noqa: E402
from mountnav.perception_v2.record import (                     # noqa: E402
    ObservationWriter, read_detections,
)
from mountnav.perception_v2.types import Observation, PatchGrid  # noqa: E402

GH, GW = 3, 4


# --------------------------------------------------------------------------
# fixtures: an episode, a plan, an observation store — all synthetic
# --------------------------------------------------------------------------
def make_episode(root: Path, name: str, seqs: list[int],
                 manifest: bool = True) -> Path:
    """A recorded episode. `manifest=False` is one still being written: the
    real `EpisodeWriter` only writes manifest.json in close()."""
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "frames.bin").write_bytes(b"\x00" * (len(seqs) * 2 * 2 * 3))
    (d / "ticks.jsonl").write_text(
        "".join(json.dumps({"seq": s}) + "\n" for s in seqs))
    if manifest:
        (d / "manifest.json").write_text(json.dumps(
            {"n_frames": len(seqs), "frame_shape": [2, 2, 3]}))
    return d


def make_plan(path: Path, rows: list[tuple[str, str, str]]) -> Path:
    """`rows` is (course, run_hint, section)."""
    path.write_text(json.dumps([
        {"course": c, "run_hint": r, "section": s, "kind": "eval",
         "mount": "", "n_frames": 0, "compacted": False, "policy": "",
         "note": ""} for c, r, s in rows]))
    return path


def _grid(cls: str, seed: int = 0) -> PatchGrid:
    rng = np.random.default_rng(seed)
    return PatchGrid(cls=cls, detector="dino", gh=GH, gw=GW,
                     scores=rng.random(GH * GW).astype(np.float32))


def make_observations(obs_root: Path, name: str, ep_dir: Path,
                      seqs: list[int] | None = None,
                      complete: bool = True) -> Path:
    """An observation directory as `observe_gen5.py` leaves it. `complete=False`
    stops before meta.json, exactly as a kill mid-episode would."""
    d = obs_root / name
    seqs = seqs if seqs is not None else g5.read_seqs(ep_dir)
    w = ObservationWriter(d, gh=GH, gw=GW)
    for i, s in enumerate(seqs):
        w.write(Observation(seq=s, t_capture=float(i), frame_hw=(2, 2),
                            boxes=(), grids=(_grid("current", i),
                                             _grid("next", i + 100))))
    w.close()
    g5.write_index(d, list(range(len(seqs))), seqs)
    if complete:
        fp = g5.fingerprint(ep_dir)
        (d / "meta.json").write_text(json.dumps({
            "generation": "gen5", "episode": name, "frames": len(seqs),
            "yolo": {"name": "y.pt", "md5": "abc"}, "heads": {},
            "config": {"yolo_conf": 0.1},
            "source": fp.as_dict() if fp else None}))
    return d


# --------------------------------------------------------------------------
# 1. completeness: manifest.json is the signal
# --------------------------------------------------------------------------
def test_episode_still_recording_has_no_fingerprint(tmp_path):
    """`EpisodeWriter` writes manifest.json in close(), so an episode being
    recorded right now does not have one. That is what makes the gen5 pass
    safe to run while the owner flies the next course: the in-flight episode
    is invisible, not half-read."""
    live = make_episode(tmp_path, "live", [10, 11, 12], manifest=False)
    done = make_episode(tmp_path, "done", [10, 11, 12])
    assert g5.fingerprint(live) is None
    assert g5.fingerprint(done) == g5.Fingerprint(
        n_frames=3, frame_bytes=36, seq_first=10, seq_last=12)


def test_short_frames_bin_is_not_complete(tmp_path):
    """A manifest can land while frame bytes are still in flight. A short
    frames.bin memmaps as zero-filled frames rather than failing, so the size
    is checked against the manifest's own n_frames/frame_shape."""
    d = make_episode(tmp_path, "torn", [1, 2, 3, 4])
    (d / "frames.bin").write_bytes(b"\x00" * 12)      # one frame, not four
    assert g5.fingerprint(d) is None


def test_ticks_lagging_frames_is_not_complete(tmp_path):
    d = make_episode(tmp_path, "lag", [1, 2, 3, 4])
    (d / "ticks.jsonl").write_text(json.dumps({"seq": 1}) + "\n")
    assert g5.fingerprint(d) is None


def test_torn_last_tick_line_is_dropped_not_raised(tmp_path):
    """`ticks.jsonl` is append-durable; a recording killed mid-line leaves a
    partial JSON object at the end."""
    d = make_episode(tmp_path, "torn", [1, 2, 3])
    with (d / "ticks.jsonl").open("a") as f:
        f.write('{"seq": 4')
    assert g5.read_seqs(d) == [1, 2, 3]


# --------------------------------------------------------------------------
# 2. the seq sentinel
# --------------------------------------------------------------------------
def test_sentinel_seq_never_collides_in_the_seq_map(tmp_path):
    """`seq == -1` is the telemetry-decode sentinel, not a number, and several
    frames in one episode carry it (evalrr40_facing_vec256_wild_preserve has
    11, g3_h4_rearm_wild has 9). They are OBSERVED and EMITTED — the detector
    evidence is real — but they are not addressable by seq; a seq-keyed map
    built over them would keep one row and lose the rest."""
    seqs = [100, 101, -1, 102, -1, -1, 103]
    d = tmp_path / "obs"
    d.mkdir()
    g5.write_index(d, list(range(len(seqs))), seqs)
    index = g5.read_index(d)

    assert index["n_rows"] == 7, "no row is dropped at write time"
    assert index["n_sentinel"] == 3
    assert index["sentinel_frames"] == [2, 4, 5]

    by_seq = g5.seq_index(index)
    assert by_seq == {100: 0, 101: 1, 102: 3, 103: 6}
    assert -1 not in by_seq
    # sentinel rows stay reachable — by frame_idx, which is total and unique
    assert g5.frame_index(index) == {i: i for i in range(7)}


def test_repeated_real_seq_raises_rather_than_overwriting(tmp_path):
    """seq wraps at 65536 (`strip.lua`). A repeat means seq is not a key for
    this episode, and letting the later row win is the positional-misalignment
    bug in a different costume."""
    d = tmp_path / "obs"
    d.mkdir()
    g5.write_index(d, [0, 1, 2], [65535, 0, 65535])
    with pytest.raises(ValueError, match="wrapped"):
        g5.seq_index(g5.read_index(d))


def test_seq_is_the_capture_counter_not_the_frame_index(tmp_path):
    """run21's frame 25 is seq 33103. Any join that assumes otherwise
    silently misaligns, and that has already cost this project real data."""
    ep = make_episode(tmp_path / "eps", "ep", [33078 + 5 * i for i in range(30)])
    d = tmp_path / "obs" / "ep"
    d.mkdir(parents=True)
    seqs = g5.read_seqs(ep)
    g5.write_index(d, list(range(len(seqs))), seqs)
    index = g5.read_index(d)
    assert index["seq"][25] != 25
    assert g5.frame_index(index)[25] == 25
    assert g5.seq_index(index)[index["seq"][25]] == 25


# --------------------------------------------------------------------------
# 3. incremental: done is skipped, partial and stale are redone
# --------------------------------------------------------------------------
def test_complete_observations_are_done_and_get_skipped(tmp_path):
    ep = make_episode(tmp_path / "eps", "ep", [7, 8, 9])
    obs = make_observations(tmp_path / "obs", "ep", ep)
    assert g5.obs_state(obs, g5.fingerprint(ep)) == g5.DONE


def test_observations_without_meta_are_partial_not_reused(tmp_path):
    """meta.json is written LAST. Its absence means the run died mid-episode,
    and a truncated store must never be silently reused."""
    ep = make_episode(tmp_path / "eps", "ep", [7, 8, 9])
    obs = make_observations(tmp_path / "obs", "ep", ep, complete=False)
    assert g5.obs_state(obs, g5.fingerprint(ep)) == g5.PARTIAL


def test_truncated_grids_are_partial(tmp_path):
    ep = make_episode(tmp_path / "eps", "ep", [7, 8, 9])
    obs = make_observations(tmp_path / "obs", "ep", ep)
    raw = (obs / "grids.f32").read_bytes()
    (obs / "grids.f32").write_bytes(raw[:-8])
    assert g5.obs_state(obs, g5.fingerprint(ep)) == g5.PARTIAL


def test_short_observation_run_is_partial(tmp_path):
    """A `--limit` benchmark run leaves fewer rows than the episode has. It is
    internally consistent, so only the comparison against the episode catches
    it."""
    ep = make_episode(tmp_path / "eps", "ep", [7, 8, 9, 10, 11])
    obs = make_observations(tmp_path / "obs", "ep", ep, seqs=[7, 8])
    assert g5.obs_state(obs, g5.fingerprint(ep)) == g5.PARTIAL


def test_recompacted_episode_makes_its_observations_stale(tmp_path):
    """Compaction rewrites manifest.json and frames.bin. Observations taken
    before it no longer describe the frames on disk."""
    eps = tmp_path / "eps"
    ep = make_episode(eps, "ep", [7, 8, 9, 10])
    obs = make_observations(tmp_path / "obs", "ep", ep)
    assert g5.obs_state(obs, g5.fingerprint(ep)) == g5.DONE
    make_episode(eps, "ep", [8, 9])                  # compacted under it
    assert g5.obs_state(obs, g5.fingerprint(ep)) == g5.STALE


def test_missing_observations_are_missing(tmp_path):
    ep = make_episode(tmp_path / "eps", "ep", [1, 2])
    assert g5.obs_state(tmp_path / "obs" / "ep", g5.fingerprint(ep)) == g5.MISSING


# --------------------------------------------------------------------------
# 4. emit: end to end over recorded evidence, and its own done-marker
# --------------------------------------------------------------------------
def _emit_main(argv):
    import emit_gen5
    return emit_gen5.main(argv)


def test_emit_writes_then_skips_then_redoes(tmp_path, capsys):
    eps, obs_root = tmp_path / "eps", tmp_path / "obs"
    out = tmp_path / "det"
    plan = make_plan(tmp_path / "plan.json", [("wild_preserve", "ep", "eval")])
    ep = make_episode(eps, "ep", [500, 501, -1, 502])
    make_observations(obs_root, "ep", ep)

    base = ["--plan", str(plan), "--episodes-root", str(eps),
            "--obs-root", str(obs_root), "--out-root", str(out), "--jobs", "1"]
    assert _emit_main(base) == 0
    variant = next(p for p in out.iterdir() if p.is_dir())
    ep_out = variant / "ep"
    dets = read_detections(ep_out)
    assert [d.seq for d in dets] == [500, 501, -1, 502], \
        "the sentinel frame is emitted, not dropped"
    assert json.loads((ep_out / "emitted.json").read_text())["n_sentinel_seq"] == 1
    # the join table travels with the detections
    assert g5.seq_index(g5.read_index(ep_out)) == {500: 0, 501: 1, 502: 3}

    assert _emit_main(base) == 0
    assert "1 already done, 0 without usable observations, 0 to do" \
        in capsys.readouterr().out

    (ep_out / "emitted.json").unlink()          # killed before the marker
    assert g5.det_state(ep_out, obs_root / "ep") == g5.PARTIAL
    assert _emit_main(base) == 0
    assert g5.det_state(ep_out, obs_root / "ep") == g5.DONE


def test_emit_marks_detections_stale_when_the_episode_was_re_observed(tmp_path):
    eps, obs_root, out = tmp_path / "eps", tmp_path / "obs", tmp_path / "det"
    plan = make_plan(tmp_path / "plan.json", [("c", "ep", "eval")])
    ep = make_episode(eps, "ep", [1, 2, 3])
    make_observations(obs_root, "ep", ep)
    argv = ["--plan", str(plan), "--episodes-root", str(eps),
            "--obs-root", str(obs_root), "--out-root", str(out), "--jobs", "1"]
    _emit_main(argv)
    variant = next(p for p in out.iterdir() if p.is_dir())

    make_episode(eps, "ep", [1, 2, 3, 4])                 # re-recorded
    make_observations(obs_root, "ep", ep)                 # and re-observed
    assert g5.det_state(variant / "ep", obs_root / "ep") == g5.STALE


def test_emit_refuses_to_serve_an_episode_from_another_variant(tmp_path, capsys):
    """No cross-stage and no cross-variant fallback: an episode with no usable
    observations is reported and the run exits non-zero, rather than being
    quietly filled in from a neighbouring directory. Silent fallback is how
    "which detections was this trained on" became unanswerable in v1."""
    eps, obs_root, out = tmp_path / "eps", tmp_path / "obs", tmp_path / "det"
    plan = make_plan(tmp_path / "plan.json",
                     [("c", "have", "eval"), ("c", "havent", "eval")])
    have = make_episode(eps, "have", [1, 2, 3])
    make_episode(eps, "havent", [4, 5, 6])
    make_observations(obs_root, "have", have)

    rc = _emit_main(["--plan", str(plan), "--episodes-root", str(eps),
                     "--obs-root", str(obs_root), "--out-root", str(out),
                     "--jobs", "1"])
    text = capsys.readouterr().out
    assert rc == 1, "an unobserved episode is an error, not a silent skip"
    assert "havent: not observed yet" in text
    variant = next(p for p in out.iterdir() if p.is_dir())
    assert not (variant / "havent").exists()


# --------------------------------------------------------------------------
# 5. selection: the plan is the only way in
# --------------------------------------------------------------------------
def test_course_selects_only_that_course(tmp_path):
    plan = g5.load_plan(make_plan(tmp_path / "p.json", [
        ("wild_preserve_stalom", "a", "eval"),
        ("wild_preserve_stalom", "b", "clean"),
        ("vakthros_ascent", "c", "eval")]))
    assert [r.run_hint for r in g5.select_rows(plan, ["wild"])] == ["a", "b"]
    assert [r.run_hint for r in
            g5.select_rows(plan, ["wild"], sections=["clean"])] == ["b"]


def test_an_episode_outside_the_plan_is_refused(tmp_path):
    """`--add-episodes` bypassing `--sections` is how 40.5% of the gen4
    training set became data the rules said to exclude. There is no flag here
    that adds an episode past the filter."""
    plan = g5.load_plan(make_plan(tmp_path / "p.json", [("c", "a", "eval")]))
    with pytest.raises(SystemExit, match="not in the gen5 plan"):
        g5.select_rows(plan, episodes=["zzz"])
    with pytest.raises(SystemExit, match="filtered out by"):
        g5.select_rows(plan, courses=["c"], sections=["clean"], episodes=["a"])


def test_ambiguous_course_prefix_is_an_error_not_an_empty_run(tmp_path):
    plan = g5.load_plan(make_plan(tmp_path / "p.json", [
        ("river_rapids", "a", "eval"), ("river_run", "b", "eval")]))
    with pytest.raises(SystemExit, match="ambiguous"):
        g5.select_rows(plan, ["river"])


# --------------------------------------------------------------------------
# 6. --status
# --------------------------------------------------------------------------
def test_status_counts_present_recorded_observed_emitted_outstanding(tmp_path):
    eps, obs_root, det_root = tmp_path / "eps", tmp_path / "obs", tmp_path / "det"
    plan = g5.load_plan(make_plan(tmp_path / "p.json", [
        ("wild", "full", "eval"),        # observed + emitted
        ("wild", "obsonly", "eval"),     # observed, not emitted
        ("wild", "recording", "eval"),   # on disk, no manifest yet
        ("wild", "absent", "eval"),      # not recorded at all
        ("vakthros", "v1", "clean")]))   # a second course, untouched

    full = make_episode(eps, "full", [1, 2, 3])
    obsonly = make_episode(eps, "obsonly", [4, 5])
    make_episode(eps, "recording", [6, 7], manifest=False)
    make_episode(eps, "v1", [8, 9])
    make_observations(obs_root, "full", full)
    make_observations(obs_root, "obsonly", obsonly)
    _emit_main(["--plan", str(tmp_path / "p.json"), "--episodes-root", str(eps),
                "--obs-root", str(obs_root), "--out-root", str(det_root),
                "--jobs", "1", "--episodes", "full"])
    variant = next(p for p in det_root.iterdir() if p.is_dir())

    lines = g5.status_report(plan, eps, obs_root, variant)
    by_course = {ln.split()[0]: [int(x) for x in ln.split()[1:]]
                 for ln in lines if ln.split() and ln.split()[0] in
                 ("wild", "vakthros", "TOTAL")}
    #                        plan disk rec obs emit todo
    assert by_course["wild"] == [4, 3, 2, 2, 1, 1]
    assert by_course["vakthros"] == [1, 1, 1, 0, 0, 1]
    assert by_course["TOTAL"] == [5, 4, 3, 2, 1, 2]

    text = "\n".join(lines)
    assert "in flight (no manifest.json yet" in text and "recording" in text


def test_status_names_what_needs_redoing(tmp_path):
    eps, obs_root = tmp_path / "eps", tmp_path / "obs"
    plan = g5.load_plan(make_plan(tmp_path / "p.json", [("c", "ep", "eval")]))
    ep = make_episode(eps, "ep", [1, 2, 3])
    make_observations(obs_root, "ep", ep, complete=False)
    text = "\n".join(g5.status_report(plan, eps, obs_root, tmp_path / "det"))
    assert "needs redo" in text and "ep" in text and "obs=partial" in text


def test_observe_status_runs_without_loading_any_model(tmp_path, capsys):
    """`--status` is the progress view the owner runs between flights; it must
    not touch the GPU, which is shared with the game."""
    import observe_gen5
    plan = make_plan(tmp_path / "p.json", [("wild", "ep", "eval")])
    make_episode(tmp_path / "eps", "ep", [1, 2, 3])
    rc = observe_gen5.main(["--status", "--plan", str(plan),
                            "--episodes-root", str(tmp_path / "eps"),
                            "--out-root", str(tmp_path / "obs"),
                            "--det-root", str(tmp_path / "det")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "wild" in out and "TOTAL" in out


def test_observe_skips_everything_already_done_without_loading_a_model(
        tmp_path, capsys, monkeypatch):
    """The skip decision happens BEFORE the detectors are built, so a no-op
    run costs nothing and can be looped from a watch script while recording."""
    import observe_gen5
    monkeypatch.setattr(observe_gen5, "build_observer", lambda *a, **k: (
        pytest.fail("models must not be loaded when there is nothing to do")))

    eps, obs_root = tmp_path / "eps", tmp_path / "obs"
    plan = make_plan(tmp_path / "p.json",
                     [("wild", "done", "eval"), ("wild", "live", "eval")])
    done = make_episode(eps, "done", [1, 2, 3])
    make_episode(eps, "live", [4, 5], manifest=False)
    make_observations(obs_root, "done", done)

    rc = observe_gen5.main(["--plan", str(plan), "--episodes-root", str(eps),
                            "--out-root", str(obs_root)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "1 already done, 1 still recording, 0 to do" in out
    assert "live: no manifest.json yet" in out


# --------------------------------------------------------------------------
# 7. one store, one detector generation
# --------------------------------------------------------------------------
def test_store_refuses_a_second_detector_generation(tmp_path):
    """All nine gen5 flights have to be comparable, which they are not if two
    detector generations land in one store."""
    import observe_gen5
    root = tmp_path / "obs"
    a = {"yolo": {"name": "y.pt", "md5": "aaa"}, "heads": {}, "config": {}}
    b = {"yolo": {"name": "y.pt", "md5": "bbb"}, "heads": {}, "config": {}}
    observe_gen5.check_store_identity(root, a, allow_mixed=False)
    observe_gen5.check_store_identity(root, a, allow_mixed=False)   # same: ok
    with pytest.raises(SystemExit, match="different weights"):
        observe_gen5.check_store_identity(root, b, allow_mixed=False)
    observe_gen5.check_store_identity(root, b, allow_mixed=True)    # explicit


def test_gen5_paths_are_aliased_and_keep_the_per_episode_layout():
    """Everything new for this generation is `*_gen5`, and the directory shape
    is unchanged so `perception_v2.record` reads these stores as-is."""
    assert g5.OBS_ROOT == Path("data/observations_gen5")
    assert g5.DET_ROOT == Path("data/detections_gen5")
    assert g5.PLAN_PATH == Path("data/course_plan_gen5.json")


# --- emit stamps game_time on every detection row (2026-09-10) --------------

def _dense_episode(d: Path, game_times):
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"n_frames": len(game_times)}))
    (d / "ticks.jsonl").write_text("\n".join(
        json.dumps({"seq": i, "telem": {"game_time": g}}) for i, g in enumerate(game_times)))


def test_emit_prefers_the_game_time_observe_recorded(tmp_path):
    import emit_gen5
    idx = {"frame_idx": [0, 1], "game_time": [5.0, 5.025]}
    assert emit_gen5.row_game_times(idx, None) == [5.0, 5.025]


def test_emit_derives_game_time_from_a_dense_episodes_ticks(tmp_path):
    # Stores written before observe recorded game_time: derived through
    # frame_idx, which in a dense episode IS the tick row.
    import emit_gen5
    ep = tmp_path / "ep"; _dense_episode(ep, [1.0, 1.022, 1.045])
    idx = {"frame_idx": [2, 0, 1]}                 # rows need not be in order
    assert emit_gen5.row_game_times(idx, ep) == [1.045, 1.0, 1.022]


def test_emit_refuses_to_guess_for_a_non_dense_episode(tmp_path):
    # Fewer ticks than frames: frame_idx no longer identifies a tick, and only
    # an explicit frames_index (RECORDER_FREEZE section 2) could bind them.
    import emit_gen5
    ep = tmp_path / "ep"; _dense_episode(ep, [1.0, 1.022])
    (ep / "manifest.json").write_text(json.dumps({"n_frames": 3}))
    with pytest.raises(ValueError, match="not a dense episode"):
        emit_gen5.row_game_times({"frame_idx": [0, 1, 2]}, ep)


def test_write_index_records_game_time(tmp_path):
    g5.write_index(tmp_path, [0, 1], [10, 11], [3.0, 3.02])
    idx = g5.read_index(tmp_path)
    assert idx["game_time"] == [3.0, 3.02] and idx["seq"] == [10, 11]
