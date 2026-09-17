"""Cheap episode discovery + label-count summary for the viewer/labeler UI.

Reads only each episode's manifest.json - never `mountnav.recorder.writer.
read_episode` (which memmaps frames.bin and parses every line of
ticks.jsonl) just to list what's on disk, so the picker screen stays fast
regardless of how large or how many episodes exist.

`DEFAULT_EPISODES_ROOT`/`default_labels_path()` are deliberately plain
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
import re
from dataclasses import dataclass
from pathlib import Path

from mountnav.stages import labels_path

DEFAULT_EPISODES_ROOT = Path("data/episodes")


def default_labels_path() -> Path:
    """The active stage's label file, resolved NOW.

    A function, not the module constant this used to be: the constant was
    `labels_path(DEFAULT_STAGE)` evaluated at import, which froze the answer
    to the archived `mvp` stage and would go stale anyway the moment the UI
    switched stage. Callers take `path=None` and resolve here instead."""
    return labels_path()

_DIGIT_RUN = re.compile(r"(\d+)")


def natural_sort_key(name: str) -> tuple:
    """Split into text/number runs so `run2` sorts before `run10` (plain
    lexicographic sort puts `run10` first)."""
    return tuple(int(part) if part.isdigit() else part
                 for part in _DIGIT_RUN.split(name))


@dataclass(frozen=True)
class EpisodeInfo:
    path: Path
    course: str
    mount: str
    n_frames: int
    # Registry fields (2026-08-24). `kind` and `compacted` decide how an
    # episode may be used, and browsing without them means guessing from the
    # directory name - which is how a measurement flight and a demonstration
    # end up treated alike. Read from data/course_plan.json where present,
    # falling back to the manifest.
    kind: str = "unknown"
    compacted: bool = False
    policy: str = ""
    #: Pruned: `frames.bin` holds only the frames around the takeover spans,
    #: bound to ticks by `frames_index.json`. `n_frames` above is still the
    #: TICK count, so a share of it is not a share of stored frames.
    sparse: bool = False

    @property
    def badge(self) -> str:
        """Short marker for a browser row, e.g. `dagger·compacted`."""
        bits = [self.kind] if self.kind != "unknown" else []
        if self.compacted:
            bits.append("compacted")
        return "·".join(bits)


def discover_episodes(root: Path = DEFAULT_EPISODES_ROOT,
                      plan_path: Path | None = None) -> list[EpisodeInfo]:
    """Every subdirectory of `root` with a loadable manifest.json - schema-
    stale or otherwise broken episodes are skipped, not fatal (same
    tolerance scripts/label_frames.py's original `_discover_episodes` and
    `_load_pool` had, just without needing to actually load the episode to
    find out).

    `plan_path` names the registry supplying `kind`/`compacted`/`policy`; it
    defaults to the real `data/course_plan.json`. Tests must pass their own,
    or a tmp-dir episode named `run1` inherits the production entry for the
    real run1 (2026-08-24)."""
    if not root.is_dir():
        return []
    try:
        from mountnav.recorder.plan import DEFAULT_PLAN_PATH, load_plan
        registry = {e.run_hint: e
                    for e in load_plan(plan_path or DEFAULT_PLAN_PATH)}
    except Exception:            # a broken plan must not stop you browsing
        registry = {}
    infos = []
    for d in sorted(root.iterdir(), key=lambda p: natural_sort_key(p.name)):
        manifest_path = d / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            manifest = json.loads(manifest_path.read_text())
            reg = registry.get(d.name)

            def _pick(field: str) -> str:
                """Registry first, manifest second (2026-08-24).

                The registry is what a human edits deliberately; the manifest
                is only what the recorder happened to know at the time - and a
                policy flight records no course at all, which is why these
                showed as "?" in the browser while the plan editor showed the
                right value."""
                v = str(getattr(reg, field, "") or "") if reg else ""
                if v and v != "unknown":
                    return v
                return str(manifest.get(field) or "") or "?"

            infos.append(EpisodeInfo(
                path=d, course=_pick("course"), mount=_pick("mount"),
                # TICKS, not stored rows: `prune_takeover_frames.py` rewrites
                # `n_frames` to the kept count and records the tick count as
                # `n_ticks`. Everything here - coverage %, the label pool, the
                # timeline axis - is in tick space.
                n_frames=int(manifest.get("n_ticks") or manifest["n_frames"]),
                sparse=bool(manifest.get("frames_pruned")),
                kind=reg.kind if reg else "unknown",
                # the manifest is authoritative for compaction even if the
                # registry has not been synced since
                compacted=("compacted_from" in manifest
                           or bool(reg and reg.compacted)),
                policy=reg.policy if reg else "",
            ))
        except (json.JSONDecodeError, KeyError, ValueError, TypeError):
            continue
    return infos


def label_count(labels: list[dict], episode_path: Path) -> int:
    """How many of `labels` belong to this episode - matched the same way
    every consumer already does, by exact `str(episode_path)`."""
    episode_str = str(episode_path)
    return sum(1 for lbl in labels if lbl["episode"] == episode_str)
