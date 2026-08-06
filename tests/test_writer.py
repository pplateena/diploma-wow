"""Episode writer round-trip test (PROJECT.md §6 Phase 1 exit criteria:
'loadable back into memory with identical values'). No game, no capture
backend, no evdev device required.
"""
from __future__ import annotations

import numpy as np

from mountnav.recorder.writer import EpisodeWriter, read_episode
from mountnav.schemas import Action, Telemetry, Tick

SHAPE = (12, 16, 3)


def make_tick(seq: int, decode_ok: bool = True) -> Tick:
    telem = Telemetry(
        x=100.0 + seq, y=-50.0, facing=90.0, glide_speed=12.5, ground_speed=0.0,
        charges=5.5, is_gliding=True, can_glide=True, is_flying=True,
        is_falling=False, in_race=True, race_starting=False, race_time=1.23, ring_index=2,
        game_time=1000.0 + seq * 0.02,
    ) if decode_ok else None
    action = Action(dyaw=1.5, dpitch=-0.5, ability="surge", source="human", state="VISIBLE",
                     mouse_left=False, mouse_right=True, keys_held=("KEY_W", "KEY_LEFTSHIFT"))
    return Tick(
        seq=seq if decode_ok else -1, t_tick=seq * 0.02, telem=telem,
        perception=None, target=None, action=action, stage_latency_ms={"decode": 0.2},
    )


def test_round_trip_identical_values(tmp_path):
    rng = np.random.default_rng(0)
    frames = [rng.integers(0, 255, SHAPE, dtype=np.uint8) for _ in range(5)]
    ticks = [make_tick(seq) for seq in range(5)]

    w = EpisodeWriter(tmp_path / "ep1", SHAPE, manifest={"course": "test"})
    for frame, tick in zip(frames, ticks):
        w.write(frame, tick)
    w.close()

    manifest, loaded_frames, loaded_ticks = read_episode(tmp_path / "ep1")

    assert manifest["course"] == "test"
    assert manifest["n_frames"] == 5
    assert manifest["decode_failures"] == 0
    assert manifest["addon_seq_gaps"] == []
    assert loaded_frames.shape == (5, *SHAPE)
    for i in range(5):
        assert np.array_equal(loaded_frames[i], frames[i])
        assert loaded_ticks[i] == ticks[i]


def test_decode_failure_marked_not_interpolated(tmp_path):
    rng = np.random.default_rng(1)
    frame = rng.integers(0, 255, SHAPE, dtype=np.uint8)

    w = EpisodeWriter(tmp_path / "ep2", SHAPE, manifest={})
    w.write(frame, make_tick(0))
    w.write(frame, make_tick(1, decode_ok=False))
    w.write(frame, make_tick(2))
    manifest = w.close()

    assert manifest["decode_failures"] == 1
    assert manifest["dropped_tick_fraction"] == 1 / 3
    _, _, ticks = read_episode(tmp_path / "ep2")
    assert ticks[1].seq == -1
    assert ticks[1].telem is None


def test_addon_seq_gap_recorded_but_not_a_drop(tmp_path):
    """Gaps in the addon's own render-frame counter (PROJECT.md D2: the
    game renders faster than we sample) are provenance, not data loss —
    dropped_tick_fraction must not count them."""
    rng = np.random.default_rng(2)
    frame = rng.integers(0, 255, SHAPE, dtype=np.uint8)

    w = EpisodeWriter(tmp_path / "ep3", SHAPE, manifest={})
    w.write(frame, make_tick(10))
    w.write(frame, make_tick(14))  # addon rendered 3 frames we didn't sample
    manifest = w.close()

    assert manifest["addon_seq_gaps"] == [(10, 14, 3)]
    assert manifest["addon_seq_gaps_missed_total"] == 3
    assert manifest["decode_failures"] == 0
    assert manifest["dropped_tick_fraction"] == 0.0
