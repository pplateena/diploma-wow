"""features_v2: the vector is a flat read of decided detections.

The governing rule is that this module does no perception. These tests are
mostly about what must NOT happen here — no fallback, no hold, no clipping —
and about the one property that makes the spec data rather than code: a
column is a path, so a vector change is a list of strings.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from mountnav.policy.features_v2 import (
    DERIVED, LIKE_V1, MINIMAL, FeatureBuilder, FeatureSpec, align_to_ticks,
    apply_normalization, build_matrix, make_derived, normalize_stats,
    read_detection_rows, read_path, stack_history,
)


class Telem:
    """Telemetry-like object — features_v2 must read a dataclass and a dict
    through the same accessor, so an episode and a JSON dump interchange."""
    def __init__(self, facing=0.0, glide_speed=40.0, is_gliding=True,
                 is_falling=False):
        self.facing, self.glide_speed = facing, glide_speed
        self.is_gliding, self.is_falling = is_gliding, is_falling


def det_row(seq=5000, cur=(0.25, -0.5), nxt=None, conf=0.8):
    def block(cls, uv):
        return {"cls": cls, "uv": list(uv) if uv else None,
                "extent": [0.1, 0.2] if uv else None,
                "confidence": conf if uv else 0.0, "present": uv is not None}
    return {"seq": seq, "t_capture": 0.0,
            "classes": [block("current", cur), block("next", nxt)]}


# ---------------------------------------------------------------------------
# paths
# ---------------------------------------------------------------------------
def test_a_column_is_a_path_so_a_new_field_needs_no_code():
    """The property the whole module exists for: any field present in the
    detection row is readable by naming it, with nothing registered."""
    row = det_row()
    row["classes"][0]["some_future_field"] = 0.7
    assert read_path(row, None, "cur.some_future_field") == 0.7
    assert read_path(row, None, "cur.uv.0") == 0.25
    assert read_path(row, None, "cur.uv.1") == -0.5
    assert read_path(row, None, "cur.present") == 1.0
    assert read_path(row, None, "cur.extent.1") == 0.2


def test_telemetry_reads_the_same_from_a_dict_and_an_object():
    obj = Telem(facing=12.0, glide_speed=42.0)
    dct = {"facing": 12.0, "glide_speed": 42.0, "is_gliding": True}
    for t in (obj, dct):
        assert read_path(None, t, "telem.glide_speed") == 42.0
        assert read_path(None, t, "telem.is_gliding") == 1.0


def test_a_missing_path_reads_zero_and_never_raises():
    """A row legitimately carries `uv: null`; every consumer has to survive
    it. Absence is carried by the presence flag, not by an exception."""
    row = det_row(cur=None, nxt=None)
    assert read_path(row, None, "cur.uv.0") == 0.0
    assert read_path(row, None, "cur.present") == 0.0
    assert read_path(None, None, "cur.uv.0") == 0.0
    assert read_path(row, None, "nope.at.all") == 0.0
    assert read_path(row, None, "telem.glide_speed") == 0.0


# ---------------------------------------------------------------------------
# the spec
# ---------------------------------------------------------------------------
def test_spec_round_trips_through_json_so_a_checkpoint_records_its_inputs():
    spec = FeatureSpec(columns=MINIMAL, history=2)
    assert FeatureSpec.from_dict(json.loads(json.dumps(spec.to_dict()))) == spec
    assert spec.base_dim == 11 and spec.dim == 22


def test_flags_are_not_z_scored():
    """Normalising a 0/1 column makes 'absent' a nonzero number that moves
    with the training mix — which is how a presence flag stops meaning
    presence."""
    mask = FeatureSpec(columns=MINIMAL).continuous_mask()
    named = dict(zip(MINIMAL, mask))
    assert named["cur.uv.0"] and named["telem.glide_speed"] and named["@facing_rate"]
    assert not named["cur.present"] and not named["nxt.present"]
    assert not named["telem.is_gliding"] and named["@facing_delta:0.50"]


def test_spec_rejects_an_unknown_derived_column_and_duplicates():
    with pytest.raises(ValueError, match="unknown derived"):
        FeatureSpec(columns=("cur.uv.0", "@not_a_thing"))
    with pytest.raises(ValueError, match="duplicate"):
        FeatureSpec(columns=("cur.uv.0", "cur.uv.0"))
    # a plain path is NEVER rejected — that is the point of paths
    FeatureSpec(columns=("cur.anything_at_all",))


def test_validate_catches_a_position_without_its_presence_flag():
    """uv (0,0) is dead screen centre, a perfectly ordinary place for a
    ring. Without the flag the policy cannot tell it from 'no ring'."""
    assert FeatureSpec(columns=MINIMAL).validate() == []
    bad = FeatureSpec(columns=("cur.uv.0", "cur.uv.1", "@facing_rate")).validate()
    assert len(bad) == 1 and "cur.present" in bad[0]


# ---------------------------------------------------------------------------
# building rows — and the things that must NOT happen
# ---------------------------------------------------------------------------
def test_a_missing_detection_is_zeros_and_a_clear_flag_not_a_hold():
    """v1 held the last-known position and aged it. v2 declines to answer
    far more often by design, so a hold would assert a ring is where it was
    seen many frames ago. The row goes to zero and the flag says so."""
    b = FeatureBuilder(FeatureSpec())
    seen = b.step(0.0, det_row(), Telem())
    assert (seen[0], seen[1], seen[2]) == (0.25, -0.5, 1.0)
    lost = b.step(0.1, det_row(cur=None), Telem())
    assert (lost[0], lost[1], lost[2]) == (0.0, 0.0, 0.0)


def test_no_column_is_clipped():
    """v1 clipped uv_rate and pinned 19-24% of frames at the clip during
    ring switches, turning nonsense into a confident maximal reading."""
    b = FeatureBuilder(FeatureSpec(columns=("@facing_rate",)))
    b.step(0.0, None, Telem(facing=0.0))
    huge = b.step(0.001, None, Telem(facing=90.0))[0]
    assert huge == pytest.approx(90000.0)      # absurd, and reported as-is


def test_facing_rate_takes_the_shortest_arc_across_the_wrap():
    b = FeatureBuilder(FeatureSpec(columns=("@facing_rate", "@facing_fresh")))
    assert list(b.step(0.0, None, Telem(facing=5.0))) == [0.0, 0.0]
    # 5 -> 355 is -10 degrees, not +350
    assert b.step(0.5, None, Telem(facing=355.0))[0] == pytest.approx(-20.0)


def test_facing_rate_survives_an_episode_clock_that_starts_at_zero():
    """Regression: `self._last_t or t` treated a legitimate 0.0 timestamp as
    'unset', collapsing dt to zero and reporting 'did not turn' for a whole
    episode. Replay and every test start their clock at 0."""
    b = FeatureBuilder(FeatureSpec(columns=("@facing_rate",)))
    b.step(0.0, None, Telem(facing=10.0))          # first reading lands at t=0
    assert b.step(0.5, None, Telem(facing=25.0))[0] == pytest.approx(30.0)


def test_facing_rate_holds_between_telemetry_updates_but_not_across_episodes():
    """Telemetry runs ~20Hz against 40-53Hz capture, so >54% of ticks repeat
    a value; differencing those would emit 0 and assert 'not turning'."""
    b = FeatureBuilder(FeatureSpec(columns=("@facing_rate",)))
    b.step(0.0, None, Telem(facing=0.0))
    assert b.step(0.5, None, Telem(facing=10.0))[0] == pytest.approx(20.0)
    assert b.step(0.6, None, Telem(facing=10.0))[0] == pytest.approx(20.0)  # held
    b.reset()
    assert b.step(0.7, None, Telem(facing=10.0))[0] == 0.0    # state does not cross


def test_facing_fresh_marks_the_tick_that_carried_a_new_reading():
    """It must VARY. Its predecessor meant 'telemetry has ever produced a
    facing' and measured constant 1.0 over a whole episode — a dead input of
    the same kind as v1's `is_flying` and `telem_ok`."""
    b = FeatureBuilder(FeatureSpec(columns=("@facing_fresh",)))
    assert b.step(0.0, None, Telem(facing=10.0))[0] == 0.0   # first: nothing to compare
    assert b.step(0.1, None, Telem(facing=10.0))[0] == 0.0   # repeated -> held
    assert b.step(0.2, None, Telem(facing=11.0))[0] == 1.0   # moved -> fresh
    assert b.step(0.3, None, Telem(facing=11.0))[0] == 0.0
    assert b.step(0.4, None, None)[0] == 0.0                 # no telemetry is not fresh


def test_passage_block_separates_flew_through_from_lost_track():
    """`@cur.age` + `@cur.last_size` is the ring-transition signal: a ring
    that was large and vanished a moment ago was flown THROUGH; one that was
    small and vanished was lost. Age alone says neither."""
    spec = FeatureSpec(columns=("@cur.age", "@cur.last_size", "@cur.seen"))
    b = FeatureBuilder(spec)
    big = det_row(cur=(0.0, 0.0))
    big["classes"][0]["extent"] = [0.8, 0.8]

    age, size, seen = b.step(0.0, big, None)
    assert (age, size, seen) == (0.0, pytest.approx(0.8), 1.0)   # present: age 0
    age, size, seen = b.step(0.1, det_row(cur=None), None)
    assert age == pytest.approx(0.1)          # 100ms since it vanished
    assert size == pytest.approx(0.8)         # ...and it was huge -> passed through
    assert seen == 1.0
    age, _, _ = b.step(2.6, det_row(cur=None), None)
    assert age == pytest.approx(2.6)          # UNCAPPED — v1 clamped this at 2.0


def test_age_zero_before_the_first_detection_is_disambiguated_by_seen():
    """`@cur.age` is 0.0 both when the ring is present and before it has ever
    been seen. Without `@cur.seen` the start of a race is indistinguishable
    from perfect tracking."""
    b = FeatureBuilder(FeatureSpec(columns=("@cur.age", "@cur.seen")))
    assert list(b.step(0.0, det_row(cur=None), None)) == [0.0, 0.0]   # never seen
    assert list(b.step(0.1, det_row(), None)) == [0.0, 1.0]           # present now


def test_passage_columns_exist_for_every_class_without_new_code():
    for alias in ("cur", "nxt"):
        for suffix in ("age", "last_size", "seen"):
            assert f"@{alias}.{suffix}" in DERIVED
    spec = FeatureSpec(columns=("@nxt.age", "@nxt.last_size", "@nxt.seen"))
    mask = spec.continuous_mask()
    assert list(mask) == [True, True, False]      # seen is a flag, the rest are not


def test_derived_columns_do_not_share_state():
    """v1's single `_StreamState` per stream let a `next` sighting reset the
    `current` ring's age. Each derived column owns its memory here."""
    spec = FeatureSpec(columns=("@facing_rate", "@facing_fresh"))
    b = FeatureBuilder(spec)
    assert len({id(v) for v in b._derived.values()}) == len(spec.columns)
    for name, factory in DERIVED.items():
        assert factory() is not factory()


# ---------------------------------------------------------------------------
# episode assembly
# ---------------------------------------------------------------------------
def test_build_matrix_shape_and_length_check():
    spec = FeatureSpec()
    ts = [0.0, 0.1, 0.2]
    dets = [det_row(), det_row(cur=None), det_row(nxt=(0.4, 0.4))]
    mat = build_matrix(ts, dets, [Telem()] * 3, spec)
    assert mat.shape == (3, spec.base_dim) and mat.dtype == np.float32
    assert build_matrix([], [], [], spec).shape == (0, spec.base_dim)
    with pytest.raises(ValueError):
        build_matrix(ts, dets[:2], [Telem()] * 3, spec)


def test_detections_join_on_seq_not_position(tmp_path):
    """`seq` is the capture counter and does not start at 0 — the same trap
    that was in scripts/perception/score.py."""
    p = tmp_path / "detections.jsonl"
    p.write_text("\n".join(json.dumps(det_row(seq=s, cur=(s / 10000.0, 0.0)))
                           for s in (5001, 5003)) + "\n")
    rows = read_detection_rows(p)
    assert sorted(rows) == [5001, 5003]

    class Tick:
        def __init__(self, seq): self.seq = seq
    aligned = align_to_ticks([Tick(5000), Tick(5001), Tick(5003)], rows)
    assert aligned[0] is None                       # no perception for that tick
    assert aligned[1]["seq"] == 5001 and aligned[2]["seq"] == 5003


def test_normalization_leaves_flags_alone_and_history_clamps_at_the_start():
    spec = FeatureSpec(columns=MINIMAL, history=3)
    mat = build_matrix([0.0, 0.1, 0.2], [det_row()] * 3, [Telem()] * 3, spec)
    mask = spec.continuous_mask()
    mean, std = normalize_stats([mat], mask)
    assert np.all(mean[~mask] == 0.0) and np.all(std[~mask] == 1.0)
    norm = apply_normalization(mat, mean, std)
    np.testing.assert_array_equal(norm[:, ~mask], mat[:, ~mask])

    row = stack_history(mat, 0, 3)                  # clamps to row 0 three times
    assert row.shape == (spec.dim,)
    np.testing.assert_array_equal(row[:spec.base_dim], mat[0])


def test_like_v1_spec_is_a_shape_not_a_claim_of_equivalence():
    """Kept as a control for the new baseline. `confidence` is the decision's
    own margin under v2, not YOLO's confidence, so this is the same width as
    v1's vector and not the same numbers."""
    spec = FeatureSpec(columns=LIKE_V1)
    assert spec.validate() == []
    assert spec.base_dim == 15
    assert "cur.confidence" in spec.columns


def test_facing_delta_is_a_signed_sum_so_a_correction_cancels():
    """The user's objection, 2026-08-26: turning right 70 then left 80 is a
    net 10 left, not a 150-degree event. Summing magnitudes would report
    violent movement for a correction that ended where it started — which is
    what the recovery frames this policy fails on look like."""
    b = FeatureBuilder(FeatureSpec(columns=("@facing_delta:1.00",)))
    b.step(0.0, None, Telem(facing=0.0))
    assert b.step(0.1, None, Telem(facing=70.0))[0] == pytest.approx(70.0)
    assert b.step(0.2, None, Telem(facing=-10.0 % 360))[0] == pytest.approx(-10.0)


def test_facing_delta_sums_the_path_not_the_endpoints():
    """A 370-degree spin has an endpoint difference of +10 and a path sum of
    +370. Skyriding produces real spins; the path sum is the truthful one."""
    b = FeatureBuilder(FeatureSpec(columns=("@facing_delta:10.0",)))
    b.step(0.0, None, Telem(facing=0.0))
    for i, deg in enumerate([90.0, 180.0, 270.0, 0.0, 10.0], start=1):
        out = b.step(i * 0.1, None, Telem(facing=deg))[0]
    assert out == pytest.approx(370.0)


def test_facing_delta_forgets_outside_its_window():
    b = FeatureBuilder(FeatureSpec(columns=("@facing_delta:0.50",)))
    b.step(0.0, None, Telem(facing=0.0))
    assert b.step(0.1, None, Telem(facing=30.0))[0] == pytest.approx(30.0)
    assert b.step(0.4, None, Telem(facing=30.0))[0] == pytest.approx(30.0)  # still in
    assert b.step(0.7, None, Telem(facing=30.0))[0] == pytest.approx(0.0)   # aged out


def test_the_window_lives_in_the_column_name_not_in_the_module():
    """A duration hardcoded here would be an unmeasured constant; in the name
    it is swept by editing a spec."""
    from mountnav.policy.features_v2 import make_derived
    assert make_derived("@facing_delta:0.35").window_s == pytest.approx(0.35)
    assert make_derived("@facing_delta:2").window_s == pytest.approx(2.0)
    with pytest.raises(ValueError, match="numeric argument"):
        make_derived("@facing_delta:wide")
    with pytest.raises(ValueError, match="unknown derived"):
        make_derived("@facing_delta")
    # an exact name must never be misread as a parametrised one
    assert make_derived("@cur.age").cls == "current"


def test_log_age_compresses_the_tail_without_a_chosen_constant():
    """Raw age has a heavy tail (p50 0.00s, p99 5-10s, max 13.7s measured),
    which hands the column's z-scored scale to rare long absences and
    crushes the near-zero range the passage block reads. log1p fixes it with
    no parameter — unlike v1's 2.0s clamp, which also makes every absence
    past the cap identical."""
    raw = FeatureBuilder(FeatureSpec(columns=("@cur.age",)))
    log = FeatureBuilder(FeatureSpec(columns=("@cur.log_age",)))
    for b in (raw, log):
        b.step(0.0, det_row(), None)                      # seen at t=0

    seen_at = [0.05, 0.1, 2.0, 13.7]
    r = [raw.step(t, det_row(cur=None), None)[0] for t in seen_at]
    lg = [log.step(t, det_row(cur=None), None)[0] for t in seen_at]

    assert r == pytest.approx(seen_at)                    # raw is seconds
    assert lg == pytest.approx([np.log1p(x) for x in seen_at])
    assert lg[0] == pytest.approx(0.05, abs=0.002)        # near-linear where it matters
    assert lg[-1] < 2.7                                   # 13.7s squashed
    assert lg == sorted(lg)                               # monotone: never reorders
    assert log.step(20.0, det_row(), None)[0] == 0.0      # present -> exactly 0


def test_recency_is_the_sliding_gate_and_needs_no_model_change():
    """`HybridPolicy.forward` computes `img * (1 - (1-alpha)*present)` where
    `present` is max() over `gate_cols`. Nothing there requires 0 or 1, so
    pointing gate_cols at a decaying column turns the hard switch into a
    ramp — no model code involved."""
    b = FeatureBuilder(FeatureSpec(columns=("@cur.recency:0.30",)))
    assert b.step(0.0, det_row(), None)[0] == 1.0            # present -> fully gated
    seen = {t: b.step(t, det_row(cur=None), None)[0] for t in (0.1, 0.3, 0.6, 1.0)}
    assert seen[0.3] == pytest.approx(np.exp(-1.0), abs=1e-4)
    assert list(seen.values()) == sorted(seen.values(), reverse=True)   # monotone decay

    alpha = 0.10
    mult = {t: 1 - (1 - alpha) * r for t, r in seen.items()}
    assert mult[0.1] < 0.4 and mult[1.0] > 0.9    # flicker barely opens, blackout frees


def test_recency_is_never_z_scored():
    """The gate reads this column straight out of the feature tensor and
    multiplies by it, so it must arrive in [0,1]. Z-scoring would recentre it
    on the training mix — the same reason `fresh` carries norm (0,1)."""
    spec = FeatureSpec(columns=("cur.uv.0", "cur.present", "@cur.recency:0.30"))
    assert list(spec.continuous_mask()) == [True, False, False]
    assert not make_derived("@cur.recency:0.30").continuous


def test_recency_before_any_detection_leaves_the_image_free():
    """Never-seen must read 0.0, not 1.0: at the start of a race there is no
    detection to gate on and the pixel branch is all the policy has."""
    b = FeatureBuilder(FeatureSpec(columns=("@cur.recency:0.30",)))
    assert b.step(0.0, det_row(cur=None), None)[0] == 0.0


def test_parametrised_names_use_a_colon_because_prefixes_contain_dots():
    """`@cur.recency:0.30` cannot be split on a dot — both the prefix and the
    value contain them."""
    assert make_derived("@cur.recency:0.30").cls == "current"
    assert make_derived("@nxt.recency:1.5").tau_s == pytest.approx(1.5)
    assert make_derived("@facing_delta:0.50").window_s == pytest.approx(0.50)
    with pytest.raises(ValueError):
        make_derived("@cur.recency:0")           # tau must be > 0
    with pytest.raises(ValueError, match="unknown derived"):
        make_derived("@cur.recency.0.30")        # dot form is not a name


def test_glide_rate_is_compressed_because_the_raw_rate_is_unusable():
    """Fitted on the real training set the RAW rate gives mean -73.9 / std
    470.8 — the booster tail (+1411/s) drags both outside the bulk, and
    everything the column exists for then lands within 0.06 of a standard
    deviation: an impact, ordinary decay and steady speed become
    indistinguishable, with 'steady' reading MORE positive than a wall
    strike. `signed log1p` restores the ordering without a chosen constant.
    """
    b = FeatureBuilder(FeatureSpec(columns=("@glide_rate",)))

    class Sp:
        def __init__(self, v): self.glide_speed = v

    b.step(0.0, None, Sp(60.0))
    # -5.6/s over 0.1s = a 0.56 drop: ordinary glide decay
    decay = b.step(0.1, None, Sp(60.0 - 0.56))[0]
    assert decay == pytest.approx(-np.log1p(5.6), abs=1e-3)

    b.reset(); b.step(0.0, None, Sp(60.0))
    impact = b.step(0.1, None, Sp(60.0 - 8.68))[0]          # -86.8/s: a wall
    assert impact == pytest.approx(-np.log1p(86.8), abs=1e-3)

    b.reset(); b.step(0.0, None, Sp(10.0))
    boost = b.step(0.1, None, Sp(10.0 + 141.16))[0]         # +1411/s: booster
    assert boost == pytest.approx(np.log1p(1411.6), abs=1e-2)

    # sign preserved, ordering preserved, and the useful range is now spread
    # over units rather than hundredths
    assert impact < decay < 0 < boost
    assert abs(impact - decay) > 2.0
    # and the tail is compressed, not truncated — a booster is still the
    # largest thing the column can say
    assert boost > abs(impact)


def test_glide_rate_holds_between_telemetry_updates():
    """Telemetry ~20Hz against 40-53Hz capture: differencing every tick would
    report 0 on the majority and assert 'speed is steady'."""
    b = FeatureBuilder(FeatureSpec(columns=("@glide_rate",)))

    class Sp:
        def __init__(self, v): self.glide_speed = v

    b.step(0.0, None, Sp(60.0))
    moved = b.step(0.1, None, Sp(59.0))[0]
    assert moved < 0
    assert b.step(0.12, None, Sp(59.0))[0] == pytest.approx(moved)   # held
    assert b.step(0.14, None, None)[0] == pytest.approx(moved)       # no telem
    b.reset()
    assert b.step(0.16, None, Sp(59.0))[0] == 0.0        # state does not cross


class _Sp:
    def __init__(self, v, gliding=True):
        self.glide_speed, self.is_gliding = v, gliding


def test_glide_decel_is_positive_and_only_sees_deceleration():
    """Deceleration only: the acceleration half is a discrete event and a
    signed rate put it at +4.34 sigma, which propagated to the output —
    commanded |yaw| after a speed spike measured 3.09x and 4.09x baseline
    for signed-rate models against 0.51x/0.66x without the column."""
    b = FeatureBuilder(FeatureSpec(columns=("@glide_decel",)))
    b.step(0.0, None, _Sp(60.0))
    assert b.step(0.1, None, _Sp(60.0 - 0.56))[0] == pytest.approx(np.log1p(5.6), abs=1e-3)
    b.reset(); b.step(0.0, None, _Sp(60.0))
    assert b.step(0.1, None, _Sp(60.0 - 8.68))[0] == pytest.approx(np.log1p(86.8), abs=1e-3)
    b.reset(); b.step(0.0, None, _Sp(10.0))
    assert b.step(0.1, None, _Sp(10.0 + 5.0))[0] == 0.0        # accelerating -> 0


def test_boost_is_a_flag_at_the_measured_p99_not_a_magnitude():
    b = FeatureBuilder(FeatureSpec(columns=("@boost",)))
    b.step(0.0, None, _Sp(10.0))
    assert b.step(0.1, None, _Sp(10.0 + 0.5))[0] == 0.0        # +5/s, below p99
    b.reset(); b.step(0.0, None, _Sp(10.0))
    assert b.step(0.1, None, _Sp(10.0 + 5.0))[0] == 1.0        # +50/s
    b.reset(); b.step(0.0, None, _Sp(10.0))
    assert b.step(0.1, None, _Sp(10.0 + 141.0))[0] == 1.0      # a booster: still 1.0
    assert FeatureSpec(columns=("@boost",)).continuous_mask()[0] == False


def test_a_glide_state_transition_is_masked_not_measured():
    """glide_speed jumps between 0 and its real value when glide state
    changes — the field becoming meaningful, not the character accelerating.
    Measured: 65 such ticks, median |rate| 754.7 against 5.8 for steady
    glide, holding 10 of the 20 largest spikes in the dataset."""
    for col in ("@glide_decel", "@boost"):
        b = FeatureBuilder(FeatureSpec(columns=(col,)))
        b.step(0.0, None, _Sp(0.0, gliding=False))
        # takeoff: speed 0 -> 80 in one tick, purely a state change
        assert b.step(0.02, None, _Sp(80.0, gliding=True))[0] == 0.0, col
        # and the tick AFTER re-seeds cleanly rather than inheriting it
        assert b.step(0.04, None, _Sp(80.0, gliding=True))[0] == 0.0, col
    # landing, the other direction
    b = FeatureBuilder(FeatureSpec(columns=("@glide_decel",)))
    b.step(0.0, None, _Sp(80.0, gliding=True))
    assert b.step(0.02, None, _Sp(0.0, gliding=False))[0] == 0.0


# --- the viewer's reader, hardened to match the trainer's (2026-09-10) -------

def test_read_detection_rows_drops_sentinel_rows(tmp_path):
    from mountnav.policy.features_v2 import read_detection_rows
    p = tmp_path / "detections.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in [
        {"seq": 5, "tag": "five"}, {"seq": -1, "tag": "junk_a"},
        {"seq": -1, "tag": "junk_b"}]))
    rows = read_detection_rows(p)
    assert set(rows) == {5}
    # a sentinel tick must read nothing, not the last junk row
    from types import SimpleNamespace
    assert align_to_ticks([SimpleNamespace(seq=-1)], rows) == [None]


def test_read_detection_rows_refuses_a_repeated_seq(tmp_path):
    from mountnav.policy.features_v2 import read_detection_rows
    p = tmp_path / "detections.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in [
        {"seq": 7, "tag": "first"}, {"seq": 7, "tag": "after a wrap"}]))
    with pytest.raises(ValueError, match="repeats"):
        read_detection_rows(p)
