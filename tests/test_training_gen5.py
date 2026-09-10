"""gen5 composition guard + section mixes (2026-08-27).

The load-bearing test in this file is that a contaminated episode reaching
EITHER training or holdout, through ANY of the three doors, refuses to
train. That is the exact failure the audit found: `--sections clean`
governed only `discover_episodes`, while `--add-episodes` (83 episodes) and
`--holdout` (4, including `run5`) appended with no section check at all, so
40.5% of the g3/g4 training set — and the holdout every offline number was
scored against — was data the project's own rules exclude.

The second group covers mixes: a requested chunk ratio is either delivered
or loudly reported as unachievable, never silently replaced by a different
one.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from dataclasses import replace

from mountnav.policy.chunks import ChunkSample
from mountnav.policy.training_gen5 import (
    DEFAULT_ALLOWED_SECTIONS, ContaminatedSelection, EpisodeChunks, EpisodeRef,
    MixUnachievable, align_detections, apply_mix, collect_samples,
    composition, detections_provenance, format_composition, load_plan_rows,
    mixed_composition, parse_mix, read_detection_rows, select_episodes,
)
from mountnav.recorder.writer import EpisodeWriter
from mountnav.stages import default_stage
from mountnav.schemas import Action, Telemetry, Tick

SHAPE = (8, 12, 3)


# ---------------------------------------------------------------------------
# fixtures: a tiny episodes root + plan
# ---------------------------------------------------------------------------
def _telem(in_race: bool = True) -> Telemetry:
    return Telemetry(x=0.0, y=0.0, facing=0.0, glide_speed=50.0,
                     ground_speed=0.0, charges=3.0, is_gliding=True,
                     can_glide=True, is_flying=True, is_falling=False,
                     in_race=in_race, race_starting=False, race_time=1.0,
                     ring_index=0, game_time=100.0)


def _tick(seq: int, k: float, source: str = "human", t: float | None = None,
          telem: Telemetry | None = None) -> Tick:
    action = Action(dyaw=k, dpitch=-k, ability="none", source=source,
                    state="VISIBLE", mouse_left=False, mouse_right=True,
                    keys_held=())
    return Tick(seq=seq, t_tick=seq * 0.02 if t is None else t,
                telem=_telem() if telem is None else telem, perception=None,
                target=None, action=action, stage_latency_ms={})


def _write_episode(root, name, ticks):
    w = EpisodeWriter(root / name, SHAPE, {"course": name.split("_")[0]})
    for i, tick in enumerate(ticks):
        w.write(np.full(SHAPE, i % 256, dtype=np.uint8), tick)
    w.close()
    return root / name


@pytest.fixture
def world(tmp_path):
    """Episodes root + gen5-shaped plan covering clean / dirty / takeover."""
    root = tmp_path / "episodes"
    root.mkdir()
    rows = []
    spec = [("clean_a", "clean-optimal", "alpha"),
            ("clean_b", "clean-bad", "beta"),
            ("clean_c", "clean-optimal", "gamma"),
            ("take_a", "takeover", "alpha"),
            ("dirty_a", "dirty", "delta"),
            ("optimal_a", "optimal", "epsilon")]
    for name, section, course in spec:
        _write_episode(root, name, [_tick(k, float(k)) for k in range(40)])
        rows.append({"course": course, "mount": "m", "run_hint": name,
                     "section": section, "kind": "demo", "compacted": False})
    plan = tmp_path / "course_plan_gen5.json"
    plan.write_text(json.dumps(rows))
    return root, plan


def _select(world, **kw):
    root, plan = world
    kw.setdefault("sections", ("clean-optimal", "clean-bad"))
    kw.setdefault("holdout", ())
    return select_episodes(episodes_root=root, plan_path=plan, **kw)


# ---------------------------------------------------------------------------
# the guard — one test per door
# ---------------------------------------------------------------------------
def test_discover_door_refuses_a_contaminated_section(world):
    """Door 1. Asking for `dirty` selects it and is then refused."""
    with pytest.raises(ContaminatedSelection) as exc:
        _select(world, sections=("clean-optimal", "dirty"))
    assert "dirty_a" in str(exc.value)
    assert "dirty" in str(exc.value)


def test_add_episodes_door_cannot_bypass_the_section_check(world):
    """Door 2 — the one that let 83 unfiltered episodes into g3/g4.

    `--sections clean-optimal` looks entirely clean; the contamination
    arrives beside it.
    """
    with pytest.raises(ContaminatedSelection) as exc:
        _select(world, sections=("clean-optimal",), add_episodes=["dirty_a"])
    msg = str(exc.value)
    assert "dirty_a" in msg and "add-episodes" in msg and "train" in msg


def test_holdout_door_cannot_bypass_the_section_check(world):
    """Door 3 — the one that put `run5` (section `optimal`, the worst flying
    in the dataset) into the holdout every offline number was scored
    against. The holdout half is the more damaging one: it invalidates
    comparisons rather than just the model."""
    with pytest.raises(ContaminatedSelection) as exc:
        _select(world, sections=("clean-optimal",), holdout=["optimal_a"])
    msg = str(exc.value)
    assert "optimal_a" in msg and "holdout" in msg and "optimal" in msg


def test_episode_missing_from_the_plan_is_refused(world):
    """An unidentified recording is not 'probably fine'."""
    root, plan = world
    _write_episode(root, "mystery", [_tick(k, float(k)) for k in range(20)])
    with pytest.raises(ContaminatedSelection) as exc:
        _select(world, sections=("clean-optimal",), add_episodes=["mystery"])
    assert "unknown" in str(exc.value)


def test_offender_report_names_every_offender_with_section_role_and_door(world):
    with pytest.raises(ContaminatedSelection) as exc:
        _select(world, sections=("clean-optimal", "dirty"),
                add_episodes=["optimal_a"], holdout=["dirty_a"])
    msg = str(exc.value)
    for name in ("dirty_a", "optimal_a"):
        assert name in msg
    assert "dirty=1" in msg and "optimal=1" in msg


def test_clean_selection_passes_and_records_the_door(world):
    sel = _select(world, sections=("clean-optimal", "clean-bad"),
                  add_episodes=["take_a"], holdout=["clean_c"])
    assert {r.name for r in sel.train} == {"clean_a", "clean_b", "take_a"}
    assert [r.name for r in sel.holdout] == ["clean_c"]
    doors = {r.name: r.door_label for r in sel.all}
    assert doors["clean_a"] == "discover"
    assert doors["take_a"] == "add-episodes"
    assert doors["clean_c"] == "discover+holdout"


def test_explicit_override_is_the_only_way_in(world):
    """The override must NAME the contaminated section, so accepting it is a
    deliberate, recordable act rather than a boolean."""
    sel = _select(world, sections=("clean-optimal", "dirty"),
                  allowed_sections=(*DEFAULT_ALLOWED_SECTIONS, "dirty"))
    assert "dirty_a" in {r.name for r in sel.train}
    assert "dirty" in sel.allowed_sections


def test_holdout_episode_is_never_also_a_training_episode(world):
    sel = _select(world, sections=("clean-optimal", "clean-bad"),
                  add_episodes=["clean_c"], holdout=["clean_c"])
    assert "clean_c" not in {r.name for r in sel.train}
    assert [r.name for r in sel.holdout] == ["clean_c"]


def test_course_overlap_between_train_and_holdout_is_reported(world):
    """`take_a` and `clean_a` are both course `alpha`."""
    sel = _select(world, sections=("clean-optimal",), add_episodes=["take_a"],
                  holdout=["clean_a"])
    assert sel.course_overlap == ("alpha",)


def test_missing_plan_is_an_error_not_an_empty_default(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_plan_rows(tmp_path / "nope.json")


def test_unknown_named_episode_is_an_error(world):
    with pytest.raises(SystemExit):
        _select(world, sections=("clean-optimal",), add_episodes=["ghost"])
    with pytest.raises(SystemExit):
        _select(world, sections=("clean-optimal",), holdout=["ghost"])


# ---------------------------------------------------------------------------
# composition reporting
# ---------------------------------------------------------------------------
def test_composition_counts_episodes_and_chunks_per_section(world):
    sel = _select(world, sections=("clean-optimal", "clean-bad"),
                  add_episodes=["take_a"], holdout=["clean_c"])
    train = collect_samples(sel.train, horizon=4, stride=1,
                            require_in_race=True)
    comp = composition(train)
    assert comp["clean-optimal"][0] == 1        # clean_a
    assert comp["clean-bad"][0] == 1            # clean_b
    assert comp["takeover"][0] == 1             # take_a
    assert all(n > 0 for _, n in comp.values())
    text = format_composition("TRAINING SET", train)
    assert "clean-optimal" in text and "takeover" in text
    assert "add-episodes" in text               # the door is visible
    assert "%" in text


def test_source_units_guard_excludes_agent_ticks(world):
    """`require_source='human'` is a units guard: a live recording stores
    commanded deg/s where a human recording stores raw evdev counts, and the
    same DEG_PER_COUNT multiplication silently yields nonsense targets."""
    root, plan = world
    _write_episode(root, "clean_d",
                   [_tick(k, float(k), source="pursuit_bc") for k in range(40)])
    rows = json.loads(plan.read_text())
    rows.append({"course": "zeta", "mount": "m", "run_hint": "clean_d",
                 "section": "clean-optimal", "kind": "demo"})
    plan.write_text(json.dumps(rows))
    sel = select_episodes(episodes_root=root, plan_path=plan,
                          sections=("clean-optimal",), holdout=["clean_a"])
    train = collect_samples(sel.train, horizon=4, stride=1, require_in_race=True)
    by_name = {ec.ref.name: ec for ec in train}
    assert len(by_name["clean_d"].samples) == 0
    assert len(by_name["clean_c"].samples) > 0


def test_compaction_gap_guard_rejects_chunks_across_a_cut(world):
    """Chunk extraction is positional; a compacted episode leaves
    index-adjacent frames seconds apart on the clock."""
    root, plan = world
    ticks = [_tick(k, float(k), t=k * 0.02) for k in range(20)]
    ticks += [_tick(k, float(k), t=60.0 + k * 0.02) for k in range(20, 40)]
    _write_episode(root, "clean_e", ticks)
    rows = json.loads(plan.read_text())
    rows.append({"course": "eta", "mount": "m", "run_hint": "clean_e",
                 "section": "clean-optimal", "kind": "dagger",
                 "compacted": True})
    plan.write_text(json.dumps(rows))
    sel = select_episodes(episodes_root=root, plan_path=plan,
                          sections=("clean-optimal",), holdout=["clean_a"])
    got = {ec.ref.name: ec for ec in
           collect_samples(sel.train, horizon=4, stride=1, require_in_race=True)}
    uncut = len(got["clean_c"].samples)
    assert len(got["clean_e"].samples) < uncut       # the cut cost samples
    assert len(got["clean_e"].samples) > 0


# ---------------------------------------------------------------------------
# mixes
# ---------------------------------------------------------------------------
def _pool(section: str, n: int) -> EpisodeChunks:
    ref = EpisodeRef(name=f"ep_{section}", path=f"/eps/ep_{section}",
                     section=section, role="train", doors=("discover",))
    samples = tuple(
        ChunkSample(episode_dir=str(ref.path), frame_idx=i,
                    target=np.zeros((4, 2), dtype=np.float32),
                    prev_action=np.zeros(2, dtype=np.float32))
        for i in range(n))
    return EpisodeChunks(ref=ref, samples=samples, n_ticks=n + 10)


def test_parse_mix_syntax():
    assert parse_mix("clean-optimal:0.7,clean-bad:0.3") == (
        ("clean-optimal", 0.7), ("clean-bad", 0.3))
    assert len(parse_mix("a:0.3,b:0.3,c:0.3")) == 3
    for bad in ("", "clean-optimal", "clean:x", "a:0.5,a:0.5", "a:0"):
        with pytest.raises(ValueError):
            parse_mix(bad)


def test_mix_is_over_chunks_not_episodes():
    """Episodes vary 500-1800 chunks each, so an episode-level ratio would
    not mean what it says."""
    chunks = [_pool("clean-optimal", 1000), _pool("clean-bad", 1000)]
    kept, out = apply_mix(chunks, parse_mix("clean-optimal:0.7,clean-bad:0.3"),
                          "clean-optimal:0.7,clean-bad:0.3", seed=0)
    got = {r.section: r.delivered for r in out.rows}
    assert out.achieved
    assert abs(got["clean-optimal"] / len(kept) - 0.7) < 0.01
    assert abs(got["clean-bad"] / len(kept) - 0.3) < 0.01


def test_mix_subsamples_the_over_represented_section():
    chunks = [_pool("clean-optimal", 1000), _pool("clean-bad", 100)]
    kept, out = apply_mix(chunks, parse_mix("clean-optimal:0.5,clean-bad:0.5"),
                          "50/50", seed=0)
    got = {r.section: r.delivered for r in out.rows}
    assert got == {"clean-optimal": 100, "clean-bad": 100}
    assert len(kept) == 200
    assert out.achieved
    assert any("discarded" in n for n in out.notes)


def test_mix_oversample_keeps_all_data_and_repeats():
    chunks = [_pool("clean-optimal", 1000), _pool("clean-bad", 100)]
    kept, out = apply_mix(chunks, parse_mix("clean-optimal:0.5,clean-bad:0.5"),
                          "50/50", mode="oversample", seed=0)
    got = {r.section: r.delivered for r in out.rows}
    assert got == {"clean-optimal": 1000, "clean-bad": 1000}
    assert len(kept) == 2000 and out.achieved


def test_three_way_mix_normalises_and_says_so():
    chunks = [_pool("clean-optimal", 900), _pool("clean-bad", 900),
              _pool("takeover", 900)]
    kept, out = apply_mix(
        chunks, parse_mix("clean-optimal:0.3,clean-bad:0.3,takeover:0.3"),
        "clean-optimal:0.3,clean-bad:0.3,takeover:0.3", seed=0)
    assert out.achieved
    assert any("normalised" in n for n in out.notes)
    for r in out.rows:
        assert abs(r.delivered / len(kept) - 1 / 3) < 0.01


def test_unachievable_mix_refuses_rather_than_delivering_another_one():
    """Never silently deliver a different mix than asked for."""
    chunks = [_pool("clean-optimal", 500)]
    mix = parse_mix("clean-optimal:0.7,clean-bad:0.3")
    with pytest.raises(MixUnachievable) as exc:
        apply_mix(chunks, mix, "clean-optimal:0.7,clean-bad:0.3", seed=0)
    msg = str(exc.value)
    assert "NOT ACHIEVED" in msg and "clean-bad" in msg


def test_partial_mix_override_is_reported_in_the_outcome():
    chunks = [_pool("clean-optimal", 500)]
    kept, out = apply_mix(chunks, parse_mix("clean-optimal:0.7,clean-bad:0.3"),
                          "clean-optimal:0.7,clean-bad:0.3", seed=0,
                          allow_partial=True)
    assert len(kept) == 500
    assert any("allow-partial-mix" in n for n in out.notes)
    assert "clean-bad" in "\n".join(out.notes)


def test_sections_not_named_in_the_mix_are_reported_as_dropped():
    chunks = [_pool("clean-optimal", 500), _pool("clean-bad", 500),
              _pool("takeover", 300)]
    _, out = apply_mix(chunks, parse_mix("clean-optimal:0.5,clean-bad:0.5"),
                       "50/50", seed=0)
    assert out.dropped_sections == (("takeover", 300),)
    assert "dropped (not named in the mix)" in out.format()


def test_mix_outcome_table_shows_requested_and_actual():
    chunks = [_pool("clean-optimal", 1000), _pool("clean-bad", 100)]
    _, out = apply_mix(chunks, parse_mix("clean-optimal:0.5,clean-bad:0.5"),
                       "50/50", seed=0)
    text = out.format()
    assert "requested" in text and "delivered" in text and "actual" in text
    assert "ACHIEVED" in text


def test_mixed_composition_reflects_what_is_actually_trained_on():
    chunks = [_pool("clean-optimal", 1000), _pool("clean-bad", 100)]
    kept, _ = apply_mix(chunks, parse_mix("clean-optimal:0.5,clean-bad:0.5"),
                        "50/50", seed=0)
    comp = composition(mixed_composition(chunks, kept))
    assert comp["clean-optimal"][1] == 100 and comp["clean-bad"][1] == 100


def test_mix_is_deterministic_for_a_seed():
    chunks = [_pool("clean-optimal", 1000), _pool("clean-bad", 100)]
    mix = parse_mix("clean-optimal:0.5,clean-bad:0.5")
    a, _ = apply_mix(chunks, mix, "50/50", seed=7)
    b, _ = apply_mix(chunks, mix, "50/50", seed=7)
    c, _ = apply_mix(chunks, mix, "50/50", seed=8)
    assert [s.frame_idx for s in a] == [s.frame_idx for s in b]
    assert [s.frame_idx for s in a] != [s.frame_idx for s in c]


# ---------------------------------------------------------------------------
# the seq join and its sentinel rule
# ---------------------------------------------------------------------------
def test_sentinel_seq_rows_never_enter_the_join(tmp_path):
    """A decode failure carries `seq = -1`; several per episode is normal
    (11 in evalrr40_facing_vec256_wild_preserve, 9 in g3_h4_rearm_wild).
    Keying a map on seq would collapse them all onto one entry and hand the
    last-written row to every sentinel tick."""
    path = tmp_path / "detections.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [
        {"seq": 5, "tag": "five"}, {"seq": -1, "tag": "junk_a"},
        {"seq": -1, "tag": "junk_b"}, {"seq": 6, "tag": "six"}]))
    rows = read_detection_rows(path)
    assert set(rows.by_seq) == {5, 6}
    assert rows.n_lines == 4 and rows.n_sentinel == 2


def test_sentinel_seq_ticks_read_no_detection(tmp_path):
    rows = {5: {"seq": 5}}
    ticks = [_tick(5, 1.0), _tick(-1, 1.0), _tick(6, 1.0)]
    assert align_detections(ticks, rows) == [{"seq": 5}, None, None]


def test_duplicate_non_sentinel_seq_is_an_error(tmp_path):
    path = tmp_path / "detections.jsonl"
    path.write_text('{"seq": 5}\n{"seq": 5}\n')
    with pytest.raises(ValueError, match="duplicate detection seq"):
        read_detection_rows(path)


# ---------------------------------------------------------------------------
# the CLI itself — the guard has to hold through the real entry point, not
# only through the library it calls
# ---------------------------------------------------------------------------
import importlib.util  # noqa: E402
from pathlib import Path  # noqa: E402

SCRIPT = (Path(__file__).resolve().parent.parent
          / "scripts" / "gen5" / "train_policy_gen5.py")


@pytest.fixture(scope="module")
def cli():
    spec = importlib.util.spec_from_file_location("train_policy_gen5", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _argv(world, *extra):
    root, plan = world
    return ["--episodes-root", str(root), "--course-plan", str(plan),
            "--detections", "nonexistent_variant", "--dry-run", *extra]


def test_cli_refuses_contamination_through_every_door(cli, world, capsys):
    for extra in (["--sections", "clean-optimal", "dirty",
                   "--holdout", "clean_a"],
                  ["--sections", "clean-optimal",
                   "--add-episodes", "dirty_a", "--holdout", "clean_a"],
                  ["--sections", "clean-optimal", "--holdout", "optimal_a"]):
        with pytest.raises(SystemExit) as exc:
            cli.main(_argv(world, *extra))
        assert "REFUSING TO TRAIN" in str(exc.value)


def test_cli_dry_run_prints_both_compositions(cli, world, capsys):
    cli.main(_argv(world, "--sections", "clean-optimal", "clean-bad",
                   "--add-episodes", "take_a", "--holdout", "clean_c",
                   "--horizon", "4", "--stride", "1"))
    out = capsys.readouterr().out
    assert "TRAINING SET" in out and "HOLDOUT SET" in out
    assert "clean-optimal" in out and "takeover" in out
    assert "allowed sections" in out
    assert "--dry-run: stopping before training." in out


def test_cli_override_prints_a_contamination_banner(cli, world, capsys):
    cli.main(_argv(world, "--sections", "clean-optimal", "dirty",
                   "--holdout", "clean_a", "--horizon", "4",
                   "--allowed-sections", *DEFAULT_ALLOWED_SECTIONS, "dirty"))
    out = capsys.readouterr().out
    assert "CONTAMINATION OVERRIDE" in out and "dirty" in out


def test_cli_refuses_a_mix_naming_a_disallowed_section(cli, world):
    with pytest.raises(SystemExit) as exc:
        cli.main(_argv(world, "--sections", "clean-optimal",
                       "--holdout", "clean_a", "--mix", "dirty:1.0"))
    assert "outside --allowed-sections" in str(exc.value)


def test_cli_refuses_an_unachievable_mix(cli, world):
    with pytest.raises(SystemExit) as exc:
        cli.main(_argv(world, "--sections", "clean-optimal",
                       "--holdout", "clean_a", "--horizon", "4",
                       "--mix", "clean-optimal:0.7,takeover:0.3"))
    msg = str(exc.value)
    assert "requested mix cannot be produced" in msg
    assert "--allow-partial-mix" in msg


def test_cli_reports_a_delivered_mix(cli, world, capsys):
    cli.main(_argv(world, "--sections", "clean-optimal", "clean-bad",
                   "--holdout", "clean_c", "--horizon", "4", "--stride", "1",
                   "--mix", "clean-optimal:0.5,clean-bad:0.5"))
    out = capsys.readouterr().out
    assert "ACHIEVED" in out
    assert "TRAINING SET (after mix)" in out


# ---------------------------------------------------------------------------
# end to end: the whole path runs and the checkpoint can answer "what was I
# trained on". Quality is NOT verified here (and cannot be offline) — only
# that selection, mixing, features, gating, training and provenance connect.
# ---------------------------------------------------------------------------
def _write_detections(det_dir, name, seqs):
    d = det_dir / name
    d.mkdir(parents=True)
    seqs = list(seqs)
    (d / "emitted.json").write_text(json.dumps({"n_rows": len(seqs)}))
    (d / "detections.jsonl").write_text("\n".join(
        json.dumps({"seq": s, "t_capture": s * 0.02, "classes": [
            {"cls": "current", "uv": [0.1, -0.2], "extent": [0.3, 0.3],
             "confidence": 0.9, "present": True},
            {"cls": "next", "uv": None, "extent": None,
             "confidence": 0.0, "present": False}]})
        for s in seqs))


def test_end_to_end_training_records_its_own_composition(cli, world, tmp_path,
                                                         monkeypatch):
    root, plan = world
    det_dir = tmp_path / "detections" / "gen5" / "v1"
    for name in ("clean_a", "clean_b", "clean_c", "take_a"):
        _write_detections(det_dir, name, range(40))
    # a from-scratch backbone: no weight download, no pretrained forward
    real = cli.HybridPolicy
    monkeypatch.setattr(cli, "HybridPolicy",
                        lambda **kw: real(pretrained=False, **kw))
    monkeypatch.setattr(cli, "detections_dir", lambda *a, **k: det_dir)
    out = tmp_path / "policy.pt"
    cli.main(["--episodes-root", str(root), "--course-plan", str(plan),
              "--detections", "v1", "--sections", "clean-optimal", "clean-bad",
              "--add-episodes", "take_a", "--holdout", "clean_c",
              "--horizon", "4", "--stride", "1", "--history", "1",
              "--epochs", "1", "--batch-size", "4", "--num-workers", "0",
              "--out", str(out)])
    import torch
    meta = torch.load(out, map_location="cpu", weights_only=False)["meta"]
    # `generation` names the generation of the episodes the chunks came from
    # (2026-09-10). These synthetic episodes carry no `gN_` token, so it is
    # honestly "unknown" - it used to be a literal "gen5" regardless of input,
    # which is what this line asserted, and why an atlas checkpoint would have
    # claimed gen5.
    assert meta["generation"] == "unknown"
    assert meta["require_source"] == "human"
    assert meta["contamination_override"] == []
    assert set(meta["train_composition"]) == {"clean-optimal", "clean-bad",
                                              "takeover"}
    assert set(meta["holdout_composition"]) == {"clean-optimal"}
    assert [e["episode"] for e in meta["holdout_episodes"]] == ["clean_c"]
    assert {e["door"] for e in meta["train_episodes"]} == {"discover",
                                                           "add-episodes"}
    assert meta["n_train_chunks"] > 0 and meta["n_holdout_chunks"] > 0


def _write_det_meta(det_dir, *, stage=None, weights_stage=None):
    """A detection set's own `meta.json`, in the two shapes the two emitters
    write: `scripts/perception/emit.py` records a top-level `stage` (its tree
    is partitioned by stage), `scripts/gen5/emit_gen5.py` records
    `lineage.weights_stage` (its tree is not)."""
    meta = {"variant": det_dir.name,
            "select_params": {"yolo_min_conf": 0.0, "patch_min_score": 0.98,
                              "mass": "density", "label_bonus": 0.05,
                              "peak_frac": 0.5,
                              "min_mass": [["current", 0.2], ["next", 0.4]]},
            "lineage": {"observe_config": {"yolo_conf": 0.1, "yolo_iou": 1.0,
                                           "yolo_max_det": 1000}}}
    if stage is not None:
        meta["stage"] = stage
    if weights_stage is not None:
        meta["lineage"]["weights_stage"] = weights_stage
    det_dir.mkdir(parents=True, exist_ok=True)
    (det_dir / "meta.json").write_text(json.dumps(meta))


# --- the checkpoint says which sensor it was trained on (2026-08-27) --------
#
# The failure: gen5 checkpoints recorded `detections: <variant>` and nothing
# else, so `policy.live_v2.plan_v2` had to guess the tree and guessed the
# process default. The variant name does not identify a sensor — the same
# `density_lb050_p098_pk050_cur020_nex040` exists under data/detections_gen5/,
# data/detections/hybrid/ and data/detections/hybrid_lab2/.

def test_provenance_prefers_the_emitters_own_stage_key(tmp_path):
    _write_det_meta(tmp_path / "v", stage="hybrid", weights_stage="ignored")
    prov = detections_provenance(tmp_path / "v")
    assert prov.stage == "hybrid" and "stage" in prov.stage_source
    assert prov.select_params["label_bonus"] == 0.05
    assert prov.observe_config["yolo_iou"] == 1.0


def test_provenance_reads_the_gen5_weights_stage(tmp_path):
    """The gen5 tree is not partitioned by stage, but its YOLO and heads
    still came out of exactly one."""
    _write_det_meta(tmp_path / "v", weights_stage="hybrid")
    prov = detections_provenance(tmp_path / "v")
    assert prov.stage == "hybrid"
    assert "weights_stage" in prov.stage_source


def test_provenance_degrades_rather_than_raising(tmp_path):
    (tmp_path / "v").mkdir()
    assert detections_provenance(tmp_path / "v").stage is None
    (tmp_path / "v" / "meta.json").write_text("{not json")
    assert detections_provenance(tmp_path / "v").stage is None


def test_end_to_end_checkpoint_records_the_stage_its_detections_came_from(
        cli, world, tmp_path, monkeypatch):
    """The regression that blocked a flight: without this the live loop falls
    back to whatever stage the UI is on and looks for the variant in the
    wrong tree."""
    root, plan = world
    det_root = tmp_path / "detections_gen5"
    det_dir = det_root / "v1"
    for name in ("clean_a", "clean_b", "clean_c"):
        _write_detections(det_dir, name, range(40))
    _write_det_meta(det_dir, weights_stage="stage_from_the_detection_set")
    real = cli.HybridPolicy
    monkeypatch.setattr(cli, "HybridPolicy",
                        lambda **kw: real(pretrained=False, **kw))
    monkeypatch.setattr(cli, "detections_dir", lambda *a, **k: det_dir)
    out = tmp_path / "policy_stage.pt"
    cli.main(["--episodes-root", str(root), "--course-plan", str(plan),
              "--detections", "v1", "--det-root", str(det_root),
              "--sections", "clean-optimal", "clean-bad",
              "--holdout", "clean_c", "--horizon", "4", "--stride", "1",
              "--epochs", "1", "--batch-size", "4", "--num-workers", "0",
              "--out", str(out)])
    import torch
    meta = torch.load(out, map_location="cpu", weights_only=False)["meta"]
    # the stage of the tree the detections ACTUALLY came from, not the
    # process default and not the active stage in data/stages.json
    assert meta["stage"] == "stage_from_the_detection_set"
    assert meta["stage"] != default_stage()
    # and which tree, since the variant name alone is ambiguous
    assert meta["det_root"] == str(det_root)
    assert meta["det_dir"] == str(det_dir)
    assert meta["detections_select_params"]["label_bonus"] == 0.05
    assert meta["detections_observe_config"]["yolo_iou"] == 1.0


def test_a_detection_set_with_no_stage_is_reported_not_silently_defaulted(
        cli, world, tmp_path, monkeypatch, capsys):
    root, plan = world
    det_dir = tmp_path / "detections_gen5" / "v1"
    for name in ("clean_a", "clean_b", "clean_c"):
        _write_detections(det_dir, name, range(40))
    _write_det_meta(det_dir)                      # no stage of any kind
    real = cli.HybridPolicy
    monkeypatch.setattr(cli, "HybridPolicy",
                        lambda **kw: real(pretrained=False, **kw))
    monkeypatch.setattr(cli, "detections_dir", lambda *a, **k: det_dir)
    out = tmp_path / "policy_nostage.pt"
    cli.main(["--episodes-root", str(root), "--course-plan", str(plan),
              "--detections", "v1", "--sections", "clean-optimal", "clean-bad",
              "--holdout", "clean_c", "--horizon", "4", "--stride", "1",
              "--epochs", "1", "--batch-size", "4", "--num-workers", "0",
              "--out", str(out)])
    assert "WARNING" in capsys.readouterr().out
    import torch
    meta = torch.load(out, map_location="cpu", weights_only=False)["meta"]
    # still self-describing: it records the stage it will be flown against
    # and says where that came from, instead of leaving the key absent.
    assert meta["stage"] == default_stage()
    assert "data/stages.json" in meta["stage_source"]


def test_end_to_end_mix_is_recorded_in_the_checkpoint(cli, world, tmp_path,
                                                      monkeypatch):
    root, plan = world
    det_dir = tmp_path / "detections" / "gen5" / "v1"
    for name in ("clean_a", "clean_b", "clean_c"):
        _write_detections(det_dir, name, range(40))
    real = cli.HybridPolicy
    monkeypatch.setattr(cli, "HybridPolicy",
                        lambda **kw: real(pretrained=False, **kw))
    monkeypatch.setattr(cli, "detections_dir", lambda *a, **k: det_dir)
    out = tmp_path / "policy_mix.pt"
    cli.main(["--episodes-root", str(root), "--course-plan", str(plan),
              "--detections", "v1", "--sections", "clean-optimal", "clean-bad",
              "--holdout", "clean_c", "--mix", "clean-optimal:0.5,clean-bad:0.5",
              "--horizon", "4", "--stride", "1", "--epochs", "1",
              "--batch-size", "4", "--num-workers", "0", "--out", str(out)])
    import torch
    meta = torch.load(out, map_location="cpu", weights_only=False)["meta"]
    assert meta["mix"] == "clean-optimal:0.5,clean-bad:0.5"
    assert meta["mix_achieved"] is True
    delivered = {r["section"]: r["delivered"] for r in meta["mix_delivered"]}
    assert delivered["clean-optimal"] == delivered["clean-bad"]
    assert sum(delivered.values()) == meta["n_train_chunks"]


def test_typo_in_sections_is_an_error_not_an_empty_selection(world):
    """A typo would otherwise select nothing and train happily on whatever
    the other two doors supplied — the audit's failure with a different
    first cause."""
    with pytest.raises(ValueError, match="cleen"):
        _select(world, sections=("cleen",))


def test_declared_but_unrecorded_section_is_allowed(world):
    """`clean-optimal`/`clean-bad` exist in the vocabulary before any
    episode has been recorded into them."""
    root, plan = world
    rows = [r for r in json.loads(plan.read_text())
            if r["section"] not in ("clean-optimal", "clean-bad")]
    plan.write_text(json.dumps(rows))
    sel = select_episodes(episodes_root=root, plan_path=plan,
                          sections=("clean-optimal", "clean-bad"), holdout=())
    assert sel.train == () and sel.holdout == ()


def test_truncated_detection_set_is_refused(tmp_path):
    """`detections.jsonl` is written in one streaming pass; a killed emit
    leaves a truncated file that parses back fine. `emitted.json` is the
    done-marker and carries the row count."""
    from mountnav.policy.training_gen5 import episode_matrix
    from mountnav.policy.features_v2 import FeatureSpec
    det = tmp_path / "v1" / "ep"
    det.mkdir(parents=True)
    (det / "detections.jsonl").write_text('{"seq": 1, "classes": []}\n')
    ref = EpisodeRef(name="ep", path=tmp_path / "ep", section="clean",
                     role="train", doors=("discover",))
    spec = FeatureSpec()
    with pytest.raises(FileNotFoundError, match="emitted.json"):
        episode_matrix(ref, spec, tmp_path / "v1", ticks=[])
    (det / "emitted.json").write_text(json.dumps({"n_rows": 40}))
    with pytest.raises(ValueError, match="truncated"):
        episode_matrix(ref, spec, tmp_path / "v1", ticks=[])


# ---------------------------------------------------------------------------
# contiguous-segment holdout with a purge gap (blocked CV)
#
# THE load-bearing test of this feature is
# `test_no_training_chunk_shares_a_tick_with_a_holdout_chunk`. Chunks
# overlap — at horizon=8/stride=2 consecutive chunks share 6 of their 8
# ticks — so a randomly held-out chunk has near-identical twins in training
# and the holdout measures memorisation while reading as an excellent score.
# The purge is what stops that, and the test asserts the tick sets are
# disjoint directly rather than trusting the arithmetic.
# ---------------------------------------------------------------------------
from mountnav.policy.training_gen5 import (  # noqa: E402
    DEFAULT_SEGMENT_SECTIONS, chunk_tick_span, default_purge_ticks,
    segment_holdout,
)

HORIZON, TARGET_SHIFT, STRIDE = 8, 1, 2


def _seg_pool(section: str, n: int, name: str | None = None) -> EpisodeChunks:
    """Chunks laid out exactly as `extract_chunks` would: frame_idx stepping
    by `stride`, so consecutive chunks really do overlap."""
    name = name or f"ep_{section}"
    ref = EpisodeRef(name=name, path=f"/eps/{name}", section=section,
                     role="train", doors=("discover",))
    samples = tuple(
        ChunkSample(episode_dir=str(ref.path), frame_idx=i * STRIDE,
                    target=np.zeros((HORIZON, 2), dtype=np.float32),
                    prev_action=np.zeros(2, dtype=np.float32))
        for i in range(n))
    return EpisodeChunks(ref=ref, samples=samples,
                         n_ticks=n * STRIDE + HORIZON + TARGET_SHIFT)


def _ticks_of(chunks) -> set[tuple[str, int]]:
    """(episode, tick) — tick indices are per-episode, so they must be
    namespaced or two episodes' unrelated ticks collide numerically."""
    out: set[tuple[str, int]] = set()
    for ec in chunks:
        for s in ec.samples:
            lo, hi = chunk_tick_span(s.frame_idx, HORIZON, TARGET_SHIFT)
            out.update((ec.ref.name, t) for t in range(lo, hi + 1))
    return out


def test_chunk_footprint_matches_extract_chunks():
    """Derived from the extractor, not assumed: observation tick t plus
    targets at t+target_shift .. t+target_shift+horizon-1."""
    assert chunk_tick_span(100, 8, 1) == (100, 108)
    assert chunk_tick_span(100, 8, 3) == (100, 110)
    assert default_purge_ticks(8, 1) == 9
    assert default_purge_ticks(4, 2) == 6


def test_no_training_chunk_shares_a_tick_with_a_holdout_chunk():
    """The whole point of the feature."""
    chunks = [_seg_pool("clean-optimal", 600, "a"),
              _seg_pool("clean-optimal", 450, "b")]
    train, hold, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    assert out.n_holdout > 0 and out.n_train > 0
    assert _ticks_of(train) & _ticks_of(hold) == set()


def test_the_naive_start_index_rule_leaks_and_this_one_does_not():
    """The obvious implementation — "drop training chunks whose START index
    falls inside the holdout span" — leaks, because a chunk starting just
    before the span still reaches `horizon + target_shift - 1` ticks into
    it. Reproduced here so the disjointness test above is demonstrably doing
    work rather than passing vacuously."""
    chunks = [_seg_pool("clean-optimal", 600, "a")]
    train, hold, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    lo, hi = out.splits[0].span

    naive = [replace(chunks[0], samples=tuple(
        s for s in chunks[0].samples if not lo <= s.frame_idx <= hi))]
    assert _ticks_of(naive) & _ticks_of(hold) != set()      # leaks
    assert _ticks_of(train) & _ticks_of(hold) == set()      # ours does not


def test_purge_width_is_the_gap_between_the_two_sides():
    """purge=0 is still tick-disjoint (the rule is footprint-disjointness,
    not start-index), but it leaves training chunks flush against the span.
    The purge is the measurable margin between them."""
    chunks = [_seg_pool("clean-optimal", 600, "a")]
    gaps = {}
    for purge in (0, HORIZON + TARGET_SHIFT, 100):
        train, hold, _ = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT,
                                         purge_ticks=purge)
        assert _ticks_of(train) & _ticks_of(hold) == set()
        h = {t for _, t in _ticks_of(hold)}
        below = max((t for _, t in _ticks_of(train) if t < min(h)), default=None)
        gaps[purge] = min(h) - below - 1
    assert gaps[0] < gaps[HORIZON + TARGET_SHIFT] < gaps[100]
    assert gaps[HORIZON + TARGET_SHIFT] >= HORIZON + TARGET_SHIFT


def test_purge_removes_boundary_chunks():
    chunks = [_seg_pool("clean-optimal", 600, "a")]
    _, _, wide = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT,
                                 purge_ticks=200)
    _, _, narrow = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT,
                                   purge_ticks=0)
    assert wide.n_purged > narrow.n_purged
    assert narrow.n_purged >= 0 and wide.n_train < narrow.n_train
    # and the default already purges real chunks
    _, _, default = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    assert default.n_purged > 0


def test_clean_bad_is_not_eligible_by_default():
    """`clean-bad` runs are deliberate mistakes; holding part of one out
    would score 'did the model reproduce my mistakes'."""
    assert DEFAULT_SEGMENT_SECTIONS == ("clean-optimal",)
    chunks = [_seg_pool("clean-optimal", 400, "opt"),
              _seg_pool("clean-bad", 400, "bad")]
    train, hold, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    assert {ec.ref.name for ec in hold} == {"opt"}
    bad = next(ec for ec in train if ec.ref.name == "bad")
    assert len(bad.samples) == 400              # untouched
    assert next(s for s in out.splits if s.episode == "bad").eligible is False


def test_clean_bad_can_be_opted_in_explicitly():
    chunks = [_seg_pool("clean-bad", 400, "bad")]
    _, hold, _ = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT,
                                 sections=("clean-optimal", "clean-bad"))
    assert {ec.ref.name for ec in hold} == {"bad"}


def test_split_is_reproducible():
    chunks = [_seg_pool("clean-optimal", 517, "a")]
    runs = [segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
            for _ in range(3)]
    spans = {r[2].splits[0].span for r in runs}
    assert len(spans) == 1
    keys = {tuple(s.frame_idx for ec in r[0] for s in ec.samples) for r in runs}
    assert len(keys) == 1


def test_holdout_block_is_contiguous_and_centred():
    chunks = [_seg_pool("clean-optimal", 500, "a")]
    _, hold, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    idx = sorted(s.frame_idx for s in hold[0].samples)
    assert idx == list(range(idx[0], idx[-1] + STRIDE, STRIDE))   # contiguous
    ordered = [s.frame_idx for s in chunks[0].samples]
    before = ordered.index(idx[0])
    after = len(ordered) - 1 - ordered.index(idx[-1])
    assert abs(before - after) <= 1                               # centred
    assert out.splits[0].span == (idx[0], idx[-1] + HORIZON + TARGET_SHIFT - 1)


def test_position_start_and_end_move_the_block():
    chunks = [_seg_pool("clean-optimal", 500, "a")]
    spans = {}
    for pos in ("start", "middle", "end"):
        _, _, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT,
                                    position=pos)
        spans[pos] = out.splits[0].span
    assert spans["start"][0] < spans["middle"][0] < spans["end"][0]
    assert spans["start"][0] == 0


def test_requested_fraction_is_delivered():
    chunks = [_seg_pool("clean-optimal", 1000, "a")]
    _, hold, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    assert out.achieved
    assert len(hold[0].samples) == 200
    assert "ACHIEVED" in out.format()


def test_too_few_chunks_is_reported_not_silently_skipped():
    chunks = [_seg_pool("clean-optimal", 2, "tiny")]
    train, hold, out = segment_holdout(chunks, 0.1, HORIZON, TARGET_SHIFT)
    sp = out.splits[0]
    assert hold == [] and sp.n_holdout == 0 and "too few chunks" in sp.note
    assert len(train[0].samples) == 2
    assert not out.achieved


def test_segment_report_shows_span_and_purge_width():
    chunks = [_seg_pool("clean-optimal", 500, "a")]
    _, _, out = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    text = out.format()
    assert "span (ticks)" in text and "purged" in text
    assert f"purge {HORIZON + TARGET_SHIFT} ticks" in text
    assert "chunk footprint 9 ticks" in text


def test_segment_chunks_are_labelled_as_such_in_the_composition():
    chunks = [_seg_pool("clean-optimal", 500, "a")]
    _, hold, _ = segment_holdout(chunks, 0.2, HORIZON, TARGET_SHIFT)
    assert hold[0].ref.split == "segment" and hold[0].ref.role == "holdout"
    text = format_composition("HOLDOUT SET", hold)
    assert "segment" in text and "split" in text


def test_cli_segment_holdout_coexists_with_episode_holdout(cli, world, capsys):
    """Both mechanisms in play at once; the composition must show which
    chunks came from which."""
    root, plan = world
    rows = json.loads(plan.read_text())
    for r in rows:
        if r["run_hint"] in ("clean_a", "clean_c"):
            r["section"] = "clean-optimal"
    plan.write_text(json.dumps(rows))
    cli.main(_argv(world, "--sections", "clean-optimal", "clean-bad",
                   "--holdout", "clean_c", "--holdout-fraction", "0.2",
                   "--horizon", "4", "--stride", "1", "--target-shift", "1"))
    out = capsys.readouterr().out
    assert "segment holdout" in out
    assert "chunk footprint 5 ticks" in out and "purge 5 ticks" in out
    assert "span (ticks)" in out
    holdout_block = out.split("HOLDOUT SET")[1]
    assert "segment" in holdout_block and "episode" in holdout_block


def test_cli_requires_some_holdout(cli, world, monkeypatch):
    # Since 2026-09-10 an omitted --holdout falls back to the active stage's
    # declared holdout, so "nothing is held out" now means: no flag AND a stage
    # that declares none. The stage is stubbed - a test must never read the
    # real data/stages.json, whose holdout names are not in this fixture.
    class _Empty:
        name = "empty"
        holdout = ()
    monkeypatch.setattr(cli, "active_stage", lambda: "empty")
    monkeypatch.setattr(cli, "get_stage", lambda _name: _Empty)
    with pytest.raises(SystemExit, match="nothing is held out"):
        cli.main(_argv(world, "--sections", "clean-optimal"))


def test_a_stage_holdout_naming_a_missing_episode_refuses(cli, world, monkeypatch):
    # The failure mode a stage default could introduce: a holdout list that is
    # non-empty (so the guard above is satisfied) but names episodes that do
    # not exist. The selector must refuse rather than train with nothing held
    # out.
    class _Stale:
        name = "stale"
        holdout = ("episode_that_does_not_exist",)
    monkeypatch.setattr(cli, "active_stage", lambda: "stale")
    monkeypatch.setattr(cli, "get_stage", lambda _name: _Stale)
    with pytest.raises(SystemExit, match="no episode at"):
        cli.main(_argv(world, "--sections", "clean-optimal"))


def test_cli_refuses_when_no_eligible_episode_for_a_segment(cli, world):
    with pytest.raises(SystemExit, match="produced no holdout chunks"):
        cli.main(_argv(world, "--sections", "clean-bad",
                       "--holdout-fraction", "0.2", "--horizon", "4"))


def test_end_to_end_segment_split_is_recorded_in_the_checkpoint(
        cli, world, tmp_path, monkeypatch):
    root, plan = world
    rows = json.loads(plan.read_text())
    for r in rows:
        if r["run_hint"] in ("clean_a", "clean_c"):
            r["section"] = "clean-optimal"
    plan.write_text(json.dumps(rows))
    det_dir = tmp_path / "detections_gen5" / "v1"
    for name in ("clean_a", "clean_b", "clean_c"):
        _write_detections(det_dir, name, range(40))
    real = cli.HybridPolicy
    monkeypatch.setattr(cli, "HybridPolicy",
                        lambda **kw: real(pretrained=False, **kw))
    monkeypatch.setattr(cli, "detections_dir", lambda *a, **k: det_dir)
    out = tmp_path / "policy_seg.pt"
    cli.main(["--episodes-root", str(root), "--course-plan", str(plan),
              "--detections", "v1", "--sections", "clean-optimal", "clean-bad",
              "--holdout-fraction", "0.25", "--horizon", "4", "--stride", "1",
              "--epochs", "1", "--batch-size", "4", "--num-workers", "0",
              "--out", str(out)])
    import torch
    meta = torch.load(out, map_location="cpu", weights_only=False)["meta"]
    assert meta["holdout_fraction"] == 0.25
    assert meta["holdout_position"] == "middle"
    assert meta["purge_ticks"] == 5 and meta["chunk_footprint_ticks"] == 5
    assert meta["holdout_segment_sections"] == ["clean-optimal"]
    spans = {s["episode"]: s for s in meta["segment_spans"]}
    assert spans["clean_b"]["eligible"] is False          # clean-bad
    assert spans["clean_a"]["span"] is not None
    assert spans["clean_a"]["n_purged"] > 0
    assert all(e["split"] == "segment" for e in meta["holdout_episodes"])


# --- the trainer's defaults ARE the baseline architecture (2026-09-10) ------
# The three surviving policies were trained from an explicit 18-string
# `--columns` list with `--gate sliding`, so the defaults stayed the 14-column
# WITH_PASSAGE + `any` gate - older than every model worth comparing against.
# A run with the defaults changed the features and the gate at once.

_LIVE_BASELINE_COLUMNS = (
    "cur.uv.0", "cur.uv.1", "cur.present", "nxt.uv.0", "nxt.uv.1",
    "nxt.present", "telem.glide_speed", "telem.is_gliding", "telem.is_falling",
    "@facing_rate", "@facing_delta:0.50", "@cur.log_age", "@cur.last_size",
    "@cur.seen", "@cur.recency:0.30", "@nxt.recency:0.30", "@glide_decel",
    "@boost",
)


def test_default_spec_and_gate_are_the_live_baseline(cli):
    args = cli.build_parser().parse_args(["--detections", "x", "--dry-run"])
    assert args.spec == "LIVE_BASELINE"
    assert args.gate == "sliding"
    # Literal, not read from a checkpoint: the checkpoint may be retired, and
    # the column ORDER is load-bearing (the sliding gate indexes 14-15).
    assert tuple(cli.SPECS["LIVE_BASELINE"]) == _LIVE_BASELINE_COLUMNS
    assert cli.SPECS["LIVE_BASELINE"].index("@cur.recency:0.30") == 14


class _Stage:
    name = "fixture"
    holdout = ("held_a", "held_b")


def test_holdout_defaults_to_the_active_stage(cli):
    assert cli.resolve_holdout(None, None, stage_of=_Stage) == ["held_a", "held_b"]


def test_explicit_holdout_beats_the_stage(cli):
    assert cli.resolve_holdout(["mine"], None, stage_of=_Stage) == ["mine"]
    # an explicit empty --holdout means "none by episode", not "use the stage"
    assert cli.resolve_holdout([], None, stage_of=_Stage) == []


def test_a_fraction_only_run_is_never_widened_by_the_stage(cli):
    assert cli.resolve_holdout(None, 0.2, stage_of=_Stage) == []


# --- the join is on game_time, the frozen key (2026-09-10) ------------------
# docs/RECORDER_FREEZE.md section 1: `game_time` binds, never `seq`, which is
# 16-bit and wrapped mid-recording in 5 of 38 atlas episodes. A duplicated seq
# made the seq-keyed join refuse the whole file - correct, but it meant a long
# enough session could never be trained on.

def _gt_tick(seq, game_time):
    from types import SimpleNamespace
    telem = None if game_time is None else SimpleNamespace(game_time=game_time)
    return SimpleNamespace(seq=seq, telem=telem)


def _write_rows(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows))


def test_rows_carrying_game_time_join_on_it(tmp_path):
    p = tmp_path / "detections.jsonl"
    _write_rows(p, [{"seq": 5, "game_time": 100.008, "tag": "a"},
                    {"seq": 6, "game_time": 100.031, "tag": "b"}])
    rows = read_detection_rows(p)
    assert rows.join == "game_time"
    ticks = [_gt_tick(5, 100.008), _gt_tick(6, 100.031), _gt_tick(7, None)]
    got = align_detections(ticks, rows)
    assert [g and g["tag"] for g in got] == ["a", "b", None]


def test_a_wrapped_seq_no_longer_sinks_a_game_time_file(tmp_path):
    # The case the migration exists for: seq repeats after a wrap, game_time
    # does not. Under the seq join this file was refused outright.
    p = tmp_path / "detections.jsonl"
    _write_rows(p, [{"seq": 65535, "game_time": 1.000, "tag": "before"},
                    {"seq": 0, "game_time": 1.022, "tag": "wrap"},
                    {"seq": 65535, "game_time": 1500.000, "tag": "much later"}])
    rows = read_detection_rows(p)            # must not raise
    got = align_detections([_gt_tick(65535, 1500.000)], rows)
    assert got[0]["tag"] == "much later"     # joined by time, not by counter


def test_a_duplicate_game_time_is_refused(tmp_path):
    p = tmp_path / "detections.jsonl"
    _write_rows(p, [{"seq": 1, "game_time": 7.0}, {"seq": 2, "game_time": 7.0}])
    with pytest.raises(ValueError, match="duplicate detection game_time"):
        read_detection_rows(p)


def test_a_set_without_game_time_still_joins_on_seq(tmp_path):
    p = tmp_path / "detections.jsonl"
    _write_rows(p, [{"seq": 5, "tag": "a"}])
    rows = read_detection_rows(p)
    assert rows.join == "seq"
    assert align_detections([_gt_tick(5, 9.9)], rows)[0]["tag"] == "a"
