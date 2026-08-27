"""Grouping episodes into courses, and what that makes visible
(2026-08-26).

Selection had only ever been per-episode, and per-episode cannot see
coverage: grouping all 95 episodes by trajectory centroid gives 20 courses,
of which two had ZERO labels while every other had 54+. These pin the
clustering at the measured radius (same-course centroids within 493 yd,
different-course at 768+, so 600 sits in a clean gap) and the coverage
listing that gap only exists in.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from mountnav.viewer.courses import (
    DEFAULT_COURSE_RADIUS, cluster, course_of, episode_centroid, group_courses,
    label_coverage,
)


def _episode(root: Path, name: str, points) -> Path:
    d = root / name
    d.mkdir(parents=True)
    lines = [json.dumps({"seq": i, "telem": {"x": x, "y": y}})
             for i, (x, y) in enumerate(points)]
    (d / "ticks.jsonl").write_text("\n".join(lines) + "\n")
    return d


def test_centroid_is_the_mean_of_the_trajectory(tmp_path):
    _episode(tmp_path, "run1", [(0.0, 0.0), (10.0, 20.0)])
    assert episode_centroid(tmp_path / "run1", stride=1) == (5.0, 10.0)


def test_an_episode_with_no_telemetry_has_no_centroid(tmp_path):
    d = tmp_path / "run2"
    d.mkdir()
    (d / "ticks.jsonl").write_text(json.dumps({"seq": 0, "telem": None}) + "\n")
    assert episode_centroid(d) is None
    assert episode_centroid(tmp_path / "does_not_exist") is None


def test_a_malformed_tick_is_skipped_rather_than_fatal(tmp_path):
    """A truncated last line is normal - `ticks.jsonl` is written durably,
    line by line, across a crash."""
    d = tmp_path / "run3"
    d.mkdir()
    (d / "ticks.jsonl").write_text(
        json.dumps({"seq": 0, "telem": {"x": 4.0, "y": 4.0}}) + "\n{\"seq\": 1, ")
    assert episode_centroid(d, stride=1) == (4.0, 4.0)


def test_stride_skips_ticks_without_moving_the_answer(tmp_path):
    """A centroid is an average over thousands of ticks and does not move
    meaningfully when nine of ten are skipped - which is why a UI can
    afford to compute it for 95 episodes.

    A random walk, not a periodic path: `stride` samples every Nth line, so
    a synthetic trajectory whose period divides the stride aliases perfectly
    and would test the fixture rather than the claim. Real flights are the
    walk. The tolerance is 1% of the walk's own spread, well inside the
    600 yd radius the clustering decides at."""
    rng = np.random.default_rng(7)
    steps = rng.normal(0.0, 5.0, size=(4000, 2))
    pts = np.cumsum(steps, axis=0)
    _episode(tmp_path, "run4", [tuple(map(float, p)) for p in pts])
    full = episode_centroid(tmp_path / "run4", stride=1)
    strided = episode_centroid(tmp_path / "run4", stride=10)
    spread = float(np.ptp(pts[:, 0]))
    assert abs(full[0] - strided[0]) < 0.01 * spread


def test_clustering_splits_at_the_measured_gap():
    """493 yd apart is one course; 768 apart is two (measured 2026-08-25),
    and 600 is the value that separates them."""
    pts = np.array([(0.0, 0.0), (493.0, 0.0), (0.0, 768.0)])
    labels = cluster(pts, DEFAULT_COURSE_RADIUS)
    assert labels[0] == labels[1] != labels[2]
    assert cluster(np.empty((0, 2)), DEFAULT_COURSE_RADIUS) == []


def test_single_link_chains_through_an_intermediate():
    """Two flights 900 apart are one course when a third sits between them -
    a course is a corridor, not a ball."""
    pts = np.array([(0.0, 0.0), (500.0, 0.0), (1000.0, 0.0)])
    assert len(set(cluster(pts, DEFAULT_COURSE_RADIUS))) == 1


def test_courses_are_named_after_an_episode_not_a_number():
    """The numeric label shifts when an episode is added; the name does not,
    so a remembered course selection still means the same course."""
    courses = group_courses({"run9": (0.0, 0.0), "run2": (10.0, 0.0),
                             "far": (5000.0, 0.0)})
    by_name = {c.name for c in courses}
    assert by_name == {"run2", "far"}
    assert course_of(courses)["run9"] == "run2"


def test_courses_sort_largest_first():
    courses = group_courses({"a": (0.0, 0.0), "b": (1.0, 0.0),
                             "z": (9000.0, 0.0)})
    assert [len(c.episodes) for c in courses] == [2, 1]


def test_coverage_puts_the_unlabelled_courses_first():
    """The whole point: two courses at zero against a median of 54+ is a
    fact about COURSES, invisible to any episode-level count."""
    courses = group_courses({"run1": (0.0, 0.0), "run2": (10.0, 0.0),
                             "run28": (9000.0, 0.0)})
    labels = ([{"episode": "data/episodes/run1", "frame_idx": i} for i in range(54)]
              + [{"episode": "data/episodes/run2", "frame_idx": 0}])
    coverage = label_coverage(courses, labels)
    assert coverage[0][0].name == "run28" and coverage[0][1] == 0
    # matched by episode NAME even though the labels store a relative path
    assert coverage[1][1] == 55 and coverage[1][2] == 2


def test_no_episodes_is_no_courses():
    assert group_courses({}) == []
    assert label_coverage([], [{"episode": "run1", "frame_idx": 0}]) == []
