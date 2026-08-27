"""Selecting the YOLO and head checkpoints a v2 decision runs on
(2026-08-26).

Two detector generations exist in `hybrid` as of tonight, and the second
measured essentially flat (38.9% -> 38.1% current-ring over 4115 held-out
frames). Answering "is it actually better" means putting both on the same
frame - so the timeline's `decision` and `showcase` panels have to be able
to hold different ones.

**The property this file exists for is that they cannot disagree.** The
showcase draws the boxes and patch grids; the decision panel reports the
`current`/`next` verdict. Until 2026-08-26 those were built by two separate
copies of the same construction, and the showcase's copy ignored the
configured weights entirely - it always loaded `yolo/yolo_2class.pt` +
`heads/dino_head_{cls}.pt`. So the overlay could show one detector's
candidates while the verdict came from another, with nothing on screen
saying so: a comparison feature that silently compared a model with itself.

No GPU here. Every test intercepts construction at the `YoloRingDetector` /
`load_head` boundary and asserts on the PATHS reaching it, which is the
thing that was wrong - loading real weights would prove much less and cost
a CUDA context the user may be flying on.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from mountnav.viewer import detector_config as dc
from mountnav.viewer import weights as W
from mountnav.viewer.detector_config import (
    build_detector, build_perceiver, config_label, config_models, v2_select_params,
)


@pytest.fixture
def stage(tmp_path, monkeypatch):
    root = tmp_path / "models" / "hybrid"
    monkeypatch.setattr(W, "stage_dir", lambda _k, st: tmp_path / "models" / st)
    for name in ("yolo/yolo_2class.pt", "yolo/yolo_2class_lab2.pt",
                 "heads/dino_head_current.pt", "heads/dino_head_next.pt",
                 "heads_lab2/dino_head_current.pt", "heads_lab2/dino_head_next.pt"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(name.encode())
    return root


@pytest.fixture
def loaded(monkeypatch):
    """Records every checkpoint path construction actually reaches for."""
    seen: dict[str, list] = {"yolo": [], "heads": []}

    class FakeYolo:
        def __init__(self, path, **_kw) -> None:
            seen["yolo"].append(Path(path))

    #: `Observer` requires every head to share ONE backbone instance - a
    #: real constraint (one forward pass serves them all), and the reason a
    #: mixed pairing works at all: both head sets sit on the same frozen
    #: DINOv2. The fakes share it too, so the check passes for the right
    #: reason rather than being bypassed.
    backbone = object()

    class FakeHead:
        model = backbone
        grid_target = 24

        def __init__(self, path) -> None:
            self.path = path

    def _load(path):
        seen["heads"].append(Path(path))
        return Path(path)

    monkeypatch.setattr(dc, "YoloRingDetector", FakeYolo)
    monkeypatch.setattr(dc, "load_head", _load)
    monkeypatch.setattr(dc, "TrainedHeadDetector", lambda head, **_kw: FakeHead(head))
    return seen


def _cfg(yolo: str, heads: str) -> dict:
    return {"kind": "v2", "stage": "hybrid", "yolo_ref": yolo, "heads_ref": heads}


# --- the guarantee -----------------------------------------------------------

def test_the_decision_and_the_showcase_load_the_same_checkpoints(stage, loaded,
                                                                 monkeypatch):
    """The regression. Both consumers go through `build_perceiver`, so there
    is no second place for them to drift apart."""
    cfg = _cfg("yolo/yolo_2class_lab2.pt", "heads_lab2/dino_head_{cls}.pt")

    build_perceiver(cfg)                       # what the showcase calls
    showcase = (list(loaded["yolo"]), list(loaded["heads"]))
    loaded["yolo"].clear()
    loaded["heads"].clear()

    build_detector(cfg)                        # what the decision panel calls
    decision = (list(loaded["yolo"]), list(loaded["heads"]))

    assert showcase == decision
    assert showcase[0] == [stage / "yolo" / "yolo_2class_lab2.pt"]
    assert showcase[1] == [stage / "heads_lab2" / "dino_head_current.pt",
                           stage / "heads_lab2" / "dino_head_next.pt"]


def test_the_decision_path_is_the_shared_builder_not_a_copy(stage, monkeypatch):
    """Structural, not behavioural: `build_detector`'s v2 branch must
    delegate. A second construction that happened to agree today is exactly
    what drifted before."""
    calls = []
    monkeypatch.setattr(dc, "build_perceiver",
                        lambda config: calls.append(config) or object())
    monkeypatch.setattr("mountnav.perception_v2.compat.PerceiverDetector",
                        lambda perceiver, cls="current": ("wrapped", cls))
    cfg = _cfg("yolo/yolo_2class.pt", "heads/dino_head_{cls}.pt")
    assert build_detector(cfg) == ("wrapped", "current")
    assert calls == [cfg]


def test_the_showcase_actually_follows_its_own_selection(stage, loaded):
    """What the deleted copy got wrong: it hardcoded the operating point, so
    selecting lab2 in the showcase panel changed nothing on screen."""
    build_perceiver(_cfg("yolo/yolo_2class_lab2.pt", "heads_lab2/dino_head_{cls}.pt"))
    assert loaded["yolo"] == [stage / "yolo" / "yolo_2class_lab2.pt"]
    assert all("lab2" in str(p) for p in loaded["heads"])


# --- the two halves are independent ------------------------------------------

def test_a_mixed_pairing_is_buildable(stage, loaded):
    """New detector, old heads - the pairing that isolates which half of a
    retrain moved. Coupling them into one "generation" dropdown would make
    this unreachable."""
    build_perceiver(_cfg("yolo/yolo_2class_lab2.pt", "heads/dino_head_{cls}.pt"))
    assert loaded["yolo"] == [stage / "yolo" / "yolo_2class_lab2.pt"]
    assert loaded["heads"] == [stage / "heads" / "dino_head_current.pt",
                               stage / "heads" / "dino_head_next.pt"]


def test_an_unset_selection_falls_back_to_the_operating_point(stage, loaded):
    build_perceiver({"kind": "v2", "stage": "hybrid"})
    assert loaded["yolo"] == [stage / "yolo" / "yolo_2class.pt"]
    assert loaded["heads"] == [stage / "heads" / "dino_head_current.pt",
                               stage / "heads" / "dino_head_next.pt"]


def test_a_head_class_that_was_never_trained_is_skipped_not_fatal(stage, loaded):
    (stage / "heads_lab2" / "dino_head_next.pt").unlink()
    build_perceiver(_cfg("yolo/yolo_2class.pt", "heads_lab2/dino_head_{cls}.pt"))
    assert loaded["heads"] == [stage / "heads_lab2" / "dino_head_current.pt"]


def test_explicit_paths_still_win_over_refs(stage, loaded):
    """The pre-ref config shape (`weights_path` / `head_<cls>_path`) predates
    this round and is still what other call sites build, so it keeps
    winning - per class, with any class it does not name still coming from
    the selected set. Same precedence the previous `build_detector` had."""
    build_perceiver({"kind": "v2", "stage": "hybrid",
                     "weights_path": stage / "yolo" / "yolo_2class_lab2.pt",
                     "head_current_path": stage / "heads_lab2" / "dino_head_current.pt",
                     "yolo_ref": "yolo/yolo_2class.pt",
                     "heads_ref": "heads/dino_head_{cls}.pt"})
    assert loaded["yolo"] == [stage / "yolo" / "yolo_2class_lab2.pt"]
    assert loaded["heads"] == [stage / "heads_lab2" / "dino_head_current.pt",
                               stage / "heads" / "dino_head_next.pt"]


# --- the floors stay paired with the score they were derived at --------------

def test_the_v2_defaults_are_the_emitted_operating_point():
    """An admission floor is only valid for the `patch_min_score` it was
    derived at - the floor thresholds a MASS, and the mass is a sum over
    cells above that score. The 0.84/0.44 that once stood in this panel were
    derived against a different score, and that exact pairing was measured
    to collapse `current` hit rate 86.9% -> 45.2%.

    These five values are what the emitted variant directory
    `density_lb050_p098_pk050_cur020_nex040` spells out, so a decision shown
    in the timeline is the same rule the cached detections were emitted
    under."""
    params = v2_select_params({"kind": "v2"})
    assert params.mass == "density"                    # density
    assert params.label_bonus == 0.05                  # lb050
    assert params.patch_min_score == 0.98              # p098
    assert params.peak_frac == 0.5                     # pk050
    assert params.min_mass == (("current", 0.20), ("next", 0.40))   # cur020 nex040


def test_the_panels_floors_override_the_defaults_but_nothing_else():
    params = v2_select_params({"kind": "v2", "label_bonus": 0.0,
                               "min_mass": (("current", 0.5), ("next", 0.5))})
    assert params.min_mass == (("current", 0.5), ("next", 0.5))
    assert params.label_bonus == 0.0
    assert params.patch_min_score == 0.98              # still the derived pair


# --- saying which models are in force ----------------------------------------

def test_the_label_names_the_models_because_the_kind_cannot(stage):
    """Two generations both render as the kind `"v2"`. A status line saying
    only the kind cannot tell a comparison's halves apart - which is the
    same lesson the emitted variants' identity hole taught."""
    old = config_models(_cfg("yolo/yolo_2class.pt", "heads/dino_head_{cls}.pt"))
    new = config_models(_cfg("yolo/yolo_2class_lab2.pt", "heads_lab2/dino_head_{cls}.pt"))
    assert old != new
    assert old.startswith("yolo_2class[") and "heads[" in old
    assert new.startswith("yolo_2class_lab2[") and "heads_lab2[" in new
    assert config_label(_cfg("yolo/yolo_2class.pt",
                             "heads/dino_head_{cls}.pt")).startswith("v2  ")


def test_the_label_shows_which_half_of_a_mixed_pairing_is_which(stage):
    mixed = config_models(_cfg("yolo/yolo_2class_lab2.pt", "heads/dino_head_{cls}.pt"))
    assert "yolo_2class_lab2[" in mixed and "heads[" in mixed
    assert "heads_lab2" not in mixed


def test_a_non_v2_config_still_names_its_weights(stage):
    assert config_models({"kind": "yolo",
                          "weights_path": stage / "yolo" / "yolo_2class.pt"}) \
        == "yolo_2class.pt"
    assert config_models({"kind": "none"}) == ""


def test_the_fingerprint_travels_with_the_config(stage):
    """Read from what `get_config()` resolved, not re-hashed later - so the
    string describes the bytes that were loaded even if the checkpoint is
    retrained in place afterwards."""
    cfg = {**_cfg("yolo/yolo_2class.pt", "heads/dino_head_{cls}.pt"),
           "yolo_fingerprint": "deadbeef", "heads_fingerprint": "cafe0000"}
    models = config_models(cfg)
    assert "deadbeef" in models and "cafe0000" in models


# --- the panel ---------------------------------------------------------------

tk = pytest.importorskip("tkinter")


# `root` - a withdrawn top-level window, one per test - comes from
# `tests/conftest.py`, which shares one Tcl interpreter across the session
# and honours `MOUNTNAV_NO_GUI_TESTS`.


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    """A tmp preferences file wired in where the panel imported it - never
    `PREFS_PATH`, and never the real `data/label_view_prefs.json`."""
    import json
    path = tmp_path / "prefs.json"

    def _load(*_a, **_k) -> dict:
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return {}

    monkeypatch.setattr(dc, "load_prefs", _load)
    monkeypatch.setattr(dc, "save_prefs",
                        lambda values, *_a, **_k: path.write_text(
                            json.dumps({**_load(), **values})))
    return _load


def _panel(root, prefs_key: str = ""):
    panel = dc.DetectorConfigPanel(root, stage="hybrid", prefs_key=prefs_key)
    panel.kind_var.set("v2")
    return panel


def test_the_panel_offers_both_generations_on_two_independent_boxes(root, stage,
                                                                    prefs):
    panel = _panel(root)
    assert panel.v2_yolo_var.get() == "yolo/yolo_2class.pt"
    assert panel.v2_heads_var.get() == "heads/dino_head_{cls}.pt"
    # and the other generation is reachable in each, separately
    panel.v2_yolo_var.set("yolo/yolo_2class_lab2.pt")
    config = panel.get_config()
    assert config["yolo_ref"] == "yolo/yolo_2class_lab2.pt"
    assert config["heads_ref"] == "heads/dino_head_{cls}.pt"


def test_the_panel_reports_the_fingerprints_it_resolved(root, stage, prefs):
    panel = _panel(root)
    config = panel.get_config()
    assert len(config["yolo_fingerprint"]) == 8
    assert "+" in config["heads_fingerprint"]        # one md5 per class
    panel._render_v2_notes()
    assert config["yolo_fingerprint"] in panel._v2_yolo_note.cget("text")
    assert config["heads_fingerprint"] in panel._v2_heads_note.cget("text")


def test_a_missing_checkpoint_is_refused_by_name(root, stage, prefs):
    """Named here rather than as a torch failure four frames later in a
    worker thread."""
    panel = _panel(root)
    panel.v2_yolo_var.set("yolo/never_trained.pt")
    with pytest.raises(ValueError, match="yolo weights.*never_trained"):
        panel.get_config()
    panel.v2_yolo_var.set("yolo/yolo_2class.pt")
    panel.v2_heads_var.set("heads_gone/dino_head_{cls}.pt")
    with pytest.raises(ValueError, match="head set"):
        panel.get_config()


def test_a_missing_selection_is_shown_in_red_before_it_is_applied(root, stage,
                                                                  prefs):
    panel = _panel(root)
    panel.v2_yolo_var.set("yolo/never_trained.pt")
    panel._render_v2_notes()
    assert "MISSING" in panel._v2_yolo_note.cget("text")
    assert panel._v2_yolo_note.cget("fg") == dc._FAIL


def test_the_annotations_on_a_combobox_entry_are_not_part_of_the_ref(stage):
    """`WeightsId.label` appends "(missing)" and a class list for the reader;
    a hand-typed ref must pass through untouched."""
    assert dc.ref_of_label("yolo/x.pt   (missing)") == "yolo/x.pt"
    assert dc.ref_of_label("heads/dino_head_{cls}_solo.pt   [current]") == \
        "heads/dino_head_{cls}_solo.pt"
    assert dc.ref_of_label("heads_lab2/dino_head_{cls}.pt") == \
        "heads_lab2/dino_head_{cls}.pt"
    assert dc.ref_of_label("") == ""


def test_each_panel_role_remembers_its_own_selection(root, stage, prefs):
    """Three panels exist per timeline screen and hold different detectors
    on purpose - that is what a comparison IS - so one shared key would make
    the last Apply overwrite the others."""
    decision = _panel(root, "decision")
    showcase = _panel(root, "showcase")
    decision.v2_yolo_var.set("yolo/yolo_2class.pt")
    showcase.v2_yolo_var.set("yolo/yolo_2class_lab2.pt")
    showcase.v2_heads_var.set("heads_lab2/dino_head_{cls}.pt")
    decision.remember()
    showcase.remember()

    again_decision = dc.DetectorConfigPanel(root, stage="hybrid", prefs_key="decision")
    again_showcase = dc.DetectorConfigPanel(root, stage="hybrid", prefs_key="showcase")
    assert again_decision.v2_yolo_var.get() == "yolo/yolo_2class.pt"
    assert again_showcase.v2_yolo_var.get() == "yolo/yolo_2class_lab2.pt"
    assert again_showcase.v2_heads_var.get() == "heads_lab2/dino_head_{cls}.pt"
    assert again_showcase.kind_var.get() == "v2"


def test_a_panel_with_no_role_remembers_nothing(root, stage, prefs):
    panel = _panel(root)
    panel.v2_yolo_var.set("yolo/yolo_2class_lab2.pt")
    panel.remember()
    assert prefs() == {}


def test_the_thresholds_are_not_remembered(root, stage, prefs):
    """The floors are derived values with a measured pairing behind them; a
    remembered override is how a stale threshold outlives the session that
    justified it."""
    panel = _panel(root, "decision")
    panel.v2_min_cur_var.set("0.84")
    panel.remember()
    stored = prefs()[dc._PREFS_ROOT]["decision"]
    assert set(stored) == {"kind", "yolo_ref", "heads_ref"}
    assert dc.DetectorConfigPanel(root, stage="hybrid",
                                  prefs_key="decision").v2_min_cur_var.get() == "0.20"


def test_the_v2_notes_live_inside_the_v2_fields(root, stage, prefs):
    """They are children of the v2 field frame, so switching detector kind
    hides them along with it. Parented to the PANEL, as they were first
    written, they would have stayed on screen under hsv/dino/yolo too,
    naming v2 checkpoints that nothing was using.

    Checked by widget parent and geometry manager rather than
    `winfo_ismapped`: the root here is withdrawn, so nothing is mapped."""
    panel = dc.DetectorConfigPanel(root, stage="hybrid")
    panel.frame.pack()
    v2_path = str(panel._v2_frame)
    assert str(panel._v2_yolo_note).startswith(v2_path + ".")
    assert str(panel._v2_heads_note).startswith(v2_path + ".")

    panel.kind_var.set("yolo")
    panel._show_fields()
    assert panel._v2_frame.winfo_manager() == ""          # unpacked with its kind
    panel.kind_var.set("v2")
    panel._show_fields()
    assert panel._v2_frame.winfo_manager() == "pack"


def test_restoring_a_remembered_kind_does_not_load_anything(root, stage, prefs,
                                                            monkeypatch):
    """Opt-in survives persistence. A remembered `kind` pre-selects the
    dropdown; it must not construct a detector, because this screen gets
    opened while the GPU is holding a training run or a live flight."""
    built = []
    monkeypatch.setattr(dc, "build_perceiver", lambda cfg: built.append(cfg))
    monkeypatch.setattr(dc, "YoloRingDetector",
                        lambda *_a, **_k: pytest.fail("constructed a detector"))
    panel = _panel(root, "decision")
    panel.remember()
    again = dc.DetectorConfigPanel(root, stage="hybrid", prefs_key="decision")
    assert again.kind_var.get() == "v2" and built == []


def test_the_timeline_has_no_second_v2_construction(stage):
    """A source-level guard, deliberately. The bug was not that the two
    constructions disagreed on some input - it was that a SECOND one
    existed, drifted, and nothing pointed at it. Behavioural tests of
    `build_perceiver` cannot catch a copy reappearing beside it."""
    from mountnav.viewer import timeline_screen
    src = Path(timeline_screen.__file__).read_text()
    assert "build_perceiver(config)" in src
    # the hardcoded operating point the deleted copy loaded unconditionally
    assert 'model_path("yolo/yolo_2class.pt"' not in src
    assert 'model_path(f"heads/dino_head_{c}.pt"' not in src
    # and it must not rebuild a Perceiver of its own
    assert "Perceiver(" not in src.replace("build_perceiver(", "")
