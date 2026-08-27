"""Filtered label re-review (2026-08-23).

The composition rule is the part worth pinning: frame-level conditions
(section, episode) AND box-level ones (class, occlusion, traversability,
edge), where a frame matches if ANY ONE of its boxes satisfies all the
box-level conditions."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mountnav.viewer.label_filter import (
    NONE_CLASS, LabelFilter, matching_frames, near_edge,
)

SECTIONS = {"run6": "dirty", "run1": "optimal", "run21": "clean"}


@pytest.fixture
def labels(tmp_path):
    """Three labelled frames plus a negative, with manifests so the edge
    test can find frame dimensions."""
    for name in ("run6", "run1", "run21"):
        d = tmp_path / name
        d.mkdir()
        (d / "manifest.json").write_text(json.dumps({"frame_shape": [1072, 1920, 3]}))
    return [
        {"episode": str(tmp_path / "run6"), "frame_idx": 1, "boxes": [
            {"bbox": [-0.2, -0.2, 0.2, 0.2], "cls": "current",
             "occlusion": "self", "traversable": "open"},
            {"bbox": [0.5, 0.5, 0.6, 0.6], "cls": "next", "occlusion": "solid"}]},
        {"episode": str(tmp_path / "run1"), "frame_idx": 2, "boxes": [
            {"bbox": [-0.1, -0.1, 0.1, 0.1], "cls": "current",
             "occlusion": "solid", "traversable": "partial"}]},
        {"episode": str(tmp_path / "run21"), "frame_idx": 3, "boxes": [
            {"bbox": [-0.999, -0.5, -0.8, 0.5], "cls": "current",
             "occlusion": "clear", "traversable": "open"}]},
        {"episode": str(tmp_path / "run6"), "frame_idx": 4, "boxes": []},
    ]


def _names(result):
    return sorted((Path(p).name, i) for p, i in result)


def test_default_filter_matches_every_labelled_frame(labels):
    # negatives need to be asked for explicitly
    assert len(matching_frames(labels, LabelFilter())) == 3


def test_occlusion_filter_finds_frames_containing_such_a_box(labels):
    """The real first use: pull up every `self` box to re-check it."""
    got = matching_frames(labels, LabelFilter(occlusions=frozenset({"self"})))
    assert _names(got) == [("run6", 1)]


def test_a_frame_matches_if_any_one_box_does_not_all_of_them(labels):
    """run6/1 has a `self` current AND a `solid` next - it matches both."""
    assert _names(matching_frames(labels, LabelFilter(occlusions=frozenset({"solid"})))) \
        == [("run1", 2), ("run6", 1)]


def test_traversability_filter(labels):
    got = matching_frames(labels, LabelFilter(traversabilities=frozenset({"partial"})))
    assert _names(got) == [("run1", 2)]


def test_class_filter_ignores_boxes_of_other_classes(labels):
    got = matching_frames(labels, LabelFilter(classes=frozenset({"next"})))
    assert _names(got) == [("run6", 1)]


def test_section_filter_is_frame_level(labels):
    got = matching_frames(labels, LabelFilter(sections=frozenset({"clean"})), SECTIONS)
    assert _names(got) == [("run21", 3)]


def test_episode_substring_filter(labels):
    assert _names(matching_frames(labels, LabelFilter(episode_contains="run6"))) \
        == [("run6", 1)]


def test_edge_filter_uses_pixel_margins_per_axis(labels):
    near = matching_frames(labels, LabelFilter(edge="near"))
    assert _names(near) == [("run21", 3)]
    far = matching_frames(labels, LabelFilter(edge="far"))
    assert ("run21", 3) not in _names(far)


def test_negatives_only_appear_when_asked_for(labels):
    assert _names(matching_frames(labels, LabelFilter(classes=frozenset({NONE_CLASS})))) \
        == [("run6", 4)]


def test_negatives_never_satisfy_a_box_level_condition(labels):
    """A negative has no boxes, so combining it with an occlusion filter
    must not smuggle it in."""
    got = matching_frames(labels, LabelFilter(classes=frozenset({NONE_CLASS}),
                                              occlusions=frozenset({"self"})))
    assert ("run6", 4) not in _names(got)


def test_conditions_compose(labels):
    got = matching_frames(labels, LabelFilter(occlusions=frozenset({"solid"}),
                                              classes=frozenset({"next"})))
    assert _names(got) == [("run6", 1)]        # the solid box that is also `next`
    got = matching_frames(labels, LabelFilter(occlusions=frozenset({"solid"}),
                                              classes=frozenset({"current"})))
    assert _names(got) == [("run1", 2)]


def test_near_edge_is_asymmetric_in_uv():
    """20px is 0.021 in u but 0.037 in v at 1920x1072 - applying one uv
    constant would make the flag mean different things per axis."""
    assert near_edge([-0.99, 0.0, -0.5, 0.1], 1920, 1072)
    assert not near_edge([-0.9, 0.0, -0.5, 0.1], 1920, 1072)
    assert near_edge([0.0, -0.97, 0.1, -0.5], 1920, 1072)
    assert not near_edge([0.0, -0.9, 0.1, -0.5], 1920, 1072)


def test_skipped_frames_are_only_found_when_asked_for(labels, tmp_path):
    from mountnav.viewer.label_filter import SKIP_CLASS
    labels = labels + [{"episode": str(tmp_path / "run6"), "frame_idx": 9, "skip": "deferred",
                        "boxes": []}]
    assert ("run6", 9) not in _names(matching_frames(labels, LabelFilter()))
    got = matching_frames(labels, LabelFilter(classes=frozenset({SKIP_CLASS})))
    assert _names(got) == [("run6", 9)]


def test_a_skip_never_satisfies_a_content_filter(labels, tmp_path):
    """A skip has no boxes; combining it with an occlusion filter must not
    smuggle it in as if it were data."""
    from mountnav.viewer.label_filter import SKIP_CLASS
    labels = labels + [{"episode": str(tmp_path / "run6"), "frame_idx": 9, "skip": "deferred",
                        "boxes": []}]
    got = matching_frames(labels, LabelFilter(classes=frozenset({SKIP_CLASS}),
                                              occlusions=frozenset({"self"})))
    assert ("run6", 9) not in _names(got)


def test_unset_traversability_is_selectable(labels, tmp_path):
    """Boxes labelled with 'skip traversability' on must be findable again,
    or deferring axis B silently loses them."""
    from mountnav.viewer.label_filter import UNSET_TRAVERSE
    labels = labels + [{"episode": str(tmp_path / "run6"), "frame_idx": 7, "boxes": [
        {"bbox": [-0.1, -0.1, 0.1, 0.1], "cls": "current", "occlusion": "soft"}]}]
    got = matching_frames(labels, LabelFilter(traversabilities=frozenset({UNSET_TRAVERSE})))
    assert _names(got) == [("run6", 7)]
    # and an answered box must NOT match it
    answered = matching_frames(labels, LabelFilter(traversabilities=frozenset({"partial"})))
    assert ("run6", 7) not in _names(answered)


def test_a_next_box_never_matches_a_traversability_filter(labels):
    """`next` carries no axis B by design, so it is not 'unanswered'."""
    from mountnav.viewer.label_filter import UNSET_TRAVERSE
    got = matching_frames(labels, LabelFilter(traversabilities=frozenset({UNSET_TRAVERSE})))
    assert got == []          # the fixture's only unanswered box is a `next`


def test_unset_occlusion_is_selectable(labels, tmp_path):
    """Boxes saved with the class prompt skipped must be findable on the
    occlusion axis too, not just traversability."""
    from mountnav.viewer.label_filter import UNSET_OCCLUSION
    labels = labels + [{"episode": str(tmp_path / "run6"), "frame_idx": 8, "boxes": [
        {"bbox": [-0.1, -0.1, 0.1, 0.1], "cls": "current"}]}]
    got = matching_frames(labels, LabelFilter(occlusions=frozenset({UNSET_OCCLUSION})))
    assert _names(got) == [("run6", 8)]
    assert ("run6", 8) not in _names(
        matching_frames(labels, LabelFilter(occlusions=frozenset({"soft"}))))
