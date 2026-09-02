"""`scripts/score_eval.py` must not silently lose a compaction-distorted column.

`race_s` was distorted by compaction from the day compaction existed and the
warning never named it: `g3_pass_split_wild` prints 34.6 s against a true
87.0 s, because `ticks.jsonl` keeps 589 of 3,705 ticks and `race_time`
last-minus-first over the survivors is the span of the kept slice. It was
quoted in analysis twice before anyone read the footnote closely enough to
notice the omission.

So the list of affected columns is not trusted to a comment. The first test
here builds the same episode twice - once whole, once compacted the way the
real compactor does it (`ticks.jsonl` subsampled, `policy_full.jsonl` intact)
- and asserts that the set of result keys that actually MOVE is exactly
`TELEMETRY_KEYS`. A new telemetry-derived column added without registering it
fails here, and so does a registered key that stops being telemetry-derived.
The remaining tests pin that every registered column reaches the human: named
in the footnote, and marked in the row itself.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "scripts" / "score_eval.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("score_eval_under_test", _SRC)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


se = _load_module()


# ---------------------------------------------------------------- fixtures

#: Keep every KEEP_EVERY-th tick, like the real compactor. Coprime with the
#: pattern periods below so the survivors are not a tidy subsample.
KEEP_EVERY = 7
N = 210


def _tick(i: int) -> dict:
    """One tick. Speed and gliding both vary on periods KEEP_EVERY misses."""
    # A slow patch living entirely between kept ticks, plus a speed ramp on a
    # period coprime with KEEP_EVERY, so slow_glide_pct AND median_speed both
    # move when the subsample lands on different frames.
    slow = 31 <= i <= 34          # no multiple of KEEP_EVERY in 31..34
    speed = 12.0 if slow else 40.0 + i * 0.5   # monotone: the median moves too
    # Three glide losses. Two of them (i=65 and i=101) sit entirely between
    # kept ticks and vanish from the compacted view; the third (i=139) is only
    # half-visible. They are placed so that BOTH loss_policy and loss_human
    # move - the attribution window is 1 s back, and takeover is periodic.
    gliding = not (65 <= i <= 68 or 101 <= i <= 104 or 139 <= i <= 142)
    return {
        "seq": i,
        "t_tick": 1000.0 + i * 0.025,
        "telem": {
            "in_race": True,
            "is_gliding": gliding,
            "glide_speed": speed,
            # race_time spans the whole race in the WHOLE episode; the
            # compacted one keeps ticks 0..203 only, so its span is shorter.
            "race_time": i * 0.025,
        },
        "action": {"dyaw": 0.0, "dpitch": 0.0},
    }


def _cmd(i: int) -> dict:
    """One command-stream row. Identical in both episodes - that is the point."""
    tko = i % 20 == 0
    return {
        "seq": i,
        "t_capture": 1000.0 + i * 0.025,
        "armed": True,
        "commanded_deg_s": [0.0, 0.0] if tko else [20.0 if (i // 5) % 2 else -20.0, 3.0],
        # The takeover contract: injection is suspended, prediction continues.
        "predicted_deg_s": [20.0 if (i // 5) % 2 else -20.0, 3.0],
        "human_counts": [i % 7 - 3, i % 5 - 2],
        "takeover": tko,
        "ability_presses": {},
    }


def _write_episode(root: Path, name: str, *, compacted: bool) -> Path:
    ep = root / name
    ep.mkdir(parents=True)
    ticks = [_tick(i) for i in range(N)]
    if compacted:
        ticks = ticks[::KEEP_EVERY]
    ep.joinpath("ticks.jsonl").write_text(
        "".join(json.dumps(d) + "\n" for d in ticks))
    # policy_full.jsonl is intact in both: compaction drops frames and ticks,
    # never the command stream. That is what makes the command columns stable.
    ep.joinpath("policy_full.jsonl").write_text(
        "".join(json.dumps(_cmd(i)) + "\n" for i in range(N)))
    manifest = {"policy_weights": "some/where/pol.pt"}
    if compacted:
        manifest["compacted_from"] = name
    ep.joinpath("manifest.json").write_text(json.dumps(manifest))
    return ep


@pytest.fixture
def scored(tmp_path: Path) -> tuple[dict, dict]:
    whole = se.score(_write_episode(tmp_path, "whole", compacted=False))
    part = se.score(_write_episode(tmp_path, "part", compacted=True))
    assert "error" not in whole and "error" not in part
    return whole, part


# ------------------------------------------------------------------- tests

def test_compaction_moves_exactly_the_registered_columns(scored):
    """The guard: no unregistered column may be distorted by compaction."""
    whole, part = scored
    ignore = {"episode", "compacted", "src"}
    moved = {k for k in whole
             if k not in ignore and whole[k] != part.get(k)}
    assert moved == set(se.TELEMETRY_KEYS), (
        f"columns distorted by compaction but not in TELEMETRY_KEYS: "
        f"{sorted(moved - set(se.TELEMETRY_KEYS))}; registered but not "
        f"distorted: {sorted(set(se.TELEMETRY_KEYS) - moved)}"
    )


def test_race_s_is_the_column_the_warning_used_to_omit(scored):
    """The specific regression: race_s must be registered, and must move."""
    whole, part = scored
    assert "race_time_s" in se.TELEMETRY_KEYS
    assert part["race_time_s"] < whole["race_time_s"]
    assert "race_s" in se.TELEMETRY_COLUMNS


def test_command_stream_columns_survive_compaction(scored):
    """The other half: what comes from policy_full.jsonl must NOT move."""
    whole, part = scored
    for key in ("yaw_rev_s", "yaw_abs", "commit", "pitch_rev_s", "pitch_abs",
                "takeover_pct", "n_ticks", "dur_s", "hz"):
        assert whole[key] == part[key], f"{key} moved under compaction"


def test_footnote_names_every_distorted_column(tmp_path, capsys, monkeypatch):
    """Every registered column is named where a human reads the warning."""
    ep = _write_episode(tmp_path, "part", compacted=True)
    monkeypatch.setattr("sys.argv", ["score_eval.py", str(ep)])
    se.main()
    out = capsys.readouterr().out
    warning = out[out.index("COMPACTED"):]
    for col in se.TELEMETRY_COLUMNS:
        assert col in warning, f"{col} missing from the compacted warning"
    # The one that got quoted twice is called out by name, not left to the list.
    assert "race_s is the WORST" in warning


def test_compacted_row_is_marked_in_the_table_not_only_below_it(
        tmp_path, capsys, monkeypatch):
    """A footnote under a 12-column table is easy to read past; the row is not."""
    whole = _write_episode(tmp_path, "whole", compacted=False)
    part = _write_episode(tmp_path, "part", compacted=True)
    monkeypatch.setattr("sys.argv", ["score_eval.py", str(whole), str(part)])
    se.main()
    lines = capsys.readouterr().out.splitlines()

    whole_row = next(l for l in lines if l.startswith("whole "))
    part_row = next(l for l in lines if l.startswith("part "))
    assert se.COMPACTED_MARK in part_row.split()[1]
    assert se.COMPACTED_MARK not in whole_row.split()[1]

    # ...and the marker must not have broken the fixed-width alignment: every
    # field is right-aligned to its header's width, so all three lines match.
    header = next(l for l in lines if l.lstrip().startswith("episode"))
    assert len(header) == len(whole_row) == len(part_row)


# ------------------------------------------------- takeover disagreement
#
# `takeover%` measures the OPERATOR's decision to intervene. These measure the
# MODEL, at the frames where it was failing: what the policy still wanted
# (`predicted_deg_s`, computed throughout a takeover) against what the operator
# actually injected (`human_counts`) on the same frame.
#
# The unit trap is the thing to pin hardest: predictions are deg/s, human input
# is raw evdev counts, and mixing them makes the operator look ~8x more
# aggressive than the policy (docs/TAKEOVER_DATA.md).

DT = 0.025                                  # the fixture's tick, seconds
ONE_COUNT_DEG_S = se.DEG_PER_COUNT / DT     # 5.012 deg/s - the operator's quantum


def _rows(n: int, *, pred, counts, takeover=True, dt: float = DT,
          fields: bool = True) -> list[dict]:
    """A synthetic armed command stream. `pred`/`counts`/`takeover` may each be
    a constant or a callable of the tick index."""
    def val(x, i):
        return x(i) if callable(x) else x
    out = []
    for i in range(n):
        row = {"seq": i, "t_capture": 1000.0 + i * dt, "armed": True,
               "takeover": bool(val(takeover, i)),
               "commanded_deg_s": [0.0, 0.0]}
        if fields:
            row["predicted_deg_s"] = list(val(pred, i))
            row["human_counts"] = list(val(counts, i))
        out.append(row)
    return out


def test_human_counts_are_converted_to_deg_s_not_compared_raw():
    """The one real trap: counts * DEG_PER_COUNT / dt, never counts directly."""
    d = se.takeover_disagreement(_rows(10, pred=[100.0, 0.0], counts=[10, 0]))

    human_deg_s = 10 * se.DEG_PER_COUNT / DT            # 50.12, not 10
    assert d["tko_mae_yaw"] == pytest.approx(abs(100.0 - human_deg_s), rel=1e-9)
    # Had the conversion been skipped the MAE would read |100 - 10| = 90.
    assert d["tko_mae_yaw"] != pytest.approx(90.0, rel=1e-3)

    # Inserted correction is degrees: counts * DEG_PER_COUNT, dt-free.
    assert d["tko_human_deg_yaw"] == pytest.approx(10 * 10 * se.DEG_PER_COUNT)
    # Magnitude ratio is degrees over degrees.
    assert d["tko_ratio_yaw"] == pytest.approx(
        (100.0 * DT * 10) / (10 * 10 * se.DEG_PER_COUNT))
    assert d["takeover_s"] == pytest.approx(10 * DT)
    assert d["tko_n"] == 10


def test_deadband_is_the_operators_one_count_quantum():
    """A single evdev count is 5.0 deg/s at this tick rate - under the deadband,
    so one count of hand jitter can never register as 'the operator disagreed'.
    Two counts is a real input and does register."""
    assert ONE_COUNT_DEG_S < se.DISAGREE_DEADBAND < 2 * ONE_COUNT_DEG_S

    jitter = se.takeover_disagreement(_rows(10, pred=[-100.0, 0.0], counts=[1, 0]))
    assert jitter["tko_sign_n_yaw"] == 0
    assert jitter["tko_sign_yaw_pct"] is None       # no sample, not "0% disagree"

    real = se.takeover_disagreement(_rows(10, pred=[-100.0, 0.0], counts=[2, 0]))
    assert real["tko_sign_n_yaw"] == 10
    assert real["tko_sign_yaw_pct"] == pytest.approx(100.0)

    # The gate is two-sided: a timid POLICY is excluded the same way.
    timid = se.takeover_disagreement(_rows(10, pred=[-1.0, 0.0], counts=[10, 0]))
    assert timid["tko_sign_n_yaw"] == 0


def test_sign_disagreement_on_a_known_case():
    """Policy holds +100 deg/s; the operator alternates hard left / hard right.
    Exactly half the ticks are opposed."""
    d = se.takeover_disagreement(_rows(
        10, pred=[100.0, 0.0], counts=lambda i: [10 if i % 2 else -10, 0]))
    assert d["tko_sign_n_yaw"] == 10
    assert d["tko_sign_yaw_pct"] == pytest.approx(50.0)


def test_yaw_and_pitch_are_independent_never_pooled():
    """Yaw's deg/count is telemetry-confirmed (PROJECT.md §7 V7), pitch's is an
    unverified assumption - a pooled number would rest one on the other."""
    d = se.takeover_disagreement(_rows(10, pred=[100.0, -100.0], counts=[10, 10]))
    assert d["tko_sign_yaw_pct"] == pytest.approx(0.0)      # both positive
    assert d["tko_sign_pitch_pct"] == pytest.approx(100.0)  # opposed
    assert d["tko_mae_yaw"] != d["tko_mae_pitch"]


def test_a_flight_with_no_takeover_reports_zero_not_a_wrong_number():
    """Nothing to measure, and that is a real reportable zero - distinct from an
    episode that cannot carry the metrics at all."""
    d = se.takeover_disagreement(_rows(10, pred=[100.0, 0.0], counts=[10, 0],
                                       takeover=False))
    assert d["takeover_s"] == 0.0 and d["tko_n"] == 0
    for key in se.DISAGREE_KEYS:
        if key not in ("takeover_s", "tko_n"):
            assert d[key] is None, key


def test_an_episode_without_the_fields_reports_nothing_at_all():
    """Not zero - unmeasurable. Reporting 0 s of takeover for a sidecar that
    never recorded the policy's intent would be a fabricated result."""
    d = se.takeover_disagreement(_rows(10, pred=None, counts=None, fields=False))
    assert all(d[k] is None for k in se.DISAGREE_KEYS)
    assert se.takeover_disagreement([]) == {k: None for k in se.DISAGREE_KEYS}


def test_no_disagreement_value_is_ever_nan():
    """`NaN != NaN`, so a NaN here would make the compaction guard above report
    a column as distorted when it was not. Undefined is spelled `None`."""
    for rows in (_rows(10, pred=[0.0, 0.0], counts=[0, 0]),
                 _rows(1, pred=[100.0, 0.0], counts=[10, 0]),
                 _rows(10, pred=[100.0, 0.0], counts=[10, 0], dt=0.0)):
        for k, v in se.takeover_disagreement(rows).items():
            assert v is None or v == v, k


def test_divergence_separates_a_closing_gap_from_a_widening_one():
    """The frame-over-frame term. Same operator effort, opposite dynamics: one
    intervention the policy re-agrees with as it proceeds, one it runs from."""
    widening = se.takeover_disagreement(_rows(
        12, pred=[0.0, 0.0], counts=lambda i: [2 * (i + 1), 0]))
    closing = se.takeover_disagreement(_rows(
        12, pred=[0.0, 0.0], counts=lambda i: [2 * (12 - i), 0]))
    assert widening["tko_div_yaw"] > 0 > closing["tko_div_yaw"]
    # MAE cannot tell them apart - that is why the term exists.
    assert widening["tko_mae_yaw"] == pytest.approx(closing["tko_mae_yaw"], rel=0.2)


def test_divergence_is_per_run_and_skips_runs_too_short_to_fit():
    """A line through three quantised points measures the quantisation, and a
    line across the gap between two takeovers measures their ORDER."""
    short = se.takeover_disagreement(_rows(
        30, pred=[0.0, 0.0], counts=lambda i: [2 * (i + 1), 0],
        takeover=lambda i: i % 10 < se.MIN_RUN_TICKS - 1))
    assert short["tko_n"] > 0
    assert short["tko_div_yaw"] is None


def test_a_frame_hitch_cannot_manufacture_a_correction():
    """dt divides the counts; a multi-second stall would turn one flick of the
    wrist into a near-zero average rate, so those ticks are dropped."""
    rows = _rows(10, pred=[100.0, 0.0], counts=[10, 0])
    for i in range(5, 10):                       # a 2 s stall mid-flight
        rows[i]["t_capture"] += 2.0
    d = se.takeover_disagreement(rows)
    assert d["tko_n"] == 9                       # the one spanning the stall
    assert d["takeover_s"] < 1.0


# --------------------------------------------- disagreement vs compaction

def _cmd_runs(i: int) -> dict:
    """Command row with takeover in RUNS, so the divergence term is exercised."""
    tko = (i % 40) < 12
    return {
        "seq": i,
        "t_capture": 1000.0 + i * DT,
        "armed": True,
        "commanded_deg_s": [0.0, 0.0] if tko else [20.0, 3.0],
        "predicted_deg_s": [40.0 - 0.4 * (i % 40), 6.0],
        "human_counts": [(i % 40) - 6, 3 - (i % 5)],
        "takeover": tko,
        "ability_presses": {},
    }


@pytest.fixture
def scored_runs(tmp_path: Path) -> tuple[dict, dict]:
    out = []
    for name, comp in (("whole", False), ("part", True)):
        ep = tmp_path / name
        ep.mkdir(parents=True)
        ticks = [_tick(i) for i in range(N)]
        if comp:
            ticks = ticks[::KEEP_EVERY]
        ep.joinpath("ticks.jsonl").write_text(
            "".join(json.dumps(d) + "\n" for d in ticks))
        ep.joinpath("policy_full.jsonl").write_text(
            "".join(json.dumps(_cmd_runs(i)) + "\n" for i in range(N)))
        man = {"policy_weights": "some/where/pol.pt"}
        if comp:
            man["compacted_from"] = name
        ep.joinpath("manifest.json").write_text(json.dumps(man))
        out.append(se.score(ep))
    return out[0], out[1]


def test_disagreement_is_not_a_telemetry_column(scored_runs):
    """The requirement: both signals come from the same `policy_full.jsonl` row,
    which compaction leaves intact, so NONE of these may join TELEMETRY_KEYS."""
    whole, part = scored_runs
    assert not set(se.DISAGREE_KEYS) & set(se.TELEMETRY_KEYS)
    for key in se.DISAGREE_KEYS:
        assert whole[key] == part[key], f"{key} moved under compaction"


def test_the_compaction_guard_actually_saw_these_columns(scored_runs):
    """A metric that is None on both sides would pass the test above trivially.
    Every disagreement column must be a real number on this fixture."""
    whole, _ = scored_runs
    for key in se.DISAGREE_KEYS:
        assert whole[key] is not None, f"{key} never exercised by the fixture"


def test_disagreement_table_prints_every_column(tmp_path, capsys, monkeypatch):
    ep = _write_episode(tmp_path, "whole", compacted=False)
    monkeypatch.setattr("sys.argv", ["score_eval.py", str(ep)])
    se.main()
    out = capsys.readouterr().out
    table = out[out.index("TAKEOVER DISAGREEMENT"):]
    for col in se.DISAGREE_COLUMNS:
        assert col in table, f"{col} missing from the disagreement table"
    # The reason the table exists, stated where it is read.
    assert "takeover%" in table


def test_thin_samples_are_marked_and_never_rank_first(tmp_path, capsys, monkeypatch):
    """A 2 s takeover can print 0.0% disagreement and mean nothing."""
    monkeypatch.setattr(se, "MIN_TAKEOVER_S", 1.0)

    def _ep(name: str, rows) -> Path:
        ep = tmp_path / name
        ep.mkdir()
        ep.joinpath("ticks.jsonl").write_text(
            "".join(json.dumps(_tick(i)) + "\n" for i in range(N)))
        ep.joinpath("policy_full.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows))
        ep.joinpath("manifest.json").write_text(
            json.dumps({"policy_weights": "p.pt"}))
        return ep

    # 0.3 s of takeover in PERFECT agreement - it would rank first if allowed.
    n_thin = 12
    thin = _ep("thin", [{**_cmd_runs(i), "takeover": i < n_thin,
                         "predicted_deg_s": [40.0, 6.0], "human_counts": [8, 1]}
                        for i in range(N)])
    # 1.6 s of takeover, disagreeing about half the time.
    fat = _ep("fat", [_cmd_runs(i) for i in range(N)])

    monkeypatch.setattr("sys.argv",
                        ["score_eval.py", str(thin), str(fat), "--sort", "sign_yaw"])
    se.main()
    lines = capsys.readouterr().out.splitlines()
    table = lines[next(i for i, l in enumerate(lines)
                       if l.startswith("TAKEOVER DISAGREEMENT")):]
    body = [l for l in table if l.startswith(("thin ", "fat "))]
    assert body[-1].startswith("thin") and "THIN" in body[-1]
