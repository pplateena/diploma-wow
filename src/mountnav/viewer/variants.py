"""Detection-variant discovery and **identity** (2026-08-26).

A "variant" is one emitted set of stage-4 detections:
`data/detections/<root>/<name>/<episode>/detections.jsonl`.

## The identity hole this module exists to close

`scripts/perception/emit.py:variant_name` derives the directory name from
`SelectParams` **and nothing else**, so two runs of two *different detectors*
with identical selection parameters produce the *same* directory name. That
is not hypothetical: on 2026-08-26 a second detector (`yolo_2class_lab2.pt`,
`heads_lab2/`) emitted to

    data/detections/hybrid/density_lb050_p098_pk050_cur020_nex040
    data/detections/hybrid_lab2/density_lb050_p098_pk050_cur020_nex040
                    ^^^^^^^^^^^ the ONLY thing distinguishing them, and it
                                had to be chosen by hand

Both names are byte-identical. The detector generation is recorded - in
`meta.json` under `lineage.yolo.md5` and `lineage.heads.<cls>.md5` - but
nothing that reads a *path* can see it, so "which detector produced these
frames" is answerable only by opening a second file.

So: **a variant's identity here is (root, name, detector fingerprint), never
the name alone.** `VariantId.label` always renders the fingerprint, and
`collisions()` reports names that repeat across roots with different
detectors, which is the case that silently mixes two generations.

This cannot be fixed where it belongs - `emit.py` owns the naming and is
outside this agent's surface - so it is *surfaced* here rather than hidden.
`emit.py` growing a detector tag in the directory name is the real fix, and
`suggested_root()` is what this module offers in the meantime: a root name
derived from the detector, so a new detector's emissions land somewhere that
already says which detector they came from.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DETECTIONS_ROOT = Path("data/detections")

#: How much of an md5 to show. 8 hex chars distinguishes every checkpoint
#: this project has produced while staying readable in a combobox.
FINGERPRINT_CHARS = 8


@dataclass(frozen=True)
class VariantId:
    """One emitted detection set, identified by everything that determines
    its contents - not by its directory name."""
    root: str                    # e.g. "hybrid_lab2"
    name: str                    # the SelectParams-derived directory name
    path: Path
    yolo: str = ""               # checkpoint filename
    yolo_md5: str = ""
    head_md5s: tuple[str, ...] = ()
    n_episodes: int = 0
    written_at: str = ""

    @property
    def ref(self) -> str:
        """`root/name` - what a CLI flag or a saved preference stores."""
        return f"{self.root}/{self.name}"

    @property
    def fingerprint(self) -> str:
        """Short detector identity. Empty when the cache records none, which
        is itself worth showing rather than hiding behind a blank."""
        if not self.yolo_md5 and not self.head_md5s:
            return ""
        parts = [self.yolo_md5[:FINGERPRINT_CHARS]]
        parts += [h[:FINGERPRINT_CHARS] for h in self.head_md5s]
        return "+".join(p for p in parts if p)

    @property
    def label(self) -> str:
        """One line for a combobox. The fingerprint is never omitted - it is
        the whole reason this type exists."""
        fp = self.fingerprint or "no-lineage"
        return f"{self.ref}  [{self.yolo or '?'} {fp}]  {self.n_episodes} ep"

    def episodes(self) -> list[str]:
        if not self.path.is_dir():
            return []
        return sorted(d.name for d in self.path.iterdir()
                      if (d / "detections.jsonl").exists())


def _read_meta(variant_dir: Path) -> dict:
    meta = variant_dir / "meta.json"
    if not meta.exists():
        return {}
    try:
        return json.loads(meta.read_text())
    except (OSError, ValueError):
        return {}


def variant_from_dir(variant_dir: Path, root: str) -> VariantId:
    """Read one variant directory into an identity, tolerating a missing or
    malformed `meta.json` - a cache emitted by an older script still has to
    be selectable, it just cannot prove which detector made it."""
    meta = _read_meta(variant_dir)
    lineage = meta.get("lineage") or {}
    yolo = lineage.get("yolo") or {}
    heads = lineage.get("heads") or {}
    head_md5s = tuple(str((heads.get(cls) or {}).get("md5", ""))
                      for cls in sorted(heads))
    n = len(meta.get("episodes") or []) or len(
        [d for d in variant_dir.iterdir() if d.is_dir()] if variant_dir.is_dir() else [])
    return VariantId(
        root=root, name=variant_dir.name, path=variant_dir,
        yolo=str(yolo.get("name", "")), yolo_md5=str(yolo.get("md5", "")),
        head_md5s=tuple(h for h in head_md5s if h),
        n_episodes=n, written_at=str(meta.get("written_at", "")))


def discover_variants(root: Path = DETECTIONS_ROOT) -> list[VariantId]:
    """Every emitted variant under every detection root, newest first.

    Scans roots rather than taking one: `data/detections/hybrid` and
    `data/detections/hybrid_lab2` are two detector generations of the same
    stage, and being able to point the labeler at either - or compare them on
    one frame - is the point.
    """
    if not root.is_dir():
        return []
    out: list[VariantId] = []
    for root_dir in sorted(root.iterdir()):
        if not root_dir.is_dir():
            continue
        for variant_dir in sorted(root_dir.iterdir()):
            if variant_dir.is_dir():
                out.append(variant_from_dir(variant_dir, root_dir.name))
    return sorted(out, key=lambda v: (v.written_at, v.ref), reverse=True)


def find_variant(ref: str, root: Path = DETECTIONS_ROOT) -> VariantId | None:
    """Resolve `root/name`, or a bare `name` when it is unambiguous.

    A bare name that exists under several roots resolves to **None**, not to
    a guess: those are different detectors wearing the same name, and
    picking one silently is the exact failure this module exists to stop.
    """
    ref = (ref or "").strip().strip("/")
    if not ref:
        return None
    found = discover_variants(root)
    if "/" in ref:
        return next((v for v in found if v.ref == ref), None)
    matches = [v for v in found if v.name == ref]
    return matches[0] if len(matches) == 1 else None


def collisions(variants: list[VariantId]) -> dict[str, list[VariantId]]:
    """Variant names that appear under more than one root with a *different*
    detector fingerprint.

    Reported, loudly, wherever a variant is chosen: the name says the
    selection rule and nothing about the detector, so two entries reading
    identically in a dropdown can be two different generations.
    """
    by_name: dict[str, list[VariantId]] = {}
    for v in variants:
        by_name.setdefault(v.name, []).append(v)
    return {name: vs for name, vs in by_name.items()
            if len(vs) > 1 and len({v.fingerprint for v in vs}) > 1}


def suggested_root(stage: str, yolo_checkpoint: str) -> str:
    """A detection-root name that carries the detector in it.

    What `emit.py --out-root` should be given for a NEW detector, so its
    emissions cannot land next to another generation's under a name that
    describes neither: `yolo_2class_lab2.pt` under stage `hybrid` suggests
    `hybrid_lab2`. Derived, not chosen, for the same reason the variant name
    is derived - a hand-picked root is a hand-picked answer to "which
    detector was this", and that answer goes stale.
    """
    stem = Path(yolo_checkpoint or "").stem
    base = "yolo_2class"
    tag = stem[len(base):].strip("_") if stem.startswith(base) else stem
    return f"{stage}_{tag}" if tag else stage
