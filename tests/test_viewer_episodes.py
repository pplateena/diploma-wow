"""mountnav.viewer.episodes tests (2026-08-17) - cheap episode discovery
for the merged labeler/viewer picker screen, deliberately manifest-only
(no memmapping frames.bin / parsing ticks.jsonl just to list episodes)."""
from __future__ import annotations

import json
from pathlib import Path

from mountnav.viewer.episodes import EpisodeInfo, discover_episodes, label_count


def _write_manifest(episode_dir: Path, course: str, mount: str, n_frames: int) -> None:
    episode_dir.mkdir(parents=True)
    (episode_dir / "manifest.json").write_text(
        json.dumps({"course": course, "mount": mount, "n_frames": n_frames})
    )


def test_discover_episodes_reads_manifest_fields(tmp_path):
    _write_manifest(tmp_path / "run1", "sundapple", "Bronze_courier", 100)
    _write_manifest(tmp_path / "run2", "wingrest", "Bronze_courier", 50)

    # own registry, not the repo's: a tmp episode called run1 must not
    # inherit the production entry for the real run1
    plan = tmp_path / "plan.json"
    plan.write_text("[]")
    infos = discover_episodes(tmp_path, plan_path=plan)

    assert infos == [
        EpisodeInfo(path=tmp_path / "run1", course="sundapple", mount="Bronze_courier",
                     n_frames=100),
        EpisodeInfo(path=tmp_path / "run2", course="wingrest", mount="Bronze_courier",
                     n_frames=50),
    ]


def test_discover_episodes_skips_dirs_without_manifest(tmp_path):
    _write_manifest(tmp_path / "run1", "a", "m", 10)
    (tmp_path / "not_an_episode").mkdir()

    infos = discover_episodes(tmp_path)

    assert [i.path.name for i in infos] == ["run1"]


def test_discover_episodes_skips_broken_manifest_not_fatal(tmp_path):
    _write_manifest(tmp_path / "run1", "a", "m", 10)
    broken = tmp_path / "run2"
    broken.mkdir()
    (broken / "manifest.json").write_text("not valid json")

    infos = discover_episodes(tmp_path)

    assert [i.path.name for i in infos] == ["run1"]


def test_discover_episodes_missing_root_returns_empty(tmp_path):
    assert discover_episodes(tmp_path / "no_such_dir") == []


def test_label_count_matches_by_exact_episode_path_string():
    labels = [
        {"episode": "data/episodes/run1", "frame_idx": 0},
        {"episode": "data/episodes/run1", "frame_idx": 5},
        {"episode": "data/episodes/run2", "frame_idx": 0},
    ]

    assert label_count(labels, Path("data/episodes/run1")) == 2
    assert label_count(labels, Path("data/episodes/run3")) == 0
