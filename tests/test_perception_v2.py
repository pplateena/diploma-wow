"""perception_v2 stage-type and record round-trip tests.

The governing rule (docs/PERCEPTION_V2.md) is no data loss and no assumptions
before the decision, so these tests are mostly about what must SURVIVE:
grids stored whole, boxes stored raw, and every constant carrying provenance.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from mountnav.perception_v2 import (
    Box, Candidate, ClassDecision, ClassDetection, Decision, Detection,
    Observation, PatchGrid, PerceptionConfig, Preprocess,
)
from mountnav.perception_v2.config import missing_provenance
from mountnav.perception_v2.record import (
    ObservationWriter, read_decisions, read_detections, read_observations,
    write_decisions, write_detections,
)


def test_every_config_constant_has_provenance():
    """A constant may exist only if a recorded measurement set it. This test
    is the enforcement: adding a field without a PROVENANCE entry fails."""
    assert missing_provenance() == []
    text = PerceptionConfig().describe()
    for key in ("measured:", "on:", "if wrong:"):
        assert key in text


def test_nms_is_disabled_and_the_conf_floor_is_a_recording_floor():
    """NMS is the one v1 loss worth removing: it suppresses by IoU, which
    merges a near ring seen THROUGH a far one — the exact pair the two-class
    split exists to provide. The conf floor stays at v1's value, which was
    adequate for the detections the solution needs."""
    c = PerceptionConfig()
    assert c.yolo_iou == 1.0, "NMS must be off; anything below 1.0 suppresses"
    assert c.yolo_conf == 0.10
    assert c.yolo_max_det >= 1000


def _grid(cls: str, gh: int = 3, gw: int = 4, seed: int = 0) -> PatchGrid:
    rng = np.random.default_rng(seed)
    return PatchGrid(cls=cls, detector="dino", gh=gh, gw=gw,
                     scores=rng.random(gh * gw).astype(np.float32))


def test_patch_grid_geometry_and_thresholding_is_a_read_not_a_write():
    g = _grid("current", gh=2, gw=4)
    assert g.cell_extent() == pytest.approx((0.5, 1.0))
    # cell 0 is the top-left cell's centre, cell 7 the bottom-right
    assert g.cell_uv(0) == pytest.approx((-0.75, -0.5))
    assert g.cell_uv(7) == pytest.approx((0.75, 0.5))
    # thresholding happens on read, so any threshold stays reachable later
    assert set(g.above(0.0)) == set(range(8))
    assert len(g.above(1.01)) == 0


def test_observation_round_trips_with_grids_stored_whole(tmp_path):
    obs = [
        Observation(
            seq=s, t_capture=s * 0.021, frame_hw=(1072, 1920),
            boxes=(Box(0.1, -0.2, 0.05, 0.06, 0.9, "ring_current", "yolo"),
                   Box(0.4, 0.3, 0.02, 0.02, 0.004, "ring_next", "yolo")),
            grids=(_grid("current", seed=s), _grid("next", seed=s + 100)),
            preprocess=(Preprocess("yolo", (640, 640), (1072, 1920)),),
            latency_ms=(("yolo", 6.3), ("dino", 5.8)),
            losses=("ultralytics NMS at iou=0.99 is not fully disabled",))
        for s in range(3)
    ]
    w = ObservationWriter(tmp_path, gh=3, gw=4)
    for o in obs:
        w.write(o)
    meta = w.close()
    assert meta["n_rows"] == 6          # two grids per frame

    back = read_observations(tmp_path)
    assert len(back) == 3
    for a, b in zip(obs, back):
        assert (a.seq, a.frame_hw, a.losses) == (b.seq, b.frame_hw, b.losses)
        assert a.boxes == b.boxes                    # raw boxes survive exactly
        assert a.preprocess == b.preprocess
        for ga, gb in zip(a.grids, b.grids):
            assert (ga.cls, ga.gh, ga.gw) == (gb.cls, gb.gh, gb.gw)
            np.testing.assert_array_equal(ga.scores, gb.scores)   # WHOLE grid

    # a low-confidence box must not be silently dropped anywhere
    assert any(b.conf < 0.01 for b in back[0].boxes)
    assert back[0].boxes_of("current")[0].detector == "yolo"
    assert back[0].grid("next") is not None


def test_observation_writer_rejects_a_grid_of_the_wrong_shape(tmp_path):
    w = ObservationWriter(tmp_path, gh=3, gw=4)
    bad = Observation(seq=0, t_capture=0.0, frame_hw=(10, 10), boxes=(),
                      grids=(_grid("current", gh=2, gw=2),))
    with pytest.raises(ValueError):
        w.write(bad)


def test_decision_and_detection_round_trip_keeps_the_rejected_candidates(tmp_path):
    """The reason a candidate won has to survive into the record, or 'why did
    it steer there' becomes inference again — which is the v1 failure."""
    win = Candidate(cls="current", uv=(0.1, 0.2), extent=(0.05, 0.05),
                    evidence=("yolo", "dino"), scores=(("yolo", 0.9), ("dino", 0.98)),
                    score=1.88, rule="both-detectors")
    lost = Candidate(cls="current", uv=(-0.5, 0.4), extent=None,
                     evidence=("dino",), scores=(("dino", 0.71),),
                     score=0.71, rule="patch-only")
    dec = [Decision(seq=0, classes=(
        ClassDecision(cls="current", chosen=win, considered=(win, lost),
                      rule="highest score"),
        ClassDecision(cls="next", chosen=None, considered=(),
                      rule="no evidence")))]
    write_decisions(tmp_path, dec)
    back = read_decisions(tmp_path)[0]
    assert back.of("current").chosen == win
    assert back.of("current").considered == (win, lost)      # loser kept
    assert back.of("next").chosen is None and back.of("next").rule == "no evidence"

    det = [Detection(seq=0, t_capture=1.5, classes=(
        ClassDetection("current", (0.1, 0.2), (0.05, 0.05), 0.94, True),
        ClassDetection("next", None, None, 0.0, False)))]
    write_detections(tmp_path, det)
    d = read_detections(tmp_path)[0]
    assert d.of("current").present and d.of("current").uv == (0.1, 0.2)
    assert not d.of("next").present and d.of("next").uv is None


def test_labelled_frames_join_on_seq_not_on_position(tmp_path):
    """Labels are keyed by `frame_idx`; observations by `Observation.seq`,
    the capture counter. They are NOT the same number — run21's frame 25 is
    seq 33103 — so the join has to translate through the episode's ticks.

    The bug this pins: zipping the sorted `frame_idx` list against the
    observations in file order is correct only while the cache holds exactly
    the labelled frames. Once whole episodes are cached, position 0 is frame
    0 rather than the first labelled frame, and every label in the set scores
    against the wrong observation while the totals still look healthy.
    """
    import json
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "perception"))
    from score import load_labelled, seq_by_frame_idx

    eps, obs_root = tmp_path / "episodes" / "ep", tmp_path / "obs" / "ep"
    eps.mkdir(parents=True)
    # seq starts at an arbitrary offset, exactly as a real recording does
    (eps / "ticks.jsonl").write_text(
        "".join(json.dumps({"seq": 5000 + i}) + "\n" for i in range(10)))
    assert seq_by_frame_idx(eps) == {i: 5000 + i for i in range(10)}

    # a FULL-episode cache: all ten frames, only two of them labelled
    w = ObservationWriter(obs_root, gh=3, gw=4)
    for i in range(10):
        w.write(Observation(seq=5000 + i, t_capture=0.0, frame_hw=(10, 10),
                            boxes=(), grids=(_grid("current", seed=i),)))
    w.close()

    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps([
        {"episode": "ep", "frame_idx": 7,
         "boxes": [{"cls": "current", "bbox": [0.0, 0.0, 0.1, 0.1]}]},
        {"episode": "ep", "frame_idx": 3,
         "boxes": [{"cls": "next", "bbox": [0.2, 0.2, 0.3, 0.3]}]},
    ]))

    got = load_labelled(obs_root.parent, labels,
                        episodes_root=tmp_path / "episodes")
    assert [f.obs.seq for f in got] == [5003, 5007], "joined by position, not seq"
    assert list(got[0].boxes) == ["next"] and list(got[1].boxes) == ["current"]


def test_labelled_frames_skip_a_frame_the_cache_does_not_hold(tmp_path):
    """A partial cache must drop the labels it cannot serve rather than
    misalign them onto whatever row happens to sit at that index."""
    import json
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "perception"))
    from score import load_labelled

    eps, obs_root = tmp_path / "episodes" / "ep", tmp_path / "obs" / "ep"
    eps.mkdir(parents=True)
    (eps / "ticks.jsonl").write_text(
        "".join(json.dumps({"seq": 900 + i}) + "\n" for i in range(5)))

    w = ObservationWriter(obs_root, gh=3, gw=4)          # only frame 4 cached
    w.write(Observation(seq=904, t_capture=0.0, frame_hw=(10, 10), boxes=(),
                        grids=(_grid("current"),)))
    w.close()

    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps([
        {"episode": "ep", "frame_idx": 1, "boxes": []},
        {"episode": "ep", "frame_idx": 4,
         "boxes": [{"cls": "current", "bbox": [0.0, 0.0, 0.1, 0.1]}]},
    ]))

    got = load_labelled(obs_root.parent, labels,
                        episodes_root=tmp_path / "episodes")
    assert [f.obs.seq for f in got] == [904]


def test_variant_name_is_derived_from_the_parameters_not_chosen():
    """"Which detections was this policy trained on" has to be answerable
    from the path. Same params -> same directory; any param that changes the
    output -> a different one."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "perception"))
    from emit import variant_name

    from mountnav.perception_v2.select import SelectParams

    base = SelectParams(mass="density", label_bonus=0.05, patch_min_score=0.98,
                        min_mass=(("current", 0.20), ("next", 0.40)))
    assert variant_name(base) == variant_name(base)          # deterministic
    assert variant_name(base) == "density_lb050_p098_pk050_cur020_nex040"

    from dataclasses import replace
    seen = {variant_name(base)}
    for changed in (replace(base, mass="share"),
                    replace(base, label_bonus=0.0),
                    replace(base, patch_min_score=0.90),
                    replace(base, peak_frac=0.7),
                    replace(base, yolo_min_conf=0.25),
                    replace(base, min_mass=(("current", 0.20), ("next", 0.10)))):
        n = variant_name(changed)
        assert n not in seen, f"{n} collides with another parameter set"
        seen.add(n)
