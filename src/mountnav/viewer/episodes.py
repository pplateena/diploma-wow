"""Cheap episode discovery + label-count summary for the viewer/labeler UI.

Reads only each episode's manifest.json - never `mountnav.recorder.writer.
read_episode` (which memmaps frames.bin and parses every line of
ticks.jsonl) just to list what's on disk, so the picker screen stays fast
regardless of how large or how many episodes exist.

`DEFAULT_EPISODES_ROOT`/`DEFAULT_LABELS_PATH` are deliberately plain
relative paths, matching scripts/label_frames.py and scripts/
view_episode.py exactly (not repo-root-anchored, unlike mountnav.recorder.
plan) - the 98 real labels already collected store `episode` as a relative
path string built the same way (`str(Path("data/episodes/runN"))`), and
changing that format now would silently orphan them. Run scripts/
label_view.py from the repo root, same requirement the two older tools
already had.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_EPISODES_ROOT = Path("data/episodes")
DEFAULT_LABELS_PATH = Path("data/labels/ring_bboxes.json")


@dataclass(frozen=True)
class EpisodeInfo:
    path: Path
    course: str
    mount: str
    n_frames: int


def discover_episodes(root: Path = DEFAULT_EPISODES_ROOT) -> list[EpisodeInfo]:
    """Every subdirectory of `root` with a loadable manifest.json - schema-
    stale or otherwise broken episodes are skipped, not fatal (same
    tolerance scripts/label_frames.py's original `_discover_episodes` and
    `_load_pool` had, just without needing to actually load the episode to
    find out)."""
    if not root.is_dir():
        return []
    infos = []
    for d in sorted(root.iterdir()):
        manifest_path = d / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            manifest = json.loads(manifest_path.read_text())
            infos.append(EpisodeInfo(
                path=d, course=manifest.get("course", "?"), mount=manifest.get("mount", "?"),
                n_frames=int(manifest["n_frames"]),
            ))
        except (json.JSONDecodeError, KeyError, ValueError, TypeError):
            continue
    return infos


def label_count(labels: list[dict], episode_path: Path) -> int:
    """How many of `labels` belong to this episode - matched the same way
    every consumer already does, by exact `str(episode_path)`."""
    episode_str = str(episode_path)
    return sum(1 for lbl in labels if lbl["episode"] == episode_str)
