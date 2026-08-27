"""Stage path resolution (2026-08-23).

`default_model` is what the UI shows, so a stale answer here reads to the
user as "the model I just trained is missing" - which is exactly what
happened to the topk3 policies before the glob was added."""
from __future__ import annotations

import json

import pytest

from mountnav import stages


@pytest.fixture
def stage_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(stages, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(stages, "STAGES_FILE", tmp_path / "stages.json")
    (tmp_path / "stages.json").write_text(json.dumps({
        "active": "hybrid",
        "stages": [{"name": "mvp", "status": "archived", "holdout": ["run5"]},
                   {"name": "hybrid", "status": "active", "holdout": ["run4"]}]}))
    for kind in ("labels", "models", "policy_cache"):
        for stage in ("mvp", "hybrid"):
            (tmp_path / kind / stage).mkdir(parents=True)
    for stage in ("mvp", "hybrid"):
        for sub in stages.KIND_DIRS.values():
            (tmp_path / "models" / stage / sub).mkdir(parents=True)
    return tmp_path


def _touch(path, mtime=None):
    path.write_bytes(b"x")
    if mtime is not None:
        import os
        os.utime(path, (mtime, mtime))


def test_policy_resolves_to_the_newest_checkpoint(stage_tree):
    d = stage_tree / "models" / "mvp" / "policies"
    _touch(d / "policy_old.pt", mtime=1_000)
    _touch(d / "policy_new.pt", mtime=2_000)
    assert stages.default_model("policy", "mvp").name == "policy_new.pt"


def test_a_newly_trained_policy_is_found_without_updating_any_list(stage_tree):
    """The actual bug: a hardcoded candidate list goes stale the moment a
    new experiment is trained."""
    d = stage_tree / "models" / "mvp" / "policies"
    _touch(d / "policy_hybrid_h8_clean.pt", mtime=1_000)
    assert stages.default_model("policy", "mvp").name == "policy_hybrid_h8_clean.pt"
    _touch(d / "policy_vector_h8_clean_topk3.pt", mtime=2_000)
    assert stages.default_model("policy", "mvp").name == "policy_vector_h8_clean_topk3.pt"


def test_detector_kinds_keep_their_semantic_ordering(stage_tree):
    """A two-class head beats a single-class one regardless of mtime."""
    d = stage_tree / "models" / "hybrid" / "heads"
    _touch(d / "dino_mlp_full.pt", mtime=2_000)
    _touch(d / "dino_head_current.pt", mtime=1_000)
    assert stages.default_model("head", "hybrid").name == "dino_head_current.pt"


def test_no_cross_stage_fallback(stage_tree):
    """A model in another stage must never be resolved - that silent
    fallback is what made provenance unanswerable in the first place."""
    _touch(stage_tree / "models" / "mvp" / "policies" / "policy_only_in_mvp.pt")
    resolved = stages.default_model("policy", "hybrid")
    assert "hybrid" in resolved.parts
    assert "mvp" not in resolved.parts
    assert not resolved.exists()


def test_missing_everything_still_returns_a_readable_path(stage_tree):
    resolved = stages.default_model("yolo", "hybrid")
    assert resolved.name == "yolo_2class.pt" and not resolved.exists()


def test_active_stage_round_trips(stage_tree):
    # `path` is an explicit argument, NOT the monkeypatched module constant:
    # default arguments bind at definition time, so patching
    # `stages.STAGES_FILE` does not reach them - and a test that forgets
    # this writes to the real data/stages.json, changing which stage the
    # user's UI opens on. Found exactly that way.
    path = stages.DATA_ROOT / "stages.json"
    assert stages.active_stage(path) == "hybrid"
    stages.set_active_stage("mvp", path)
    assert stages.active_stage(path) == "mvp"


def test_unknown_stage_is_rejected(stage_tree):
    with pytest.raises(ValueError, match="unknown stage"):
        stages.set_active_stage("nope", stages.DATA_ROOT / "stages.json")


# --- kind subdirectories (2026-08-23) --------------------------------------

def test_model_path_routes_by_filename_prefix(stage_tree):
    assert stages.model_path("policy_x.pt", "mvp").parent.name == "policies"
    assert stages.model_path("yolo_x.pt", "mvp").parent.name == "yolo"
    assert stages.model_path("dino_head_current.pt", "mvp").parent.name == "heads"


def test_a_file_left_at_the_old_flat_path_still_wins(stage_tree):
    """A stage that has not been migrated must keep working."""
    flat = stage_tree / "models" / "mvp" / "yolo_legacy.pt"
    _touch(flat)
    assert stages.model_path("yolo_legacy.pt", "mvp") == flat


def test_unrecognised_filenames_stay_at_the_stage_root(stage_tree):
    assert stages.model_path("mystery.pt", "mvp").parent.name == "mvp"


def test_a_checkpoint_is_found_where_it_actually_is_not_where_its_name_implies(
        stage_tree):
    """The perception_v2 checkpoints are named `v2_*`, which `_PREFIX_KIND`
    knows nothing about - so they resolved to a stage-root path that does not
    exist and the live-control UI reported every one of them as missing."""
    _touch(stage_tree / "models" / "hybrid" / "policies" / "v2_pass_slide_mid.pt")
    resolved = stages.model_path("v2_pass_slide_mid.pt", "hybrid")
    assert resolved.parent.name == "policies" and resolved.exists()
    assert stages.model_from_ref("v2_pass_slide_mid", "hybrid").is_file()


def test_a_policy_is_the_newest_file_in_policies_whatever_it_is_called(stage_tree):
    """Same failure the topk3 pair had: a name pattern that goes stale the
    moment a naming convention changes."""
    d = stage_tree / "models" / "hybrid" / "policies"
    _touch(d / "policy_old.pt", mtime=1_000)
    _touch(d / "v2_new.pt", mtime=2_000)
    assert stages.default_model("policy", "hybrid").name == "v2_new.pt"


def test_the_flat_root_still_matches_by_prefix_only(stage_tree):
    """An un-migrated stage keeps yolo/dino checkpoints beside its policies,
    so a bare `*.pt` there would answer with a detector."""
    root = stage_tree / "models" / "mvp"
    _touch(root / "policy_flat.pt", mtime=1_000)
    _touch(root / "yolo_nano_full.pt", mtime=2_000)
    assert stages.default_model("policy", "mvp").name == "policy_flat.pt"


def test_default_model_finds_checkpoints_in_either_location(stage_tree):
    _touch(stage_tree / "models" / "mvp" / "policy_flat.pt", mtime=1_000)
    assert stages.default_model("policy", "mvp").name == "policy_flat.pt"
    _touch(stage_tree / "models" / "mvp" / "policies" / "policy_nested.pt", mtime=2_000)
    assert stages.default_model("policy", "mvp").name == "policy_nested.pt"


def test_kind_dir_points_at_the_browse_location(stage_tree):
    assert stages.kind_dir("policy", "hybrid").name == "policies"
    assert stages.kind_dir("head", "hybrid").name == "heads"


# --- the default stage IS data/stages.json's `active` (2026-08-27) ----------
#
# The regression: `DEFAULT_STAGE` was a hardcoded `"mvp"` while `stages.json`
# had declared `hybrid` active for generations. Every `... or DEFAULT_STAGE`
# call site therefore reached into the archived stage, and a gen5 policy that
# recorded no stage of its own went looking for its detection set under
# `data/detections/mvp/<variant>/meta.json` — which does not exist — and
# blocked a flight. These pin the two halves: the default follows the file,
# and there is still an answer when the file cannot be read.

def test_the_default_stage_is_whatever_stages_json_declares_active(stage_tree):
    """Fails if anyone reintroduces a hardcoded literal as the default."""
    path = stage_tree / "stages.json"
    declared = json.loads(path.read_text())["active"]
    assert declared == "hybrid"
    assert stages.default_stage() == declared
    stages.set_active_stage("mvp", path)
    assert stages.default_stage() == "mvp"       # follows the file, per call


def test_every_unnamed_stage_default_resolves_to_the_active_stage(stage_tree):
    """The signatures that take `stage=None`. A default argument bound at
    import (`stage: str = DEFAULT_STAGE`) is what made this wrong; each of
    these has to resolve at call time instead."""
    (stage_tree / "labels" / "gen9").mkdir(parents=True)
    (stage_tree / "models" / "gen9" / "policies").mkdir(parents=True)
    (stage_tree / "policy_cache" / "gen9").mkdir(parents=True)
    (stage_tree / "stages.json").write_text(json.dumps({
        "active": "gen9",
        "stages": [{"name": "mvp", "status": "archived"},
                   {"name": "gen9", "status": "active"}]}))
    assert stages.default_stage() == "gen9"
    for path in (stages.stage_dir("models"), stages.labels_path(),
                 stages.cache_path("run1"), stages.kind_dir("policy"),
                 stages.model_path("policy_x.pt"),
                 stages.default_model("policy")):
        assert "gen9" in path.parts, path
        assert "mvp" not in path.parts, path


def test_a_missing_stages_file_still_answers(stage_tree):
    (stage_tree / "stages.json").unlink()
    assert stages.default_stage() == stages.FALLBACK_STAGE
    assert stages.stage_names() == [stages.FALLBACK_STAGE]
    assert stages.stage_dir("models").name == stages.FALLBACK_STAGE


def test_a_malformed_stages_file_still_answers(stage_tree):
    (stage_tree / "stages.json").write_text("{not json at all")
    assert stages.default_stage() == stages.FALLBACK_STAGE
    assert stages.load_stages()[0].name == stages.FALLBACK_STAGE


def test_a_stages_file_missing_its_stages_list_still_answers(stage_tree):
    (stage_tree / "stages.json").write_text(json.dumps({"active": "hybrid"}))
    assert stages.load_stages()[0].name == stages.FALLBACK_STAGE
    # `active` names a stage that is not declared anywhere -> the fallback,
    # never the unvalidated name.
    assert stages.default_stage() == stages.FALLBACK_STAGE


def test_active_naming_an_undeclared_stage_falls_back(stage_tree):
    (stage_tree / "stages.json").write_text(json.dumps({
        "active": "typo_stage",
        "stages": [{"name": "mvp", "status": "archived"},
                   {"name": "hybrid", "status": "active"}]}))
    assert stages.default_stage() == stages.FALLBACK_STAGE


def test_the_repos_own_default_agrees_with_its_declared_active_stage():
    """No monkeypatching: the real `data/stages.json`, read the way every
    tool reads it. This is the check that would have caught the mvp/hybrid
    disagreement the day it appeared."""
    if not stages.STAGES_FILE.exists():        # fresh checkout, no data/
        pytest.skip(f"no {stages.STAGES_FILE}")
    declared = json.loads(stages.STAGES_FILE.read_text())["active"]
    assert stages.default_stage() == declared
    assert stages.stage_dir("models").name == declared
