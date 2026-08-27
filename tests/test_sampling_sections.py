"""Section-stratified label sampling (2026-08-23): the 70/15/15
dirty/optimal/clean mix, holdout exclusion, and the shortfall rule."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from mountnav.viewer.sampling import (
    DEFAULT_SECTION_MIX, episode_sections, sample_by_section,
)

SECTIONS = {"run1": "optimal", "run2": "optimal",
            "run6": "dirty", "run7": "dirty", "run20": "dirty",
            "run21": "clean", "run22": "clean",
            "run_control": "control"}


def _pool(per_episode=500):
    return [(Path("data/episodes") / name, i)
            for name in SECTIONS for i in range(per_episode)]


def _counts(picked):
    return Counter(SECTIONS[Path(p).name] for p, _ in picked)


def test_episode_sections_reads_the_course_plan():
    plan = [{"run_hint": "run6", "section": "dirty", "course": "x", "mount": "y"}]
    assert episode_sections(plan) == {"run6": "dirty"}


def test_mix_is_respected():
    picked = sample_by_section(_pool(), 200, SECTIONS, seed=0)
    c = _counts(picked)
    assert len(picked) == 200
    assert c["dirty"] == 140 and c["optimal"] == 30 and c["clean"] == 30


def test_control_section_is_never_sampled():
    picked = sample_by_section(_pool(), 200, SECTIONS, seed=0)
    assert "control" not in _counts(picked)


def test_holdout_episodes_are_excluded_entirely():
    picked = sample_by_section(_pool(), 200, SECTIONS, seed=0,
                               holdout={"run20", "run22", "run2"})
    names = {Path(p).name for p, _ in picked}
    assert names.isdisjoint({"run20", "run22", "run2"})
    assert len(picked) == 200          # still a full batch


def test_a_short_section_redistributes_instead_of_shrinking_the_batch():
    """clean has only 10 frames available but is owed 30 — the batch must
    still come out at 200 rather than silently returning 180."""
    pool = [(Path("data/episodes/run6"), i) for i in range(500)]
    pool += [(Path("data/episodes/run1"), i) for i in range(500)]
    pool += [(Path("data/episodes/run21"), i) for i in range(10)]
    picked = sample_by_section(pool, 200, SECTIONS, seed=0)
    c = _counts(picked)
    assert len(picked) == 200
    assert c["clean"] == 10
    assert c["dirty"] + c["optimal"] == 190


def test_no_duplicate_frames_are_drawn():
    picked = sample_by_section(_pool(), 200, SECTIONS, seed=0)
    assert len(set(picked)) == len(picked)


def test_default_mix_sums_to_one():
    assert abs(sum(DEFAULT_SECTION_MIX.values()) - 1.0) < 1e-9


def test_empty_pool_yields_nothing():
    assert sample_by_section([], 200, SECTIONS) == []


# --- least-covered episodes first (2026-08-23) -----------------------------

def test_draw_spreads_across_episodes_instead_of_following_length():
    """Uniform sampling follows episode length, so a long run dominates and
    a short one can go unlabelled entirely."""
    pool = [(Path("data/episodes/run6"), i) for i in range(5000)]
    pool += [(Path("data/episodes/run7"), i) for i in range(100)]
    picked = sample_by_section(pool, 20, SECTIONS, seed=0)
    counts = Counter(Path(p).name for p, _ in picked)
    assert counts["run6"] == 10 and counts["run7"] == 10


def test_least_covered_episode_is_served_first():
    pool = [(Path("data/episodes/run6"), i) for i in range(100)]
    pool += [(Path("data/episodes/run7"), i) for i in range(100)]
    pool += [(Path("data/episodes/run20"), i) for i in range(100)]
    # run6 already well covered, run20 untouched
    coverage = {"run6": 40, "run7": 5, "run20": 0}
    picked = sample_by_section(pool, 3, SECTIONS, seed=0, coverage=coverage)
    assert [Path(p).name for p, _ in picked] == ["run20", "run7", "run6"]


def test_coverage_evens_out_rather_than_starving_the_covered_one():
    """Ordering is a priority, not an exclusion - a well-covered episode
    still contributes once the others have had their turn."""
    pool = [(Path("data/episodes/run6"), i) for i in range(100)]
    pool += [(Path("data/episodes/run7"), i) for i in range(100)]
    picked = sample_by_section(pool, 10, SECTIONS, seed=0,
                               coverage={"run6": 50, "run7": 0})
    counts = Counter(Path(p).name for p, _ in picked)
    assert counts["run6"] == 5 and counts["run7"] == 5


def test_an_exhausted_episode_does_not_stall_the_draw():
    pool = [(Path("data/episodes/run6"), i) for i in range(100)]
    pool += [(Path("data/episodes/run7"), i) for i in range(3)]
    picked = sample_by_section(pool, 20, SECTIONS, seed=0)
    counts = Counter(Path(p).name for p, _ in picked)
    assert len(picked) == 20 and counts["run7"] == 3 and counts["run6"] == 17


def test_no_duplicates_with_coverage_ordering():
    pool = [(Path("data/episodes/run6"), i) for i in range(100)]
    pool += [(Path("data/episodes/run7"), i) for i in range(100)]
    picked = sample_by_section(pool, 40, SECTIONS, seed=0, coverage={"run7": 9})
    assert len(set(picked)) == len(picked)
